"""Isolated adapter encapsulating google-colab-cli OAuth, keyring, and private APIs.

All private imports from `colab_cli` are concentrated in this single module so
upstream changes to `google-colab-cli` only ever need to be updated in one place.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from importlib import resources
from typing import Any, Optional
from urllib.parse import urljoin

import keyring
import requests
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from colab_cli.auth import (
    KEYRING_SERVICE_NAME,
    KEYRING_USERNAME,
    LEGACY_TOKEN_PATH,
    PUBLIC_SCOPES,
    REMOTE_REDIRECT_URI,
    _get_token_from_keyring,
    _remove_legacy_token,
    _save_token_to_keyring,
)
from colab_cli.client import (
    ACCEPT_JSON_HEADER,
    COLAB_CLIENT_AGENT_HEADER,
    Client,
    Prod,
    TUN_ENDPOINT,
    XSSI_PREFIX,
    shape_display_label,
)
from colab_cli.state import StateStore

logger = logging.getLogger("colab-monitor.auth")

_auth_lock = threading.Lock()
_pending_flow: Optional[InstalledAppFlow] = None
_cached_email: Optional[str] = None
_cached_token_prefix: Optional[str] = None

__all__ = [
    "Client",
    "Prod",
    "StateStore",
    "shape_display_label",
    "load_oauth_client_config",
    "load_credentials_silent",
    "get_user_email",
    "fetch_raw_ccu_info",
    "create_colab_client",
    "begin_oauth_flow",
    "complete_oauth_flow",
    "sign_out",
]


def load_oauth_client_config() -> dict[str, Any]:
    override_path = os.path.expanduser("~/.colab-cli-oauth-config.json")
    if os.path.exists(override_path):
        with open(override_path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    config_res = resources.files("colab_cli").joinpath("oauth_config.json")
    if config_res.is_file():
        return json.loads(config_res.read_text(encoding="utf-8"))
    raise FileNotFoundError("Could not find Colab OAuth client configuration.")


def load_credentials_silent() -> tuple[Optional[Credentials], Optional[str]]:
    creds: Optional[Credentials] = None
    needs_save = False

    try:
        token_json = _get_token_from_keyring()
        if token_json:
            creds = Credentials.from_authorized_user_info(
                json.loads(token_json), PUBLIC_SCOPES
            )
    except Exception as exc:
        logger.warning("Failed reading token from keyring: %s", exc)

    if creds is None and os.path.exists(LEGACY_TOKEN_PATH):
        try:
            creds = Credentials.from_authorized_user_file(
                LEGACY_TOKEN_PATH, PUBLIC_SCOPES
            )
            needs_save = True
        except Exception as exc:
            logger.warning("Failed reading legacy token: %s", exc)

    if creds is None:
        return None, None

    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                needs_save = True
            except Exception as exc:
                logger.warning("Token refresh failed: %s", exc)
                return None, f"授权已过期，请重新登录 ({exc})"
        else:
            return None, "授权无效，请重新登录 Google Colab"

    if needs_save:
        try:
            _save_token_to_keyring(creds.to_json())
            _remove_legacy_token()
        except Exception as exc:
            logger.warning("Failed saving refreshed token: %s", exc)

    return creds, None


def get_user_email(creds: Credentials) -> Optional[str]:
    global _cached_email, _cached_token_prefix
    token = creds.token or ""
    prefix = token[:24]
    with _auth_lock:
        if _cached_email and _cached_token_prefix == prefix:
            return _cached_email
    try:
        resp = requests.get(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {token}"},
            timeout=5,
        )
        if resp.ok:
            email = resp.json().get("email")
            if email:
                with _auth_lock:
                    _cached_email = email
                    _cached_token_prefix = prefix
                return email
    except requests.RequestException as exc:
        logger.debug("Userinfo fetch failed: %s", exc)
    with _auth_lock:
        return _cached_email


def fetch_raw_ccu_info(session: AuthorizedSession) -> dict[str, Any]:
    env = Prod()
    url = urljoin(env.domain, f"{TUN_ENDPOINT}/ccu-info")
    resp = session.get(
        url,
        params={"authuser": "0"},
        headers={
            ACCEPT_JSON_HEADER["key"]: ACCEPT_JSON_HEADER["value"],
            COLAB_CLIENT_AGENT_HEADER["key"]: COLAB_CLIENT_AGENT_HEADER["value"],
        },
        timeout=10,
    )
    if not resp.ok:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.reason}")
    text = resp.text
    if text.startswith(XSSI_PREFIX):
        text = text[len(XSSI_PREFIX) :]
    return json.loads(text)


def create_colab_client(creds: Credentials) -> tuple[AuthorizedSession, Client]:
    session = AuthorizedSession(creds)
    return session, Client(Prod(), session)


def begin_oauth_flow() -> str:
    global _pending_flow
    client_config = load_oauth_client_config()
    flow = InstalledAppFlow.from_client_config(client_config, PUBLIC_SCOPES)
    flow.redirect_uri = REMOTE_REDIRECT_URI
    auth_url, _ = flow.authorization_url(prompt="consent", token_usage="remote")
    with _auth_lock:
        _pending_flow = flow
    return auth_url


def complete_oauth_flow(code: str) -> None:
    global _pending_flow, _cached_email, _cached_token_prefix
    cleaned = (code or "").strip()
    if not cleaned:
        raise ValueError("请先粘贴 Google 页面显示的授权码")

    with _auth_lock:
        flow = _pending_flow

    if flow is None:
        raise RuntimeError("请先点击「1. 打开 Google 授权页」获取授权链接")

    flow.fetch_token(code=cleaned)
    creds = flow.credentials
    _save_token_to_keyring(creds.to_json())
    _remove_legacy_token()
    with _auth_lock:
        _pending_flow = None
        _cached_email = None
        _cached_token_prefix = None


def sign_out() -> None:
    global _pending_flow, _cached_email, _cached_token_prefix
    try:
        keyring.delete_password(KEYRING_SERVICE_NAME, KEYRING_USERNAME)
    except keyring.errors.KeyringError:
        pass
    except Exception as exc:
        logger.debug("Ignoring keyring delete error during sign out: %s", exc)
    _remove_legacy_token()
    with _auth_lock:
        _pending_flow = None
        _cached_email = None
        _cached_token_prefix = None

"""Isolated adapter encapsulating google-colab-cli OAuth, multi-account keyring, and private APIs.

All private imports from `colab_cli` are concentrated in this single module so
upstream changes to `google-colab-cli` only ever need to be updated in one place.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import uuid
from importlib import resources
from pathlib import Path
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

from settings import (
    MAX_ACCOUNT_LABEL_LEN,
    account_sessions_path,
    ensure_account_entry,
    get_active_account_id,
    load_settings,
    normalize_account_id,
    resolve_account_id,
    update_settings,
)

logger = logging.getLogger("colab-monitor.auth")

MULTI_KEYRING_SERVICE = "colab-monitor-accounts"

_auth_lock = threading.Lock()
_account_locks_guard = threading.Lock()
_account_locks: dict[str, threading.Lock] = {}
_pending_flow: Optional[InstalledAppFlow] = None
_pending_label: str = ""
_email_cache: dict[str, str] = {}

__all__ = [
    "Client",
    "MULTI_KEYRING_SERVICE",
    "Prod",
    "StateStore",
    "open_state_store",
    "shape_display_label",
    "load_oauth_client_config",
    "load_credentials_for_account",
    "load_credentials_silent",
    "get_user_email",
    "fetch_raw_ccu_info",
    "create_colab_client",
    "begin_oauth_flow",
    "complete_oauth_flow",
    "switch_account",
    "rename_account",
    "sign_out",
]


def _get_account_lock(account_id: str) -> threading.Lock:
    key = normalize_account_id(account_id) or "default"
    with _account_locks_guard:
        lock = _account_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _account_locks[key] = lock
        return lock


def _read_account_token(account_id: str) -> Optional[str]:
    key = normalize_account_id(account_id)
    if not key:
        return None
    try:
        return keyring.get_password(MULTI_KEYRING_SERVICE, key)
    except Exception as exc:
        logger.warning("Failed reading token for account %s: %s", key, exc)
        return None


def _write_account_token(account_id: str, token_json: str) -> None:
    key = normalize_account_id(account_id)
    if not key:
        raise ValueError("account_id 不能为空")
    keyring.set_password(MULTI_KEYRING_SERVICE, key, token_json)


def _delete_account_token(account_id: str) -> None:
    key = normalize_account_id(account_id)
    if not key:
        return
    try:
        keyring.delete_password(MULTI_KEYRING_SERVICE, key)
    except keyring.errors.KeyringError:
        pass
    except Exception as exc:
        logger.debug("Ignoring keyring delete error for %s: %s", key, exc)


def open_state_store(account_id: Optional[str] = None) -> StateStore:
    """Open an isolated per-account (or default) StateStore, ensuring parent dirs exist first.

    Works around an upstream `google-colab-cli` ordering bug where `_LockedFileStore.__init__`
    initializes `filelock.ReadWriteLock(lock_path)` (which immediately opens the lock DB on
    Windows SQLite backends) before calling `self._ensure_dir()`.
    """
    path = account_sessions_path(account_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    return StateStore(str(path))


def _copy_legacy_sessions_if_present(account_id: str) -> None:
    src = Path.home() / ".config" / "colab-cli" / "sessions.json"
    dst = account_sessions_path(account_id)
    if not src.exists() or dst.exists():
        return
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    except OSError as exc:
        logger.debug("Skipped copying legacy sessions.json: %s", exc)


def load_oauth_client_config() -> dict[str, Any]:
    override_path = os.path.expanduser("~/.colab-cli-oauth-config.json")
    if os.path.exists(override_path):
        with open(override_path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    config_res = resources.files("colab_cli").joinpath("oauth_config.json")
    if config_res.is_file():
        return json.loads(config_res.read_text(encoding="utf-8"))
    raise FileNotFoundError("Could not find Colab OAuth client configuration.")


def get_user_email(creds: Credentials) -> Optional[str]:
    token = creds.token or ""
    prefix = token[:24]
    if prefix:
        with _auth_lock:
            cached = _email_cache.get(prefix)
            if cached:
                return cached
    try:
        resp = requests.get(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {token}"},
            timeout=5,
        )
        if resp.ok:
            email = resp.json().get("email")
            if email:
                cleaned = str(email).strip()
                if prefix:
                    with _auth_lock:
                        if len(_email_cache) > 64:
                            _email_cache.clear()
                        _email_cache[prefix] = cleaned
                return cleaned
    except requests.RequestException as exc:
        logger.debug("Userinfo fetch failed: %s", exc)
    return None


def _try_migrate_legacy_account() -> tuple[Optional[Credentials], Optional[str], Optional[str]]:
    """One-time seamless import of an existing single-account token into multi-account storage."""
    creds: Optional[Credentials] = None
    try:
        token_json = _get_token_from_keyring()
        if token_json:
            creds = Credentials.from_authorized_user_info(
                json.loads(token_json), PUBLIC_SCOPES
            )
    except Exception as exc:
        logger.debug("Legacy keyring read skipped: %s", exc)

    if creds is None and os.path.exists(LEGACY_TOKEN_PATH):
        try:
            creds = Credentials.from_authorized_user_file(
                LEGACY_TOKEN_PATH, PUBLIC_SCOPES
            )
        except Exception as exc:
            logger.debug("Legacy token file read skipped: %s", exc)

    if creds is None:
        return None, None, None

    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as exc:
                logger.warning("Legacy token refresh failed: %s", exc)
                return None, f"授权已过期，请重新登录 ({exc})", None
        else:
            return None, "授权无效，请重新登录 Google Colab", None

    email = get_user_email(creds) or "default"
    aid = normalize_account_id(email)
    try:
        _write_account_token(aid, creds.to_json())
    except Exception as exc:
        logger.warning("Failed migrating legacy token to multi-account keyring: %s", exc)
        return creds, None, aid

    def _register(settings: dict[str, Any]) -> None:
        ensure_account_entry(settings, aid, email=email)
        settings["active_account"] = aid
        settings["legacy_account_migrated"] = True

    try:
        update_settings(_register)
    except OSError as exc:
        logger.warning("Failed persisting migrated account metadata: %s", exc)

    _copy_legacy_sessions_if_present(aid)
    return creds, None, aid


def load_credentials_for_account(
    account: str = "",
) -> tuple[Optional[Credentials], Optional[str], Optional[str]]:
    """Load and refresh credentials for `account` (or the active account).

    Returns `(creds, error_message, resolved_account_id)`.
    """
    settings = load_settings()
    accounts = settings.get("accounts")
    has_accounts = isinstance(accounts, dict) and len(accounts) > 0

    if (account or "").strip():
        try:
            aid = resolve_account_id(settings, account, strict=True)
        except ValueError as exc:
            return None, str(exc), None
    else:
        if not has_accounts:
            if not settings.get("legacy_account_migrated"):
                return _try_migrate_legacy_account()
            return None, None, None
        aid = get_active_account_id(settings)

    if not aid:
        return None, None, None

    lock = _get_account_lock(aid)
    with lock:
        token_json = _read_account_token(aid)
        if not token_json:
            return None, f"账号 {aid} 的本地授权凭据已丢失，请重新授权", aid

        try:
            creds = Credentials.from_authorized_user_info(
                json.loads(token_json), PUBLIC_SCOPES
            )
        except Exception as exc:
            logger.warning("Corrupt token JSON for %s: %s", aid, exc)
            return None, f"账号 {aid} 的授权凭据损坏，请重新授权", aid

        if not creds.valid:
            if creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                    _write_account_token(aid, creds.to_json())
                except Exception as exc:
                    logger.warning("Token refresh failed for %s: %s", aid, exc)
                    return None, f"账号 {aid} 授权已过期，请重新登录 ({exc})", aid
            else:
                return None, f"账号 {aid} 授权无效，请重新登录 Google Colab", aid

        return creds, None, aid


def load_credentials_silent(
    account: str = "",
) -> tuple[Optional[Credentials], Optional[str]]:
    creds, err, _ = load_credentials_for_account(account=account)
    return creds, err


def fetch_raw_ccu_info(session: AuthorizedSession, timeout: float = 10.0) -> dict[str, Any]:
    env = Prod()
    url = urljoin(env.domain, f"{TUN_ENDPOINT}/ccu-info")
    resp = session.get(
        url,
        params={"authuser": "0"},
        headers={
            ACCEPT_JSON_HEADER["key"]: ACCEPT_JSON_HEADER["value"],
            COLAB_CLIENT_AGENT_HEADER["key"]: COLAB_CLIENT_AGENT_HEADER["value"],
        },
        timeout=timeout,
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


def begin_oauth_flow(label: str = "") -> str:
    global _pending_flow, _pending_label
    client_config = load_oauth_client_config()
    flow = InstalledAppFlow.from_client_config(client_config, PUBLIC_SCOPES)
    flow.redirect_uri = REMOTE_REDIRECT_URI
    auth_url, _ = flow.authorization_url(
        prompt="select_account consent", token_usage="remote"
    )
    with _auth_lock:
        _pending_flow = flow
        _pending_label = (label or "").strip()[:MAX_ACCOUNT_LABEL_LEN]
    return auth_url


def complete_oauth_flow(code: str, label: str = "") -> dict[str, Any]:
    global _pending_flow, _pending_label
    cleaned = (code or "").strip()
    if not cleaned:
        raise ValueError("请先粘贴 Google 页面显示的授权码")

    with _auth_lock:
        flow = _pending_flow
        pending_lbl = _pending_label

    if flow is None:
        raise RuntimeError("请先点击「1. 打开 Google 授权页」获取授权链接")

    try:
        flow.fetch_token(code=cleaned)
    except Warning as exc:
        if "scope has changed" in str(exc).lower():
            raise ValueError(
                "未勾选全部所需权限：请重新点击「打开 Google 授权页」，在权限确认页勾选「全选」后再粘贴授权码"
            ) from exc
        raise
    except Exception as exc:
        if "scope has changed" in str(exc).lower():
            raise ValueError(
                "未勾选全部所需权限：请重新点击「打开 Google 授权页」，在权限确认页勾选「全选」后再粘贴授权码"
            ) from exc
        raise

    creds = flow.credentials
    email = get_user_email(creds) or f"account-{uuid.uuid4().hex[:6]}"
    aid = normalize_account_id(email)
    _write_account_token(aid, creds.to_json())
    _remove_legacy_token()

    explicit_label = (label or "").strip()[:MAX_ACCOUNT_LABEL_LEN] or pending_lbl

    def _register(settings: dict[str, Any]) -> dict[str, Any]:
        was_empty = not bool(settings.get("accounts"))
        existing_entry = (settings.get("accounts") or {}).get(aid)
        use_label: Optional[str] = None
        if explicit_label:
            use_label = explicit_label
        elif not isinstance(existing_entry, dict):
            use_label = ""
        entry = ensure_account_entry(settings, aid, email=email, label=use_label)
        settings["active_account"] = aid
        settings["legacy_account_migrated"] = True
        return {"id": aid, "email": entry["email"], "label": entry.get("label", ""), "was_empty": was_empty}

    _, info = update_settings(_register)
    if info.get("was_empty"):
        _copy_legacy_sessions_if_present(aid)

    with _auth_lock:
        _pending_flow = None
        _pending_label = ""

    return {"id": info["id"], "email": info["email"], "label": info["label"]}


def switch_account(selector: str) -> dict[str, Any]:
    cleaned = (selector or "").strip()
    if not cleaned:
        raise ValueError("请指定要切换的目标账号（邮箱或别名）")

    def _mutate(settings: dict[str, Any]) -> dict[str, Any]:
        target_id = resolve_account_id(settings, cleaned, strict=True)
        assert target_id is not None
        settings["active_account"] = target_id
        entry = settings["accounts"][target_id]
        return {
            "id": target_id,
            "email": str(entry.get("email") or target_id),
            "label": str(entry.get("label") or ""),
        }

    _, info = update_settings(_mutate)
    return info


def rename_account(selector: str = "", label: str = "") -> dict[str, Any]:
    cleaned_label = (label or "").strip()[:MAX_ACCOUNT_LABEL_LEN]

    def _mutate(settings: dict[str, Any]) -> dict[str, Any]:
        target_id = resolve_account_id(settings, selector, strict=True)
        if not target_id:
            raise ValueError("当前尚未登录任何 Google Colab 账号")
        entry = settings["accounts"][target_id]
        entry["label"] = cleaned_label
        return {
            "id": target_id,
            "email": str(entry.get("email") or target_id),
            "label": cleaned_label,
        }

    _, info = update_settings(_mutate)
    return info


def sign_out(account: str = "") -> tuple[Optional[str], Optional[str]]:
    """Sign out the specified account (or active account if omitted).

    Returns `(removed_account_id, next_active_account_id)`.
    """
    global _pending_flow, _pending_label

    def _mutate(settings: dict[str, Any]) -> tuple[Optional[str], Optional[str]]:
        accounts = settings.get("accounts")
        if not isinstance(accounts, dict) or not accounts:
            settings["active_account"] = None
            settings["legacy_account_migrated"] = True
            return None, None
        target_id = resolve_account_id(settings, account, strict=bool((account or "").strip()))
        if not target_id:
            return None, get_active_account_id(settings)
        accounts.pop(target_id, None)
        settings["legacy_account_migrated"] = True
        if normalize_account_id(settings.get("active_account")) == target_id:
            next_id = next(iter(accounts.keys()), None)
            settings["active_account"] = next_id
        else:
            next_id = get_active_account_id(settings)
        return target_id, next_id

    _, (removed_id, next_active) = update_settings(_mutate)
    if removed_id:
        _delete_account_token(removed_id)
    else:
        try:
            keyring.delete_password(KEYRING_SERVICE_NAME, KEYRING_USERNAME)
        except Exception:
            pass
    _remove_legacy_token()
    with _auth_lock:
        _pending_flow = None
        _pending_label = ""
    return removed_id, next_active

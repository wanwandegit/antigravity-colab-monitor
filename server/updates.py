"""GitHub Releases / plugin.json update checker with 12h TTL cache."""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import requests

from settings import (
    PLUGIN_ROOT,
    atomic_write_json,
    parse_iso_timestamp,
    update_cache_path,
)

logger = logging.getLogger("colab-monitor.updates")

PLUGIN_MANIFEST_PATH = PLUGIN_ROOT / "plugin.json"
PLUGIN_REPO_URL = "https://github.com/wanwandegit/antigravity-colab-monitor"
UPDATE_RELEASE_API_URL = (
    "https://api.github.com/repos/wanwandegit/antigravity-colab-monitor/releases/latest"
)
UPDATE_PLUGIN_JSON_URL = (
    "https://raw.githubusercontent.com/wanwandegit/antigravity-colab-monitor/main/plugin.json"
)
UPDATE_CHECK_TTL_SEC = 12 * 3600
UPDATE_RETRY_COOLDOWN_SEC = 10 * 60

_update_lock = threading.Lock()
_update_checking = False
_update_last_attempt_ts: float = 0.0


def get_plugin_version(manifest_path: Optional[Path] = None) -> str:
    path = manifest_path or PLUGIN_MANIFEST_PATH
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            ver = str(data.get("version") or "").strip().lstrip("vV")
            if ver:
                return ver
    except (OSError, json.JSONDecodeError) as exc:
        logger.debug("Failed reading plugin manifest version: %s", exc)
    return "0.4.0"


def parse_semver(version_str: Optional[str]) -> tuple[int, ...]:
    if not version_str:
        return (0, 0, 0)
    cleaned = str(version_str).strip().lstrip("vV").split("-", 1)[0].split("+", 1)[0]
    parts: list[int] = []
    for seg in cleaned.split("."):
        try:
            parts.append(int(seg))
        except ValueError:
            digits = "".join(ch for ch in seg if ch.isdigit())
            parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def fetch_latest_update(
    timeout: float = 5.0,
) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    """Query GitHub Releases API first, falling back to raw main/plugin.json."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "colab-monitor-plugin"}
    latest_ver: Optional[str] = None
    release_url = PLUGIN_REPO_URL
    release_title: Optional[str] = None
    source: Optional[str] = None
    first_err: Optional[str] = None

    try:
        resp = requests.get(UPDATE_RELEASE_API_URL, headers=headers, timeout=timeout)
        if resp.ok:
            data = resp.json()
            tag = str(data.get("tag_name") or "").strip().lstrip("vV")
            if tag:
                latest_ver = tag
                release_url = str(data.get("html_url") or PLUGIN_REPO_URL)
                release_title = str(data.get("name") or "").strip() or None
                source = "github_release"
        else:
            first_err = f"releases API HTTP {resp.status_code}"
    except (requests.RequestException, ValueError) as exc:
        first_err = str(exc)

    if not latest_ver:
        try:
            resp2 = requests.get(
                UPDATE_PLUGIN_JSON_URL,
                headers={"Accept": "application/json", "User-Agent": "colab-monitor-plugin"},
                timeout=timeout,
            )
            if resp2.ok:
                data2 = resp2.json()
                ver = str(data2.get("version") or "").strip().lstrip("vV")
                if ver:
                    latest_ver = ver
                    release_url = f"{PLUGIN_REPO_URL}/releases"
                    release_title = f"Colab Monitor v{ver}"
                    source = "github_main"
            else:
                return None, f"HTTP {resp2.status_code}"
        except (requests.RequestException, ValueError) as exc:
            return None, str(exc) or first_err

    if not latest_ver:
        return None, first_err or "未找到远程版本信息"

    payload = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "latest_version": latest_ver,
        "release_url": release_url,
        "release_title": release_title,
        "source": source or "github_main",
    }
    try:
        atomic_write_json(update_cache_path(), payload)
    except OSError as exc:
        logger.debug("Failed saving update cache: %s", exc)
    return payload, None


def trigger_background_update_check() -> None:
    global _update_checking, _update_last_attempt_ts
    now_ts = datetime.now(timezone.utc).timestamp()
    with _update_lock:
        if _update_checking:
            return
        if now_ts - _update_last_attempt_ts < UPDATE_RETRY_COOLDOWN_SEC:
            return
        _update_checking = True
        _update_last_attempt_ts = now_ts

    def _worker() -> None:
        global _update_checking
        try:
            fetch_latest_update(timeout=5.0)
        finally:
            with _update_lock:
                _update_checking = False

    threading.Thread(target=_worker, daemon=True).start()


def collect_update_info(
    settings: dict[str, Any], force_check: bool = False
) -> dict[str, Any]:
    current_ver = get_plugin_version()
    auto_check = bool(settings.get("auto_check_updates", True))
    dismissed_ver = (
        str(settings.get("dismissed_update_version") or "").strip().lstrip("vV") or None
    )

    cached: Optional[dict[str, Any]] = None
    cache_path = update_cache_path()
    if cache_path.exists():
        try:
            raw = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw.get("latest_version"):
                cached = raw
        except (OSError, json.JSONDecodeError):
            cached = None

    err: Optional[str] = None
    if force_check:
        fresh, err = fetch_latest_update(timeout=6.0)
        if fresh is not None:
            cached = fresh
    elif auto_check:
        stale = True
        if cached and cached.get("checked_at"):
            dt = parse_iso_timestamp(str(cached["checked_at"]))
            if dt is not None:
                stale = (datetime.now(timezone.utc) - dt).total_seconds() >= UPDATE_CHECK_TTL_SEC
        if stale:
            trigger_background_update_check()

    latest_ver = str(cached.get("latest_version")).strip().lstrip("vV") if cached else None
    has_update = bool(latest_ver and parse_semver(latest_ver) > parse_semver(current_ver))
    dismissed = bool(
        has_update
        and dismissed_ver
        and parse_semver(dismissed_ver) >= parse_semver(latest_ver)
    )

    return {
        "current_version": current_ver,
        "latest_version": latest_ver,
        "has_update": has_update,
        "dismissed": dismissed,
        "release_url": (cached or {}).get("release_url") or PLUGIN_REPO_URL,
        "release_title": (cached or {}).get("release_title"),
        "checked_at": (cached or {}).get("checked_at"),
        "source": (cached or {}).get("source") or "none",
        "repo_url": PLUGIN_REPO_URL,
        "error": err,
    }

"""Thread-safe atomic settings & cache persistence for Colab Monitor."""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional, TypeVar
from urllib.parse import urlparse

logger = logging.getLogger("colab-monitor.settings")

SERVER_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = SERVER_DIR.parent
DEFAULT_DATA_DIR = Path.home() / ".gemini" / "antigravity" / "plugin_data" / "colab-monitor"

_data_dir: Path = DEFAULT_DATA_DIR
_settings_lock = threading.RLock()

T = TypeVar("T")

ALLOWED_POLL_INTERVALS = (0, 15, 30, 60)
DEFAULT_IDLE_ALERT_MINUTES = 20
MAX_IDLE_ALERT_MINUTES = 1440
DEFAULT_LOW_BALANCE_THRESHOLD = 20.0
MAX_LOW_BALANCE_THRESHOLD = 100000.0
DEFAULT_CONSOLE_HISTORY_LIMIT = 10
MIN_CONSOLE_HISTORY_LIMIT = 1
MAX_CONSOLE_HISTORY_LIMIT = 50
MIN_MONTHLY_GRANT_UNITS = 1
MAX_MONTHLY_GRANT_UNITS = 100000


def set_data_dir(path: Path | str) -> Path:
    """Configure the persistent data directory (thread-safe)."""
    global _data_dir
    with _settings_lock:
        _data_dir = Path(path)
        return _data_dir


def get_data_dir() -> Path:
    with _settings_lock:
        return _data_dir


def settings_path() -> Path:
    return get_data_dir() / "settings.json"


def pricing_cache_path() -> Path:
    return get_data_dir() / "pricing_cache.json"


def update_cache_path() -> Path:
    return get_data_dir() / "update_cache.json"


def atomic_write_json(path: Path, payload: Any) -> None:
    """Atomically write JSON via a sibling temp file + os.replace to prevent corruption."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    tmp_path = path.parent / tmp_name
    serialized = json.dumps(payload, indent=2, ensure_ascii=False)
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            fh.write(serialized)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(tmp_path, path)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def load_settings() -> dict[str, Any]:
    """Read settings.json safely under the settings lock."""
    with _settings_lock:
        path = settings_path()
        if not path.exists():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Failed reading settings from %s: %s", path, exc)
            return {}


def save_settings(data: dict[str, Any]) -> None:
    """Persist settings.json atomically under the settings lock."""
    with _settings_lock:
        atomic_write_json(settings_path(), data)


def update_settings(mutator: Callable[[dict[str, Any]], T]) -> tuple[dict[str, Any], T]:
    """Perform a locked read-modify-write cycle on settings.json."""
    with _settings_lock:
        data = load_settings()
        result = mutator(data)
        save_settings(data)
        return data, result


def parse_iso_timestamp(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def validate_pricing_url(raw: str) -> tuple[Optional[str], Optional[str]]:
    """Validate a custom remote pricing URL.

    Returns `(normalized_value, error_message)`.
    Only empty string (reset), 'off', or valid `https://` URLs are accepted.
    """
    cleaned = (raw or "").strip()
    if not cleaned:
        return None, None
    if cleaned.lower() == "off":
        return "off", None
    parsed = urlparse(cleaned)
    if parsed.scheme == "https" and bool(parsed.netloc):
        return cleaned, None
    return None, "远端费率源需留空、填写 off，或以 https:// 开头"


def collect_preferences(settings: dict[str, Any]) -> dict[str, Any]:
    raw_poll = settings.get("poll_interval_seconds")
    poll_sec = (
        int(raw_poll)
        if isinstance(raw_poll, (int, float)) and int(raw_poll) in ALLOWED_POLL_INTERVALS
        else 15
    )
    default_accel = str(settings.get("default_accelerator") or "CPU").strip().upper() or "CPU"
    auto_check = bool(settings.get("auto_check_updates", True))
    pricing_url = str(settings.get("pricing_url") or "").strip()

    raw_idle = settings.get("idle_alert_minutes")
    if isinstance(raw_idle, (int, float)) and 0 <= int(raw_idle) <= MAX_IDLE_ALERT_MINUTES:
        idle_alert_minutes = int(raw_idle)
    else:
        idle_alert_minutes = DEFAULT_IDLE_ALERT_MINUTES

    raw_low_bal = settings.get("low_balance_threshold")
    if (
        isinstance(raw_low_bal, (int, float))
        and 0.0 <= float(raw_low_bal) <= MAX_LOW_BALANCE_THRESHOLD
    ):
        low_balance_threshold = round(float(raw_low_bal), 2)
    else:
        low_balance_threshold = DEFAULT_LOW_BALANCE_THRESHOLD

    raw_hist_limit = settings.get("console_history_limit")
    if (
        isinstance(raw_hist_limit, (int, float))
        and MIN_CONSOLE_HISTORY_LIMIT <= int(raw_hist_limit) <= MAX_CONSOLE_HISTORY_LIMIT
    ):
        console_history_limit = int(raw_hist_limit)
    else:
        console_history_limit = DEFAULT_CONSOLE_HISTORY_LIMIT

    return {
        "poll_interval_seconds": poll_sec,
        "default_accelerator": default_accel,
        "auto_check_updates": auto_check,
        "pricing_url": pricing_url,
        "idle_alert_minutes": idle_alert_minutes,
        "low_balance_threshold": low_balance_threshold,
        "console_history_limit": console_history_limit,
    }


def get_console_history(settings: dict[str, Any]) -> list[dict[str, Any]]:
    prefs = collect_preferences(settings)
    limit = prefs["console_history_limit"]
    raw = settings.get("console_history")
    if not isinstance(raw, list):
        return []
    cleaned: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, dict) and isinstance(item.get("code"), str):
            cleaned.append(item)
        if len(cleaned) >= limit:
            break
    return cleaned


def append_console_history(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Prepend a console execution entry and trim to the user's configured limit."""
    sanitized = {
        "id": str(entry.get("id") or ""),
        "timestamp": str(entry.get("timestamp") or ""),
        "code": str(entry.get("code") or "")[:4000],
        "session": str(entry.get("session") or ""),
        "hardware": str(entry.get("hardware") or "CPU"),
        "ok": bool(entry.get("ok", True)),
        "elapsed_seconds": entry.get("elapsed_seconds"),
        "output_preview": str(entry.get("output_preview") or "")[:300],
    }

    def _mutate(settings: dict[str, Any]) -> list[dict[str, Any]]:
        limit = collect_preferences(settings)["console_history_limit"]
        existing = get_console_history(settings)
        merged = [sanitized, *existing][:limit]
        settings["console_history"] = merged
        return merged

    _, result = update_settings(_mutate)
    return result

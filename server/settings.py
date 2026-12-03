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
    return {
        "poll_interval_seconds": poll_sec,
        "default_accelerator": default_accel,
        "auto_check_updates": auto_check,
        "pricing_url": pricing_url,
    }

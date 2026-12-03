import argparse
import calendar
import json
import logging
import os
import sys
import threading
from datetime import date, datetime, timedelta, timezone
from importlib import resources
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urljoin

import keyring
import requests
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from mcp import types
from mcp.server.mcpserver import MCPServer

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

SERVER_DIR = Path(__file__).resolve().parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from colab_engine import (  # noqa: E402
    ColabEngine,
    HARDWARE_CATALOG,
    build_colab_web_url,
    hardware_label,
)

logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="%(asctime)s [colab-monitor] %(levelname)s %(message)s",
)
logger = logging.getLogger("colab-monitor")

PLUGIN_ROOT = SERVER_DIR.parent
PLUGIN_MANIFEST_PATH = PLUGIN_ROOT / "plugin.json"
DEFAULT_HTML_PATH = PLUGIN_ROOT / "ui" / "dist" / "dashboard.html"
BUNDLED_PRICING_PATH = PLUGIN_ROOT / "assets" / "pricing_catalog.json"
PLUGIN_REPO_URL = "https://github.com/wanwandegit/antigravity-colab-monitor"
DEFAULT_PRICING_URL = "https://raw.githubusercontent.com/wanwandegit/antigravity-colab-monitor/main/assets/pricing_catalog.json"
UPDATE_RELEASE_API_URL = "https://api.github.com/repos/wanwandegit/antigravity-colab-monitor/releases/latest"
UPDATE_PLUGIN_JSON_URL = "https://raw.githubusercontent.com/wanwandegit/antigravity-colab-monitor/main/plugin.json"
PRICING_AUTO_REFRESH_TTL_SEC = 12 * 3600
PRICING_RETRY_COOLDOWN_SEC = 10 * 60
UPDATE_CHECK_TTL_SEC = 12 * 3600
UPDATE_RETRY_COOLDOWN_SEC = 10 * 60
DEFAULT_DATA_DIR = Path.home() / ".gemini" / "antigravity" / "plugin_data" / "colab-monitor"
APP_URI = "ui://colab-monitor/dashboard.html"

mcp = MCPServer("colab-monitor")

_data_dir: Path = DEFAULT_DATA_DIR
_auth_lock = threading.Lock()
_pending_flow: Optional[InstalledAppFlow] = None
_cached_email: Optional[str] = None
_cached_token_prefix: Optional[str] = None
_pricing_lock = threading.Lock()
_pricing_refreshing = False
_pricing_last_attempt_ts: float = 0.0
_update_lock = threading.Lock()
_update_checking = False
_update_last_attempt_ts: float = 0.0


def _get_data_dir() -> Path:
    return _data_dir


def _settings_path() -> Path:
    return _data_dir / "settings.json"


def _pricing_cache_path() -> Path:
    return _data_dir / "pricing_cache.json"


def _update_cache_path() -> Path:
    return _data_dir / "update_cache.json"


def _get_plugin_version() -> str:
    try:
        if PLUGIN_MANIFEST_PATH.exists():
            data = json.loads(PLUGIN_MANIFEST_PATH.read_text(encoding="utf-8"))
            ver = str(data.get("version") or "").strip().lstrip("vV")
            if ver:
                return ver
    except Exception:
        pass
    return "0.4.0"


def _parse_semver(version_str: Optional[str]) -> tuple[int, ...]:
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


def _fetch_latest_update(timeout: float = 5.0) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    """Query GitHub Releases API first, falling back to raw main/plugin.json (no API rate limit)."""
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
    except Exception as exc:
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
        except Exception as exc:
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
        cache_path = _update_cache_path()
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    except Exception as exc:
        logger.debug("Failed saving update cache: %s", exc)
    return payload, None


def _trigger_background_update_check() -> None:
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
            _fetch_latest_update(timeout=5.0)
        finally:
            with _update_lock:
                _update_checking = False

    threading.Thread(target=_worker, daemon=True).start()


def _collect_update_info(
    settings: dict[str, Any], force_check: bool = False
) -> dict[str, Any]:
    current_ver = _get_plugin_version()
    auto_check = bool(settings.get("auto_check_updates", True))
    dismissed_ver = str(settings.get("dismissed_update_version") or "").strip().lstrip("vV") or None

    cached: Optional[dict[str, Any]] = None
    cache_path = _update_cache_path()
    if cache_path.exists():
        try:
            raw = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw.get("latest_version"):
                cached = raw
        except Exception:
            cached = None

    err: Optional[str] = None
    if force_check:
        fresh, err = _fetch_latest_update(timeout=6.0)
        if fresh is not None:
            cached = fresh
    elif auto_check:
        stale = True
        if cached and cached.get("checked_at"):
            dt = _parse_iso_timestamp(str(cached["checked_at"]))
            if dt is not None:
                stale = (datetime.now(timezone.utc) - dt).total_seconds() >= UPDATE_CHECK_TTL_SEC
        if stale:
            _trigger_background_update_check()

    latest_ver = str(cached.get("latest_version")).strip().lstrip("vV") if cached else None
    has_update = bool(
        latest_ver and _parse_semver(latest_ver) > _parse_semver(current_ver)
    )
    dismissed = bool(has_update and dismissed_ver and _parse_semver(dismissed_ver) >= _parse_semver(latest_ver))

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


def _collect_preferences(settings: dict[str, Any]) -> dict[str, Any]:
    raw_poll = settings.get("poll_interval_seconds")
    poll_sec = int(raw_poll) if isinstance(raw_poll, (int, float)) and int(raw_poll) in (0, 15, 30, 60) else 15
    default_accel = str(settings.get("default_accelerator") or "CPU").strip().upper() or "CPU"
    auto_check = bool(settings.get("auto_check_updates", True))
    pricing_url = str(settings.get("pricing_url") or "").strip()
    return {
        "poll_interval_seconds": poll_sec,
        "default_accelerator": default_accel,
        "auto_check_updates": auto_check,
        "pricing_url": pricing_url,
    }


def _load_bundled_pricing() -> dict[str, Any]:
    if BUNDLED_PRICING_PATH.exists():
        try:
            data = json.loads(BUNDLED_PRICING_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("models"), dict):
                return data
        except Exception as exc:
            logger.warning("Failed reading bundled pricing catalog: %s", exc)
    return {
        "schema_version": 1,
        "updated_at": None,
        "usd_per_cu_approx": 0.10,
        "models": HARDWARE_CATALOG,
    }


def _get_pricing_url() -> Optional[str]:
    override = os.environ.get("COLAB_MONITOR_PRICING_URL")
    if override is None:
        try:
            saved = str(_load_settings().get("pricing_url") or "").strip()
            if saved:
                override = saved
        except Exception:
            pass
    if override is not None:
        cleaned = override.strip()
        if not cleaned or cleaned.lower() in ("off", "none", "false", "0"):
            return None
        return cleaned
    return DEFAULT_PRICING_URL


def _fetch_remote_pricing(timeout: float = 5.0) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    url = _get_pricing_url()
    if not url:
        return None, None
    try:
        resp = requests.get(
            url,
            headers={"Accept": "application/json", "User-Agent": "colab-monitor-plugin"},
            timeout=timeout,
        )
        if not resp.ok:
            return None, f"HTTP {resp.status_code}"
        data = resp.json()
        if not isinstance(data, dict) or not isinstance(data.get("models"), dict):
            return None, "invalid pricing catalog schema"
        cache_payload = {
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "source_url": url,
            "catalog": data,
        }
        cache_path = _pricing_cache_path()
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(
            json.dumps(cache_payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return cache_payload, None
    except Exception as exc:
        logger.debug("Remote pricing fetch failed: %s", exc)
        return None, str(exc)


def _trigger_background_pricing_refresh() -> None:
    global _pricing_refreshing, _pricing_last_attempt_ts
    now_ts = datetime.now(timezone.utc).timestamp()
    with _pricing_lock:
        if _pricing_refreshing:
            return
        if now_ts - _pricing_last_attempt_ts < PRICING_RETRY_COOLDOWN_SEC:
            return
        _pricing_refreshing = True
        _pricing_last_attempt_ts = now_ts

    def _worker() -> None:
        global _pricing_refreshing
        try:
            _fetch_remote_pricing(timeout=5.0)
        finally:
            with _pricing_lock:
                _pricing_refreshing = False

    threading.Thread(target=_worker, daemon=True).start()


def _load_pricing_catalog(
    force_remote: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return `(catalog_dict, pricing_meta)` using remote cache (12h auto-TTL) + bundled fallback."""
    bundled = _load_bundled_pricing()
    cache_path = _pricing_cache_path()
    sync_error: Optional[str] = None

    cached_payload: Optional[dict[str, Any]] = None
    if cache_path.exists():
        try:
            raw = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("catalog", {}).get("models"), dict):
                cached_payload = raw
        except Exception:
            cached_payload = None

    if force_remote:
        fresh, err = _fetch_remote_pricing(timeout=6.0)
        if fresh is not None:
            cached_payload = fresh
        else:
            sync_error = err
    else:
        stale = True
        if cached_payload and cached_payload.get("fetched_at"):
            dt = _parse_iso_timestamp(str(cached_payload["fetched_at"]))
            if dt is not None:
                age = (datetime.now(timezone.utc) - dt).total_seconds()
                stale = age >= PRICING_AUTO_REFRESH_TTL_SEC
        if stale and _get_pricing_url():
            _trigger_background_pricing_refresh()

    if cached_payload and isinstance(cached_payload.get("catalog"), dict):
        remote_cat = cached_payload["catalog"]
        # Merge bundled models as baseline so remote overrides/adds cleanly
        merged_models = {**bundled.get("models", {}), **remote_cat.get("models", {})}
        catalog = {**bundled, **remote_cat, "models": merged_models}
        meta = {
            "source": "remote",
            "catalog_updated_at": remote_cat.get("updated_at") or bundled.get("updated_at"),
            "last_synced_at": cached_payload.get("fetched_at"),
            "auto_refresh_hours": int(PRICING_AUTO_REFRESH_TTL_SEC // 3600),
            "usd_per_cu_approx": catalog.get("usd_per_cu_approx", 0.10),
            "sync_error": sync_error,
        }
        return catalog, meta

    meta = {
        "source": "bundled",
        "catalog_updated_at": bundled.get("updated_at"),
        "last_synced_at": None,
        "auto_refresh_hours": int(PRICING_AUTO_REFRESH_TTL_SEC // 3600),
        "usd_per_cu_approx": bundled.get("usd_per_cu_approx", 0.10),
        "sync_error": sync_error,
    }
    return bundled, meta


def _observe_live_rate(
    settings: dict[str, Any],
    assignments_data: list[dict[str, Any]],
    rate_hourly: Optional[float],
) -> None:
    """Auto-calibrate real CU/hr billing rate from /tun/m/ccu-info when exactly 1 runtime is active."""
    if rate_hourly is None or len(assignments_data) != 1:
        return
    a = assignments_data[0]
    hw = str(a.get("hardware") or "CPU").upper()
    shape = str(a.get("shape") or "Standard")
    # Fresh GPU/TPU VMs can briefly report 0.00/hr before billing starts; avoid recording bogus 0 for GPUs/TPUs
    if rate_hourly <= 0 and hw != "CPU":
        return

    observed = dict(settings.get("observed_rates") or {})
    key = f"{hw}:{shape}"
    prev = observed.get(key) or {}
    new_val = round(float(rate_hourly), 2)
    now_iso = datetime.now(timezone.utc).isoformat()
    observed[key] = {
        "rate": new_val,
        "hardware": hw,
        "shape": shape,
        "observed_at": now_iso,
    }
    if prev.get("rate") != new_val or not prev.get("observed_at"):
        settings["observed_rates"] = observed
        try:
            _save_settings(settings)
        except Exception as exc:
            logger.debug("Failed saving observed rate: %s", exc)


def _build_merged_catalog(
    catalog: dict[str, Any],
    catalog_source: str,
    settings: dict[str, Any],
    eligible_gpus: list[str],
    ineligible_gpus: list[str],
    eligible_tpus: list[str],
) -> tuple[dict[str, dict[str, Any]], int]:
    """Merge reference pricing catalog + live Colab accelerator eligibility + live observed rates."""
    raw_models = catalog.get("models") or {}
    observed = settings.get("observed_rates") or {}
    merged: dict[str, dict[str, Any]] = {}

    elig_gpu_set = {g.upper() for g in eligible_gpus}
    inelig_gpu_set = {g.upper() for g in ineligible_gpus}
    elig_tpu_set = {t.upper() for t in eligible_tpus}
    has_live_eligibility = bool(elig_gpu_set or inelig_gpu_set or elig_tpu_set)

    # Collect all model keys (known + any newly added live Colab GPU/TPU!)
    all_keys: list[str] = ["CPU"]
    for k in raw_models.keys():
        ku = str(k).upper()
        if ku not in all_keys:
            all_keys.append(ku)
    for g in [*eligible_gpus, *ineligible_gpus]:
        gu = str(g).upper()
        if gu not in all_keys:
            all_keys.append(gu)
    for t in eligible_tpus:
        tu = str(t).upper()
        if tu not in all_keys:
            all_keys.append(tu)

    for key in all_keys:
        base = dict(raw_models.get(key) or {})
        is_tpu = key in elig_tpu_set or base.get("category") == "tpu" or key.startswith("V5") or key.startswith("V6")
        category = "cpu" if key == "CPU" else ("tpu" if is_tpu else "gpu")

        supports_hm = bool(base.get("supports_high_mem", True))
        rate_std = base.get("rate_standard")
        rate_hm = base.get("rate_high_mem")
        rate_std_src = catalog_source if rate_std is not None else "unknown"
        rate_hm_src = catalog_source if rate_hm is not None else "unknown"
        obs_at: Optional[str] = None

        obs_std = observed.get(f"{key}:Standard")
        if isinstance(obs_std, dict) and obs_std.get("rate") is not None:
            rate_std = float(obs_std["rate"])
            rate_std_src = "live"
            obs_at = obs_std.get("observed_at")

        obs_hm = observed.get(f"{key}:High-RAM")
        if isinstance(obs_hm, dict) and obs_hm.get("rate") is not None:
            if supports_hm:
                rate_hm = float(obs_hm["rate"])
                rate_hm_src = "live"
            else:
                rate_std = float(obs_hm["rate"])
                rate_std_src = "live"
            obs_at = obs_hm.get("observed_at") or obs_at

        if key == "CPU":
            eligible = True
        elif has_live_eligibility:
            eligible = (key in elig_gpu_set) or (key in elig_tpu_set)
        else:
            eligible = True

        merged[key] = {
            "category": category,
            "vram": base.get("vram") or ("无 GPU" if key == "CPU" else "以实时检测为准"),
            "ram_standard": base.get("ram_standard") or "Standard",
            "ram_high_mem": base.get("ram_high_mem"),
            "supports_high_mem": supports_hm,
            "rate_standard": round(float(rate_std), 2) if rate_std is not None else None,
            "rate_high_mem": round(float(rate_hm), 2) if rate_hm is not None else None,
            "rate_standard_source": rate_std_src,
            "rate_high_mem_source": rate_hm_src,
            "rate_observed_at": obs_at,
            "eligible": eligible,
            "note": base.get("note") or ("Colab 新增机型，运行后将自动记录实测费率" if not base else ""),
        }

    return merged, len(observed)


def _load_settings() -> dict[str, Any]:
    path = _settings_path()
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Failed reading settings: %s", exc)
        return {}


def _save_settings(data: dict[str, Any]) -> None:
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _compute_renewal_info(settings: dict[str, Any]) -> dict[str, Any]:
    billing_day = settings.get("billing_day")
    monthly_grant = int(settings.get("monthly_grant_units") or 200)
    source = settings.get("billing_day_source")
    last_grant_at = settings.get("last_grant_detected_at")
    last_grant_delta = settings.get("last_grant_delta")
    if not isinstance(billing_day, int) or billing_day < 1 or billing_day > 31:
        return {
            "billing_day": None,
            "billing_day_source": None,
            "monthly_grant_units": monthly_grant,
            "next_renewal_date": None,
            "days_until_renewal": None,
            "last_grant_detected_at": last_grant_at,
            "last_grant_delta": last_grant_delta,
        }
    today = date.today()
    y, m = today.year, today.month
    last_day_this_month = calendar.monthrange(y, m)[1]
    candidate = date(y, m, min(billing_day, last_day_this_month))
    if candidate <= today:
        if m == 12:
            y, m = y + 1, 1
        else:
            m += 1
        last_day_next = calendar.monthrange(y, m)[1]
        candidate = date(y, m, min(billing_day, last_day_next))
    days_left = (candidate - today).days
    return {
        "billing_day": billing_day,
        "billing_day_source": source or "manual",
        "monthly_grant_units": monthly_grant,
        "next_renewal_date": candidate.isoformat(),
        "days_until_renewal": days_left,
        "last_grant_detected_at": last_grant_at,
        "last_grant_delta": last_grant_delta,
    }


CU_EXPIRY_DAYS = 90
GRANT_DETECT_THRESHOLD_CU = 50.0


def _recent_monthly_grant_dates(billing_day: int, today: date) -> list[date]:
    """Return monthly grant dates on `billing_day` within the past CU_EXPIRY_DAYS (newest first)."""
    dates: list[date] = []
    y, m = today.year, today.month
    for _ in range(5):
        last_day = calendar.monthrange(y, m)[1]
        cand = date(y, m, min(billing_day, last_day))
        if cand <= today and (cand + timedelta(days=CU_EXPIRY_DAYS)) >= today:
            dates.append(cand)
        if m == 1:
            y, m = y - 1, 12
        else:
            m -= 1
    dates.sort(reverse=True)
    return dates


def _compute_expiring_info(
    settings: dict[str, Any], current_balance: Optional[float]
) -> Optional[dict[str, Any]]:
    """Estimate the soonest-expiring compute-unit batch using Google Colab's 90-day FIFO rule.

    Colab consumes oldest units first (FIFO), so remaining balance sits in the newest
    non-expired grant batches. Returns None if balance <= 0 or no grant schedule/history exists.
    """
    if current_balance is None or current_balance <= 0.01:
        return None

    today = date.today()
    monthly_grant = int(settings.get("monthly_grant_units") or 200)
    billing_day = settings.get("billing_day")

    # 1. Load non-expired recorded batches (auto-detected or manually recorded)
    recorded: list[dict[str, Any]] = []
    for raw in settings.get("grant_batches") or []:
        try:
            g_date = date.fromisoformat(str(raw.get("date")))
            amt = float(raw.get("amount", 0.0))
            if amt <= 0:
                continue
            exp_raw = raw.get("expires_at")
            exp_date = (
                date.fromisoformat(str(exp_raw))
                if exp_raw
                else (g_date + timedelta(days=CU_EXPIRY_DAYS))
            )
            if exp_date >= today:
                recorded.append(
                    {
                        "granted_at": g_date,
                        "expires_at": exp_date,
                        "amount": amt,
                        "source": raw.get("source") or "recorded",
                    }
                )
        except Exception:
            continue

    recorded.sort(key=lambda b: b["granted_at"], reverse=True)
    recorded_total = sum(b["amount"] for b in recorded)

    batches: list[dict[str, Any]] = []
    overall_source = "estimated"

    if recorded and recorded_total >= current_balance * 0.99:
        batches = recorded
        overall_source = "recorded"
    elif isinstance(billing_day, int) and 1 <= billing_day <= 31:
        batches = list(recorded)
        for g_date in _recent_monthly_grant_dates(billing_day, today):
            if any(abs((b["granted_at"] - g_date).days) <= 2 for b in batches):
                continue
            batches.append(
                {
                    "granted_at": g_date,
                    "expires_at": g_date + timedelta(days=CU_EXPIRY_DAYS),
                    "amount": float(monthly_grant),
                    "source": "estimated",
                }
            )
        batches.sort(key=lambda b: b["granted_at"], reverse=True)
        overall_source = "estimated"
    elif recorded:
        batches = recorded
        overall_source = "recorded"
    else:
        return None

    if not batches:
        return None

    # FIFO consumption => allocate remaining balance from newest batch backward
    rem = float(current_balance)
    allocated: list[dict[str, Any]] = []
    for b in batches:
        if rem <= 0.005:
            break
        take = min(rem, float(b["amount"]))
        allocated.append({**b, "remaining": take})
        rem -= take

    # If balance exceeds known batch sums (e.g. extra Pay-As-You-Go units), attach surplus
    # conservatively to the oldest active batch so expiry isn't understated.
    if rem > 0.01 and allocated:
        allocated[-1]["remaining"] += rem

    # Sort soonest-expiring first
    allocated.sort(key=lambda b: b["expires_at"])
    soonest = allocated[0]
    days_left = max(0, (soonest["expires_at"] - today).days)

    return {
        "units": round(soonest["remaining"], 2),
        "granted_at": soonest["granted_at"].isoformat(),
        "expires_at": soonest["expires_at"].isoformat(),
        "days_until_expiry": days_left,
        "expiry_window_days": CU_EXPIRY_DAYS,
        "source": overall_source,
        "batches": [
            {
                "granted_at": b["granted_at"].isoformat(),
                "expires_at": b["expires_at"].isoformat(),
                "days_until_expiry": max(0, (b["expires_at"] - today).days),
                "remaining_units": round(b["remaining"], 2),
                "source": b["source"],
            }
            for b in allocated
        ],
    }


def _update_balance_tracking(
    settings: dict[str, Any], current_balance: float
) -> Optional[str]:
    prev_balance = settings.get("last_seen_balance")
    changed = False
    grant_notice: Optional[str] = None

    if isinstance(prev_balance, (int, float)):
        delta = round(current_balance - float(prev_balance), 2)
        if delta >= GRANT_DETECT_THRESHOLD_CU:
            today = date.today()
            settings["billing_day"] = today.day
            settings["billing_day_source"] = "auto"
            settings["last_grant_detected_at"] = today.isoformat()
            settings["last_grant_delta"] = delta

            # Record real grant batch in local ledger for exact 90-day expiry tracking
            batches = list(settings.get("grant_batches") or [])
            exp_date = today + timedelta(days=CU_EXPIRY_DAYS)
            batches.append(
                {
                    "date": today.isoformat(),
                    "amount": delta,
                    "expires_at": exp_date.isoformat(),
                    "source": "auto",
                }
            )
            cutoff = today - timedelta(days=CU_EXPIRY_DAYS + 30)
            kept = []
            for item in batches:
                try:
                    if date.fromisoformat(str(item.get("date"))) >= cutoff:
                        kept.append(item)
                except Exception:
                    pass
            settings["grant_batches"] = kept

            changed = True
            grant_notice = (
                f"检测到计算单元到账 (+{delta:.2f} CU)，已记录发放日为每月 {today.day} 日（{exp_date.isoformat()} 过期）"
            )
            logger.info("Auto-detected compute unit grant: +%s CU on %s", delta, today)

    if prev_balance is None or abs(current_balance - float(prev_balance)) >= 0.01:
        settings["last_seen_balance"] = round(current_balance, 2)
        changed = True

    if changed:
        try:
            _save_settings(settings)
        except Exception as exc:
            logger.warning("Failed persisting balance tracking: %s", exc)

    return grant_notice


def _load_oauth_client_config() -> dict[str, Any]:
    override_path = os.path.expanduser("~/.colab-cli-oauth-config.json")
    if os.path.exists(override_path):
        with open(override_path, "r", encoding="utf-8") as f:
            return json.load(f)
    config_res = resources.files("colab_cli").joinpath("oauth_config.json")
    if config_res.is_file():
        return json.loads(config_res.read_text(encoding="utf-8"))
    raise FileNotFoundError("Could not find Colab OAuth client configuration.")


def _load_credentials_silent() -> tuple[Optional[Credentials], Optional[str]]:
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


engine = ColabEngine(
    get_credentials=_load_credentials_silent,
    get_data_dir=_get_data_dir,
    load_settings=_load_settings,
    save_settings=_save_settings,
)


def _get_user_email(creds: Credentials) -> Optional[str]:
    global _cached_email, _cached_token_prefix
    token = creds.token or ""
    prefix = token[:24]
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
                _cached_email = email
                _cached_token_prefix = prefix
                return email
    except Exception as exc:
        logger.debug("Userinfo fetch failed: %s", exc)
    return _cached_email


def _fetch_raw_ccu_info(session: AuthorizedSession) -> dict[str, Any]:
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


def _collect_colab_cloud(
    force_pricing_refresh: bool = False,
) -> tuple[dict[str, Any], Optional[str]]:
    settings = _load_settings()
    renewal = _compute_renewal_info(settings)
    base_catalog, pricing_meta = _load_pricing_catalog(
        force_remote=force_pricing_refresh
    )

    creds, auth_error = _load_credentials_silent()
    if creds is None:
        merged_catalog, obs_count = _build_merged_catalog(
            base_catalog, pricing_meta["source"], settings, [], [], []
        )
        pricing_meta["observed_count"] = obs_count
        return {
            "authenticated": False,
            "direct_mode": True,
            "email": None,
            "error": auth_error,
            "usage": None,
            "eligible_gpus": [],
            "ineligible_gpus": [],
            "eligible_tpus": [],
            "renewal": renewal,
            "hardware_catalog": merged_catalog,
            "pricing_meta": pricing_meta,
            "assignments": [],
        }, None

    email = _get_user_email(creds)
    session = AuthorizedSession(creds)
    client = Client(Prod(), session)

    usage_data: Optional[dict[str, Any]] = None
    eligible_gpus: list[str] = []
    ineligible_gpus: list[str] = []
    eligible_tpus: list[str] = []
    assignments_data: list[dict[str, Any]] = []
    errors: list[str] = []
    auto_notice: Optional[str] = None

    try:
        raw_ccu = _fetch_raw_ccu_info(session)
        balance = round(float(raw_ccu.get("currentBalance", 0.0)), 2)
        rate = round(float(raw_ccu.get("consumptionRateHourly", 0.0)), 2)
        assignments_count = int(raw_ccu.get("assignmentsCount", 0))
        est_hours = round(balance / rate, 1) if rate > 0 else None
        usage_data = {
            "balance": balance,
            "rate_hourly": rate,
            "assignments_count": assignments_count,
            "estimated_hours_remaining": est_hours,
        }
        eligible_gpus = list(raw_ccu.get("eligibleGpus") or [])
        ineligible_gpus = list(raw_ccu.get("ineligibleGpus") or [])
        eligible_tpus = list(raw_ccu.get("eligibleTpus") or [])
        auto_notice = _update_balance_tracking(settings, balance)
        renewal = _compute_renewal_info(settings)
        renewal["next_expiring"] = _compute_expiring_info(settings, balance)
    except Exception as exc:
        logger.warning("Failed fetching Colab CCU info: %s", exc)
        errors.append(f"用量查询失败: {exc}")

    local_by_endpoint = {}
    try:
        local_sessions = StateStore().list()
        local_by_endpoint = {s.endpoint: s for s in local_sessions.values()}
    except Exception as exc:
        logger.debug("Failed reading local colab-cli store: %s", exc)

    try:
        assignments = client.list_assignments()
        active_eps = {a.endpoint for a in assignments}
        engine.prune_specs_cache(active_eps)
        for a in assignments:
            hw_label = hardware_label(a.accelerator.value)
            local = local_by_endpoint.get(a.endpoint)
            if local and local.running:
                kernel_status = "busy"
            elif local and local.kernel_id:
                kernel_status = "idle"
            else:
                kernel_status = "ready"

            last_exec_str = None
            if local and local.last_execution:
                src, _, ts = local.last_execution
                last_exec_str = f"{src} @ {ts}"

            assignments_data.append(
                {
                    "endpoint": a.endpoint,
                    "name": local.name if local else None,
                    "hardware": hw_label,
                    "variant": a.variant.name,
                    "shape": shape_display_label(a.machine_shape),
                    "proxy_url": a.runtime_proxy_info.url,
                    "web_url": build_colab_web_url(a.endpoint),
                    "token_expires_in_seconds": int(
                        a.runtime_proxy_info.token_expires_in_seconds
                    ),
                    "kernel_id": local.kernel_id if local else None,
                    "kernel_status": kernel_status,
                    "running_task": local.running if local else None,
                    "last_execution": last_exec_str,
                    "specs": engine.get_cached_specs(a.endpoint),
                }
            )
    except Exception as exc:
        logger.warning("Failed listing Colab assignments: %s", exc)
        errors.append(f"实例列表查询失败: {exc}")

    # Auto-calibrate exact CU/hr rate whenever exactly 1 runtime is running
    if usage_data is not None:
        _observe_live_rate(settings, assignments_data, usage_data.get("rate_hourly"))

    merged_catalog, obs_count = _build_merged_catalog(
        base_catalog,
        pricing_meta["source"],
        settings,
        eligible_gpus,
        ineligible_gpus,
        eligible_tpus,
    )
    pricing_meta["observed_count"] = obs_count
    pricing_meta["models_synced_at"] = datetime.now(timezone.utc).isoformat()

    for item in assignments_data:
        hw = item["hardware"]
        cat = merged_catalog.get(hw)
        item["estimated_specs"] = cat
        if cat:
            use_hm = item["shape"] == "High-RAM" and cat.get("supports_high_mem") and cat.get("rate_high_mem") is not None
            item["rate_hourly"] = cat["rate_high_mem"] if use_hm else cat.get("rate_standard")
            item["rate_source"] = cat["rate_high_mem_source"] if use_hm else cat.get("rate_standard_source")

    return {
        "authenticated": True,
        "direct_mode": True,
        "email": email,
        "error": "; ".join(errors) if errors else None,
        "usage": usage_data,
        "eligible_gpus": eligible_gpus,
        "ineligible_gpus": ineligible_gpus,
        "eligible_tpus": eligible_tpus,
        "renewal": renewal,
        "hardware_catalog": merged_catalog,
        "pricing_meta": pricing_meta,
        "assignments": assignments_data,
    }, auto_notice


def _parse_iso_timestamp(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return None


def _collect_snapshot(
    notice: Optional[str] = None,
    force_pricing_refresh: bool = False,
    force_update_check: bool = False,
) -> dict[str, Any]:
    cloud, auto_notice = _collect_colab_cloud(
        force_pricing_refresh=force_pricing_refresh
    )
    settings = _load_settings()
    update_info = _collect_update_info(settings, force_check=force_update_check)
    prefs = _collect_preferences(settings)
    final_notice = notice or auto_notice
    return {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "cloud": cloud,
        "preferences": prefs,
        "update": update_info,
        "notice": final_notice,
    }


def _format_summary(snapshot: dict[str, Any]) -> str:
    cloud = snapshot["cloud"]
    lines: list[str] = ["Colab Monitor Status:"]
    if cloud["authenticated"]:
        email = cloud.get("email") or "已登录"
        lines.append(f"- Google Account: {email}")
        usage = cloud.get("usage")
        if usage:
            est = (
                f" (~{usage['estimated_hours_remaining']}h remaining)"
                if usage.get("estimated_hours_remaining") is not None
                else ""
            )
            lines.append(
                f"- Compute Units: {usage['balance']:.2f} CU | Rate: {usage['rate_hourly']:.2f}/hr{est} | Active: {usage['assignments_count']}"
            )
        renewal = cloud.get("renewal") or {}
        if renewal.get("next_renewal_date"):
            lines.append(
                f"- Next Monthly Grant: {renewal['next_renewal_date']} (in {renewal['days_until_renewal']} days; day {renewal['billing_day']} of month, +{renewal.get('monthly_grant_units', 200)} CU)"
            )
        exp = renewal.get("next_expiring")
        if exp:
            src_tag = "recorded" if exp.get("source") == "recorded" else "estimated via 90-day FIFO"
            lines.append(
                f"- Soonest Expiring Units: {exp['units']:.2f} CU on {exp['expires_at']} (in {exp['days_until_expiry']} days; {src_tag})"
            )
        if cloud.get("eligible_gpus") or cloud.get("eligible_tpus"):
            lines.append(
                f"- Eligible Accelerators: GPUs={cloud.get('eligible_gpus')}, TPUs={cloud.get('eligible_tpus')}"
            )
        assignments = cloud.get("assignments") or []
        if assignments:
            for a in assignments:
                label = f"{a['name']} " if a.get("name") else ""
                kstat = a.get("kernel_status", "ready")
                spec_bits: list[str] = []
                sp = a.get("specs") or {}
                if sp.get("gpu_name") and sp.get("gpu_vram_total_gb") is not None:
                    spec_bits.append(
                        f"GPU={sp['gpu_name']} ({sp.get('gpu_vram_used_gb', 0)}/{sp['gpu_vram_total_gb']} GB VRAM)"
                    )
                if sp.get("ram_total_gb") is not None:
                    spec_bits.append(
                        f"RAM={sp.get('ram_used_gb', 0)}/{sp['ram_total_gb']} GB"
                    )
                if sp.get("cpu_count") is not None:
                    spec_bits.append(f"{sp['cpu_count']} vCPU")
                if sp.get("disk_total_gb") is not None:
                    spec_bits.append(
                        f"Disk={sp.get('disk_used_gb', 0)}/{sp['disk_total_gb']} GB"
                    )
                spec_str = f" | {'; '.join(spec_bits)}" if spec_bits else ""
                lines.append(
                    f"  - Runtime {label}({a['hardware']} / {a['shape']} | kernel={kstat}{spec_str}): {a['endpoint']}"
                )
        else:
            lines.append(
                "- Cloud Runtimes: None active (calling run_colab_code / run_colab_notebook will auto-provision one)"
            )
        if cloud.get("error"):
            lines.append(f"- Cloud Warning: {cloud['error']}")
    else:
        lines.append(
            "- Google Account: Not signed in yet (open Colab Monitor panel to sign in with Google OAuth)."
        )

    if snapshot.get("notice"):
        lines.append(f"- Notice: {snapshot['notice']}")
    return "\n".join(lines)


def _format_exec_summary(res: dict[str, Any]) -> str:
    status = "OK" if res.get("ok") else "ERROR"
    meta_flags = []
    if res.get("auto_created"):
        meta_flags.append("auto-created")
    if res.get("auto_stopped"):
        meta_flags.append("auto-stopped")
    flag_str = f" [{', '.join(meta_flags)}]" if meta_flags else ""

    lines = [
        f"Colab Direct Execution ({status}) | Session: {res.get('session')} "
        f"({res.get('hardware')} / {res.get('shape')}) | {res.get('elapsed_seconds')}s{flag_str}"
    ]
    if "exit_code" in res:
        lines.append(f"Exit Code: {res['exit_code']}")
    if res.get("stdout"):
        lines.append(f"\n--- stdout ---\n{res['stdout']}")
    if res.get("display"):
        lines.append(f"\n--- display ---\n{res['display']}")
    if res.get("stderr"):
        lines.append(f"\n--- stderr ---\n{res['stderr']}")
    if res.get("images"):
        lines.append("\n--- saved images ---")
        for img in res["images"]:
            lines.append(f"- {img}")
    if res.get("errors"):
        lines.append("\n--- error ---")
        for err in res["errors"]:
            tb = err.get("traceback")
            if tb:
                lines.append(tb)
            else:
                lines.append(f"{err.get('ename')}: {err.get('evalue')}")
    return "\n".join(lines)


def _format_notebook_summary(res: dict[str, Any]) -> str:
    status = "OK" if res.get("ok") else "ERROR"
    lines = [
        f"Colab Notebook Execution ({status}) | {res.get('executed_cells')}/{res.get('total_code_cells')} code cells "
        f"| Session: {res.get('session')} ({res.get('hardware')}) | {res.get('elapsed_seconds')}s",
        f"Saved notebook with outputs: {res.get('saved_path')}",
    ]
    for c in res.get("cells") or []:
        c_status = "OK" if c["ok"] else "ERROR"
        title = f" ({c['title']})" if c.get("title") else ""
        lines.append(f"\n[Cell {c['cell_index']}{title}] {c_status}")
        if c.get("stdout"):
            lines.append(c["stdout"].rstrip())
        if c.get("display"):
            lines.append(c["display"].rstrip())
        if c.get("stderr"):
            lines.append(f"[stderr] {c['stderr'].rstrip()}")
        if c.get("images"):
            lines.append(f"[images] {', '.join(c['images'])}")
        if c.get("errors"):
            for err in c["errors"]:
                lines.append(err.get("traceback") or f"{err.get('ename')}: {err.get('evalue')}")
    return "\n".join(lines)


def _tool_result(snapshot: dict[str, Any]) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=_format_summary(snapshot))],
        structuredContent=snapshot,
    )


def _error_result(message: str) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=message)],
        structuredContent={"ok": False, "error": message},
        isError=True,
    )


PANE_META = {
    "ui": {"resourceUri": APP_URI},
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "Colab Monitor"},
            {"type": "global", "title": "Colab Monitor"},
        ]
    },
}

MODEL_AND_APP_META = {"ui": {"visibility": ["model", "app"]}}
APP_ONLY_META = {"ui": {"visibility": ["app"]}}


@mcp.resource(
    APP_URI,
    name="Colab Monitor Dashboard",
    mime_type="text/html;profile=mcp-app",
    meta={"ui": {"prefersBorder": False}},
)
def dashboard_html() -> str:
    html_path = Path(os.environ.get("COLAB_MONITOR_APP_HTML", str(DEFAULT_HTML_PATH)))
    if not html_path.exists():
        return "<html><body><p>Colab Monitor UI bundle not found.</p></body></html>"
    return html_path.read_text(encoding="utf-8")


@mcp.tool(
    name="open_colab_monitor",
    title="Colab Monitor",
    description="Open the standalone Google Colab Monitor & Direct Workbench dashboard showing Compute Units balance, hourly burn rate, monthly renewal countdown, active cloud runtimes, create/stop/restart controls, and built-in direct code execution console (no VS Code required).",
    meta=PANE_META,
)
def open_colab_monitor() -> types.CallToolResult:
    return _tool_result(_collect_snapshot())


@mcp.tool(
    name="get_colab_status",
    title="Get Colab Status",
    description="Fetch live Google Colab Compute Units balance, burn rate, eligible GPUs/TPUs, per-model billing rates, monthly renewal info, and active cloud runtimes (with kernel state). Works completely without VS Code.",
    meta=MODEL_AND_APP_META,
)
def get_colab_status() -> types.CallToolResult:
    return _tool_result(_collect_snapshot())


@mcp.tool(
    name="refresh_colab_pricing",
    title="Refresh Colab Models & Pricing",
    description="Immediately refresh Google Colab's live eligible/ineligible GPU & TPU list, auto-calibrate active runtime CU/hr rate, and sync the latest remote per-model billing catalog.",
    meta=MODEL_AND_APP_META,
)
def refresh_colab_pricing() -> types.CallToolResult:
    snap = _collect_snapshot(force_pricing_refresh=True)
    pm = snap["cloud"].get("pricing_meta") or {}
    if pm.get("sync_error"):
        snap["notice"] = f"已刷新 Colab 实时机型列表（远端费率表暂不可达，已使用本地费率：{pm['sync_error']}）"
    else:
        src_label = "远端最新费率表" if pm.get("source") == "remote" else "内置参考费率"
        obs = pm.get("observed_count") or 0
        obs_str = f" + {obs} 项实测费率" if obs > 0 else ""
        snap["notice"] = f"已刷新实时机型与计费信息（{src_label}{obs_str}）"
    return _tool_result(snap)


@mcp.tool(
    name="check_colab_monitor_update",
    title="Check Colab Monitor Plugin Update",
    description="Check GitHub for a newer release or version of the Colab Monitor plugin and return the update status.",
    meta=MODEL_AND_APP_META,
)
def check_colab_monitor_update() -> types.CallToolResult:
    snap = _collect_snapshot(force_update_check=True)
    upd = snap.get("update") or {}
    if upd.get("error"):
        snap["notice"] = f"检查更新失败：{upd['error']}"
    elif upd.get("has_update"):
        # Manual check clears dismissal for this version so popup/card is visible
        settings = _load_settings()
        if settings.pop("dismissed_update_version", None) is not None:
            _save_settings(settings)
            upd["dismissed"] = False
        snap["notice"] = f"发现新版本 v{upd['latest_version']}（当前 v{upd['current_version']}）"
    else:
        snap["notice"] = f"当前已是最新版本 v{upd.get('current_version', _get_plugin_version())}"
    return _tool_result(snap)


@mcp.tool(
    name="update_colab_monitor_settings",
    title="Update Colab Monitor Settings",
    description="Persist user preferences for the Colab Monitor dashboard (polling interval, default accelerator, billing day & monthly grant, auto update check, custom pricing URL, or reset observed rates).",
    meta=APP_ONLY_META,
)
def update_colab_monitor_settings(
    poll_interval_seconds: Optional[int] = None,
    default_accelerator: Optional[str] = None,
    auto_check_updates: Optional[bool] = None,
    billing_day: Optional[int] = None,
    monthly_grant_units: Optional[int] = None,
    pricing_url: Optional[str] = None,
    reset_observed_rates: bool = False,
) -> types.CallToolResult:
    settings = _load_settings()
    notes: list[str] = []

    if poll_interval_seconds is not None:
        val = int(poll_interval_seconds)
        if val not in (0, 15, 30, 60):
            return _error_result("刷新间隔仅支持 0（关闭）、15、30 或 60 秒")
        settings["poll_interval_seconds"] = val

    if default_accelerator is not None:
        hw = default_accelerator.strip().upper() or "CPU"
        settings["default_accelerator"] = hw

    if auto_check_updates is not None:
        settings["auto_check_updates"] = bool(auto_check_updates)

    if billing_day is not None:
        day = int(billing_day)
        if day < 0 or day > 31:
            return _error_result("发放日必须在 1 到 31 之间（或 0 清除）")
        if day == 0:
            settings.pop("billing_day", None)
            settings.pop("billing_day_source", None)
        else:
            settings["billing_day"] = day
            settings["billing_day_source"] = "manual"

    if monthly_grant_units is not None and int(monthly_grant_units) > 0:
        settings["monthly_grant_units"] = int(monthly_grant_units)

    if pricing_url is not None:
        cleaned_url = pricing_url.strip()
        if not cleaned_url:
            settings.pop("pricing_url", None)
        elif cleaned_url.lower() == "off" or cleaned_url.startswith(("http://", "https://")):
            settings["pricing_url"] = cleaned_url
        else:
            return _error_result("远端费率源需留空、填写 off，或以 http(s):// 开头")

    if reset_observed_rates:
        settings.pop("observed_rates", None)
        notes.append("已清空实测费率缓存")

    _save_settings(settings)
    notice = "、".join(notes) if notes else "设置已保存"
    return _tool_result(_collect_snapshot(notice=notice))


@mcp.tool(
    name="dismiss_colab_update",
    title="Dismiss Plugin Update Notice",
    description="Dismiss the bottom-right update notification popup for the specified version.",
    meta=APP_ONLY_META,
)
def dismiss_colab_update(version: str) -> types.CallToolResult:
    cleaned = (version or "").strip().lstrip("vV")
    if not cleaned:
        return _error_result("未指定要忽略的版本号")
    settings = _load_settings()
    settings["dismissed_update_version"] = cleaned
    _save_settings(settings)
    return _tool_result(_collect_snapshot(notice=f"已忽略 v{cleaned} 的更新提示"))


@mcp.tool(
    name="create_colab_runtime",
    title="Create Colab Runtime",
    description=(
        "Provision and start a new Google Colab cloud runtime directly (no VS Code needed). "
        "Supports accelerator values: CPU, T4, L4, G4, A100, H100, V5E1, V6E1; optional custom session name; "
        "high_mem (High-RAM) toggle; init_kernel=True to warm up kernel and automatically probe live GPU VRAM / RAM / CPU / Disk specs; "
        "and optional startup configuration: work_dir (default /content), packages (list of pip specs), env (KEY=VALUE dict), and startup_code."
    ),
    meta=MODEL_AND_APP_META,
)
def create_colab_runtime(
    accelerator: str = "CPU",
    name: str = "",
    high_mem: bool = False,
    init_kernel: bool = True,
    work_dir: str = "",
    packages: Optional[list[str]] = None,
    env: Optional[dict[str, str]] = None,
    startup_code: str = "",
) -> types.CallToolResult:
    try:
        s = engine.create_runtime(
            accelerator=accelerator,
            name=name,
            high_mem=high_mem,
            init_kernel=init_kernel,
            work_dir=work_dir,
            packages=packages,
            env=env,
            startup_code=startup_code,
            probe_specs=True,
        )
    except Exception as exc:
        return _error_result(str(exc))

    hw_label = hardware_label(s.accelerator)
    shape_label = shape_display_label(s.machine_shape)
    sp = engine.get_cached_specs(s.endpoint) or {}
    detail_parts = []
    if sp.get("gpu_name") and sp.get("gpu_vram_total_gb") is not None:
        detail_parts.append(f"{sp['gpu_name']} {sp['gpu_vram_total_gb']}GB VRAM")
    if sp.get("ram_total_gb") is not None:
        detail_parts.append(f"{sp['ram_total_gb']}GB RAM")
    detail_note = f"（{' · '.join(detail_parts)}）" if detail_parts else ("（内核已就绪）" if s.kernel_id else "")
    return _tool_result(
        _collect_snapshot(
            notice=f"已新建并启动 {hw_label} ({shape_label}) 服务器：{s.name} ({s.endpoint}){detail_note}"
        )
    )


@mcp.tool(
    name="inspect_colab_runtime",
    title="Inspect Colab Runtime Hardware Specs",
    description="Probe live hardware specs and utilization on an active Google Colab runtime: exact GPU model, VRAM used/total, GPU util & temp, system RAM used/total, vCPU count, /content disk usage, and Python / CUDA / PyTorch versions.",
    meta=MODEL_AND_APP_META,
)
def inspect_colab_runtime(session: str = "") -> types.CallToolResult:
    try:
        res = engine.probe_runtime_specs(session=session)
        sp = res["specs"]
        parts = [f"{res['session']} ({res['hardware']})"]
        if sp.get("gpu_name") and sp.get("gpu_vram_total_gb") is not None:
            parts.append(
                f"GPU {sp['gpu_name']} {sp.get('gpu_vram_used_gb', 0)}/{sp['gpu_vram_total_gb']} GB"
            )
        if sp.get("ram_total_gb") is not None:
            parts.append(f"RAM {sp.get('ram_used_gb', 0)}/{sp['ram_total_gb']} GB")
        if sp.get("cpu_count") is not None:
            parts.append(f"{sp['cpu_count']} vCPU")
        if sp.get("disk_total_gb") is not None:
            parts.append(f"Disk {sp.get('disk_used_gb', 0)}/{sp['disk_total_gb']} GB")
        notice = "已刷新实时硬件参数：" + " · ".join(parts)
        snapshot = _collect_snapshot(notice=notice)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=_format_summary(snapshot))],
            structuredContent={**snapshot, "inspected": res},
        )
    except Exception as exc:
        return _error_result(f"检测云端硬件参数失败：{exc}")


@mcp.tool(
    name="stop_colab_runtime",
    title="Stop Colab Runtime",
    description="Stop and release an active Google Colab cloud runtime by its endpoint ID (e.g. m-s-...) or local session name (e.g. train_l4).",
    meta=MODEL_AND_APP_META,
)
def stop_colab_runtime(endpoint_or_name: str) -> types.CallToolResult:
    try:
        label = engine.stop_runtime(endpoint_or_name)
        return _tool_result(_collect_snapshot(notice=f"已停止并释放云端服务器 {label}"))
    except Exception as exc:
        logger.warning("Failed to stop runtime %s: %s", endpoint_or_name, exc)
        return _error_result(f"停止实例 {endpoint_or_name} 失败：{exc}")


@mcp.tool(
    name="restart_colab_kernel",
    title="Restart Colab Kernel",
    description="Restart the remote Python Jupyter kernel on an active Google Colab VM (clears variables and GPU VRAM) without stopping or releasing the VM.",
    meta=MODEL_AND_APP_META,
)
def restart_colab_kernel(session: str = "") -> types.CallToolResult:
    try:
        s = engine.restart_kernel(session=session)
        return _tool_result(
            _collect_snapshot(notice=f"已重启云端内核：{s.name} ({s.endpoint})")
        )
    except Exception as exc:
        return _error_result(f"重启内核失败：{exc}")


@mcp.tool(
    name="run_colab_code",
    title="Run Python Code on Colab",
    description=(
        "Execute Python/IPython code (inline string or local .py file) directly on Google Colab via Jupyter WebSocket — "
        "NO VS Code required! If no matching runtime is active and auto_create=True (default), automatically provisions "
        "a Colab runtime (CPU by default, or specified accelerator like T4/L4/A100). Kernel state (imports, variables, models) "
        "persists across calls in the same session. Set auto_stop=True for one-shot jobs that automatically release the VM when done."
    ),
    meta=MODEL_AND_APP_META,
)
def run_colab_code(
    code: str = "",
    file_path: str = "",
    session: str = "",
    accelerator: str = "",
    high_mem: bool = False,
    auto_create: bool = True,
    auto_stop: bool = False,
    timeout: float = 180.0,
    save_images_dir: str = "",
    env: Optional[dict[str, str]] = None,
) -> types.CallToolResult:
    try:
        res = engine.run_code(
            code=code,
            file_path=file_path,
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
            auto_stop=auto_stop,
            timeout=timeout,
            save_images_dir=save_images_dir,
            env=env,
            include_image_preview=False,
        )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=_format_exec_summary(res))],
            structuredContent=res,
            isError=not res["ok"],
        )
    except Exception as exc:
        return _error_result(f"Colab 代码执行失败：{exc}")


@mcp.tool(
    name="run_colab_shell",
    title="Run Shell Command on Colab",
    description=(
        "Execute a bash/shell command directly on a Google Colab VM (e.g. nvidia-smi, git clone, ls, df -h) "
        "without VS Code or SSH setup. Automatically creates a Colab runtime if none is running and auto_create=True."
    ),
    meta=MODEL_AND_APP_META,
)
def run_colab_shell(
    command: str,
    session: str = "",
    accelerator: str = "",
    high_mem: bool = False,
    auto_create: bool = True,
    auto_stop: bool = False,
    timeout: float = 180.0,
    cwd: str = "",
) -> types.CallToolResult:
    try:
        res = engine.run_shell(
            command=command,
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
            auto_stop=auto_stop,
            timeout=timeout,
            cwd=cwd,
        )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=_format_exec_summary(res))],
            structuredContent=res,
            isError=not res["ok"],
        )
    except Exception as exc:
        return _error_result(f"Colab Shell 命令执行失败：{exc}")


@mcp.tool(
    name="run_colab_notebook",
    title="Run Jupyter Notebook on Colab",
    description=(
        "Execute a local .ipynb Jupyter Notebook directly on Google Colab (all code cells or selected cell_indices) "
        "and save outputs (stdout, stderr, rich outputs, plots, errors) back to the .ipynb file — completely without VS Code! "
        "Automatically provisions a Colab runtime if none is running and auto_create=True."
    ),
    meta=MODEL_AND_APP_META,
)
def run_colab_notebook(
    notebook_path: str,
    session: str = "",
    accelerator: str = "",
    high_mem: bool = False,
    auto_create: bool = True,
    auto_stop: bool = False,
    in_place: bool = True,
    output_path: str = "",
    cell_indices: Optional[list[int]] = None,
    stop_on_error: bool = True,
    timeout: float = 300.0,
    save_images_dir: str = "",
) -> types.CallToolResult:
    try:
        res = engine.run_notebook(
            notebook_path=notebook_path,
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
            auto_stop=auto_stop,
            in_place=in_place,
            output_path=output_path,
            cell_indices=cell_indices,
            stop_on_error=stop_on_error,
            timeout=timeout,
            save_images_dir=save_images_dir,
        )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=_format_notebook_summary(res))],
            structuredContent=res,
            isError=not res["ok"],
        )
    except Exception as exc:
        return _error_result(f"Colab Notebook 执行失败：{exc}")


@mcp.tool(
    name="install_colab_packages",
    title="Install Python Packages on Colab",
    description="Install Python packages (via uv or pip) directly on a Google Colab runtime. Accepts a list of package specs and/or a local requirements.txt path.",
    meta=MODEL_AND_APP_META,
)
def install_colab_packages(
    packages: Optional[list[str]] = None,
    requirements_file: str = "",
    session: str = "",
    accelerator: str = "",
    high_mem: bool = False,
    auto_create: bool = True,
    timeout: float = 300.0,
) -> types.CallToolResult:
    try:
        res = engine.install_packages(
            packages=packages,
            requirements_file=requirements_file,
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
            timeout=timeout,
        )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=_format_exec_summary(res))],
            structuredContent=res,
            isError=not res["ok"],
        )
    except Exception as exc:
        return _error_result(f"Colab 安装依赖失败：{exc}")


@mcp.tool(
    name="colab_list_files",
    title="List Files on Colab VM",
    description="List files and directories on an active Google Colab VM (defaults to /content).",
    meta=MODEL_AND_APP_META,
)
def colab_list_files(path: str = "/content", session: str = "") -> types.CallToolResult:
    try:
        res = engine.list_files(path=path, session=session)
        lines = [f"Colab Files [{res['session']}] {res['path']}:"]
        entries = res["entries"]
        if not entries:
            lines.append("  (empty)")
        else:
            for e in entries:
                suffix = "/" if e.get("type") == "directory" else ""
                size = f" ({e['size']} B)" if e.get("size") is not None else ""
                lines.append(f"  - {e['name']}{suffix}{size}")
        return types.CallToolResult(
            content=[types.TextContent(type="text", text="\n".join(lines))],
            structuredContent=res,
        )
    except Exception as exc:
        return _error_result(f"列出 Colab 文件失败：{exc}")


@mcp.tool(
    name="colab_upload_file",
    title="Upload File or Folder to Colab VM",
    description="Upload a local file or entire local directory directly to a Google Colab VM (defaults to /content/<name>). Auto-provisions a runtime if none is running and auto_create=True.",
    meta=MODEL_AND_APP_META,
)
def colab_upload_file(
    local_path: str,
    remote_path: str = "",
    session: str = "",
    accelerator: str = "",
    high_mem: bool = False,
    auto_create: bool = True,
) -> types.CallToolResult:
    try:
        res = engine.upload_file(
            local_path=local_path,
            remote_path=remote_path,
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
        )
        detail = (
            f"{res['file_count']} files"
            if res["kind"] == "directory"
            else f"{res['size_bytes']} bytes"
        )
        msg = (
            f"Uploaded {res['kind']} '{res['local_path']}' -> '{res['remote_path']}' "
            f"({detail}) on session {res['session']} ({res['endpoint']})"
        )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=msg)],
            structuredContent=res,
        )
    except Exception as exc:
        return _error_result(f"上传到 Colab 失败：{exc}")


@mcp.tool(
    name="colab_download_file",
    title="Download File or Folder from Colab VM",
    description="Download a file or directory directly from a Google Colab VM to local disk (e.g. trained weights, metrics, CSVs, plots).",
    meta=MODEL_AND_APP_META,
)
def colab_download_file(
    remote_path: str,
    local_path: str,
    session: str = "",
) -> types.CallToolResult:
    try:
        res = engine.download_file(
            remote_path=remote_path,
            local_path=local_path,
            session=session,
        )
        msg = (
            f"Downloaded {res['kind']} '{res['remote_path']}' -> '{res['local_path']}' "
            f"from session {res['session']}"
        )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=msg)],
            structuredContent=res,
        )
    except Exception as exc:
        return _error_result(f"从 Colab 下载失败：{exc}")


@mcp.tool(
    name="colab_delete_file",
    title="Delete File on Colab VM",
    description="Delete a file on an active Google Colab VM.",
    meta=MODEL_AND_APP_META,
)
def colab_delete_file(remote_path: str, session: str = "") -> types.CallToolResult:
    try:
        res = engine.delete_file(remote_path=remote_path, session=session)
        return types.CallToolResult(
            content=[
                types.TextContent(
                    type="text",
                    text=f"Deleted '{res['remote_path']}' on session {res['session']}",
                )
            ],
            structuredContent=res,
        )
    except Exception as exc:
        return _error_result(f"删除 Colab 文件失败：{exc}")


@mcp.tool(
    name="get_colab_web_url",
    title="Get Colab Web Attach URL",
    description="Get a browser URL that attaches Google Colab's web UI directly to an existing running VM (without allocating a second VM).",
    meta=MODEL_AND_APP_META,
)
def get_colab_web_url(session: str = "") -> types.CallToolResult:
    try:
        res = engine.get_web_url(session=session)
        return types.CallToolResult(
            content=[
                types.TextContent(
                    type="text",
                    text=f"Colab Web URL for {res['session']} ({res['hardware']}): {res['web_url']}",
                )
            ],
            structuredContent=res,
        )
    except Exception as exc:
        return _error_result(f"获取 Colab 网页链接失败：{exc}")


@mcp.tool(
    name="set_billing_day",
    title="Set Monthly Renewal Day & Grant",
    description="Save the user's monthly Colab compute-unit grant/renewal day of the month (1-31, or 0 to clear) and optional monthly grant amount (e.g. 100 for Pro, 200 for AI Pro, 500 for Pro+) so the monitor computes renewal countdown and 90-day FIFO expiring units.",
    meta=MODEL_AND_APP_META,
)
def set_billing_day(
    day_of_month: int,
    monthly_grant_units: int = 0,
) -> types.CallToolResult:
    try:
        day = int(day_of_month)
    except Exception:
        return _error_result("请输入 1 到 31 之间的整数日期（或 0 清除）")
    if day < 0 or day > 31:
        return _error_result("日期必须在 1 到 31 之间（或 0 清除）")

    settings = _load_settings()
    if monthly_grant_units and int(monthly_grant_units) > 0:
        settings["monthly_grant_units"] = int(monthly_grant_units)

    if day == 0:
        settings.pop("billing_day", None)
        settings.pop("billing_day_source", None)
        _save_settings(settings)
        return _tool_result(_collect_snapshot(notice="已清除每月发放日设置（下次到账将自动检测）"))

    settings["billing_day"] = day
    settings["billing_day_source"] = "manual"
    _save_settings(settings)
    grant = int(settings.get("monthly_grant_units") or 200)
    return _tool_result(
        _collect_snapshot(notice=f"已设置每月 {day} 日发放 (+{grant} CU/月，90 天有效)")
    )


@mcp.tool(
    name="app_run_colab_code",
    title="Dashboard Quick Execute on Colab",
    description="App-only tool for running code from the Colab Monitor dashboard UI with inline image previews and refreshed snapshot.",
    meta=APP_ONLY_META,
)
def app_run_colab_code(
    code: str,
    session: str = "",
    accelerator: str = "",
    high_mem: bool = False,
    auto_create: bool = True,
) -> types.CallToolResult:
    try:
        res = engine.run_code(
            code=code,
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
            auto_stop=False,
            timeout=180.0,
            include_image_preview=True,
        )
        snapshot = _collect_snapshot()
        payload = {"ok": res["ok"], "execution": res, "snapshot": snapshot}
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=_format_exec_summary(res))],
            structuredContent=payload,
        )
    except Exception as exc:
        return _error_result(f"执行失败：{exc}")


@mcp.tool(
    name="begin_colab_auth",
    title="Begin Google Colab OAuth",
    description="Start the Google OAuth2 authorization flow for Colab usage monitoring and direct runtime access.",
    meta=APP_ONLY_META,
)
def begin_colab_auth() -> types.CallToolResult:
    global _pending_flow
    try:
        client_config = _load_oauth_client_config()
        flow = InstalledAppFlow.from_client_config(client_config, PUBLIC_SCOPES)
        flow.redirect_uri = REMOTE_REDIRECT_URI
        auth_url, _ = flow.authorization_url(prompt="consent", token_usage="remote")
        with _auth_lock:
            _pending_flow = flow
        payload = {"ok": True, "auth_url": auth_url}
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=f"Auth URL generated: {auth_url}")],
            structuredContent=payload,
        )
    except Exception as exc:
        return _error_result(f"启动授权失败：{exc}")


@mcp.tool(
    name="complete_colab_auth",
    title="Complete Google Colab OAuth",
    description="Exchange the pasted Google authorization code and save credentials to the OS keyring.",
    meta=APP_ONLY_META,
)
def complete_colab_auth(code: str) -> types.CallToolResult:
    global _pending_flow, _cached_email, _cached_token_prefix
    cleaned = (code or "").strip()
    if not cleaned:
        return _error_result("请先粘贴 Google 页面显示的授权码")

    with _auth_lock:
        flow = _pending_flow

    if flow is None:
        return _error_result("请先点击「1. 打开 Google 授权页」获取授权链接")

    try:
        flow.fetch_token(code=cleaned)
        creds = flow.credentials
        _save_token_to_keyring(creds.to_json())
        _remove_legacy_token()
        with _auth_lock:
            _pending_flow = None
        _cached_email = None
        _cached_token_prefix = None
        snapshot = _collect_snapshot(notice="Google Colab 授权成功，直连模式已就绪")
        return _tool_result(snapshot)
    except Exception as exc:
        logger.warning("OAuth token exchange failed: %s", exc)
        return _error_result(f"授权码验证失败：{exc}")


@mcp.tool(
    name="sign_out_colab",
    title="Sign Out Google Colab",
    description="Remove stored Google Colab OAuth token from the OS keyring.",
    meta=APP_ONLY_META,
)
def sign_out_colab() -> types.CallToolResult:
    global _cached_email, _cached_token_prefix
    try:
        keyring.delete_password(KEYRING_SERVICE_NAME, KEYRING_USERNAME)
    except Exception:
        pass
    _remove_legacy_token()
    _cached_email = None
    _cached_token_prefix = None
    return _tool_result(_collect_snapshot(notice="已退出 Google Colab 授权"))


@mcp.tool(
    name="stop_colab_assignment",
    title="Stop Colab Assignment",
    description="App alias to stop an active Google Colab cloud runtime by endpoint ID.",
    meta=APP_ONLY_META,
)
def stop_colab_assignment(endpoint: str) -> types.CallToolResult:
    return stop_colab_runtime(endpoint)


def main() -> None:
    global _data_dir
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--data-dir", dest="data_dir", default=None)
    args, _ = parser.parse_known_args()
    data_dir = args.data_dir or os.environ.get("COLAB_MONITOR_DATA_DIR")
    if data_dir:
        _data_dir = Path(data_dir)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

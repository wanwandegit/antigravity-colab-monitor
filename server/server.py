"""Colab Monitor MCP Server — slim async entrypoint & tool registry."""

import argparse
import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import logging
import os
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from mcp import types
from mcp.server.mcpserver import Context, MCPServer

SERVER_DIR = Path(__file__).resolve().parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from alerts import (  # noqa: E402
    evaluate_alerts,
    mark_endpoint_active,
)
from auth_adapter import (  # noqa: E402
    begin_oauth_flow,
    complete_oauth_flow,
    create_colab_client,
    fetch_raw_ccu_info,
    format_network_error,
    get_user_email,
    list_assignments_with_retry,
    load_credentials_for_account,
    load_credentials_silent,
    open_state_store,
    rename_account,
    shape_display_label,
    sign_out,
    switch_account,
)
from colab_engine import (  # noqa: E402
    ColabEngine,
    build_colab_web_url,
    hardware_label,
)
from console_jobs import ConsoleJob, ConsoleJobManager  # noqa: E402
from drive_mount import DEFAULT_MOUNT_PATH, DriveMountManager  # noqa: E402
from formatters import (  # noqa: E402
    format_exec_summary,
    format_notebook_summary,
    format_summary,
)
from pricing import (  # noqa: E402
    build_merged_catalog,
    load_pricing_catalog,
    observe_live_rate,
)
from renewal import (  # noqa: E402
    compute_expiring_info,
    compute_renewal_info,
    update_balance_tracking,
)
from settings import (  # noqa: E402
    ALLOWED_POLL_INTERVALS,
    MAX_CONSOLE_HISTORY_LIMIT,
    MAX_IDLE_ALERT_MINUTES,
    MAX_LOW_BALANCE_THRESHOLD,
    MAX_MONTHLY_GRANT_UNITS,
    MIN_CONSOLE_HISTORY_LIMIT,
    MIN_MONTHLY_GRANT_UNITS,
    PLUGIN_ROOT,
    append_console_history,
    collect_preferences,
    get_account_settings,
    get_active_account_id,
    get_console_history,
    get_data_dir,
    get_mutable_account_bucket,
    list_registered_accounts,
    load_settings,
    resolve_account_id,
    save_settings,
    set_data_dir,
    update_settings,
    validate_pricing_url,
)
from updates import (  # noqa: E402
    check_and_notify_on_startup,
    collect_update_info,
    get_plugin_version,
)

logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="%(asctime)s [colab-monitor] %(levelname)s %(message)s",
)
logger = logging.getLogger("colab-monitor")

DEFAULT_HTML_PATH = PLUGIN_ROOT / "ui" / "dist" / "dashboard.html"
APP_URI = "ui://colab-monitor/dashboard.html"

mcp = MCPServer("colab-monitor")

engine = ColabEngine(
    get_credentials=load_credentials_silent,
    get_data_dir=get_data_dir,
    load_settings=load_settings,
    save_settings=save_settings,
    get_credentials_for_account=load_credentials_for_account,
)

drive_mount_manager = DriveMountManager(
    engine=engine,
    get_credentials_for_account_fn=load_credentials_for_account,
    get_user_email_fn=get_user_email,
    on_mounted=lambda ep, _mp: mark_endpoint_active(ep),
)

OTHER_ACCOUNTS_CACHE_TTL_SEC = 45.0
_other_accounts_cache_lock = threading.Lock()
_other_accounts_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def _invalidate_accounts_cache(account_id: Optional[str] = None) -> None:
    with _other_accounts_cache_lock:
        if account_id:
            _other_accounts_cache.pop(account_id, None)
        else:
            _other_accounts_cache.clear()


def _record_console_history(
    code: str,
    res: dict[str, Any],
    fallback_session: str = "",
    fallback_hw: str = "CPU",
    account: str = "",
) -> None:
    if res.get("endpoint"):
        mark_endpoint_active(str(res["endpoint"]))
    preview_bits = [
        str(res.get("stdout") or "").strip(),
        str(res.get("display") or "").strip(),
        str(res.get("stderr") or "").strip(),
    ]
    if res.get("errors"):
        first_err = res["errors"][0]
        preview_bits.append(f"{first_err.get('ename')}: {first_err.get('evalue')}")
    preview_text = " | ".join(b for b in preview_bits if b)[:300]
    append_console_history(
        {
            "id": uuid.uuid4().hex[:10],
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "code": code,
            "session": res.get("session") or fallback_session,
            "hardware": res.get("hardware") or fallback_hw or "CPU",
            "ok": bool(res.get("ok")),
            "elapsed_seconds": res.get("elapsed_seconds"),
            "output_preview": preview_text,
            "account": account,
        }
    )


def _on_console_job_finished(job: ConsoleJob) -> None:
    res = job.final_result or {
        "ok": job.status == "done",
        "session": job.session,
        "endpoint": job.endpoint,
        "hardware": job.hardware,
        "stdout": job.stdout,
        "stderr": job.stderr,
        "display": job.display,
        "errors": job.errors,
        "elapsed_seconds": round(
            max(0.0, (job.finished_at or job.started_at) - job.started_at), 2
        ),
    }
    _record_console_history(
        code=job.code,
        res=res,
        fallback_session=job.session,
        fallback_hw=job.hardware,
        account=job.account,
    )


job_manager = ConsoleJobManager(engine=engine, on_finished=_on_console_job_finished)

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


async def _report_progress(
    ctx: Optional[Context],
    progress: float,
    total: Optional[float] = None,
    message: Optional[str] = None,
) -> None:
    if ctx is None:
        return
    try:
        await ctx.report_progress(progress=progress, total=total, message=message)
    except Exception as exc:
        logger.debug("Progress notification skipped: %s", exc)


def _fetch_single_account_brief(
    acct: dict[str, Any], force_refresh: bool = False
) -> dict[str, Any]:
    aid = acct["id"]
    now = time.monotonic()
    if not force_refresh:
        with _other_accounts_cache_lock:
            cached = _other_accounts_cache.get(aid)
            if cached and (now - cached[0]) < OTHER_ACCOUNTS_CACHE_TTL_SEC:
                return {**acct, **cached[1]}

    creds, err, _ = load_credentials_for_account(account=aid)
    if creds is None:
        summary = {
            "authenticated": False,
            "balance": None,
            "rate_hourly": 0.0,
            "assignments_count": 0,
            "error": err or "未授权",
        }
    else:
        try:
            sess, _ = create_colab_client(creds, account_id=aid)
            raw = fetch_raw_ccu_info(
                sess,
                timeout=6.0,
                creds=creds,
                account_id=aid,
                max_retries=2,
                total_budget=10.0,
            )
            summary = {
                "authenticated": True,
                "balance": round(float(raw.get("currentBalance", 0.0)), 2),
                "rate_hourly": round(float(raw.get("consumptionRateHourly", 0.0)), 2),
                "assignments_count": int(raw.get("assignmentsCount", 0)),
                "error": None,
            }
        except Exception as exc:
            logger.debug("Brief CCU check failed for %s: %s", aid, exc)
            summary = {
                "authenticated": True,
                "balance": None,
                "rate_hourly": 0.0,
                "assignments_count": 0,
                "error": format_network_error(exc),
            }

    with _other_accounts_cache_lock:
        _other_accounts_cache[aid] = (now, summary)
    return {**acct, **summary}


def _collect_accounts_overview(
    settings: dict[str, Any],
    viewed_account_id: Optional[str],
    viewed_cloud: dict[str, Any],
    force_all: bool = False,
) -> dict[str, Any]:
    registered = list_registered_accounts(settings)
    active_id = get_active_account_id(settings) or viewed_account_id
    if not registered:
        return {
            "active_id": active_id,
            "count": 0,
            "items": [],
            "other_active_count": 0,
            "other_rate_hourly": 0.0,
            "other_burning_accounts": [],
        }

    viewed_usage = viewed_cloud.get("usage") or {}
    others = [a for a in registered if a["id"] != viewed_account_id]

    other_results: dict[str, dict[str, Any]] = {}
    if len(others) == 1:
        item = _fetch_single_account_brief(others[0], force_refresh=force_all)
        other_results[item["id"]] = item
    elif len(others) > 1:
        with ThreadPoolExecutor(max_workers=min(4, len(others))) as pool:
            futs = [
                pool.submit(_fetch_single_account_brief, a, force_all)
                for a in others
            ]
            for fut in futs:
                try:
                    item = fut.result(timeout=10.0)
                    other_results[item["id"]] = item
                except Exception as exc:
                    logger.debug("Background account summary future failed: %s", exc)

    items: list[dict[str, Any]] = []
    other_active_count = 0
    other_rate_hourly = 0.0
    other_burning: list[dict[str, Any]] = []

    for acct in registered:
        aid = acct["id"]
        if aid == viewed_account_id:
            bal = viewed_usage.get("balance")
            rate = float(viewed_usage.get("rate_hourly") or 0.0)
            cnt = int(
                viewed_usage.get("assignments_count")
                if viewed_usage.get("assignments_count") is not None
                else len(viewed_cloud.get("assignments") or [])
            )
            entry = {
                **acct,
                "active": aid == active_id,
                "authenticated": bool(viewed_cloud.get("authenticated")),
                "balance": bal,
                "rate_hourly": round(rate, 2),
                "assignments_count": cnt,
                "error": viewed_cloud.get("error"),
            }
            with _other_accounts_cache_lock:
                _other_accounts_cache[aid] = (
                    time.monotonic(),
                    {
                        "authenticated": entry["authenticated"],
                        "balance": entry["balance"],
                        "rate_hourly": entry["rate_hourly"],
                        "assignments_count": entry["assignments_count"],
                        "error": entry["error"],
                    },
                )
        else:
            entry = other_results.get(
                aid,
                {
                    **acct,
                    "active": aid == active_id,
                    "authenticated": True,
                    "balance": None,
                    "rate_hourly": 0.0,
                    "assignments_count": 0,
                    "error": None,
                },
            )
            entry["active"] = aid == active_id
            cnt = int(entry.get("assignments_count") or 0)
            rate = float(entry.get("rate_hourly") or 0.0)
            if cnt > 0 or rate > 0:
                other_active_count += max(cnt, 1 if rate > 0 else 0)
                other_rate_hourly += rate
                other_burning.append(
                    {
                        "id": aid,
                        "email": entry["email"],
                        "label": entry.get("label") or "",
                        "assignments_count": cnt,
                        "rate_hourly": round(rate, 2),
                    }
                )
        items.append(entry)

    return {
        "active_id": active_id,
        "count": len(items),
        "items": items,
        "other_active_count": other_active_count,
        "other_rate_hourly": round(other_rate_hourly, 2),
        "other_burning_accounts": other_burning,
    }


def _collect_colab_cloud(
    force_pricing_refresh: bool = False,
    account: str = "",
) -> tuple[dict[str, Any], Optional[str], Optional[str]]:
    settings = load_settings()
    base_catalog, pricing_meta = load_pricing_catalog(
        force_remote=force_pricing_refresh
    )

    creds, auth_error, resolved_aid = load_credentials_for_account(account=account)
    # Reload settings in case first-run legacy migration just registered an account
    settings = load_settings()
    acct_settings = get_account_settings(settings, resolved_aid)
    renewal = compute_renewal_info(acct_settings)
    acct_label = str(acct_settings.get("label") or "").strip() if resolved_aid else ""

    if creds is None:
        merged_catalog, obs_count = build_merged_catalog(
            base_catalog, pricing_meta["source"], settings, [], [], []
        )
        pricing_meta["observed_count"] = obs_count
        return (
            {
                "authenticated": False,
                "direct_mode": True,
                "account_id": resolved_aid,
                "account_label": acct_label,
                "email": acct_settings.get("email") if resolved_aid else None,
                "error": auth_error,
                "usage": None,
                "eligible_gpus": [],
                "ineligible_gpus": [],
                "eligible_tpus": [],
                "renewal": renewal,
                "hardware_catalog": merged_catalog,
                "pricing_meta": pricing_meta,
                "assignments": [],
            },
            None,
            resolved_aid,
        )

    email = get_user_email(creds) or (
        str(acct_settings.get("email")) if acct_settings.get("email") else resolved_aid
    )
    session, client = create_colab_client(creds, account_id=resolved_aid)

    usage_data: Optional[dict[str, Any]] = None
    eligible_gpus: list[str] = []
    ineligible_gpus: list[str] = []
    eligible_tpus: list[str] = []
    assignments_data: list[dict[str, Any]] = []
    errors: list[str] = []
    auto_notice: Optional[str] = None

    try:
        raw_ccu = fetch_raw_ccu_info(
            session,
            timeout=8.0,
            creds=creds,
            account_id=resolved_aid,
            max_retries=3,
            total_budget=15.0,
        )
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
        updated_settings, auto_notice = update_balance_tracking(
            balance, account_id=resolved_aid
        )
        if updated_settings:
            settings = updated_settings
            acct_settings = get_account_settings(settings, resolved_aid)
        renewal = compute_renewal_info(acct_settings)
        renewal["next_expiring"] = compute_expiring_info(acct_settings, balance)
    except Exception as exc:
        logger.warning("Failed fetching Colab CCU info: %s", exc)
        errors.append(f"用量查询失败：{format_network_error(exc)}")

    local_by_endpoint = {}
    try:
        store = open_state_store(resolved_aid)
        local_sessions = store.list()
        local_by_endpoint = {s.endpoint: s for s in local_sessions.values()}
    except Exception as exc:
        logger.debug("Failed reading local colab-cli store: %s", exc)

    try:
        assignments = list_assignments_with_retry(
            client,
            creds=creds,
            account_id=resolved_aid,
            max_retries=2,
            total_budget=15.0,
        )
        active_eps = {a.endpoint for a in assignments}
        engine.prune_specs_cache(active_eps, account_id=resolved_aid)
        drive_mount_manager.prune_endpoints(active_eps, account_id=resolved_aid)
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
                    "specs": engine.get_cached_specs(a.endpoint, account_id=resolved_aid),
                    "drive_mounted": drive_mount_manager.get_mounted_path(a.endpoint),
                    "drive_mount_job": drive_mount_manager.get_job_for_endpoint(a.endpoint),
                }
            )
    except Exception as exc:
        logger.warning("Failed listing Colab assignments: %s", exc)
        errors.append(f"实例列表查询失败：{format_network_error(exc)}")

    if usage_data is not None:
        observed_settings = observe_live_rate(
            assignments_data, usage_data.get("rate_hourly")
        )
        if observed_settings is not None:
            settings = observed_settings

    merged_catalog, obs_count = build_merged_catalog(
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
            use_hm = (
                item["shape"] == "High-RAM"
                and cat.get("supports_high_mem")
                and cat.get("rate_high_mem") is not None
            )
            item["rate_hourly"] = (
                cat["rate_high_mem"] if use_hm else cat.get("rate_standard")
            )
            item["rate_source"] = (
                cat["rate_high_mem_source"]
                if use_hm
                else cat.get("rate_standard_source")
            )

    return (
        {
            "authenticated": True,
            "direct_mode": True,
            "account_id": resolved_aid,
            "account_label": acct_label,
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
        },
        auto_notice,
        resolved_aid,
    )


def _collect_snapshot(
    notice: Optional[str] = None,
    force_pricing_refresh: bool = False,
    force_update_check: bool = False,
    account: str = "",
    force_all_accounts: bool = False,
) -> dict[str, Any]:
    cloud, auto_notice, viewed_aid = _collect_colab_cloud(
        force_pricing_refresh=force_pricing_refresh,
        account=account,
    )
    settings = load_settings()
    update_info = collect_update_info(settings, force_check=force_update_check)
    prefs = collect_preferences(settings)
    alerts = evaluate_alerts(
        cloud.get("assignments") or [],
        cloud.get("usage"),
        prefs,
        account_id=viewed_aid,
    )
    accounts_overview = _collect_accounts_overview(
        settings,
        viewed_account_id=viewed_aid,
        viewed_cloud=cloud,
        force_all=force_all_accounts,
    )
    history = get_console_history(settings)
    final_notice = notice or auto_notice
    return {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "cloud": cloud,
        "accounts": accounts_overview,
        "preferences": prefs,
        "alerts": alerts,
        "console_history": history,
        "update": update_info,
        "notice": final_notice,
    }


def _tool_result(snapshot: dict[str, Any]) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=format_summary(snapshot))],
        structuredContent=snapshot,
    )


def _error_result(message: str) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=message)],
        structuredContent={"ok": False, "error": message},
        isError=True,
    )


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
async def open_colab_monitor() -> types.CallToolResult:
    return _tool_result(await asyncio.to_thread(_collect_snapshot))


@mcp.tool(
    name="get_colab_status",
    title="Get Colab Status",
    description="Fetch live Google Colab Compute Units balance, burn rate, eligible GPUs/TPUs, per-model billing rates, monthly renewal info, and active cloud runtimes (with kernel state). Set refresh_pricing=True to force-sync the remote billing catalog, check_update=True to check GitHub updates, account='<email or label>' to inspect a specific connected account, or all_accounts=True to refresh balances and active runtimes across all connected accounts.",
    meta=MODEL_AND_APP_META,
)
async def get_colab_status(
    refresh_pricing: bool = False,
    check_update: bool = False,
    account: str = "",
    all_accounts: bool = False,
) -> types.CallToolResult:
    snap = await asyncio.to_thread(
        _collect_snapshot, None, refresh_pricing, check_update, account, all_accounts
    )
    notices: list[str] = []
    if refresh_pricing:
        pm = snap["cloud"].get("pricing_meta") or {}
        if pm.get("sync_error"):
            notices.append(
                f"已刷新 Colab 实时机型列表（远端费率表暂不可达，已使用本地费率：{pm['sync_error']}）"
            )
        else:
            src_label = "远端最新费率表" if pm.get("source") == "remote" else "内置参考费率"
            obs = pm.get("observed_count") or 0
            obs_str = f" + {obs} 项实测费率" if obs > 0 else ""
            notices.append(f"已刷新实时机型与计费信息（{src_label}{obs_str}）")
    if check_update:
        upd = snap.get("update") or {}
        if upd.get("error"):
            notices.append(f"检查更新失败：{upd['error']}")
        elif upd.get("has_update"):
            def _clear_dismiss(s: dict[str, Any]) -> bool:
                return s.pop("dismissed_update_version", None) is not None

            _, cleared = await asyncio.to_thread(update_settings, _clear_dismiss)
            if cleared:
                upd["dismissed"] = False
            notices.append(f"发现新版本 v{upd['latest_version']}（当前 v{upd['current_version']}）")
        else:
            notices.append(f"当前已是最新版本 v{upd.get('current_version', get_plugin_version())}")
    if notices:
        snap["notice"] = "；".join(notices)
    return _tool_result(snap)


@mcp.tool(
    name="app_update_settings",
    title="Update Colab Monitor Settings",
    description="Persist user preferences for the Colab Monitor dashboard (polling interval, default accelerator, billing day & monthly grant, idle/low-balance alerts, console history limit, auto update check, custom pricing URL, dismiss update notice, or cache resets).",
    meta=APP_ONLY_META,
)
async def app_update_settings(
    poll_interval_seconds: Optional[int] = None,
    default_accelerator: Optional[str] = None,
    auto_check_updates: Optional[bool] = None,
    billing_day: Optional[int] = None,
    monthly_grant_units: Optional[int] = None,
    pricing_url: Optional[str] = None,
    idle_alert_minutes: Optional[int] = None,
    low_balance_threshold: Optional[float] = None,
    console_history_limit: Optional[int] = None,
    reset_observed_rates: bool = False,
    clear_console_history: bool = False,
    dismiss_update_version: Optional[str] = None,
) -> types.CallToolResult:
    if poll_interval_seconds is not None:
        val = int(poll_interval_seconds)
        if val not in ALLOWED_POLL_INTERVALS:
            return _error_result("刷新间隔仅支持 0（关闭）、15、30 或 60 秒")

    if billing_day is not None:
        day = int(billing_day)
        if day < 0 or day > 31:
            return _error_result("发放日必须在 1 到 31 之间（或 0 清除）")

    if monthly_grant_units is not None:
        mg = int(monthly_grant_units)
        if mg < MIN_MONTHLY_GRANT_UNITS or mg > MAX_MONTHLY_GRANT_UNITS:
            return _error_result(
                f"每月发放额度必须在 {MIN_MONTHLY_GRANT_UNITS} 到 {MAX_MONTHLY_GRANT_UNITS} CU 之间"
            )

    if idle_alert_minutes is not None:
        idle_m = int(idle_alert_minutes)
        if idle_m < 0 or idle_m > MAX_IDLE_ALERT_MINUTES:
            return _error_result(
                f"闲置预警时长必须在 0（关闭）到 {MAX_IDLE_ALERT_MINUTES} 分钟之间"
            )

    if low_balance_threshold is not None:
        low_b = float(low_balance_threshold)
        if low_b < 0 or low_b > MAX_LOW_BALANCE_THRESHOLD:
            return _error_result(
                f"余额预警阈值必须在 0（关闭）到 {int(MAX_LOW_BALANCE_THRESHOLD)} CU 之间"
            )

    if console_history_limit is not None:
        hl = int(console_history_limit)
        if hl < MIN_CONSOLE_HISTORY_LIMIT or hl > MAX_CONSOLE_HISTORY_LIMIT:
            return _error_result(
                f"控制台执行历史条数必须在 {MIN_CONSOLE_HISTORY_LIMIT} 到 {MAX_CONSOLE_HISTORY_LIMIT} 之间"
            )

    normalized_url: Optional[str] = None
    if pricing_url is not None:
        normalized_url, url_err = validate_pricing_url(pricing_url)
        if url_err:
            return _error_result(url_err)

    cleaned_dismiss: Optional[str] = None
    if dismiss_update_version is not None:
        cleaned_dismiss = (dismiss_update_version or "").strip().lstrip("vV")
        if not cleaned_dismiss:
            return _error_result("未指定要忽略的版本号")

    def _mutate(settings: dict[str, Any]) -> list[str]:
        notes: list[str] = []
        if poll_interval_seconds is not None:
            settings["poll_interval_seconds"] = int(poll_interval_seconds)
        if default_accelerator is not None:
            settings["default_accelerator"] = (
                default_accelerator.strip().upper() or "CPU"
            )
        if auto_check_updates is not None:
            settings["auto_check_updates"] = bool(auto_check_updates)
        acct_bucket = get_mutable_account_bucket(settings)
        if billing_day is not None:
            d = int(billing_day)
            if d == 0:
                acct_bucket.pop("billing_day", None)
                acct_bucket.pop("billing_day_source", None)
            else:
                acct_bucket["billing_day"] = d
                acct_bucket["billing_day_source"] = "manual"
        if monthly_grant_units is not None:
            acct_bucket["monthly_grant_units"] = int(monthly_grant_units)
        if pricing_url is not None:
            if normalized_url is None:
                settings.pop("pricing_url", None)
            else:
                settings["pricing_url"] = normalized_url
        if idle_alert_minutes is not None:
            settings["idle_alert_minutes"] = int(idle_alert_minutes)
        if low_balance_threshold is not None:
            settings["low_balance_threshold"] = round(float(low_balance_threshold), 2)
        if console_history_limit is not None:
            hl_val = int(console_history_limit)
            settings["console_history_limit"] = hl_val
            if isinstance(settings.get("console_history"), list):
                settings["console_history"] = settings["console_history"][:hl_val]
        if reset_observed_rates:
            settings.pop("observed_rates", None)
            notes.append("已清空实测费率缓存")
        if clear_console_history:
            settings["console_history"] = []
            notes.append("已清空控制台执行历史")
        if cleaned_dismiss is not None:
            settings["dismissed_update_version"] = cleaned_dismiss
            notes.append(f"已忽略 v{cleaned_dismiss} 的更新提示")
        return notes

    _, notes = await asyncio.to_thread(update_settings, _mutate)
    notice = "、".join(notes) if notes else "设置已保存"
    return _tool_result(await asyncio.to_thread(_collect_snapshot, notice))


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
async def create_colab_runtime(
    accelerator: str = "CPU",
    name: str = "",
    high_mem: bool = False,
    init_kernel: bool = True,
    work_dir: str = "",
    packages: Optional[list[str]] = None,
    env: Optional[dict[str, str]] = None,
    startup_code: str = "",
    account: str = "",
    ctx: Optional[Context] = None,
) -> types.CallToolResult:
    await _report_progress(ctx, 0.1, 1.0, f"正在向 Google Colab 申请 {accelerator} 服务器…")
    try:
        s = await asyncio.to_thread(
            engine.create_runtime,
            accelerator=accelerator,
            name=name,
            high_mem=high_mem,
            init_kernel=init_kernel,
            work_dir=work_dir,
            packages=packages,
            env=env,
            startup_code=startup_code,
            probe_specs=True,
            account=account,
        )
    except Exception as exc:
        return _error_result(str(exc))

    mark_endpoint_active(s.endpoint)
    _invalidate_accounts_cache()
    await _report_progress(ctx, 1.0, 1.0, f"实例 {s.name} 已就绪")
    hw_label = hardware_label(s.accelerator)
    shape_label = shape_display_label(s.machine_shape)
    resolved_aid = resolve_account_id(load_settings(), account, strict=False)
    sp = engine.get_cached_specs(s.endpoint, account_id=resolved_aid) or {}
    detail_parts = []
    if sp.get("gpu_name") and sp.get("gpu_vram_total_gb") is not None:
        detail_parts.append(f"{sp['gpu_name']} {sp['gpu_vram_total_gb']}GB VRAM")
    if sp.get("ram_total_gb") is not None:
        detail_parts.append(f"{sp['ram_total_gb']}GB RAM")
    detail_note = (
        f"（{' · '.join(detail_parts)}）"
        if detail_parts
        else ("（内核已就绪）" if s.kernel_id else "")
    )
    notice = f"已新建并启动 {hw_label} ({shape_label}) 服务器：{s.name} ({s.endpoint}){detail_note}"
    return _tool_result(
        await asyncio.to_thread(_collect_snapshot, notice, False, False, account)
    )


@mcp.tool(
    name="inspect_colab_runtime",
    title="Inspect Colab Runtime Hardware Specs",
    description="Probe live hardware specs and utilization on an active Google Colab runtime: exact GPU model, VRAM used/total, GPU util & temp, system RAM used/total, vCPU count, /content disk usage, and Python / CUDA / PyTorch versions.",
    meta=MODEL_AND_APP_META,
)
async def inspect_colab_runtime(
    session: str = "",
    account: str = "",
    ctx: Optional[Context] = None,
) -> types.CallToolResult:
    await _report_progress(ctx, 0.2, 1.0, "正在探测云端实例实时硬件参数…")
    try:
        res = await asyncio.to_thread(
            engine.probe_runtime_specs, session=session, account=account
        )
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
        snapshot = await asyncio.to_thread(
            _collect_snapshot, notice, False, False, account
        )
        await _report_progress(ctx, 1.0, 1.0, "硬件探测完成")
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=format_summary(snapshot))],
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
async def stop_colab_runtime(
    endpoint_or_name: str, account: str = ""
) -> types.CallToolResult:
    try:
        label = await asyncio.to_thread(
            engine.stop_runtime, endpoint_or_name, account=account
        )
        drive_mount_manager.clear_endpoint(endpoint_or_name)
        if "(" in label and label.endswith(")"):
            ep_part = label.rsplit("(", 1)[-1].rstrip(")").strip()
            drive_mount_manager.clear_endpoint(ep_part)
        _invalidate_accounts_cache()
        return _tool_result(
            await asyncio.to_thread(
                _collect_snapshot,
                f"已停止并释放云端服务器 {label}",
                False,
                False,
                account,
            )
        )
    except Exception as exc:
        logger.warning("Failed to stop runtime %s: %s", endpoint_or_name, exc)
        return _error_result(f"停止实例 {endpoint_or_name} 失败：{exc}")


@mcp.tool(
    name="restart_colab_kernel",
    title="Restart Colab Kernel",
    description="Restart the remote Python Jupyter kernel on an active Google Colab VM (clears variables and GPU VRAM) without stopping or releasing the VM.",
    meta=MODEL_AND_APP_META,
)
async def restart_colab_kernel(
    session: str = "", account: str = ""
) -> types.CallToolResult:
    try:
        s = await asyncio.to_thread(
            engine.restart_kernel, session=session, account=account
        )
        mark_endpoint_active(s.endpoint)
        return _tool_result(
            await asyncio.to_thread(
                _collect_snapshot,
                f"已重启云端内核：{s.name} ({s.endpoint})",
                False,
                False,
                account,
            )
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
async def run_colab_code(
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
    account: str = "",
    ctx: Optional[Context] = None,
) -> types.CallToolResult:
    await _report_progress(ctx, 0.1, 1.0, "正在 Colab 云端执行 Python 代码…")
    try:
        res = await asyncio.to_thread(
            engine.run_code,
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
            account=account,
        )
        await _report_progress(ctx, 1.0, 1.0, "Python 代码执行完成")
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=format_exec_summary(res))],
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
async def run_colab_shell(
    command: str,
    session: str = "",
    accelerator: str = "",
    high_mem: bool = False,
    auto_create: bool = True,
    auto_stop: bool = False,
    timeout: float = 180.0,
    cwd: str = "",
    account: str = "",
    ctx: Optional[Context] = None,
) -> types.CallToolResult:
    await _report_progress(ctx, 0.1, 1.0, "正在 Colab 云端执行 Shell 命令…")
    try:
        res = await asyncio.to_thread(
            engine.run_shell,
            command=command,
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
            auto_stop=auto_stop,
            timeout=timeout,
            cwd=cwd,
            account=account,
        )
        await _report_progress(ctx, 1.0, 1.0, "Shell 命令执行完成")
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=format_exec_summary(res))],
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
async def run_colab_notebook(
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
    account: str = "",
    ctx: Optional[Context] = None,
) -> types.CallToolResult:
    await _report_progress(ctx, 0.1, 1.0, f"正在 Colab 云端执行 Notebook：{Path(notebook_path).name}…")
    try:
        res = await asyncio.to_thread(
            engine.run_notebook,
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
            account=account,
        )
        await _report_progress(ctx, 1.0, 1.0, "Notebook 执行完成")
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=format_notebook_summary(res))],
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
async def install_colab_packages(
    packages: Optional[list[str]] = None,
    requirements_file: str = "",
    session: str = "",
    accelerator: str = "",
    high_mem: bool = False,
    auto_create: bool = True,
    timeout: float = 300.0,
    account: str = "",
    ctx: Optional[Context] = None,
) -> types.CallToolResult:
    await _report_progress(ctx, 0.1, 1.0, "正在 Colab 云端安装 Python 依赖…")
    try:
        res = await asyncio.to_thread(
            engine.install_packages,
            packages=packages,
            requirements_file=requirements_file,
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
            timeout=timeout,
            account=account,
        )
        await _report_progress(ctx, 1.0, 1.0, "依赖安装完成")
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=format_exec_summary(res))],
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
async def colab_list_files(
    path: str = "/content", session: str = "", account: str = ""
) -> types.CallToolResult:
    try:
        res = await asyncio.to_thread(
            engine.list_files, path=path, session=session, account=account
        )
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
async def colab_upload_file(
    local_path: str,
    remote_path: str = "",
    session: str = "",
    accelerator: str = "",
    high_mem: bool = False,
    auto_create: bool = True,
    account: str = "",
) -> types.CallToolResult:
    try:
        res = await asyncio.to_thread(
            engine.upload_file,
            local_path=local_path,
            remote_path=remote_path,
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
            account=account,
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
    description="Download a file or directory directly from a Google Colab VM to local disk (defaults to ~/Downloads/<name> when local_path is omitted).",
    meta=MODEL_AND_APP_META,
)
async def colab_download_file(
    remote_path: str,
    local_path: str = "",
    session: str = "",
    account: str = "",
) -> types.CallToolResult:
    try:
        res = await asyncio.to_thread(
            engine.download_file,
            remote_path=remote_path,
            local_path=local_path,
            session=session,
            account=account,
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
async def colab_delete_file(
    remote_path: str, session: str = "", account: str = ""
) -> types.CallToolResult:
    try:
        res = await asyncio.to_thread(
            engine.delete_file, remote_path=remote_path, session=session, account=account
        )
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
async def get_colab_web_url(
    session: str = "", account: str = ""
) -> types.CallToolResult:
    try:
        res = await asyncio.to_thread(
            engine.get_web_url, session=session, account=account
        )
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
    description="Save the user's monthly Colab compute-unit grant/renewal day of the month (1-31, or 0 to clear) and optional monthly grant amount (e.g. 100 for Pro, 200 for AI Pro, 500 for Pro+) for the active (or specified) account so the monitor computes renewal countdown and 90-day FIFO expiring units.",
    meta=MODEL_AND_APP_META,
)
async def set_billing_day(
    day_of_month: int,
    monthly_grant_units: int = 0,
    account: str = "",
) -> types.CallToolResult:
    try:
        day = int(day_of_month)
    except (TypeError, ValueError):
        return _error_result("请输入 1 到 31 之间的整数日期（或 0 清除）")
    if day < 0 or day > 31:
        return _error_result("日期必须在 1 到 31 之间（或 0 清除）")
    try:
        mg_val = int(monthly_grant_units)
    except (TypeError, ValueError):
        return _error_result("每月发放额度必须为正整数")
    if mg_val < 0 or mg_val > MAX_MONTHLY_GRANT_UNITS:
        return _error_result(f"每月发放额度必须在 1 到 {MAX_MONTHLY_GRANT_UNITS} CU 之间")

    def _mutate(settings: dict[str, Any]) -> int:
        aid = (
            resolve_account_id(settings, account, strict=True)
            if (account or "").strip()
            else get_active_account_id(settings)
        )
        bucket = get_mutable_account_bucket(settings, aid)
        if mg_val > 0:
            bucket["monthly_grant_units"] = mg_val
        if day == 0:
            bucket.pop("billing_day", None)
            bucket.pop("billing_day_source", None)
        else:
            bucket["billing_day"] = day
            bucket["billing_day_source"] = "manual"
        return int(bucket.get("monthly_grant_units") or 200)

    try:
        _, grant = await asyncio.to_thread(update_settings, _mutate)
    except ValueError as exc:
        return _error_result(str(exc))
    if day == 0:
        notice = "已清除每月发放日设置（下次到账将自动检测）"
    else:
        notice = f"已设置每月 {day} 日发放 (+{grant} CU/月，90 天有效)"
    return _tool_result(
        await asyncio.to_thread(_collect_snapshot, notice, False, False, account)
    )


@mcp.tool(
    name="app_colab_auth",
    title="Manage Google Colab Accounts & OAuth",
    description="App-only tool for multi-account Google Colab management: action='begin' generates OAuth URL, action='complete' exchanges code and activates the account, action='switch' switches active account, action='rename' updates an account's display label, action='sign_out' removes an account.",
    meta=APP_ONLY_META,
)
async def app_colab_auth(
    action: Literal["begin", "complete", "switch", "rename", "sign_out"],
    code: str = "",
    account: str = "",
    label: str = "",
) -> types.CallToolResult:
    act = (action or "").strip().lower()
    if act == "begin":
        try:
            auth_url = await asyncio.to_thread(begin_oauth_flow, label=label)
            payload = {"ok": True, "auth_url": auth_url}
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=f"Auth URL generated: {auth_url}")],
                structuredContent=payload,
            )
        except Exception as exc:
            return _error_result(f"启动授权失败：{exc}")
    if act == "complete":
        try:
            info = await asyncio.to_thread(complete_oauth_flow, code, label=label)
            _invalidate_accounts_cache()
            disp = f"{info['label']} ({info['email']})" if info.get("label") else info["email"]
            snapshot = await asyncio.to_thread(
                _collect_snapshot,
                f"已连接账号 {disp}，直连模式已就绪",
                False,
                False,
                "",
                True,
            )
            return _tool_result(snapshot)
        except (ValueError, RuntimeError) as exc:
            return _error_result(str(exc))
        except Exception as exc:
            logger.warning("OAuth token exchange failed: %s", exc)
            return _error_result(f"授权码验证失败：{exc}")
    if act == "switch":
        try:
            info = await asyncio.to_thread(switch_account, account)
            _invalidate_accounts_cache()
            disp = f"{info['label']} ({info['email']})" if info.get("label") else info["email"]
            snapshot = await asyncio.to_thread(
                _collect_snapshot, f"已切换至账号 {disp}", False, False, "", True
            )
            return _tool_result(snapshot)
        except (ValueError, RuntimeError) as exc:
            return _error_result(str(exc))
    if act == "rename":
        try:
            info = await asyncio.to_thread(rename_account, account, label)
            disp = info["label"] or info["email"]
            snapshot = await asyncio.to_thread(
                _collect_snapshot, f"已更新账号备注为「{disp}」"
            )
            return _tool_result(snapshot)
        except (ValueError, RuntimeError) as exc:
            return _error_result(str(exc))
    if act == "sign_out":
        try:
            removed_id, next_active = await asyncio.to_thread(sign_out, account)
            if removed_id:
                drive_mount_manager.cancel_for_account(removed_id)
            _invalidate_accounts_cache()
            if removed_id and next_active:
                notice = f"已移除账号 {removed_id}，当前已切换至 {next_active}"
            elif removed_id:
                notice = f"已退出账号 {removed_id} 的 Google Colab 授权"
            else:
                notice = "已退出 Google Colab 授权"
            return _tool_result(
                await asyncio.to_thread(_collect_snapshot, notice, False, False, "", True)
            )
        except (ValueError, RuntimeError) as exc:
            return _error_result(str(exc))
    return _error_result(f"不支持的授权操作：{action}")


@mcp.tool(
    name="interrupt_colab_kernel",
    title="Interrupt Colab Kernel Execution",
    description="Send a KeyboardInterrupt (SIGINT) to interrupt currently running code on an active Google Colab kernel without destroying variables or stopping the VM.",
    meta=MODEL_AND_APP_META,
)
async def interrupt_colab_kernel(
    session: str = "", account: str = ""
) -> types.CallToolResult:
    try:
        res = await asyncio.to_thread(
            engine.interrupt_kernel, session=session, account=account
        )
        return types.CallToolResult(
            content=[
                types.TextContent(
                    type="text",
                    text=f"Sent interrupt signal to Colab kernel on session {res['session']} ({res['endpoint']})",
                )
            ],
            structuredContent=res,
        )
    except Exception as exc:
        return _error_result(f"中断云端执行失败：{exc}")


@mcp.tool(
    name="app_console_job",
    title="Manage Streaming Console Code Job",
    description="App-only tool for streaming dashboard console jobs: action='start' launches execution, action='poll' fetches incremental output, action='interrupt' interrupts the running job.",
    meta=APP_ONLY_META,
)
async def app_console_job(
    action: Literal["start", "poll", "interrupt"],
    job_id: str = "",
    code: str = "",
    session: str = "",
    accelerator: str = "",
    high_mem: bool = False,
    auto_create: bool = True,
) -> types.CallToolResult:
    act = (action or "").strip().lower()
    if act == "start":
        try:
            active_aid = get_active_account_id(load_settings()) or ""
            view = await asyncio.to_thread(
                job_manager.start_job,
                code=code,
                session=session,
                accelerator=accelerator,
                high_mem=high_mem,
                auto_create=auto_create,
                account=active_aid,
            )
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=f"Started job {view['job_id']}")],
                structuredContent=view,
            )
        except Exception as exc:
            return _error_result(f"启动执行失败：{exc}")
    if act == "poll":
        try:
            view = await asyncio.to_thread(job_manager.get_job_view, job_id)
            if view.get("finished"):
                view["snapshot"] = await asyncio.to_thread(_collect_snapshot)
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=f"Job {job_id}: {view['status']}")],
                structuredContent=view,
            )
        except Exception as exc:
            return _error_result(f"查询执行进度失败：{exc}")
    if act == "interrupt":
        try:
            res = await asyncio.to_thread(job_manager.interrupt_job, job_id)
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=f"Interrupted job {job_id}")],
                structuredContent=res,
            )
        except Exception as exc:
            return _error_result(f"中断执行失败：{exc}")
    return _error_result(f"不支持的控制台作业操作：{action}")


@mcp.tool(
    name="app_upload_file",
    title="Dashboard Upload File to Colab VM",
    description="App-only tool for uploading a file chosen in the dashboard file browser directly to the active Colab VM directory.",
    meta=APP_ONLY_META,
)
async def app_upload_file(
    filename: str,
    content_base64: str,
    remote_dir: str = "/content",
    session: str = "",
) -> types.CallToolResult:
    try:
        raw_bytes = base64.b64decode(content_base64 or "", validate=True)
        res = await asyncio.to_thread(
            engine.upload_bytes,
            filename=filename,
            content_bytes=raw_bytes,
            remote_dir=remote_dir,
            session=session,
        )
        return types.CallToolResult(
            content=[
                types.TextContent(
                    type="text",
                    text=f"Uploaded '{res['filename']}' ({res['size_bytes']} bytes) -> {res['remote_path']}",
                )
            ],
            structuredContent=res,
        )
    except Exception as exc:
        return _error_result(f"上传文件失败：{exc}")


@mcp.tool(
    name="mount_colab_drive",
    title="Mount Google Drive on Colab VM",
    description=(
        "Mount Google Drive onto an active Google Colab VM using Colab's official credentials-propagation protocol "
        "(no rclone or third-party binaries). Two-step flow: "
        "1) Call action='start' (with optional session/mount_path/account). If Google requires one-time browser approval, "
        "it returns status='awaiting_auth' with job_id and auth_url — show auth_url to the user and ask them to click Allow "
        "for the matching Google account, then reply when done. "
        "2) Call action='confirm' with that job_id to finish mounting /content/drive/MyDrive. "
        "Also supports action='status' and action='cancel'."
    ),
    meta=MODEL_AND_APP_META,
)
async def mount_colab_drive(
    action: Literal["start", "confirm", "status", "cancel"] = "start",
    session: str = "",
    job_id: str = "",
    mount_path: str = DEFAULT_MOUNT_PATH,
    account: str = "",
) -> types.CallToolResult:
    act = (action or "start").strip().lower()
    try:
        if act == "start":
            job = await asyncio.to_thread(
                drive_mount_manager.start_mount,
                session=session,
                mount_path=mount_path,
                account=account,
            )
            status = job.get("status")
            if status == "error":
                return _error_result(str(job.get("error") or "挂载 Google Drive 失败"))
            payload: dict[str, Any] = {"ok": True, "drive_job": job}
            if status == "mounted":
                payload["snapshot"] = await asyncio.to_thread(
                    _collect_snapshot, job.get("message"), False, False, account
                )
                text = str(job.get("message") or f"Google Drive 已挂载到 {job.get('mount_path')}/MyDrive")
            elif status == "awaiting_auth" and job.get("auth_url"):
                acct_hint = job.get("account_email") or "当前账号"
                text = (
                    f"等待浏览器授权挂载 Google Drive（job_id: {job['job_id']}，目标路径: {job['mount_path']}/MyDrive）。\n"
                    f"请让用户在浏览器打开以下 Google 官方链接，选择 {acct_hint} 并点击「Continue / 允许」（无需复制代码）：\n"
                    f"{job['auth_url']}\n"
                    f"用户确认点完「Continue / 允许」后，立即调用 mount_colab_drive(action='confirm', job_id='{job['job_id']}') 完成挂载。"
                )
            else:
                text = str(job.get("message") or f"Drive 挂载状态：{status}")
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=text)],
                structuredContent=payload,
            )
        if act == "confirm":
            job = await asyncio.to_thread(drive_mount_manager.confirm_auth, job_id)
            if job.get("status") == "error":
                return _error_result(str(job.get("error") or "Google Drive 挂载失败"))
            notice = job.get("message") if job.get("status") == "mounted" else None
            snap = await asyncio.to_thread(_collect_snapshot, notice, False, False, account)
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=str(job.get("message") or ""))],
                structuredContent={"ok": True, "drive_job": job, "snapshot": snap},
            )
        if act == "status":
            job = (
                drive_mount_manager.get_job(job_id)
                if job_id
                else drive_mount_manager.get_job_for_endpoint(session)
            )
            return types.CallToolResult(
                content=[
                    types.TextContent(
                        type="text",
                        text=str((job or {}).get("message") or "当前无进行中的 Google Drive 挂载任务"),
                    )
                ],
                structuredContent={"ok": True, "drive_job": job},
            )
        if act == "cancel":
            job = drive_mount_manager.cancel_mount(job_id=job_id, endpoint=session)
            snap = await asyncio.to_thread(
                _collect_snapshot, "已取消 Google Drive 挂载", False, False, account
            )
            return types.CallToolResult(
                content=[types.TextContent(type="text", text="已取消 Google Drive 挂载")],
                structuredContent={"ok": True, "drive_job": job, "snapshot": snap},
            )
        return _error_result(f"不支持的挂载操作：{action}")
    except (ValueError, RuntimeError) as exc:
        return _error_result(str(exc))
    except Exception as exc:
        logger.warning("Drive mount action '%s' failed: %s", act, exc)
        return _error_result(f"挂载 Google Drive 失败：{exc}")


def main() -> None:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--data-dir", dest="data_dir", default=None)
    args, _ = parser.parse_known_args()
    data_dir = args.data_dir or os.environ.get("COLAB_MONITOR_DATA_DIR")
    if data_dir:
        set_data_dir(data_dir)
    check_and_notify_on_startup()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

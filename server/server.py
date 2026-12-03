"""Colab Monitor MCP Server — slim async entrypoint & tool registry."""

import argparse
import asyncio
import base64
import logging
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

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
    StateStore,
    begin_oauth_flow,
    complete_oauth_flow,
    create_colab_client,
    fetch_raw_ccu_info,
    get_user_email,
    load_credentials_silent,
    shape_display_label,
    sign_out,
)
from colab_engine import (  # noqa: E402
    ColabEngine,
    build_colab_web_url,
    hardware_label,
)
from console_jobs import ConsoleJob, ConsoleJobManager  # noqa: E402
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
    get_console_history,
    get_data_dir,
    load_settings,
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
)


def _record_console_history(
    code: str,
    res: dict[str, Any],
    fallback_session: str = "",
    fallback_hw: str = "CPU",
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


def _collect_colab_cloud(
    force_pricing_refresh: bool = False,
) -> tuple[dict[str, Any], Optional[str]]:
    settings = load_settings()
    renewal = compute_renewal_info(settings)
    base_catalog, pricing_meta = load_pricing_catalog(
        force_remote=force_pricing_refresh
    )

    creds, auth_error = load_credentials_silent()
    if creds is None:
        merged_catalog, obs_count = build_merged_catalog(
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

    email = get_user_email(creds)
    session, client = create_colab_client(creds)

    usage_data: Optional[dict[str, Any]] = None
    eligible_gpus: list[str] = []
    ineligible_gpus: list[str] = []
    eligible_tpus: list[str] = []
    assignments_data: list[dict[str, Any]] = []
    errors: list[str] = []
    auto_notice: Optional[str] = None

    try:
        raw_ccu = fetch_raw_ccu_info(session)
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
        updated_settings, auto_notice = update_balance_tracking(balance)
        if updated_settings:
            settings = updated_settings
        renewal = compute_renewal_info(settings)
        renewal["next_expiring"] = compute_expiring_info(settings, balance)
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


def _collect_snapshot(
    notice: Optional[str] = None,
    force_pricing_refresh: bool = False,
    force_update_check: bool = False,
) -> dict[str, Any]:
    cloud, auto_notice = _collect_colab_cloud(
        force_pricing_refresh=force_pricing_refresh
    )
    settings = load_settings()
    update_info = collect_update_info(settings, force_check=force_update_check)
    prefs = collect_preferences(settings)
    alerts = evaluate_alerts(
        cloud.get("assignments") or [],
        cloud.get("usage"),
        prefs,
    )
    history = get_console_history(settings)
    final_notice = notice or auto_notice
    return {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "cloud": cloud,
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
    description="Fetch live Google Colab Compute Units balance, burn rate, eligible GPUs/TPUs, per-model billing rates, monthly renewal info, and active cloud runtimes (with kernel state). Works completely without VS Code.",
    meta=MODEL_AND_APP_META,
)
async def get_colab_status() -> types.CallToolResult:
    return _tool_result(await asyncio.to_thread(_collect_snapshot))


@mcp.tool(
    name="refresh_colab_pricing",
    title="Refresh Colab Models & Pricing",
    description="Immediately refresh Google Colab's live eligible/ineligible GPU & TPU list, auto-calibrate active runtime CU/hr rate, and sync the latest remote per-model billing catalog.",
    meta=MODEL_AND_APP_META,
)
async def refresh_colab_pricing() -> types.CallToolResult:
    snap = await asyncio.to_thread(_collect_snapshot, None, True, False)
    pm = snap["cloud"].get("pricing_meta") or {}
    if pm.get("sync_error"):
        snap["notice"] = (
            f"已刷新 Colab 实时机型列表（远端费率表暂不可达，已使用本地费率：{pm['sync_error']}）"
        )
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
async def check_colab_monitor_update() -> types.CallToolResult:
    snap = await asyncio.to_thread(_collect_snapshot, None, False, True)
    upd = snap.get("update") or {}
    if upd.get("error"):
        snap["notice"] = f"检查更新失败：{upd['error']}"
    elif upd.get("has_update"):
        def _clear_dismiss(s: dict[str, Any]) -> bool:
            return s.pop("dismissed_update_version", None) is not None

        _, cleared = await asyncio.to_thread(update_settings, _clear_dismiss)
        if cleared:
            upd["dismissed"] = False
        snap["notice"] = f"发现新版本 v{upd['latest_version']}（当前 v{upd['current_version']}）"
    else:
        snap["notice"] = f"当前已是最新版本 v{upd.get('current_version', get_plugin_version())}"
    return _tool_result(snap)


@mcp.tool(
    name="update_colab_monitor_settings",
    title="Update Colab Monitor Settings",
    description="Persist user preferences for the Colab Monitor dashboard (polling interval, default accelerator, billing day & monthly grant, idle/low-balance alerts, console history limit, auto update check, custom pricing URL, or cache resets).",
    meta=APP_ONLY_META,
)
async def update_colab_monitor_settings(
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
        if billing_day is not None:
            d = int(billing_day)
            if d == 0:
                settings.pop("billing_day", None)
                settings.pop("billing_day_source", None)
            else:
                settings["billing_day"] = d
                settings["billing_day_source"] = "manual"
        if monthly_grant_units is not None:
            settings["monthly_grant_units"] = int(monthly_grant_units)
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
        return notes

    _, notes = await asyncio.to_thread(update_settings, _mutate)
    notice = "、".join(notes) if notes else "设置已保存"
    return _tool_result(await asyncio.to_thread(_collect_snapshot, notice))


@mcp.tool(
    name="dismiss_colab_update",
    title="Dismiss Plugin Update Notice",
    description="Dismiss the bottom-right update notification popup for the specified version.",
    meta=APP_ONLY_META,
)
async def dismiss_colab_update(version: str) -> types.CallToolResult:
    cleaned = (version or "").strip().lstrip("vV")
    if not cleaned:
        return _error_result("未指定要忽略的版本号")

    def _mutate(settings: dict[str, Any]) -> None:
        settings["dismissed_update_version"] = cleaned

    await asyncio.to_thread(update_settings, _mutate)
    return _tool_result(
        await asyncio.to_thread(_collect_snapshot, f"已忽略 v{cleaned} 的更新提示")
    )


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
        )
    except Exception as exc:
        return _error_result(str(exc))

    mark_endpoint_active(s.endpoint)
    await _report_progress(ctx, 1.0, 1.0, f"实例 {s.name} 已就绪")
    hw_label = hardware_label(s.accelerator)
    shape_label = shape_display_label(s.machine_shape)
    sp = engine.get_cached_specs(s.endpoint) or {}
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
    return _tool_result(await asyncio.to_thread(_collect_snapshot, notice))


@mcp.tool(
    name="inspect_colab_runtime",
    title="Inspect Colab Runtime Hardware Specs",
    description="Probe live hardware specs and utilization on an active Google Colab runtime: exact GPU model, VRAM used/total, GPU util & temp, system RAM used/total, vCPU count, /content disk usage, and Python / CUDA / PyTorch versions.",
    meta=MODEL_AND_APP_META,
)
async def inspect_colab_runtime(
    session: str = "",
    ctx: Optional[Context] = None,
) -> types.CallToolResult:
    await _report_progress(ctx, 0.2, 1.0, "正在探测云端实例实时硬件参数…")
    try:
        res = await asyncio.to_thread(engine.probe_runtime_specs, session=session)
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
        snapshot = await asyncio.to_thread(_collect_snapshot, notice)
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
async def stop_colab_runtime(endpoint_or_name: str) -> types.CallToolResult:
    try:
        label = await asyncio.to_thread(engine.stop_runtime, endpoint_or_name)
        return _tool_result(
            await asyncio.to_thread(
                _collect_snapshot, f"已停止并释放云端服务器 {label}"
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
async def restart_colab_kernel(session: str = "") -> types.CallToolResult:
    try:
        s = await asyncio.to_thread(engine.restart_kernel, session=session)
        mark_endpoint_active(s.endpoint)
        return _tool_result(
            await asyncio.to_thread(
                _collect_snapshot, f"已重启云端内核：{s.name} ({s.endpoint})"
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
async def colab_list_files(path: str = "/content", session: str = "") -> types.CallToolResult:
    try:
        res = await asyncio.to_thread(engine.list_files, path=path, session=session)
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
) -> types.CallToolResult:
    try:
        res = await asyncio.to_thread(
            engine.download_file,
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
async def colab_delete_file(remote_path: str, session: str = "") -> types.CallToolResult:
    try:
        res = await asyncio.to_thread(
            engine.delete_file, remote_path=remote_path, session=session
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
async def get_colab_web_url(session: str = "") -> types.CallToolResult:
    try:
        res = await asyncio.to_thread(engine.get_web_url, session=session)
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
async def set_billing_day(
    day_of_month: int,
    monthly_grant_units: int = 0,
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
        if mg_val > 0:
            settings["monthly_grant_units"] = mg_val
        if day == 0:
            settings.pop("billing_day", None)
            settings.pop("billing_day_source", None)
        else:
            settings["billing_day"] = day
            settings["billing_day_source"] = "manual"
        return int(settings.get("monthly_grant_units") or 200)

    _, grant = await asyncio.to_thread(update_settings, _mutate)
    if day == 0:
        notice = "已清除每月发放日设置（下次到账将自动检测）"
    else:
        notice = f"已设置每月 {day} 日发放 (+{grant} CU/月，90 天有效)"
    return _tool_result(await asyncio.to_thread(_collect_snapshot, notice))


@mcp.tool(
    name="app_run_colab_code",
    title="Dashboard Quick Execute on Colab",
    description="App-only tool for running code from the Colab Monitor dashboard UI with inline image previews and refreshed snapshot.",
    meta=APP_ONLY_META,
)
async def app_run_colab_code(
    code: str,
    session: str = "",
    accelerator: str = "",
    high_mem: bool = False,
    auto_create: bool = True,
    ctx: Optional[Context] = None,
) -> types.CallToolResult:
    await _report_progress(ctx, 0.1, 1.0, "正在直连控制台执行代码…")
    try:
        res = await asyncio.to_thread(
            engine.run_code,
            code=code,
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
            auto_stop=False,
            timeout=180.0,
            include_image_preview=True,
        )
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
        await asyncio.to_thread(
            append_console_history,
            {
                "id": uuid.uuid4().hex[:10],
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "code": code,
                "session": res.get("session") or session,
                "hardware": res.get("hardware") or accelerator or "CPU",
                "ok": bool(res.get("ok")),
                "elapsed_seconds": res.get("elapsed_seconds"),
                "output_preview": preview_text,
            },
        )
        snapshot = await asyncio.to_thread(_collect_snapshot)
        await _report_progress(ctx, 1.0, 1.0, "执行完成")
        payload = {"ok": res["ok"], "execution": res, "snapshot": snapshot}
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=format_exec_summary(res))],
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
async def begin_colab_auth() -> types.CallToolResult:
    try:
        auth_url = await asyncio.to_thread(begin_oauth_flow)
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
async def complete_colab_auth(code: str) -> types.CallToolResult:
    try:
        await asyncio.to_thread(complete_oauth_flow, code)
        snapshot = await asyncio.to_thread(
            _collect_snapshot, "Google Colab 授权成功，直连模式已就绪"
        )
        return _tool_result(snapshot)
    except (ValueError, RuntimeError) as exc:
        return _error_result(str(exc))
    except Exception as exc:
        logger.warning("OAuth token exchange failed: %s", exc)
        return _error_result(f"授权码验证失败：{exc}")


@mcp.tool(
    name="sign_out_colab",
    title="Sign Out Google Colab",
    description="Remove stored Google Colab OAuth token from the OS keyring.",
    meta=APP_ONLY_META,
)
async def sign_out_colab() -> types.CallToolResult:
    await asyncio.to_thread(sign_out)
    return _tool_result(
        await asyncio.to_thread(_collect_snapshot, "已退出 Google Colab 授权")
    )


@mcp.tool(
    name="interrupt_colab_kernel",
    title="Interrupt Colab Kernel Execution",
    description="Send a KeyboardInterrupt (SIGINT) to interrupt currently running code on an active Google Colab kernel without destroying variables or stopping the VM.",
    meta=MODEL_AND_APP_META,
)
async def interrupt_colab_kernel(session: str = "") -> types.CallToolResult:
    try:
        res = await asyncio.to_thread(engine.interrupt_kernel, session=session)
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
    name="app_start_colab_code",
    title="Start Streaming Console Code Job",
    description="App-only tool to launch a streaming Python/IPython job on Google Colab so the dashboard can poll live output and interrupt execution.",
    meta=APP_ONLY_META,
)
async def app_start_colab_code(
    code: str,
    session: str = "",
    accelerator: str = "",
    high_mem: bool = False,
    auto_create: bool = True,
) -> types.CallToolResult:
    try:
        view = await asyncio.to_thread(
            job_manager.start_job,
            code=code,
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
        )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=f"Started job {view['job_id']}")],
            structuredContent=view,
        )
    except Exception as exc:
        return _error_result(f"启动执行失败：{exc}")


@mcp.tool(
    name="app_poll_colab_job",
    title="Poll Streaming Console Code Job",
    description="App-only tool to fetch incremental live stdout/stderr/display output and completion status for a streaming console job.",
    meta=APP_ONLY_META,
)
async def app_poll_colab_job(job_id: str) -> types.CallToolResult:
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


@mcp.tool(
    name="app_interrupt_colab_job",
    title="Interrupt Streaming Console Code Job",
    description="App-only tool to interrupt an active streaming console job by job_id.",
    meta=APP_ONLY_META,
)
async def app_interrupt_colab_job(job_id: str) -> types.CallToolResult:
    try:
        res = await asyncio.to_thread(job_manager.interrupt_job, job_id)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=f"Interrupted job {job_id}")],
            structuredContent=res,
        )
    except Exception as exc:
        return _error_result(f"中断执行失败：{exc}")


@mcp.tool(
    name="app_upload_colab_file",
    title="Dashboard Upload File to Colab VM",
    description="App-only tool for uploading a file chosen in the dashboard file browser directly to the active Colab VM directory.",
    meta=APP_ONLY_META,
)
async def app_upload_colab_file(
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
    name="stop_colab_assignment",
    title="Stop Colab Assignment",
    description="App alias to stop an active Google Colab cloud runtime by endpoint ID.",
    meta=APP_ONLY_META,
)
async def stop_colab_assignment(endpoint: str) -> types.CallToolResult:
    return await stop_colab_runtime(endpoint)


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

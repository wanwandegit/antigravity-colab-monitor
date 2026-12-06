"""Human-readable text summaries for MCP tool results."""

from __future__ import annotations

from typing import Any


def format_summary(snapshot: dict[str, Any]) -> str:
    cloud = snapshot["cloud"]
    lines: list[str] = ["Colab Monitor Status:"]
    if cloud["authenticated"]:
        email = cloud.get("email") or "已登录"
        acct_label = (cloud.get("account_label") or "").strip()
        acct_display = f"{acct_label} ({email})" if acct_label else email
        lines.append(f"- Google Account: {acct_display}")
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
                f"- Next Monthly Grant: {renewal['next_renewal_date']} "
                f"(in {renewal['days_until_renewal']} days; day {renewal['billing_day']} of month, +{renewal.get('monthly_grant_units', 200)} CU)"
            )
        exp = renewal.get("next_expiring")
        if exp:
            src_tag = (
                "recorded"
                if exp.get("source") == "recorded"
                else "estimated via 90-day FIFO"
            )
            lines.append(
                f"- Soonest Expiring Units: {exp['units']:.2f} CU on {exp['expires_at']} "
                f"(in {exp['days_until_expiry']} days; {src_tag})"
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

        alerts = snapshot.get("alerts") or {}
        low_bal = alerts.get("low_balance") or {}
        if low_bal.get("active"):
            lines.append(
                f"- Low Balance Alert: {low_bal['balance']:.2f} CU <= threshold {low_bal['threshold']:.2f} CU"
            )
        for idle_item in alerts.get("idle_runtimes") or []:
            lbl = idle_item.get("name") or idle_item.get("endpoint")
            lines.append(
                f"- Idle Runtime Alert: {lbl} ({idle_item.get('hardware')}) idle for {idle_item.get('idle_minutes')} min"
            )
    else:
        lines.append(
            "- Google Account: Not signed in yet (open Colab Monitor panel to sign in with Google OAuth)."
        )

    accounts_info = snapshot.get("accounts") or {}
    items = accounts_info.get("items") or []
    if len(items) > 1:
        lines.append(f"- All Connected Accounts ({len(items)}):")
        for acc in items:
            tag = " [ACTIVE]" if acc.get("active") else ""
            lbl = f"{acc['label']} ({acc['email']})" if acc.get("label") else str(acc.get("email") or acc.get("id"))
            if acc.get("error"):
                lines.append(f"  - {lbl}{tag}: error={acc['error']}")
            else:
                bal = acc.get("balance")
                bal_str = f"{bal:.2f} CU" if isinstance(bal, (int, float)) else "unknown CU"
                rate = acc.get("rate_hourly") or 0.0
                cnt = acc.get("assignments_count") or 0
                lines.append(
                    f"  - {lbl}{tag}: {bal_str} | Rate: {rate:.2f}/hr | Active: {cnt}"
                )
        other_cnt = accounts_info.get("other_active_count") or 0
        if other_cnt > 0:
            other_rate = accounts_info.get("other_rate_hourly") or 0.0
            lines.append(
                f"- Other Accounts Warning: {other_cnt} active runtime(s) burning {other_rate:.2f} CU/hr on non-active account(s)!"
            )

    if snapshot.get("notice"):
        lines.append(f"- Notice: {snapshot['notice']}")
    return "\n".join(lines)


def format_exec_summary(res: dict[str, Any]) -> str:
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


def format_notebook_summary(res: dict[str, Any]) -> str:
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
                lines.append(
                    err.get("traceback") or f"{err.get('ename')}: {err.get('evalue')}"
                )
    return "\n".join(lines)

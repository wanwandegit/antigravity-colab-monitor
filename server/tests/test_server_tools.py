import inspect
import json
from pathlib import Path

import pytest

import server
import settings as settings_mod


@pytest.fixture
def isolated_data_dir(tmp_path):
    prev = settings_mod.get_data_dir()
    settings_mod.set_data_dir(tmp_path)
    yield tmp_path
    settings_mod.set_data_dir(prev)


@pytest.mark.asyncio
async def test_all_tools_registered_async_and_clean_schemas():
    tools = await server.mcp.list_tools()
    tool_names = {t.name for t in tools}
    assert len(tools) == 22

    removed = {
        "app_run_colab_code",
        "stop_colab_assignment",
        "refresh_colab_pricing",
        "check_colab_monitor_update",
        "dismiss_colab_update",
        "begin_colab_auth",
        "complete_colab_auth",
        "sign_out_colab",
        "app_start_colab_code",
        "app_poll_colab_job",
        "app_interrupt_colab_job",
        "update_colab_monitor_settings",
        "app_upload_colab_file",
    }
    assert tool_names.isdisjoint(removed)

    app_only = {
        t.name
        for t in tools
        if (t.meta or {}).get("ui", {}).get("visibility") == ["app"]
    }
    assert app_only == {
        "app_update_settings",
        "app_colab_auth",
        "app_console_job",
        "app_upload_file",
    }
    assert "mount_colab_drive" in tool_names

    for tool in tools:
        props = tool.input_schema.get("properties") or {}
        assert "ctx" not in props, f"Tool {tool.name} leaked Context into input_schema"

        fn = getattr(server, tool.name)
        assert inspect.iscoroutinefunction(fn), f"Tool {tool.name} should be async"


@pytest.mark.asyncio
async def test_all_tools_fit_under_64_char_limit_even_under_repo_dir_name():
    """Antigravity prefixes plugin tools as mcp_<dir>_<server_key>_<tool_name> with a 64-char cap."""
    mcp_cfg_path = Path(__file__).resolve().parents[2] / "mcp_config.json"
    mcp_cfg = json.loads(mcp_cfg_path.read_text(encoding="utf-8"))
    server_keys = list((mcp_cfg.get("mcpServers") or {}).keys())
    assert server_keys, "mcp_config.json must declare at least one MCP server"

    tools = await server.mcp.list_tools()
    for plugin_dir in ("colab-monitor", "antigravity-colab-monitor"):
        for server_key in server_keys:
            for tool in tools:
                full_id = f"mcp_{plugin_dir}_{server_key}_{tool.name}"
                assert len(full_id) <= 64, (
                    f"Tool identifier exceeds 64-char limit ({len(full_id)}): {full_id}"
                )


@pytest.mark.asyncio
async def test_get_colab_status_refresh_pricing_and_check_update(
    isolated_data_dir, monkeypatch
):
    calls: list[tuple] = []

    def fake_collect(
        notice=None,
        force_pricing_refresh=False,
        force_update_check=False,
        account="",
        force_all_accounts=False,
    ):
        calls.append((notice, force_pricing_refresh, force_update_check, account, force_all_accounts))
        return {
            "updated_at": "2026-04-01T00:00:00+00:00",
            "cloud": {
                "authenticated": True,
                "pricing_meta": {
                    "source": "remote",
                    "observed_count": 2,
                    "sync_error": None,
                },
            },
            "update": {
                "current_version": "0.6.0",
                "latest_version": "0.7.0",
                "has_update": True,
                "dismissed": True,
                "error": None,
            },
            "notice": notice,
        }

    monkeypatch.setattr(server, "_collect_snapshot", fake_collect)
    settings_mod.save_settings({"dismissed_update_version": "0.7.0"})

    plain = await server.get_colab_status()
    assert not plain.is_error
    assert plain.structured_content["notice"] is None
    assert calls[-1] == (None, False, False, "", False)

    refreshed = await server.get_colab_status(refresh_pricing=True)
    assert not refreshed.is_error
    assert "远端最新费率表" in refreshed.structured_content["notice"]
    assert "2 项实测费率" in refreshed.structured_content["notice"]
    assert calls[-1] == (None, True, False, "", False)

    checked = await server.get_colab_status(check_update=True, all_accounts=True)
    assert not checked.is_error
    assert "发现新版本 v0.7.0" in checked.structured_content["notice"]
    assert checked.structured_content["update"]["dismissed"] is False
    assert "dismissed_update_version" not in settings_mod.load_settings()
    assert calls[-1] == (None, False, True, "", True)


@pytest.mark.asyncio
async def test_update_settings_validation_and_persistence(isolated_data_dir, monkeypatch):
    monkeypatch.setattr(
        server,
        "_collect_snapshot",
        lambda notice=None, **kw: {
            "updated_at": "2026-04-01T00:00:00+00:00",
            "cloud": {"authenticated": False},
            "preferences": settings_mod.collect_preferences(settings_mod.load_settings()),
            "notice": notice,
        },
    )

    bad_poll = await server.app_update_settings(poll_interval_seconds=7)
    assert bad_poll.is_error is True

    bad_day = await server.app_update_settings(billing_day=40)
    assert bad_day.is_error is True

    bad_http = await server.app_update_settings(
        pricing_url="http://insecure.example/p.json"
    )
    assert bad_http.is_error is True

    bad_grant = await server.app_update_settings(monthly_grant_units=0)
    assert bad_grant.is_error is True

    bad_idle = await server.app_update_settings(idle_alert_minutes=-1)
    assert bad_idle.is_error is True

    bad_low = await server.app_update_settings(low_balance_threshold=-5.0)
    assert bad_low.is_error is True

    bad_hist = await server.app_update_settings(console_history_limit=100)
    assert bad_hist.is_error is True

    ok = await server.app_update_settings(
        poll_interval_seconds=30,
        default_accelerator="l4",
        auto_check_updates=False,
        billing_day=15,
        monthly_grant_units=350,
        pricing_url="https://mirror.example/pricing.json",
        idle_alert_minutes=30,
        low_balance_threshold=25.5,
        console_history_limit=15,
    )
    assert not ok.is_error
    saved = settings_mod.load_settings()
    assert saved["poll_interval_seconds"] == 30
    assert saved["default_accelerator"] == "L4"
    assert saved["auto_check_updates"] is False
    assert saved["billing_day"] == 15
    assert saved["monthly_grant_units"] == 350
    assert saved["pricing_url"] == "https://mirror.example/pricing.json"
    assert saved["idle_alert_minutes"] == 30
    assert saved["low_balance_threshold"] == 25.5
    assert saved["console_history_limit"] == 15

    # Clear console history works cleanly
    settings_mod.append_console_history({"id": "a", "code": "print(1)", "ok": True})
    assert len(settings_mod.get_console_history(settings_mod.load_settings())) == 1
    cleared = await server.app_update_settings(clear_console_history=True)
    assert not cleared.is_error
    assert settings_mod.get_console_history(settings_mod.load_settings()) == []


@pytest.mark.asyncio
async def test_dismiss_update_via_settings_and_billing_day(
    isolated_data_dir, monkeypatch
):
    monkeypatch.setattr(
        server,
        "_collect_snapshot",
        lambda notice=None, *a, **kw: {
            "updated_at": "2026-04-01T00:00:00+00:00",
            "cloud": {"authenticated": False},
            "notice": notice,
        },
    )

    err = await server.app_update_settings(dismiss_update_version="")
    assert err.is_error is True

    ok = await server.app_update_settings(dismiss_update_version="v0.7.0")
    assert not ok.is_error
    assert settings_mod.load_settings()["dismissed_update_version"] == "0.7.0"
    assert ok.structured_content["notice"] == "已忽略 v0.7.0 的更新提示"

    bad_day = await server.set_billing_day(99)
    assert bad_day.is_error is True

    ok_day = await server.set_billing_day(18, 200)
    assert not ok_day.is_error
    assert settings_mod.load_settings()["billing_day"] == 18


@pytest.mark.asyncio
async def test_app_colab_auth_actions(isolated_data_dir, monkeypatch):
    monkeypatch.setattr(
        server, "begin_oauth_flow", lambda label="": f"https://auth.example/oauth?l={label}"
    )
    completed_calls: list[tuple[str, str]] = []

    def fake_complete(code: str, label: str = ""):
        completed_calls.append((code, label))
        return {"id": "a@test.com", "email": "a@test.com", "label": label}

    monkeypatch.setattr(server, "complete_oauth_flow", fake_complete)
    monkeypatch.setattr(
        server,
        "switch_account",
        lambda acc: {"id": acc, "email": acc, "label": "工作号"},
    )
    monkeypatch.setattr(
        server,
        "rename_account",
        lambda acc, lbl: {"id": acc or "a@test.com", "email": "a@test.com", "label": lbl},
    )
    signed_out: list[str] = []
    monkeypatch.setattr(
        server,
        "sign_out",
        lambda acc="": (signed_out.append(acc) or (acc or "a@test.com"), None),
    )
    monkeypatch.setattr(
        server,
        "_collect_snapshot",
        lambda notice=None, *a, **kw: {
            "updated_at": "2026-04-01T00:00:00+00:00",
            "cloud": {"authenticated": True},
            "notice": notice,
        },
    )

    res_begin = await server.app_colab_auth(action="begin", label="主号")
    assert not res_begin.is_error
    assert res_begin.structured_content["auth_url"] == "https://auth.example/oauth?l=主号"

    res_complete = await server.app_colab_auth(action="complete", code="code-123", label="主号")
    assert not res_complete.is_error
    assert completed_calls == [("code-123", "主号")]
    assert "已连接账号" in res_complete.structured_content["notice"]

    res_switch = await server.app_colab_auth(action="switch", account="b@test.com")
    assert not res_switch.is_error
    assert "已切换至账号" in res_switch.structured_content["notice"]

    res_rename = await server.app_colab_auth(action="rename", account="a@test.com", label="VIP")
    assert not res_rename.is_error
    assert "VIP" in res_rename.structured_content["notice"]

    res_signout = await server.app_colab_auth(action="sign_out", account="a@test.com")
    assert not res_signout.is_error
    assert signed_out == ["a@test.com"]
    assert "已退出" in res_signout.structured_content["notice"]

    res_bad = await server.app_colab_auth(action="invalid")  # type: ignore[arg-type]
    assert res_bad.is_error is True


@pytest.mark.asyncio
async def test_app_console_job_actions(isolated_data_dir, monkeypatch):
    monkeypatch.setattr(
        server.job_manager,
        "start_job",
        lambda **kw: {"ok": True, "job_id": "job-42", "status": "starting", "args": kw},
    )
    monkeypatch.setattr(
        server.job_manager,
        "get_job_view",
        lambda jid: {"ok": True, "job_id": jid, "status": "done", "finished": True},
    )
    monkeypatch.setattr(
        server.job_manager,
        "interrupt_job",
        lambda jid: {"ok": True, "job_id": jid, "interrupting": True},
    )
    monkeypatch.setattr(
        server,
        "_collect_snapshot",
        lambda notice=None, **kw: {
            "updated_at": "2026-04-01T00:00:00+00:00",
            "cloud": {"authenticated": True},
            "notice": notice,
        },
    )

    res_start = await server.app_console_job(action="start", code="print(1)", accelerator="T4")
    assert not res_start.is_error
    assert res_start.structured_content["job_id"] == "job-42"

    res_poll = await server.app_console_job(action="poll", job_id="job-42")
    assert not res_poll.is_error
    assert res_poll.structured_content["finished"] is True
    assert "snapshot" in res_poll.structured_content

    res_int = await server.app_console_job(action="interrupt", job_id="job-42")
    assert not res_int.is_error
    assert res_int.structured_content["interrupting"] is True

    res_bad = await server.app_console_job(action="unknown")  # type: ignore[arg-type]
    assert res_bad.is_error is True

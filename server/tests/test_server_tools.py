import inspect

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
    assert len(tools) == 28
    assert "app_run_colab_code" not in tool_names
    assert "stop_colab_assignment" not in tool_names

    for tool in tools:
        props = tool.input_schema.get("properties") or {}
        assert "ctx" not in props, f"Tool {tool.name} leaked Context into input_schema"

        fn = getattr(server, tool.name)
        assert inspect.iscoroutinefunction(fn), f"Tool {tool.name} should be async"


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

    bad_poll = await server.update_colab_monitor_settings(poll_interval_seconds=7)
    assert bad_poll.is_error is True

    bad_day = await server.update_colab_monitor_settings(billing_day=40)
    assert bad_day.is_error is True

    bad_http = await server.update_colab_monitor_settings(
        pricing_url="http://insecure.example/p.json"
    )
    assert bad_http.is_error is True

    bad_grant = await server.update_colab_monitor_settings(monthly_grant_units=0)
    assert bad_grant.is_error is True

    bad_idle = await server.update_colab_monitor_settings(idle_alert_minutes=-1)
    assert bad_idle.is_error is True

    bad_low = await server.update_colab_monitor_settings(low_balance_threshold=-5.0)
    assert bad_low.is_error is True

    bad_hist = await server.update_colab_monitor_settings(console_history_limit=100)
    assert bad_hist.is_error is True

    ok = await server.update_colab_monitor_settings(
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
    cleared = await server.update_colab_monitor_settings(clear_console_history=True)
    assert not cleared.is_error
    assert settings_mod.get_console_history(settings_mod.load_settings()) == []


@pytest.mark.asyncio
async def test_dismiss_update_and_billing_day(isolated_data_dir, monkeypatch):
    monkeypatch.setattr(
        server,
        "_collect_snapshot",
        lambda notice=None, **kw: {
            "updated_at": "2026-04-01T00:00:00+00:00",
            "cloud": {"authenticated": False},
            "notice": notice,
        },
    )

    err = await server.dismiss_colab_update("")
    assert err.is_error is True

    ok = await server.dismiss_colab_update("v0.5.0")
    assert not ok.is_error
    assert settings_mod.load_settings()["dismissed_update_version"] == "0.5.0"

    bad_day = await server.set_billing_day(99)
    assert bad_day.is_error is True

    ok_day = await server.set_billing_day(18, 200)
    assert not ok_day.is_error
    assert settings_mod.load_settings()["billing_day"] == 18

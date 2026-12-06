import alerts as alerts_mod


def test_idle_tracking_and_low_balance_alerts():
    alerts_mod.reset_tracker()
    t0 = 1_700_000_000.0
    prefs = {"idle_alert_minutes": 20, "low_balance_threshold": 25.0}

    # Initial observation: idle runtime starts timer at t0
    assignments = [
        {"endpoint": "m-s-1", "name": "train_l4", "hardware": "L4", "kernel_status": "idle", "rate_hourly": 4.82},
        {"endpoint": "m-s-2", "name": "busy_t4", "hardware": "T4", "kernel_status": "busy", "rate_hourly": 1.17},
    ]
    res1 = alerts_mod.evaluate_alerts(assignments, {"balance": 18.5}, prefs, now_ts=t0)
    assert res1["low_balance"]["active"] is True
    assert res1["low_balance"]["balance"] == 18.5
    assert res1["idle_runtimes"] == []
    assert assignments[0]["idle_minutes"] == 0
    assert assignments[0]["is_idle_alert"] is False

    # 25 minutes later: m-s-1 triggers idle alert; busy m-s-2 stays 0
    res2 = alerts_mod.evaluate_alerts(assignments, {"balance": 80.0}, prefs, now_ts=t0 + 25 * 60)
    assert res2["low_balance"]["active"] is False
    assert len(res2["idle_runtimes"]) == 1
    assert res2["idle_runtimes"][0]["endpoint"] == "m-s-1"
    assert res2["idle_runtimes"][0]["idle_minutes"] == 25
    assert assignments[0]["is_idle_alert"] is True
    assert assignments[1]["idle_minutes"] == 0

    # Marking m-s-1 active resets its idle clock
    alerts_mod.mark_endpoint_active("m-s-1", now_ts=t0 + 26 * 60)
    res3 = alerts_mod.evaluate_alerts(assignments, {"balance": 80.0}, prefs, now_ts=t0 + 30 * 60)
    assert res3["idle_runtimes"] == []
    assert assignments[0]["idle_minutes"] == 4
    assert assignments[0]["is_idle_alert"] is False


def test_alerts_disabled_when_thresholds_zero():
    alerts_mod.reset_tracker()
    t0 = 1_700_000_000.0
    prefs = {"idle_alert_minutes": 0, "low_balance_threshold": 0.0}
    assignments = [
        {"endpoint": "m-s-x", "name": "cpu1", "hardware": "CPU", "kernel_status": "idle"},
    ]
    alerts_mod.evaluate_alerts(assignments, {"balance": 1.0}, prefs, now_ts=t0)
    res = alerts_mod.evaluate_alerts(assignments, {"balance": 1.0}, prefs, now_ts=t0 + 120 * 60)
    assert res["low_balance"]["active"] is False
    assert res["idle_runtimes"] == []
    assert assignments[0]["idle_minutes"] == 120
    assert assignments[0]["is_idle_alert"] is False


def test_idle_tracking_preserved_across_account_switches():
    alerts_mod.reset_tracker()
    t0 = 1_700_000_000.0
    prefs = {"idle_alert_minutes": 20, "low_balance_threshold": 0.0}

    acct_a = [{"endpoint": "m-s-a", "name": "a_gpu", "hardware": "L4", "kernel_status": "idle"}]
    alerts_mod.evaluate_alerts(acct_a, {"balance": 100.0}, prefs, now_ts=t0, account_id="a@test.com")

    # Switch to account B (no active runtimes) 15 minutes later
    alerts_mod.evaluate_alerts([], {"balance": 200.0}, prefs, now_ts=t0 + 15 * 60, account_id="b@test.com")

    # Switch back to account A at +25 minutes: idle clock must NOT have been wiped!
    res = alerts_mod.evaluate_alerts(
        acct_a, {"balance": 100.0}, prefs, now_ts=t0 + 25 * 60, account_id="a@test.com"
    )
    assert acct_a[0]["idle_minutes"] == 25
    assert acct_a[0]["is_idle_alert"] is True
    assert len(res["idle_runtimes"]) == 1


from datetime import date

import pytest

import renewal as renewal_mod
import settings as settings_mod


@pytest.fixture
def isolated_data_dir(tmp_path):
    prev = settings_mod.get_data_dir()
    settings_mod.set_data_dir(tmp_path)
    yield tmp_path
    settings_mod.set_data_dir(prev)


def test_compute_renewal_info_rollover_and_february_clamp():
    # Mid-month before billing day
    res = renewal_mod.compute_renewal_info(
        {"billing_day": 20, "monthly_grant_units": 200},
        today=date(2026, 3, 10),
    )
    assert res["next_renewal_date"] == "2026-03-20"
    assert res["days_until_renewal"] == 10

    # On/after billing day rolls to next month & clamps day 31 to Feb 28
    res2 = renewal_mod.compute_renewal_info(
        {"billing_day": 31, "monthly_grant_units": 100},
        today=date(2026, 1, 31),
    )
    assert res2["next_renewal_date"] == "2026-02-28"
    assert res2["days_until_renewal"] == 28


def test_compute_expiring_info_fifo_allocation():
    # Monthly 200 CU on the 1st. Today is 2026-04-10.
    # Recent non-expired grants: 2026-04-01 (+200, exp 2026-06-30), 2026-03-01 (+200, exp 2026-05-30),
    # 2026-02-01 (+200, exp 2026-05-02).
    # With 250 CU remaining under FIFO: 200 sits in Apr-01 batch, 50 sits in Mar-01 batch (soonest!).
    info = renewal_mod.compute_expiring_info(
        {"billing_day": 1, "monthly_grant_units": 200},
        current_balance=250.0,
        today=date(2026, 4, 10),
    )
    assert info is not None
    assert info["source"] == "estimated"
    assert info["granted_at"] == "2026-03-01"
    assert info["expires_at"] == "2026-05-30"
    assert info["units"] == 50.0
    assert info["days_until_expiry"] == 50
    assert len(info["batches"]) == 2


def test_compute_expiring_info_prefers_recorded_batches():
    info = renewal_mod.compute_expiring_info(
        {
            "billing_day": 1,
            "monthly_grant_units": 200,
            "grant_batches": [
                {"date": "2026-03-15", "amount": 200.0, "expires_at": "2026-06-13", "source": "auto"},
            ],
        },
        current_balance=120.0,
        today=date(2026, 4, 10),
    )
    assert info is not None
    assert info["source"] == "recorded"
    assert info["units"] == 120.0
    assert info["expires_at"] == "2026-06-13"


def test_compute_expiring_info_zero_balance_returns_none():
    assert renewal_mod.compute_expiring_info({"billing_day": 1}, 0.0) is None
    assert renewal_mod.compute_expiring_info({"billing_day": 1}, None) is None


def test_update_balance_tracking_auto_detects_grant(isolated_data_dir):
    settings_mod.save_settings({"last_seen_balance": 45.0})
    updated, notice = renewal_mod.update_balance_tracking(245.0, today=date(2026, 5, 12))
    assert notice is not None
    assert "+200.00 CU" in notice
    assert updated["billing_day"] == 12
    assert updated["billing_day_source"] == "auto"
    assert updated["last_seen_balance"] == 245.0
    assert len(updated["grant_batches"]) == 1

    # Normal small consumption does not trigger grant notice
    updated2, notice2 = renewal_mod.update_balance_tracking(240.5, today=date(2026, 5, 13))
    assert notice2 is None
    assert updated2["last_seen_balance"] == 240.5

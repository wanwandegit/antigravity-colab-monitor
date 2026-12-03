from concurrent.futures import ThreadPoolExecutor

import pytest

import settings as settings_mod


@pytest.fixture
def isolated_data_dir(tmp_path):
    prev = settings_mod.get_data_dir()
    settings_mod.set_data_dir(tmp_path)
    yield tmp_path
    settings_mod.set_data_dir(prev)


def test_atomic_save_and_load_roundtrip(isolated_data_dir):
    payload = {"poll_interval_seconds": 30, "default_accelerator": "L4"}
    settings_mod.save_settings(payload)
    assert settings_mod.load_settings() == payload
    # No stray .tmp files left behind
    tmps = list(isolated_data_dir.glob("*.tmp"))
    assert tmps == []


def test_corrupt_settings_recovers_empty_dict(isolated_data_dir):
    path = settings_mod.settings_path()
    path.write_text("{not valid json", encoding="utf-8")
    assert settings_mod.load_settings() == {}


def test_concurrent_update_settings_no_lost_writes(isolated_data_dir):
    def worker(i: int) -> None:
        settings_mod.update_settings(lambda d: d.__setitem__(f"k{i}", i))

    with ThreadPoolExecutor(max_workers=10) as pool:
        list(pool.map(worker, range(20)))

    final = settings_mod.load_settings()
    assert len(final) == 20
    for i in range(20):
        assert final[f"k{i}"] == i


@pytest.mark.parametrize(
    "raw,expected_val,expect_err",
    [
        ("", None, False),
        ("   ", None, False),
        ("off", "off", False),
        ("OFF", "off", False),
        ("https://example.com/pricing.json", "https://example.com/pricing.json", False),
        ("http://example.com/pricing.json", None, True),
        ("file:///etc/passwd", None, True),
        ("https://", None, True),
        ("not-a-url", None, True),
    ],
)
def test_validate_pricing_url(raw, expected_val, expect_err):
    val, err = settings_mod.validate_pricing_url(raw)
    assert val == expected_val
    assert (err is not None) is expect_err


def test_collect_preferences_normalizes_invalid_values():
    prefs = settings_mod.collect_preferences(
        {
            "poll_interval_seconds": 999,
            "default_accelerator": "  t4 ",
            "auto_check_updates": False,
            "pricing_url": " https://mirror.example/p.json ",
            "idle_alert_minutes": -5,
            "low_balance_threshold": 35.5,
            "console_history_limit": 999,
        }
    )
    assert prefs == {
        "poll_interval_seconds": 15,
        "default_accelerator": "T4",
        "auto_check_updates": False,
        "pricing_url": "https://mirror.example/p.json",
        "idle_alert_minutes": 20,
        "low_balance_threshold": 35.5,
        "console_history_limit": 10,
    }


def test_console_history_append_and_trim(isolated_data_dir):
    settings_mod.save_settings({"console_history_limit": 3})
    for i in range(5):
        settings_mod.append_console_history(
            {
                "id": f"id-{i}",
                "timestamp": "2026-04-01T00:00:00+00:00",
                "code": f"print({i})",
                "session": "s1",
                "hardware": "CPU",
                "ok": True,
                "elapsed_seconds": 0.2,
                "output_preview": str(i),
            }
        )
    saved = settings_mod.get_console_history(settings_mod.load_settings())
    assert len(saved) == 3
    assert [e["code"] for e in saved] == ["print(4)", "print(3)", "print(2)"]

import pytest

import pricing as pricing_mod
import settings as settings_mod


@pytest.fixture
def isolated_data_dir(tmp_path):
    prev = settings_mod.get_data_dir()
    settings_mod.set_data_dir(tmp_path)
    yield tmp_path
    settings_mod.set_data_dir(prev)


def test_build_merged_catalog_precedence_and_new_model():
    catalog = {
        "models": {
            "T4": {
                "category": "gpu",
                "vram": "15 GB",
                "ram_standard": "~12.7 GB",
                "ram_high_mem": "~51 GB",
                "supports_high_mem": True,
                "rate_standard": 1.96,
                "rate_high_mem": 2.45,
            },
            "L4": {
                "category": "gpu",
                "vram": "22.5 GB",
                "ram_standard": "~53 GB",
                "ram_high_mem": None,
                "supports_high_mem": False,
                "rate_standard": 4.82,
            },
        }
    }
    user_settings = {
        "observed_rates": {
            "T4:Standard": {"rate": 1.17, "observed_at": "2026-04-01T00:00:00+00:00"},
            "L4:High-RAM": {"rate": 4.99, "observed_at": "2026-04-01T00:00:00+00:00"},
        }
    }

    merged, obs_count = pricing_mod.build_merged_catalog(
        catalog=catalog,
        catalog_source="remote",
        settings=user_settings,
        eligible_gpus=["T4", "L4", "B200"],
        ineligible_gpus=["H100"],
        eligible_tpus=["V5E1"],
    )

    assert obs_count == 2
    # Live overrides remote for T4 Standard; T4 High-RAM keeps remote
    assert merged["T4"]["rate_standard"] == 1.17
    assert merged["T4"]["rate_standard_source"] == "live"
    assert merged["T4"]["rate_high_mem"] == 2.45
    assert merged["T4"]["rate_high_mem_source"] == "remote"
    assert merged["T4"]["eligible"] is True

    # L4 has supports_high_mem=False so observed High-RAM maps into rate_standard
    assert merged["L4"]["rate_standard"] == 4.99
    assert merged["L4"]["rate_standard_source"] == "live"

    # Brand-new GPU B200 discovered dynamically
    assert "B200" in merged
    assert merged["B200"]["eligible"] is True
    assert merged["B200"]["rate_standard_source"] == "unknown"

    # Ineligible GPU flagged properly
    assert merged["H100"]["eligible"] is False
    # TPU categorized properly
    assert merged["V5E1"]["category"] == "tpu"
    assert merged["V5E1"]["eligible"] is True


def test_observe_live_rate_guards(isolated_data_dir):
    # 0 runtimes -> ignored
    assert pricing_mod.observe_live_rate([], 1.5) is None
    # 2 runtimes -> ambiguous, ignored
    assert (
        pricing_mod.observe_live_rate(
            [{"hardware": "T4", "shape": "Standard"}, {"hardware": "CPU", "shape": "Standard"}],
            2.5,
        )
        is None
    )
    # GPU with bogus 0.0 rate -> ignored
    assert pricing_mod.observe_live_rate([{"hardware": "L4", "shape": "High-RAM"}], 0.0) is None
    # Single GPU with real positive rate -> persisted
    updated = pricing_mod.observe_live_rate([{"hardware": "L4", "shape": "High-RAM"}], 4.82)
    assert updated is not None
    assert updated["observed_rates"]["L4:High-RAM"]["rate"] == 4.82
    # CPU with 0.08 rate -> persisted
    updated_cpu = pricing_mod.observe_live_rate([{"hardware": "CPU", "shape": "Standard"}], 0.08)
    assert updated_cpu is not None
    assert updated_cpu["observed_rates"]["CPU:Standard"]["rate"] == 0.08

import json
from datetime import datetime, timezone

import pytest

import settings as settings_mod
import updates as updates_mod


@pytest.fixture
def isolated_data_dir(tmp_path):
    prev = settings_mod.get_data_dir()
    settings_mod.set_data_dir(tmp_path)
    yield tmp_path
    settings_mod.set_data_dir(prev)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("0.4.0", (0, 4, 0)),
        ("v1.2.3", (1, 2, 3)),
        ("V2.5", (2, 5, 0)),
        ("1.0.0-beta.1", (1, 0, 0)),
        ("0.4.1+build7", (0, 4, 1)),
        (None, (0, 0, 0)),
        ("", (0, 0, 0)),
    ],
)
def test_parse_semver(raw, expected):
    assert updates_mod.parse_semver(raw) == expected


def test_collect_update_info_same_version_no_prompt(isolated_data_dir, monkeypatch):
    monkeypatch.setattr(updates_mod, "get_plugin_version", lambda: "0.4.0")
    settings_mod.atomic_write_json(
        settings_mod.update_cache_path(),
        {
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "latest_version": "0.4.0",
            "release_url": "https://example.com/releases/v0.4.0",
            "source": "github_release",
        },
    )
    info = updates_mod.collect_update_info({"auto_check_updates": False})
    assert info["current_version"] == "0.4.0"
    assert info["has_update"] is False
    assert info["dismissed"] is False


def test_collect_update_info_newer_and_dismissal(isolated_data_dir, monkeypatch):
    monkeypatch.setattr(updates_mod, "get_plugin_version", lambda: "0.4.0")
    settings_mod.atomic_write_json(
        settings_mod.update_cache_path(),
        {
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "latest_version": "0.5.0",
            "release_url": "https://example.com/releases/v0.5.0",
            "source": "github_release",
        },
    )

    info = updates_mod.collect_update_info({"auto_check_updates": False})
    assert info["has_update"] is True
    assert info["dismissed"] is False

    # Dismissing 0.5.0 hides popup for 0.5.0
    info_dismissed = updates_mod.collect_update_info(
        {"auto_check_updates": False, "dismissed_update_version": "0.5.0"}
    )
    assert info_dismissed["has_update"] is True
    assert info_dismissed["dismissed"] is True

    # Newer release 0.6.0 re-surfaces popup even though 0.5.0 was dismissed
    settings_mod.atomic_write_json(
        settings_mod.update_cache_path(),
        {
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "latest_version": "0.6.0",
            "release_url": "https://example.com/releases/v0.6.0",
            "source": "github_release",
        },
    )
    info_newer = updates_mod.collect_update_info(
        {"auto_check_updates": False, "dismissed_update_version": "0.5.0"}
    )
    assert info_newer["has_update"] is True
    assert info_newer["dismissed"] is False


def test_get_plugin_version_reads_manifest(tmp_path):
    manifest = tmp_path / "plugin.json"
    manifest.write_text(json.dumps({"version": "v1.2.3"}), encoding="utf-8")
    assert updates_mod.get_plugin_version(manifest) == "1.2.3"


def test_collect_update_info_detects_needs_restart(isolated_data_dir, monkeypatch):
    monkeypatch.setattr(updates_mod, "RUNNING_VERSION", "0.5.0")
    monkeypatch.setattr(updates_mod, "get_plugin_version", lambda: "0.5.1")
    info = updates_mod.collect_update_info({"auto_check_updates": False})
    assert info["running_version"] == "0.5.0"
    assert info["disk_version"] == "0.5.1"
    assert info["needs_restart"] is True

"""Unit tests for multi-account storage, keyring isolation, renewal scoping, and burn-rate overview."""

from __future__ import annotations

import json
from datetime import date
from types import SimpleNamespace

import pytest

import auth_adapter
import formatters
import renewal
import server
import settings as settings_mod


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    prev = settings_mod.get_data_dir()
    settings_mod.set_data_dir(tmp_path)
    server._invalidate_accounts_cache()

    ring: dict[tuple[str, str], str] = {}

    def fake_get(service: str, user: str):
        return ring.get((service, user))

    def fake_set(service: str, user: str, val: str):
        ring[(service, user)] = val

    def fake_del(service: str, user: str):
        ring.pop((service, user), None)

    monkeypatch.setattr(auth_adapter.keyring, "get_password", fake_get)
    monkeypatch.setattr(auth_adapter.keyring, "set_password", fake_set)
    monkeypatch.setattr(auth_adapter.keyring, "delete_password", fake_del)
    monkeypatch.setattr(auth_adapter, "_get_token_from_keyring", lambda: ring.get((auth_adapter.KEYRING_SERVICE_NAME, auth_adapter.KEYRING_USERNAME)))
    monkeypatch.setattr(auth_adapter, "_remove_legacy_token", lambda: None)

    yield tmp_path, ring
    server._invalidate_accounts_cache()
    settings_mod.set_data_dir(prev)


def test_account_settings_migration_and_isolation(isolated_env):
    # Existing single-account user has legacy top-level billing config
    settings_mod.save_settings(
        {
            "billing_day": 12,
            "billing_day_source": "manual",
            "monthly_grant_units": 500,
            "last_seen_balance": 320.0,
        }
    )

    def _add_two(s: dict):
        e1 = settings_mod.ensure_account_entry(s, "Alice@Example.com", email="Alice@Example.com", label="主号")
        s["active_account"] = "alice@example.com"
        e2 = settings_mod.ensure_account_entry(s, "bob@work.com", email="bob@work.com", label="工作号")
        e2["billing_day"] = 25
        e2["monthly_grant_units"] = 100
        return e1, e2

    saved, _ = settings_mod.update_settings(_add_two)
    a1 = settings_mod.get_account_settings(saved, "alice@example.com")
    a2 = settings_mod.get_account_settings(saved, "bob@work.com")

    # First account inherited legacy billing config; second account stays isolated
    assert a1["billing_day"] == 12
    assert a1["monthly_grant_units"] == 500
    assert a2["billing_day"] == 25
    assert a2["monthly_grant_units"] == 100

    # Selector resolution by email, label, and unique substring
    assert settings_mod.resolve_account_id(saved, "工作号", strict=True) == "bob@work.com"
    assert settings_mod.resolve_account_id(saved, "alice", strict=True) == "alice@example.com"
    assert settings_mod.resolve_account_id(saved, "", strict=False) == "alice@example.com"

    with pytest.raises(ValueError, match="未找到账号"):
        settings_mod.resolve_account_id(saved, "nobody@example.com", strict=True)

    # Distinct isolated sessions.json paths
    p1 = settings_mod.account_sessions_path("alice@example.com")
    p2 = settings_mod.account_sessions_path("bob@work.com")
    assert p1 != p2
    assert p1.name == "sessions.json"
    assert p2.name == "sessions.json"


def test_per_account_renewal_tracking_isolated(isolated_env):
    def _init(s: dict):
        settings_mod.ensure_account_entry(s, "a@test.com", email="a@test.com")
        settings_mod.ensure_account_entry(s, "b@test.com", email="b@test.com")
        s["active_account"] = "a@test.com"

    settings_mod.update_settings(_init)

    renewal.update_balance_tracking(100.0, today=date(2026, 4, 1), account_id="a@test.com")
    renewal.update_balance_tracking(50.0, today=date(2026, 4, 1), account_id="b@test.com")

    # Grant detected only on account A (+200 CU)
    saved, notice = renewal.update_balance_tracking(300.0, today=date(2026, 4, 10), account_id="a@test.com")
    assert notice is not None and "+200.00 CU" in notice

    a_cfg = settings_mod.get_account_settings(saved, "a@test.com")
    b_cfg = settings_mod.get_account_settings(saved, "b@test.com")
    assert a_cfg["last_seen_balance"] == 300.0
    assert a_cfg["billing_day"] == 10
    assert b_cfg["last_seen_balance"] == 50.0
    assert "billing_day" not in b_cfg


def test_legacy_migration_and_no_resurrection_after_signout(isolated_env, monkeypatch):
    _, ring = isolated_env
    fake_token = json.dumps(
        {
            "token": "tok-legacy-123",
            "refresh_token": "ref-123",
            "token_uri": "https://oauth2.googleapis.com/token",
            "client_id": "cid",
            "client_secret": "csec",
        }
    )
    ring[(auth_adapter.KEYRING_SERVICE_NAME, auth_adapter.KEYRING_USERNAME)] = fake_token

    fake_creds = SimpleNamespace(
        valid=True, expired=False, refresh_token="ref-123", token="tok-legacy-123", to_json=lambda: fake_token
    )
    monkeypatch.setattr(
        auth_adapter.Credentials,
        "from_authorized_user_info",
        classmethod(lambda cls, info, scopes: fake_creds),
    )
    monkeypatch.setattr(auth_adapter, "get_user_email", lambda creds: "legacy@example.com")

    # First load seamlessly imports legacy account
    creds, err, aid = auth_adapter.load_credentials_for_account()
    assert creds is fake_creds
    assert err is None
    assert aid == "legacy@example.com"
    assert (auth_adapter.MULTI_KEYRING_SERVICE, "legacy@example.com") in ring

    # Sign out removes multi-account token and marks migrated so legacy token is NOT re-imported
    removed, nxt = auth_adapter.sign_out()
    assert removed == "legacy@example.com"
    assert nxt is None
    assert (auth_adapter.MULTI_KEYRING_SERVICE, "legacy@example.com") not in ring

    creds2, err2, aid2 = auth_adapter.load_credentials_for_account()
    assert creds2 is None
    assert err2 is None
    assert aid2 is None


def test_switch_rename_and_remove_multiple_accounts(isolated_env):
    _, ring = isolated_env
    ring[(auth_adapter.MULTI_KEYRING_SERVICE, "a@test.com")] = '{"token":"t1"}'
    ring[(auth_adapter.MULTI_KEYRING_SERVICE, "b@test.com")] = '{"token":"t2"}'

    def _seed(s: dict):
        settings_mod.ensure_account_entry(s, "a@test.com", email="a@test.com", label="主号")
        settings_mod.ensure_account_entry(s, "b@test.com", email="b@test.com", label="备用")
        s["active_account"] = "a@test.com"
        s["legacy_account_migrated"] = True

    settings_mod.update_settings(_seed)

    switched = auth_adapter.switch_account("备用")
    assert switched["id"] == "b@test.com"
    assert settings_mod.get_active_account_id(settings_mod.load_settings()) == "b@test.com"

    renamed = auth_adapter.rename_account("b@test.com", "工作号")
    assert renamed["label"] == "工作号"

    removed, nxt = auth_adapter.sign_out("b@test.com")
    assert removed == "b@test.com"
    assert nxt == "a@test.com"
    assert (auth_adapter.MULTI_KEYRING_SERVICE, "b@test.com") not in ring
    assert (auth_adapter.MULTI_KEYRING_SERVICE, "a@test.com") in ring


def test_accounts_overview_detects_other_burning_accounts_and_formats_summary(
    isolated_env, monkeypatch
):
    def _seed(s: dict):
        settings_mod.ensure_account_entry(s, "a@test.com", email="a@test.com", label="主号")
        settings_mod.ensure_account_entry(s, "b@test.com", email="b@test.com", label="工作号")
        s["active_account"] = "a@test.com"

    saved, _ = settings_mod.update_settings(_seed)

    monkeypatch.setattr(
        server,
        "_fetch_single_account_brief",
        lambda acct, force_refresh=False: {
            **acct,
            "authenticated": True,
            "balance": 350.0,
            "rate_hourly": 4.82,
            "assignments_count": 1,
            "error": None,
        },
    )

    viewed_cloud = {
        "authenticated": True,
        "account_id": "a@test.com",
        "account_label": "主号",
        "email": "a@test.com",
        "usage": {"balance": 120.5, "rate_hourly": 0.0, "assignments_count": 0},
        "assignments": [],
        "renewal": {},
        "error": None,
    }

    overview = server._collect_accounts_overview(
        saved, viewed_account_id="a@test.com", viewed_cloud=viewed_cloud, force_all=True
    )
    assert overview["count"] == 2
    assert overview["other_active_count"] == 1
    assert overview["other_rate_hourly"] == 4.82
    assert overview["other_burning_accounts"][0]["id"] == "b@test.com"

    text = formatters.format_summary({"cloud": viewed_cloud, "accounts": overview})
    assert "主号 (a@test.com)" in text
    assert "All Connected Accounts (2)" in text
    assert "Other Accounts Warning: 1 active runtime(s) burning 4.82 CU/hr" in text


def test_complete_oauth_flow_requires_all_scopes_with_friendly_error(isolated_env, monkeypatch):
    class _PartialScopeFlow:
        def fetch_token(self, code: str):
            raise Warning('Scope has changed from "a b c" to "a".')

    auth_adapter._pending_flow = _PartialScopeFlow()
    with pytest.raises(ValueError, match="未勾选全部所需权限"):
        auth_adapter.complete_oauth_flow("4/0partial-code")

    class _FullScopeFlow:
        def __init__(self):
            self.credentials = None

        def fetch_token(self, code: str):
            self.credentials = SimpleNamespace(
                token="tok-123",
                to_json=lambda: json.dumps({"token": "tok-123"}),
            )

    auth_adapter._pending_flow = _FullScopeFlow()
    monkeypatch.setattr(auth_adapter, "get_user_email", lambda creds: "ok@example.com")
    info = auth_adapter.complete_oauth_flow("4/0good-code", label="备用号")
    assert info["id"] == "ok@example.com"
    assert info["label"] == "备用号"


def test_open_state_store_creates_missing_parent_dirs_and_roundtrips(isolated_env, monkeypatch):
    from colab_cli.state import SessionState

    tmp_path, _ = isolated_env
    # Brand-new per-account directory does not exist yet
    acct_path = settings_mod.account_sessions_path("fresh@example.com")
    assert not acct_path.parent.exists()

    store = auth_adapter.open_state_store("fresh@example.com")
    assert acct_path.parent.is_dir()
    assert store.list() == {}

    sess = SessionState(
        name="a100-test",
        token="tok-proxy",
        url="https://example.colab.proxy/",
        endpoint="gpu-a100-s-test123",
        accelerator="A100",
    )
    store.add(sess)
    loaded = auth_adapter.open_state_store("fresh@example.com").list()
    assert "a100-test" in loaded
    assert loaded["a100-test"].endpoint == "gpu-a100-s-test123"

    # Also verify default fallback (~/.config/colab-cli/sessions.json) creates parent dir
    fake_home = tmp_path / "fresh_home"
    monkeypatch.setattr(settings_mod.Path, "home", classmethod(lambda cls: fake_home))
    default_store = auth_adapter.open_state_store(None)
    assert (fake_home / ".config" / "colab-cli").is_dir()
    assert default_store.list() == {}


def test_stop_runtime_succeeds_on_fresh_account_without_existing_sessions_dir(isolated_env, monkeypatch):
    from colab_engine import ColabEngine

    def _init(s: dict):
        settings_mod.ensure_account_entry(s, "fresh@example.com", email="fresh@example.com")
        s["active_account"] = "fresh@example.com"

    settings_mod.update_settings(_init)
    acct_path = settings_mod.account_sessions_path("fresh@example.com")
    assert not acct_path.parent.exists()

    unassigned: list[str] = []

    class _FakeClient:
        def unassign(self, endpoint: str) -> None:
            unassigned.append(endpoint)

    eng = ColabEngine(
        get_credentials=lambda: (None, None),
        get_data_dir=settings_mod.get_data_dir,
        load_settings=settings_mod.load_settings,
        save_settings=settings_mod.save_settings,
    )
    monkeypatch.setattr(eng, "_require_client", lambda account="": (_FakeClient(), None))

    label = eng.stop_runtime("gpu-a100-s-usc1f0-3b6rastotgc77")
    assert label == "gpu-a100-s-usc1f0-3b6rastotgc77"
    assert unassigned == ["gpu-a100-s-usc1f0-3b6rastotgc77"]
    assert acct_path.parent.is_dir()


def test_stop_runtime_still_unassigns_even_if_state_store_raises(isolated_env, monkeypatch):
    from colab_engine import ColabEngine

    unassigned: list[str] = []

    class _FakeClient:
        def unassign(self, endpoint: str) -> None:
            unassigned.append(endpoint)

    eng = ColabEngine(
        get_credentials=lambda: (None, None),
        get_data_dir=settings_mod.get_data_dir,
        load_settings=settings_mod.load_settings,
        save_settings=settings_mod.save_settings,
    )
    monkeypatch.setattr(eng, "_require_client", lambda account="": (_FakeClient(), None))

    def _broken_store(account_id=None):
        raise OSError("simulated disk lock error")

    monkeypatch.setattr(eng, "_state_store", _broken_store)

    label = eng.stop_runtime("gpu-a100-s-broken")
    assert label == "gpu-a100-s-broken"
    assert unassigned == ["gpu-a100-s-broken"]



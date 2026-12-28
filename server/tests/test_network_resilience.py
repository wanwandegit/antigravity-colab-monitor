"""Tests for Keep-Alive AuthorizedSession pooling, bounded retries, and friendly network errors."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
import requests

import auth_adapter as aa


@pytest.fixture(autouse=True)
def clean_session_pool():
    aa.invalidate_session_pool(None)
    yield
    aa.invalidate_session_pool(None)


def test_session_pool_reuses_per_account_and_rebuilds_on_token_change(monkeypatch):
    created = []

    class FakeSession:
        def __init__(self, creds):
            self.creds = creds
            created.append(self)

    monkeypatch.setattr(aa, "AuthorizedSession", FakeSession)

    creds1 = SimpleNamespace(refresh_token="rt-1", token="tok-1")
    s1, _ = aa.create_colab_client(creds1, account_id="a@example.com")
    s2, _ = aa.create_colab_client(creds1, account_id="a@example.com")
    assert s1 is s2
    assert len(created) == 1

    # Different account gets its own isolated session
    s_other, _ = aa.create_colab_client(creds1, account_id="b@example.com")
    assert s_other is not s1
    assert len(created) == 2

    # Changed refresh token invalidates cached session automatically
    creds2 = SimpleNamespace(refresh_token="rt-2", token="tok-2")
    s3, _ = aa.create_colab_client(creds2, account_id="a@example.com")
    assert s3 is not s1
    assert len(created) == 3

    # Manual invalidation forces a clean session
    aa.invalidate_session_pool("a@example.com")
    s4, _ = aa.create_colab_client(creds2, account_id="a@example.com")
    assert s4 is not s3


def test_fetch_raw_ccu_info_rotates_session_and_recovers_from_ssl_eof(monkeypatch):
    monkeypatch.setattr(aa.time, "sleep", lambda _: None)
    attempts = {"n": 0}
    sessions_created = []

    class FakeSession:
        def __init__(self, creds):
            self.creds = creds
            sessions_created.append(self)

        def get(self, url, params=None, headers=None, timeout=None):
            attempts["n"] += 1
            if attempts["n"] <= 2:
                raise requests.exceptions.SSLError(
                    "[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol"
                )
            return SimpleNamespace(
                ok=True,
                status_code=200,
                reason="OK",
                text=")]}'\n{\"currentBalance\": 181.21, \"consumptionRateHourly\": 0.0}",
            )

    monkeypatch.setattr(aa, "AuthorizedSession", FakeSession)
    creds = SimpleNamespace(refresh_token="rt-ssl")
    sess, _ = aa.create_colab_client(creds, account_id="u@example.com")
    data = aa.fetch_raw_ccu_info(
        sess,
        creds=creds,
        account_id="u@example.com",
        max_retries=3,
        total_budget=15.0,
    )
    assert data["currentBalance"] == 181.21
    assert attempts["n"] == 3
    # Initial session + 2 rotations after 2 SSLErrors
    assert len(sessions_created) == 3


def test_fetch_raw_ccu_info_caps_timeout_retries_at_one(monkeypatch):
    monkeypatch.setattr(aa.time, "sleep", lambda _: None)
    calls = {"n": 0}

    class TimeoutSession:
        def __init__(self, creds=None):
            pass

        def get(self, url, params=None, headers=None, timeout=None):
            calls["n"] += 1
            raise requests.exceptions.ReadTimeout("timed out")

    monkeypatch.setattr(aa, "AuthorizedSession", TimeoutSession)
    creds = SimpleNamespace(refresh_token="rt-to")
    sess = TimeoutSession(creds)

    with pytest.raises(requests.exceptions.ReadTimeout):
        aa.fetch_raw_ccu_info(
            sess,
            creds=creds,
            account_id="u@example.com",
            max_retries=3,
            total_budget=15.0,
        )
    # Initial attempt + at most 1 retry on timeout
    assert calls["n"] == 2


def test_fetch_raw_ccu_info_does_not_retry_http_401(monkeypatch):
    calls = {"n": 0}

    class UnauthorizedSession:
        def get(self, url, params=None, headers=None, timeout=None):
            calls["n"] += 1
            return SimpleNamespace(ok=False, status_code=401, reason="Unauthorized", text="")

    with pytest.raises(RuntimeError, match="HTTP 401"):
        aa.fetch_raw_ccu_info(UnauthorizedSession(), max_retries=3)
    assert calls["n"] == 1


def test_list_assignments_with_retry_recovers_on_transient_ssl(monkeypatch):
    monkeypatch.setattr(aa.time, "sleep", lambda _: None)
    calls = {"n": 0}

    class FakeClient:
        def __init__(self, env=None, session=None):
            pass

        def list_assignments(self):
            calls["n"] += 1
            if calls["n"] == 1:
                raise requests.exceptions.SSLError("UNEXPECTED_EOF_WHILE_READING")
            return ["assignment-1"]

    monkeypatch.setattr(aa, "Client", FakeClient)
    monkeypatch.setattr(aa, "AuthorizedSession", lambda creds: object())

    creds = SimpleNamespace(refresh_token="rt-list")
    res = aa.list_assignments_with_retry(
        FakeClient(),
        creds=creds,
        account_id="u@example.com",
        max_retries=2,
    )
    assert res == ["assignment-1"]
    assert calls["n"] == 2


def test_format_network_error_messages():
    ssl_msg = aa.format_network_error(
        requests.exceptions.SSLError("SSLEOFError UNEXPECTED_EOF_WHILE_READING")
    )
    assert "TLS/代理握手中断" in ssl_msg and "SSLEOFError" in ssl_msg

    proxy_msg = aa.format_network_error(requests.exceptions.ProxyError("cannot connect"))
    assert "代理连接失败" in proxy_msg and "ProxyError" in proxy_msg

    to_msg = aa.format_network_error(requests.exceptions.ReadTimeout("read timed out"))
    assert "超时" in to_msg and "Timeout" in to_msg

    conn_msg = aa.format_network_error(requests.exceptions.ConnectionError("reset"))
    assert "网络连接中断" in conn_msg and "ConnectionError" in conn_msg

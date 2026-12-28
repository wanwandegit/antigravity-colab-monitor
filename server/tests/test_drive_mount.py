"""Unit tests for lightweight official Google Drive mount manager."""

from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

import drive_mount as dm


def _fake_session_state(endpoint: str = "m-s-drv1", name: str = "cpu-drv1"):
    return SimpleNamespace(
        endpoint=endpoint,
        name=name,
        url="https://proxy.example/tun",
        token="tok-1",
        kernel_id="k-1",
        session_id="s-1",
        running=None,
        last_execution=None,
    )


def test_normalize_mount_path_valid_and_invalid():
    assert dm.normalize_mount_path("") == "/content/drive"
    assert dm.normalize_mount_path("/content/drive/") == "/content/drive"
    assert dm.normalize_mount_path("my_drive") == "/content/my_drive"

    with pytest.raises(ValueError, match="无效的挂载路径"):
        dm.normalize_mount_path("/content/../etc")
    with pytest.raises(ValueError, match="无效的挂载路径"):
        dm.normalize_mount_path("/content/drive'; import os")


def test_parse_propagation_response_handles_xssi_and_html():
    resp_ok = SimpleNamespace(text=")]}'\n{\"token\": \"abc\", \"success\": true}")
    assert dm.parse_propagation_response(resp_ok) == {"token": "abc", "success": True}

    resp_html = SimpleNamespace(text="<html><body>400 Bad Request</body></html>")
    assert dm.parse_propagation_response(resp_html) == {}


def test_drive_mount_interactive_two_step_flow_and_cancel(monkeypatch):
    replied: list[dict[str, Any]] = []
    http_calls: list[tuple[str, str, dict[str, Any]]] = []

    class FakeAuthorizedSession:
        def __init__(self, creds):
            self.creds = creds

        def request(self, method, url, params=None, headers=None, files=None, timeout=None):
            http_calls.append((method, url, dict(params or {})))
            if method == "GET":
                return SimpleNamespace(status_code=200, text=")]}'\n" + json.dumps({"token": "xsrf-1"}))
            if (params or {}).get("dryrun") == "true":
                return SimpleNamespace(
                    status_code=200,
                    text=")]}'\n"
                    + json.dumps(
                        {
                            "success": False,
                            "unauthorized_redirect_uri": "https://accounts.google.com/o/oauth2/v2/auth?test=1",
                        }
                    ),
                )
            return SimpleNamespace(status_code=200, text=")]}'\n" + json.dumps({"success": True}))

    monkeypatch.setattr(dm, "AuthorizedSession", FakeAuthorizedSession)

    class FakeWSClient:
        def __init__(self):
            self.session = SimpleNamespace(msg=lambda mtype, content: {"msg_type": mtype, "content": content})
            self.stdin_channel = SimpleNamespace(send=lambda msg: replied.append(msg))

    class FakeRuntime:
        def __init__(self, *a, **kw):
            self.colab_request_hook = None

        def execute_code(self, code, allow_stdin=False, timeout=None):
            assert allow_stdin is True
            ws = FakeWSClient()
            msg = {
                "header": {"msg_id": "h1"},
                "metadata": {"colab_msg_id": 42},
                "content": {"request": {"authType": "dfs_ephemeral"}},
            }
            assert self.colab_request_hook(msg, ws) is True
            return [{"output_type": "stream", "text": "__CM_DRIVE_OK__=mounted\n"}]

        def stop(self, shutdown_kernel=False):
            pass

    s = _fake_session_state()
    store = SimpleNamespace(add=lambda x: None)
    engine = SimpleNamespace(
        resolve_or_create_session=lambda **kw: (s, False),
        _state_store=lambda aid: store,
        _refresh_session_token_if_needed=lambda sess, account="": sess,
    )
    mounted_cb: list[tuple[str, str]] = []
    mgr = dm.DriveMountManager(
        engine=engine,
        get_credentials_for_account_fn=lambda acc: (object(), None, "u@example.com"),
        get_user_email_fn=lambda c: "u@example.com",
        on_mounted=lambda ep, mp: mounted_cb.append((ep, mp)),
        runtime_cls=FakeRuntime,
        auth_wait_timeout=5.0,
        start_wait_timeout=5.0,
        confirm_wait_timeout=5.0,
    )

    # Step 1: start_mount pauses at awaiting_auth with official auth_url
    job1 = mgr.start_mount(session="cpu-drv1")
    assert job1["status"] == "awaiting_auth"
    assert job1["auth_url"] == "https://accounts.google.com/o/oauth2/v2/auth?test=1"
    assert job1["account_email"] == "u@example.com"
    assert mgr.get_job_for_endpoint("m-s-drv1")["job_id"] == job1["job_id"]

    # Step 2: confirm_auth sends POST dryrun=false + colab_reply and finishes mounted
    job2 = mgr.confirm_auth(job1["job_id"])
    assert job2["status"] == "mounted"
    assert mgr.get_mounted_path("m-s-drv1") == "/content/drive"
    assert mounted_cb == [("m-s-drv1", "/content/drive")]
    assert len(replied) == 1 and replied[0]["content"]["value"]["colab_msg_id"] == 42
    assert any(p.get("dryrun") == "false" for m, _, p in http_calls if m == "POST")


def test_drive_mount_cancel_unblocks_waiting_hook(monkeypatch):
    replied: list[dict[str, Any]] = []

    class FakeAuthorizedSession:
        def __init__(self, creds):
            pass

        def request(self, method, url, params=None, headers=None, files=None, timeout=None):
            if method == "GET":
                return SimpleNamespace(status_code=200, text='{"token": "t2"}')
            return SimpleNamespace(
                status_code=200,
                text='{"success": false, "unauthorized_redirect_uri": "https://accounts.google.com/auth"}',
            )

    monkeypatch.setattr(dm, "AuthorizedSession", FakeAuthorizedSession)

    done_exec = threading.Event()

    class FakeWSClient:
        def __init__(self):
            self.session = SimpleNamespace(msg=lambda mtype, content: {"msg_type": mtype, "content": content})
            self.stdin_channel = SimpleNamespace(send=lambda msg: replied.append(msg))

    class FakeRuntime:
        def __init__(self, *a, **kw):
            self.colab_request_hook = None

        def execute_code(self, code, allow_stdin=False, timeout=None):
            ws = FakeWSClient()
            msg = {
                "header": {"msg_id": "h2"},
                "metadata": {"colab_msg_id": 99},
                "content": {"request": {"authType": "dfs_ephemeral"}},
            }
            self.colab_request_hook(msg, ws)
            done_exec.set()
            return [{"output_type": "error", "ename": "ValueError", "evalue": "mount failed"}]

        def stop(self, shutdown_kernel=False):
            pass

    s = _fake_session_state(endpoint="m-s-drv2", name="cpu-drv2")
    engine = SimpleNamespace(
        resolve_or_create_session=lambda **kw: (s, False),
        _state_store=lambda aid: SimpleNamespace(add=lambda x: None),
        _refresh_session_token_if_needed=lambda sess, account="": sess,
    )
    mgr = dm.DriveMountManager(
        engine=engine,
        get_credentials_for_account_fn=lambda acc: (object(), None, "u@example.com"),
        get_user_email_fn=lambda c: "u@example.com",
        runtime_cls=FakeRuntime,
        auth_wait_timeout=5.0,
        start_wait_timeout=5.0,
    )

    job = mgr.start_mount(session="cpu-drv2")
    assert job["status"] == "awaiting_auth"
    cancelled = mgr.cancel_mount(job_id=job["job_id"])
    assert cancelled["status"] == "cancelled"
    assert done_exec.wait(timeout=2.0)
    assert len(replied) == 1
    assert mgr.get_mounted_path("m-s-drv2") is None

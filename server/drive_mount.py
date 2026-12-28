"""Lightweight official Google Drive mount manager using Colab credentials-propagation.

Mirrors the official google-colab-cli `drivemount` protocol without third-party binaries
or uploading long-lived Drive refresh tokens onto ephemeral Colab VMs:
1. Runs ``from google.colab import drive; drive.mount(mount_path)`` on the target VM.
2. Intercepts the kernel's ``dfs_ephemeral`` ``colab_request`` over Jupyter WebSocket.
3. Calls ``/tun/m/credentials-propagation/{endpoint}`` (GET token -> POST dryrun=true).
4. If Google requires browser consent, pauses the hook cleanly and returns the official
   ``unauthorized_redirect_uri`` so the dashboard can open it in the user's browser.
5. Once the user clicks Allow and confirms in the panel, sends ``POST dryrun=false`` +
   ``colab_reply`` so DriveFS mounts ``/content/drive`` in seconds.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from colab_cli.client import Prod
from colab_cli.runtime import ColabRuntime
from colab_cli.utils import get_status_code
from google.auth.transport.requests import AuthorizedSession

from engine_utils import get_endpoint_lock

logger = logging.getLogger("colab-monitor.drive-mount")

DEFAULT_MOUNT_PATH = "/content/drive"
AUTH_WAIT_TIMEOUT_SEC = 300.0
EXEC_TIMEOUT_SEC = 360.0
START_WAIT_SEC = 25.0
CONFIRM_WAIT_SEC = 40.0
_SAFE_MOUNT_PATH_RE = re.compile(r"^/[A-Za-z0-9_./-]+$")


def normalize_mount_path(raw: str = DEFAULT_MOUNT_PATH) -> str:
    p = (raw or DEFAULT_MOUNT_PATH).strip().replace("\\", "/")
    if not p:
        p = DEFAULT_MOUNT_PATH
    if not p.startswith("/"):
        p = f"/content/{p.lstrip('./')}"
    p = re.sub(r"/{2,}", "/", p).rstrip("/") or DEFAULT_MOUNT_PATH
    if ".." in p.split("/") or not _SAFE_MOUNT_PATH_RE.match(p):
        raise ValueError(f"无效的挂载路径 '{raw}'，请使用类似 /content/drive 的路径")
    return p


def parse_propagation_response(resp: Any) -> dict[str, Any]:
    """Safely extract JSON from Colab's XSSI-prefixed credentials-propagation response."""
    text = getattr(resp, "text", "") or ""
    for candidate in (text, text.split("\n", 1)[-1], text.rsplit("\n", 1)[-1]):
        candidate = candidate.strip()
        if not candidate:
            continue
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    return {}


def _send_colab_reply(wsclient: Any, deserialize_msg: dict[str, Any], msg_id: Any) -> None:
    reply = wsclient.session.msg(
        "input_reply",
        {"value": {"type": "colab_reply", "colab_msg_id": msg_id}},
    )
    if "header" in deserialize_msg:
        reply["parent_header"] = deserialize_msg["header"]
    wsclient.stdin_channel.send(reply)


def _format_propagation_error(
    status: Optional[int], data: dict[str, Any], account_email: str
) -> str:
    detail = data.get("error") or data.get("message")
    base = f"Google Drive 凭证下发失败（HTTP {status}）" if status else "Google Drive 凭证下发失败"
    if isinstance(detail, str) and detail.strip():
        base += f"：{detail.strip()[:180]}"
    if account_email:
        base += f"。请确认浏览器授权时选择了与当前插件一致的账号（{account_email}）"
    return base


@dataclass
class DriveMountJob:
    job_id: str
    endpoint: str
    session: str
    account_id: str
    account_email: str
    mount_path: str = DEFAULT_MOUNT_PATH
    status: str = "starting"  # starting | awaiting_auth | mounting | mounted | error | cancelled
    auth_url: Optional[str] = None
    message: str = "正在准备挂载 Google Drive…"
    error: Optional[str] = None
    started_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None
    ready_event: threading.Event = field(default_factory=threading.Event, repr=False)
    confirm_event: threading.Event = field(default_factory=threading.Event, repr=False)
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    done_event: threading.Event = field(default_factory=threading.Event, repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "endpoint": self.endpoint,
            "session": self.session,
            "account_id": self.account_id,
            "account_email": self.account_email,
            "mount_path": self.mount_path,
            "status": self.status,
            "auth_url": self.auth_url,
            "message": self.message,
            "error": self.error,
            "finished": self.status in ("mounted", "error", "cancelled"),
        }


class DriveMountManager:
    """Coordinates interactive official DriveFS mounting for active Colab runtimes."""

    def __init__(
        self,
        engine: Any,
        get_credentials_for_account_fn: Callable[[str], tuple[Any, Optional[str], Optional[str]]],
        get_user_email_fn: Callable[[Any], Optional[str]],
        on_mounted: Optional[Callable[[str, str], None]] = None,
        *,
        runtime_cls: Any = ColabRuntime,
        auth_wait_timeout: float = AUTH_WAIT_TIMEOUT_SEC,
        start_wait_timeout: float = START_WAIT_SEC,
        confirm_wait_timeout: float = CONFIRM_WAIT_SEC,
    ) -> None:
        self._engine = engine
        self._get_credentials_for_account = get_credentials_for_account_fn
        self._get_user_email = get_user_email_fn
        self._on_mounted = on_mounted
        self._runtime_cls = runtime_cls
        self._auth_wait_timeout = float(auth_wait_timeout)
        self._start_wait_timeout = float(start_wait_timeout)
        self._confirm_wait_timeout = float(confirm_wait_timeout)
        self._lock = threading.RLock()
        self._jobs_by_id: dict[str, DriveMountJob] = {}
        self._active_by_endpoint: dict[str, DriveMountJob] = {}
        self._mounted_by_endpoint: dict[str, str] = {}

    def get_mounted_path(self, endpoint: str) -> Optional[str]:
        with self._lock:
            return self._mounted_by_endpoint.get(endpoint)

    def get_job_for_endpoint(self, endpoint: str) -> Optional[dict[str, Any]]:
        with self._lock:
            job = self._active_by_endpoint.get(endpoint)
            if job is None:
                return None
            return job.to_dict()

    def get_job(self, job_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            job = self._jobs_by_id.get(job_id)
            return job.to_dict() if job else None

    def clear_endpoint(self, endpoint: str) -> None:
        ep = (endpoint or "").strip()
        if not ep:
            return
        with self._lock:
            self._mounted_by_endpoint.pop(ep, None)
            job = self._active_by_endpoint.pop(ep, None)
            if job is not None and not job.done_event.is_set():
                job.cancel_event.set()
                job.confirm_event.set()
                job.status = "cancelled"
                job.message = "实例已停止，取消挂载"
                job.finished_at = time.time()
                job.ready_event.set()
                job.done_event.set()

    def prune_endpoints(self, active_endpoints: set[str], account_id: Optional[str] = None) -> None:
        scope = (account_id or "").strip().lower()
        with self._lock:
            for ep, job in list(self._active_by_endpoint.items()):
                if ep not in active_endpoints and (not scope or job.account_id == scope):
                    self.clear_endpoint(ep)
            # Only remove mounted cache for endpoints we know disappeared in this scope
            for ep in list(self._mounted_by_endpoint.keys()):
                if ep not in active_endpoints:
                    job = self._active_by_endpoint.get(ep)
                    if job is None or not scope or job.account_id == scope:
                        self._mounted_by_endpoint.pop(ep, None)

    def cancel_for_account(self, account_id: str) -> None:
        scope = (account_id or "").strip().lower()
        if not scope:
            return
        with self._lock:
            for ep, job in list(self._active_by_endpoint.items()):
                if job.account_id == scope:
                    self.clear_endpoint(ep)

    def start_mount(
        self,
        session: str = "",
        mount_path: str = DEFAULT_MOUNT_PATH,
        account: str = "",
    ) -> dict[str, Any]:
        clean_path = normalize_mount_path(mount_path)
        s, _ = self._engine.resolve_or_create_session(
            session=session,
            auto_create=False,
            account=account,
        )
        creds, err, resolved_aid = self._get_credentials_for_account(account)
        if creds is None:
            raise RuntimeError(err or "尚未完成 Google Colab 授权，请先在 Colab Monitor 面板登录")

        aid = (resolved_aid or "").strip().lower()
        email = self._get_user_email(creds) or aid or ""

        with self._lock:
            existing = self._active_by_endpoint.get(s.endpoint)
            if existing is not None and not existing.done_event.is_set():
                return existing.to_dict()

            job = DriveMountJob(
                job_id=uuid.uuid4().hex[:10],
                endpoint=s.endpoint,
                session=s.name,
                account_id=aid,
                account_email=email,
                mount_path=clean_path,
                status="starting",
                message=f"正在向云端实例 {s.name} 请求挂载 {clean_path}…",
            )
            self._jobs_by_id[job.job_id] = job
            self._active_by_endpoint[s.endpoint] = job

        threading.Thread(
            target=self._run_mount_worker,
            args=(job, s, creds),
            name=f"colab-drive-{job.job_id}",
            daemon=True,
        ).start()

        job.ready_event.wait(timeout=self._start_wait_timeout)
        with self._lock:
            return job.to_dict()

    def confirm_auth(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs_by_id.get((job_id or "").strip())
            if job is None:
                raise ValueError("未找到对应的 Google Drive 挂载任务，请重新点击「挂载 Drive」")
            if job.status == "awaiting_auth":
                job.status = "mounting"
                job.message = "正在向云端 VM 注入 Drive 凭证并完成挂载…"
                job.confirm_event.set()
            elif job.done_event.is_set():
                return job.to_dict()

        job.done_event.wait(timeout=self._confirm_wait_timeout)
        with self._lock:
            return job.to_dict()

    def cancel_mount(self, job_id: str = "", endpoint: str = "") -> dict[str, Any]:
        with self._lock:
            job: Optional[DriveMountJob] = None
            if job_id:
                job = self._jobs_by_id.get(job_id.strip())
            elif endpoint:
                job = self._active_by_endpoint.get(endpoint.strip())
            if job is None:
                return {"ok": True, "status": "cancelled", "message": "已取消挂载"}
            if not job.done_event.is_set():
                job.cancel_event.set()
                job.confirm_event.set()
                job.status = "cancelled"
                job.message = "已取消挂载 Google Drive"
                job.finished_at = time.time()
                job.ready_event.set()
            if self._active_by_endpoint.get(job.endpoint) is job:
                self._active_by_endpoint.pop(job.endpoint, None)
            return job.to_dict()

    def _run_mount_worker(self, job: DriveMountJob, s: Any, creds: Any) -> None:
        aid = job.account_id
        store = self._engine._state_store(aid)
        lock = get_endpoint_lock(s.endpoint)
        auth_session = AuthorizedSession(creds)
        prop_error: list[str] = []

        with lock:
            try:
                s = self._engine._refresh_session_token_if_needed(s, account=aid)
            except Exception as exc:
                self._fail_job(job, f"刷新云端实例令牌失败：{exc}")
                return

            def on_started(kid: str) -> None:
                s.kernel_id = kid
                store.add(s)

            def on_sess_started(sid: str) -> None:
                s.session_id = sid
                store.add(s)

            rt = self._runtime_cls(
                s.url,
                s.token,
                session_name=s.name,
                kernel_id=s.kernel_id,
                session_id=s.session_id,
                on_kernel_started=on_started,
                on_session_started=on_sess_started,
            )

            def drivefs_hook(deserialize_msg: dict[str, Any], wsclient: Any) -> bool:
                content = deserialize_msg.get("content", {})
                if content.get("request", {}).get("authType") != "dfs_ephemeral":
                    return False

                msg_id = deserialize_msg.get("metadata", {}).get("colab_msg_id")
                url = f"{Prod().domain}/tun/m/credentials-propagation/{s.endpoint}"
                params = {
                    "authuser": "0",
                    "authtype": "dfs_ephemeral",
                    "version": "2",
                    "dryrun": "true",
                    "propagate": "true",
                    "record": "false",
                }
                try:
                    r_get = auth_session.request("GET", url, params=params, timeout=15)
                    d_get = parse_propagation_response(r_get)
                    token = d_get.get("token") if get_status_code(r_get) == 200 else None
                    if not token:
                        prop_error.append(
                            _format_propagation_error(
                                get_status_code(r_get), d_get, job.account_email
                            )
                        )
                        return True

                    headers = {"x-goog-colab-token": token}
                    r_dry = auth_session.request(
                        "POST",
                        url,
                        params=params,
                        headers=headers,
                        files={"file_id": (None, "empty.ipynb")},
                        timeout=15,
                    )
                    d_dry = parse_propagation_response(r_dry)

                    if not d_dry.get("success"):
                        uri = d_dry.get("unauthorized_redirect_uri")
                        if not uri:
                            prop_error.append(
                                _format_propagation_error(
                                    get_status_code(r_dry), d_dry, job.account_email
                                )
                            )
                            return True

                        with self._lock:
                            if job.cancel_event.is_set():
                                return True
                            job.status = "awaiting_auth"
                            job.auth_url = str(uri)
                            job.message = (
                                f"请在浏览器中选择 {job.account_email or '当前账号'} 点击「Continue / 允许」，"
                                "完成后回到此面板点「我已允许，完成挂载」"
                            )
                        job.ready_event.set()

                        confirmed = job.confirm_event.wait(timeout=self._auth_wait_timeout)
                        if not confirmed or job.cancel_event.is_set():
                            if not job.cancel_event.is_set():
                                prop_error.append("等待浏览器授权超时（超过 5 分钟），请重试")
                            return True

                    with self._lock:
                        job.status = "mounting"
                        job.message = f"正在将 Google Drive 挂载至 {job.mount_path}…"

                    params["dryrun"] = "false"
                    r_prop = auth_session.request(
                        "POST",
                        url,
                        params=params,
                        headers=headers,
                        files={"file_id": (None, "empty.ipynb")},
                        timeout=20,
                    )
                    prop_status = get_status_code(r_prop)
                    if prop_status != 200:
                        prop_error.append(
                            _format_propagation_error(
                                prop_status,
                                parse_propagation_response(r_prop),
                                job.account_email,
                            )
                        )
                except Exception as exc:
                    prop_error.append(f"Drive 凭证交互异常：{exc}")
                finally:
                    try:
                        _send_colab_reply(wsclient, deserialize_msg, msg_id)
                    except Exception as reply_exc:
                        logger.debug("Failed sending colab_reply: %s", reply_exc)
                return True

            rt.colab_request_hook = drivefs_hook
            s.running = "mounting_drive"
            s.last_execution = (
                "drive_mount",
                None,
                datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            )
            store.add(s)

            try:
                mount_code = (
                    "import os\n"
                    f"_cm_mp = {job.mount_path!r}\n"
                    "if os.path.isdir(os.path.join(_cm_mp, 'MyDrive')):\n"
                    "    print('__CM_DRIVE_OK__=already_mounted')\n"
                    "else:\n"
                    "    from google.colab import drive\n"
                    "    drive.mount(_cm_mp)\n"
                    "    if os.path.isdir(os.path.join(_cm_mp, 'MyDrive')):\n"
                    "        print('__CM_DRIVE_OK__=mounted')\n"
                    "    else:\n"
                    "        raise RuntimeError('Mount command finished but MyDrive directory not found')\n"
                )
                outputs = rt.execute_code(
                    mount_code, allow_stdin=True, timeout=EXEC_TIMEOUT_SEC
                )

                if job.cancel_event.is_set():
                    with self._lock:
                        job.status = "cancelled"
                        job.message = "已取消挂载 Google Drive"
                        job.finished_at = time.time()
                        if self._active_by_endpoint.get(job.endpoint) is job:
                            self._active_by_endpoint.pop(job.endpoint, None)
                    return

                stdout_all = "".join(
                    str(o.get("text") or "")
                    for o in outputs
                    if o.get("output_type") == "stream"
                )
                errors = [o for o in outputs if o.get("output_type") == "error"]

                if "__CM_DRIVE_OK__=already_mounted" in stdout_all:
                    self._succeed_job(
                        job,
                        f"Google Drive 已处于挂载状态（{job.mount_path}/MyDrive）",
                    )
                elif "__CM_DRIVE_OK__=mounted" in stdout_all and not errors:
                    self._succeed_job(
                        job,
                        f"Google Drive 挂载成功：{job.mount_path}/MyDrive",
                    )
                else:
                    if prop_error:
                        err_msg = prop_error[0]
                    elif errors:
                        first = errors[0]
                        err_msg = f"挂载失败：{first.get('ename', 'Error')}: {first.get('evalue', '')}"
                    else:
                        err_msg = "Google Drive 挂载未完成，请重试"
                    self._fail_job(job, err_msg)
            except Exception as exc:
                if job.cancel_event.is_set():
                    return
                err_msg = prop_error[0] if prop_error else f"挂载 Google Drive 失败：{exc}"
                self._fail_job(job, err_msg)
            finally:
                s.running = None
                try:
                    store.add(s)
                except Exception:
                    pass
                try:
                    rt.stop(shutdown_kernel=False)
                except Exception:
                    pass
                job.ready_event.set()
                job.done_event.set()

    def _succeed_job(self, job: DriveMountJob, message: str) -> None:
        with self._lock:
            job.status = "mounted"
            job.auth_url = None
            job.error = None
            job.message = message
            job.finished_at = time.time()
            self._mounted_by_endpoint[job.endpoint] = job.mount_path
            if self._active_by_endpoint.get(job.endpoint) is job:
                self._active_by_endpoint.pop(job.endpoint, None)
        if self._on_mounted is not None:
            try:
                self._on_mounted(job.endpoint, job.mount_path)
            except Exception as exc:
                logger.debug("on_mounted hook warning: %s", exc)

    def _fail_job(self, job: DriveMountJob, error_message: str) -> None:
        with self._lock:
            job.status = "error"
            job.error = error_message
            job.message = error_message
            job.finished_at = time.time()
            if self._active_by_endpoint.get(job.endpoint) is job:
                self._active_by_endpoint.pop(job.endpoint, None)
        job.ready_event.set()
        job.done_event.set()

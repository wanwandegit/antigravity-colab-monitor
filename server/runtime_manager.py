"""Runtime lifecycle management: session sync, provisioning, specs probing, restart & interrupt."""

from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Optional
from urllib.parse import urljoin

import requests
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials

from colab_cli.client import (
    Accelerator,
    Client,
    ListedAssignment,
    PostAssignmentResponse,
    Prod,
    Shape,
    shape_display_label,
)
from colab_cli.runtime import ColabRuntime
from colab_cli.state import SessionState, StateStore

from auth_adapter import open_state_store
from engine_utils import (
    SPECS_PROBE_CODE,
    TOKEN_REFRESH_MARGIN,
    apply_proxy_info,
    build_colab_web_url,
    build_env_prelude,
    format_assignment_error,
    get_endpoint_lock,
    hardware_label,
    parse_specs_outputs,
    resolve_hardware,
)
from settings import (
    get_account_settings,
    get_mutable_account_bucket,
    resolve_account_id,
)

logger = logging.getLogger("colab-monitor.engine.runtime")


class RuntimeManagerMixin:
    """Mixin managing Google Colab VM assignments, tokens, specs probing, and kernel control."""

    _get_credentials: Callable[[], tuple[Optional[Credentials], Optional[str]]]
    _get_credentials_for_account: Optional[
        Callable[[str], tuple[Optional[Credentials], Optional[str], Optional[str]]]
    ]
    _load_settings: Callable[[], dict[str, Any]]
    _save_settings: Callable[[dict[str, Any]], None]

    def _resolve_account_scope(self, account: str = "") -> Optional[str]:
        settings = self._load_settings()
        cleaned = (account or "").strip()
        if cleaned:
            return resolve_account_id(settings, cleaned, strict=True)
        return resolve_account_id(settings, "", strict=False)

    def _state_store(self, account_id: Optional[str] = None) -> StateStore:
        return open_state_store(account_id)

    def _require_client(
        self, account: str = ""
    ) -> tuple[Client, AuthorizedSession]:
        getter = getattr(self, "_get_credentials_for_account", None)
        if getter is not None:
            creds, err, _ = getter(account)
        else:
            creds, err = self._get_credentials()
        if creds is None:
            raise RuntimeError(
                err or "尚未完成 Google Colab 授权，请先在 Colab Monitor 面板登录"
            )
        session = AuthorizedSession(creds)
        return Client(Prod(), session), session

    def _set_active_session_name(
        self, name: str, account_id: Optional[str] = None
    ) -> None:
        try:
            settings = self._load_settings()
            bucket = get_mutable_account_bucket(settings, account_id)
            if bucket.get("active_session") != name:
                bucket["active_session"] = name
                self._save_settings(settings)
        except Exception as exc:
            logger.debug("Failed saving active_session setting: %s", exc)

    def _get_active_session_name(
        self, account_id: Optional[str] = None
    ) -> Optional[str]:
        try:
            bucket = get_account_settings(self._load_settings(), account_id)
            return bucket.get("active_session")
        except Exception:
            return None

    def get_cached_specs(
        self, endpoint: str, account_id: Optional[str] = None
    ) -> Optional[dict[str, Any]]:
        try:
            bucket = get_account_settings(self._load_settings(), account_id)
            cache = bucket.get("runtime_specs_cache") or {}
            val = cache.get(endpoint)
            return val if isinstance(val, dict) else None
        except Exception:
            return None

    def _save_cached_specs(
        self, endpoint: str, specs: dict[str, Any], account_id: Optional[str] = None
    ) -> None:
        try:
            settings = self._load_settings()
            bucket = get_mutable_account_bucket(settings, account_id)
            cache = dict(bucket.get("runtime_specs_cache") or {})
            cache[endpoint] = specs
            bucket["runtime_specs_cache"] = cache
            self._save_settings(settings)
        except Exception as exc:
            logger.debug("Failed saving runtime specs cache: %s", exc)

    def prune_specs_cache(
        self, active_endpoints: set[str], account_id: Optional[str] = None
    ) -> None:
        try:
            settings = self._load_settings()
            bucket = get_mutable_account_bucket(settings, account_id)
            cache = bucket.get("runtime_specs_cache")
            if not isinstance(cache, dict) or not cache:
                return
            pruned = {ep: val for ep, val in cache.items() if ep in active_endpoints}
            if len(pruned) != len(cache):
                bucket["runtime_specs_cache"] = pruned
                self._save_settings(settings)
        except Exception as exc:
            logger.debug("Failed pruning runtime specs cache: %s", exc)

    def sync_sessions(
        self, client: Optional[Client] = None, account: str = ""
    ) -> tuple[dict[str, SessionState], list[ListedAssignment]]:
        """Sync local StateStore with live cloud assignments and refresh proxy tokens."""
        aid = self._resolve_account_scope(account)
        if client is None:
            client, _ = self._require_client(account=account)
        store = self._state_store(aid)
        assignments = client.list_assignments()
        by_endpoint = {a.endpoint: a for a in assignments}
        local_sessions = store.list()

        synced: dict[str, SessionState] = {}
        for name, s in local_sessions.items():
            if s.endpoint not in by_endpoint:
                try:
                    store.remove(name)
                except Exception:
                    pass
                continue
            a = by_endpoint[s.endpoint]
            apply_proxy_info(s, a.runtime_proxy_info)
            s.accelerator = a.accelerator.value
            s.variant = a.variant.name
            s.machine_shape = a.machine_shape.name
            try:
                store.add(s)
            except Exception as exc:
                logger.debug("Failed updating synced session %s: %s", name, exc)
            synced[name] = s

        return synced, assignments

    def _adopt_assignment(
        self,
        assignment: ListedAssignment,
        preferred_name: Optional[str] = None,
        account_id: Optional[str] = None,
    ) -> SessionState:
        """Register an existing cloud assignment (e.g. from Colab Web) in local StateStore."""
        hw = hardware_label(assignment.accelerator.value).lower()
        short_id = assignment.endpoint.split("-")[-1][:5]
        name = (preferred_name or "").strip() or f"{hw}-{short_id}"
        store = self._state_store(account_id)
        existing = store.get(name)
        if existing and existing.endpoint != assignment.endpoint:
            name = f"{name}-{uuid.uuid4().hex[:4]}"

        s = SessionState(
            name=name,
            token=assignment.runtime_proxy_info.token,
            url=assignment.runtime_proxy_info.url,
            endpoint=assignment.endpoint,
            token_expires_at=assignment.runtime_proxy_info.expires_at(),
            variant=assignment.variant.name,
            accelerator=assignment.accelerator.value,
            machine_shape=assignment.machine_shape.name,
        )
        store.add(s)
        return s

    def create_runtime(
        self,
        accelerator: str = "CPU",
        name: str = "",
        high_mem: bool = False,
        init_kernel: bool = True,
        work_dir: str = "",
        packages: Optional[list[str]] = None,
        env: Optional[dict[str, str]] = None,
        startup_code: str = "",
        probe_specs: bool = True,
        client: Optional[Client] = None,
        account: str = "",
    ) -> SessionState:
        """Provision a new Colab runtime, optionally warm up kernel, run startup setup & probe hardware."""
        aid = self._resolve_account_scope(account)
        if client is None:
            client, _ = self._require_client(account=account)

        variant, accel, shape = resolve_hardware(accelerator, high_mem=high_mem)
        session_name = (
            (name or "").strip()
            or f"{('cpu' if accel == Accelerator.NONE else accel.value.lower())}-{uuid.uuid4().hex[:5]}"
        )

        # Validate env var keys before allocating a billable VM
        env_prelude = build_env_prelude(env)
        clean_pkgs = [str(p).strip() for p in (packages or []) if str(p).strip()]
        clean_workdir = (work_dir or "").strip() or "/content"
        if not clean_workdir.startswith("/"):
            clean_workdir = f"/content/{clean_workdir.lstrip('./')}"
        clean_startup = (startup_code or "").strip()

        try:
            res = client.assign(
                uuid.uuid4(),
                variant=variant,
                accelerator=accel,
                shape=shape,
            )
        except Exception as exc:
            raise RuntimeError(format_assignment_error(exc, accel)) from exc

        if isinstance(res, PostAssignmentResponse):
            token = res.runtime_proxy_info.token
            url = res.runtime_proxy_info.url
            endpoint = res.endpoint
            expires_at = res.runtime_proxy_info.expires_at()
        else:
            token = (
                res.runtime_proxy_info.token
                if hasattr(res, "runtime_proxy_info")
                else ""
            )
            url = (
                res.runtime_proxy_info.url
                if hasattr(res, "runtime_proxy_info")
                else ""
            )
            endpoint = res.endpoint
            expires_at = (
                res.runtime_proxy_info.expires_at()
                if hasattr(res, "runtime_proxy_info")
                else None
            )

        s = SessionState(
            name=session_name,
            token=token,
            url=url,
            endpoint=endpoint,
            token_expires_at=expires_at,
            variant=variant.value,
            accelerator=accel.value,
            machine_shape=(
                Shape.HIGH_RAM.name if shape == Shape.HIGH_RAM else Shape.STANDARD.name
            ),
        )
        store = self._state_store(aid)
        store.add(s)
        self._set_active_session_name(s.name, account_id=aid)

        needs_bootstrap = bool(
            init_kernel
            or clean_pkgs
            or env_prelude
            or clean_startup
            or clean_workdir != "/content"
        )
        if needs_bootstrap:
            try:
                self._bootstrap_new_runtime(
                    s=s,
                    store=store,
                    work_dir=clean_workdir,
                    env_prelude=env_prelude,
                    packages=clean_pkgs,
                    startup_code=clean_startup,
                    probe_specs=probe_specs,
                    account_id=aid,
                )
            except Exception as exc:
                logger.warning(
                    "Runtime %s created but bootstrap step reported warning: %s",
                    s.endpoint,
                    exc,
                )

        return s

    def _bootstrap_new_runtime(
        self,
        s: SessionState,
        store: StateStore,
        work_dir: str = "/content",
        env_prelude: str = "",
        packages: Optional[list[str]] = None,
        startup_code: str = "",
        probe_specs: bool = True,
        account_id: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """Start/attach kernel, apply startup config (cwd/env/packages/script), and probe hardware specs."""
        def on_started(kid: str) -> None:
            s.kernel_id = kid
            store.add(s)

        def on_sess_started(sid: str) -> None:
            s.session_id = sid
            store.add(s)

        lock = get_endpoint_lock(s.endpoint)
        with lock:
            rt = ColabRuntime(
                s.url,
                s.token,
                session_name=s.name,
                kernel_id=s.kernel_id,
                session_id=s.session_id,
                on_kernel_started=on_started,
                on_session_started=on_sess_started,
            )
            s.running = "initializing"
            store.add(s)
            specs: Optional[dict[str, Any]] = None
            try:
                init_lines = [
                    "import os",
                    f"os.makedirs({work_dir!r}, exist_ok=True)",
                    f"os.chdir({work_dir!r})",
                ]
                if env_prelude:
                    init_lines.append(env_prelude)
                rt.execute_code("\n".join(init_lines), timeout=60.0)

                if packages:
                    s.running = f"installing({len(packages)} pkgs)"
                    store.add(s)
                    pkg_code = (
                        "import shutil, subprocess, sys\n"
                        f"_args = {packages!r}\n"
                        "cmd = ['uv', 'pip', 'install', '--system', *_args] if shutil.which('uv') "
                        "else [sys.executable, '-m', 'pip', 'install', '-q', *_args]\n"
                        "subprocess.run(cmd, check=True)\n"
                    )
                    rt.execute_code(pkg_code, timeout=300.0)

                if startup_code:
                    s.running = "startup_script"
                    store.add(s)
                    rt.execute_code(startup_code, timeout=180.0)

                if probe_specs:
                    s.running = "probing_specs"
                    store.add(s)
                    raw_out = rt.execute_code(SPECS_PROBE_CODE, timeout=30.0)
                    specs = parse_specs_outputs(raw_out)
                    if specs:
                        self._save_cached_specs(s.endpoint, specs, account_id=account_id)
            finally:
                s.running = None
                store.add(s)
                rt.stop(shutdown_kernel=False)
            return specs

    def probe_runtime_specs(
        self, session: str = "", account: str = ""
    ) -> dict[str, Any]:
        """Probe live GPU VRAM, RAM, CPU cores, disk, Python/CUDA/PyTorch versions on an active VM."""
        aid = self._resolve_account_scope(account)
        s, _ = self.resolve_or_create_session(
            session=session, auto_create=False, account=account
        )
        raw_out = self._execute_on_session(  # type: ignore[attr-defined]
            s, SPECS_PROBE_CODE, label="probe_specs", timeout=30.0, account=account
        )
        specs = parse_specs_outputs(raw_out)
        if not specs:
            raise RuntimeError("未能解析云端硬件探针输出，请稍后重试")
        self._save_cached_specs(s.endpoint, specs, account_id=aid)
        return {
            "ok": True,
            "session": s.name,
            "endpoint": s.endpoint,
            "hardware": hardware_label(s.accelerator),
            "shape": shape_display_label(s.machine_shape),
            "specs": specs,
        }

    def resolve_or_create_session(
        self,
        session: str = "",
        accelerator: str = "",
        high_mem: bool = False,
        auto_create: bool = True,
        account: str = "",
    ) -> tuple[SessionState, bool]:
        """Resolve an existing active Colab runtime, or auto-provision one.

        Returns `(session_state, was_created)`.
        """
        aid = self._resolve_account_scope(account)
        client, _ = self._require_client(account=account)
        synced, assignments = self.sync_sessions(client, account=account)
        by_endpoint = {a.endpoint: a for a in assignments}
        local_by_endpoint = {s.endpoint: s for s in synced.values()}

        target = (session or "").strip()
        req_hw = (accelerator or "").strip().upper()
        if req_hw == "NONE":
            req_hw = "CPU"

        if target:
            if target in synced:
                s = synced[target]
                self._set_active_session_name(s.name, account_id=aid)
                return s, False
            if target in local_by_endpoint:
                s = local_by_endpoint[target]
                self._set_active_session_name(s.name, account_id=aid)
                return s, False
            if target in by_endpoint:
                s = self._adopt_assignment(by_endpoint[target], account_id=aid)
                self._set_active_session_name(s.name, account_id=aid)
                return s, False
            if auto_create:
                hw_to_create = req_hw or "CPU"
                s = self.create_runtime(
                    accelerator=hw_to_create,
                    name=target,
                    high_mem=high_mem,
                    init_kernel=False,
                    client=client,
                    account=account,
                )
                return s, True
            raise RuntimeError(
                f"未找到活跃的 Colab 服务器 '{target}'。"
                f"当前活跃实例：{[s.name for s in synced.values()] or [a.endpoint for a in assignments]}"
            )

        def _matches_hw(accel_val: str) -> bool:
            if not req_hw:
                return True
            return hardware_label(accel_val) == req_hw

        active_name = self._get_active_session_name(account_id=aid)
        if active_name and active_name in synced:
            cand = synced[active_name]
            if _matches_hw(cand.accelerator):
                return cand, False

        matching_local = [s for s in synced.values() if _matches_hw(s.accelerator)]
        if matching_local:
            chosen = matching_local[0]
            self._set_active_session_name(chosen.name, account_id=aid)
            return chosen, False

        matching_cloud = [a for a in assignments if _matches_hw(a.accelerator.value)]
        if matching_cloud:
            s = self._adopt_assignment(matching_cloud[0], account_id=aid)
            self._set_active_session_name(s.name, account_id=aid)
            return s, False

        if auto_create:
            hw_to_create = req_hw or "CPU"
            s = self.create_runtime(
                accelerator=hw_to_create,
                name="",
                high_mem=high_mem,
                init_kernel=False,
                client=client,
                account=account,
            )
            return s, True

        if req_hw:
            raise RuntimeError(
                f"当前没有运行中的 {req_hw} 服务器（且 auto_create=False）。"
            )
        raise RuntimeError(
            "当前没有运行中的 Colab 服务器（且 auto_create=False）。请先新建服务器或启用自动创建。"
        )

    def _refresh_session_token_if_needed(
        self, s: SessionState, account: str = ""
    ) -> SessionState:
        needs_refresh = (
            not s.token
            or not s.url
            or not s.token_expires_at
            or (s.token_expires_at - datetime.now(timezone.utc) <= TOKEN_REFRESH_MARGIN)
        )
        if not needs_refresh:
            return s
        aid = self._resolve_account_scope(account)
        store = self._state_store(aid)
        client, _ = self._require_client(account=account)
        assignments = client.list_assignments()
        by_endpoint = {a.endpoint: a for a in assignments}
        if s.endpoint not in by_endpoint:
            store.remove(s.name)
            raise RuntimeError(
                f"Colab 服务器 {s.name} ({s.endpoint}) 已在云端释放或过期，请重新执行以自动新建。"
            )
        apply_proxy_info(s, by_endpoint[s.endpoint].runtime_proxy_info)
        store.add(s)
        return s

    def stop_runtime(self, endpoint_or_name: str, account: str = "") -> str:
        """Stop kernel, unassign VM, and clean up local StateStore. Returns human label."""
        target = (endpoint_or_name or "").strip()
        if not target:
            raise ValueError("请提供要停止的实例 endpoint 或会话名称")

        aid = self._resolve_account_scope(account)
        client, _ = self._require_client(account=account)
        store: Optional[StateStore] = None
        local_sessions = {}
        try:
            store = self._state_store(aid)
            local_sessions = store.list()
        except Exception as exc:
            logger.debug("Ignoring local StateStore error during stop_runtime: %s", exc)

        endpoint = target
        matched_session: Optional[SessionState] = None
        if target in local_sessions:
            matched_session = local_sessions[target]
            endpoint = matched_session.endpoint
        else:
            for sess in local_sessions.values():
                if sess.endpoint == target:
                    matched_session = sess
                    break

        if matched_session is not None:
            try:
                rt = ColabRuntime(
                    matched_session.url,
                    matched_session.token,
                    kernel_id=matched_session.kernel_id,
                    session_id=matched_session.session_id,
                )
                rt.stop(shutdown_kernel=True)
            except Exception:
                pass

        client.unassign(endpoint)

        if matched_session is not None and store is not None:
            try:
                store.remove(matched_session.name)
            except Exception:
                pass

        try:
            settings = self._load_settings()
            bucket = get_mutable_account_bucket(settings, aid)
            cache = bucket.get("runtime_specs_cache")
            if isinstance(cache, dict) and endpoint in cache:
                del cache[endpoint]
                bucket["runtime_specs_cache"] = cache
                self._save_settings(settings)
        except Exception:
            pass

        time.sleep(0.4)
        return (
            f"{matched_session.name} ({endpoint})"
            if matched_session is not None
            else endpoint
        )

    def restart_kernel(
        self, session: str = "", account: str = ""
    ) -> SessionState:
        """Restart the Jupyter kernel on an active Colab VM without releasing the VM."""
        aid = self._resolve_account_scope(account)
        s, _ = self.resolve_or_create_session(
            session=session, auto_create=False, account=account
        )
        s = self._refresh_session_token_if_needed(s, account=account)
        store = self._state_store(aid)

        lock = get_endpoint_lock(s.endpoint)
        with lock:
            def on_started(kid: str) -> None:
                s.kernel_id = kid
                store.add(s)

            def on_sess_started(sid: str) -> None:
                s.session_id = sid
                store.add(s)

            rt = ColabRuntime(
                s.url,
                s.token,
                session_name=s.name,
                kernel_id=s.kernel_id,
                session_id=s.session_id,
                on_kernel_started=on_started,
                on_session_started=on_sess_started,
            )
            try:
                if s.kernel_id:
                    rt.restart(timeout=60.0)
                else:
                    rt.execute_code(
                        "import os; os.makedirs('/content', exist_ok=True); os.chdir('/content')",
                        timeout=60.0,
                    )
            finally:
                rt.stop(shutdown_kernel=False)
        return s

    def interrupt_kernel(
        self, session: str = "", account: str = ""
    ) -> dict[str, Any]:
        """Interrupt a running execution on the remote kernel via HTTP without acquiring the execution lock."""
        s, _ = self.resolve_or_create_session(
            session=session, auto_create=False, account=account
        )
        if not s.kernel_id:
            raise RuntimeError(f"实例 {s.name} 当前尚未启动远程内核，无需中断")
        s = self._refresh_session_token_if_needed(s, account=account)
        interrupt_url = urljoin(
            s.url.rstrip("/") + "/", f"api/kernels/{s.kernel_id}/interrupt"
        )
        resp = requests.post(
            interrupt_url,
            params={"authuser": "0", "colab-runtime-proxy-token": s.token},
            headers={
                "X-Colab-Runtime-Proxy-Token": s.token,
                "X-Colab-Client-Agent": "colab-cli",
            },
            timeout=15,
        )
        if not resp.ok:
            raise RuntimeError(
                f"内核中断请求失败 (HTTP {resp.status_code}): {resp.text[:200]}"
            )
        return {
            "ok": True,
            "session": s.name,
            "endpoint": s.endpoint,
            "kernel_id": s.kernel_id,
            "hardware": hardware_label(s.accelerator),
        }

    def get_web_url(self, session: str = "", account: str = "") -> dict[str, Any]:
        """Build the direct Colab Web attach URL for an active runtime."""
        s, _ = self.resolve_or_create_session(
            session=session, auto_create=False, account=account
        )
        url = build_colab_web_url(s.endpoint)
        return {
            "ok": True,
            "session": s.name,
            "endpoint": s.endpoint,
            "hardware": hardware_label(s.accelerator),
            "web_url": url,
        }

"""Standalone direct Google Colab runtime, execution, notebook, and file engine.

Connects directly to Google Colab backends via google-colab-cli's official
assignment API, Jupyter Kernel WebSocket, and Jupyter Contents REST API —
requiring neither VS Code nor manual server creation.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import tempfile
import threading
import time
import uuid
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import quote, urljoin

import nbformat
import requests
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials
from nbformat.v4 import new_output

from colab_cli.client import (
    Accelerator,
    Client,
    ColabRequestError,
    HIGH_MEM_ONLY_ACCELERATORS,
    ListedAssignment,
    PostAssignmentResponse,
    Prod,
    RuntimeProxyInfo,
    Shape,
    TooManyAssignmentsError,
    Variant,
    resolve_assign_shape,
    shape_display_label,
)
from colab_cli.contents import ContentsClient
from colab_cli.runtime import ColabRuntime
from colab_cli.state import SessionState, StateStore
from colab_cli.utils import get_status_code, is_terminal_error, render_display_data

logger = logging.getLogger("colab-monitor.engine")

TOKEN_REFRESH_MARGIN = timedelta(minutes=5)
MAX_OUTPUT_CHARS = 24000
TITLE_REGEX = re.compile(r"^\s*#\s*@title\s+(.*)", re.MULTILINE)
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
ENV_KEY_REGEX = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

GPU_MAP: dict[str, Accelerator] = {
    "T4": Accelerator.T4,
    "L4": Accelerator.L4,
    "G4": Accelerator.G4,
    "A100": Accelerator.A100,
    "H100": Accelerator.H100,
}
TPU_MAP: dict[str, Accelerator] = {
    "V5E1": Accelerator.V5E1,
    "V6E1": Accelerator.V6E1,
}

HARDWARE_CATALOG: dict[str, dict[str, Any]] = {
    "CPU": {
        "vram": "无 GPU",
        "ram_standard": "~12.7 GB",
        "ram_high_mem": "~51 GB",
        "supports_high_mem": True,
        "note": "轻量脚本、数据清洗与调试",
    },
    "T4": {
        "vram": "15 GB",
        "ram_standard": "~12.7 GB",
        "ram_high_mem": "~51 GB",
        "supports_high_mem": True,
        "note": "入门 GPU · 推理与中小模型",
    },
    "L4": {
        "vram": "22.5 GB",
        "ram_standard": "~53 GB",
        "ram_high_mem": None,
        "supports_high_mem": False,
        "note": "高性价比 GPU · 固定高内存规格",
    },
    "G4": {
        "vram": "RTX PRO 6000",
        "ram_standard": "高显存",
        "ram_high_mem": "高内存",
        "supports_high_mem": True,
        "note": "新一代工作站级 GPU（以实时检测为准）",
    },
    "A100": {
        "vram": "40 GB",
        "ram_standard": "~83.5 GB",
        "ram_high_mem": "~167 GB",
        "supports_high_mem": True,
        "note": "旗舰训练 GPU · 大模型微调",
    },
    "H100": {
        "vram": "80 GB",
        "ram_standard": "~167 GB",
        "ram_high_mem": "~167 GB",
        "supports_high_mem": True,
        "note": "超大规模训练与推理",
    },
    "V5E1": {
        "vram": "16 GB HBM",
        "ram_standard": "~47 GB",
        "ram_high_mem": None,
        "supports_high_mem": False,
        "note": "TPU v5e-1 · JAX / PyTorch XLA",
    },
    "V6E1": {
        "vram": "32 GB HBM",
        "ram_standard": "~170 GB",
        "ram_high_mem": None,
        "supports_high_mem": False,
        "note": "TPU v6e-1 · 高带宽矩阵加速",
    },
}

_SPECS_PROBE_CODE = r"""
import importlib.metadata as _cm_meta
import json as _cm_json
import os as _cm_os
import platform as _cm_plat
import re as _cm_re
import shutil as _cm_shutil
import subprocess as _cm_sub

_cm_info = {
    "hostname": _cm_plat.node(),
    "cwd": _cm_os.getcwd(),
    "python_version": _cm_plat.python_version(),
    "cpu_count": _cm_os.cpu_count(),
    "ram_used_gb": None,
    "ram_total_gb": None,
    "disk_used_gb": None,
    "disk_total_gb": None,
    "gpu_name": None,
    "gpu_vram_used_gb": None,
    "gpu_vram_total_gb": None,
    "gpu_util_pct": None,
    "gpu_temp_c": None,
    "cuda_version": None,
    "torch_version": None,
}

try:
    _mem = {}
    with open("/proc/meminfo", "r", encoding="utf-8") as _f:
        for _line in _f:
            if ":" in _line:
                _k, _v = _line.split(":", 1)
                _parts = _v.strip().split()
                if _parts:
                    _mem[_k.strip()] = int(_parts[0])
    if "MemTotal" in _mem:
        _tot = _mem["MemTotal"] / (1024 * 1024)
        _avail = _mem.get("MemAvailable", _mem.get("MemFree", 0)) / (1024 * 1024)
        _cm_info["ram_total_gb"] = round(_tot, 1)
        _cm_info["ram_used_gb"] = round(max(0.0, _tot - _avail), 1)
except Exception:
    pass

try:
    _du = _cm_shutil.disk_usage("/content" if _cm_os.path.exists("/content") else "/")
    _cm_info["disk_total_gb"] = round(_du.total / (1024 ** 3), 1)
    _cm_info["disk_used_gb"] = round(_du.used / (1024 ** 3), 1)
except Exception:
    pass

try:
    _cm_info["torch_version"] = _cm_meta.version("torch")
except Exception:
    pass

if _cm_shutil.which("nvidia-smi"):
    try:
        _q = _cm_sub.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=6,
        )
        if _q.returncode == 0 and _q.stdout.strip():
            _cols = [c.strip() for c in _q.stdout.strip().splitlines()[0].split(",")]
            if len(_cols) >= 3:
                _cm_info["gpu_name"] = _cols[0]
                _cm_info["gpu_vram_used_gb"] = round(float(_cols[1]) / 1024.0, 2)
                _cm_info["gpu_vram_total_gb"] = round(float(_cols[2]) / 1024.0, 2)
            if len(_cols) >= 4 and _cols[3].isdigit():
                _cm_info["gpu_util_pct"] = int(_cols[3])
            if len(_cols) >= 5 and _cols[4].isdigit():
                _cm_info["gpu_temp_c"] = int(_cols[4])
        _hdr = _cm_sub.run(["nvidia-smi"], capture_output=True, text=True, timeout=6)
        _m = _cm_re.search(r"CUDA Version:\s*([0-9.]+)", _hdr.stdout or "")
        if _m:
            _cm_info["cuda_version"] = _m.group(1)
    except Exception:
        pass

print("__COLAB_SPECS_JSON__=" + _cm_json.dumps(_cm_info, ensure_ascii=False))
"""

_endpoint_locks_guard = threading.Lock()
_endpoint_locks: dict[str, threading.Lock] = {}


def _get_endpoint_lock(endpoint: str) -> threading.Lock:
    with _endpoint_locks_guard:
        lock = _endpoint_locks.get(endpoint)
        if lock is None:
            lock = threading.Lock()
            _endpoint_locks[endpoint] = lock
        return lock


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text or "")


def hardware_label(accel: str) -> str:
    val = (accel or "NONE").upper()
    return "CPU" if val in ("NONE", "") else val


def resolve_hardware(
    accelerator: str, high_mem: bool = False
) -> tuple[Variant, Accelerator, Optional[Shape]]:
    hw = (accelerator or "CPU").strip().upper()
    if hw in ("", "CPU", "NONE"):
        variant = Variant.DEFAULT
        accel = Accelerator.NONE
    elif hw in GPU_MAP:
        variant = Variant.GPU
        accel = GPU_MAP[hw]
    elif hw in TPU_MAP:
        variant = Variant.TPU
        accel = TPU_MAP[hw]
    else:
        supported = ", ".join(["CPU", *GPU_MAP.keys(), *TPU_MAP.keys()])
        raise ValueError(f"不支持的硬件型号 '{accelerator}'，可选值：{supported}")
    shape = resolve_assign_shape(accel, high_mem=high_mem)
    return variant, accel, shape


def build_colab_web_url(
    endpoint: str, host: str = "https://colab.research.google.com"
) -> str:
    host_clean = host.rstrip("/")
    backend_path = f"/tun/m/{endpoint}"
    dbu_value = quote(backend_path, safe="")
    fragment_value = f"{host_clean}{backend_path}"
    return (
        f"{host_clean}/notebooks/empty.ipynb"
        f"?dbu={dbu_value}"
        f"#datalabBackendUrl={fragment_value}"
    )


def normalize_remote_path(remote_path: str) -> str:
    """Normalize a remote VM path for Jupyter Contents API (server root is '/').

    - Empty / '.' / '/content' -> 'content'
    - Leading '/' -> relative to VM root (e.g. '/content/a.py' -> 'content/a.py', '/tmp/x' -> 'tmp/x')
    - Relative path without leading '/' -> placed under 'content/' unless already starting with 'content/'
    """
    p = (remote_path or "").strip().replace("\\", "/")
    if not p or p in (".", "./", "/content", "/content/", "content", "content/"):
        return "content"
    if p.startswith("/"):
        return p.lstrip("/").rstrip("/")
    if p.startswith("./"):
        p = p[2:]
    p = p.rstrip("/")
    if p == "content" or p.startswith("content/"):
        return p
    return f"content/{p}"


def _apply_proxy_info(s: SessionState, info: RuntimeProxyInfo) -> None:
    s.token = info.token
    s.url = info.url
    s.token_expires_at = info.expires_at()


def _truncate_text(text: str, limit: int = MAX_OUTPUT_CHARS) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    head = limit // 2
    tail = limit - head
    omitted = len(text) - limit
    return (
        f"{text[:head]}\n\n... [omitted {omitted} chars] ...\n\n{text[-tail:]}",
        True,
    )


def _format_assignment_error(exc: Exception, accel: Accelerator) -> str:
    if isinstance(exc, TooManyAssignmentsError):
        return (
            "创建被拒绝（412）：当前活跃实例数达到上限，或该型号暂时无可用配额。"
            "请先停止闲置服务器或更换型号重试。"
        )
    if isinstance(exc, ColabRequestError):
        if get_status_code(exc) == 400 and accel != Accelerator.NONE:
            return (
                f"当前账号套餐不支持或暂无配额创建 {accel.value}，"
                "请尝试其他可用型号（如 T4 / L4 / CPU）。"
            )
    return f"创建 Colab 服务器失败：{exc}"


class ColabEngine:
    """High-level direct controller for Google Colab runtimes without VS Code."""

    def __init__(
        self,
        get_credentials: Callable[[], tuple[Optional[Credentials], Optional[str]]],
        get_data_dir: Callable[[], Path],
        load_settings: Callable[[], dict[str, Any]],
        save_settings: Callable[[dict[str, Any]], None],
    ) -> None:
        self._get_credentials = get_credentials
        self._get_data_dir = get_data_dir
        self._load_settings = load_settings
        self._save_settings = save_settings

    def _require_client(self) -> tuple[Client, AuthorizedSession]:
        creds, err = self._get_credentials()
        if creds is None:
            raise RuntimeError(
                err or "尚未完成 Google Colab 授权，请先在 Colab Monitor 面板登录"
            )
        session = AuthorizedSession(creds)
        return Client(Prod(), session), session

    def _set_active_session_name(self, name: str) -> None:
        try:
            settings = self._load_settings()
            if settings.get("active_session") != name:
                settings["active_session"] = name
                self._save_settings(settings)
        except Exception as exc:
            logger.debug("Failed saving active_session setting: %s", exc)

    def _get_active_session_name(self) -> Optional[str]:
        try:
            return self._load_settings().get("active_session")
        except Exception:
            return None

    def get_cached_specs(self, endpoint: str) -> Optional[dict[str, Any]]:
        try:
            cache = self._load_settings().get("runtime_specs_cache") or {}
            val = cache.get(endpoint)
            return val if isinstance(val, dict) else None
        except Exception:
            return None

    def _save_cached_specs(self, endpoint: str, specs: dict[str, Any]) -> None:
        try:
            settings = self._load_settings()
            cache = dict(settings.get("runtime_specs_cache") or {})
            cache[endpoint] = specs
            settings["runtime_specs_cache"] = cache
            self._save_settings(settings)
        except Exception as exc:
            logger.debug("Failed saving runtime specs cache: %s", exc)

    def prune_specs_cache(self, active_endpoints: set[str]) -> None:
        try:
            settings = self._load_settings()
            cache = settings.get("runtime_specs_cache")
            if not isinstance(cache, dict) or not cache:
                return
            pruned = {ep: val for ep, val in cache.items() if ep in active_endpoints}
            if len(pruned) != len(cache):
                settings["runtime_specs_cache"] = pruned
                self._save_settings(settings)
        except Exception as exc:
            logger.debug("Failed pruning runtime specs cache: %s", exc)

    def _parse_specs_outputs(
        self, raw_outputs: list[dict[str, Any]]
    ) -> Optional[dict[str, Any]]:
        text_parts: list[str] = []
        for out in raw_outputs:
            if out.get("output_type") == "stream" and out.get("name") != "stderr":
                text_parts.append(out.get("text", ""))
        combined = "".join(text_parts)
        marker = "__COLAB_SPECS_JSON__="
        if marker not in combined:
            return None
        _, _, after = combined.rpartition(marker)
        line = after.strip().splitlines()[0] if after.strip() else ""
        if not line:
            return None
        try:
            data = json.loads(line)
            if isinstance(data, dict):
                data["probed_at"] = datetime.now(timezone.utc).isoformat()
                return data
        except Exception as exc:
            logger.debug("Failed parsing specs JSON: %s", exc)
        return None

    def sync_sessions(
        self, client: Optional[Client] = None
    ) -> tuple[dict[str, SessionState], list[ListedAssignment]]:
        """Sync local StateStore with live cloud assignments and refresh proxy tokens."""
        if client is None:
            client, _ = self._require_client()
        store = StateStore()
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
            _apply_proxy_info(s, a.runtime_proxy_info)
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
    ) -> SessionState:
        """Register an existing cloud assignment (e.g. from Colab Web) in local StateStore."""
        hw = hardware_label(assignment.accelerator.value).lower()
        short_id = assignment.endpoint.split("-")[-1][:5]
        name = (preferred_name or "").strip() or f"{hw}-{short_id}"
        store = StateStore()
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
    ) -> SessionState:
        """Provision a new Colab runtime, optionally warm up kernel, run startup setup & probe hardware."""
        if client is None:
            client, _ = self._require_client()

        variant, accel, shape = resolve_hardware(accelerator, high_mem=high_mem)
        session_name = (
            (name or "").strip()
            or f"{('cpu' if accel == Accelerator.NONE else accel.value.lower())}-{uuid.uuid4().hex[:5]}"
        )

        # Validate env var keys before allocating a billable VM
        env_prelude = self._build_env_prelude(env)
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
            raise RuntimeError(_format_assignment_error(exc, accel)) from exc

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
        store = StateStore()
        store.add(s)
        self._set_active_session_name(s.name)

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
    ) -> Optional[dict[str, Any]]:
        """Start/attach kernel, apply startup config (cwd/env/packages/script), and probe hardware specs."""
        def on_started(kid: str) -> None:
            s.kernel_id = kid
            store.add(s)

        def on_sess_started(sid: str) -> None:
            s.session_id = sid
            store.add(s)

        lock = _get_endpoint_lock(s.endpoint)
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
                    raw_out = rt.execute_code(_SPECS_PROBE_CODE, timeout=30.0)
                    specs = self._parse_specs_outputs(raw_out)
                    if specs:
                        self._save_cached_specs(s.endpoint, specs)
            finally:
                s.running = None
                store.add(s)
                rt.stop(shutdown_kernel=False)
            return specs

    def probe_runtime_specs(self, session: str = "") -> dict[str, Any]:
        """Probe live GPU VRAM, RAM, CPU cores, disk, Python/CUDA/PyTorch versions on an active VM."""
        s, _ = self.resolve_or_create_session(session=session, auto_create=False)
        raw_out = self._execute_on_session(
            s, _SPECS_PROBE_CODE, label="probe_specs", timeout=30.0
        )
        specs = self._parse_specs_outputs(raw_out)
        if not specs:
            raise RuntimeError("未能解析云端硬件探针输出，请稍后重试")
        self._save_cached_specs(s.endpoint, specs)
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
    ) -> tuple[SessionState, bool]:
        """Resolve an existing active Colab runtime, or auto-provision one.

        Returns `(session_state, was_created)`.
        """
        client, _ = self._require_client()
        synced, assignments = self.sync_sessions(client)
        by_endpoint = {a.endpoint: a for a in assignments}
        local_by_endpoint = {s.endpoint: s for s in synced.values()}

        target = (session or "").strip()
        req_hw = (accelerator or "").strip().upper()
        if req_hw == "NONE":
            req_hw = "CPU"

        # 1. Explicit session name or endpoint provided
        if target:
            if target in synced:
                s = synced[target]
                self._set_active_session_name(s.name)
                return s, False
            if target in local_by_endpoint:
                s = local_by_endpoint[target]
                self._set_active_session_name(s.name)
                return s, False
            if target in by_endpoint:
                s = self._adopt_assignment(by_endpoint[target])
                self._set_active_session_name(s.name)
                return s, False
            if auto_create:
                hw_to_create = req_hw or "CPU"
                s = self.create_runtime(
                    accelerator=hw_to_create,
                    name=target,
                    high_mem=high_mem,
                    init_kernel=False,
                    client=client,
                )
                return s, True
            raise RuntimeError(
                f"未找到活跃的 Colab 服务器 '{target}'。"
                f"当前活跃实例：{[s.name for s in synced.values()] or [a.endpoint for a in assignments]}"
            )

        # 2. No explicit session specified: match active runtimes intelligently
        def _matches_hw(accel_val: str) -> bool:
            if not req_hw:
                return True
            return hardware_label(accel_val) == req_hw

        # Prefer active/most-recently-used local session if it matches requested hardware
        active_name = self._get_active_session_name()
        if active_name and active_name in synced:
            cand = synced[active_name]
            if _matches_hw(cand.accelerator):
                return cand, False

        # Otherwise check all synced local sessions matching hardware
        matching_local = [s for s in synced.values() if _matches_hw(s.accelerator)]
        if matching_local:
            chosen = matching_local[0]
            self._set_active_session_name(chosen.name)
            return chosen, False

        # Otherwise check orphan cloud assignments (created via Web/other tool) matching hardware
        matching_cloud = [a for a in assignments if _matches_hw(a.accelerator.value)]
        if matching_cloud:
            s = self._adopt_assignment(matching_cloud[0])
            self._set_active_session_name(s.name)
            return s, False

        # 3. Nothing matching is running -> auto-create if permitted!
        if auto_create:
            hw_to_create = req_hw or "CPU"
            s = self.create_runtime(
                accelerator=hw_to_create,
                name="",
                high_mem=high_mem,
                init_kernel=False,
                client=client,
            )
            return s, True

        if req_hw:
            raise RuntimeError(
                f"当前没有运行中的 {req_hw} 服务器（且 auto_create=False）。"
            )
        raise RuntimeError(
            "当前没有运行中的 Colab 服务器（且 auto_create=False）。请先新建服务器或启用自动创建。"
        )

    def _refresh_session_token_if_needed(self, s: SessionState) -> SessionState:
        needs_refresh = (
            not s.token
            or not s.url
            or not s.token_expires_at
            or (s.token_expires_at - datetime.now(timezone.utc) <= TOKEN_REFRESH_MARGIN)
        )
        if not needs_refresh:
            return s
        client, _ = self._require_client()
        assignments = client.list_assignments()
        by_endpoint = {a.endpoint: a for a in assignments}
        if s.endpoint not in by_endpoint:
            StateStore().remove(s.name)
            raise RuntimeError(
                f"Colab 服务器 {s.name} ({s.endpoint}) 已在云端释放或过期，请重新执行以自动新建。"
            )
        _apply_proxy_info(s, by_endpoint[s.endpoint].runtime_proxy_info)
        StateStore().add(s)
        return s

    def stop_runtime(self, endpoint_or_name: str) -> str:
        """Stop kernel, unassign VM, and clean up local StateStore. Returns human label."""
        target = (endpoint_or_name or "").strip()
        if not target:
            raise ValueError("请提供要停止的实例 endpoint 或会话名称")

        client, _ = self._require_client()
        store = StateStore()
        local_sessions = {}
        try:
            local_sessions = store.list()
        except Exception:
            pass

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

        if matched_session is not None:
            try:
                store.remove(matched_session.name)
            except Exception:
                pass

        try:
            settings = self._load_settings()
            cache = settings.get("runtime_specs_cache")
            if isinstance(cache, dict) and endpoint in cache:
                del cache[endpoint]
                settings["runtime_specs_cache"] = cache
                self._save_settings(settings)
        except Exception:
            pass

        time.sleep(0.4)
        return (
            f"{matched_session.name} ({endpoint})"
            if matched_session is not None
            else endpoint
        )

    def restart_kernel(self, session: str = "") -> SessionState:
        """Restart the Jupyter kernel on an active Colab VM without releasing the VM."""
        s, _ = self.resolve_or_create_session(session=session, auto_create=False)
        s = self._refresh_session_token_if_needed(s)
        store = StateStore()

        lock = _get_endpoint_lock(s.endpoint)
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

    def interrupt_kernel(self, session: str = "") -> dict[str, Any]:
        """Interrupt a running execution on the remote kernel via HTTP without acquiring the execution lock."""
        s, _ = self.resolve_or_create_session(session=session, auto_create=False)
        if not s.kernel_id:
            raise RuntimeError(f"实例 {s.name} 当前尚未启动远程内核，无需中断")
        s = self._refresh_session_token_if_needed(s)
        interrupt_url = urljoin(s.url.rstrip("/") + "/", f"api/kernels/{s.kernel_id}/interrupt")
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
            raise RuntimeError(f"内核中断请求失败 (HTTP {resp.status_code}): {resp.text[:200]}")
        return {
            "ok": True,
            "session": s.name,
            "endpoint": s.endpoint,
            "kernel_id": s.kernel_id,
            "hardware": hardware_label(s.accelerator),
        }

    def _build_env_prelude(self, env: Optional[dict[str, str]]) -> str:
        if not env:
            return ""
        lines = ["import os"]
        for k, v in env.items():
            if not ENV_KEY_REGEX.fullmatch(str(k)):
                raise ValueError(f"无效的环境变量名：{k!r}")
            lines.append(f"os.environ[{str(k)!r}] = {str(v)!r}")
        return "\n".join(lines) + "\n"

    def _extract_outputs(
        self,
        raw_outputs: list[dict[str, Any]],
        session_name: str,
        save_images_dir: str = "",
        include_image_preview: bool = False,
    ) -> dict[str, Any]:
        stdout_parts: list[str] = []
        stderr_parts: list[str] = []
        display_parts: list[str] = []
        saved_images: list[str] = []
        image_previews: list[dict[str, str]] = []
        errors: list[dict[str, Any]] = []

        img_dir: Optional[Path] = None
        img_counter = 0

        for out in raw_outputs:
            otype = out.get("output_type")
            if otype == "stream":
                text = out.get("text", "")
                if out.get("name") == "stderr":
                    stderr_parts.append(text)
                else:
                    stdout_parts.append(text)
            elif "data" in out:
                data = out["data"] or {}
                rendered = render_display_data(data)
                if rendered is not None:
                    text_str = getattr(rendered, "plain", None) or getattr(
                        rendered, "markup", None
                    )
                    if text_str is None:
                        text_str = str(rendered)
                    if text_str.strip():
                        display_parts.append(strip_ansi(text_str))

                for mime, ext in (("image/png", "png"), ("image/jpeg", "jpg")):
                    b64_img = data.get(mime)
                    if not b64_img:
                        continue
                    if isinstance(b64_img, list):
                        b64_img = "".join(b64_img)
                    if img_dir is None:
                        if save_images_dir:
                            img_dir = Path(save_images_dir)
                        else:
                            img_dir = self._get_data_dir() / "outputs" / session_name
                        img_dir.mkdir(parents=True, exist_ok=True)
                    img_counter += 1
                    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                    img_path = img_dir / f"output_{ts}_{img_counter}.{ext}"
                    try:
                        img_bytes = base64.b64decode(b64_img)
                        img_path.write_bytes(img_bytes)
                        saved_images.append(str(img_path))
                        if include_image_preview and len(image_previews) < 3:
                            image_previews.append(
                                {"mime": mime, "data": b64_img, "path": str(img_path)}
                            )
                    except Exception as exc:
                        logger.warning("Failed saving output image: %s", exc)
            elif otype == "error":
                tb = [strip_ansi(line) for line in (out.get("traceback") or [])]
                errors.append(
                    {
                        "ename": out.get("ename", "Error"),
                        "evalue": strip_ansi(str(out.get("evalue", ""))),
                        "traceback": "\n".join(tb) if tb else "",
                    }
                )

        stdout_full = strip_ansi("".join(stdout_parts))
        stderr_full = strip_ansi("".join(stderr_parts))
        display_full = "\n".join(display_parts)

        stdout_text, stdout_trunc = _truncate_text(stdout_full)
        stderr_text, stderr_trunc = _truncate_text(stderr_full)
        display_text, display_trunc = _truncate_text(display_full)

        return {
            "ok": len(errors) == 0,
            "stdout": stdout_text,
            "stderr": stderr_text,
            "display": display_text,
            "images": saved_images,
            "image_previews": image_previews,
            "errors": errors,
            "truncated": stdout_trunc or stderr_trunc or display_trunc,
        }

    def _execute_on_session(
        self,
        s: SessionState,
        code: str,
        label: str,
        timeout: Optional[float] = 180.0,
        output_hook: Optional[Callable[[dict[str, Any]], None]] = None,
    ) -> list[dict[str, Any]]:
        """Execute code on a SessionState with automatic kernel-loss self-healing."""
        store = StateStore()
        lock = _get_endpoint_lock(s.endpoint)
        with lock:
            s = self._refresh_session_token_if_needed(s)

            def _run_once(is_retry: bool) -> list[dict[str, Any]]:
                was_fresh = not bool(s.kernel_id)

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
                s.running = label
                s.last_execution = (
                    label,
                    None,
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                )
                store.add(s)
                try:
                    if was_fresh:
                        rt.execute_code(
                            "import os; os.makedirs('/content', exist_ok=True); os.chdir('/content')",
                            timeout=60.0,
                        )
                    return rt.execute_code(
                        code, output_hook=output_hook, timeout=timeout
                    )
                finally:
                    s.running = None
                    store.add(s)
                    rt.stop(shutdown_kernel=False)

            try:
                return _run_once(is_retry=False)
            except Exception as exc:
                # If an existing kernel_id died (404), check if VM is still alive and spin a fresh kernel
                if s.kernel_id and is_terminal_error(exc):
                    logger.info(
                        "Kernel %s on %s appears dead (%s); attempting fresh kernel attach",
                        s.kernel_id,
                        s.endpoint,
                        exc,
                    )
                    s.kernel_id = None
                    s.session_id = None
                    s.token_expires_at = None
                    store.add(s)
                    s = self._refresh_session_token_if_needed(s)
                    return _run_once(is_retry=True)
                raise

    def run_code(
        self,
        code: str = "",
        file_path: str = "",
        session: str = "",
        accelerator: str = "",
        high_mem: bool = False,
        auto_create: bool = True,
        auto_stop: bool = False,
        timeout: float = 180.0,
        save_images_dir: str = "",
        env: Optional[dict[str, str]] = None,
        include_image_preview: bool = False,
        output_hook: Optional[Callable[[dict[str, Any]], None]] = None,
        on_session_ready: Optional[Callable[[SessionState, bool], None]] = None,
    ) -> dict[str, Any]:
        """Run inline Python/IPython code or a local .py script directly on Colab."""
        source_code = code or ""
        label = "inline"
        if file_path:
            p = Path(file_path).expanduser()
            if not p.is_file():
                raise FileNotFoundError(f"本地脚本不存在：{file_path}")
            source_code = p.read_text(encoding="utf-8")
            label = p.name

        if not source_code.strip():
            raise ValueError("请提供要执行的 code 或 file_path")

        full_code = self._build_env_prelude(env) + source_code
        t0 = time.monotonic()
        s, was_created = self.resolve_or_create_session(
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
        )
        if on_session_ready is not None:
            try:
                on_session_ready(s, was_created)
            except Exception:
                pass

        stopped_after = False
        try:
            raw_outputs = self._execute_on_session(
                s,
                full_code,
                label=label,
                timeout=None if timeout <= 0 else float(timeout),
                output_hook=output_hook,
            )
            extracted = self._extract_outputs(
                raw_outputs,
                session_name=s.name,
                save_images_dir=save_images_dir,
                include_image_preview=include_image_preview,
            )
        finally:
            if auto_stop:
                try:
                    self.stop_runtime(s.endpoint)
                    stopped_after = True
                except Exception as exc:
                    logger.warning("auto_stop failed for %s: %s", s.endpoint, exc)

        elapsed = round(time.monotonic() - t0, 2)
        return {
            **extracted,
            "session": s.name,
            "endpoint": s.endpoint,
            "hardware": hardware_label(s.accelerator),
            "shape": shape_display_label(s.machine_shape),
            "auto_created": was_created,
            "auto_stopped": stopped_after,
            "elapsed_seconds": elapsed,
            "web_url": build_colab_web_url(s.endpoint),
        }

    def run_shell(
        self,
        command: str,
        session: str = "",
        accelerator: str = "",
        high_mem: bool = False,
        auto_create: bool = True,
        auto_stop: bool = False,
        timeout: float = 180.0,
        cwd: str = "",
    ) -> dict[str, Any]:
        """Run a bash command directly on the Colab VM without SSH or VS Code."""
        cmd = (command or "").strip()
        if not cmd:
            raise ValueError("请提供要执行的 Shell 命令")

        wrapper_code = (
            "import json as _cm_json, os as _cm_os, subprocess as _cm_sub, sys as _cm_sys\n"
            f"_cm_cwd = {cwd!r} or _cm_os.getcwd()\n"
            f"_cm_proc = _cm_sub.run(['bash', '-lc', {cmd!r}], cwd=_cm_cwd, capture_output=True, text=True)\n"
            "if _cm_proc.stdout:\n"
            "    _cm_sys.stdout.write(_cm_proc.stdout)\n"
            "if _cm_proc.stderr:\n"
            "    _cm_sys.stderr.write(_cm_proc.stderr)\n"
            "print(f'\\n__COLAB_EXIT_CODE__={_cm_proc.returncode}')\n"
        )

        res = self.run_code(
            code=wrapper_code,
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
            auto_stop=auto_stop,
            timeout=timeout,
        )

        exit_code = 0 if res["ok"] else 1
        stdout = res.get("stdout", "")
        marker = "__COLAB_EXIT_CODE__="
        if marker in stdout:
            before, _, after = stdout.rpartition(marker)
            stdout = before.rstrip("\n")
            try:
                exit_code = int(after.strip().splitlines()[0])
            except Exception:
                pass
        res["stdout"] = stdout
        res["exit_code"] = exit_code
        res["ok"] = res["ok"] and exit_code == 0
        res["command"] = cmd
        return res

    def run_notebook(
        self,
        notebook_path: str,
        session: str = "",
        accelerator: str = "",
        high_mem: bool = False,
        auto_create: bool = True,
        auto_stop: bool = False,
        in_place: bool = True,
        output_path: str = "",
        cell_indices: Optional[list[int]] = None,
        stop_on_error: bool = True,
        timeout: float = 300.0,
        save_images_dir: str = "",
    ) -> dict[str, Any]:
        """Execute a local .ipynb notebook directly on Google Colab and save outputs."""
        nb_path = Path(notebook_path).expanduser()
        if not nb_path.is_file():
            raise FileNotFoundError(f"Notebook 文件不存在：{notebook_path}")

        with nb_path.open("r", encoding="utf-8") as f:
            nb = nbformat.read(f, as_version=4)

        code_cells: list[tuple[int, Any]] = []
        for idx, cell in enumerate(nb.cells):
            if not hasattr(cell, "id") or not cell.id:
                cell.id = str(uuid.uuid4())
            if cell.cell_type == "code":
                code_cells.append((idx, cell))

        if cell_indices is not None:
            wanted = set(int(i) for i in cell_indices)
            selected = [(idx, c) for idx, c in code_cells if idx in wanted]
        else:
            selected = code_cells

        t0 = time.monotonic()
        s, was_created = self.resolve_or_create_session(
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
        )

        cell_reports: list[dict[str, Any]] = []
        overall_ok = True
        stopped_after = False
        exec_count = 0

        store = StateStore()
        lock = _get_endpoint_lock(s.endpoint)
        try:
            with lock:
                s = self._refresh_session_token_if_needed(s)
                was_fresh = not bool(s.kernel_id)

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
                    if was_fresh:
                        rt.execute_code(
                            "import os; os.makedirs('/content', exist_ok=True); os.chdir('/content')",
                            timeout=60.0,
                        )

                    for cell_idx, cell in selected:
                        src = cell.source or ""
                        if not src.strip():
                            continue
                        exec_count += 1
                        title_match = TITLE_REGEX.search(src)
                        title = title_match.group(1).strip() if title_match else ""
                        label = f"{nb_path.name}#cell[{cell_idx}]"
                        s.running = label
                        s.last_execution = (
                            label,
                            title or None,
                            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        )
                        store.add(s)

                        try:
                            raw_outputs = rt.execute_code(
                                src,
                                timeout=None if timeout <= 0 else float(timeout),
                            )
                        except Exception as exc:
                            # Self-heal if cached kernel died before first cell
                            if exec_count == 1 and s.kernel_id and is_terminal_error(exc):
                                rt.stop(shutdown_kernel=False)
                                s.kernel_id = None
                                s.session_id = None
                                s.token_expires_at = None
                                store.add(s)
                                s = self._refresh_session_token_if_needed(s)
                                rt = ColabRuntime(
                                    s.url,
                                    s.token,
                                    session_name=s.name,
                                    kernel_id=None,
                                    session_id=None,
                                    on_kernel_started=on_started,
                                    on_session_started=on_sess_started,
                                )
                                rt.execute_code(
                                    "import os; os.makedirs('/content', exist_ok=True); os.chdir('/content')",
                                    timeout=60.0,
                                )
                                raw_outputs = rt.execute_code(
                                    src,
                                    timeout=None if timeout <= 0 else float(timeout),
                                )
                            else:
                                raise

                        # Save standard nbformat outputs back into the notebook cell
                        cell.execution_count = exec_count
                        cell.outputs = []
                        for out in raw_outputs:
                            otype = out.get("output_type")
                            if otype == "stream":
                                cell.outputs.append(
                                    new_output(
                                        output_type="stream",
                                        name=out.get("name", "stdout"),
                                        text=out.get("text", ""),
                                    )
                                )
                            elif "data" in out:
                                nb_otype = (
                                    otype
                                    if otype in ("display_data", "execute_result")
                                    else "display_data"
                                )
                                kwargs: dict[str, Any] = {
                                    "output_type": nb_otype,
                                    "data": out["data"],
                                    "metadata": out.get("metadata", {}),
                                }
                                if nb_otype == "execute_result":
                                    kwargs["execution_count"] = exec_count
                                cell.outputs.append(new_output(**kwargs))
                            elif otype == "error":
                                cell.outputs.append(
                                    new_output(
                                        output_type="error",
                                        ename=out.get("ename", "Error"),
                                        evalue=out.get("evalue", ""),
                                        traceback=out.get("traceback", []),
                                    )
                                )

                        extracted = self._extract_outputs(
                            raw_outputs,
                            session_name=s.name,
                            save_images_dir=save_images_dir,
                        )
                        cell_reports.append(
                            {
                                "cell_index": cell_idx,
                                "title": title,
                                "ok": extracted["ok"],
                                "stdout": extracted["stdout"],
                                "stderr": extracted["stderr"],
                                "display": extracted["display"],
                                "images": extracted["images"],
                                "errors": extracted["errors"],
                            }
                        )
                        if not extracted["ok"]:
                            overall_ok = False
                            if stop_on_error:
                                break
                finally:
                    s.running = None
                    store.add(s)
                    rt.stop(shutdown_kernel=False)
        finally:
            if output_path:
                out_file = Path(output_path).expanduser()
            elif in_place:
                out_file = nb_path
            else:
                out_file = nb_path.with_name(f"{nb_path.stem}_output.ipynb")
            out_file.parent.mkdir(parents=True, exist_ok=True)
            with out_file.open("w", encoding="utf-8") as f:
                nbformat.write(nb, f)

            if auto_stop:
                try:
                    self.stop_runtime(s.endpoint)
                    stopped_after = True
                except Exception as exc:
                    logger.warning("auto_stop failed for %s: %s", s.endpoint, exc)

        return {
            "ok": overall_ok,
            "notebook_path": str(nb_path),
            "saved_path": str(out_file),
            "executed_cells": len(cell_reports),
            "total_code_cells": len(code_cells),
            "cells": cell_reports,
            "session": s.name,
            "endpoint": s.endpoint,
            "hardware": hardware_label(s.accelerator),
            "shape": shape_display_label(s.machine_shape),
            "auto_created": was_created,
            "auto_stopped": stopped_after,
            "elapsed_seconds": round(time.monotonic() - t0, 2),
        }

    def install_packages(
        self,
        packages: Optional[list[str]] = None,
        requirements_file: str = "",
        session: str = "",
        accelerator: str = "",
        high_mem: bool = False,
        auto_create: bool = True,
        timeout: float = 300.0,
    ) -> dict[str, Any]:
        """Install Python packages on a Colab VM (preferring uv, falling back to pip)."""
        pkgs = [str(p).strip() for p in (packages or []) if str(p).strip()]
        if not pkgs and not requirements_file:
            raise ValueError("请提供要安装的 packages 列表或 requirements_file 路径")

        s, was_created = self.resolve_or_create_session(
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
        )
        s = self._refresh_session_token_if_needed(s)

        install_args: list[str] = []
        if requirements_file:
            req_path = Path(requirements_file).expanduser()
            if not req_path.is_file():
                raise FileNotFoundError(f"依赖文件不存在：{requirements_file}")
            remote_req = f"content/{req_path.name}"
            contents = ContentsClient(s)
            contents.upload(str(req_path), remote_req)
            install_args.extend(["-r", f"/{remote_req}"])
        install_args.extend(pkgs)

        code = (
            "import shutil, subprocess, sys\n"
            f"_args = {install_args!r}\n"
            "if shutil.which('uv'):\n"
            "    cmd = ['uv', 'pip', 'install', '--system', *_args]\n"
            "else:\n"
            "    cmd = [sys.executable, '-m', 'pip', 'install', '-q', *_args]\n"
            "print('Running:', ' '.join(cmd))\n"
            "res = subprocess.run(cmd, capture_output=True, text=True)\n"
            "if res.stdout: print(res.stdout)\n"
            "if res.stderr: print(res.stderr, file=sys.stderr)\n"
            "if res.returncode != 0:\n"
            "    raise RuntimeError(f'Package install failed with exit code {res.returncode}')\n"
            "print('Packages installed successfully.')\n"
        )

        res = self.run_code(
            code=code,
            session=s.name,
            auto_create=False,
            timeout=timeout,
        )
        res["auto_created"] = was_created
        res["packages"] = install_args
        return res

    def _ensure_remote_dir(self, contents: ContentsClient, remote_dir: str) -> None:
        parts = [p for p in remote_dir.strip("/").split("/") if p]
        current = ""
        for part in parts:
            current = f"{current}/{part}" if current else part
            try:
                contents.list_dir(current)
            except FileNotFoundError:
                contents._request("PUT", current, json_data={"type": "directory"})
            except Exception:
                # Try creating anyway if list failed for another reason
                try:
                    contents._request("PUT", current, json_data={"type": "directory"})
                except Exception:
                    pass

    def list_files(self, path: str = "/content", session: str = "") -> dict[str, Any]:
        """List files or inspect a remote path on the Colab VM."""
        s, _ = self.resolve_or_create_session(session=session, auto_create=False)
        s = self._refresh_session_token_if_needed(s)
        remote_norm = normalize_remote_path(path)
        contents = ContentsClient(s)
        data = contents.list_dir(remote_norm)

        entries: list[dict[str, Any]] = []
        if data.get("type") == "directory":
            for item in sorted(
                data.get("content") or [],
                key=lambda x: (x.get("type") != "directory", x.get("name", "")),
            ):
                entries.append(
                    {
                        "name": item.get("name"),
                        "path": "/" + (item.get("path") or "").lstrip("/"),
                        "type": item.get("type"),
                        "size": item.get("size"),
                        "last_modified": item.get("last_modified"),
                    }
                )
        else:
            entries.append(
                {
                    "name": data.get("name"),
                    "path": "/" + (data.get("path") or remote_norm).lstrip("/"),
                    "type": data.get("type"),
                    "size": data.get("size"),
                    "last_modified": data.get("last_modified"),
                }
            )

        return {
            "ok": True,
            "session": s.name,
            "endpoint": s.endpoint,
            "path": "/" + remote_norm,
            "type": data.get("type"),
            "entries": entries,
        }

    def upload_file(
        self,
        local_path: str,
        remote_path: str = "",
        session: str = "",
        accelerator: str = "",
        high_mem: bool = False,
        auto_create: bool = True,
    ) -> dict[str, Any]:
        """Upload a local file OR entire local directory to the Colab VM."""
        lp = Path(local_path).expanduser()
        if not lp.exists():
            raise FileNotFoundError(f"本地路径不存在：{local_path}")

        s, was_created = self.resolve_or_create_session(
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
        )
        s = self._refresh_session_token_if_needed(s)
        contents = ContentsClient(s)

        if lp.is_file():
            target_remote = (
                normalize_remote_path(remote_path)
                if remote_path
                else f"content/{lp.name}"
            )
            parent = "/".join(target_remote.split("/")[:-1])
            if parent and parent != "content":
                self._ensure_remote_dir(contents, parent)
            contents.upload(str(lp), target_remote)
            return {
                "ok": True,
                "kind": "file",
                "local_path": str(lp),
                "remote_path": "/" + target_remote,
                "size_bytes": lp.stat().st_size,
                "session": s.name,
                "endpoint": s.endpoint,
                "auto_created": was_created,
            }

        # Directory upload: zip locally -> upload archive -> extract on VM -> remove archive
        target_dir = (
            normalize_remote_path(remote_path)
            if remote_path
            else f"content/{lp.name}"
        )
        tmp_zip_name = f".colab_upload_{uuid.uuid4().hex[:8]}.zip"
        remote_zip = f"content/{tmp_zip_name}"
        file_count = 0

        with tempfile.TemporaryDirectory() as td:
            local_zip = Path(td) / tmp_zip_name
            with zipfile.ZipFile(local_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                for root, dirs, files in os.walk(lp):
                    dirs[:] = [
                        d
                        for d in dirs
                        if d not in (".git", "__pycache__", "node_modules", ".venv")
                    ]
                    for fname in files:
                        fpath = Path(root) / fname
                        arcname = fpath.relative_to(lp).as_posix()
                        zf.write(fpath, arcname)
                        file_count += 1
            contents.upload(str(local_zip), remote_zip)

        extract_code = (
            "import os, zipfile\n"
            f"target = '/{target_dir}'\n"
            f"archive = '/{remote_zip}'\n"
            "os.makedirs(target, exist_ok=True)\n"
            "with zipfile.ZipFile(archive, 'r') as zf:\n"
            "    zf.extractall(target)\n"
            "os.remove(archive)\n"
            "print(f'Extracted to {target}')\n"
        )
        exec_res = self.run_code(
            code=extract_code,
            session=s.name,
            auto_create=False,
            timeout=180.0,
        )
        if not exec_res["ok"]:
            raise RuntimeError(f"远程解压目录失败：{exec_res.get('errors')}")

        return {
            "ok": True,
            "kind": "directory",
            "local_path": str(lp),
            "remote_path": "/" + target_dir,
            "file_count": file_count,
            "session": s.name,
            "endpoint": s.endpoint,
            "auto_created": was_created,
        }

    def upload_bytes(
        self,
        filename: str,
        content_bytes: bytes,
        remote_dir: str = "/content",
        session: str = "",
    ) -> dict[str, Any]:
        """Upload raw file bytes directly to a remote directory on an active Colab VM."""
        safe_name = Path(filename or "").name.strip()
        if not safe_name or safe_name in (".", ".."):
            raise ValueError("无效的文件名")
        if len(content_bytes) > 20 * 1024 * 1024:
            raise ValueError("浏览器直传限制 20 MB 以内；更大文件请使用「按本机路径上传」")

        s, _ = self.resolve_or_create_session(session=session, auto_create=False)
        s = self._refresh_session_token_if_needed(s)
        contents = ContentsClient(s)

        base_dir = normalize_remote_path(remote_dir or "/content").rstrip("/")
        target_remote = f"{base_dir}/{safe_name}" if base_dir else safe_name
        if base_dir and base_dir != "content":
            self._ensure_remote_dir(contents, base_dir)

        payload = {
            "name": safe_name,
            "path": target_remote,
            "type": "file",
            "format": "base64",
            "content": base64.b64encode(content_bytes).decode("ascii"),
            "chunk": 1,
        }
        contents._request("PUT", target_remote, json_data=payload)
        return {
            "ok": True,
            "kind": "file",
            "filename": safe_name,
            "remote_path": "/" + target_remote,
            "size_bytes": len(content_bytes),
            "session": s.name,
            "endpoint": s.endpoint,
        }

    def download_file(
        self,
        remote_path: str,
        local_path: str = "",
        session: str = "",
    ) -> dict[str, Any]:
        """Download a remote file or directory from the Colab VM to local disk."""
        s, _ = self.resolve_or_create_session(session=session, auto_create=False)
        s = self._refresh_session_token_if_needed(s)
        remote_norm = normalize_remote_path(remote_path)
        remote_name = Path(remote_norm).name or "download"
        if not (local_path or "").strip():
            dl_dir = Path.home() / "Downloads"
            if not dl_dir.exists():
                dl_dir = Path.home()
            lp = dl_dir / remote_name
        else:
            lp = Path(local_path).expanduser()
            if lp.exists() and lp.is_dir():
                lp = lp / remote_name
        contents = ContentsClient(s)

        meta = contents.list_dir(remote_norm)
        if meta.get("type") != "directory":
            lp.parent.mkdir(parents=True, exist_ok=True)
            contents.download(remote_norm, str(lp))
            return {
                "ok": True,
                "kind": "file",
                "remote_path": "/" + remote_norm,
                "local_path": str(lp),
                "size_bytes": lp.stat().st_size,
                "session": s.name,
                "endpoint": s.endpoint,
            }

        # Directory download: zip on VM -> download zip -> extract locally
        tmp_zip_name = f".colab_download_{uuid.uuid4().hex[:8]}.zip"
        remote_zip = f"content/{tmp_zip_name}"
        zip_code = (
            "import os, zipfile\n"
            f"src = '/{remote_norm}'\n"
            f"archive = '/{remote_zip}'\n"
            "with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as zf:\n"
            "    for root, _, files in os.walk(src):\n"
            "        for fname in files:\n"
            "            full = os.path.join(root, fname)\n"
            "            zf.write(full, os.path.relpath(full, src))\n"
            "print('Zipped')\n"
        )
        exec_res = self.run_code(
            code=zip_code, session=s.name, auto_create=False, timeout=180.0
        )
        if not exec_res["ok"]:
            raise RuntimeError(f"远程打包目录失败：{exec_res.get('errors')}")

        try:
            with tempfile.TemporaryDirectory() as td:
                local_zip = Path(td) / tmp_zip_name
                contents.download(remote_zip, str(local_zip))
                lp.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(local_zip, "r") as zf:
                    zf.extractall(lp)
        finally:
            try:
                contents.rm(remote_zip)
            except Exception:
                pass

        return {
            "ok": True,
            "kind": "directory",
            "remote_path": "/" + remote_norm,
            "local_path": str(lp),
            "session": s.name,
            "endpoint": s.endpoint,
        }

    def delete_file(self, remote_path: str, session: str = "") -> dict[str, Any]:
        """Delete a file on the Colab VM."""
        s, _ = self.resolve_or_create_session(session=session, auto_create=False)
        s = self._refresh_session_token_if_needed(s)
        remote_norm = normalize_remote_path(remote_path)
        contents = ContentsClient(s)
        contents.rm(remote_norm)
        return {
            "ok": True,
            "remote_path": "/" + remote_norm,
            "session": s.name,
            "endpoint": s.endpoint,
        }

    def get_web_url(self, session: str = "") -> dict[str, Any]:
        """Build the direct Colab Web attach URL for an active runtime."""
        s, _ = self.resolve_or_create_session(session=session, auto_create=False)
        url = build_colab_web_url(s.endpoint)
        return {
            "ok": True,
            "session": s.name,
            "endpoint": s.endpoint,
            "hardware": hardware_label(s.accelerator),
            "web_url": url,
        }

"""Shared constants, hardware catalog, path normalization, and parsing helpers for ColabEngine."""

from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import quote

from colab_cli.client import (
    Accelerator,
    ColabRequestError,
    RuntimeProxyInfo,
    Shape,
    TooManyAssignmentsError,
    Variant,
    resolve_assign_shape,
)
from colab_cli.state import SessionState
from colab_cli.utils import get_status_code

logger = logging.getLogger("colab-monitor.engine.utils")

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

# Only these accelerators offer a distinct High-RAM (shape=hm) machine shape on /tun/m/assign.
# Single-shape accelerators (G4, L4, H100, V5E1, V6E1) reject shape=hm with HTTP 400.
HIGH_MEM_SUPPORTED_ACCELERATORS = frozenset(
    {Accelerator.NONE, Accelerator.T4, Accelerator.A100}
)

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
        "vram": "96 GB (RTX PRO 6000)",
        "ram_standard": "固定高内存",
        "ram_high_mem": None,
        "supports_high_mem": False,
        "note": "新一代工作站级 GPU · 固定单一规格",
    },
    "A100": {
        "vram": "40 / 80 GB",
        "ram_standard": "~83.5 GB",
        "ram_high_mem": "~167 GB",
        "supports_high_mem": True,
        "note": "旗舰训练 GPU · 大模型微调",
    },
    "H100": {
        "vram": "80 GB",
        "ram_standard": "~167 GB",
        "ram_high_mem": None,
        "supports_high_mem": False,
        "note": "超大规模训练与推理 · 固定高内存规格",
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

SPECS_PROBE_CODE = r"""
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


def get_endpoint_lock(endpoint: str) -> threading.Lock:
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
    effective_high_mem = bool(high_mem) and accel in HIGH_MEM_SUPPORTED_ACCELERATORS
    shape = resolve_assign_shape(accel, high_mem=effective_high_mem)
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


def apply_proxy_info(s: SessionState, info: RuntimeProxyInfo) -> None:
    s.token = info.token
    s.url = info.url
    s.token_expires_at = info.expires_at()


def truncate_text(text: str, limit: int = MAX_OUTPUT_CHARS) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    head = limit // 2
    tail = limit - head
    omitted = len(text) - limit
    return (
        f"{text[:head]}\n\n... [omitted {omitted} chars] ...\n\n{text[-tail:]}",
        True,
    )


def format_assignment_error(exc: Exception, accel: Accelerator) -> str:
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


def build_env_prelude(env: Optional[dict[str, str]]) -> str:
    if not env:
        return ""
    lines = ["import os"]
    for k, v in env.items():
        if not ENV_KEY_REGEX.fullmatch(str(k)):
            raise ValueError(f"无效的环境变量名：{k!r}")
        lines.append(f"os.environ[{str(k)!r}] = {str(v)!r}")
    return "\n".join(lines) + "\n"


def parse_specs_outputs(raw_outputs: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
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
    except (json.JSONDecodeError, ValueError) as exc:
        logger.debug("Failed parsing specs JSON: %s", exc)
    return None

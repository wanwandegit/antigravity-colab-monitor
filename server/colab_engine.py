"""Standalone direct Google Colab runtime, execution, notebook, and file engine.

Composes focused domain mixins (`RuntimeManagerMixin`, `KernelExecutorMixin`,
`FileTransferMixin`) while preserving the public `ColabEngine` facade and
re-exported helpers for backward compatibility.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

from google.oauth2.credentials import Credentials

from engine_utils import (
    GPU_MAP,
    HARDWARE_CATALOG,
    MAX_OUTPUT_CHARS,
    SPECS_PROBE_CODE,
    TOKEN_REFRESH_MARGIN,
    TPU_MAP,
    build_colab_web_url,
    build_env_prelude,
    hardware_label,
    normalize_remote_path,
    parse_specs_outputs,
    resolve_hardware,
    strip_ansi,
    truncate_text,
)
from file_transfer import FileTransferMixin, MAX_DIRECT_UPLOAD_BYTES
from kernel_executor import KernelExecutorMixin
from runtime_manager import RuntimeManagerMixin

__all__ = [
    "ColabEngine",
    "GPU_MAP",
    "HARDWARE_CATALOG",
    "MAX_DIRECT_UPLOAD_BYTES",
    "MAX_OUTPUT_CHARS",
    "SPECS_PROBE_CODE",
    "TOKEN_REFRESH_MARGIN",
    "TPU_MAP",
    "build_colab_web_url",
    "build_env_prelude",
    "hardware_label",
    "normalize_remote_path",
    "parse_specs_outputs",
    "resolve_hardware",
    "strip_ansi",
    "truncate_text",
]


class ColabEngine(RuntimeManagerMixin, KernelExecutorMixin, FileTransferMixin):
    """High-level direct controller for Google Colab runtimes without VS Code."""

    def __init__(
        self,
        get_credentials: Callable[[], tuple[Optional[Credentials], Optional[str]]],
        get_data_dir: Callable[[], Path],
        load_settings: Callable[[], dict[str, Any]],
        save_settings: Callable[[dict[str, Any]], None],
        get_credentials_for_account: Optional[
            Callable[[str], tuple[Optional[Credentials], Optional[str], Optional[str]]]
        ] = None,
    ) -> None:
        self._get_credentials = get_credentials
        self._get_data_dir = get_data_dir
        self._load_settings = load_settings
        self._save_settings = save_settings
        self._get_credentials_for_account = get_credentials_for_account

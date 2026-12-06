"""Remote kernel execution: Python code, Bash shell, Jupyter Notebook, and package installation."""

from __future__ import annotations

import base64
import logging
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

import nbformat
from nbformat.v4 import new_output

from colab_cli.client import shape_display_label
from colab_cli.contents import ContentsClient
from colab_cli.runtime import ColabRuntime
from colab_cli.state import SessionState, StateStore
from colab_cli.utils import is_terminal_error, render_display_data

from engine_utils import (
    TITLE_REGEX,
    build_colab_web_url,
    build_env_prelude,
    get_endpoint_lock,
    hardware_label,
    strip_ansi,
    truncate_text,
)

logger = logging.getLogger("colab-monitor.engine.executor")


class KernelExecutorMixin:
    """Mixin implementing code, shell, notebook, and package execution on Colab kernels."""

    _get_data_dir: Callable[[], Path]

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

        stdout_text, stdout_trunc = truncate_text(stdout_full)
        stderr_text, stderr_trunc = truncate_text(stderr_full)
        display_text, display_trunc = truncate_text(display_full)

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
        account: str = "",
    ) -> list[dict[str, Any]]:
        """Execute code on a SessionState with automatic kernel-loss self-healing."""
        aid = self._resolve_account_scope(account)  # type: ignore[attr-defined]
        store = self._state_store(aid)  # type: ignore[attr-defined]
        lock = get_endpoint_lock(s.endpoint)
        with lock:
            s = self._refresh_session_token_if_needed(s, account=account)  # type: ignore[attr-defined]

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
                    s = self._refresh_session_token_if_needed(s, account=account)  # type: ignore[attr-defined]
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
        account: str = "",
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

        full_code = build_env_prelude(env) + source_code
        t0 = time.monotonic()
        s, was_created = self.resolve_or_create_session(  # type: ignore[attr-defined]
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
            account=account,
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
                account=account,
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
                    self.stop_runtime(s.endpoint, account=account)  # type: ignore[attr-defined]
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
        account: str = "",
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
            account=account,
        )

        exit_code = 0 if res["ok"] else 1
        stdout = res.get("stdout", "")
        marker = "__COLAB_EXIT_CODE__="
        if marker in stdout:
            before, _, after = stdout.rpartition(marker)
            stdout = before.rstrip("\n")
            try:
                exit_code = int(after.strip().splitlines()[0])
            except (ValueError, IndexError):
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
        account: str = "",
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
        aid = self._resolve_account_scope(account)  # type: ignore[attr-defined]
        s, was_created = self.resolve_or_create_session(  # type: ignore[attr-defined]
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
            account=account,
        )

        cell_reports: list[dict[str, Any]] = []
        overall_ok = True
        stopped_after = False
        exec_count = 0

        store = self._state_store(aid)  # type: ignore[attr-defined]
        lock = get_endpoint_lock(s.endpoint)
        try:
            with lock:
                s = self._refresh_session_token_if_needed(s, account=account)  # type: ignore[attr-defined]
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
                            if exec_count == 1 and s.kernel_id and is_terminal_error(exc):
                                rt.stop(shutdown_kernel=False)
                                s.kernel_id = None
                                s.session_id = None
                                s.token_expires_at = None
                                store.add(s)
                                s = self._refresh_session_token_if_needed(s, account=account)  # type: ignore[attr-defined]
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
                    self.stop_runtime(s.endpoint, account=account)  # type: ignore[attr-defined]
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
        account: str = "",
    ) -> dict[str, Any]:
        """Install Python packages on a Colab VM (preferring uv, falling back to pip)."""
        pkgs = [str(p).strip() for p in (packages or []) if str(p).strip()]
        if not pkgs and not requirements_file:
            raise ValueError("请提供要安装的 packages 列表或 requirements_file 路径")

        s, was_created = self.resolve_or_create_session(  # type: ignore[attr-defined]
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
            account=account,
        )
        s = self._refresh_session_token_if_needed(s, account=account)  # type: ignore[attr-defined]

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
            account=account,
        )
        res["auto_created"] = was_created
        res["packages"] = install_args
        return res

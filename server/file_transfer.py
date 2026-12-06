"""Remote Colab VM filesystem sync: list, upload files/dirs/bytes, download, and delete."""

from __future__ import annotations

import base64
import os
import tempfile
import uuid
import zipfile
from pathlib import Path
from typing import Any

from colab_cli.contents import ContentsClient

from engine_utils import normalize_remote_path

MAX_DIRECT_UPLOAD_BYTES = 20 * 1024 * 1024


class FileTransferMixin:
    """Mixin implementing Jupyter Contents REST API file/directory transfers."""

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
                try:
                    contents._request("PUT", current, json_data={"type": "directory"})
                except Exception:
                    pass

    def list_files(
        self, path: str = "/content", session: str = "", account: str = ""
    ) -> dict[str, Any]:
        """List files or inspect a remote path on the Colab VM."""
        s, _ = self.resolve_or_create_session(session=session, auto_create=False, account=account)  # type: ignore[attr-defined]
        s = self._refresh_session_token_if_needed(s, account=account)  # type: ignore[attr-defined]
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
        account: str = "",
    ) -> dict[str, Any]:
        """Upload a local file OR entire local directory to the Colab VM."""
        lp = Path(local_path).expanduser()
        if not lp.exists():
            raise FileNotFoundError(f"本地路径不存在：{local_path}")

        s, was_created = self.resolve_or_create_session(  # type: ignore[attr-defined]
            session=session,
            accelerator=accelerator,
            high_mem=high_mem,
            auto_create=auto_create,
            account=account,
        )
        s = self._refresh_session_token_if_needed(s, account=account)  # type: ignore[attr-defined]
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
        exec_res = self.run_code(  # type: ignore[attr-defined]
            code=extract_code,
            session=s.name,
            auto_create=False,
            timeout=180.0,
            account=account,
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
        account: str = "",
    ) -> dict[str, Any]:
        """Upload raw file bytes directly to a remote directory on an active Colab VM."""
        safe_name = Path(filename or "").name.strip()
        if not safe_name or safe_name in (".", ".."):
            raise ValueError("无效的文件名")
        if len(content_bytes) > MAX_DIRECT_UPLOAD_BYTES:
            raise ValueError("浏览器直传限制 20 MB 以内；更大文件请使用「按本机路径上传」")

        s, _ = self.resolve_or_create_session(session=session, auto_create=False, account=account)  # type: ignore[attr-defined]
        s = self._refresh_session_token_if_needed(s, account=account)  # type: ignore[attr-defined]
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
        account: str = "",
    ) -> dict[str, Any]:
        """Download a remote file or directory from the Colab VM to local disk."""
        s, _ = self.resolve_or_create_session(session=session, auto_create=False, account=account)  # type: ignore[attr-defined]
        s = self._refresh_session_token_if_needed(s, account=account)  # type: ignore[attr-defined]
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
        exec_res = self.run_code(  # type: ignore[attr-defined]
            code=zip_code, session=s.name, auto_create=False, timeout=180.0, account=account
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

    def delete_file(
        self, remote_path: str, session: str = "", account: str = ""
    ) -> dict[str, Any]:
        """Delete a file on the Colab VM."""
        s, _ = self.resolve_or_create_session(session=session, auto_create=False, account=account)  # type: ignore[attr-defined]
        s = self._refresh_session_token_if_needed(s, account=account)  # type: ignore[attr-defined]
        remote_norm = normalize_remote_path(remote_path)
        contents = ContentsClient(s)
        contents.rm(remote_norm)
        return {
            "ok": True,
            "remote_path": "/" + remote_norm,
            "session": s.name,
            "endpoint": s.endpoint,
        }

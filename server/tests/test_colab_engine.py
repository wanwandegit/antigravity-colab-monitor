"""Unit tests for the modular ColabEngine architecture (utils, runtime, executor, file transfer)."""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import colab_engine
import engine_utils
import file_transfer
import kernel_executor
import runtime_manager
from colab_cli.client import Accelerator, Shape, Variant
from colab_cli.state import SessionState


def _make_engine(tmp_path: Path, creds=None, cred_err: str | None = None):
    settings_box: dict = {}

    def load_settings():
        return dict(settings_box)

    def save_settings(data: dict):
        settings_box.clear()
        settings_box.update(data)

    engine = colab_engine.ColabEngine(
        get_credentials=lambda: (creds, cred_err),
        get_data_dir=lambda: tmp_path,
        load_settings=load_settings,
        save_settings=save_settings,
    )
    return engine, settings_box


def _fake_session(
    name: str = "gpu-1",
    endpoint: str = "m-s-abc123",
    accelerator: str = "T4",
    kernel_id: str | None = "kern-42",
) -> SessionState:
    return SessionState(
        name=name,
        token="proxy-tok-123",
        url="https://runtime.example.test",
        endpoint=endpoint,
        token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        variant="GPU" if accelerator != "NONE" else "DEFAULT",
        accelerator=accelerator,
        machine_shape="STANDARD",
        kernel_id=kernel_id,
    )


# ---------------------------------------------------------------------------
# 1. engine_utils tests
# ---------------------------------------------------------------------------


def test_strip_ansi_and_hardware_label():
    assert engine_utils.strip_ansi("\x1b[31merror\x1b[0m ok") == "error ok"
    assert engine_utils.strip_ansi("") == ""
    assert engine_utils.hardware_label("") == "CPU"
    assert engine_utils.hardware_label("NONE") == "CPU"
    assert engine_utils.hardware_label("t4") == "T4"


def test_resolve_hardware_variants():
    v, a, s = engine_utils.resolve_hardware("cpu")
    assert (v, a) == (Variant.DEFAULT, Accelerator.NONE)
    assert s in (None, Shape.STANDARD)

    v, a, s = engine_utils.resolve_hardware("t4", high_mem=True)
    assert (v, a, s) == (Variant.GPU, Accelerator.T4, Shape.HIGH_RAM)

    v, a, s = engine_utils.resolve_hardware("a100", high_mem=True)
    assert (v, a, s) == (Variant.GPU, Accelerator.A100, Shape.HIGH_RAM)

    # Single-shape accelerators (G4, L4, H100, V5E1, V6E1) must never send shape=hm
    for single_hw in ("g4", "l4", "h100", "v5e1", "v6e1"):
        _, _, sh = engine_utils.resolve_hardware(single_hw, high_mem=True)
        assert sh != Shape.HIGH_RAM, f"{single_hw} must not request Shape.HIGH_RAM"

    v, a, _ = engine_utils.resolve_hardware("v5e1")
    assert (v, a) == (Variant.TPU, Accelerator.V5E1)

    with pytest.raises(ValueError, match="不支持的硬件型号"):
        engine_utils.resolve_hardware("RTX9999")


def test_build_colab_web_url():
    url = engine_utils.build_colab_web_url("m-s-xyz999")
    assert url.startswith("https://colab.research.google.com/notebooks/empty.ipynb?dbu=")
    assert "%2Ftun%2Fm%2Fm-s-xyz999" in url
    assert "#datalabBackendUrl=https://colab.research.google.com/tun/m/m-s-xyz999" in url


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("", "content"),
        (".", "content"),
        ("/content", "content"),
        ("/content/", "content"),
        ("content/", "content"),
        ("train.py", "content/train.py"),
        ("./data/train.csv", "content/data/train.csv"),
        ("content/models/a.pt", "content/models/a.pt"),
        ("/content/models/a.pt", "content/models/a.pt"),
        ("/tmp/cache/", "tmp/cache"),
        (r"sub\file.txt", "content/sub/file.txt"),
    ],
)
def test_normalize_remote_path(raw: str, expected: str):
    assert engine_utils.normalize_remote_path(raw) == expected


def test_truncate_text():
    short, trunc = engine_utils.truncate_text("hello", limit=10)
    assert short == "hello"
    assert trunc is False

    long_str = "A" * 20 + "B" * 20
    out, trunc = engine_utils.truncate_text(long_str, limit=10)
    assert trunc is True
    assert out.startswith("AAAAA")
    assert out.endswith("BBBBB")
    assert "omitted 30 chars" in out


def test_build_env_prelude():
    assert engine_utils.build_env_prelude(None) == ""
    assert engine_utils.build_env_prelude({}) == ""

    prelude = engine_utils.build_env_prelude({"CUDA_VISIBLE_DEVICES": "0", "FOO_1": "bar"})
    assert "import os\n" in prelude
    assert "os.environ['CUDA_VISIBLE_DEVICES'] = '0'" in prelude
    assert "os.environ['FOO_1'] = 'bar'" in prelude

    with pytest.raises(ValueError, match="无效的环境变量名"):
        engine_utils.build_env_prelude({"BAD-KEY": "1"})


def test_parse_specs_outputs():
    valid = [
        {"output_type": "stream", "name": "stderr", "text": "__COLAB_SPECS_JSON__={\"wrong\":1}"},
        {
            "output_type": "stream",
            "name": "stdout",
            "text": 'noise\n__COLAB_SPECS_JSON__={"gpu_name":"Tesla T4","ram_total_gb":12.7}\n',
        },
    ]
    parsed = engine_utils.parse_specs_outputs(valid)
    assert parsed is not None
    assert parsed["gpu_name"] == "Tesla T4"
    assert parsed["ram_total_gb"] == 12.7
    assert "probed_at" in parsed

    assert engine_utils.parse_specs_outputs([{"output_type": "stream", "name": "stdout", "text": "no marker"}]) is None
    assert (
        engine_utils.parse_specs_outputs(
            [{"output_type": "stream", "name": "stdout", "text": "__COLAB_SPECS_JSON__={bad json"}]
        )
        is None
    )


def test_get_endpoint_lock_identity():
    l1 = engine_utils.get_endpoint_lock("ep-a")
    l2 = engine_utils.get_endpoint_lock("ep-a")
    l3 = engine_utils.get_endpoint_lock("ep-b")
    assert l1 is l2
    assert l1 is not l3


# ---------------------------------------------------------------------------
# 2. runtime_manager tests
# ---------------------------------------------------------------------------


def test_require_client_raises_when_unauthenticated(tmp_path: Path):
    engine, _ = _make_engine(tmp_path, creds=None, cred_err="请先登录")
    with pytest.raises(RuntimeError, match="请先登录"):
        engine._require_client()


def test_specs_cache_save_get_and_prune(tmp_path: Path):
    engine, _ = _make_engine(tmp_path)
    assert engine.get_cached_specs("ep-1") is None

    engine._save_cached_specs("ep-1", {"gpu_name": "T4"})
    engine._save_cached_specs("ep-2", {"gpu_name": "L4"})
    assert engine.get_cached_specs("ep-1") == {"gpu_name": "T4"}

    engine.prune_specs_cache({"ep-2"})
    assert engine.get_cached_specs("ep-1") is None
    assert engine.get_cached_specs("ep-2") == {"gpu_name": "L4"}


def test_interrupt_kernel_success_and_errors(tmp_path: Path, monkeypatch):
    engine, _ = _make_engine(tmp_path)
    sess = _fake_session(kernel_id="kern-99")
    monkeypatch.setattr(engine, "resolve_or_create_session", lambda **kw: (sess, False))
    monkeypatch.setattr(engine, "_refresh_session_token_if_needed", lambda s, **kw: s)

    called: dict = {}

    def fake_post(url, params=None, headers=None, timeout=None):
        called["url"] = url
        called["params"] = params
        called["headers"] = headers
        return SimpleNamespace(ok=True, status_code=204, text="")

    monkeypatch.setattr(runtime_manager.requests, "post", fake_post)
    res = engine.interrupt_kernel(session="gpu-1")
    assert res["ok"] is True
    assert res["kernel_id"] == "kern-99"
    assert called["url"] == "https://runtime.example.test/api/kernels/kern-99/interrupt"
    assert called["headers"]["X-Colab-Runtime-Proxy-Token"] == "proxy-tok-123"

    # Non-200 error
    monkeypatch.setattr(
        runtime_manager.requests,
        "post",
        lambda *a, **kw: SimpleNamespace(ok=False, status_code=503, text="unavailable"),
    )
    with pytest.raises(RuntimeError, match="HTTP 503"):
        engine.interrupt_kernel(session="gpu-1")

    # Missing kernel_id
    sess_no_k = _fake_session(kernel_id=None)
    monkeypatch.setattr(engine, "resolve_or_create_session", lambda **kw: (sess_no_k, False))
    with pytest.raises(RuntimeError, match="尚未启动远程内核"):
        engine.interrupt_kernel(session="gpu-1")


def test_get_web_url_and_stop_validation(tmp_path: Path, monkeypatch):
    engine, _ = _make_engine(tmp_path)
    sess = _fake_session(endpoint="m-s-demo123", accelerator="A100")
    monkeypatch.setattr(engine, "resolve_or_create_session", lambda **kw: (sess, False))

    res = engine.get_web_url()
    assert res["ok"] is True
    assert res["hardware"] == "A100"
    assert "m-s-demo123" in res["web_url"]

    with pytest.raises(ValueError, match="endpoint"):
        engine.stop_runtime("   ")


# ---------------------------------------------------------------------------
# 3. kernel_executor tests
# ---------------------------------------------------------------------------


def test_extract_outputs_streams_errors_and_images(tmp_path: Path):
    engine, _ = _make_engine(tmp_path)
    png_bytes = b"\x89PNG\r\n\x1a\nfake-png-content"
    b64_png = base64.b64encode(png_bytes).decode("ascii")

    raw_outputs = [
        {"output_type": "stream", "name": "stdout", "text": "\x1b[32mhello\x1b[0m\n"},
        {"output_type": "stream", "name": "stderr", "text": "warn\n"},
        {
            "output_type": "display_data",
            "data": {"text/plain": "chart", "image/png": b64_png},
        },
        {
            "output_type": "error",
            "ename": "ValueError",
            "evalue": "\x1b[31mbad val\x1b[0m",
            "traceback": ["line 1", "\x1b[31mValueError: bad val\x1b[0m"],
        },
    ]

    img_dir = tmp_path / "imgs"
    res = engine._extract_outputs(
        raw_outputs,
        session_name="gpu-1",
        save_images_dir=str(img_dir),
        include_image_preview=True,
    )
    assert res["ok"] is False
    assert res["stdout"] == "hello\n"
    assert res["stderr"] == "warn\n"
    assert len(res["images"]) == 1
    assert Path(res["images"][0]).read_bytes() == png_bytes
    assert len(res["image_previews"]) == 1
    assert res["image_previews"][0]["mime"] == "image/png"
    assert res["errors"][0]["ename"] == "ValueError"
    assert res["errors"][0]["evalue"] == "bad val"


def test_run_code_validation_and_auto_stop_on_failure(tmp_path: Path, monkeypatch):
    engine, _ = _make_engine(tmp_path)

    with pytest.raises(ValueError, match="code 或 file_path"):
        engine.run_code(code="   ")

    with pytest.raises(FileNotFoundError, match="本地脚本不存在"):
        engine.run_code(file_path=str(tmp_path / "missing.py"))

    sess = _fake_session(endpoint="m-s-stopme")
    stopped: list[str] = []
    monkeypatch.setattr(engine, "resolve_or_create_session", lambda **kw: (sess, True))
    monkeypatch.setattr(engine, "stop_runtime", lambda ep, **kw: stopped.append(ep))

    def boom(*a, **kw):
        raise RuntimeError("kernel exploded")

    monkeypatch.setattr(engine, "_execute_on_session", boom)

    with pytest.raises(RuntimeError, match="kernel exploded"):
        engine.run_code(code="1/0", auto_stop=True)
    assert stopped == ["m-s-stopme"]


def test_run_shell_parses_exit_code(tmp_path: Path, monkeypatch):
    engine, _ = _make_engine(tmp_path)

    with pytest.raises(ValueError, match="Shell 命令"):
        engine.run_shell("   ")

    monkeypatch.setattr(
        engine,
        "run_code",
        lambda **kw: {
            "ok": True,
            "stdout": "line1\nline2\n__COLAB_EXIT_CODE__=0\n",
            "stderr": "",
            "display": "",
            "images": [],
            "errors": [],
        },
    )
    ok_res = engine.run_shell("echo hi")
    assert ok_res["ok"] is True
    assert ok_res["exit_code"] == 0
    assert ok_res["stdout"] == "line1\nline2"

    monkeypatch.setattr(
        engine,
        "run_code",
        lambda **kw: {
            "ok": True,
            "stdout": "oops\n__COLAB_EXIT_CODE__=2\n",
            "stderr": "err",
            "display": "",
            "images": [],
            "errors": [],
        },
    )
    fail_res = engine.run_shell("false")
    assert fail_res["ok"] is False
    assert fail_res["exit_code"] == 2
    assert fail_res["stdout"] == "oops"


def test_install_packages_validation(tmp_path: Path, monkeypatch):
    engine, _ = _make_engine(tmp_path)
    with pytest.raises(ValueError, match="packages"):
        engine.install_packages()

    sess = _fake_session()
    monkeypatch.setattr(engine, "resolve_or_create_session", lambda **kw: (sess, False))
    monkeypatch.setattr(engine, "_refresh_session_token_if_needed", lambda s, **kw: s)
    with pytest.raises(FileNotFoundError, match="依赖文件不存在"):
        engine.install_packages(requirements_file=str(tmp_path / "nope.txt"))


# ---------------------------------------------------------------------------
# 4. file_transfer tests
# ---------------------------------------------------------------------------


def test_list_files_sorts_directories_first(tmp_path: Path, monkeypatch):
    engine, _ = _make_engine(tmp_path)
    sess = _fake_session()
    monkeypatch.setattr(engine, "resolve_or_create_session", lambda **kw: (sess, False))
    monkeypatch.setattr(engine, "_refresh_session_token_if_needed", lambda s, **kw: s)

    fake_contents = MagicMock()
    fake_contents.list_dir.return_value = {
        "type": "directory",
        "content": [
            {"name": "z.py", "path": "content/z.py", "type": "file", "size": 10},
            {"name": "data", "path": "content/data", "type": "directory", "size": None},
            {"name": "a.py", "path": "content/a.py", "type": "file", "size": 20},
        ],
    }
    monkeypatch.setattr(file_transfer, "ContentsClient", lambda s: fake_contents)

    res = engine.list_files("/content")
    assert res["ok"] is True
    assert [e["name"] for e in res["entries"]] == ["data", "a.py", "z.py"]
    assert res["entries"][0]["path"] == "/content/data"


def test_upload_bytes_validation_and_put(tmp_path: Path, monkeypatch):
    engine, _ = _make_engine(tmp_path)
    sess = _fake_session()
    monkeypatch.setattr(engine, "resolve_or_create_session", lambda **kw: (sess, False))
    monkeypatch.setattr(engine, "_refresh_session_token_if_needed", lambda s, **kw: s)

    with pytest.raises(ValueError, match="无效的文件名"):
        engine.upload_bytes("..", b"abc")

    with pytest.raises(ValueError, match="20 MB"):
        engine.upload_bytes("huge.bin", b"x" * (file_transfer.MAX_DIRECT_UPLOAD_BYTES + 1))

    fake_contents = MagicMock()
    monkeypatch.setattr(file_transfer, "ContentsClient", lambda s: fake_contents)

    res = engine.upload_bytes("notes.txt", b"hello colab", remote_dir="/content")
    assert res["ok"] is True
    assert res["remote_path"] == "/content/notes.txt"
    assert res["size_bytes"] == 11
    fake_contents._request.assert_called_once()
    method, target = fake_contents._request.call_args.args
    payload = fake_contents._request.call_args.kwargs["json_data"]
    assert method == "PUT"
    assert target == "content/notes.txt"
    assert base64.b64decode(payload["content"]) == b"hello colab"


def test_download_file_and_delete_file(tmp_path: Path, monkeypatch):
    engine, _ = _make_engine(tmp_path)
    sess = _fake_session()
    monkeypatch.setattr(engine, "resolve_or_create_session", lambda **kw: (sess, False))
    monkeypatch.setattr(engine, "_refresh_session_token_if_needed", lambda s, **kw: s)

    fake_contents = MagicMock()
    fake_contents.list_dir.return_value = {"type": "file", "name": "model.pt"}

    def fake_download(remote_norm, local_dest):
        Path(local_dest).write_bytes(b"weights123")

    fake_contents.download.side_effect = fake_download
    monkeypatch.setattr(file_transfer, "ContentsClient", lambda s: fake_contents)

    target_dir = tmp_path / "dl"
    target_dir.mkdir()
    res = engine.download_file("/content/model.pt", local_path=str(target_dir))
    assert res["ok"] is True
    assert res["kind"] == "file"
    assert Path(res["local_path"]) == target_dir / "model.pt"
    assert res["size_bytes"] == 10

    del_res = engine.delete_file("/content/model.pt")
    assert del_res["ok"] is True
    fake_contents.rm.assert_called_once_with("content/model.pt")


# ---------------------------------------------------------------------------
# 5. Facade & backward-compatibility surface check
# ---------------------------------------------------------------------------


def test_colab_engine_facade_composition_and_exports():
    assert issubclass(colab_engine.ColabEngine, runtime_manager.RuntimeManagerMixin)
    assert issubclass(colab_engine.ColabEngine, kernel_executor.KernelExecutorMixin)
    assert issubclass(colab_engine.ColabEngine, file_transfer.FileTransferMixin)

    expected_methods = [
        "sync_sessions",
        "create_runtime",
        "probe_runtime_specs",
        "resolve_or_create_session",
        "stop_runtime",
        "restart_kernel",
        "interrupt_kernel",
        "get_web_url",
        "run_code",
        "run_shell",
        "run_notebook",
        "install_packages",
        "list_files",
        "upload_file",
        "upload_bytes",
        "download_file",
        "delete_file",
    ]
    for name in expected_methods:
        assert callable(getattr(colab_engine.ColabEngine, name)), f"Missing method: {name}"

    assert colab_engine.HARDWARE_CATALOG is engine_utils.HARDWARE_CATALOG
    assert colab_engine.build_colab_web_url is engine_utils.build_colab_web_url
    assert colab_engine.normalize_remote_path is engine_utils.normalize_remote_path
    assert colab_engine.MAX_DIRECT_UPLOAD_BYTES == file_transfer.MAX_DIRECT_UPLOAD_BYTES

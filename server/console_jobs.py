"""Background streaming execution job manager for the Colab Monitor Console UI."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from colab_engine import ColabEngine, hardware_label, strip_ansi

logger = logging.getLogger("colab-monitor.jobs")

MAX_STREAM_CHARS = 32000
MAX_RETAINED_JOBS = 20
JOB_TTL_SECONDS = 900.0


def _append_capped(buf: str, chunk: str, limit: int = MAX_STREAM_CHARS) -> str:
    if not chunk:
        return buf
    combined = buf + chunk
    if len(combined) > limit:
        return "…(早期输出已截断)…\n" + combined[-(limit - 32) :]
    return combined


@dataclass
class ConsoleJob:
    job_id: str
    code: str
    started_at: float
    account: str = ""
    status: str = "starting"  # starting | running | done | error | interrupted
    session: str = ""
    endpoint: str = ""
    hardware: str = "CPU"
    shape: str = "Standard"
    auto_created: bool = False
    stdout: str = ""
    stderr: str = ""
    display: str = ""
    errors: list[dict[str, Any]] = field(default_factory=list)
    image_previews: list[dict[str, str]] = field(default_factory=list)
    images: list[str] = field(default_factory=list)
    error_message: Optional[str] = None
    interrupt_requested: bool = False
    finished_at: Optional[float] = None
    final_result: Optional[dict[str, Any]] = None


class ConsoleJobManager:
    """Runs console executions asynchronously while exposing incremental live output and interrupt."""

    def __init__(
        self,
        engine: ColabEngine,
        on_finished: Optional[Callable[[ConsoleJob], None]] = None,
    ) -> None:
        self._engine = engine
        self._on_finished = on_finished
        self._lock = threading.Lock()
        self._jobs: dict[str, ConsoleJob] = {}

    def _prune_locked(self, now: float) -> None:
        expired = [
            jid
            for jid, job in self._jobs.items()
            if job.finished_at is not None and (now - job.finished_at) > JOB_TTL_SECONDS
        ]
        for jid in expired:
            self._jobs.pop(jid, None)
        if len(self._jobs) > MAX_RETAINED_JOBS:
            finished_sorted = sorted(
                (j for j in self._jobs.values() if j.finished_at is not None),
                key=lambda j: j.finished_at or 0.0,
            )
            while len(self._jobs) > MAX_RETAINED_JOBS and finished_sorted:
                oldest = finished_sorted.pop(0)
                self._jobs.pop(oldest.job_id, None)

    def start_job(
        self,
        code: str,
        session: str = "",
        accelerator: str = "",
        high_mem: bool = False,
        auto_create: bool = True,
        timeout: float = 300.0,
        account: str = "",
    ) -> dict[str, Any]:
        cleaned = (code or "").strip()
        if not cleaned:
            raise ValueError("请先输入 Python 代码或 !shell 命令")

        now = time.monotonic()
        job = ConsoleJob(
            job_id=uuid.uuid4().hex[:12],
            code=cleaned,
            started_at=now,
            account=account,
            session=session,
            hardware=(accelerator or "CPU").upper(),
        )
        with self._lock:
            self._prune_locked(now)
            self._jobs[job.job_id] = job

        def _on_session_ready(s: Any, was_created: bool) -> None:
            with self._lock:
                job.status = "running"
                job.session = s.name
                job.endpoint = s.endpoint
                job.hardware = hardware_label(s.accelerator)
                job.auto_created = was_created

        def _on_output(out: dict[str, Any]) -> None:
            otype = out.get("output_type")
            with self._lock:
                if job.status == "starting":
                    job.status = "running"
                if otype == "stream":
                    text = strip_ansi(str(out.get("text") or ""))
                    if out.get("name") == "stderr":
                        job.stderr = _append_capped(job.stderr, text)
                    else:
                        job.stdout = _append_capped(job.stdout, text)
                elif "data" in out:
                    data = out.get("data") or {}
                    plain = data.get("text/plain")
                    if isinstance(plain, list):
                        plain = "".join(plain)
                    if plain:
                        job.display = _append_capped(
                            job.display, strip_ansi(str(plain)) + "\n"
                        )
                elif otype == "error":
                    tb = [strip_ansi(line) for line in (out.get("traceback") or [])]
                    job.errors.append(
                        {
                            "ename": out.get("ename", "Error"),
                            "evalue": strip_ansi(str(out.get("evalue", ""))),
                            "traceback": "\n".join(tb) if tb else "",
                        }
                    )

        def _worker() -> None:
            try:
                res = self._engine.run_code(
                    code=cleaned,
                    session=session,
                    accelerator=accelerator,
                    high_mem=high_mem,
                    auto_create=auto_create,
                    auto_stop=False,
                    timeout=timeout,
                    include_image_preview=True,
                    output_hook=_on_output,
                    on_session_ready=_on_session_ready,
                    account=account,
                )
                with self._lock:
                    job.session = res.get("session") or job.session
                    job.endpoint = res.get("endpoint") or job.endpoint
                    job.hardware = res.get("hardware") or job.hardware
                    job.shape = res.get("shape") or job.shape
                    job.auto_created = bool(res.get("auto_created", job.auto_created))
                    job.stdout = res.get("stdout", job.stdout)
                    job.stderr = res.get("stderr", job.stderr)
                    job.display = res.get("display", job.display)
                    job.errors = res.get("errors") or []
                    job.images = res.get("images") or []
                    job.image_previews = res.get("image_previews") or []
                    job.final_result = res
                    job.finished_at = time.monotonic()
                    if job.interrupt_requested and not res.get("ok"):
                        job.status = "interrupted"
                    else:
                        job.status = "done" if res.get("ok") else "error"
            except Exception as exc:
                logger.warning("Console job %s failed: %s", job.job_id, exc)
                with self._lock:
                    job.error_message = str(exc)
                    job.finished_at = time.monotonic()
                    job.status = "interrupted" if job.interrupt_requested else "error"
            finally:
                if self._on_finished is not None:
                    try:
                        self._on_finished(job)
                    except Exception as exc:
                        logger.debug("on_finished hook failed: %s", exc)

        threading.Thread(target=_worker, daemon=True).start()
        return self.get_job_view(job.job_id)

    def get_job_view(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise KeyError(f"未找到执行任务：{job_id}")
            end_ts = job.finished_at if job.finished_at is not None else time.monotonic()
            elapsed = round(max(0.0, end_ts - job.started_at), 2)
            finished = job.finished_at is not None
            execution = job.final_result or {
                "ok": job.status == "done",
                "session": job.session,
                "endpoint": job.endpoint,
                "hardware": job.hardware,
                "shape": job.shape,
                "auto_created": job.auto_created,
                "elapsed_seconds": elapsed,
                "stdout": job.stdout,
                "stderr": job.stderr,
                "display": job.display,
                "images": list(job.images),
                "image_previews": list(job.image_previews),
                "errors": list(job.errors),
            }
            return {
                "ok": job.error_message is None and job.status not in ("error",),
                "job_id": job.job_id,
                "status": job.status,
                "finished": finished,
                "interrupt_requested": job.interrupt_requested,
                "elapsed_seconds": elapsed,
                "error": job.error_message,
                "execution": execution,
            }

    def interrupt_job(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise KeyError(f"未找到执行任务：{job_id}")
            if job.finished_at is not None:
                return {
                    "ok": True,
                    "job_id": job.job_id,
                    "status": job.status,
                    "already_finished": True,
                }
            job.interrupt_requested = True
            target = job.endpoint or job.session
            job_account = job.account

        if not target:
            raise RuntimeError("实例仍在初始化中，请稍候片刻再中断")
        res = self._engine.interrupt_kernel(session=target, account=job_account)
        return {
            **res,
            "job_id": job_id,
            "interrupt_requested": True,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

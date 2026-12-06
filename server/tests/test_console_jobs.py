import threading
import time
from types import SimpleNamespace

from console_jobs import ConsoleJobManager


class _FakeEngine:
    def __init__(self) -> None:
        self.interrupt_event = threading.Event()
        self.interrupted_session = None

    def run_code(
        self,
        code,
        session="",
        accelerator="",
        high_mem=False,
        auto_create=True,
        auto_stop=False,
        timeout=300.0,
        include_image_preview=True,
        output_hook=None,
        on_session_ready=None,
        account="",
    ):
        sess = SimpleNamespace(
            name=session or "demo_l4",
            endpoint="m-s-demo",
            accelerator="L4",
        )
        if on_session_ready:
            on_session_ready(sess, False)
        if output_hook:
            output_hook({"output_type": "stream", "name": "stdout", "text": "step 1\n"})
        if code == "SLOW_INTERRUPT":
            self.interrupt_event.wait(timeout=2.0)
            if self.interrupt_event.is_set():
                return {
                    "ok": False,
                    "session": sess.name,
                    "endpoint": sess.endpoint,
                    "hardware": "L4",
                    "shape": "High-RAM",
                    "auto_created": False,
                    "elapsed_seconds": 0.2,
                    "stdout": "step 1\n",
                    "stderr": "",
                    "display": "",
                    "images": [],
                    "image_previews": [],
                    "errors": [
                        {
                            "ename": "KeyboardInterrupt",
                            "evalue": "",
                            "traceback": "KeyboardInterrupt",
                        }
                    ],
                }
        if output_hook:
            output_hook({"output_type": "stream", "name": "stdout", "text": "step 2\n"})
        return {
            "ok": True,
            "session": sess.name,
            "endpoint": sess.endpoint,
            "hardware": "L4",
            "shape": "High-RAM",
            "auto_created": False,
            "elapsed_seconds": 0.1,
            "stdout": "step 1\nstep 2\n",
            "stderr": "",
            "display": "",
            "images": [],
            "image_previews": [],
            "errors": [],
        }

    def interrupt_kernel(self, session="", account=""):
        self.interrupted_session = session
        self.interrupt_event.set()
        return {"ok": True, "session": session, "endpoint": "m-s-demo"}


def test_streaming_job_completes_and_triggers_on_finished():
    finished_jobs = []
    mgr = ConsoleJobManager(_FakeEngine(), on_finished=finished_jobs.append)
    started = mgr.start_job("print('hi')", session="demo_l4")
    job_id = started["job_id"]

    for _ in range(50):
        view = mgr.get_job_view(job_id)
        if view["finished"]:
            break
        time.sleep(0.02)

    assert view["finished"] is True
    assert view["status"] == "done"
    assert "step 1" in view["execution"]["stdout"]
    assert "step 2" in view["execution"]["stdout"]
    assert len(finished_jobs) == 1


def test_streaming_job_can_be_interrupted_live():
    engine = _FakeEngine()
    mgr = ConsoleJobManager(engine)
    started = mgr.start_job("SLOW_INTERRUPT", session="demo_l4")
    job_id = started["job_id"]

    # Wait until session is ready and streaming has started
    for _ in range(50):
        view = mgr.get_job_view(job_id)
        if view["status"] == "running":
            break
        time.sleep(0.01)

    res = mgr.interrupt_job(job_id)
    assert res["ok"] is True
    assert engine.interrupted_session == "m-s-demo"

    for _ in range(50):
        view = mgr.get_job_view(job_id)
        if view["finished"]:
            break
        time.sleep(0.02)

    assert view["finished"] is True
    assert view["status"] == "interrupted"
    assert view["interrupt_requested"] is True

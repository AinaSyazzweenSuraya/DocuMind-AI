"""Persistent OCR worker (D-OCR-WORKER): real subprocess with a trivial fake OCR; no PaddleOCR needed."""

import os
import threading
import time

import pytest

from app.services.ocr_timeout import OcrTimeoutError, OcrWorkerError
from app.services.ocr_worker import PersistentOcrWorker


def make_fake():  # runs once inside the worker
    def ocr(request):
        if request.startswith("sleep:"):
            time.sleep(float(request[6:]))
        elif request == "crash":
            os._exit(3)
        elif request == "raise":
            raise ValueError("bad page")
        return (os.getpid(), request)

    return ocr


def make_failing():
    raise RuntimeError("model load failed")


def make_slow_start():
    time.sleep(30)


@pytest.fixture
def worker():
    w = PersistentOcrWorker(make_fake, startup_timeout_s=60)
    yield w
    w.shutdown()


def test_engine_initialised_once_across_pages_and_documents(worker):
    pids = {worker.run(f"doc{d}-page{p}", 30)[0] for d in range(2) for p in range(3)}
    diag = worker.diagnostics()
    assert len(pids) == 1 and diag["pid"] in pids
    assert diag["init_count"] == 1 and diag["pages_served"] == 6


def test_page_timeout_kills_worker_and_next_call_respawns(worker):
    first_pid = worker.run("a", 30)[0]
    start = time.monotonic()
    with pytest.raises(OcrTimeoutError):
        worker.run("sleep:30", 1.0)
    assert time.monotonic() - start < 15
    assert worker.diagnostics()["pid"] is None
    pid, req = worker.run("b", 30)
    assert req == "b" and pid != first_pid
    assert worker.diagnostics()["init_count"] == 2


def test_worker_crash_is_a_worker_error_then_recovers(worker):
    first_pid = worker.run("a", 30)[0]
    with pytest.raises(OcrWorkerError, match="exited"):
        worker.run("crash", 30)
    pid, _ = worker.run("b", 30)
    assert pid != first_pid and worker.diagnostics()["init_count"] == 2


def test_engine_exception_propagates_and_keeps_worker(worker):
    first_pid = worker.run("a", 30)[0]
    with pytest.raises(ValueError, match="bad page"):
        worker.run("raise", 30)
    assert worker.run("b", 30)[0] == first_pid


def test_startup_failure_does_not_hang():
    w = PersistentOcrWorker(make_failing, startup_timeout_s=60)
    start = time.monotonic()
    with pytest.raises(OcrWorkerError, match="model load failed"):
        w.run("a", 30)
    assert time.monotonic() - start < 30
    assert w.diagnostics()["pid"] is None and w.diagnostics()["init_count"] == 0


def test_startup_timeout_does_not_hang():
    w = PersistentOcrWorker(make_slow_start, startup_timeout_s=1.0)
    start = time.monotonic()
    with pytest.raises(OcrWorkerError, match="did not start"):
        w.run("a", 30)
    assert time.monotonic() - start < 20
    assert w.diagnostics()["pid"] is None


def test_concurrent_calls_are_serialized_and_return_own_results(worker):
    results, errors = {}, []

    def call(i):
        try:
            results[i] = worker.run(f"sleep:0.2" if i % 2 else f"req{i}", 30)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=call, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not errors
    assert {r[1] for r in results.values()} == {f"req{i}" if i % 2 == 0 else "sleep:0.2" for i in range(6)}
    assert results[0][1] == "req0" and results[2][1] == "req2" and results[4][1] == "req4"
    assert len({r[0] for r in results.values()}) == 1
    assert worker.diagnostics()["pages_served"] == 6 and worker.diagnostics()["init_count"] == 1


def test_shutdown_terminates_worker(worker):
    worker.run("a", 30)
    pid = worker.diagnostics()["pid"]
    proc = worker._proc
    worker.shutdown()
    assert not proc.is_alive()
    assert worker.diagnostics()["pid"] is None and pid is not None
    worker.shutdown()  # idempotent


def test_ensure_started_loads_model_before_first_request(worker):
    worker.ensure_started()
    started = worker.diagnostics()
    assert started["init_count"] == 1 and started["pages_served"] == 0
    assert worker.run("a", 30)[0] == started["pid"]
    worker.ensure_started()  # already running: no respawn
    assert worker.diagnostics()["init_count"] == 1


def make_start_1s():
    time.sleep(1.0)
    return lambda request: request


def test_slow_startup_calls_heartbeat_repeatedly():
    w = PersistentOcrWorker(make_start_1s, startup_timeout_s=60)
    beats = []
    try:
        w.ensure_started(heartbeat=lambda: beats.append(time.monotonic()), interval_s=0.1)
        assert len(beats) >= 3  # spawn + 1 s model load, sliced every 0.1 s
        assert w.diagnostics()["init_count"] == 1
    finally:
        w.shutdown()


def test_startup_wait_is_capped_by_remaining_budget():
    w = PersistentOcrWorker(make_slow_start, startup_timeout_s=60)
    start = time.monotonic()
    with pytest.raises(OcrWorkerError, match="remaining job budget"):
        w.ensure_started(max_wait_s=1.0)
    assert time.monotonic() - start < 20
    assert w.diagnostics()["pid"] is None
    with pytest.raises(OcrWorkerError, match="exceed the remaining job budget"):
        w.ensure_started(max_wait_s=0)
    assert w.diagnostics()["spawn_count"] == 1  # nothing spawned for a spent budget

"""OCR timeout runner (task 14.1, OI-46).

Two modes:
- thread (soft): ``fn`` runs in a daemon thread. At the timeout the caller gets
  ``OcrTimeoutError`` but the native call cannot be interrupted, so the thread
  keeps running until it returns (the caller keeps the engine lock until then).
- process (``OCR_ISOLATE_PROCESS=true``): ``fn`` runs in a spawned subprocess that
  is terminated at the timeout. ``fn`` and its result must be picklable and ``fn``
  must be importable at module level (Windows spawn).

Exceptions raised by ``fn`` propagate with their original type. In process mode an
exception that cannot be pickled is re-raised as ``OcrWorkerError``.
"""

from __future__ import annotations

import multiprocessing
import threading
from typing import Callable, TypeVar

T = TypeVar("T")

_KILL_GRACE_S = 5.0


class OcrTimeoutError(Exception):
    """The OCR call did not finish within the timeout."""

    def __init__(self, timeout_s: float, isolated: bool) -> None:
        self.timeout_s = timeout_s
        self.isolated = isolated
        super().__init__(f"OCR call exceeded {timeout_s} s")


class OcrWorkerError(Exception):
    """The isolated worker died or returned an unusable outcome."""


def _thread_run(fn: Callable[[], T], timeout_s: float) -> T:
    box: dict = {}

    def target() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001 - re-raised in the caller
            box["error"] = exc

    thread = threading.Thread(target=target, name="ocr-call", daemon=True)
    thread.start()
    thread.join(timeout_s)
    if thread.is_alive():
        raise OcrTimeoutError(timeout_s, isolated=False)
    if "error" in box:
        raise box["error"]
    return box["value"]


def _worker(conn, fn) -> None:  # module level so spawn can import it
    try:
        try:
            outcome = ("ok", fn())
        except BaseException as exc:  # noqa: BLE001
            outcome = ("error", exc)
        try:
            conn.send(outcome)
        except Exception as exc:  # unpicklable result or exception
            conn.send(("unpicklable", f"{type(exc).__name__}: {exc}"))
    finally:
        conn.close()


def _process_run(fn: Callable[[], T], timeout_s: float) -> T:
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_worker, args=(child, fn), name="ocr-worker", daemon=True)
    proc.start()
    child.close()
    try:
        if not parent.poll(timeout_s):
            if proc.is_alive():
                raise OcrTimeoutError(timeout_s, isolated=True)
            raise OcrWorkerError(f"OCR worker exited with code {proc.exitcode} without a result")
        try:
            kind, payload = parent.recv()
        except (EOFError, OSError) as exc:
            raise OcrWorkerError(f"OCR worker exited with code {proc.exitcode} without a result") from exc
    finally:
        parent.close()
        if proc.is_alive():
            proc.terminate()
        proc.join(_KILL_GRACE_S)
        if proc.is_alive():
            proc.kill()
            proc.join(_KILL_GRACE_S)

    if kind == "ok":
        return payload
    if kind == "error":
        raise payload
    raise OcrWorkerError(f"OCR worker failed with an unpicklable error: {payload}")


def run_with_timeout(
    fn: Callable[[], T],
    timeout_s: float,
    isolate_process: bool | None = None,
) -> T:
    """Run ``fn()`` and return its result, or raise ``OcrTimeoutError`` at ``timeout_s``.

    ``isolate_process`` defaults to the ``OCR_ISOLATE_PROCESS`` setting.
    """
    if isolate_process is None:
        from app.config import get_settings

        isolate_process = get_settings().OCR_ISOLATE_PROCESS
    if isolate_process:
        return _process_run(fn, timeout_s)
    return _thread_run(fn, timeout_s)

"""Persistent OCR worker process (decision D-OCR-WORKER).

One spawned subprocess is started lazily and reused for every page. ``init_fn`` runs once inside the
worker (it builds the OCR engine, ~20 s for PaddleOCR) and returns ``ocr(path) -> picklable result``.
Model load is bounded by ``STARTUP_TIMEOUT_S`` and is not counted against the per-page timeout.

- Requests are serialized by a lock (one in-flight request, so the pipe cannot interleave).
- A page that exceeds its timeout kills the worker and raises ``OcrTimeoutError``; the next request
  respawns a fresh worker.
- A dead worker (EOF, broken pipe, exit) raises ``OcrWorkerError``; the next request respawns.
- A startup failure or timeout raises ``OcrWorkerError`` and never hangs.

``init_fn`` must be picklable and importable at module level (Windows spawn).
"""

from __future__ import annotations

import logging
import multiprocessing
import threading
import time
from typing import Any, Callable

from app.services.ocr_timeout import OcrTimeoutError, OcrWorkerError

logger = logging.getLogger(__name__)

STARTUP_TIMEOUT_S = 180.0  # D-OCR-WORKER: bound for worker start + model load
HEARTBEAT_INTERVAL_S = 30.0  # default slice while waiting for startup (callers pass min(30, STUCK_JOB_S/4))
_KILL_GRACE_S = 5.0


def _worker_main(conn, init_fn) -> None:  # module level so spawn can import it
    try:
        try:
            ocr = init_fn()
        except BaseException as exc:  # noqa: BLE001
            conn.send(("startup_error", f"{type(exc).__name__}: {exc}"))
            return
        conn.send(("ready", None))
        while True:
            try:
                request = conn.recv()
            except (EOFError, OSError):
                return
            if request is None:
                return
            try:
                outcome = ("ok", ocr(request))
            except BaseException as exc:  # noqa: BLE001
                outcome = ("error", exc)
            try:
                conn.send(outcome)
            except Exception as exc:  # unpicklable result or exception
                conn.send(("unpicklable", f"{type(exc).__name__}: {exc}"))
    finally:
        conn.close()


class PersistentOcrWorker:
    def __init__(self, init_fn: Callable[[], Callable[[Any], Any]], startup_timeout_s: float = STARTUP_TIMEOUT_S) -> None:
        self._init_fn = init_fn
        self._startup_timeout_s = startup_timeout_s
        self._lock = threading.Lock()
        self._proc = None
        self._conn = None
        self._init_count = 0
        self._pages_served = 0
        self._spawn_count = 0
        self._startup_deadline: float | None = None  # time.monotonic() value the startup must end by
        self._heartbeat: Callable[[], None] | None = None
        self._heartbeat_interval_s = HEARTBEAT_INTERVAL_S

    # --- diagnostics -------------------------------------------------------------------------
    def diagnostics(self) -> dict:
        proc = self._proc
        return {
            "pid": proc.pid if proc is not None and proc.is_alive() else None,
            "init_count": self._init_count,  # successful engine initialisations
            "spawn_count": self._spawn_count,
            "pages_served": self._pages_served,
        }

    # --- lifecycle ---------------------------------------------------------------------------
    def _kill(self) -> None:
        proc, conn = self._proc, self._conn
        self._proc = self._conn = None
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass
        if proc is not None:
            if proc.is_alive():
                proc.terminate()
            proc.join(_KILL_GRACE_S)
            if proc.is_alive():
                proc.kill()
                proc.join(_KILL_GRACE_S)

    def _effective_startup_s(self) -> float:
        """Startup bound: ``startup_timeout_s`` capped by the remaining job budget (when one was given)."""
        limit = self._startup_timeout_s
        if self._startup_deadline is not None:
            limit = min(limit, self._startup_deadline - time.monotonic())
        return limit

    def _wait_ready(self, parent, limit_s: float) -> bool:
        """Wait up to ``limit_s`` for the worker's first message, calling the heartbeat between slices."""
        end = time.monotonic() + limit_s
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return parent.poll(0)
            if parent.poll(min(left, self._heartbeat_interval_s) if self._heartbeat else left):
                return True
            if self._heartbeat is not None:
                try:
                    self._heartbeat()
                except Exception as exc:  # noqa: BLE001 - a failed beat must not kill startup
                    logger.warning("OCR startup heartbeat failed: %s", exc)

    def _spawn(self) -> None:
        limit_s = self._effective_startup_s()
        if limit_s <= 0:
            raise OcrWorkerError("OCR worker startup would exceed the remaining job budget")
        ctx = multiprocessing.get_context("spawn")
        parent, child = ctx.Pipe(duplex=True)
        proc = ctx.Process(target=_worker_main, args=(child, self._init_fn), name="ocr-worker", daemon=True)
        proc.start()
        child.close()
        self._proc, self._conn = proc, parent
        self._spawn_count += 1
        try:
            if not self._wait_ready(parent, limit_s):
                capped = limit_s < self._startup_timeout_s
                raise OcrWorkerError(
                    f"OCR worker did not start within {limit_s:.0f} s"
                    + (" (remaining job budget)" if capped else "")
                )
            kind, payload = parent.recv()
        except (EOFError, OSError) as exc:
            code = proc.exitcode
            self._kill()
            raise OcrWorkerError(f"OCR worker exited during startup (exit code {code})") from exc
        except OcrWorkerError:
            self._kill()
            raise
        if kind != "ready":
            self._kill()
            raise OcrWorkerError(f"OCR worker failed to start: {payload}")
        self._init_count += 1
        logger.info("OCR worker started pid=%s init_count=%s", proc.pid, self._init_count)

    def ensure_started(
        self,
        heartbeat: Callable[[], None] | None = None,
        interval_s: float = HEARTBEAT_INTERVAL_S,
        max_wait_s: float | None = None,
    ) -> None:
        """Start the worker (model load) if it is not running. Raises ``OcrWorkerError`` on startup failure.

        While waiting, ``heartbeat()`` is called at least every ``interval_s`` seconds. ``max_wait_s`` (the
        remaining job budget) caps the startup wait, also for a respawn by a later ``run``.
        """
        with self._lock:
            self._startup_deadline = None if max_wait_s is None else time.monotonic() + max_wait_s
            self._heartbeat, self._heartbeat_interval_s = heartbeat, max(0.001, float(interval_s))
            try:
                if self._proc is None or not self._proc.is_alive():
                    self._kill()
                    self._spawn()
            finally:
                self._heartbeat = None  # never call a stale hook from a later respawn

    def shutdown(self) -> None:
        """Terminate the worker (idempotent). A later request respawns it."""
        with self._lock:
            self._kill()

    # --- requests ----------------------------------------------------------------------------
    def run(self, request: Any, timeout_s: float) -> Any:
        """Serve one request. Raises ``OcrTimeoutError``, ``OcrWorkerError`` or the engine's exception."""
        with self._lock:
            if self._proc is None or not self._proc.is_alive():
                self._kill()
                self._spawn()
            proc, conn = self._proc, self._conn
            try:
                conn.send(request)
                if not conn.poll(timeout_s):
                    if proc.is_alive():
                        self._kill()
                        raise OcrTimeoutError(timeout_s, isolated=True)
                    code = proc.exitcode
                    self._kill()
                    raise OcrWorkerError(f"OCR worker exited with code {code} without a result")
                kind, payload = conn.recv()
            except OcrTimeoutError:
                raise
            except OcrWorkerError:
                raise
            except (EOFError, OSError) as exc:
                proc.join(1.0)
                code = proc.exitcode
                self._kill()
                raise OcrWorkerError(f"OCR worker exited with code {code} without a result") from exc
            self._pages_served += 1
            if kind == "ok":
                return payload
            if kind == "error":
                raise payload
            self._kill()
            raise OcrWorkerError(f"OCR worker failed with an unpicklable error: {payload}")

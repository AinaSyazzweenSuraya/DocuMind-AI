"""Unit tests for the OCR timeout runner (task 14.1)."""

from __future__ import annotations

import functools
import time

import pytest

from app.services.ocr_timeout import OcrTimeoutError, OcrWorkerError, run_with_timeout

MODES = [False, True]  # isolate_process


class CustomOcrError(Exception):
    pass


def _sleep_then(seconds: float, value):
    time.sleep(seconds)
    return value


def _raise_custom():
    raise CustomOcrError("boom")


def _return_unpicklable():
    return lambda: None


@pytest.mark.parametrize("isolate", MODES)
def test_fast_function_returns(isolate):
    assert run_with_timeout(functools.partial(_sleep_then, 0, "text"), 20, isolate_process=isolate) == "text"


@pytest.mark.parametrize("isolate", MODES)
def test_slow_function_times_out_at_limit(isolate):
    start = time.monotonic()
    with pytest.raises(OcrTimeoutError) as info:
        run_with_timeout(functools.partial(_sleep_then, 30, "x"), 1.0, isolate_process=isolate)
    assert time.monotonic() - start < 15
    assert info.value.isolated is isolate


@pytest.mark.parametrize("isolate", MODES)
def test_exception_propagates_typed(isolate):
    with pytest.raises(CustomOcrError, match="boom"):
        run_with_timeout(_raise_custom, 20, isolate_process=isolate)


def test_unpicklable_result_in_subprocess_is_worker_error():
    with pytest.raises(OcrWorkerError):
        run_with_timeout(_return_unpicklable, 20, isolate_process=True)


def test_default_mode_follows_setting(monkeypatch):
    import types

    import app.config

    monkeypatch.setattr(app.config, "get_settings", lambda: types.SimpleNamespace(OCR_ISOLATE_PROCESS=True))
    with pytest.raises(OcrTimeoutError) as info:
        run_with_timeout(functools.partial(_sleep_then, 30, "x"), 1.0)
    assert info.value.isolated is True

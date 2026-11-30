"""Unit tests for the PaddleOCR 3.x adapter and engine (task 14.2). No PaddleOCR needed."""

import subprocess
import sys
from pathlib import Path

import pytest

from app.services.ai import paddle_ocr
from app.services.ai.paddle_ocr import PaddleOcrEngine, parse_paddle_result
from app.services.ocr_timeout import OcrTimeoutError, OcrWorkerError


class _Arr(list):
    """Minimal stand-in for a numpy array: only ``tolist`` is used by the adapter."""

    def tolist(self):
        return [x.tolist() if isinstance(x, _Arr) else x for x in self]


def _result():
    # Shape recorded in docs/spikes/paddleocr.md: parallel sequences, one entry per text line.
    return {
        "input_path": "page.png",
        "page_index": None,
        "rec_texts": ["INVOICE 12345", "Total RM 99.50"],
        "rec_scores": [0.9988, 0.9],
        "rec_polys": [
            _Arr([_Arr([10, 20]), _Arr([200, 20]), _Arr([200, 60]), _Arr([10, 60])]),
            _Arr([_Arr([10, 80]), _Arr([220, 78]), _Arr([220, 120]), _Arr([10, 122])]),
        ],
        "rec_boxes": _Arr([_Arr([10, 20, 200, 60]), _Arr([10, 78, 220, 122])]),
    }


def test_parse_full_result():
    parsed = parse_paddle_result([_result()], elapsed_ms=1234.4)
    assert parsed.text == "INVOICE 12345\nTotal RM 99.50"
    assert [line.box for line in parsed.lines] == [(10, 20, 200, 60), (10, 78, 220, 122)]
    assert parsed.lines[0].polygon[1] == (200, 20)
    assert parsed.lines[0].confidence == pytest.approx(0.9988)
    assert parsed.confidence == pytest.approx((0.9988 + 0.9) / 2)
    assert parsed.elapsed_ms == 1234


def test_parse_accepts_single_dict_and_derives_box_from_polygon():
    res = _result()
    del res["rec_boxes"]
    parsed = parse_paddle_result(res)
    assert parsed.lines[1].box == (10, 78, 220, 122)


def test_parse_empty_page():
    empty = {"rec_texts": [], "rec_scores": [], "rec_polys": [], "rec_boxes": _Arr()}
    for raw in ([empty], [], None, {}):
        parsed = parse_paddle_result(raw)
        assert parsed.text == "" and parsed.lines == () and parsed.confidence is None


def test_parse_tolerates_missing_scores_and_keys():
    parsed = parse_paddle_result([{"rec_texts": ["a", "b"], "rec_scores": [0.5]}])
    assert [line.confidence for line in parsed.lines] == [0.5, 0.0]
    assert parsed.lines[0].box == (0, 0, 0, 0)


class _FakePipeline:
    def __init__(self, result=None, error=None):
        self.result, self.error = result, error

    def predict(self, path):
        if self.error:
            raise self.error
        return self.result


def _thread_engine(monkeypatch, pipeline):
    monkeypatch.setattr(paddle_ocr, "_build_pipeline", lambda *a: pipeline)
    return PaddleOcrEngine(isolate_process=False)


def test_engine_success_maps_to_succeeded(monkeypatch):
    engine = _thread_engine(monkeypatch, _FakePipeline([_result()]))
    page = engine.extract_text(Path("x.png"), 3, 10)
    assert (page.page_number, page.status) == (3, "succeeded")
    assert page.text.startswith("INVOICE 12345")
    assert page.confidence == pytest.approx((0.9988 + 0.9) / 2)


def test_engine_empty_page_is_succeeded_with_empty_text(monkeypatch):
    engine = _thread_engine(monkeypatch, _FakePipeline([{"rec_texts": []}]))
    page = engine.extract_text(Path("x.png"), 1, 10)
    assert page.status == "succeeded" and page.text == "" and page.confidence is None


def test_engine_exception_maps_to_failed(monkeypatch):
    engine = _thread_engine(monkeypatch, _FakePipeline(error=RuntimeError("boom")))
    page = engine.extract_text(Path("x.png"), 2, 10)
    assert page.status == "failed" and "RuntimeError: boom" in page.error_details


def test_engine_missing_paddleocr_maps_to_failed(monkeypatch):
    def missing(*a):
        raise ModuleNotFoundError("No module named 'paddleocr'")

    monkeypatch.setattr(paddle_ocr, "_build_pipeline", missing)
    page = PaddleOcrEngine(isolate_process=False).extract_text(Path("x.png"), 1, 10)
    assert page.status == "failed" and "paddleocr" in page.error_details


@pytest.mark.parametrize("error", [OcrTimeoutError(5, True), OcrWorkerError("died")])
def test_engine_runner_errors_map_to_failed(monkeypatch, error):
    engine = PaddleOcrEngine(isolate_process=True)

    def raise_error(*a, **k):
        raise error

    monkeypatch.setattr(engine, "run", raise_error)
    page = engine.extract_text(Path("x.png"), 4, 5)
    assert page.status == "failed" and page.error_details


def test_prepare_never_raises_and_is_noop_in_process_mode(monkeypatch):
    PaddleOcrEngine(isolate_process=False).prepare()
    engine = PaddleOcrEngine(isolate_process=True)

    def boom():
        raise OcrWorkerError("no model")

    monkeypatch.setattr(engine, "_get_worker", lambda: type("W", (), {"ensure_started": staticmethod(boom)})())
    engine.prepare()


def test_app_imports_without_paddleocr_loaded():
    code = (
        "import sys\n"
        "import app.main, app.bootstrap.ocr, app.services.ai.paddle_ocr\n"
        "bad = [m for m in ('paddleocr', 'paddle', 'paddlex') if m in sys.modules]\n"
        "sys.exit(1 if bad else 0)\n"
    )
    backend = Path(__file__).resolve().parents[2]
    proc = subprocess.run([sys.executable, "-c", code], cwd=backend, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_bootstrap_builds_engine_from_settings():
    import types

    from app.bootstrap.ocr import build_ocr_engine

    engine = build_ocr_engine(types.SimpleNamespace(OCR_ENGINE="paddleocr", OCR_LANG="en", OCR_ISOLATE_PROCESS=True))
    assert isinstance(engine, PaddleOcrEngine)
    assert engine.rec_model == "en_PP-OCRv5_mobile_rec" and engine.isolate_process is True
    with pytest.raises(ValueError):
        build_ocr_engine(types.SimpleNamespace(OCR_ENGINE="other", OCR_LANG="en", OCR_ISOLATE_PROCESS=True))

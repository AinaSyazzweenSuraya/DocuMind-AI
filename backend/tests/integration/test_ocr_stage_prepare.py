"""run_ocr engine preparation (D-OCR-WORKER): prepare once before the first page, outside page timers."""
from __future__ import annotations

import time
from datetime import timedelta
from types import SimpleNamespace

from app.repositories import jobs_repo
from app.services.ai.ocr import OcrPageResult
from app.services.ai.ocr_stage import heartbeat_interval_s, run_ocr
from tests.integration.test_job_watchdog import STUCK, T0, _env
from app.repositories import documents_repo
from app.services.preprocessing.processor import process_document
from tests.fixtures.fakes import make_pdf_bytes
from tests.integration.test_ocr_stage import _settings


def _prepare(s, tmp_path, pages):
    up = tmp_path / "uploads"
    up.mkdir(parents=True)
    (up / "a.pdf").write_bytes(make_pdf_bytes(pages))
    doc = documents_repo.create(
        s, original_filename="a.pdf", file_path="uploads/a.pdf", file_hash=str(tmp_path), mime_type="application/pdf",
        file_size=1,
    )
    pre = process_document(
        s, document_id=doc.id, source_rel_path=doc.file_path, is_pdf=True, page_count=pages, settings=_settings(tmp_path)
    )
    return doc, pre


class RecordingEngine:
    """Fake with a persistent 'worker': initialises on the first prepare only."""

    def __init__(self, prepare_sleep: float = 0.0, with_prepare: bool = True) -> None:
        self.events: list[str] = []
        self.init_count = 0
        self.prepare_calls = 0
        self.prepare_sleep = prepare_sleep
        self.initialised = False
        self.page_inits: list[int] = []  # init_count observed by each page
        if with_prepare:
            self.prepare = self._prepare  # only a fake with prepare exposes it

    def _prepare(self) -> None:
        self.events.append("prepare")
        self.prepare_calls += 1
        if not self.initialised:
            time.sleep(self.prepare_sleep)
            self.initialised = True
            self.init_count += 1

    def extract_text(self, image_path, page_number, timeout_s):
        self.events.append(f"extract:{page_number}")
        self.page_inits.append(self.init_count)
        return OcrPageResult(page_number, "succeeded", f"t{page_number}", 0.9)


def test_prepare_once_before_first_page_and_one_init_across_documents(test_db, tmp_path):
    eng = RecordingEngine()
    with test_db.session_factory() as s:
        doc, pre = _prepare(s, tmp_path, 3)
        res = run_ocr(s, document_id=doc.id, pages=pre.succeeded_pages, engine=eng, settings=_settings(tmp_path))
        assert res.succeeded_pages == [1, 2, 3]
        assert eng.events == ["prepare", "extract:1", "extract:2", "extract:3"]
        assert eng.page_inits == [1, 1, 1] and eng.init_count == 1
        # second document: prepare is called again, but the engine stays initialised
        tmp2 = tmp_path / "second"
        doc2, pre2 = _prepare(s, tmp2, 3)
        res2 = run_ocr(s, document_id=doc2.id, pages=pre2.succeeded_pages, engine=eng, settings=_settings(tmp2))
        assert res2.succeeded_pages == [1, 2, 3]
    assert eng.init_count == 1 and eng.prepare_calls == 2 and eng.page_inits == [1] * 6


def test_engine_without_prepare_still_works(test_db, tmp_path):
    eng = RecordingEngine(with_prepare=False)
    assert not hasattr(eng, "prepare")
    with test_db.session_factory() as s:
        doc, pre = _prepare(s, tmp_path, 3)
        res = run_ocr(s, document_id=doc.id, pages=pre.succeeded_pages, engine=eng, settings=_settings(tmp_path))
    assert res.ok and res.succeeded_pages == [1, 2, 3]
    assert eng.events == ["extract:1", "extract:2", "extract:3"]


def test_prepare_time_is_not_counted_against_page_timeout(test_db, tmp_path):
    eng = RecordingEngine(prepare_sleep=0.6)
    with test_db.session_factory() as s:
        doc, pre = _prepare(s, tmp_path, 3)
        res = run_ocr(
            s, document_id=doc.id, pages=pre.succeeded_pages, engine=eng,
            settings=_settings(tmp_path, timeout=0.2), grace_s=0.05,
        )
    assert res.succeeded_pages == [1, 2, 3] and not res.failed_pages


def test_prepare_receives_heartbeat_interval_and_budget_cap(test_db, tmp_path):
    seen: dict = {}
    beats: list[tuple[int, int]] = []

    class Eng(RecordingEngine):
        def __init__(self):
            super().__init__(with_prepare=False)

        def prepare(self, heartbeat=None, interval_s=30.0, max_wait_s=None):
            seen.update(interval_s=interval_s, max_wait_s=max_wait_s)
            heartbeat()

    settings = _settings(tmp_path)
    settings.STUCK_JOB_S, settings.JOB_BUDGET_S = 40, 600
    with test_db.session_factory() as s:
        doc, pre = _prepare(s, tmp_path, 3)
        run_ocr(
            s, document_id=doc.id, pages=pre.succeeded_pages, engine=Eng(), settings=settings,
            on_page=lambda d, t: beats.append((d, t)), startup_max_wait_s=77.0,
        )
    assert seen == {"interval_s": 10.0, "max_wait_s": 77.0}
    assert beats[0] == (0, 3) and beats[1:] == [(1, 3), (2, 3), (3, 3)]
    assert heartbeat_interval_s(SimpleNamespace(STUCK_JOB_S=600)) == 30.0


def test_slow_startup_with_heartbeats_is_not_failed_by_watchdog(test_db, tmp_path):
    """Startup longer than STUCK_JOB_S: refreshed heartbeat survives tick(); no refresh is failed."""
    runner, wd, clock, [(_, job_id)], _, settings = _env(test_db)
    settings.OCR_PAGE_TIMEOUT_S = 30

    def beat() -> None:
        with test_db.session_factory() as s2:
            jobs_repo.touch_heartbeat(s2, job_id, clock.now())
            s2.commit()

    class SlowStart:
        def __init__(self, refresh: bool):
            self.refresh, self.ticks = refresh, []

        def prepare(self, heartbeat=None, interval_s=30.0, max_wait_s=None):
            for _ in range(8):  # 8 x 20 s = 160 s > STUCK_JOB_S (120 s)
                clock.advance(20)
                if self.refresh and heartbeat is not None:
                    heartbeat()
                self.ticks.append(wd.tick())

        def extract_text(self, image_path, page_number, timeout_s):
            return OcrPageResult(page_number, "succeeded", "x", 0.9)

    def run(refresh: bool) -> SlowStart:
        eng = SlowStart(refresh)
        sub = tmp_path / ("r" if refresh else "n")
        with test_db.session_factory() as s:
            doc, pre = _prepare(s, sub, 1)
            run_ocr(
                s, document_id=doc.id, pages=pre.succeeded_pages, engine=eng,
                settings=_settings(sub), on_page=lambda d, t: beat(),
            )
        return eng

    refreshed = run(True)
    assert clock.now() - T0 > timedelta(seconds=STUCK)
    assert all(t == [] for t in refreshed.ticks)
    with test_db.session_factory() as s:
        assert jobs_repo.get(s, job_id).status == "running"

    clock.advance(1)
    stale = run(False)  # same job, heartbeat last refreshed by the previous run's page hook
    runner.shutdown()
    assert [job_id] in stale.ticks  # no refresh during startup: existing watchdog behaviour
    with test_db.session_factory() as s:
        assert jobs_repo.get(s, job_id).status == "failed"

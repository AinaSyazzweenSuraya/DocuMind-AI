"""Final traceability completeness check (task 60.1; Req 20.13, 20.1, 20.16).

Every acceptance criterion in requirements.md must map to at least one existing test id.
Backend ids come from `pytest --collect-only -q` (one subprocess per session, cached);
frontend ids come from the `*.test.ts(x)` files. This test is never skipped.
"""
from __future__ import annotations

import re
import sys
from functools import lru_cache
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import check_traceability as chk  # noqa: E402
import seed_traceability as seed  # noqa: E402

# Criteria that need a live service: a live test may be their only mapping (Req 15.12, 15.13).
LIVE_ONLY_ALLOWED = {"15.12", "15.13"}
FORBIDDEN_STATUS = re.compile(r"planned|tbd|deferred", re.IGNORECASE)


@lru_cache(maxsize=1)
def _collected() -> frozenset[str]:
    return frozenset(chk.collect_backend_ids())


def _rows() -> dict[str, dict[str, str]]:
    return seed.parse_table(seed.TRACEABILITY.read_text(encoding="utf-8"))


def _criteria() -> list[str]:
    return [c for c, _ in seed.parse_criteria(seed.REQUIREMENTS.read_text(encoding="utf-8"))]


def test_every_criterion_has_a_row_with_at_least_one_test_id() -> None:
    rows = _rows()
    missing = [c for c in _criteria() if c not in rows]
    assert not missing, f"criteria without a row: {missing}"
    empty = [c for c in _criteria() if not seed.split_ids(rows[c]["Test ids"])]
    assert not empty, f"criteria without a test id: {empty}"


def test_every_mapped_test_id_exists() -> None:
    rows = _rows()
    collected = set(_collected())
    assert collected, "pytest --collect-only returned no test ids"
    problems = []
    for cid in _criteria():
        for tid in seed.split_ids(rows[cid]["Test ids"]):
            msg = chk.check_id(tid, collected)
            if msg:
                problems.append(f"{cid}: {msg}")
    assert not problems, "\n".join(problems)


def test_no_row_is_planned_tbd_or_deferred() -> None:
    rows = _rows()
    bad = {
        cid: row["Status"]
        for cid, row in rows.items()
        if row["Status"] != "verified"
        or FORBIDDEN_STATUS.search(row["Status"])
        or "tbd" in row["Test ids"].lower()
    }
    assert not bad, f"rows not verified: {bad}"


def test_live_only_mapping_is_limited_to_live_service_criteria() -> None:
    rows = _rows()
    live_only = []
    for cid in _criteria():
        ids = seed.split_ids(rows[cid]["Test ids"])
        if ids and all(i.startswith("backend:tests/live/") for i in ids):
            live_only.append(cid)
    assert set(live_only) <= LIVE_ONLY_ALLOWED, f"live-only mapping for: {sorted(set(live_only) - LIVE_ONLY_ALLOWED)}"


def test_live_test_ids_are_real_even_though_they_are_deselected_by_default() -> None:
    live_ids = {i for r in _rows().values() for i in seed.split_ids(r["Test ids"]) if "tests/live/" in i}
    assert "backend:tests/live/test_docker_smoke.py::test_smoke_script_passes_and_appends_report" in live_ids
    assert not [i for i in live_ids if chk.check_id(i, set(_collected()))]


def test_completeness_check_detects_a_missing_or_planned_row() -> None:
    rows = {"1.1": {"Phase": "1", "Test ids": "", "Status": "planned"}}
    assert chk.find_problems(rows, 8, set())
    assert FORBIDDEN_STATUS.search(rows["1.1"]["Status"])

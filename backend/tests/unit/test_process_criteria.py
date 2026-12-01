"""Process criteria that the repository can check (Req 20.3, 20.5)."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TASKS = ROOT / ".kiro" / "specs" / "documind-ai" / "tasks.md"


def test_failing_test_is_reported_by_name_and_fails_the_run(tmp_path: Path) -> None:
    """Req 20.3: pytest names each failing test and exits non-zero, so the gate cannot pass."""
    (tmp_path / "test_sample.py").write_text(
        "def test_good():\n    assert True\n\ndef test_the_broken_one():\n    assert 1 == 2\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:faulthandler", str(tmp_path)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode != 0
    assert "FAILED test_sample.py::test_the_broken_one" in proc.stdout
    assert "test_good" not in proc.stdout.split("short test summary info")[-1]


def test_plan_requires_green_tests_before_a_task_is_done() -> None:
    """Req 20.3: the plan states a task is done only when its code and tests pass."""
    text = " ".join(TASKS.read_text(encoding="utf-8").split())
    assert "A task is done only when its code and te" in text


def test_plan_requires_one_commit_per_feature_with_a_task_id() -> None:
    """Req 20.5: one commit per feature, message format names the sub-task."""
    text = TASKS.read_text(encoding="utf-8")
    assert "One feature, one commit (Req 20.5)" in text
    assert "feat(<area>): <sub-task title> [task N.M]" in text


def test_each_sub_task_is_a_separate_increment_with_a_unique_id() -> None:
    ids = re.findall(r"^\s*- \[[ x~-]\] (\d+\.\d+)\b", TASKS.read_text(encoding="utf-8"), re.MULTILINE)
    assert len(ids) > 100
    assert len(ids) == len(set(ids)), "a sub-task id appears twice, so two features would share one commit"

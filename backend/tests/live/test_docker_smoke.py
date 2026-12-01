"""Live Docker smoke test wrapper (task 56.5; Req 15.12, 20.12).

Runs deployment/scripts/smoke.ps1 and checks the section it appends to docs/spikes/docker-smoke.md.
Fails, never skips, when Docker is missing (script exit code 2).

Run: pytest tests/live/test_docker_smoke.py -m live -s
"""
import re
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.live

REPO_ROOT = Path(__file__).resolve().parents[3]
DEPLOY_DIR = REPO_ROOT / "deployment"
REPORT = REPO_ROOT / "docs" / "spikes" / "docker-smoke.md"
# The first run builds the backend image, which can take a long time.
TIMEOUT_S = 45 * 60

_SECTION = re.compile(r"^## Run \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\s*$", re.MULTILINE)
_ROW = re.compile(r"^\| ([1-6]) [^|]+\| (PASS|FAIL|NOT TESTABLE) \|", re.MULTILINE)


def test_smoke_script_passes_and_appends_report():
    before = REPORT.read_text(encoding="ascii", errors="replace") if REPORT.exists() else ""
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-File", str(Path("scripts") / "smoke.ps1")],
        cwd=str(DEPLOY_DIR),
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
    )
    output = f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert proc.returncode != 2, (
        "Docker is not available; see manual steps in deployment/README.md "
        "(install and start Docker Desktop, then rerun).\n" + output
    )
    assert proc.returncode == 0, f"smoke.ps1 exited {proc.returncode}\n{output}"

    after = REPORT.read_text(encoding="ascii", errors="replace")
    assert after.startswith(before), "earlier report content was modified"
    new = after[len(before):]
    assert len(_SECTION.findall(new)) == 1, f"expected exactly one new dated section, got:\n{new}"
    rows = _ROW.findall(new)
    assert sorted(step for step, _ in rows) == ["1", "2", "3", "4", "5", "6"], f"step rows: {rows}\n{new}"
    assert all(status != "FAIL" for _, status in rows), new

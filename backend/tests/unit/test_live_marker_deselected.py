import subprocess
import sys
import textwrap
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]


def test_live_marked_tests_are_deselected_by_default(tmp_path):
    (tmp_path / "test_tiny.py").write_text(
        textwrap.dedent(
            """
            import pytest

            @pytest.mark.live
            def test_needs_live_service():
                raise RuntimeError("live test must not run by default")

            def test_regular():
                assert True
            """
        )
    )
    # Copy the backend pytest.ini (addopts, markers) next to the temp test file.
    (tmp_path / "pytest.ini").write_text((BACKEND_DIR / "pytest.ini").read_text())
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "1 deselected" in result.stdout
    assert "1 passed" in result.stdout


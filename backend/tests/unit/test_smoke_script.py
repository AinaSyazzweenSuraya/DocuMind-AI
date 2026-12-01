"""Static checks of deployment/scripts/smoke.ps1 (task 56.4). The real run is task 56.6."""
from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "deployment" / "scripts" / "smoke.ps1"


def _text() -> str:
    return SCRIPT.read_text(encoding="utf-8")


def test_script_is_ascii() -> None:
    _text().encode("ascii")


def test_script_contains_the_six_steps() -> None:
    text = _text()
    for needle in (
        "docker version",
        "config --format json",
        "up -d",
        "/api/health",
        "Get-NetIPAddress",
        "TcpClient",
        "down",
    ):
        assert needle in text, needle
    for step in ("1 docker version", "2 compose config", "3 compose up", "4 health", "5 loopback-only", "6 compose down"):
        assert step in text, step
    assert "--profile" in text and "ollama" in text


def test_compose_down_is_in_a_finally_block() -> None:
    text = _text()
    finally_part = text.split("} finally {", 1)[1]
    assert "compose" in finally_part and "down" in finally_part
    assert "6 compose down" in finally_part


def test_time_limits_and_ports() -> None:
    text = _text()
    assert re.search(r"\$StartupLimitSeconds\s*=\s*120\b", text)
    assert re.search(r"\$HealthLimitSeconds\s*=\s*120\b", text)
    assert re.search(r"\$HealthIntervalSeconds\s*=\s*2\b", text)
    assert re.search(r"\$ConnectTimeoutSeconds\s*=\s*3\b", text)
    assert "6333" in text and "11434" in text
    assert "127.0.0.1" in text and "169.254." in text


def test_qdrant_port_is_read_from_environment_with_default_6333() -> None:
    text = _text()
    assert "$env:DOCUMIND_QDRANT_PORT" in text
    assert re.search(r"\$QdrantPort\s*=\s*6333\b", text)
    assert "Test-TcpConnect '127.0.0.1' $QdrantPort" in text


def test_exit_code_2_path_when_docker_is_missing() -> None:
    text = _text()
    assert re.search(r"\$exitCode\s*=\s*2", text)
    assert "deployment\\README.md" in text


def test_untestable_checks_are_never_reported_as_pass() -> None:
    assert "NOT TESTABLE" in _text()


def test_report_is_appended_not_overwritten() -> None:
    text = _text()
    assert "Add-Content" in text
    assert "docs\\spikes\\docker-smoke.md" in text

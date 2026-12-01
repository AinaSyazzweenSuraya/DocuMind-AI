"""Secrets-in-repository checks (Req 18.5, 18.6, 20.1).

Scans every tracked text file for private keys and well-known token formats,
and checks the ``.env`` / ``.env.example`` conventions.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]

# Only high-signal formats; generic words such as "secret" are not matched.
SECRET_PATTERNS: dict[str, re.Pattern[str]] = {
    "PEM private key": re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----"),
    "AWS access key id": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b"),
    "Slack token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    "Google API key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "Hugging Face token": re.compile(r"\bhf_[A-Za-z0-9]{30,}\b"),
    "OpenAI-style key": re.compile(r"\bsk-[A-Za-z0-9]{32,}\b"),
    "JWT": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    "credentials in URL": re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s/:@'\"]+:[^\s/:@'\"<>{}$]{4,}@[^\s/'\"]+"),
    "assigned secret literal": re.compile(
        r"""(?ix)\b[\w.-]*(?:api[_-]?key|secret|token|password|passwd)[\w.-]*
        \s*[:=]\s*["']?(?=[A-Za-z0-9+/_=-]{24,}["']?\s*$)(?=[^\s]*\d)(?=[^\s]*[A-Za-z])[A-Za-z0-9+/_=-]{24,}"""
    ),
}

TOKEN_KEY = re.compile(r"(?i)(token|secret|password|api[_-]?key)")
PLACEHOLDER = re.compile(r"(?i)^(|<[^>]*>|changeme|change-me|your[-_].*|placeholder.*|example.*|xxx+)$")


def _git(*args: str) -> bytes:
    if shutil.which("git") is None:
        raise AssertionError("git executable not found on PATH; this test requires git")
    result = subprocess.run(
        ["git", *args], cwd=REPO_ROOT, capture_output=True, check=False, timeout=60
    )
    assert result.returncode == 0, f"git {' '.join(args)} failed: {result.stderr.decode(errors='replace')}"
    return result.stdout


def _tracked_files() -> list[str]:
    out = _git("ls-files", "-z").decode("utf-8", errors="replace")
    return [p for p in out.split("\0") if p]


def _read_text(rel: str) -> str | None:
    path = REPO_ROOT / rel
    if not path.is_file():
        return None
    data = path.read_bytes()
    if b"\0" in data[:8192]:
        return None  # binary
    return data.decode("utf-8", errors="replace")


def test_no_private_keys_or_tokens_in_tracked_files() -> None:
    this_file = Path(__file__).resolve().relative_to(REPO_ROOT).as_posix()
    findings: list[str] = []
    for rel in _tracked_files():
        if rel == this_file:
            continue  # holds the patterns themselves
        text = _read_text(rel)
        if text is None:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for name, pattern in SECRET_PATTERNS.items():
                if pattern.search(line):
                    findings.append(f"{rel}:{lineno}: {name}")
    assert not findings, "possible secrets in tracked files:\n" + "\n".join(findings)


def test_env_file_is_untracked_and_ignored() -> None:
    tracked = _tracked_files()
    offenders = [p for p in tracked if Path(p).name == ".env" or re.fullmatch(r"\.env\.(?!example$).+", Path(p).name)]
    assert not offenders, f"env files must not be tracked: {offenders}"
    ignored = _git("check-ignore", "backend/.env").decode().strip() if _check_ignored() else ""
    assert ignored, "backend/.env must be gitignored"


def _check_ignored() -> bool:
    result = subprocess.run(
        ["git", "check-ignore", "-q", "backend/.env"], cwd=REPO_ROOT, check=False, timeout=60
    )
    return result.returncode == 0


def test_no_env_example_at_repository_root() -> None:
    assert not (REPO_ROOT / ".env.example").exists()
    assert ".env.example" not in _tracked_files()


def test_env_examples_hold_placeholders_only() -> None:
    tracked = set(_tracked_files())
    for rel in ("backend/.env.example", "frontend/.env.example"):
        assert rel in tracked, f"{rel} must be tracked"
        text = _read_text(rel)
        assert text is not None
        for lineno, raw in enumerate(text.splitlines(), 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            assert "=" in line, f"{rel}:{lineno}: not a KEY=VALUE line"
            key, value = line.split("=", 1)
            value = value.strip().strip("\"'")
            if TOKEN_KEY.search(key):
                assert PLACEHOLDER.match(value), f"{rel}:{lineno}: {key} must be empty or a placeholder"
            for name, pattern in SECRET_PATTERNS.items():
                assert not pattern.search(line), f"{rel}:{lineno}: matches {name}"


def test_api_auth_token_example_is_empty() -> None:
    text = _read_text("backend/.env.example") or ""
    values = re.findall(r"(?m)^API_AUTH_TOKEN=(.*)$", text)
    assert [v.strip() for v in values] == [""], "API_AUTH_TOKEN must appear once with an empty value"

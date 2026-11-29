"""Task 3.3: .gitignore covers runtime data, models, secrets and caches."""
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]


def _ignored(path: str) -> bool:
    r = subprocess.run(
        ["git", "-c", "core.quotepath=off", "check-ignore", "-q", path],
        cwd=REPO_ROOT,
        capture_output=True,
    )
    assert r.returncode in (0, 1), r.stderr
    return r.returncode == 0


@pytest.mark.parametrize(
    "path",
    [
        "data/uploads/x.pdf",
        "qdrant/storage/x",
        "models/a.gguf",
        "models/a.safetensors",
        "models/a.onnx",
        "app.db",
        "app.db-wal",
        "app.db-shm",
        ".env",
        "backend/.env",
        "backend/.env.local",
        "backend/.venv/x",
        "frontend/node_modules/x",
        "frontend/dist/x",
        ".paddleocr/x",
        "backend/.hypothesis/x",
    ],
)
def test_ignored(path):
    assert _ignored(path)


@pytest.mark.parametrize("path", ["backend/.env.example", "frontend/.env.example"])
def test_env_example_tracked(path):
    assert not _ignored(path)

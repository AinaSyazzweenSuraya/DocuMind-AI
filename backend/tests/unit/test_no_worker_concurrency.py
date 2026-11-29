"""Repository grep: the forbidden pool-size alias appears in no code, example or doc (Req 24.5)."""
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
FORBIDDEN = "WORKER_" + "CONCURRENCY"
SCOPE = [
    "backend/app",
    "backend/scripts",
    "backend/.env.example",
    "frontend/src",
    "frontend/.env.example",
    "README.md",
    "docs",
]
SKIP_DIRS = {"__pycache__", "node_modules", ".venv"}


def _files():
    for rel in SCOPE:
        p = REPO / rel
        if p.is_file():
            yield p
        elif p.is_dir():
            for f in p.rglob("*"):
                if f.is_file() and not (SKIP_DIRS & set(f.relative_to(p).parts)):
                    yield f


def test_worker_concurrency_appears_nowhere():
    this = Path(__file__).resolve()
    hits = [
        str(f.relative_to(REPO))
        for f in _files()
        if f.resolve() != this
        and FORBIDDEN in f.read_text(encoding="utf-8", errors="ignore")
    ]
    assert hits == []

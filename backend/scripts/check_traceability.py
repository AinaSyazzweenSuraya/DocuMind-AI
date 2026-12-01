"""Phase check for docs/traceability.md.

Usage: python scripts/check_traceability.py --phase N   (run from backend/)

Fails (exit 1) when a row whose owning phase is <= N has no test id, or names a
test id that does not exist. Id formats:
    backend:tests/unit/test_x.py::test_y   (pytest node id; a function id also
                                            matches its parametrized variants)
    frontend:src/App.test.tsx::renders title  (file under frontend/src must
                                            exist and contain the test name)
Deferred rows: the seed assigns a criterion to the earliest phase whose tasks
cite it, which can be a spike, docs or schema task although the behaviour is
implemented later. Such a row has the status ``deferred: phase N`` (N later than
the owning phase). It is skipped while checking phases < N and is checked like
any other row (test ids required) once the check runs for phase >= N.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seed_traceability as seed  # noqa: E402

ROOT = seed.ROOT
BACKEND = ROOT / "backend"
FRONTEND_SRC = ROOT / "frontend" / "src"


def collect_backend_ids() -> set[str]:
    proc = subprocess.run(
        # pytest.ini deselects `live` tests; override -m so live test ids can be listed too.
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-m", "live or not live"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
    )
    return {ln.strip() for ln in proc.stdout.splitlines() if "::" in ln}


def backend_id_exists(test_id: str, collected: set[str]) -> bool:
    return any(
        n == test_id or n.startswith(test_id + "[") or n.startswith(test_id + "::")
        for n in collected
    )


def frontend_id_exists(test_id: str, src_root: Path = FRONTEND_SRC) -> bool:
    path, _, name = test_id.partition("::")
    if not (path.endswith(".test.ts") or path.endswith(".test.tsx")):
        return False
    f = src_root / Path(path).relative_to("src") if path.startswith("src/") else src_root / path
    if not f.is_file():
        return False
    return not name or name in f.read_text(encoding="utf-8", errors="replace")


def check_id(test_id: str, collected: set[str] | None, src_root: Path = FRONTEND_SRC) -> str | None:
    """Return a problem description, or None if the id is valid."""
    kind, sep, rest = test_id.partition(":")
    if not sep:
        return f"malformed id '{test_id}' (expected backend:... or frontend:...)"
    if kind == "backend":
        if collected is None:
            collected = collect_backend_ids()
        return None if backend_id_exists(rest, collected) else f"backend test not found: {rest}"
    if kind == "frontend":
        return None if frontend_id_exists(rest, src_root) else f"frontend test not found: {rest}"
    return f"unknown id prefix '{kind}' in '{test_id}'"


_DEFERRED = re.compile(r"^deferred:\s*phase\s+(\d+)\b", re.IGNORECASE)


def deferred_target(status: str) -> int | None:
    """Return N for a status of the form ``deferred: phase N``, else None."""
    m = _DEFERRED.match(status.strip())
    return int(m.group(1)) if m else None


def find_problems(rows: dict[str, dict[str, str]], phase: int, collected: set[str] | None = None,
                  src_root: Path = FRONTEND_SRC) -> list[str]:
    problems: list[str] = []
    for cid, row in rows.items():
        p = row["Phase"]
        if not p.isdigit() or int(p) > phase:
            continue
        target = deferred_target(row.get("Status", ""))
        if target is not None:
            if target <= int(p):
                problems.append(f"{cid} (phase {p}): deferred target phase {target} must be later than the owning phase")
                continue
            if target > phase:
                continue  # implemented in a later phase; enforced when that phase is checked
        ids = seed.split_ids(row["Test ids"])
        if not ids:
            problems.append(f"{cid} (phase {p}): no test id")
            continue
        for tid in ids:
            if collected is None and tid.startswith("backend:"):
                collected = collect_backend_ids()
            msg = check_id(tid, collected, src_root)
            if msg:
                problems.append(f"{cid} (phase {p}): {msg}")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", type=int, required=True)
    args = ap.parse_args(argv)
    rows = seed.parse_table(seed.TRACEABILITY.read_text(encoding="utf-8"))
    problems = find_problems(rows, args.phase)
    if problems:
        missing = sum(1 for p in problems if p.endswith("no test id"))
        print(f"Traceability check FAILED for phase <= {args.phase}: "
              f"{len(problems)} problems ({missing} rows without test ids)")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"Traceability check passed for phase <= {args.phase}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

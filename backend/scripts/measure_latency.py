"""Manual latency measurement (Req 21.2, 21.6; design performance section).

Measures the 95th-percentile latency of GET /api/health and GET /api/documents while a real
OCR + LLM job runs, plus single-shot upload, search, delete and idle health timings, and appends
a dated section with the machine specs to docs/spikes/performance.md.

Run (PowerShell, from backend/, with the backend already running):
    .\\.venv\\Scripts\\python.exe scripts\\measure_latency.py --document path\\to\\invoice.pdf

Percentile method: nearest-rank, p95 = the value at rank ceil(0.95 * n) of the sorted samples.
The bearer token, if any, is read from the API_AUTH_TOKEN environment variable and is never
printed or written.
"""
from __future__ import annotations

import argparse
import datetime as dt
import math
import os
import platform
import sys
import time
from pathlib import Path
from typing import Any, Sequence

HEALTH_LIMIT_S = 1.0
DOCUMENTS_LIMIT_S = 3.0
UPLOAD_LIMIT_S = 5.0
SEARCH_LIMIT_S = 3.0  # Req 21: 2 s keyword/semantic, 3 s hybrid; the hybrid limit is used here
DELETE_LIMIT_S = 30.0
TERMINAL = {"COMPLETED", "FAILED", "NEEDS_REVIEW", "APPROVED"}
DEFAULT_OUTPUT = Path(__file__).resolve().parents[2] / "docs" / "spikes" / "performance.md"


def percentile(samples: Sequence[float], p: float) -> float:
    """Nearest-rank percentile, p in (0, 100]. Raises ValueError for empty input or bad p."""
    if not samples:
        raise ValueError("percentile of an empty sample")
    if not 0 < p <= 100:
        raise ValueError("p must be in (0, 100]")
    ordered = sorted(samples)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]


def summarize(samples: Sequence[float]) -> dict[str, float | int]:
    """Count, min, median (nearest-rank p50), p95 and max, in the input unit."""
    return {
        "count": len(samples),
        "min": min(samples),
        "p50": percentile(samples, 50),
        "p95": percentile(samples, 95),
        "max": max(samples),
    }


def machine_specs() -> dict[str, str]:
    specs = {
        "OS": f"{platform.system()} {platform.release()} ({platform.version()})",
        "Machine": platform.machine(),
        "Processor": platform.processor() or "unknown",
        "Logical CPU cores": str(os.cpu_count() or "unknown"),
        "Python": platform.python_version(),
    }
    try:
        import psutil  # optional

        specs["Physical CPU cores"] = str(psutil.cpu_count(logical=False) or "unknown")
        specs["Total RAM"] = f"{psutil.virtual_memory().total / 1024**3:.1f} GB"
    except Exception:  # not installed or unsupported platform
        specs["Total RAM"] = "unknown (psutil not installed)"
    return specs


def _verdict(value: float | None, limit: float) -> str:
    if value is None:
        return "not measured"
    return "PASS" if value <= limit else "FAIL"


def format_report(
    *,
    when: dt.datetime,
    specs: dict[str, str],
    base_url: str,
    document: str,
    health_load: Sequence[float],
    documents_load: Sequence[float],
    health_idle: Sequence[float] = (),
    single: dict[str, float | None] | None = None,
    notes: Sequence[str] = (),
) -> str:
    """Markdown section for one run. Input timings are in seconds; output uses milliseconds."""
    single = single or {}
    ms = lambda v: f"{v * 1000:.1f}"  # noqa: E731
    lines = [f"## Run {when.strftime('%Y-%m-%d %H:%M')}", ""]
    lines += ["### Machine", ""] + [f"- {k}: {v}" for k, v in specs.items()] + [""]
    lines += [f"- Base URL: {base_url}", f"- Load document: {document}", ""]
    lines += [
        "### 95th-percentile latency under OCR and LLM load (Req 21.2)",
        "",
        "| Endpoint | Samples | min ms | p50 ms | p95 ms | max ms | Limit | Result |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, data, limit in (
        ("GET /api/health", health_load, HEALTH_LIMIT_S),
        ("GET /api/documents", documents_load, DOCUMENTS_LIMIT_S),
    ):
        if data:
            s = summarize(data)
            lines.append(
                f"| {name} | {s['count']} | {ms(s['min'])} | {ms(s['p50'])} | {ms(s['p95'])} | "
                f"{ms(s['max'])} | {limit:g} s | {_verdict(s['p95'], limit)} |"
            )
        else:
            lines.append(f"| {name} | 0 | - | - | - | - | {limit:g} s | not measured |")
    lines.append("")
    if health_idle:
        s = summarize(health_idle)
        lines += [
            f"Idle `GET /api/health` after processing: {s['count']} samples, p95 {ms(s['p95'])} ms.",
            "",
        ]
    lines += [
        "### Single-shot timings (Req 21.3 to 21.6)",
        "",
        "| Operation | Time ms | Limit | Result |",
        "|---|---|---|---|",
    ]
    for label, key, limit in (
        ("Upload response", "upload", UPLOAD_LIMIT_S),
        ("Search (hybrid)", "search", SEARCH_LIMIT_S),
        ("Delete document", "delete", DELETE_LIMIT_S),
    ):
        v = single.get(key)
        lines.append(f"| {label} | {ms(v) if v is not None else '-'} | {limit:g} s | {_verdict(v, limit)} |")
    lines.append("")
    if notes:
        lines += ["### Notes", ""] + [f"- {n}" for n in notes] + [""]
    return "\n".join(lines)


def append_report(path: Path, section: str) -> None:
    """Append the section; create the file with a title if missing. Earlier runs are kept."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_text(encoding="utf-8").strip():
        with path.open("a", encoding="utf-8", newline="\n") as f:
            f.write("\n" + section.rstrip() + "\n")
    else:
        header = "# Performance record\n\nManual measurements from `backend/scripts/measure_latency.py` (nearest-rank p95).\n\n"
        path.write_text(header + section.rstrip() + "\n", encoding="utf-8", newline="\n")


# --- measurement against a running backend ------------------------------------------------------

def _timed(client: Any, method: str, url: str, **kw: Any) -> tuple[float, Any]:
    t0 = time.perf_counter()
    resp = client.request(method, url, **kw)
    return time.perf_counter() - t0, resp


def run(args: argparse.Namespace) -> int:
    import httpx

    token = os.environ.get("API_AUTH_TOKEN", "").strip()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    doc_path = Path(args.document) if args.document else None
    notes: list[str] = []
    single: dict[str, float | None] = {}
    health_load: list[float] = []
    docs_load: list[float] = []
    health_idle: list[float] = []

    with httpx.Client(base_url=args.base_url, headers=headers, timeout=args.timeout) as c:
        t, r = _timed(c, "GET", "/api/health")
        r.raise_for_status()
        doc_id = None
        status = "none"
        if doc_path is not None:
            with doc_path.open("rb") as fh:
                t, r = _timed(c, "POST", "/api/documents/upload", files={"file": (doc_path.name, fh, "application/pdf")})
            r.raise_for_status()
            single["upload"] = t
            body = r.json()
            doc_id, status = body["id"], body["status"]
            if body.get("duplicate"):
                notes.append("The upload was a duplicate; no new processing started, so no load was applied.")
        else:
            notes.append("No --document given: samples were taken without background OCR and LLM load.")

        # Sample while the document is being processed.
        deadline = time.monotonic() + args.max_wait
        under_load = doc_path is None or status not in TERMINAL
        i = 0
        while len(health_load) < args.samples and time.monotonic() < deadline:
            if doc_id and i % 5 == 0:
                _, rs = _timed(c, "GET", f"/api/documents/{doc_id}")
                status = rs.json().get("status", status)
                if status in TERMINAL:
                    break
            th, _r = _timed(c, "GET", "/api/health")
            td, _r2 = _timed(c, "GET", "/api/documents")
            health_load.append(th)
            docs_load.append(td)
            i += 1
            time.sleep(args.interval)
        if doc_id and len(health_load) < args.samples:
            notes.append(
                f"Processing ended (status {status}) or the wait limit was reached after {len(health_load)} "
                f"of {args.samples} requested samples."
            )

        # Wait for processing to finish so that search can find the document.
        while doc_id and status not in TERMINAL and time.monotonic() < deadline:
            time.sleep(2)
            status = c.get(f"/api/documents/{doc_id}").json().get("status", status)
        if doc_id:
            notes.append(f"Final document status: {status}.")

        for _ in range(min(args.samples, 20)):
            health_idle.append(_timed(c, "GET", "/api/health")[0])
            time.sleep(args.interval)

        t, r = _timed(c, "POST", "/api/search", json={"query": args.search_query, "mode": "hybrid"})
        single["search"] = t if r.status_code == 200 else None
        notes.append(f"Search: HTTP {r.status_code}, {len(r.json()) if r.status_code == 200 else 0} results.")

        if doc_id and not args.keep:
            t, r = _timed(c, "DELETE", f"/api/documents/{doc_id}")
            single["delete"] = t if r.status_code == 204 else None
            notes.append(f"Delete: HTTP {r.status_code}.")

    section = format_report(
        when=dt.datetime.now(),
        specs=machine_specs(),
        base_url=args.base_url,
        document=doc_path.name if doc_path else "none",
        health_load=health_load,
        documents_load=docs_load,
        health_idle=health_idle,
        single=single,
        notes=notes,
    )
    append_report(Path(args.output), section)
    print(section)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--base-url", default="http://127.0.0.1:8000")
    p.add_argument("--document", help="PDF or image to upload to create background OCR and LLM load")
    p.add_argument("--samples", type=int, default=50, help="samples per endpoint under load")
    p.add_argument("--interval", type=float, default=0.2, help="seconds between samples")
    p.add_argument("--timeout", type=float, default=30.0, help="per-request timeout in seconds")
    p.add_argument("--max-wait", type=float, default=600.0, help="seconds to wait for processing")
    p.add_argument("--search-query", default="invoice total")
    p.add_argument("--keep", action="store_true", help="do not delete the uploaded document")
    p.add_argument("--output", default=str(DEFAULT_OUTPUT))
    return p


if __name__ == "__main__":
    sys.exit(run(build_parser().parse_args()))

"""Documentation structure test (tasks 9.3 and 59.5; Req 16.4, 16.5, 16.6, 16.8, 17.6, 20.15)."""

import json
import re
from pathlib import Path

import pytest

from tests.unit.test_phase_gates import _plan, approved_checkpoints

REPO_ROOT = Path(__file__).resolve().parents[3]

SPIKE_NAMES = [
    "environment",
    "paddleocr",
    "pypdfium2-license",
    "pypdfium2-encrypted-pdf",
    "paddleocr-connectivity",
    "display-copy",
    "model-tag",
    "qdrant-mode",
    "embedding",
    "combined-env",
]
SPIKE_DOCS = [f"docs/spikes/{name}.md" for name in SPIKE_NAMES]
# Measurement and smoke records: no Result/Decision heading rule.
EXTRA_SPIKE_DOCS = ["docs/spikes/docker-smoke.md", "docs/spikes/performance.md"]

REQUIRED_DOCS = [
    "README.md",
    "LICENSE",
    "docs/architecture.md",
    "docs/licenses.md",
    "docs/decisions.md",
    "docs/traceability.md",
    "docs/database.md",
    "docs/api.md",
    "docs/evaluation.md",
    "docs/PROJECT_GUIDE.md",
    "docs/spikes/README.md",
    *SPIKE_DOCS,
    *EXTRA_SPIKE_DOCS,
]


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _headings(text: str) -> list[str]:
    return re.findall(r"^#{1,4}[ \t]+(.+?)\s*$", text, re.MULTILINE)


@pytest.mark.parametrize("rel", REQUIRED_DOCS)
def test_required_doc_exists_and_is_not_empty(rel: str) -> None:
    path = REPO_ROOT / rel
    assert path.is_file(), f"{rel} is missing"
    assert path.read_text(encoding="utf-8").strip(), f"{rel} is empty"


def test_every_spike_file_is_non_empty() -> None:
    spikes = sorted((REPO_ROOT / "docs" / "spikes").glob("*.md"))
    expected = {Path(rel).name for rel in ["docs/spikes/README.md", *SPIKE_DOCS, *EXTRA_SPIKE_DOCS]}
    assert expected <= {p.name for p in spikes}
    assert [p.name for p in spikes if not p.read_text(encoding="utf-8").strip()] == []


@pytest.mark.parametrize("rel", SPIKE_DOCS)
def test_spike_has_result_and_decision_headings(rel: str) -> None:
    headings = _headings(_read(rel))
    assert any("Result" in h for h in headings), f"{rel} has no Result heading"
    assert any("Decision" in h for h in headings), f"{rel} has no Decision heading"


def test_readme_links_every_docs_file() -> None:
    readme = _read("README.md")
    linked = {m.split("#")[0] for m in re.findall(r"\]\(([^)\s]+)\)", readme)}
    on_disk = {p.relative_to(REPO_ROOT).as_posix() for p in (REPO_ROOT / "docs").rglob("*.md")}
    missing = sorted(on_disk - linked)
    assert not missing, f"README.md does not link: {missing}"


def test_readme_has_required_sections_and_cloudflare_exception() -> None:
    readme = _read("README.md")
    headings = [h.lower() for h in _headings(readme)]
    for section in ("prerequisites", "installation", "running locally", "documentation index"):
        assert any(h.startswith(section) for h in headings), f"README.md has no {section!r} section"
    # Project description: prose between the title and the first section heading.
    intro = re.split(r"^##[ \t]", readme, maxsplit=1, flags=re.MULTILINE)[0]
    assert len(intro.replace("# DocuMind AI", "").strip()) > 100, "README.md has no project description"
    assert "Req 18.3" in readme and "Cloudflare Tunnel" in readme and "pass through Cloudflare" in readme


_LINK_RE = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)\)")


def _slug(heading: str) -> str:
    text = re.sub(r"[^\w\s-]", "", heading.lower().replace("`", ""))
    return re.sub(r"\s", "-", text.strip())


@pytest.mark.parametrize("rel", ["README.md", "docs/PROJECT_GUIDE.md"])
def test_markdown_links_resolve(rel: str) -> None:
    text = _read(rel)
    base = (REPO_ROOT / rel).parent
    broken: list[str] = []
    for target in _LINK_RE.findall(text):
        if re.match(r"^[a-z][a-z0-9+.-]*:", target):
            continue  # http(s), mailto
        path_part, _, anchor = target.partition("#")
        dest = (base / path_part) if path_part else REPO_ROOT / rel
        if not dest.exists():
            broken.append(target)
        elif anchor and dest.suffix == ".md":
            if anchor not in {_slug(h) for h in _headings(dest.read_text(encoding="utf-8"))}:
                broken.append(target)
    assert not broken, f"{rel} has broken links: {broken}"


def test_license_contains_mit_text() -> None:
    text = " ".join(_read("LICENSE").split())
    assert text.startswith("MIT License")
    assert "Permission is hereby granted, free of charge" in text
    assert 'THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND' in text


def _norm(name: str) -> str:
    return name.strip().lower().replace("_", "-")


def runtime_dependencies() -> list[str]:
    """backend/requirements.txt packages and frontend/package.json `dependencies` (not devDependencies)."""
    names: list[str] = []
    for line in (REPO_ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "-")):
            continue
        names.append(_norm(re.split(r"[=<>!~\[;@ ]", line, maxsplit=1)[0]))
    # utf-8-sig: tolerate a BOM in package.json.
    package = json.loads((REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8-sig"))
    names.extend(_norm(n) for n in package.get("dependencies", {}))
    return names


def test_runtime_dependency_list_is_parsed() -> None:
    deps = runtime_dependencies()
    assert {"fastapi", "torch", "python-multipart", "react", "react-dom", "axios"} <= set(deps)
    assert not any(d.startswith(("-", "http:", "https:")) for d in deps)


def test_licenses_has_a_row_for_every_runtime_dependency() -> None:
    rows = [
        _norm(line.split("|")[1])
        for line in _read("docs/licenses.md").splitlines()
        if line.startswith("|") and line.count("|") > 2
    ]
    missing = [
        dep
        for dep in runtime_dependencies()
        if not any(re.search(rf"(?<![a-z0-9-]){re.escape(dep)}(?![a-z0-9-])", row) for row in rows)
    ]
    assert not missing, f"docs/licenses.md has no row for: {missing}"


def test_licenses_lists_no_agpl_dependency() -> None:
    text = _read("docs/licenses.md")
    # "Not AGPL" is the pypdfium2 note; any other mention is a problem.
    assert not re.search(r"(?<!not )(agpl|affero)", text, re.IGNORECASE)


def test_decisions_approves_every_checkpoint_before_the_current_one() -> None:
    ids = [cp.id for _, cp in sorted(_plan().checkpoints().items())]
    earlier = ids[:-1]  # the last checkpoint is the current one
    assert earlier[:3] == ["10", "20", "29"]
    missing = [cp for cp in earlier if cp not in approved_checkpoints()]
    assert not missing, f"docs/decisions.md lacks an APPROVED line for checkpoints: {missing}"


# --- Phase 8 documentation-content checks (task 60.1) ---


def _deployment_readme() -> str:
    return _read("deployment/README.md")


def test_deployment_readme_documents_tunnel_exception_and_no_inbound_port() -> None:
    """Req 15.5: Tunnel is opt-in, outbound only (no inbound port), with the 18.3 exception and OI-44."""
    text = _deployment_readme()
    assert "Not used by default" in text
    assert "REMOTE_MODE=true" in text
    assert "outbound only" in text and "you open no inbound port" in text
    assert "Req 18.3" in text and "OI-44" in text
    assert "http://127.0.0.1:8000" in text  # only the backend port is tunnelled


def test_deployment_readme_worker_is_forward_only_and_runs_no_ocr_or_llm() -> None:
    """Req 15.9."""
    text = " ".join(_deployment_readme().split())
    worker = text[text.index("Optional forward-only Worker") :]
    assert "thin forwarder" in worker
    assert "must not run OCR or LLM workloads" in worker


def test_cloudflare_is_never_required() -> None:
    """Req 15.14: Worker, Pages and Tunnel are optional; wrangler is documentation-only."""
    text = _deployment_readme()
    assert "Cloudflare is never required" in text
    assert "Req 15.14" in text
    assert "wrangler" in text and "documentation-only" in text
    assert "not a project dependency" in text
    package = json.loads((REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8-sig"))
    declared = {**package.get("dependencies", {}), **package.get("devDependencies", {})}
    assert not any("wrangler" in name or "cloudflare" in name for name in declared)
    requirements = _read("backend/requirements.txt").lower()
    assert "wrangler" not in requirements and "cloudflare" not in requirements


def test_docker_smoke_record_has_date_environment_commands_and_results() -> None:
    """Req 15.13: each run is recorded; the manual steps exist for machines without Docker."""
    text = _read("docs/spikes/docker-smoke.md")
    runs = re.findall(r"^## Run (\d{4}-\d{2}-\d{2}) ", text, re.MULTILINE)
    assert runs, "no dated smoke run section"
    for label in ("- OS:", "- Commands:", "| Step | Result | Detail |"):
        assert label in text, f"docker-smoke.md lacks {label!r}"
    assert "## Manual verification" in text
    assert "PASS" in text

"""Documentation structure test (task 9.3).

Later docs tasks append their files to REQUIRED_DOCS; task 59.5 completes the list.
"""

import re
from pathlib import Path

import pytest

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

REQUIRED_DOCS = [
    "README.md",
    "docs/architecture.md",
    "docs/licenses.md",
    "docs/decisions.md",
    "docs/traceability.md",
    "docs/database.md",
    "docs/api.md",
    "docs/spikes/README.md",
    *SPIKE_DOCS,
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


@pytest.mark.parametrize("rel", SPIKE_DOCS)
def test_spike_has_result_and_decision_headings(rel: str) -> None:
    headings = _headings(_read(rel))
    assert any("Result" in h for h in headings), f"{rel} has no Result heading"
    assert any("Decision" in h for h in headings), f"{rel} has no Decision heading"


def test_readme_links_every_existing_docs_file() -> None:
    readme = _read("README.md")
    missing = [
        rel
        for rel in REQUIRED_DOCS
        if rel.startswith("docs/")
        and not rel.startswith("docs/spikes/")
        and (REPO_ROOT / rel).is_file()
        and rel not in readme
    ]
    assert not missing, f"README.md does not link: {missing}"
    # Spike files are linked through the spikes index.
    assert "docs/spikes/README.md" in readme

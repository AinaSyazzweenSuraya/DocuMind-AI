"""Shared fakes and synthetic data builders (task 12.2, single owner of all fakes).

Later tasks extend this module only. All data is synthetic (OI-04).
No Pillow is available in the venv, so PNG/JPEG bytes are built here with
zlib/struct and a tiny embedded JPEG; nothing binary is committed for them.
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
import time
import zlib
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from app.services.ai.agent import DocumentState, StageDecision
from app.services.ai.classify import ClassificationResult
from app.services.ai.extract import ExtractionOutcome
from app.services.ai.ocr import OcrPageResult
from app.services.ai.rag import RagAnswer
from app.services.ai.retrieve import SearchHit, VectorHit, VectorPoint
from app.services.ai.validate import DuplicateKey, ValidationRuleResult

FIXTURES_DIR = Path(__file__).parent


class FakeStageError(RuntimeError):
    """Injected failure raised by a fake."""


class FakeTimeout(TimeoutError):
    """Injected timeout raised by a fake."""


# --------------------------------------------------------------------------- OCR
class FakeOcrEngine:
    """Scripted per page: an OcrPageResult, an Exception (raised), or ``"timeout"``.

    ``delays`` maps page number to seconds slept before answering.
    Unscripted pages return ``default_text``.
    """

    def __init__(self, script: dict[int, Any] | None = None, *, default_text: str = "synthetic page text",
                 default_confidence: float | None = 0.95, delays: dict[int, float] | None = None) -> None:
        self.script = dict(script or {})
        self.default_text = default_text
        self.default_confidence = default_confidence
        self.delays = dict(delays or {})
        self.calls: list[tuple[Path, int, float]] = []

    def extract_text(self, image_path: Path, page_number: int, timeout_s: float) -> OcrPageResult:
        self.calls.append((Path(image_path), page_number, timeout_s))
        delay = self.delays.get(page_number)
        if delay:
            time.sleep(delay)
        item = self.script.get(page_number)
        if item == "timeout":
            raise FakeTimeout(f"ocr page {page_number} timed out")
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, OcrPageResult):
            return item
        if isinstance(item, str):
            return OcrPageResult(page_number, "succeeded", item, self.default_confidence)
        return OcrPageResult(page_number, "succeeded", self.default_text, self.default_confidence)

    @staticmethod
    def failed(page_number: int, details: str = "ocr failed") -> OcrPageResult:
        return OcrPageResult(page_number, "failed", error_details=details)


# ------------------------------------------------------------------------ Ollama
class FakeOllamaClient:
    """Scripted responses (str/dict) or exceptions, consumed in order; records calls.

    When the script is exhausted the last item repeats (or ``default`` if empty).
    """

    def __init__(self, responses: list[Any] | None = None, *, default: str = "{}",
                 healthy: bool = True) -> None:
        self.responses = list(responses or [])
        self.default = default
        self.healthy = healthy
        self.calls: list[dict[str, Any]] = []
        self._i = 0

    def health(self, timeout_s: float = 2.0) -> bool:
        return self.healthy

    def generate_json(self, prompt: str, timeout_s: float) -> str:
        self.calls.append({"prompt": prompt, "timeout_s": timeout_s})
        if not self.responses:
            return self.default
        item = self.responses[min(self._i, len(self.responses) - 1)]
        self._i += 1
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, (dict, list)):
            return json.dumps(item)
        return item


# ------------------------------------------------------------------ vectors/embed
class InMemoryVectorStore:
    """Cosine-similarity store satisfying VectorStore; ``fail_with`` makes every call raise."""

    def __init__(self, fail_with: BaseException | None = None) -> None:
        self.points: dict[str, VectorPoint] = {}
        self.fail_with = fail_with

    def _check(self) -> None:
        if self.fail_with is not None:
            raise self.fail_with

    def upsert(self, points: list[VectorPoint]) -> None:
        self._check()
        for p in points:
            self.points[p.id] = p

    def search(
        self,
        vector: list[float],
        top_k: int,
        timeout_s: float,
        *,
        document_id: str | None = None,
        exclude_document_ids: Iterable[str] | None = None,
        document_type: str | None = None,
    ) -> list[VectorHit]:
        """Cosine top-k; optional ``document_id``/``document_type`` must-match and ``exclude_document_ids`` must_not filters."""
        self._check()
        excluded = set(exclude_document_ids or ())
        hits = [
            VectorHit(p.id, _cosine(vector, p.vector), dict(p.payload))
            for p in self.points.values()
            if (document_id is None or p.payload.get("document_id") == document_id)
            and (document_type is None or p.payload.get("document_type") == document_type)
            and p.payload.get("document_id") not in excluded
        ]
        hits.sort(key=lambda h: (-h.score, h.id))
        return hits[:top_k]

    def delete_document(self, document_id: str) -> None:
        self._check()
        self.points = {k: p for k, p in self.points.items() if p.payload.get("document_id") != document_id}

    def set_document_type(self, document_id: str, document_type: str) -> None:
        self._check()
        for k, p in list(self.points.items()):
            if p.payload.get("document_id") == document_id:
                self.points[k] = VectorPoint(p.id, p.vector, {**p.payload, "document_type": document_type})


def _cosine(a: list[float], b: list[float]) -> float:
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if na == 0 or nb == 0:
        return 0.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)


class FakeEmbedder:
    """Deterministic hash vectors of length ``dim`` (unit norm); ``fail_with`` raises."""

    def __init__(self, dim: int = 8, fail_with: BaseException | None = None) -> None:
        self._dim = dim
        self.fail_with = fail_with
        self.calls: list[list[str]] = []

    @property
    def dim(self) -> int:
        return self._dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.fail_with is not None:
            raise self.fail_with
        return [self._vec(t) for t in texts]

    def _vec(self, text: str) -> list[float]:
        raw: list[float] = []
        counter = 0
        while len(raw) < self._dim:
            digest = hashlib.sha256(f"{counter}:{text}".encode("utf-8")).digest()
            raw.extend(b / 255.0 - 0.5 for b in digest)
            counter += 1
        raw = raw[: self._dim]
        norm = math.sqrt(sum(x * x for x in raw)) or 1.0
        return [x / norm for x in raw]


# --------------------------------------------------------------- remaining stages
class FakeDuplicateLookup:
    """Reports a duplicate when (document_type, key) was registered via ``add``."""

    def __init__(self, fail_with: BaseException | None = None) -> None:
        self.known: set[tuple[str, tuple[str, ...]]] = set()
        self.fail_with = fail_with
        self.calls: list[tuple[str, str, DuplicateKey]] = []

    def add(self, document_type: str, key: DuplicateKey) -> None:
        self.known.add((document_type, key.values))

    def add_data(self, document_type: str, data: dict) -> None:
        """Register the normalised key built from an earlier document's lenient data."""
        from app.services.ai.validate import build_duplicate_key

        self.add(document_type, build_duplicate_key(document_type, data))

    def has_earlier_duplicate(self, document_id: str, document_type: str, key: DuplicateKey) -> bool:
        self.calls.append((document_id, document_type, key))
        if self.fail_with is not None:
            raise self.fail_with
        return (document_type, key.values) in self.known


class FakeClassifier:
    def __init__(self, result: ClassificationResult | BaseException | None = None) -> None:
        self.result = result or ClassificationResult("invoice", 0.9)
        self.calls: list[tuple[str, float]] = []

    def classify(self, text: str, timeout_s: float) -> ClassificationResult:
        self.calls.append((text, timeout_s))
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


class FakeExtractor:
    def __init__(self, outcome: ExtractionOutcome | BaseException | None = None) -> None:
        self.outcome = outcome or ExtractionOutcome(json.dumps({"total": "10.00"}), {"total": "10.00"}, "succeeded")
        self.calls: list[tuple[str, str, float]] = []

    def extract(self, text: str, document_type: str, timeout_s: float) -> ExtractionOutcome:
        self.calls.append((text, document_type, timeout_s))
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


class FakeValidator:
    def __init__(self, results: list[ValidationRuleResult] | BaseException | None = None) -> None:
        self.results = [ValidationRuleResult("required_fields", True)] if results is None else results
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def validate(self, document_id: str, document_type: str, data: dict[str, Any]) -> list[ValidationRuleResult]:
        self.calls.append((document_id, document_type, data))
        if isinstance(self.results, BaseException):
            raise self.results
        return list(self.results)


class FakeRetriever:
    def __init__(self, hits: list[SearchHit] | None = None, fail_with: BaseException | None = None) -> None:
        self.hits = list(hits or [])
        self.fail_with = fail_with
        self.calls: list[tuple[str, str, int]] = []

    def search(self, query: str, mode: str, top_k: int) -> list[SearchHit]:
        self.calls.append((query, mode, top_k))
        if self.fail_with is not None:
            raise self.fail_with
        return self.hits[:top_k]


class FakeRagGenerator:
    def __init__(self, answer: str = "synthetic answer", fail_with: BaseException | None = None) -> None:
        self.text = answer
        self.fail_with = fail_with
        self.calls: list[tuple[str, list[SearchHit], float]] = []

    def answer(self, question: str, context: list[SearchHit], timeout_s: float) -> RagAnswer:
        self.calls.append((question, context, timeout_s))
        if self.fail_with is not None:
            raise self.fail_with
        return RagAnswer(self.text, list(context))


class FakeWorkflowAgent:
    """Returns scripted decisions in order, else a fixed ``default`` decision."""

    def __init__(self, decisions: list[StageDecision] | None = None,
                 default: StageDecision | None = None) -> None:
        self.decisions = list(decisions or [])
        self.default = default or StageDecision(None)
        self.states: list[DocumentState] = []

    def next_stage(self, state: DocumentState) -> StageDecision:
        self.states.append(state)
        return self.decisions.pop(0) if self.decisions else self.default


# ------------------------------------------------------------- synthetic fixtures
SAMPLE_OCR_TEXT = (
    "ACME SUPPLIES LTD\nINVOICE\nInvoice No: INV-0001\nDate: 2024-01-15\n"
    "Item A  2 x 5.00  10.00\nTotal: 10.00 USD\n"
)

VALID_LENIENT_JSON = '{"invoice_number": "INV-0001", "total": "10.00",}'  # trailing comma, lenient only
VALID_STRICT_JSON = '{"invoice_number": "INV-0001", "total": "10.00"}'
INVALID_JSON = '{"invoice_number": "INV-0001", "total": '  # truncated, invalid in both modes


def make_png_bytes(width: int = 8, height: int = 8, gray: int = 255) -> bytes:
    """Return a valid grayscale PNG; a horizontal gradient when ``gray`` is negative."""
    rows = b""
    for _ in range(height):
        if gray < 0:
            rows += b"\x00" + bytes(int(255 * x / max(width - 1, 1)) for x in range(width))
        else:
            rows += b"\x00" + bytes([gray]) * width

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


# Minimal 1x1 baseline JPEG (synthetic).
_TINY_JPEG_HEX = (
    "ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f14"
    "1d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b0800010001010111"
    "00ffc4001f0000010501010101010100000000000000000102030405060708090a0bffc400b5100002010303020403050504"
    "040000017d01020300041105122131410613516107227114328191a1082342b1c11552d1f02433627282090a161718191a25"
    "262728292a3435363738393a434445464748494a535455565758595a636465666768696a737475767778797a838485868788"
    "898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3"
    "e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffda0008010100003f00fbd0ffd9"
)


def make_jpeg_bytes() -> bytes:
    """Return tiny JPEG-signature bytes (SOI..EOI) for extension/magic-byte tests."""
    return bytes.fromhex(_TINY_JPEG_HEX)


def make_pdf_bytes(pages: int = 1) -> bytes:
    """Return a small valid text PDF with ``pages`` pages (pure Python)."""
    objs: list[bytes] = []
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(pages))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>".encode())
    for i in range(pages):
        content_id = 4 + 2 * i
        objs.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents {content_id} 0 R "
                     f"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>").encode())
        stream = f"BT /F1 12 Tf 20 100 Td (Synthetic page {i + 1}) Tj ET".encode()
        objs.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    out = b"%PDF-1.4\n"
    offsets = []
    for n, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out

def pipeline_stages(
    ocr: Any, classifier: Any | None = None, extractor: Any | None = None, validator: Any | None = None,
    indexer: Any | None = None, embedder: Any | None = None, vector_store: Any | None = None,
) -> Any:
    """Stage bundle for `create_app(stages=...)` in tests that run the real pipeline.

    The classifier defaults to an "unclassified" fake so no test ever reaches a real Ollama. The indexer
    defaults to one built from ``FakeEmbedder`` + ``InMemoryVectorStore`` (exposed as ``embedder`` and
    ``vector_store``); it is built lazily from the app's session factory, so no test loads the real
    embedding model or opens Qdrant.
    """
    from types import SimpleNamespace

    embedder = embedder or FakeEmbedder()
    vector_store = vector_store or InMemoryVectorStore()
    return SimpleNamespace(
        ocr=ocr, classifier=classifier or FakeClassifier(ClassificationResult("unclassified", None)),
        extractor=extractor or FakeExtractor(), validator=validator or FakeValidator(),
        indexer=indexer, embedder=embedder, vector_store=vector_store,
    )

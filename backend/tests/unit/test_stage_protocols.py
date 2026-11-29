"""Each stage Protocol is importable and satisfied structurally by a minimal class (task 12.1)."""

from pathlib import Path

from app.services.ai.agent import DocumentState, StageDecision, WorkflowAgent
from app.services.ai.classify import ClassificationResult, Classifier
from app.services.ai.embed import Embedder
from app.services.ai.extract import ExtractionOutcome, Extractor
from app.services.ai.ocr import OcrEngine, OcrPageResult
from app.services.ai.rag import RagAnswer, RagGenerator
from app.services.ai.retrieve import Retriever, VectorStore
from app.services.ai.validate import DuplicateLookup, Validator


class _Ocr:
    def extract_text(self, image_path: Path, page_number: int, timeout_s: float) -> OcrPageResult:
        return OcrPageResult(page_number=page_number, status="succeeded", text="x")


class _Cls:
    def classify(self, text, timeout_s):
        return ClassificationResult("invoice", 0.9)


class _Ext:
    def extract(self, text, document_type, timeout_s):
        return ExtractionOutcome("{}", {}, "succeeded")


class _Dup:
    def has_earlier_duplicate(self, document_id, document_type, key):
        return False


class _Val:
    def validate(self, document_id, document_type, data):
        return []


class _Emb:
    def embed(self, texts):
        return [[0.0] for _ in texts]

    @property
    def dim(self):
        return 1


class _Vec:
    def upsert(self, points): ...
    def search(self, vector, top_k, timeout_s):
        return []
    def delete_document(self, document_id): ...
    def set_document_type(self, document_id, document_type): ...


class _Ret:
    def search(self, query, mode, top_k):
        return []


class _Rag:
    def answer(self, question, context, timeout_s):
        return RagAnswer("a")


class _Agent:
    def next_stage(self, state):
        return StageDecision(None)


def test_minimal_classes_satisfy_protocols():
    pairs = [
        (_Ocr(), OcrEngine), (_Cls(), Classifier), (_Ext(), Extractor), (_Dup(), DuplicateLookup),
        (_Val(), Validator), (_Emb(), Embedder), (_Vec(), VectorStore), (_Ret(), Retriever),
        (_Rag(), RagGenerator), (_Agent(), WorkflowAgent),
    ]
    for obj, proto in pairs:
        assert isinstance(obj, proto), proto.__name__
    assert _Agent().next_stage(DocumentState("d", "PENDING")).next_stage is None


def test_non_conforming_class_is_rejected():
    assert not isinstance(object(), OcrEngine)

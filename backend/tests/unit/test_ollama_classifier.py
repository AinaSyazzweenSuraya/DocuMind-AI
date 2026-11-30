import pytest

from app.services.ai.classify import ClassificationResult, Classifier, OllamaClassifier
from app.services.ai.ollama_client import LlmUnavailable
from app.services.ai.prompts.registry import PromptRegistry
from tests.fixtures.fakes import FakeOllamaClient


def _make(responses):
    fake = FakeOllamaClient(responses)
    return fake, OllamaClassifier(fake, PromptRegistry(8192))


def test_is_classifier():
    assert isinstance(_make([])[1], Classifier)


@pytest.mark.parametrize("text", ["", "   \n"])
def test_empty_text_skips_llm(text):
    fake, c = _make([])
    assert c.classify(text, 5) == ClassificationResult("unclassified", None)
    assert fake.calls == []


def test_valid_type():
    fake, c = _make([{"document_type": "Invoice", "confidence": 0.876}])
    assert c.classify("INV 1", 7) == ClassificationResult("invoice", 0.88)
    assert len(fake.calls) == 1 and fake.calls[0]["timeout_s"] == 7


@pytest.mark.parametrize("conf,exp", [(1.7, 1.0), (-2, 0.0), ("x", 0.0), (None, 0.0)])
def test_confidence_clamped(conf, exp):
    _, c = _make([{"document_type": "receipt", "confidence": conf}])
    assert c.classify("t", 5).confidence == exp


@pytest.mark.parametrize("dt", ["other", "memo", None, 3])
def test_type_outside_set(dt):
    _, c = _make([{"document_type": dt, "confidence": 0.99}])
    assert c.classify("t", 5) == ClassificationResult("unclassified", None)


def test_repair_path():
    fake, c = _make(["not json", {"document_type": "contract", "confidence": 0.9}])
    assert c.classify("t", 5) == ClassificationResult("contract", 0.9)
    assert len(fake.calls) == 2 and "not a valid JSON" in fake.calls[1]["prompt"]


@pytest.mark.parametrize("bad", ["[1]", "nope"])
def test_unparsable_after_repair_raises(bad):
    fake, c = _make([bad, bad])
    with pytest.raises(LlmUnavailable):
        c.classify("t", 5)
    assert len(fake.calls) == 2


def test_transport_error_propagates():
    _, c = _make([LlmUnavailable()])
    with pytest.raises(LlmUnavailable):
        c.classify("t", 5)

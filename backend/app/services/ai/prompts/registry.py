"""Prompt registry: renders the Jinja2 templates in this folder (design §5.5).

Long OCR text is truncated so that the rendered prompt fits ``num_ctx`` minus an
output budget. The caller receives ``RenderedPrompt.truncation`` (None when the
text fit) and records it in ``error_details`` (OI-24).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence, get_args, get_origin

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from pydantic import BaseModel

from app.schemas.contract import ContractSchema
from app.schemas.invoice import InvoiceSchema
from app.schemas.receipt import ReceiptSchema

PROMPTS_DIR = Path(__file__).resolve().parent

DEFAULT_OUTPUT_BUDGET_TOKENS = 1024
# Conservative estimate for mixed-language OCR text; underestimating the
# characters per token keeps the prompt inside the context window.
CHARS_PER_TOKEN = 3

EXTRACTION_TYPES = ("invoice", "receipt", "contract")

_STRICT_SCHEMAS: dict[str, type[BaseModel]] = {
    "invoice": InvoiceSchema,
    "receipt": ReceiptSchema,
    "contract": ContractSchema,
}


def _item_model(annotation: object) -> type[BaseModel] | None:
    """Return the BaseModel inside a list[Model] (optionally nullable) annotation."""
    for arg in (annotation, *get_args(annotation)):
        if get_origin(arg) is list:
            inner = get_args(arg)[0]
            if isinstance(inner, type) and issubclass(inner, BaseModel):
                return inner
    return None


def field_list(document_type: str) -> str:
    """Prompt field list derived from the strict schema, so it cannot drift."""
    parts: list[str] = []
    for name, info in _STRICT_SCHEMAS[document_type].model_fields.items():
        item = _item_model(info.annotation)
        if item is not None:
            subs = ", ".join(f'"{n}"' for n in item.model_fields)
            parts.append(f'"{name}" (a list of {{{subs}}})')
        elif get_origin(info.annotation) is list:
            parts.append(f'"{name}" (a list of strings)')
        else:
            parts.append(f'"{name}"')
    return ", ".join(parts)


@dataclass(frozen=True)
class Truncation:
    original_chars: int
    kept_chars: int

    def detail(self) -> str:
        return (
            f"OCR text truncated from {self.original_chars} to {self.kept_chars} "
            "characters to fit the model context"
        )


@dataclass(frozen=True)
class RenderedPrompt:
    text: str
    truncation: Truncation | None = None


@dataclass(frozen=True)
class ContextChunk:
    filename: str
    page_number: int
    text: str


class PromptRegistry:
    def __init__(
        self,
        num_ctx: int,
        output_budget: int = DEFAULT_OUTPUT_BUDGET_TOKENS,
        chars_per_token: int = CHARS_PER_TOKEN,
        prompts_dir: Path = PROMPTS_DIR,
    ) -> None:
        if num_ctx <= output_budget:
            raise ValueError("num_ctx must be larger than the output budget")
        self._num_ctx = num_ctx
        self._output_budget = output_budget
        self._chars_per_token = chars_per_token
        self._env = Environment(
            loader=FileSystemLoader(str(prompts_dir)),
            undefined=StrictUndefined,
            autoescape=False,
            keep_trailing_newline=True,
        )

    def _render(self, name: str, **values: object) -> str:
        return self._env.get_template(f"{name}.jinja2").render(**values)

    def _render_with_text(self, name: str, ocr_text: str, **extra: object) -> RenderedPrompt:
        overhead = len(self._render(name, ocr_text="", **extra))
        window = (self._num_ctx - self._output_budget) * self._chars_per_token
        limit = max(window - overhead, 0)
        if len(ocr_text) <= limit:
            return RenderedPrompt(self._render(name, ocr_text=ocr_text, **extra))
        kept = ocr_text[:limit]
        return RenderedPrompt(
            self._render(name, ocr_text=kept, **extra),
            Truncation(original_chars=len(ocr_text), kept_chars=len(kept)),
        )

    def classify(self, ocr_text: str) -> RenderedPrompt:
        return self._render_with_text("classify", ocr_text)

    def extract(self, document_type: str, ocr_text: str) -> RenderedPrompt:
        if document_type not in EXTRACTION_TYPES:
            raise ValueError(f"no extraction prompt for document type {document_type!r}")
        return self._render_with_text(
            f"extract_{document_type}", ocr_text, fields=field_list(document_type)
        )

    def rag_answer(self, question: str, contexts: Sequence[ContextChunk]) -> str:
        """Render the grounded-answer prompt; contexts are numbered from 1."""
        return self._render("rag_answer", question=question, contexts=list(contexts))

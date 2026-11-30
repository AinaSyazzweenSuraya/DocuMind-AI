"""Review request schemas (design 7.4 / 12; Req 8.3, 8.7, 8.12, 8.13)."""
from __future__ import annotations

from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

# Rules that are not about extracted data and can be acknowledged by a reviewer.
NON_DATA_RULES = {"duplicate"}


class Acknowledgement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule: str = Field(min_length=1)
    reason: str = Field(min_length=1)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("reason must not be empty")
        return value


class ReviewSubmission(BaseModel):
    """Body of the review request. ``document_type`` is also accepted as ``document_type_override``."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    reviewer_status: Literal["approved", "corrected"]
    corrected_json: dict | None = None
    document_type: Literal["invoice", "receipt", "contract"] | None = Field(
        default=None, validation_alias=AliasChoices("document_type", "document_type_override")
    )
    acknowledgements: list[Acknowledgement] = Field(default_factory=list)

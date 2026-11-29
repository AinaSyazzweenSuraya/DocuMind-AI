"""Data access for ``validation_results`` (design 8.2, 7). Callers own commit/rollback."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Iterable, Mapping

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.models.validation_result import ValidationResult


def replace_for_document(session: Session, document_id: str, results: Iterable[Mapping[str, str]]) -> list[ValidationResult]:
    """Replace the document's rows with ``results`` (dicts with validation_rule, result, details).

    The delete and the inserts run in one SAVEPOINT: if any insert fails (for example a CHECK
    violation), the old rows are restored and the error is re-raised. The caller commits.
    """
    now = datetime.now(timezone.utc)
    rows: list[ValidationResult] = []
    with session.begin_nested():
        session.execute(delete(ValidationResult).where(ValidationResult.document_id == document_id))
        session.expire_all()
        for r in results:
            row = ValidationResult(
                id=str(uuid.uuid4()),
                document_id=document_id,
                validation_rule=r["validation_rule"],
                result=r["result"],
                details=r["details"],
                created_at=now,
            )
            session.add(row)
            rows.append(row)
        session.flush()
    return rows


def list_by_document(session: Session, document_id: str) -> list[ValidationResult]:
    """Rows in insertion order."""
    return list(
        session.scalars(
            select(ValidationResult)
            .where(ValidationResult.document_id == document_id)
            .order_by(text("validation_results.rowid"))
            .execution_options(populate_existing=True)
        )
    )
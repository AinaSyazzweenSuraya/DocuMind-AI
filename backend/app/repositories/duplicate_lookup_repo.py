"""SqlDuplicateLookup: DuplicateLookup adapter over the database (design 7.2.1, Req 7.4, 7.9).

Only Documents of the same type uploaded EARLIER (ordered by ``(uploaded_at, id)``) are considered,
so the later Document is flagged and the result is deterministic on unchanged data. Read-only.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import and_, or_, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import session_scope
from app.models.document import Document
from app.models.extraction_record import ExtractionRecord
from app.models.review_record import ReviewRecord
from app.services.ai.validate import DuplicateKey, DuplicateKeyError, build_duplicate_key


def _effective_json(session: Session, document_id: str) -> dict[str, Any] | None:
    """Latest non-null review corrected_json, else latest non-null extraction extracted_json."""
    review = session.scalars(
        select(ReviewRecord.corrected_json)
        .where(ReviewRecord.document_id == document_id, ReviewRecord.corrected_json.is_not(None))
        .order_by(ReviewRecord.reviewed_at.desc(), text("review_records.rowid DESC"))
        .limit(1)
    ).first()
    if isinstance(review, dict):
        return review
    ext = session.scalars(
        select(ExtractionRecord.extracted_json)
        .where(ExtractionRecord.document_id == document_id, ExtractionRecord.extracted_json.is_not(None))
        .order_by(ExtractionRecord.created_at.desc(), text("extraction_records.rowid DESC"))
        .limit(1)
    ).first()
    return ext if isinstance(ext, dict) else None


class SqlDuplicateLookup:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._factory = session_factory

    def has_earlier_duplicate(self, document_id: str, document_type: str, key: DuplicateKey) -> bool:
        with session_scope(self._factory) as s:
            me = s.get(Document, document_id)
            if me is None:
                return False
            earlier = s.scalars(
                select(Document.id).where(
                    Document.document_type == document_type,
                    Document.id != document_id,
                    or_(
                        Document.uploaded_at < me.uploaded_at,
                        and_(Document.uploaded_at == me.uploaded_at, Document.id < me.id),
                    ),
                )
            ).all()
            for other_id in earlier:
                data = _effective_json(s, other_id)
                if data is None:
                    continue
                try:
                    other = build_duplicate_key(document_type, data)
                except DuplicateKeyError:
                    continue
                if other == key:
                    return True
        return False

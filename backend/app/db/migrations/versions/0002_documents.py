"""Create the documents table (design 8.2, 8.3).

Revision ID: 0002_documents
Revises: 0001_baseline
Create Date: 2025-01-02 00:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_documents"
down_revision: Union[str, Sequence[str], None] = "0001_baseline"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("original_filename", sa.String(), nullable=False),
        sa.Column("file_path", sa.String(), nullable=False),
        sa.Column("file_hash", sa.String(), nullable=False),
        sa.Column("mime_type", sa.String(), nullable=False),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(), nullable=False, server_default="PENDING"),
        sa.Column("document_type", sa.String(), nullable=True),
        sa.Column("classification_confidence", sa.Float(), nullable=True),
        sa.Column("failed_stage", sa.String(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("review_reason", sa.String(), nullable=True),
        sa.Column("escalated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("index_status", sa.String(), nullable=False, server_default="not_indexed"),
        sa.Column("uploaded_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_documents"),
        sa.CheckConstraint("file_size > 0", name="ck_documents_file_size_positive"),
        sa.CheckConstraint(
            "status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED', 'NEEDS_REVIEW', 'APPROVED')",
            name="ck_documents_status",
        ),
        sa.CheckConstraint(
            "document_type IS NULL OR document_type IN ('invoice', 'receipt', 'contract', 'unclassified')",
            name="ck_documents_document_type",
        ),
        sa.CheckConstraint(
            "classification_confidence IS NULL OR classification_confidence BETWEEN 0 AND 1",
            name="ck_documents_classification_confidence",
        ),
        sa.CheckConstraint(
            "failed_stage IS NULL OR failed_stage IN "
            "('preprocessing', 'ocr', 'indexing', 'classification', 'extraction', 'validation')",
            name="ck_documents_failed_stage",
        ),
        sa.CheckConstraint(
            "review_reason IS NULL OR review_reason IN "
            "('low_confidence', 'unclassified', 'empty_text', 'extraction_invalid', 'validation_failed')",
            name="ck_documents_review_reason",
        ),
        sa.CheckConstraint("escalated IN (0, 1)", name="ck_documents_escalated"),
        sa.CheckConstraint(
            "index_status IN ('not_indexed', 'indexed', 'failed')", name="ck_documents_index_status"
        ),
        sa.CheckConstraint(
            "status <> 'FAILED' OR (failed_stage IS NOT NULL AND last_error IS NOT NULL AND review_reason IS NULL)",
            name="ck_documents_failed_consistency",
        ),
        sa.CheckConstraint(
            "status <> 'NEEDS_REVIEW' OR "
            "(review_reason IS NOT NULL AND failed_stage IS NULL AND last_error IS NULL)",
            name="ck_documents_needs_review_consistency",
        ),
    )
    op.create_index("ux_documents_file_hash", "documents", ["file_hash"], unique=True)
    op.create_index("ix_documents_status", "documents", ["status"])
    op.create_index("ix_documents_uploaded_at", "documents", ["uploaded_at"])


def downgrade() -> None:
    op.drop_index("ix_documents_uploaded_at", table_name="documents")
    op.drop_index("ix_documents_status", table_name="documents")
    op.drop_index("ux_documents_file_hash", table_name="documents")
    op.drop_table("documents")

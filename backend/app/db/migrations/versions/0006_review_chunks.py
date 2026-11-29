"""Create review_records and document_chunks (design 8.2).

Revision ID: 0006_review_chunks
Revises: 0005_extraction_validation
Create Date: 2025-01-06 00:00:00
"""
from typing import Sequence, Union
import sqlalchemy as sa
from alembic import op
revision: str = "0006_review_chunks"
down_revision: Union[str, Sequence[str], None] = "0005_extraction_validation"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None
def upgrade() -> None:
    op.create_table(
        "review_records",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("document_id", sa.String(), nullable=False),
        sa.Column("reviewer_status", sa.String(), nullable=False),
        sa.Column("corrected_json", sa.JSON(), nullable=True),
        sa.Column("document_type_override", sa.String(), nullable=True),
        sa.Column("acknowledgements", sa.JSON(), nullable=True),
        sa.Column("reviewer_id", sa.String(), nullable=True),
        sa.Column("reviewed_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_review_records"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], name="fk_review_records_document_id", ondelete="CASCADE"
        ),
        sa.CheckConstraint("reviewer_status IN ('approved', 'corrected')", name="ck_review_records_reviewer_status"),
        sa.CheckConstraint(
            "document_type_override IN ('invoice', 'receipt', 'contract')", name="ck_review_records_document_type_override"
        ),
    )
    op.create_index("ix_review_records_document_id", "review_records", ["document_id"])
    op.create_table(
        "document_chunks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("document_id", sa.String(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("chunk_text", sa.Text(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_document_chunks"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], name="fk_document_chunks_document_id", ondelete="CASCADE"
        ),
        sa.CheckConstraint("page_number >= 1", name="ck_document_chunks_page_number"),
        sa.CheckConstraint("length(chunk_text) >= 1", name="ck_document_chunks_chunk_text_length"),
        sa.CheckConstraint("chunk_index >= 0", name="ck_document_chunks_chunk_index"),
        sa.UniqueConstraint("document_id", "chunk_index", name="uq_document_chunks_document_chunk_index"),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_document_chunks_document_id", "document_chunks", ["document_id"])
def downgrade() -> None:
    op.drop_index("ix_document_chunks_document_id", table_name="document_chunks")
    op.drop_table("document_chunks")
    op.drop_index("ix_review_records_document_id", table_name="review_records")
    op.drop_table("review_records")
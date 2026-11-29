"""Create ocr_results (design 8.2).

Revision ID: 0004_ocr_results
Revises: 0003_jobs_audit
Create Date: 2025-01-04 00:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004_ocr_results"
down_revision: Union[str, Sequence[str], None] = "0003_jobs_audit"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ocr_results",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("document_id", sa.String(), nullable=False),
        sa.Column("extracted_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("ocr_engine", sa.String(), nullable=False),
        sa.Column("processing_time_ms", sa.Integer(), nullable=True),
        sa.Column("bounding_boxes", sa.JSON(), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("error_details", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_ocr_results"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], name="fk_ocr_results_document_id", ondelete="CASCADE"
        ),
        sa.CheckConstraint("page_number >= 1", name="ck_ocr_results_page_number"),
        sa.CheckConstraint("status IN ('completed', 'failed')", name="ck_ocr_results_status"),
        sa.UniqueConstraint("document_id", "page_number", name="uq_ocr_results_document_page"),
    )
    op.create_index("ix_ocr_results_document_id", "ocr_results", ["document_id"])


def downgrade() -> None:
    op.drop_index("ix_ocr_results_document_id", table_name="ocr_results")
    op.drop_table("ocr_results")

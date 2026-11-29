"""Create extraction_records and validation_results (design 8.2).

Revision ID: 0005_extraction_validation
Revises: 0004_ocr_results
Create Date: 2025-01-05 00:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005_extraction_validation"
down_revision: Union[str, Sequence[str], None] = "0004_ocr_results"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "extraction_records",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("document_id", sa.String(), nullable=False),
        sa.Column("document_type", sa.String(), nullable=False),
        sa.Column("extracted_json", sa.JSON(), nullable=True),
        sa.Column("raw_output", sa.Text(), nullable=True),
        sa.Column("extraction_model", sa.String(), nullable=False),
        sa.Column("extraction_status", sa.String(), nullable=False),
        sa.Column("error_details", sa.Text(), nullable=True),
        sa.Column("field_confidence", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_extraction_records"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], name="fk_extraction_records_document_id", ondelete="CASCADE"
        ),
        sa.CheckConstraint(
            "extraction_status IN ('succeeded', 'invalid', 'failed')", name="ck_extraction_records_extraction_status"
        ),
    )
    op.create_index(
        "ix_extraction_records_document_id_created_at", "extraction_records", ["document_id", "created_at"]
    )
    op.create_table(
        "validation_results",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("document_id", sa.String(), nullable=False),
        sa.Column("validation_rule", sa.String(), nullable=False),
        sa.Column("result", sa.String(), nullable=False),
        sa.Column("details", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_validation_results"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], name="fk_validation_results_document_id", ondelete="CASCADE"
        ),
        sa.CheckConstraint("result IN ('pass', 'fail')", name="ck_validation_results_result"),
        sa.CheckConstraint("length(details) <= 1000", name="ck_validation_results_details_length"),
    )
    op.create_index(
        "ix_validation_results_document_id_validation_rule", "validation_results", ["document_id", "validation_rule"]
    )


def downgrade() -> None:
    op.drop_index("ix_validation_results_document_id_validation_rule", table_name="validation_results")
    op.drop_table("validation_results")
    op.drop_index("ix_extraction_records_document_id_created_at", table_name="extraction_records")
    op.drop_table("extraction_records")
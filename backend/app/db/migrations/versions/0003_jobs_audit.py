"""Create processing_jobs and audit_log (design 8.3).
Revision ID: 0003_jobs_audit
Revises: 0002_documents
Create Date: 2025-01-03 00:00:00
"""
from typing import Sequence, Union
import sqlalchemy as sa
from alembic import op
revision: str = "0003_jobs_audit"
down_revision: Union[str, Sequence[str], None] = "0002_documents"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None
def upgrade() -> None:
    op.create_table(
        "processing_jobs",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("document_id", sa.String(), nullable=False),
        sa.Column("job_type", sa.String(), nullable=False, server_default="pipeline"),
        sa.Column("start_stage", sa.String(), nullable=False),
        sa.Column("current_stage", sa.String(), nullable=True),
        sa.Column("status", sa.String(), nullable=False, server_default="queued"),
        sa.Column("stage_progress", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_details", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("started_at", sa.String(), nullable=True),
        sa.Column("heartbeat_at", sa.String(), nullable=True),
        sa.Column("deadline_at", sa.String(), nullable=True),
        sa.Column("finished_at", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_processing_jobs"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], name="fk_processing_jobs_document_id", ondelete="CASCADE"
        ),
        sa.CheckConstraint("job_type IN ('pipeline')", name="ck_processing_jobs_job_type"),
        sa.CheckConstraint("start_stage IN ('preprocessing', 'extraction')", name="ck_processing_jobs_start_stage"),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed')", name="ck_processing_jobs_status"
        ),
        sa.CheckConstraint("attempt >= 0", name="ck_processing_jobs_attempt"),
    )
    op.create_index("ix_processing_jobs_document_id", "processing_jobs", ["document_id", "created_at"])
    op.create_index("ix_processing_jobs_status", "processing_jobs", ["status"])
    op.execute(
        "CREATE UNIQUE INDEX ux_jobs_active ON processing_jobs(document_id) "
        "WHERE status IN ('queued','running')"
    )
    op.create_table(
        "audit_log",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("document_id", sa.String(), nullable=False),
        sa.Column("job_id", sa.String(), nullable=True),
        sa.Column("previous_state", sa.String(), nullable=False),
        sa.Column("new_state", sa.String(), nullable=False),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("review_reason", sa.String(), nullable=True),
        sa.Column("failed_stage", sa.String(), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_audit_log"),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], name="fk_audit_log_document_id", ondelete="CASCADE"),
    )
    op.create_index("ix_audit_log_document_id", "audit_log", ["document_id", "created_at"])
def downgrade() -> None:
    op.drop_index("ix_audit_log_document_id", table_name="audit_log")
    op.drop_table("audit_log")
    op.execute("DROP INDEX ux_jobs_active")
    op.drop_index("ix_processing_jobs_status", table_name="processing_jobs")
    op.drop_index("ix_processing_jobs_document_id", table_name="processing_jobs")
    op.drop_table("processing_jobs")

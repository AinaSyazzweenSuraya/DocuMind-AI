"""Widen processing_jobs.start_stage CHECK to every pipeline stage (task 16.7, design 3.5.1).

Retry starts a job at the stored ``failed_stage``, which can be any stage name.

Revision ID: 0007_job_start_stages
Revises: 0006_review_chunks
Create Date: 2025-01-07 00:00:00
"""
from typing import Sequence, Union
from alembic import op
revision: str = "0007_job_start_stages"
down_revision: Union[str, Sequence[str], None] = "0006_review_chunks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None
_NEW = "start_stage IN ('preprocessing', 'ocr', 'indexing', 'classification', 'extraction', 'validation')"
_OLD = "start_stage IN ('preprocessing', 'extraction')"
_ACTIVE_INDEX = (
    "CREATE UNIQUE INDEX ux_jobs_active ON processing_jobs(document_id) "
    "WHERE status IN ('queued','running')"
)
def _replace_check(expr: str) -> None:
    # The partial index is dropped and recreated by explicit SQL so batch table rebuild cannot lose its WHERE.
    op.execute("DROP INDEX ux_jobs_active")
    with op.batch_alter_table("processing_jobs") as batch:
        batch.drop_constraint("ck_processing_jobs_start_stage", type_="check")
        batch.create_check_constraint("ck_processing_jobs_start_stage", expr)
    op.execute(_ACTIVE_INDEX)
def upgrade() -> None:
    _replace_check(_NEW)
def downgrade() -> None:
    op.execute("DELETE FROM processing_jobs WHERE start_stage NOT IN ('preprocessing', 'extraction')")
    _replace_check(_OLD)

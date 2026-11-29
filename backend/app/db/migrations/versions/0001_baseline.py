"""Empty baseline; tables arrive in later migrations (one migration per change).

Revision ID: 0001_baseline
Revises:
Create Date: 2025-01-01 00:00:00
"""
from typing import Sequence, Union

revision: str = "0001_baseline"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

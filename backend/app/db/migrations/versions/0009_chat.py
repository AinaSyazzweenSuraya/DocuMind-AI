"""Create chat_conversations, chat_messages and chat_citations (task 44.1, design 8.3).

Revision ID: 0009_chat
Revises: 0008_chunks_fts
Create Date: 2025-01-09 00:00:00
"""
from typing import Sequence, Union
import sqlalchemy as sa
from alembic import op
revision: str = "0009_chat"
down_revision: Union[str, Sequence[str], None] = "0008_chunks_fts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None
def upgrade() -> None:
    op.create_table(
        "chat_conversations",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_chat_conversations"),
    )
    op.create_table(
        "chat_messages",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("conversation_id", sa.String(), nullable=False),
        sa.Column("role", sa.String(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_chat_messages"),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["chat_conversations.id"], name="fk_chat_messages_conversation_id", ondelete="CASCADE"
        ),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="ck_chat_messages_role"),
    )
    op.create_index("ix_chat_messages_conversation_id_created_at", "chat_messages", ["conversation_id", "created_at"])
    op.create_table(
        "chat_citations",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("message_id", sa.String(), nullable=False),
        sa.Column("document_id", sa.String(), nullable=False),
        sa.Column("original_filename", sa.String(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_chat_citations"),
        sa.ForeignKeyConstraint(
            ["message_id"], ["chat_messages.id"], name="fk_chat_citations_message_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.id"], name="fk_chat_citations_document_id", ondelete="CASCADE"
        ),
        sa.CheckConstraint("page_number >= 1", name="ck_chat_citations_page_number"),
    )
    op.create_index("ix_chat_citations_message_id", "chat_citations", ["message_id"])
    op.create_index("ix_chat_citations_document_id", "chat_citations", ["document_id"])
def downgrade() -> None:
    op.drop_index("ix_chat_citations_document_id", table_name="chat_citations")
    op.drop_index("ix_chat_citations_message_id", table_name="chat_citations")
    op.drop_table("chat_citations")
    op.drop_index("ix_chat_messages_conversation_id_created_at", table_name="chat_messages")
    op.drop_table("chat_messages")
    op.drop_table("chat_conversations")

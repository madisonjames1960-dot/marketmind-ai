"""phase 4 academy: sources, chunks with pgvector search, strategy specs

Revision ID: 0005
Revises: 0004
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: Union[str, Sequence[str], None] = "0004"
branch_labels = None
depends_on = None

EMBED_DIM = 768


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "academy_sources",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("url", sa.String(500)),
        sa.Column("author", sa.String(200)),
        sa.Column("filename", sa.String(255)),
        sa.Column("size_bytes", sa.Integer()),
        sa.Column("blob_url", sa.String(1000)),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("step", sa.String(120)),
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(600)),
        sa.Column("text", sa.Text()),
        sa.Column("text_source", sa.String(40)),
        sa.Column("meta", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"),
        sa.Column("notes", postgresql.JSONB(astext_type=sa.Text())),
        sa.Column("notes_by", sa.String(80)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('youtube','pdf','text','csv','note')", name="ck_academy_kind"),
        sa.CheckConstraint("status IN ('queued','reading','analysing','indexing','ready','needs_transcript','failed')", name="ck_academy_status"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_academy_sources_user_time", "academy_sources", ["user_id", "created_at"])

    op.create_table(
        "academy_chunks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("location", sa.String(40)),
        sa.Column("seconds", sa.Integer()),
        sa.Column("page", sa.Integer()),
        sa.Column("embedded", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.ForeignKeyConstraint(["source_id"], ["academy_sources.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_academy_chunks_source_seq", "academy_chunks", ["source_id", "seq"], unique=True)
    op.create_index("ix_academy_chunks_user", "academy_chunks", ["user_id"])
    # Search vector (pgvector) and word-search column (Postgres full text).
    op.execute(f"ALTER TABLE academy_chunks ADD COLUMN embedding vector({EMBED_DIM})")
    op.execute("ALTER TABLE academy_chunks ADD COLUMN tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED")
    op.execute("CREATE INDEX ix_academy_chunks_tsv ON academy_chunks USING gin (tsv)")
    op.execute("CREATE INDEX ix_academy_chunks_embedding ON academy_chunks USING hnsw (embedding vector_cosine_ops)")

    op.create_table(
        "strategy_specs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("source_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("fields", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("edited_fields", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="[]"),
        sa.Column("completeness_pct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(20), nullable=False, server_default="research_only"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('research_only')", name="ck_strategy_status"),
        sa.ForeignKeyConstraint(["source_id"], ["academy_sources.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_strategy_specs_user", "strategy_specs", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_strategy_specs_user", table_name="strategy_specs")
    op.drop_table("strategy_specs")
    op.drop_table("academy_chunks")
    op.drop_index("ix_academy_sources_user_time", table_name="academy_sources")
    op.drop_table("academy_sources")
    # The vector extension is left installed: other data may use it and removing it is not needed.

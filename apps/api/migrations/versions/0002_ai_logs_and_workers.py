"""AI logs (LLM calls, Ask-the-data SQL, removed sentences) and worker heartbeats

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _job_fk() -> sa.Column:
    return sa.Column(
        "job_id",
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("app.jobs.id", ondelete="CASCADE", name=None),
        nullable=True,
    )


def _created() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    )


def upgrade() -> None:
    op.create_table(
        "llm_calls",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        _job_fk(),
        sa.Column("purpose", sa.String(50), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cache_read_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cache_write_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Integer()),
        sa.Column("stop_reason", sa.String(30)),
        _created(),
        sa.PrimaryKeyConstraint("id", name="pk_llm_calls"),
        schema="app",
    )
    op.create_index("ix_llm_calls_created_at", "llm_calls", ["created_at"], schema="app")
    op.create_index("ix_llm_calls_job_id", "llm_calls", ["job_id"], schema="app")

    op.create_table(
        "ask_queries",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        _job_fk(),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("app.users.id", ondelete="SET NULL")),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("sql_proposed", sa.Text()),
        sa.Column("sql_ran", sa.Text()),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("rows", sa.Integer()),
        sa.Column("truncated", sa.Boolean()),
        sa.Column("elapsed_ms", sa.Integer()),
        sa.Column("credits_est", sa.Numeric(12, 6)),
        sa.Column("query_id", sa.String(100)),
        sa.Column("backend", sa.String(20)),
        sa.Column("error", sa.Text()),
        _created(),
        sa.PrimaryKeyConstraint("id", name="pk_ask_queries"),
        schema="app",
    )
    op.create_index("ix_ask_queries_created_at", "ask_queries", ["created_at"], schema="app")

    op.create_table(
        "ai_removals",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        _job_fk(),
        sa.Column("kind", sa.String(20), nullable=False),  # brief | ask_answer
        sa.Column("npi", sa.String(10)),
        sa.Column("section", sa.String(30)),
        sa.Column("sentence", sa.Text(), nullable=False),
        sa.Column("reason", sa.String(100), nullable=False),
        sa.Column("detail", sa.Text()),
        _created(),
        sa.PrimaryKeyConstraint("id", name="pk_ai_removals"),
        schema="app",
    )
    op.create_index("ix_ai_removals_created_at", "ai_removals", ["created_at"], schema="app")

    op.create_table(
        "workers",
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("kinds", postgresql.ARRAY(sa.String(50)), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "info", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.PrimaryKeyConstraint("name", name="pk_workers"),
        schema="app",
    )


def downgrade() -> None:
    op.drop_table("workers", schema="app")
    op.drop_table("ai_removals", schema="app")
    op.drop_table("ask_queries", schema="app")
    op.drop_table("llm_calls", schema="app")

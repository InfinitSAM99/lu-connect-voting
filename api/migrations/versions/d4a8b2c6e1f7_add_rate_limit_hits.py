"""add rate_limit_hits

Revision ID: d4a8b2c6e1f7
Revises: c2d9f6a1b8e3
"""
from alembic import op
import sqlalchemy as sa

revision = "d4a8b2c6e1f7"
down_revision = "c2d9f6a1b8e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rate_limit_hits",
        sa.Column("scope", sa.String(40), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("hits", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("scope", "key_hash", "window_start"),
        sa.CheckConstraint("hits >= 1", name="ck_rate_limit_hits_positive"),
    )
    op.create_index("ix_rate_limit_window", "rate_limit_hits", ["window_start"])


def downgrade() -> None:
    op.drop_index("ix_rate_limit_window", table_name="rate_limit_hits")
    op.drop_table("rate_limit_hits")

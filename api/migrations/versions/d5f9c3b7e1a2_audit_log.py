"""audit log: append-only record of admin actions, per university

Who did what and when (no secrets, no student data). Append-only by trigger
and by grants (lu_app can only insert and read), under row level security.

Revision ID: d5f9c3b7e1a2
Revises: c4e8b2a6d0f1
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "d5f9c3b7e1a2"
down_revision = "c4e8b2a6d0f1"
branch_labels = None
depends_on = None

_TENANT = "NULLIF(current_setting('app.university_id', true), '')::uuid"


def upgrade() -> None:
    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("university_id", sa.Uuid(), nullable=False),
        sa.Column("election_id", sa.Uuid(), nullable=True),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("detail", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"),
                  nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["university_id"], ["universities.id"],
                                ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_log_university_id_id", "audit_log",
                    ["university_id", sa.text("id DESC")])
    op.execute(
        "CREATE TRIGGER trg_audit_log_append_only "
        "BEFORE UPDATE OR DELETE ON audit_log "
        "FOR EACH ROW EXECUTE FUNCTION forbid_append_only_change()"
    )
    op.execute("ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON audit_log "
        f"USING (university_id = {_TENANT}) WITH CHECK (university_id = {_TENANT})"
    )
    op.execute("""
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lu_app') THEN
            GRANT SELECT, INSERT ON audit_log TO lu_app;
          END IF;
        END $$
    """)


def downgrade() -> None:
    op.drop_table("audit_log")

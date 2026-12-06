"""election results: stored, append-only, signed by trustees

A tally result (totals only) is submitted by the founding admin and checked
against what the server knows (ballot count, fingerprint, positions and
candidates). Trustees sign its digest (kind 'result'); certification needs
two. Results are append-only and under row level security.

Revision ID: c4e8b2a6d0f1
Revises: b3d7a1f5c9e2
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "c4e8b2a6d0f1"
down_revision = "b3d7a1f5c9e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Replace the kind check (whatever it was called) with one that allows 'result'.
    op.execute("""
    DO $$
    DECLARE c record;
    BEGIN
      FOR c IN SELECT conname FROM pg_constraint
               WHERE conrelid = 'trustee_signatures'::regclass AND contype = 'c'
                 AND pg_get_constraintdef(oid) ILIKE '%kind%' LOOP
        EXECUTE format('ALTER TABLE trustee_signatures DROP CONSTRAINT %I', c.conname);
      END LOOP;
    END $$
    """)
    op.execute(
        "ALTER TABLE trustee_signatures ADD CONSTRAINT ck_trustee_signature_kind "
        "CHECK (kind IN ('key', 'close', 'result'))"
    )

    op.execute("""
    CREATE FUNCTION forbid_append_only_change() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
    END $$
    """)

    op.create_table(
        "election_results",
        sa.Column("election_id", sa.Uuid(), nullable=False),
        sa.Column("digest", sa.Text(), nullable=False),
        sa.Column("result", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["election_id"], ["elections.id"],
                                ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("election_id", "digest"),
    )
    op.execute(
        "CREATE TRIGGER trg_election_results_append_only "
        "BEFORE UPDATE OR DELETE ON election_results "
        "FOR EACH ROW EXECUTE FUNCTION forbid_append_only_change()"
    )
    op.execute("ALTER TABLE election_results ENABLE ROW LEVEL SECURITY")
    expr = "election_id IN (SELECT id FROM elections)"
    op.execute(
        f"CREATE POLICY tenant_isolation ON election_results "
        f"USING ({expr}) WITH CHECK ({expr})"
    )
    op.execute("""
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lu_app') THEN
            GRANT SELECT, INSERT ON election_results TO lu_app;
          END IF;
        END $$
    """)


def downgrade() -> None:
    op.drop_table("election_results")
    op.execute("DROP FUNCTION forbid_append_only_change()")
    op.execute("DELETE FROM trustee_signatures WHERE kind = 'result'")
    op.execute("ALTER TABLE trustee_signatures DROP CONSTRAINT ck_trustee_signature_kind")
    op.execute(
        "ALTER TABLE trustee_signatures ADD CONSTRAINT ck_trustee_signature_kind "
        "CHECK (kind IN ('key', 'close'))"
    )

"""trustee signatures and trustee signing keys on the election key

Two trustees must sign the election key fingerprint before voting can open,
and signatures over the observer fingerprint at close are stored and
published. Signatures are append-only and under row level security.

Revision ID: b3d7a1f5c9e2
Revises: a4f7c1d9e3b6
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "b3d7a1f5c9e2"
down_revision = "a4f7c1d9e3b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("election_keys", sa.Column("ceremony", sa.Text(), nullable=True))
    op.add_column("election_keys", sa.Column(
        "trustee_signing_keys", postgresql.JSONB(), nullable=True))

    op.create_table(
        "trustee_signatures",
        sa.Column("election_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("trustee", sa.SmallInteger(), nullable=False),
        sa.Column("subject", sa.String(64), nullable=False),
        sa.Column("signature", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["election_id"], ["elections.id"],
                                ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("election_id", "kind", "trustee", "subject"),
        sa.CheckConstraint("kind IN ('key', 'close')",
                           name="ck_trustee_signature_kind"),
        sa.CheckConstraint("trustee BETWEEN 1 AND 3",
                           name="ck_trustee_signature_trustee"),
    )

    op.execute("""
    CREATE FUNCTION forbid_signature_change() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'trustee signatures are append-only';
    END $$
    """)
    op.execute(
        "CREATE TRIGGER trg_trustee_signatures_append_only "
        "BEFORE UPDATE OR DELETE ON trustee_signatures "
        "FOR EACH ROW EXECUTE FUNCTION forbid_signature_change()"
    )

    op.execute("ALTER TABLE trustee_signatures ENABLE ROW LEVEL SECURITY")
    expr = "election_id IN (SELECT id FROM elections)"
    op.execute(
        f"CREATE POLICY tenant_isolation ON trustee_signatures "
        f"USING ({expr}) WITH CHECK ({expr})"
    )
    op.execute("""
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lu_app') THEN
            GRANT SELECT, INSERT ON trustee_signatures TO lu_app;
          END IF;
        END $$
    """)


def downgrade() -> None:
    op.drop_table("trustee_signatures")
    op.execute("DROP FUNCTION forbid_signature_change()")
    op.drop_column("election_keys", "trustee_signing_keys")
    op.drop_column("election_keys", "ceremony")

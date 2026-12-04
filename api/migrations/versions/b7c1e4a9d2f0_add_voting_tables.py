"""add voting tables

Revision ID: b7c1e4a9d2f0
Revises: 5dbf6ead3d27
"""
from alembic import op
import sqlalchemy as sa

revision = "b7c1e4a9d2f0"
down_revision = "5dbf6ead3d27"
branch_labels = None
depends_on = None


def _election_fk():
    return sa.ForeignKeyConstraint(["election_id"], ["elections.id"], ondelete="RESTRICT")


def upgrade() -> None:
    op.create_table(
        "election_keys",
        sa.Column("election_id", sa.Uuid(), nullable=False),
        sa.Column("public_key", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("tested_at", sa.DateTime(timezone=True), nullable=True),
        _election_fk(),
        sa.PrimaryKeyConstraint("election_id"),
    )
    op.create_table(
        "voter_participation",
        sa.Column("election_id", sa.Uuid(), nullable=False),
        sa.Column("member_id", sa.Uuid(), nullable=False),
        _election_fk(),
        sa.ForeignKeyConstraint(["member_id"], ["university_members.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("election_id", "member_id"),
    )
    op.create_table(
        "ballots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("election_id", sa.Uuid(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("receipt_hash", sa.String(64), nullable=False),
        _election_fk(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("receipt_hash"),
    )
    op.create_index("ix_ballots_election_id", "ballots", ["election_id"])

    op.execute("""
    CREATE FUNCTION forbid_vote_change() RETURNS trigger AS $$
    BEGIN
        RAISE EXCEPTION 'vote records are append-only';
    END $$ LANGUAGE plpgsql
    """)
    for table in ("ballots", "voter_participation"):
        op.execute(
            f"CREATE TRIGGER trg_{table}_append_only BEFORE UPDATE OR DELETE "
            f"ON {table} FOR EACH ROW EXECUTE FUNCTION forbid_vote_change()"
        )

    op.execute("""
    CREATE FUNCTION lock_election_key() RETURNS trigger AS $$
    DECLARE target uuid;
    BEGIN
        IF TG_OP = 'INSERT' THEN
            target := NEW.election_id;
        ELSE
            target := OLD.election_id;
        END IF;
        IF TG_OP = 'UPDATE' THEN
            IF NEW.election_id <> OLD.election_id THEN
                RAISE EXCEPTION 'election key cannot be moved';
            END IF;
        END IF;
        IF EXISTS (SELECT 1 FROM elections WHERE id = target
                   AND status IN ('voting', 'closed', 'certified', 'archived')) THEN
            RAISE EXCEPTION 'election key is locked';
        END IF;
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
        RETURN NEW;
    END $$ LANGUAGE plpgsql
    """)
    op.execute(
        "CREATE TRIGGER trg_election_keys_lock BEFORE INSERT OR UPDATE OR DELETE "
        "ON election_keys FOR EACH ROW EXECUTE FUNCTION lock_election_key()"
    )


def downgrade() -> None:
    op.drop_table("ballots")
    op.drop_table("voter_participation")
    op.drop_table("election_keys")
    op.execute("DROP FUNCTION forbid_vote_change()")
    op.execute("DROP FUNCTION lock_election_key()")

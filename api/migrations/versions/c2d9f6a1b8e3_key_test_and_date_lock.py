"""key test hash and election date lock

Revision ID: c2d9f6a1b8e3
Revises: b7c1e4a9d2f0
"""
from alembic import op
import sqlalchemy as sa

revision = "c2d9f6a1b8e3"
down_revision = "b7c1e4a9d2f0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("election_keys", sa.Column("test_hash", sa.String(64), nullable=True))
    op.execute("""
    CREATE FUNCTION lock_election_dates() RETURNS trigger AS $$
    BEGIN
        IF OLD.status IN ('voting', 'closed', 'certified', 'archived') THEN
            IF NEW.starts_at IS DISTINCT FROM OLD.starts_at
               OR NEW.ends_at IS DISTINCT FROM OLD.ends_at
               OR NEW.university_id IS DISTINCT FROM OLD.university_id
               OR NEW.status IN ('draft', 'nominations', 'scheduled') THEN
                RAISE EXCEPTION 'election is locked';
            END IF;
        END IF;
        RETURN NEW;
    END $$ LANGUAGE plpgsql
    """)
    op.execute("CREATE TRIGGER trg_elections_lock BEFORE UPDATE ON elections "
               "FOR EACH ROW EXECUTE FUNCTION lock_election_dates()")


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_elections_lock ON elections")
    op.execute("DROP FUNCTION lock_election_dates()")
    op.drop_column("election_keys", "test_hash")

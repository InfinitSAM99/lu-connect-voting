"""block leaving voting before ends_at

Revision ID: f6a1c4d8b2e9
Revises: e5b9c3d7f2a8
"""
from alembic import op

revision = "f6a1c4d8b2e9"
down_revision = "e5b9c3d7f2a8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE FUNCTION block_early_stop() RETURNS trigger AS $$
    BEGIN
        IF OLD.status = 'voting' AND NEW.status <> 'voting'
           AND (OLD.ends_at IS NULL OR now() < OLD.ends_at) THEN
            RAISE EXCEPTION 'voting cannot stop before ends_at';
        END IF;
        RETURN NEW;
    END $$ LANGUAGE plpgsql
    """)
    op.execute("CREATE TRIGGER trg_elections_no_early_stop "
               "BEFORE UPDATE ON elections FOR EACH ROW "
               "EXECUTE FUNCTION block_early_stop()")


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_elections_no_early_stop ON elections")
    op.execute("DROP FUNCTION block_early_stop()")

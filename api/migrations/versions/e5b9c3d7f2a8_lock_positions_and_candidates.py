"""lock positions and candidates once an election leaves draft/nominations

Revision ID: e5b9c3d7f2a8
Revises: d4a8b2c6e1f7
"""
from alembic import op

revision = "e5b9c3d7f2a8"
down_revision = "d4a8b2c6e1f7"
branch_labels = None
depends_on = None

LOCKED = "('scheduled', 'voting', 'closed', 'certified', 'archived')"


def upgrade() -> None:
    # FOR SHARE: a status change waits for this write, and this write
    # waits for an in-flight status change.
    op.execute(f"""
    CREATE FUNCTION lock_positions() RETURNS trigger AS $$
    BEGIN
        IF TG_OP IN ('UPDATE', 'DELETE') THEN
            PERFORM 1 FROM elections WHERE id = OLD.election_id
                AND status IN {LOCKED} FOR SHARE;
            IF FOUND THEN RAISE EXCEPTION 'positions are locked'; END IF;
        END IF;
        IF TG_OP IN ('INSERT', 'UPDATE') THEN
            PERFORM 1 FROM elections WHERE id = NEW.election_id
                AND status IN {LOCKED} FOR SHARE;
            IF FOUND THEN RAISE EXCEPTION 'positions are locked'; END IF;
        END IF;
        IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
    END $$ LANGUAGE plpgsql
    """)
    op.execute(f"""
    CREATE FUNCTION lock_candidates() RETURNS trigger AS $$
    BEGIN
        IF TG_OP IN ('UPDATE', 'DELETE') THEN
            PERFORM 1 FROM elections e
                JOIN election_positions p ON p.election_id = e.id
                WHERE p.id = OLD.position_id AND e.status IN {LOCKED}
                FOR SHARE OF e;
            IF FOUND THEN RAISE EXCEPTION 'candidates are locked'; END IF;
        END IF;
        IF TG_OP IN ('INSERT', 'UPDATE') THEN
            PERFORM 1 FROM elections e
                JOIN election_positions p ON p.election_id = e.id
                WHERE p.id = NEW.position_id AND e.status IN {LOCKED}
                FOR SHARE OF e;
            IF FOUND THEN RAISE EXCEPTION 'candidates are locked'; END IF;
        END IF;
        IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
    END $$ LANGUAGE plpgsql
    """)
    op.execute("CREATE TRIGGER trg_positions_lock BEFORE INSERT OR UPDATE "
               "OR DELETE ON election_positions FOR EACH ROW "
               "EXECUTE FUNCTION lock_positions()")
    op.execute("CREATE TRIGGER trg_candidates_lock BEFORE INSERT OR UPDATE "
               "OR DELETE ON candidates FOR EACH ROW "
               "EXECUTE FUNCTION lock_candidates()")


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_candidates_lock ON candidates")
    op.execute("DROP TRIGGER trg_positions_lock ON election_positions")
    op.execute("DROP FUNCTION lock_candidates()")
    op.execute("DROP FUNCTION lock_positions()")

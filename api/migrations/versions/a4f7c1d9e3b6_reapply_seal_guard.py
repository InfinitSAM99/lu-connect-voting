"""reapply the seal functions (guard was added after d1e5a9c3b7f4 was applied)

d1e5a9c3b7f4 was edited after it had already run on the test database, so
that database kept the old seal_ballot_box() without the row level security
guard. Alembic does not re-run applied migrations, so the same function
bodies are created again here with CREATE OR REPLACE. On a database that
already has the current bodies this changes nothing.

Rule from now on: never edit a migration that has been applied anywhere.

Revision ID: a4f7c1d9e3b6
Revises: d1e5a9c3b7f4
"""
from alembic import op

revision = "a4f7c1d9e3b6"
down_revision = "d1e5a9c3b7f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE OR REPLACE FUNCTION forbid_vote_change() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP = 'DELETE' THEN
            IF pg_trigger_depth() > 1
               AND current_setting('app.sealing', true) = OLD.election_id::text
               AND EXISTS (SELECT 1 FROM elections
                           WHERE id = OLD.election_id AND status <> 'voting')
            THEN
                RETURN OLD;
            END IF;
        END IF;
        RAISE EXCEPTION 'vote records are append-only';
    END $$
    """)
    # SECURITY DEFINER: lu_app closes elections but must never be able
    # to delete vote records itself.
    op.execute("""
    CREATE OR REPLACE FUNCTION seal_ballot_box() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path = public, pg_temp AS $$
    DECLARE
        removed bigint;
        written bigint;
    BEGIN
        -- If row level security ever applies to this function's owner,
        -- the deletes below would match nothing and the count checks
        -- would still pass (0 = 0). Fail loudly instead.
        IF row_security_active('ballots')
           OR row_security_active('voter_participation') THEN
            RAISE EXCEPTION 'seal must bypass row level security';
        END IF;

        PERFORM set_config('app.sealing', NEW.id::text, true);

        SELECT count(*) INTO removed
        FROM voter_participation WHERE election_id = NEW.id;
        WITH gone AS (
            DELETE FROM voter_participation WHERE election_id = NEW.id
            RETURNING election_id, member_id
        )
        INSERT INTO voter_participation (election_id, member_id)
        SELECT election_id, member_id FROM gone ORDER BY random();
        GET DIAGNOSTICS written = ROW_COUNT;
        IF written <> removed THEN
            RAISE EXCEPTION 'sealing changed the participation count';
        END IF;

        SELECT count(*) INTO removed
        FROM ballots WHERE election_id = NEW.id;
        WITH gone AS (
            DELETE FROM ballots WHERE election_id = NEW.id
            RETURNING id, election_id, ciphertext, receipt_hash
        )
        INSERT INTO ballots (id, election_id, ciphertext, receipt_hash)
        SELECT id, election_id, ciphertext, receipt_hash
        FROM gone ORDER BY random();
        GET DIAGNOSTICS written = ROW_COUNT;
        IF written <> removed THEN
            RAISE EXCEPTION 'sealing changed the ballot count';
        END IF;

        PERFORM set_config('app.sealing', '', true);
        RETURN NULL;
    END $$
    """)
    op.execute("REVOKE ALL ON FUNCTION seal_ballot_box() FROM PUBLIC")


def downgrade() -> None:
    # Nothing to undo: the previous revision defines the same functions.
    pass

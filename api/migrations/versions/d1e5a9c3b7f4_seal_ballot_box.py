"""seal the ballot box when voting ends (limitation 27)

When an election leaves 'voting', every participation row and every
ballot row of that election is deleted and written back, in random
order, in the same transaction. All of them then carry one xmin, so the
live tables no longer pair a voter with a ballot, by transaction id or
by insertion order.

This does NOT hide the pairing from someone who reads the database while
voting is open, or who holds WAL, backups or point-in-time history from
that period.

Revision ID: d1e5a9c3b7f4
Revises: c9f4a8b3d6e2
"""
from alembic import op

revision = "d1e5a9c3b7f4"
down_revision = "c9f4a8b3d6e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The only DELETE allowed: from inside the seal trigger, for the
    # election being sealed, once it is no longer 'voting'.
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
    CREATE FUNCTION seal_ballot_box() RETURNS trigger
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
    op.execute(
        "CREATE TRIGGER trg_elections_seal_ballot_box "
        "AFTER UPDATE OF status ON elections FOR EACH ROW "
        "WHEN (OLD.status = 'voting' AND NEW.status <> 'voting') "
        "EXECUTE FUNCTION seal_ballot_box()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER trg_elections_seal_ballot_box ON elections")
    op.execute("DROP FUNCTION seal_ballot_box()")
    op.execute("""
    CREATE OR REPLACE FUNCTION forbid_vote_change() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'vote records are append-only';
    END $$
    """)

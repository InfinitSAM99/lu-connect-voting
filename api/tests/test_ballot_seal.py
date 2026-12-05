"""Closing an election breaks the voter-ballot link (limitation 27)."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.test_voting import _setup, _student, _vote

TOGGLE = "ALTER TABLE elections {} TRIGGER trg_elections_no_early_stop"


def _xmins(db, table, eid):
    return db.execute(
        text(f"SELECT xmin::text FROM {table} WHERE election_id = :e"),
        {"e": eid},
    ).scalars().all()


def _snapshot(db, eid):
    voters = db.execute(text(
        "SELECT member_id::text FROM voter_participation "
        "WHERE election_id = :e"), {"e": eid}).scalars().all()
    ballots = db.execute(text(
        "SELECT id::text, ciphertext, receipt_hash FROM ballots "
        "WHERE election_id = :e"), {"e": eid}).all()
    return sorted(voters), sorted((i, bytes(c), h) for i, c, h in ballots)


def _close(db, eid, *, as_app_for=None, to="closed"):
    """Move out of 'voting'. The early-stop guard is off for this only."""
    db.execute(text(TOGGLE.format("DISABLE")))
    if as_app_for is not None:
        db.execute(text("SET LOCAL ROLE lu_app"))
        db.execute(
            text("SELECT set_config('app.university_id', :u, true)"),
            {"u": str(as_app_for)},
        )
    db.execute(text("UPDATE elections SET status = :s WHERE id = :e"),
               {"s": to, "e": eid})
    if as_app_for is not None:
        db.execute(text("RESET ROLE"))
    db.execute(text(TOGGLE.format("ENABLE")))
    db.commit()


def _cast(client, db, uni, n):
    ids, _ = _setup(db, uni)
    for _i in range(n):
        r = _vote(client, _student(db, uni), ids, {"p1": "c1"})
        assert r.status_code == 201, r.text
    return ids


def test_close_removes_the_link_and_keeps_every_vote(
        client, db_session, make_university):
    uni = make_university()
    ids = _cast(client, db_session, uni, 3)
    e = ids["e"]
    before = _snapshot(db_session, e)
    # The problem: while voting, each voter shares an xmin with a ballot.
    assert sorted(_xmins(db_session, "voter_participation", e)) == sorted(
        _xmins(db_session, "ballots", e))
    assert len(set(_xmins(db_session, "ballots", e))) == 3

    _close(db_session, e)

    both = (_xmins(db_session, "voter_participation", e)
            + _xmins(db_session, "ballots", e))
    assert len(both) == 6 and len(set(both)) == 1
    assert _snapshot(db_session, e) == before


def test_seal_works_when_closed_as_lu_app(
        client, db_session, make_university):
    if not db_session.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = 'lu_app'")).first():
        pytest.skip("lu_app role missing on this database")
    uni = make_university()
    ids = _cast(client, db_session, uni, 2)
    before = _snapshot(db_session, ids["e"])
    _close(db_session, ids["e"], as_app_for=uni)
    assert len(set(_xmins(db_session, "ballots", ids["e"]))) == 1
    assert _snapshot(db_session, ids["e"]) == before


def test_other_elections_are_not_touched(client, db_session, make_university):
    uni = make_university()
    first = _cast(client, db_session, uni, 1)
    other = _cast(client, db_session, uni, 2)
    untouched = _xmins(db_session, "ballots", other["e"])
    _close(db_session, first["e"])
    assert _xmins(db_session, "ballots", other["e"]) == untouched


@pytest.mark.parametrize("table", ["ballots", "voter_participation"])
@pytest.mark.parametrize("op", ["delete", "update"])
def test_direct_changes_stay_blocked_after_close(
        client, db_session, make_university, table, op):
    uni = make_university()
    ids = _cast(client, db_session, uni, 1)
    _close(db_session, ids["e"])
    sql = (f"DELETE FROM {table}" if op == "delete"
           else f"UPDATE {table} SET election_id = election_id")
    # Setting the flag by hand must not open a way in.
    db_session.execute(
        text("SELECT set_config('app.sealing', :e, true)"),
        {"e": str(ids["e"])},
    )
    with pytest.raises(DBAPIError, match="append-only"):
        db_session.execute(text(sql))
    db_session.rollback()


def test_archiving_straight_from_voting_also_seals(
        client, db_session, make_university):
    uni = make_university()
    ids = _cast(client, db_session, uni, 3)
    before = _snapshot(db_session, ids["e"])
    _close(db_session, ids["e"], to="archived")
    both = (_xmins(db_session, "voter_participation", ids["e"])
            + _xmins(db_session, "ballots", ids["e"]))
    assert len(both) == 6 and len(set(both)) == 1
    assert _snapshot(db_session, ids["e"]) == before


def test_closing_an_election_with_no_votes_works(
        client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    _close(db_session, ids["e"])
    assert _xmins(db_session, "ballots", ids["e"]) == []
    assert _xmins(db_session, "voter_participation", ids["e"]) == []
    status = db_session.execute(
        text("SELECT status FROM elections WHERE id = :e"),
        {"e": ids["e"]}).scalar_one()
    assert status == "closed"


def test_seal_refuses_to_run_if_rls_applies_to_its_owner(
        client, db_session, make_university):
    """If row level security applied to the function owner, the seal would
    silently match no rows. It must fail instead.

    The test database owner has BYPASSRLS (as Neon's does), so FORCE RLS
    changes nothing for it. Instead the function is handed to lu_app, which
    IS subject to RLS. Everything here is rolled back.
    """
    if not db_session.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = 'lu_app'")).first():
        pytest.skip("lu_app role missing on this database")
    uni = make_university()
    ids = _cast(client, db_session, uni, 2)
    try:
        try:
            db_session.execute(text(TOGGLE.format("DISABLE")))
            db_session.execute(text("GRANT CREATE ON SCHEMA public TO lu_app"))
            db_session.execute(
                text("ALTER FUNCTION seal_ballot_box() OWNER TO lu_app"))
        except DBAPIError as exc:
            db_session.rollback()
            pytest.skip(f"cannot hand the seal function to lu_app here: {exc.orig}")
        with pytest.raises(DBAPIError, match="bypass row level security"):
            db_session.execute(
                text("UPDATE elections SET status = 'closed' WHERE id = :e"),
                {"e": ids["e"]})
    finally:
        db_session.rollback()  # DDL and grants are transactional: all undone
    assert len(set(_xmins(db_session, "ballots", ids["e"]))) == 2

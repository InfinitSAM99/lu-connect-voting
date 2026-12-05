"""The live seal function must be the current one (catches migration drift)."""
from sqlalchemy import text


def _src(db, name):
    return db.execute(
        text("SELECT prosrc FROM pg_proc WHERE proname = :n"), {"n": name}
    ).scalar_one()


def test_seal_function_has_the_rls_guard(db_session):
    src = _src(db_session, "seal_ballot_box")
    assert "row_security_active" in src
    assert "app.sealing" in src
    assert "ORDER BY random()" in src


def test_append_only_function_only_allows_the_sealing_delete(db_session):
    src = _src(db_session, "forbid_vote_change")
    assert "pg_trigger_depth() > 1" in src
    assert "app.sealing" in src
    assert "status <> 'voting'" in src

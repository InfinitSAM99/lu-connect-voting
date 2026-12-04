"""DB-level freeze of positions and candidates."""
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError


def _make(db_session, uni_id):
    e, p, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    x = db_session.execute
    x(text("INSERT INTO elections (id, university_id, name, status) "
           "VALUES (:e, :u, 'T', 'draft')"), {"e": e, "u": uni_id})
    x(text("INSERT INTO election_positions (id, election_id, title, "
           "display_order) VALUES (:p, :e, 'P', 1)"), {"p": p, "e": e})
    x(text("INSERT INTO candidates (id, position_id, candidate_number, "
           "full_name, status) VALUES (:c, :p, 1, 'C', 'approved')"),
      {"c": c, "p": p})
    db_session.commit()
    return e, p, c


def _set_status(db_session, e, status):
    db_session.execute(text("UPDATE elections SET status = :s WHERE id = :e"),
                       {"s": status, "e": e})
    db_session.commit()


def _blocked(db_session, sql, params):
    with pytest.raises(DBAPIError):
        db_session.execute(text(sql), params)
    db_session.rollback()


def test_editable_in_draft_and_nominations(db_session, make_university):
    e, p, c = _make(db_session, make_university())
    _set_status(db_session, e, "nominations")
    db_session.execute(text("UPDATE candidates SET full_name='X' WHERE id=:c"),
                       {"c": c})
    db_session.commit()


@pytest.mark.parametrize("status", ["scheduled", "voting"])
def test_locked_after_nominations(db_session, make_university, status):
    e, p, c = _make(db_session, make_university())
    _set_status(db_session, e, status)
    _blocked(db_session, "UPDATE candidates SET status='withdrawn' WHERE id=:c", {"c": c})
    _blocked(db_session, "DELETE FROM candidates WHERE id=:c", {"c": c})
    _blocked(db_session,
             "INSERT INTO candidates (id, position_id, candidate_number, "
             "full_name, status) VALUES (gen_random_uuid(), :p, 2, 'N', 'approved')",
             {"p": p})
    _blocked(db_session, "UPDATE election_positions SET title='Z' WHERE id=:p", {"p": p})
    _blocked(db_session, "DELETE FROM election_positions WHERE id=:p", {"p": p})
    _blocked(db_session,
             "INSERT INTO election_positions (id, election_id, title, "
             "display_order) VALUES (gen_random_uuid(), :e, 'New', 2)", {"e": e})


def test_back_to_nominations_unlocks(db_session, make_university):
    e, p, c = _make(db_session, make_university())
    _set_status(db_session, e, "scheduled")
    _set_status(db_session, e, "nominations")
    db_session.execute(text("UPDATE candidates SET full_name='Y' WHERE id=:c"),
                       {"c": c})
    db_session.commit()

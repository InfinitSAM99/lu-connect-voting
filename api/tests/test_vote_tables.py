import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.models import Ballot, Election, ElectionKey, VoterParticipation


def _election(db_session, uni_id):
    e = Election(id=uuid.uuid4(), university_id=uni_id, name="E", status="draft")
    db_session.add(e)
    db_session.commit()
    return e.id


def _blocked(db_session, sql):
    with pytest.raises(DBAPIError):
        db_session.execute(text(sql))
    db_session.rollback()


def test_one_participation_per_student(db_session, make_founding_admin):
    uni_id, member_id = make_founding_admin()
    eid = _election(db_session, uni_id)
    db_session.add(VoterParticipation(election_id=eid, member_id=member_id))
    db_session.commit()
    _blocked(db_session, f"INSERT INTO voter_participation VALUES ('{eid}', '{member_id}')")
    _blocked(db_session, "DELETE FROM voter_participation")


def test_ballots_are_append_only(db_session, make_founding_admin):
    uni_id, _ = make_founding_admin()
    eid = _election(db_session, uni_id)
    db_session.add(Ballot(election_id=eid, ciphertext=b"x", receipt_hash="a" * 64))
    db_session.commit()
    _blocked(db_session, "UPDATE ballots SET receipt_hash = 'b'")
    _blocked(db_session, "DELETE FROM ballots")


def test_key_locked_once_voting(db_session, make_founding_admin):
    uni_id, _ = make_founding_admin()
    eid = _election(db_session, uni_id)
    db_session.add(ElectionKey(election_id=eid, public_key="k", fingerprint="f"))
    db_session.commit()
    db_session.execute(text(f"UPDATE elections SET status = 'voting' WHERE id = '{eid}'"))
    db_session.commit()
    _blocked(db_session, "UPDATE election_keys SET public_key = 'other'")
    _blocked(db_session, "DELETE FROM election_keys")

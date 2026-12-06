"""Audit log: admin actions are recorded, per university, append-only."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.test_trustee_signatures import _admin_headers
from tests.test_voting import _headers as _member_headers, _student
from tests.test_voting_guard import _prepare_key, _setup as _guard_setup, _sign_key


def _log(client, headers, **params):
    r = client.get("/audit", headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _create(client, headers, name="Audit me"):
    r = client.post("/elections", json={"name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_admin_actions_are_recorded(client, db_session, make_founding_admin):
    uni, admin_id = make_founding_admin()
    headers = _admin_headers(uni, admin_id)
    eid = _create(client, headers)
    r = client.post(f"/elections/{eid}/positions", headers=headers,
                    json={"title": "Chair", "display_order": 1})
    assert r.status_code == 201
    r = client.patch(f"/elections/{eid}/status", headers=headers,
                     json={"status": "nominations"})
    assert r.status_code == 200
    entries = {e["action"]: e for e in _log(client, headers)["entries"]}
    created = entries["election.created"]
    assert created["detail"] == {"name": "Audit me"}
    assert created["actor_id"] == str(admin_id) and created["election_id"] == eid
    assert entries["position.added"]["detail"]["title"] == "Chair"
    assert entries["election.status_changed"]["detail"] == {
        "from": "draft", "to": "nominations"}


def test_key_steps_and_signatures_are_recorded_without_secrets(
        client, db_session, make_founding_admin):
    url, headers = _guard_setup(db_session, make_founding_admin)
    eid = url.rsplit("/", 1)[1]
    k = _prepare_key(client, url, headers)
    assert _sign_key(client, url, headers, k, 1).status_code == 200
    assert _sign_key(client, url, headers, k, 1).status_code == 200   # repeat: no new row
    entries = _log(client, headers, election_id=eid)["entries"]
    by = {}
    for e in entries:
        by.setdefault(e["action"], []).append(e)
    assert by["key.uploaded"][0]["detail"] == {"fingerprint": k["fp"], "trustee_keys": True}
    assert by["key.tested"][0]["detail"] == {"fingerprint": k["fp"]}
    assert len(by["signature.recorded"]) == 1
    assert by["signature.recorded"][0]["detail"] == {"kind": "key", "trustee": 1}
    assert "public_key" not in str(entries)


def test_a_refused_action_leaves_no_trace(client, db_session, make_founding_admin):
    uni, admin_id = make_founding_admin()
    headers = _admin_headers(uni, admin_id)
    eid = _create(client, headers)
    r = client.patch(f"/elections/{eid}/status", headers=headers,
                     json={"status": "voting"})          # draft -> voting is refused
    assert r.status_code == 409
    actions = [e["action"] for e in _log(client, headers)["entries"]]
    assert "election.status_changed" not in actions


def test_each_university_sees_only_its_own_log(client, db_session, make_founding_admin):
    uni_a, admin_a = make_founding_admin()
    uni_b, admin_b = make_founding_admin()
    ha, hb = _admin_headers(uni_a, admin_a), _admin_headers(uni_b, admin_b)
    ea = _create(client, ha, "A election")
    eb = _create(client, hb, "B election")
    seen_a = {e["election_id"] for e in _log(client, ha)["entries"]}
    seen_b = {e["election_id"] for e in _log(client, hb)["entries"]}
    assert ea in seen_a and eb not in seen_a
    assert eb in seen_b and ea not in seen_b


def test_students_and_visitors_cannot_read_the_log(client, db_session, make_founding_admin):
    uni, _admin = make_founding_admin()
    assert client.get("/audit").status_code == 401
    r = client.get("/audit", headers=_member_headers(_student(db_session, uni)))
    assert r.status_code in (401, 403)


def test_the_log_is_append_only(client, db_session, make_founding_admin):
    uni, admin_id = make_founding_admin()
    _create(client, _admin_headers(uni, admin_id))
    for sql in ("UPDATE audit_log SET action = 'edited'", "DELETE FROM audit_log"):
        with pytest.raises(DBAPIError):
            db_session.execute(text(sql))
        db_session.rollback()
    assert db_session.execute(text("SELECT count(*) FROM audit_log")).scalar_one() >= 1


def test_paging_goes_newest_first(client, db_session, make_founding_admin):
    uni, admin_id = make_founding_admin()
    headers = _admin_headers(uni, admin_id)
    for n in range(3):
        _create(client, headers, f"Election {n}")
    first = _log(client, headers, limit=2)
    assert len(first["entries"]) == 2 and first["next_before_id"] is not None
    ids = [e["id"] for e in first["entries"]]
    assert ids == sorted(ids, reverse=True)
    rest = _log(client, headers, limit=2, before_id=first["next_before_id"])
    assert rest["entries"] and all(e["id"] < first["next_before_id"] for e in rest["entries"])
    assert client.get("/audit", headers=headers, params={"limit": 0}).status_code == 422

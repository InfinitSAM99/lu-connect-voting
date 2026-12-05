"""GET /students/me/elections and /students/me/elections/{id}."""
from tests.test_voting import _headers, _setup, _student, _vote


def _list(client, member):
    r = client.get("/students/me/elections", headers=_headers(member))
    assert r.status_code == 200, r.text
    return r.json()


def test_requires_a_student_token(client):
    assert client.get("/students/me/elections").status_code == 401


def test_list_shows_only_visible_elections_of_own_university(
        client, db_session, make_university):
    uni, other = make_university(), make_university()
    voting, _ = _setup(db_session, uni)
    scheduled, _ = _setup(db_session, uni, status="scheduled")
    _setup(db_session, uni, status="draft")
    _setup(db_session, uni, status="nominations")
    _setup(db_session, uni, status="archived")
    _setup(db_session, other)
    shown = {e["id"]: e for e in _list(client, _student(db_session, uni))}
    assert set(shown) == {str(voting["e"]), str(scheduled["e"])}
    assert shown[str(voting["e"])]["status"] == "voting"
    assert shown[str(voting["e"])]["can_vote"] is True
    assert shown[str(scheduled["e"])]["can_vote"] is False


def test_has_voted_flips_after_voting_and_only_for_that_student(
        client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    me, other = _student(db_session, uni), _student(db_session, uni)
    assert _list(client, me)[0]["has_voted"] is False
    assert _vote(client, me, ids, {"p1": "c1"}).status_code == 201
    after = _list(client, me)[0]
    assert after["has_voted"] is True and after["can_vote"] is False
    assert _list(client, other)[0]["has_voted"] is False


def test_detail_has_positions_and_approved_candidates_only(
        client, db_session, make_university):
    uni = make_university()
    ids, _ = _setup(db_session, uni)
    r = client.get(f"/students/me/elections/{ids['e']}",
                   headers=_headers(_student(db_session, uni)))
    assert r.status_code == 200, r.text
    body = r.json()
    assert [p["title"] for p in body["positions"]] == ["President", "Treasurer"]
    president = body["positions"][0]
    assert president["is_required"] is True
    got = [c["id"] for c in president["candidates"]]
    assert got == [str(ids["c1"]), str(ids["c1b"])]   # pending one is hidden
    assert str(ids["c_pending"]) not in got
    assert [c["id"] for c in body["positions"][1]["candidates"]] == [str(ids["c2"])]


def test_detail_hides_other_universities_and_unopened_elections(
        client, db_session, make_university):
    uni, other = make_university(), make_university()
    foreign, _ = _setup(db_session, other)
    draft, _ = _setup(db_session, uni, status="draft")
    me = _student(db_session, uni)
    for ids in (foreign, draft):
        r = client.get(f"/students/me/elections/{ids['e']}", headers=_headers(me))
        assert r.status_code == 404
        assert r.json()["detail"]["error"] == "not_found"

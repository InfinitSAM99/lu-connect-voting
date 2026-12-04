"""A student's latest login wins."""
from app.core import security
from app.services import student_auth_service
from tests.test_voting import _student


def _login(client, db_session, student):
    token = student_auth_service.issue_login_token(db_session, member_id=student.id)
    db_session.commit()
    r = client.post("/auth/student/activate", json={"token": token})
    assert r.status_code == 200, r.text
    return r.json()


def _me(client, access):
    return client.get("/students/me",
                      headers={"Authorization": f"Bearer {access}"}).status_code


def _refresh(client, token):
    return client.post("/auth/refresh", json={"refresh_token": token})


def test_new_login_signs_out_old_device(client, db_session, make_university):
    student = _student(db_session, make_university())
    old = _login(client, db_session, student)
    assert _me(client, old["access_token"]) == 200
    new = _login(client, db_session, student)
    assert _me(client, old["access_token"]) == 401
    assert _me(client, new["access_token"]) == 200
    assert _refresh(client, old["refresh_token"]).status_code == 401
    r = _refresh(client, new["refresh_token"])
    assert r.status_code == 200, r.text
    assert _me(client, r.json()["access_token"]) == 200


def test_token_without_session_is_rejected(client, db_session, make_university):
    s = _student(db_session, make_university())
    access = security.sign_access_token(
        member_id=str(s.id), university_id=str(s.university_id),
        role="student", is_founding_admin=False)
    assert _me(client, access) == 401


def test_notice_only_when_a_session_is_replaced(
        client, db_session, make_university, login_notice):
    from sqlalchemy import delete
    from app.models.membership import AdminSession
    student = _student(db_session, make_university())
    db_session.execute(delete(AdminSession))
    db_session.commit()
    _login(client, db_session, student)
    login_notice.assert_not_called()
    _login(client, db_session, student)
    login_notice.assert_called_once_with(to_email=student.email)

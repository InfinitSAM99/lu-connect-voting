"""Student refresh tokens: bound to their session, replaced on new login."""
from sqlalchemy import text

from app.core import security
from app.models.membership import AdminSession
from tests.test_student_login import (  # noqa: F401  (fixture import)
    _login,
    _make_student,
    _slug,
    mock_magic_link,
)


def _activate(client, token):
    r = client.post("/auth/student/activate", json={"token": token})
    assert r.status_code == 200
    return r.json()["refresh_token"]


def _refresh(client, token):
    return client.post("/auth/refresh", json={"refresh_token": token})


def _backdate_tokens(db_session):
    db_session.execute(text(
        "UPDATE student_auth_tokens "
        "SET created_at = now() - interval '2 minutes'"
    ))
    db_session.commit()


class TestStudentRefresh:
    def test_student_refresh_token_names_its_session_and_works(
        self, client, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, _a = make_founding_admin()
        _make_student(db_session, uni_id)
        slug = _slug(db_session, uni_id)

        _login(client, "alice@example.org", slug)
        refresh = _activate(client, mock_magic_link.calls[0]["token"])

        parsed = security.parse_refresh_token(refresh)
        assert parsed is not None
        db_session.expire_all()
        assert db_session.get(AdminSession, parsed[0]) is not None
        assert _refresh(client, refresh).status_code == 200

    def test_new_login_kills_old_devices_refresh_token(
        self, client, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, _a = make_founding_admin()
        _make_student(db_session, uni_id)
        slug = _slug(db_session, uni_id)

        _login(client, "alice@example.org", slug)
        old_refresh = _activate(client, mock_magic_link.calls[0]["token"])
        assert _refresh(client, old_refresh).status_code == 200

        _backdate_tokens(db_session)
        _login(client, "alice@example.org", slug)
        assert len(mock_magic_link.calls) == 2
        new_refresh = _activate(client, mock_magic_link.calls[1]["token"])

        old = _refresh(client, old_refresh)
        assert old.status_code == 401
        assert old.json()["detail"]["error"] == "invalid_refresh_token"
        assert _refresh(client, new_refresh).status_code == 200

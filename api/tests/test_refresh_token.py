"""Refresh tokens carry their session id: one lookup, one Argon2 check."""
import uuid
from datetime import timedelta

from app.core import security
from app.models.membership import AdminSession
from app.services import auth_service


def _consume(db_session, mock_resend, founding_id, email):
    auth_service.issue_code_for_sub_admin(
        db_session,
        caller_member_id=founding_id,
        target_email=email,
        target_full_name="Sub Admin",
    )
    db_session.commit()
    code = mock_resend.calls[-1]["display_code"]
    consumed = auth_service.consume_code(db_session, email=email, code=code)
    db_session.commit()
    return consumed


def _refresh(client, token):
    return client.post("/auth/refresh", json={"refresh_token": token})


class TestRefreshTokenBinding:
    def test_token_names_its_session(
        self, client, db_session, make_founding_admin, mock_resend
    ):
        _, founding_id = make_founding_admin()
        consumed = _consume(db_session, mock_resend, founding_id, "a@example.org")
        sid, _secret = security.parse_refresh_token(consumed.refresh_token)
        assert db_session.get(AdminSession, sid) is not None

    def test_wrong_secret_returns_401(
        self, client, db_session, make_founding_admin, mock_resend
    ):
        _, founding_id = make_founding_admin()
        consumed = _consume(db_session, mock_resend, founding_id, "a@example.org")
        sid, _secret = security.parse_refresh_token(consumed.refresh_token)
        forged = f"lu_rt_{sid.hex}_" + "B" * 43
        r = _refresh(client, forged)
        assert r.status_code == 401
        assert r.json()["detail"]["error"] == "invalid_refresh_token"

    def test_unknown_session_id_returns_401(self, client, db_session):
        forged = f"lu_rt_{uuid.uuid4().hex}_" + "A" * 43
        r = _refresh(client, forged)
        assert r.status_code == 401
        assert r.json()["detail"]["error"] == "invalid_refresh_token"

    def test_malformed_id_returns_401(self, client):
        r = _refresh(client, "lu_rt_" + "z" * 32 + "_" + "A" * 43)
        assert r.status_code == 401
        assert r.json()["detail"]["error"] == "invalid_refresh_token"

    def test_expired_session_returns_401(
        self, client, db_session, make_founding_admin, mock_resend
    ):
        _, founding_id = make_founding_admin()
        consumed = _consume(db_session, mock_resend, founding_id, "a@example.org")
        sid, _secret = security.parse_refresh_token(consumed.refresh_token)
        row = db_session.get(AdminSession, sid)
        row.expires_at = row.created_at + timedelta(microseconds=1)
        db_session.commit()
        r = _refresh(client, consumed.refresh_token)
        assert r.status_code == 401
        assert r.json()["detail"]["error"] == "invalid_refresh_token"

    def test_other_sessions_token_secret_does_not_work(
        self, client, db_session, make_founding_admin, mock_resend
    ):
        _, founding_id = make_founding_admin()
        one = _consume(db_session, mock_resend, founding_id, "a@example.org")
        two = _consume(db_session, mock_resend, founding_id, "b@example.org")
        sid_one, _ = security.parse_refresh_token(one.refresh_token)
        _, secret_two = security.parse_refresh_token(two.refresh_token)
        mixed = f"lu_rt_{sid_one.hex}_{secret_two}"
        assert _refresh(client, mixed).status_code == 401

    def test_bad_token_costs_at_most_one_argon2_check(
        self, client, db_session, make_founding_admin, mock_resend, monkeypatch
    ):
        _, founding_id = make_founding_admin()
        _consume(db_session, mock_resend, founding_id, "a@example.org")
        _consume(db_session, mock_resend, founding_id, "b@example.org")
        _consume(db_session, mock_resend, founding_id, "c@example.org")

        calls = []
        real = security.verify_secret

        def counting(*args, **kwargs):
            calls.append(1)
            return real(*args, **kwargs)

        monkeypatch.setattr(security, "verify_secret", counting)
        r = _refresh(client, "lu_rt_" + "A" * 43)
        assert r.status_code == 401
        assert len(calls) == 0
        forged = f"lu_rt_{uuid.uuid4().hex}_" + "A" * 43
        assert _refresh(client, forged).status_code == 401
        assert len(calls) == 0

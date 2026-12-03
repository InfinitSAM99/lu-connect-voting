"""
End-to-end smoke test against the PRODUCTION Neon database.

This script touches real production data. It creates a throwaway
university and founding admin, exercises the full auth flow, then
deletes everything. If it fails partway, it still attempts cleanup.

Run ONLY when:
  - LU_RESEND_API_KEY is unset (dev mode, no real emails)
  - You understand the safety check below

Safety: exits if DATABASE_URL equals TEST_DATABASE_URL.
"""
import secrets
import sys
import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text
from sqlalchemy.orm import sessionmaker

from app.core import security
from app.core.config import settings
from app.core.database import engine as prod_engine
from app.main import app
from app.models.membership import (
    AdminInvitationCode,
    AdminSession,
    UniversityMember,
)
from app.models.election import University


def _safety_check():
    if settings.DATABASE_URL == settings.TEST_DATABASE_URL:
        sys.exit("FATAL: DATABASE_URL equals TEST_DATABASE_URL — aborting.")
    if settings.LU_RESEND_API_KEY:
        sys.exit("FATAL: LU_RESEND_API_KEY is set — refusing to send real emails.")
    print("[SAFETY] DATABASE_URL is production, TEST_DATABASE_URL differs, Resend disabled. Proceeding.")


def _cleanup(Session, university_id, member_id):
    """Best-effort cleanup. Idempotent."""
    with Session() as s:
        try:
            s.execute(delete(AdminSession).where(AdminSession.member_id == member_id))
            s.execute(delete(AdminInvitationCode).where(AdminInvitationCode.member_id == member_id))
            s.execute(delete(UniversityMember).where(UniversityMember.id == member_id))
            s.execute(delete(University).where(University.id == university_id))
            s.commit()
            print("[CLEANUP] Deleted smoke-test university, member, codes, sessions.")
        except Exception as e:
            print(f"[CLEANUP] FAILED: {e}")
            print(f"[CLEANUP] Manual cleanup needed — university_id={university_id}, member_id={member_id}")


def main():
    _safety_check()

    Session = sessionmaker(bind=prod_engine, expire_on_commit=False)
    university_id = uuid.uuid4()
    member_id = uuid.uuid4()
    slug = f"smoke-{secrets.token_hex(4)}"
    email = f"smoke-{secrets.token_hex(4)}@example.org"
    raw_code, display_code = security.generate_otp_code()

    try:
        # ---- STEP 1: Create throwaway university + founding admin ----
        print(f"\n[STEP 1] Creating throwaway university and founding admin")
        print(f"         slug={slug}")
        print(f"         email={email}")
        with Session() as s:
            s.execute(text(
                "INSERT INTO universities (id, name, slug, country) "
                "VALUES (:id, :name, :slug, 'KE')"
            ), {"id": university_id, "name": f"Smoke Test {slug}", "slug": slug})
            s.execute(text(
                "INSERT INTO university_members "
                "(id, university_id, email, full_name, role, status, is_founding_admin) "
                "VALUES (:id, :u, :e, 'Smoke Founding Admin', 'admin', 'pending', true)"
            ), {"id": member_id, "u": university_id, "e": email})
            s.commit()
        print(f"[STEP 1] OK — rows created")

        # ---- STEP 2: Insert a founding-admin invitation code ----
        print("\n[STEP 2] Inserting founding-admin invitation code (30 min TTL)")
        now = datetime.now(timezone.utc)
        with Session() as s:
            s.execute(text(
                "INSERT INTO admin_invitation_codes (id, member_id, code_hash, expires_at) "
                "VALUES (:id, :m, :h, :exp)"
            ), {
                "id": uuid.uuid4(),
                "m": member_id,
                "h": security.hash_secret(raw_code),
                "exp": now + timedelta(minutes=30),
            })
            s.commit()
        print(f"[STEP 2] OK — code hash written, display={display_code}")

        # ---- STEP 3: Consume the code via HTTP ----
        print("\n[STEP 3] Consuming code via POST /auth/consume-code")
        client = TestClient(app)
        r = client.post(
            "/auth/consume-code",
            json={"email": email, "code": display_code},
        )
        if r.status_code != 200:
            raise RuntimeError(f"consume-code failed: {r.status_code} {r.text}")
        body = r.json()
        access_token_1 = body["access_token"]
        refresh_token = body["refresh_token"]
        print(f"[STEP 3] OK — access_token len={len(access_token_1)}, refresh_token prefix={refresh_token[:8]}...")

        # ---- STEP 4: Verify token claims ----
        print("\n[STEP 4] Verifying access token claims")
        claims = security.verify_access_token(access_token_1)
        assert claims["sub"] == str(member_id), "sub mismatch"
        assert claims["university_id"] == str(university_id), "university_id mismatch"
        assert claims["role"] == "admin", "role mismatch"
        assert claims["is_founding_admin"] is True, "founding flag mismatch"
        assert claims["iss"] == "lu-infinit", "issuer mismatch"
        assert claims["aud"] == "lu-connect-voting-admin", "audience mismatch"
        print(f"[STEP 4] OK — sub, university_id, role, founding flag, iss, aud all correct")

        # ---- STEP 5: Verify DB state after consume ----
        print("\n[STEP 5] Verifying DB state after consume")
        with Session() as s:
            row = s.get(UniversityMember, member_id)
            assert row.status == "active", f"expected active, got {row.status}"
            # Confirm code is now consumed
            code_row = s.execute(
                select(AdminInvitationCode).where(AdminInvitationCode.member_id == member_id)
            ).scalar_one()
            assert code_row.consumed_at is not None, "code should be consumed"
            # Confirm session row exists
            session_row = s.execute(
                select(AdminSession).where(AdminSession.member_id == member_id)
            ).scalar_one_or_none()
            assert session_row is not None, "no admin_session row created"
        print(f"[STEP 5] OK — member active, code consumed, session created")

        # ---- STEP 6: Refresh the access token ----
        print("\n[STEP 6] Refreshing access token via POST /auth/refresh")
        r = client.post("/auth/refresh", json={"refresh_token": refresh_token})
        if r.status_code != 200:
            raise RuntimeError(f"refresh failed: {r.status_code} {r.text}")
        access_token_2 = r.json()["access_token"]
        assert access_token_2 != access_token_1, "refresh returned the same token"
        security.verify_access_token(access_token_2)
        print(f"[STEP 6] OK — new access token, verifies correctly")

        # ---- STEP 7: Confirm founding admin cannot invite themselves ----
        print("\n[STEP 7] Attempting self-invite (expected 403)")
        r = client.post(
            "/auth/issue-code",
            json={"email": email, "full_name": "Smoke Founding Admin"},
            headers={"Authorization": f"Bearer {access_token_2}"},
        )
        assert r.status_code == 403, f"expected 403, got {r.status_code}: {r.text}"
        print(f"[STEP 7] OK — self-invite correctly rejected (403)")

        # ---- STEP 8: Revoke the admin's sessions ----
        print("\n[STEP 8] Revoking sessions directly (LU INFINIT path, Milestone 9 preview)")
        with Session() as s:
            from sqlalchemy import text as _text, update
            # Collapse expiry to created_at + 1 microsecond (satisfies
            # ck_session_expiry_after_creation and is guaranteed <= now).
            s.execute(
                update(AdminSession)
                .where(
                    AdminSession.member_id == member_id,
                    AdminSession.expires_at > _text("now()"),
                )
                .values(
                    expires_at=AdminSession.created_at
                    + _text("interval '1 microsecond'")
                )
            )
            s.execute(
                update(UniversityMember)
                .where(UniversityMember.id == member_id)
                .values(status="revoked")
            )
            s.commit()
        # Confirm refresh now fails
        r = client.post("/auth/refresh", json={"refresh_token": refresh_token})
        assert r.status_code == 401, f"expected 401 after revoke, got {r.status_code}"
        print(f"[STEP 8] OK — refresh rejected after revocation (401)")

        print("\n=========================================")
        print("SMOKE TEST PASSED — production Neon + real RS256 keys verified")
        print("=========================================")

    except Exception as e:
        print(f"\n[FAILURE] {type(e).__name__}: {e}")
        raise
    finally:
        _cleanup(Session, university_id, member_id)


if __name__ == "__main__":
    main()

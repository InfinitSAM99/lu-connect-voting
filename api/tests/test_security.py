"""
Unit tests for app/core/security.py.

These tests run without a database. They verify the cryptographic
core in isolation:

- Argon2id: distinct salts, correct/wrong verify, rehash detection
- OTP generation: correct format, safe alphabet
- Refresh tokens: prefix, entropy
- JWT: sign+verify roundtrip, expiry, tampered payload, wrong key
"""

from __future__ import annotations

import time

import jwt
import pytest

from app.core import security
from app.core.config import settings


# ======================================================================
# Hashing
# ======================================================================

class TestHashSecret:
    def test_produces_argon2id_format(self):
        h = security.hash_secret("hello")
        assert h.startswith("$argon2id$")

    def test_same_plaintext_yields_different_hashes(self):
        # Salt is random per hash.
        h1 = security.hash_secret("hello")
        h2 = security.hash_secret("hello")
        assert h1 != h2

    def test_verify_correct_plaintext(self):
        h = security.hash_secret("correct horse")
        assert security.verify_secret("correct horse", h) is True

    def test_verify_wrong_plaintext(self):
        h = security.hash_secret("correct horse")
        assert security.verify_secret("wrong horse", h) is False

    def test_verify_against_garbage_hash(self):
        assert security.verify_secret("x", "not-a-hash") is False

    def test_rejects_empty_plaintext(self):
        with pytest.raises(ValueError):
            security.hash_secret("")

    def test_rejects_non_string(self):
        with pytest.raises(TypeError):
            security.hash_secret(b"bytes")  # type: ignore[arg-type]

    def test_needs_rehash_returns_bool(self):
        h = security.hash_secret("x")
        assert security.needs_rehash(h) is False


# ======================================================================
# OTP generation
# ======================================================================

class TestGenerateOTP:
    def test_returns_two_values(self):
        raw, display = security.generate_otp_code()
        assert isinstance(raw, str) and isinstance(display, str)

    def test_raw_is_8_chars_from_safe_alphabet(self):
        raw, _ = security.generate_otp_code()
        assert len(raw) == 8
        assert all(c in "ABCDEFGHJKMNPQRSTUVWXYZ23456789" for c in raw)

    def test_display_has_lu_prefix_and_dash(self):
        _, display = security.generate_otp_code()
        assert display.startswith(settings.LU_OTP_PREFIX)
        # 8 chars + prefix "LU-" + one dash = 12 characters
        assert "-" in display[len(settings.LU_OTP_PREFIX):]

    def test_two_calls_differ(self):
        a, _ = security.generate_otp_code()
        b, _ = security.generate_otp_code()
        assert a != b


# ======================================================================
# Refresh token generation
# ======================================================================

class TestGenerateRefreshToken:
    def test_returns_two_values(self):
        import uuid
        raw, prefixed = security.generate_refresh_token(uuid.uuid4())
        assert isinstance(raw, str) and isinstance(prefixed, str)

    def test_prefixed_starts_with_lu_rt(self):
        import uuid
        _, prefixed = security.generate_refresh_token(uuid.uuid4())
        assert prefixed.startswith("lu_rt_")

    def test_prefixed_carries_session_id_and_secret(self):
        import uuid
        sid = uuid.uuid4()
        raw, prefixed = security.generate_refresh_token(sid)
        assert prefixed == f"lu_rt_{sid.hex}_{raw}"

    def test_two_calls_differ(self):
        import uuid
        sid = uuid.uuid4()
        a, _ = security.generate_refresh_token(sid)
        b, _ = security.generate_refresh_token(sid)
        assert a != b

    def test_parse_round_trip(self):
        import uuid
        sid = uuid.uuid4()
        raw, prefixed = security.generate_refresh_token(sid)
        assert security.parse_refresh_token(prefixed) == (sid, raw)

    def test_parse_rejects_malformed(self):
        import uuid
        good = uuid.uuid4().hex
        bad = [
            "", "not-a-token", "lu_rt_", "lu_rt_" + "A" * 43,
            "lu_rt_" + "z" * 32 + "_" + "A" * 43,
            "lu_rt_" + good + "-" + "A" * 43,
            "lu_rt_" + good[:31] + "_" + "A" * 43,
            None, 123,
        ]
        for token in bad:
            assert security.parse_refresh_token(token) is None, token


# ======================================================================
# JWT
# ======================================================================

class TestJWT:
    def test_sign_and_verify_roundtrip(self):
        token = security.sign_access_token(
            member_id="00000000-0000-0000-0000-000000000001",
            university_id="00000000-0000-0000-0000-000000000002",
            role="admin",
            is_founding_admin=True,
        )
        claims = security.verify_access_token(token)
        assert claims["sub"] == "00000000-0000-0000-0000-000000000001"
        assert claims["university_id"] == "00000000-0000-0000-0000-000000000002"
        assert claims["role"] == "admin"
        assert claims["is_founding_admin"] is True
        assert claims["iss"] == settings.LU_JWT_ISSUER
        assert claims["aud"] == settings.LU_JWT_AUDIENCE_ADMIN
        assert "jti" in claims
        assert "iat" in claims
        assert "exp" in claims

    def test_expired_token_rejected(self):
        # Sign with a monkeypatched TTL of 0 minutes.
        original_ttl = settings.LU_JWT_ACCESS_TTL_MINUTES
        try:
            settings.LU_JWT_ACCESS_TTL_MINUTES = 0
            token = security.sign_access_token(
                member_id="00000000-0000-0000-0000-000000000001",
                university_id="00000000-0000-0000-0000-000000000002",
                role="admin",
                is_founding_admin=False,
            )
            time.sleep(1.5)
            with pytest.raises(jwt.ExpiredSignatureError):
                security.verify_access_token(token)
        finally:
            settings.LU_JWT_ACCESS_TTL_MINUTES = original_ttl

    def test_tampered_payload_rejected(self):
        token = security.sign_access_token(
            member_id="00000000-0000-0000-0000-000000000001",
            university_id="00000000-0000-0000-0000-000000000002",
            role="admin",
            is_founding_admin=False,
        )
        # Flip one character in the payload segment.
        header, payload, sig = token.split(".")
        tampered = header + "." + payload[:-1] + ("A" if payload[-1] != "A" else "B") + "." + sig
        with pytest.raises(jwt.InvalidSignatureError):
            security.verify_access_token(tampered)

    def test_wrong_audience_rejected(self):
        # Sign with the real admin audience, then flip the setting to
        # simulate a "student" token being presented to an admin
        # endpoint. The verifier rejects the mismatched aud.
        token = security.sign_access_token(
            member_id="00000000-0000-0000-0000-000000000001",
            university_id="00000000-0000-0000-0000-000000000002",
            role="admin",
            is_founding_admin=False,
        )
        original = settings.LU_JWT_AUDIENCE_ADMIN
        try:
            settings.LU_JWT_AUDIENCE_ADMIN = "lu-connect-voting-student"
            with pytest.raises(jwt.InvalidAudienceError):
                security.verify_access_token(token)
        finally:
            settings.LU_JWT_AUDIENCE_ADMIN = original

    def test_wrong_issuer_rejected(self):
        # Sign with the correct issuer, then mutate the setting so
        # verification expects a different one. Simulates a token
        # signed by a different service being presented here.
        token = security.sign_access_token(
            member_id="00000000-0000-0000-0000-000000000001",
            university_id="00000000-0000-0000-0000-000000000002",
            role="admin",
            is_founding_admin=False,
        )
        original = settings.LU_JWT_ISSUER
        try:
            settings.LU_JWT_ISSUER = "someone-else"
            with pytest.raises(jwt.InvalidIssuerError):
                security.verify_access_token(token)
        finally:
            settings.LU_JWT_ISSUER = original

    def test_signing_without_private_key_raises(self):
        original = settings.LU_JWT_PRIVATE_KEY_PEM
        try:
            settings.LU_JWT_PRIVATE_KEY_PEM = ""
            with pytest.raises(RuntimeError, match="LU_JWT_PRIVATE_KEY_PEM"):
                security.sign_access_token(
                    member_id="x",
                    university_id="y",
                    role="admin",
                    is_founding_admin=False,
                )
        finally:
            settings.LU_JWT_PRIVATE_KEY_PEM = original

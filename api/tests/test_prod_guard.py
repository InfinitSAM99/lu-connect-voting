"""The production startup guard refuses dev-mode settings."""
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core import prod_guard
from app.schemas.candidate import CandidateCreateRequest


def _pems():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv = key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8,
                             ser.NoEncryption()).decode()
    pub = key.public_key().public_bytes(
        ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo).decode()
    # Hosts store PEMs with literal \n, so test that form.
    return priv.replace("\n", "\\n"), pub.replace("\n", "\\n")


def _good(**over):
    priv, pub = _pems()
    s = dict(DATABASE_URL="postgresql+psycopg://u:p@h/db", DEBUG=False,
             LU_ENABLE_API_DOCS=False, LU_JWT_ALGORITHM="RS256",
             LU_JWT_PRIVATE_KEY_PEM=priv, LU_JWT_PUBLIC_KEY_PEM=pub,
             LU_ID_HASH_SECRET="s" * 40, LU_RESEND_API_KEY="re_key",
             LU_ALLOW_SERVER_SEALING=False,
             LU_RESEND_FROM_EMAIL="vote@example.org")
    s.update(over)
    return SimpleNamespace(**s)


def test_good_settings_pass():
    assert prod_guard.problems(_good()) == []
    prod_guard.enforce(_good())


@pytest.mark.parametrize("over, needle", [
    ({"LU_RESEND_API_KEY": ""}, "LU_RESEND_API_KEY"),
    ({"LU_RESEND_FROM_EMAIL": "onboarding@resend.dev"}, "sandbox"),
    ({"LU_ID_HASH_SECRET": "short"}, "LU_ID_HASH_SECRET"),
    ({"LU_JWT_PRIVATE_KEY_PEM": ""}, "LU_JWT_PRIVATE_KEY_PEM"),
    ({"LU_JWT_PUBLIC_KEY_PEM": "junk"}, "LU_JWT_PUBLIC_KEY_PEM"),
    ({"LU_ENABLE_API_DOCS": True}, "LU_ENABLE_API_DOCS"),
    ({"DEBUG": True}, "DEBUG"),
    ({"LU_ALLOW_SERVER_SEALING": True}, "LU_ALLOW_SERVER_SEALING"),
    ({"LU_JWT_ALGORITHM": "HS256"}, "RS256"),
])
def test_each_dev_setting_is_refused(over, needle):
    found = prod_guard.problems(_good(**over))
    assert any(needle in p for p in found), found
    with pytest.raises(RuntimeError, match="Refusing to start"):
        prod_guard.enforce(_good(**over))


def test_rate_limit_switch_is_refused():
    assert prod_guard.problems(_good(), "false")
    assert prod_guard.problems(_good(), "true") == []


def test_messages_never_contain_secret_values():
    bad = _good(LU_ID_HASH_SECRET="topsecretvalue", LU_JWT_PRIVATE_KEY_PEM="junkkey")
    text = " ".join(prod_guard.problems(bad))
    assert "topsecretvalue" not in text and "junkkey" not in text


def test_candidate_photo_must_be_https():
    ok = CandidateCreateRequest(candidate_number=1, full_name="Al Bee",
                                photo_url="https://example.org/a.jpg")
    assert ok.photo_url == "https://example.org/a.jpg"
    assert CandidateCreateRequest(candidate_number=1, full_name="Al Bee").photo_url is None
    for bad in ("http://example.org/a.jpg", "javascript:alert(1)",
                "https://", "https://a b.org/x.jpg", "ftp://x/y"):
        with pytest.raises(Exception):
            CandidateCreateRequest(candidate_number=1, full_name="Al Bee", photo_url=bad)

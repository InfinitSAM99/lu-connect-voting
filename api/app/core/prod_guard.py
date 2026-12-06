"""
Startup guard for production. Refuses to boot with dev-mode settings.

Messages name the setting, never its value, so nothing secret is logged.
"""
from cryptography.hazmat.primitives import serialization

SANDBOX_SENDER = "onboarding@resend.dev"


def _pem(raw: str) -> bytes:
    return raw.replace("\\n", "\n").encode()


def problems(s, rate_limit_env: str | None = None) -> list[str]:
    """Everything wrong with these settings for production. Empty = fine."""
    out: list[str] = []
    if not s.DATABASE_URL:
        out.append("DATABASE_URL is not set")
    if s.DEBUG:
        out.append("DEBUG must be false")
    if s.LU_ALLOW_SERVER_SEALING:
        out.append("LU_ALLOW_SERVER_SEALING must be false (seal on the phone)")
    if s.LU_ENABLE_API_DOCS:
        out.append("LU_ENABLE_API_DOCS must be false")
    if (rate_limit_env or "true").lower() == "false":
        out.append("LU_RATE_LIMIT_ENABLED must not be false")
    if s.LU_JWT_ALGORITHM != "RS256":
        out.append("LU_JWT_ALGORITHM must be RS256")
    for name, loader in (
        ("LU_JWT_PRIVATE_KEY_PEM",
         lambda b: serialization.load_pem_private_key(b, password=None)),
        ("LU_JWT_PUBLIC_KEY_PEM", serialization.load_pem_public_key),
    ):
        raw = getattr(s, name)
        if not raw:
            out.append(f"{name} is not set")
            continue
        try:
            loader(_pem(raw))
        except Exception:
            out.append(f"{name} is not a valid PEM key")
    if len(s.LU_ID_HASH_SECRET) < 32:
        out.append("LU_ID_HASH_SECRET must be 32+ characters")
    if not s.LU_RESEND_API_KEY:
        out.append("LU_RESEND_API_KEY is not set (dev mode leaks tokens)")
    if s.LU_RESEND_FROM_EMAIL.strip().lower() == SANDBOX_SENDER:
        out.append("LU_RESEND_FROM_EMAIL is the Resend sandbox sender")
    return out


def enforce(s, rate_limit_env: str | None = None) -> None:
    found = problems(s, rate_limit_env)
    if found:
        raise RuntimeError(
            "Refusing to start in production: " + "; ".join(found) + ".")

from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "LU-CONNECT-VOTING API"
    APP_VERSION: str = "0.1.0"
    DEBUG: bool = False
    DATABASE_URL: str = ""

    # "production" turns on the startup guard (app/core/prod_guard.py) and
    # switches off every dev-mode convenience. Any other value stops startup,
    # so a typo cannot silently leave the guard off.
    LU_ENV: Literal["development", "production"] = "development"

    # True lets POST /elections/{id}/vote encrypt on the server (the server
    # then sees the vote for a moment). Production must use phone-side
    # sealing only: POST /elections/{id}/vote/sealed.
    LU_ALLOW_SERVER_SEALING: bool = True

    # Interactive API docs. Leave off in production.
    LU_ENABLE_API_DOCS: bool = False
    # Comma-separated web origins allowed to call the API from a browser.
    # Empty means none.
    LU_CORS_ORIGINS: str = ""

    # ------------------------------------------------------------------
    # Milestone 2 — Authentication
    #
    # All values are prefixed LU_ so they are unambiguously LU INFINIT
    # platform secrets and cannot be confused with a third-party library
    # env var of similar name.
    #
    # Secrets default to empty strings so the app can be imported without
    # a .env (tests, tooling). Empty keys are NOT rejected at startup:
    # the first sign/verify call fails instead. They MUST be set in
    # api/.env or the hosting environment (e.g. Render's env var UI).
    # ------------------------------------------------------------------

    # JWT — RS256 asymmetric signing.
    # PEM contents are stored as single strings with literal "\n" for
    # newlines; pydantic-settings does not interpolate backslashes, so
    # the code that reads these will do .replace("\\n", "\n") once.
    LU_JWT_PRIVATE_KEY_PEM: str = Field(default="")
    LU_JWT_PUBLIC_KEY_PEM: str = Field(default="")
    LU_JWT_ALGORITHM: str = "RS256"
    LU_JWT_ISSUER: str = "lu-infinit"
    LU_JWT_AUDIENCE_ADMIN: str = "lu-connect-voting-admin"

    # HMAC key for student ID numbers. Never change it once data exists.
    LU_ID_HASH_SECRET: str = Field(default="")

    # Token lifespans (values in minutes / days; code converts to timedeltas).
    LU_JWT_ACCESS_TTL_MINUTES: int = 15
    LU_JWT_REFRESH_TTL_DAYS: int = 30

    # OTP (one-time code) lifespans, per role.
    LU_OTP_TTL_MINUTES_SUBADMIN: int = 10
    LU_OTP_TTL_MINUTES_FOUNDING: int = 30

    # OTP visible prefix — makes emailed codes recognizable and grep-able.
    LU_OTP_PREFIX: str = "LU-"

    # Resend (email delivery).
    LU_RESEND_API_KEY: str = ""
    LU_RESEND_FROM_EMAIL: str = "onboarding@resend.dev"
    LU_RESEND_FROM_NAME: str = "LU-Connect Voting"

    # Student magic links. If set, emails contain "<base>?token=<token>".
    # If empty (no frontend yet), the email shows the raw token instead.
    LU_STUDENT_LINK_BASE_URL: str = ""

    # Test database (separate Neon project; never the production URL).
    # Optional at import time so local dev doesn't require it, but
    # pytest will fail if it's missing.
    TEST_DATABASE_URL: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()

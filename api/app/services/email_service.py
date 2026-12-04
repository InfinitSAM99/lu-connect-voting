"""
Email delivery via Resend for LU-CONNECT-VOTING.

Design principles:

1. Fail-safe in development. If LU_RESEND_API_KEY is not set, the
   service logs the email to stdout and returns success WITHOUT
   contacting Resend. This lets us develop and test the full auth
   flow without a Resend account.

2. Fail-loud in production. If LU_RESEND_API_KEY IS set, any error
   from Resend is logged AND raised so the caller can translate it
   to a proper HTTP response. Silent failures in passwordless auth
   would lock users out; better to surface the error.

3. No plaintext secrets in logs. In production mode (API key set),
   the plaintext code is NOT logged — only a redacted placeholder.
   This prevents log leakage of one-time codes.

4. Plaintext code IS logged in dev mode (no API key). That is
   deliberate: without it, you cannot test the login flow locally.

Only one public function for now:

    send_admin_one_time_code(
        to_email, display_code, is_founding_admin
    )

which returns a small result object with `delivered: bool` and
`mode: Literal["resend", "dev_log"]`. Future email types (results
notifications, election reminders) will get sibling functions.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Literal

import resend

from app.core.config import settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EmailResult:
    delivered: bool
    mode: Literal["resend", "dev_log"]


class EmailDeliveryError(RuntimeError):
    """Raised when Resend rejects the send request."""


def _resend_configured() -> bool:
    return bool(settings.LU_RESEND_API_KEY)


def send_admin_one_time_code(
    *,
    to_email: str,
    display_code: str,
    is_founding_admin: bool,
) -> EmailResult:
    """
    Send an admin one-time code by email.

    Parameters
    ----------
    to_email
        Recipient address. Must be a syntactically valid email — the
        caller is responsible for validation; this service does not
        re-validate (it would duplicate Pydantic work).
    display_code
        The prefixed, dash-separated code as it should appear to the
        user, e.g. "LU-A1B2-C3D4".
    is_founding_admin
        Selects the email template. Founding admins receive a longer
        expiry message and a link to the "you were assigned by LU
        INFINIT" explanation. Sub-admins receive the shorter variant.

    Returns
    -------
    EmailResult with delivered=True and mode set to either "resend"
    (real email sent) or "dev_log" (API key absent; printed to stdout).
    """
    if is_founding_admin:
        subject = f"Your LU-Connect Voting founding admin code: {display_code}"
        intro = (
            "You have been assigned as the founding administrator for your "
            "university on LU-Connect Voting by LU INFINIT."
        )
        expiry_note = (
            "This code expires in 30 minutes and can be used once. "
            "If it expires, contact LU INFINIT for a new one."
        )
    else:
        subject = f"Your LU-Connect Voting admin invitation: {display_code}"
        intro = (
            "You have been invited as an administrator on LU-Connect Voting "
            "by your university's founding administrator."
        )
        expiry_note = (
            "This code expires in 10 minutes and can be used once. "
            "If it expires, ask your founding administrator to reissue it."
        )

    text_body = (
        f"{intro}\n"
        f"\n"
        f"Your one-time code is: {display_code}\n"
        f"\n"
        f"{expiry_note}\n"
        f"\n"
        f"If you did not expect this email, you can safely ignore it.\n"
        f"\n"
        f"— LU-Connect Voting\n"
    )

    html_body = (
        f"<p>{intro}</p>"
        f"<p style='font-family:monospace;font-size:20px;"
        f"letter-spacing:2px;background:#f4f4f4;padding:12px;"
        f"display:inline-block;border-radius:6px'>{display_code}</p>"
        f"<p>{expiry_note}</p>"
        f"<p style='color:#888;font-size:12px'>"
        f"If you did not expect this email, you can safely ignore it.</p>"
        f"<p style='color:#888;font-size:12px'>— LU-Connect Voting</p>"
    )

    if not _resend_configured():
        logger.warning(
            "RESEND DISABLED (dev mode). Would have sent email to %s.\n"
            "  Subject: %s\n"
            "  Code:    %s",
            to_email,
            subject,
            display_code,
        )
        return EmailResult(delivered=True, mode="dev_log")

    resend.api_key = settings.LU_RESEND_API_KEY

    params = {
        "from": f"{settings.LU_RESEND_FROM_NAME} <{settings.LU_RESEND_FROM_EMAIL}>",
        "to": [to_email],
        "subject": subject,
        "text": text_body,
        "html": html_body,
    }

    try:
        result = resend.Emails.send(params)
    except Exception as exc:
        logger.error(
            "Resend delivery failed for %s: %s",
            to_email,
            type(exc).__name__,
        )
        raise EmailDeliveryError(
            "Email could not be delivered. Please try again later."
        ) from exc

    email_id = result.get("id") if isinstance(result, dict) else getattr(result, "id", None)
    logger.info(
        "Sent admin one-time code to %s (resend id=%s, founding=%s)",
        to_email,
        email_id,
        is_founding_admin,
    )
    return EmailResult(delivered=True, mode="resend")


def send_student_magic_link(
    *,
    to_email: str,
    token: str,
    purpose: Literal["activation", "login"],
) -> EmailResult:
    """
    Email a student a magic-link token (account activation or login).

    If LU_STUDENT_LINK_BASE_URL is set the email contains a link to it
    with ?token=...; otherwise the raw token is shown. Dev mode (no
    Resend key) logs the token instead of sending, like the admin code.
    """
    if purpose == "activation":
        subject = "Activate your LU-Connect Voting account"
        intro = (
            "Your university has registered you on LU-Connect Voting. "
            "Use the details below to activate your account."
        )
        expiry_note = "This link expires in 7 days and can be used once."
    else:
        subject = "Your LU-Connect Voting login link"
        intro = "Use the details below to sign in to LU-Connect Voting."
        expiry_note = "This link expires in 30 minutes and can be used once."

    base = settings.LU_STUDENT_LINK_BASE_URL.strip()
    if base:
        sep = "&" if "?" in base else "?"
        action = f"{base}{sep}token={token}"
        text_action = f"Open this link: {action}"
        html_action = f"<p><a href='{action}'>Open LU-Connect Voting</a></p>"
    else:
        text_action = f"Your one-time token is: {token}"
        html_action = (
            f"<p style='font-family:monospace;background:#f4f4f4;"
            f"padding:12px;display:inline-block;border-radius:6px'>{token}</p>"
        )

    text_body = (
        f"{intro}\n\n{text_action}\n\n{expiry_note}\n\n"
        f"If you did not expect this email, you can safely ignore it.\n\n"
        f"\u2014 LU-Connect Voting\n"
    )
    html_body = (
        f"<p>{intro}</p>{html_action}<p>{expiry_note}</p>"
        f"<p style='color:#888;font-size:12px'>"
        f"If you did not expect this email, you can safely ignore it.</p>"
        f"<p style='color:#888;font-size:12px'>\u2014 LU-Connect Voting</p>"
    )

    if not _resend_configured():
        logger.warning(
            "RESEND DISABLED (dev mode). Would have sent %s email to %s.\n"
            "  Subject: %s\n"
            "  Token:   %s",
            purpose,
            to_email,
            subject,
            token,
        )
        return EmailResult(delivered=True, mode="dev_log")

    resend.api_key = settings.LU_RESEND_API_KEY
    params = {
        "from": f"{settings.LU_RESEND_FROM_NAME} <{settings.LU_RESEND_FROM_EMAIL}>",
        "to": [to_email],
        "subject": subject,
        "text": text_body,
        "html": html_body,
    }

    try:
        result = resend.Emails.send(params)
    except Exception as exc:
        logger.error(
            "Resend delivery failed for %s: %s", to_email, type(exc).__name__
        )
        raise EmailDeliveryError(
            "Email could not be delivered. Please try again later."
        ) from exc

    email_id = result.get("id") if isinstance(result, dict) else getattr(result, "id", None)
    logger.info(
        "Sent student %s link to %s (resend id=%s)", purpose, to_email, email_id
    )
    return EmailResult(delivered=True, mode="resend")


def send_new_login_notice(*, to_email: str) -> None:
    """Warn a student of a new login. Never raises: login must not fail."""
    subject = "New login to your LU-Connect Voting account"
    body = (
        "Your account was just signed in again, and the earlier session "
        "was signed out.\n\nIf this was not you, secure your email account "
        "and contact your university election office."
    )
    if not _resend_configured():
        logger.warning("RESEND DISABLED (dev mode). New login notice not sent.")
        return
    try:
        resend.api_key = settings.LU_RESEND_API_KEY
        resend.Emails.send({
            "from": f"{settings.LU_RESEND_FROM_NAME} <{settings.LU_RESEND_FROM_EMAIL}>",
            "to": [to_email],
            "subject": subject,
            "text": body,
        })
    except Exception as exc:
        logger.error("New login notice failed: %s", type(exc).__name__)

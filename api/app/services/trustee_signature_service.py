"""
Trustee signatures: checked, then stored and published.

A signature is accepted only if it verifies against the trustee signing keys
that were put on file with the election key (and are locked with it), for
exactly this election, this kind and this fingerprint. "key" signatures
confirm the election key before voting; "close" signatures confirm the
observer fingerprint after voting. NEEDS INDEPENDENT SECURITY REVIEW.
"""
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core import signing
from app.models.voting import ElectionKey, ElectionResult, TrusteeSignature
from app.services import ballot_audit_service as audit
from app.services import election_service as es

KEY_STATES = ("draft", "nominations", "scheduled")
CLOSE_STATES = ("closed", "certified", "archived")


class SignatureRejected(es.ElectionError):
    """The signature is not valid for this election right now."""


def _count(session, election_id, kind, subject) -> int:
    return session.execute(
        select(func.count(func.distinct(TrusteeSignature.trustee))).where(
            TrusteeSignature.election_id == election_id,
            TrusteeSignature.kind == kind,
            TrusteeSignature.subject == subject,
        )
    ).scalar_one()


def submit(session, *, election_id, university_id, kind: str, line: str,
           subject: str | None = None) -> dict:
    election = es._load_election(
        session, election_id=election_id, university_id=university_id)
    key = session.get(ElectionKey, election_id)
    if key is None or not key.ceremony or not key.trustee_signing_keys:
        raise SignatureRejected(
            "Upload the trustee signing keys with the election key first.")

    if kind == "key":
        if election.status not in KEY_STATES:
            raise es.ElectionLocked("The election key can no longer be signed.")
        if key.tested_at is None:
            raise SignatureRejected("Test the election key before it is signed.")
        subject = key.fingerprint
    elif kind == "close":
        if election.status not in CLOSE_STATES:
            raise es.ElectionLocked(
                "Close signatures are accepted only after voting has closed.")
        # Raises ResultsNotAvailable (409) for an election archived early.
        subject = audit.observer_report(
            session, election_id=election_id)["fingerprint"]
    elif kind == "result":
        if election.status not in CLOSE_STATES:
            raise es.ElectionLocked(
                "Result signatures are accepted only after voting has closed.")
        # The subject is the digest of a result that was submitted first.
        if not subject or session.get(ElectionResult, (election_id, subject)) is None:
            raise SignatureRejected(
                "Submit the result first, then sign its digest.")
    else:
        raise SignatureRejected("Unknown signature kind.")

    try:
        trustee = signing.verify_line(
            line.strip(), key.trustee_signing_keys, key.ceremony,
            election_id, subject, kind)
    except signing.SignatureError as exc:
        raise SignatureRejected(str(exc))

    inserted = session.execute(
        pg_insert(TrusteeSignature.__table__)
        .values(election_id=election_id, kind=kind, trustee=int(trustee),
                subject=subject, signature=line.strip())
        .on_conflict_do_nothing()
        .returning(TrusteeSignature.__table__.c.trustee)
    ).first()
    return {
        "kind": kind,
        "trustee": int(trustee),
        "recorded": inserted is not None,
        "trustees_signed": _count(session, election_id, kind, subject),
    }

"""Which submitted result, if any, has two trustee signatures."""
from sqlalchemy import func, select

from app.models.voting import ElectionResult, TrusteeSignature


def signed_digest(session, election_id) -> str | None:
    """Digest of a submitted result that two different trustees have signed."""
    return session.execute(
        select(TrusteeSignature.subject)
        .where(
            TrusteeSignature.election_id == election_id,
            TrusteeSignature.kind == "result",
            TrusteeSignature.subject.in_(
                select(ElectionResult.digest).where(
                    ElectionResult.election_id == election_id)),
        )
        .group_by(TrusteeSignature.subject)
        .having(func.count(func.distinct(TrusteeSignature.trustee)) >= 2)
        .limit(1)
    ).scalar_one_or_none()

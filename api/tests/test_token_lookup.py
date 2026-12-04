import uuid

import pytest

from app.models.membership import UniversityMember
from app.services import student_auth_service as svc


def test_wrong_secret_rejected_right_token_works(db_session, make_founding_admin):
    uni_id, _ = make_founding_admin()
    student = UniversityMember(
        id=uuid.uuid4(), university_id=uni_id, email="t@example.org",
        full_name="T", role="student", status="pending",
        is_founding_admin=False, admission_number="S1",
    )
    db_session.add(student)
    db_session.commit()
    token = svc.issue_activation_token(db_session, member_id=student.id)
    db_session.commit()

    head, secret = token.split(".")
    with pytest.raises(svc.InvalidStudentToken):
        svc.consume_student_token(db_session, token=head + "." + secret[::-1])
    db_session.rollback()

    assert svc.consume_student_token(db_session, token=token).member.id == student.id

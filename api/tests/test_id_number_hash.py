import pytest

from app.core import security
from app.core.config import settings
from app.models.membership import UniversityMember


def _import(client, db_session, admin_id, rows):
    admin = db_session.get(UniversityMember, admin_id)
    token = security.sign_access_token(
        member_id=str(admin.id),
        university_id=str(admin.university_id),
        role="admin",
        is_founding_admin=True,
    )
    csv = "admission_number,full_name,email,course,id_number\n"
    csv += "".join(
        f"{adm},Student,{adm.lower()}@example.org,Math,{idn}\n" for adm, idn in rows
    )
    r = client.post(
        "/students/import",
        files={"file": ("s.csv", csv.encode(), "text/csv")},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200
    return r.json()


def test_duplicate_id_in_one_file(client, db_session, make_founding_admin):
    _, admin_id = make_founding_admin()
    data = _import(client, db_session, admin_id, [("S1", "ab 123"), ("S2", "AB123")])
    assert data["success_count"] == 1
    assert data["errors"][0]["reason"] == "ID number is already registered."


def test_duplicate_id_across_imports(client, db_session, make_founding_admin):
    _, admin_id = make_founding_admin()
    _import(client, db_session, admin_id, [("S1", "12345678")])
    data = _import(client, db_session, admin_id, [("S2", "12345678")])
    assert data["success_count"] == 0
    assert data["errors"][0]["reason"] == "ID number is already registered."


def test_same_id_allowed_at_other_university(client, db_session, make_founding_admin):
    _, first = make_founding_admin()
    _, second = make_founding_admin()
    _import(client, db_session, first, [("S1", "12345678")])
    data = _import(client, db_session, second, [("S2", "12345678")])
    assert data["success_count"] == 1


def test_rows_without_id_do_not_collide(client, db_session, make_founding_admin):
    _, admin_id = make_founding_admin()
    data = _import(client, db_session, admin_id, [("S1", ""), ("S2", "")])
    assert data["success_count"] == 2


def test_missing_secret_fails(monkeypatch):
    monkeypatch.setattr(settings, "LU_ID_HASH_SECRET", "")
    with pytest.raises(RuntimeError):
        security.hash_id_number("123", "uni")

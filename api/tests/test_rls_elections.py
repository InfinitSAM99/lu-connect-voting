"""RLS pilot: tenants cannot see or touch each other's elections."""
import uuid

import pytest
from sqlalchemy import text


def _seed_election(db_session, uni_id) -> uuid.UUID:
    eid = uuid.uuid4()
    db_session.execute(
        text(
            "INSERT INTO elections (id, university_id, name, status) "
            "VALUES (:id, :u, 'RLS test', 'draft')"
        ),
        {"id": eid, "u": uni_id},
    )
    db_session.commit()
    return eid


def _as_app(conn, tenant):
    conn.execute(text("SET LOCAL ROLE lu_app"))
    if tenant is not None:
        conn.execute(
            text("SELECT set_config('app.university_id', :u, true)"),
            {"u": str(tenant)},
        )


@pytest.fixture()
def two_tenants(db_session, make_university, test_engine):
    with test_engine.connect() as c:
        has_role = c.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = 'lu_app'")
        ).first()
    if not has_role:
        pytest.skip("lu_app role missing on this database")
    a, b = make_university("a"), make_university("b")
    return a, b, _seed_election(db_session, a), _seed_election(db_session, b)


def test_tenant_sees_only_own_elections(two_tenants, test_engine):
    a, b, ea, eb = two_tenants
    with test_engine.connect() as conn, conn.begin():
        _as_app(conn, a)
        ids = {r[0] for r in conn.execute(text("SELECT id FROM elections"))}
    assert ids == {ea}


def test_no_tenant_sees_nothing(two_tenants, test_engine):
    with test_engine.connect() as conn, conn.begin():
        _as_app(conn, None)
        n = conn.execute(text("SELECT count(*) FROM elections")).scalar()
    assert n == 0


def test_cannot_insert_into_other_tenant(two_tenants, test_engine):
    a, b, _, _ = two_tenants
    with pytest.raises(Exception, match="row-level security"):
        with test_engine.connect() as conn, conn.begin():
            _as_app(conn, a)
            conn.execute(
                text(
                    "INSERT INTO elections (id, university_id, name, status) "
                    "VALUES (:id, :u, 'evil', 'draft')"
                ),
                {"id": uuid.uuid4(), "u": b},
            )


def test_cannot_update_other_tenant(two_tenants, test_engine):
    a, b, _, eb = two_tenants
    with test_engine.connect() as conn, conn.begin():
        _as_app(conn, a)
        res = conn.execute(
            text("UPDATE elections SET name = 'hacked' WHERE id = :i"),
            {"i": eb},
        )
    assert res.rowcount == 0

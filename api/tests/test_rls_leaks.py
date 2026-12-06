"""RLS isolation: tenant A can never read or change tenant B's rows."""
import uuid

import pytest
from sqlalchemy import text


def _as_app(conn, tenant):
    conn.execute(text("SET LOCAL ROLE lu_app"))
    if tenant is not None:
        conn.execute(
            text("SELECT set_config('app.university_id', :u, true)"),
            {"u": str(tenant)},
        )


def _seed(db, uni_id):
    """Insert one row per tenant table as the owner. Returns
    {table: (key_column, key_value)}."""
    mid = db.execute(
        text("SELECT id FROM university_members WHERE university_id = :u "
             "ORDER BY created_at LIMIT 1"),
        {"u": uni_id},
    ).scalar()
    eid, pid, cid, sid, iid, tid, kid, bid = (uuid.uuid4() for _ in range(8))
    p = {
        "u": uni_id, "mid": mid, "eid": eid, "pid": pid, "cid": cid,
        "sid": sid, "iid": iid, "tid": tid, "kid": kid, "bid": bid,
        "h1": uuid.uuid4().hex, "h2": uuid.uuid4().hex,
        "h3": uuid.uuid4().hex, "h4": uuid.uuid4().hex,
        "rh": uuid.uuid4().hex * 2,
    }
    for sql in (
        "INSERT INTO elections (id, university_id, name, status) "
        "VALUES (:eid, :u, 'leak test', 'draft')",
        "INSERT INTO election_positions (id, election_id, title, "
        "display_order, created_at) VALUES (:pid, :eid, 'Chair', 1, now())",
        "INSERT INTO candidates (id, position_id, candidate_number, "
        "full_name, status, created_at) "
        "VALUES (:cid, :pid, 1, 'Cand', 'pending', now())",
        "INSERT INTO admin_sessions (id, member_id, token_hash, "
        "created_at, expires_at) "
        "VALUES (:sid, :mid, :h1, now(), now() + interval '1 day')",
        "INSERT INTO admin_invitation_codes (id, member_id, code_hash, "
        "created_at, expires_at) "
        "VALUES (:iid, :mid, :h2, now(), now() + interval '1 day')",
        "INSERT INTO student_auth_tokens (id, member_id, token_hash, "
        "purpose, created_at, expires_at) "
        "VALUES (:tid, :mid, :h3, 'login', now(), now() + interval '1 day')",
        "INSERT INTO election_keys (election_id, public_key, fingerprint) "
        "VALUES (:eid, 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=', "
        "'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa')",
        "INSERT INTO audit_log (university_id, action) VALUES (:u, :h4)",
        "INSERT INTO election_results (election_id, digest, result) "
        "VALUES (:eid, :rh, CAST('{}' AS jsonb))",
        "INSERT INTO trustee_signatures (election_id, kind, trustee, "
        "subject, signature) VALUES (:eid, 'key', 1, :h1, 'sig')",
        "INSERT INTO voter_participation (election_id, member_id) "
        "VALUES (:eid, :mid)",
        "INSERT INTO ballots (id, election_id, ciphertext, receipt_hash) "
        "VALUES (gen_random_uuid(), :eid, decode('00', 'hex'), :rh)",
        "INSERT INTO university_api_keys (id, university_id, name, key_hash) "
        "VALUES (:kid, :u, 'leak test', :h4)",
        "INSERT INTO student_import_batches (id, university_id, uploaded_by, "
        "filename, total_rows, success_count, error_count) "
        "VALUES (:bid, :u, :mid, 'leak.csv', 1, 1, 0)",
    ):
        db.execute(text(sql), p)
    db.commit()
    return {
        "universities": ("id", uni_id),
        "university_members": ("id", mid),
        "elections": ("id", eid),
        "election_positions": ("id", pid),
        "candidates": ("id", cid),
        "admin_sessions": ("id", sid),
        "admin_invitation_codes": ("id", iid),
        "student_auth_tokens": ("id", tid),
        "election_keys": ("election_id", eid),
        "trustee_signatures": ("election_id", eid),
        "election_results": ("election_id", eid),
        "audit_log": ("action", p["h4"]),
        "voter_participation": ("election_id", eid),
        "ballots": ("election_id", eid),
        "university_api_keys": ("id", kid),
        "student_import_batches": ("id", bid),
    }


@pytest.fixture()
def tenants(db_session, make_founding_admin, test_engine):
    with test_engine.connect() as c:
        if not c.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = 'lu_app'")
        ).first():
            pytest.skip("lu_app role missing on this database")
    a, _ = make_founding_admin()
    b, _ = make_founding_admin()
    return a, b, _seed(db_session, a), _seed(db_session, b)


def test_tenant_sees_only_own_rows(tenants, test_engine):
    a, b, seed_a, seed_b = tenants
    bad = []
    with test_engine.connect() as conn, conn.begin():
        _as_app(conn, a)
        for table, (col, va) in seed_a.items():
            vb = seed_b[table][1]
            got = {str(r[0]) for r in conn.execute(
                text(f"SELECT {col} FROM {table}"))}
            if str(va) not in got:
                bad.append(f"{table}: cannot see its own row")
            if str(vb) in got:
                bad.append(f"{table}: LEAK, sees tenant B's row")
    assert not bad, "\n".join(bad)


def test_no_tenant_sees_nothing(tenants, test_engine):
    _a, _b, seed_a, _sb = tenants
    bad = []
    with test_engine.connect() as conn, conn.begin():
        _as_app(conn, None)
        for table in seed_a:
            n = conn.execute(text(f"SELECT count(*) FROM {table}")).scalar()
            if n != 0:
                bad.append(f"{table}: {n} rows visible with no tenant")
    assert not bad, "\n".join(bad)


def test_cannot_update_or_delete_other_tenant(tenants, test_engine):
    a, b, seed_a, seed_b = tenants
    bad = []
    for table, (col, _va) in seed_a.items():
        vb = seed_b[table][1]
        for sql in (
            f"UPDATE {table} SET {col} = {col} WHERE {col} = :v",
            f"DELETE FROM {table} WHERE {col} = :v",
        ):
            try:
                with test_engine.connect() as conn, conn.begin():
                    _as_app(conn, a)
                    n = conn.execute(text(sql), {"v": vb}).rowcount
                if n:
                    bad.append(f"{table}: '{sql.split()[0]}' hit {n} B row(s)")
            except Exception:
                pass  # permission denied or trigger: also a block
    with test_engine.connect() as conn:  # owner view
        for table, (col, _va) in seed_b.items():
            n = conn.execute(
                text(f"SELECT count(*) FROM {table} WHERE {col} = :v"),
                {"v": seed_b[table][1]},
            ).scalar()
            if n < 1:
                bad.append(f"{table}: tenant B's row was changed or removed")
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize(
    "sql_key",
    ["position", "candidate", "ballot", "api_key", "import_batch"],
)
def test_cannot_insert_under_other_tenant(tenants, test_engine, sql_key):
    a, b, seed_a, seed_b = tenants
    sqls = {
        "position": (
            "INSERT INTO election_positions (id, election_id, title, "
            "display_order, created_at) "
            "VALUES (gen_random_uuid(), :e, 'X', 2, now())",
            {"e": seed_b["elections"][1]},
        ),
        "candidate": (
            "INSERT INTO candidates (id, position_id, candidate_number, "
            "full_name, status, created_at) "
            "VALUES (gen_random_uuid(), :p, 2, 'X', 'pending', now())",
            {"p": seed_b["election_positions"][1]},
        ),
        "ballot": (
            "INSERT INTO ballots (id, election_id, ciphertext, receipt_hash) "
            "VALUES (gen_random_uuid(), :e, decode('00', 'hex'), :h)",
            {"e": seed_b["elections"][1], "h": uuid.uuid4().hex * 2},
        ),
        "api_key": (
            "INSERT INTO university_api_keys (id, university_id, name, "
            "key_hash) VALUES (gen_random_uuid(), :u, 'X', :h)",
            {"u": b, "h": uuid.uuid4().hex},
        ),
        "import_batch": (
            "INSERT INTO student_import_batches (id, university_id, "
            "uploaded_by, filename, total_rows, success_count, error_count) "
            "VALUES (gen_random_uuid(), :u, :m, 'x.csv', 1, 1, 0)",
            {"u": b, "m": seed_b["university_members"][1]},
        ),
    }
    sql, params = sqls[sql_key]
    with pytest.raises(Exception, match="row-level security"):
        with test_engine.connect() as conn, conn.begin():
            _as_app(conn, a)
            conn.execute(text(sql), params)

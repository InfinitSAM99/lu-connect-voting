"""Tests for GET /universities (public login picker) and its lookup function."""
import uuid

from sqlalchemy import text


def _insert(db_session, name, slug):
    uid = uuid.uuid4()
    db_session.execute(
        text(
            "INSERT INTO universities (id, name, slug, country) "
            "VALUES (:id, :name, :slug, 'KE')"
        ),
        {"id": uid, "name": name, "slug": slug},
    )
    db_session.commit()
    return uid


def test_list_is_public_and_returns_only_name_and_slug(client, make_university):
    make_university("alpha")
    r = client.get("/universities")  # no Authorization header, no tenant
    assert r.status_code == 200
    rows = r.json()
    assert rows
    for row in rows:
        assert set(row) == {"name", "slug"}
    assert any(row["slug"].startswith("alpha-") for row in rows)


def test_list_is_ordered_by_name(client, db_session):
    tag = uuid.uuid4().hex[:6]
    _insert(db_session, f"Zeta {tag}", f"zeta-{tag}")
    _insert(db_session, f"Alpha {tag}", f"alpha-{tag}")
    r = client.get("/universities")
    assert r.status_code == 200
    ours = [row["name"] for row in r.json() if tag in row["name"]]
    assert ours == [f"Alpha {tag}", f"Zeta {tag}"]


def test_hyphenated_slug_resolves_for_login_lookup(db_session):
    tag = uuid.uuid4().hex[:6]
    uid = _insert(db_session, f"Hyphen {tag}", f"ndu-k-{tag}")
    found = db_session.execute(
        text("SELECT tenant_for_slug(:s)"), {"s": f"ndu-k-{tag}"}
    ).scalar()
    assert found == uid

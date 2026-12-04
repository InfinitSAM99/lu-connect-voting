"""Tests for Postgres-backed rate limiting."""
from fastapi.testclient import TestClient

LOGIN_BODY = {"email": "nobody@example.org", "university_slug": "no-such-uni"}


def test_disabled_by_default_in_tests(client: TestClient):
    for _ in range(8):
        r = client.post("/auth/student/login", json=LOGIN_BODY)
        assert r.status_code == 200


def test_login_limited_after_five_requests(client: TestClient, monkeypatch):
    monkeypatch.setenv("LU_RATE_LIMIT_ENABLED", "true")
    for _ in range(5):
        r = client.post("/auth/student/login", json=LOGIN_BODY)
        assert r.status_code == 200
    r = client.post("/auth/student/login", json=LOGIN_BODY)
    assert r.status_code == 429
    assert r.json()["detail"]["error"] == "rate_limited"
    assert int(r.headers["Retry-After"]) >= 1


def test_limits_are_per_scope(client: TestClient, monkeypatch):
    monkeypatch.setenv("LU_RATE_LIMIT_ENABLED", "true")
    for _ in range(6):
        client.post("/auth/student/login", json=LOGIN_BODY)
    # Login is exhausted, but activate has its own counter.
    r = client.post("/auth/student/activate", json={"token": "lu_activate_bogus"})
    assert r.status_code != 429

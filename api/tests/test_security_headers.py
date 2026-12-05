"""Security headers are present on successful and error responses."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.security_headers import SecurityHeadersMiddleware

EXPECTED = {
    "strict-transport-security": "max-age=31536000; includeSubDomains",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "no-referrer",
    "cache-control": "no-store",
    "content-security-policy": "default-src 'none'; frame-ancestors 'none'",
}


@pytest.mark.parametrize(
    "method, path, status",
    [
        ("GET", "/health", 200),
        ("GET", "/no-such-page", 404),
        ("GET", "/students/me", 401),
        ("POST", "/auth/refresh", 422),
    ],
)
def test_headers_on_response(client, method, path, status):
    r = client.request(method, path)
    assert r.status_code == status
    for name, value in EXPECTED.items():
        assert r.headers.get(name) == value, name


def test_docs_keep_headers_but_no_csp():
    app = FastAPI()  # docs are off in the real app by default
    app.add_middleware(SecurityHeadersMiddleware)
    with TestClient(app) as c:
        r = c.get("/docs")
    assert r.status_code == 200
    assert "content-security-policy" not in r.headers
    assert r.headers["x-frame-options"] == "DENY"

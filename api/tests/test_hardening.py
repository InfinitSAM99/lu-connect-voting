"""API docs, request size limits and CORS."""
import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from app.core.body_limit import DEFAULT_LIMIT, PATH_LIMITS
from app.core.web_policy import docs_urls, parse_cors_origins


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_docs_are_off_by_default(client, path):
    assert client.get(path).status_code == 404


def test_docs_can_be_enabled():
    with TestClient(FastAPI(**docs_urls(True))) as c:
        assert c.get("/openapi.json").status_code == 200


def test_oversized_body_is_refused(client):
    r = client.post("/auth/refresh", content=b"x" * (DEFAULT_LIMIT + 1))
    assert r.status_code == 413
    assert r.json()["detail"]["error"] == "request_too_large"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_oversized_chunked_body_is_refused(client):
    def chunks():
        for _ in range(5):
            yield b"x" * (DEFAULT_LIMIT // 4)

    assert client.post("/auth/refresh", content=chunks()).status_code == 413


def test_import_allows_a_larger_body(client):
    big = b"x" * (DEFAULT_LIMIT + 1)
    # Gets past the size limit and is stopped by authentication or parsing.
    r = client.post("/students/import", files={"file": ("a.csv", big)})
    assert r.status_code == 401

    huge = b"x" * (PATH_LIMITS["/students/import"] + 1)
    r = client.post("/students/import", files={"file": ("a.csv", huge)})
    assert r.status_code == 413


def test_no_outside_origin_allowed_by_default(client):
    r = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_listed_origin_is_allowed():
    app = FastAPI()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=parse_cors_origins("https://app.example/"),
    )
    with TestClient(app) as c:
        ok = c.get("/x", headers={"Origin": "https://app.example"})
        no = c.get("/x", headers={"Origin": "https://evil.example"})
    assert ok.headers["access-control-allow-origin"] == "https://app.example"
    assert "access-control-allow-origin" not in no.headers


def test_parse_origins():
    assert parse_cors_origins("") == []
    assert parse_cors_origins(
        " https://a.example , http://localhost:5173/ "
    ) == ["https://a.example", "http://localhost:5173"]


@pytest.mark.parametrize("bad", [
    "*", "https://*.example", "http://a.example", "a.example",
    "https://a.example/path", "https://user@a.example",
])
def test_bad_origins_are_rejected(bad):
    with pytest.raises(ValueError):
        parse_cors_origins(bad)

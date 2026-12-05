"""
What browsers and visitors may reach: API docs and CORS.
"""
from urllib.parse import urlsplit

_LOCAL_HOSTS = {"localhost", "127.0.0.1"}


def docs_urls(enabled: bool) -> dict:
    """FastAPI arguments. Docs and the schema are off unless enabled."""
    return {
        "docs_url": "/docs" if enabled else None,
        "redoc_url": "/redoc" if enabled else None,
        "openapi_url": "/openapi.json" if enabled else None,
    }


def parse_cors_origins(raw: str) -> list[str]:
    """
    Comma-separated origins. Each must be https://host[:port], or http
    for localhost. A wildcard or anything else stops startup.
    """
    origins = []
    for item in raw.split(","):
        origin = item.strip().rstrip("/")
        if not origin:
            continue
        parts = urlsplit(origin)
        secure = parts.scheme == "https" or (
            parts.scheme == "http" and parts.hostname in _LOCAL_HOSTS
        )
        if (not secure or not parts.hostname or "*" in origin
                or parts.path or parts.query or parts.fragment
                or "@" in parts.netloc):
            raise ValueError(f"Invalid CORS origin: {origin!r}")
        origins.append(origin)
    return origins

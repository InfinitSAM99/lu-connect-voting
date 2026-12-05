"""
Request body size limits, as plain ASGI middleware.

An oversized Content-Length is refused straight away. The body is also
counted as it arrives, so a missing or false length cannot get past.
The body is held in memory before the app runs, which the limits keep
small.
"""
import json

DEFAULT_LIMIT = 256 * 1024
# Student CSV uploads (the whole multipart request).
PATH_LIMITS = {"/students/import": 2 * 1024 * 1024}


async def _reject(send):
    body = json.dumps({"detail": {
        "error": "request_too_large",
        "message": "The request body is too large.",
    }}).encode()
    await send({
        "type": "http.response.start",
        "status": 413,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
        ],
    })
    await send({"type": "http.response.body", "body": body})


class BodyLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = PATH_LIMITS.get(scope.get("path"), DEFAULT_LIMIT)

        for name, value in scope.get("headers", []):
            if name.lower() == b"content-length":
                if value.isdigit() and int(value) > limit:
                    await _reject(send)
                    return

        chunks = []
        size = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                return  # the client went away before sending everything
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > limit:
                await _reject(send)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break

        pending = [{"type": "http.request", "body": b"".join(chunks),
                    "more_body": False}]

        async def replay():
            if pending:
                return pending.pop()
            return await receive()

        await self.app(scope, replay, send)

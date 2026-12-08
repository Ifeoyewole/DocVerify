"""Small JSON-only API request envelope. PDFs never belong in the registry."""
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

MAX_API_BODY = 8 * 1024


class BoundedJSON:
    """Limit both declared and streamed bodies before FastAPI parses them."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (scope["type"] != "http" or not scope["path"].startswith("/api/")
                or scope["method"] not in {"POST", "PATCH", "PUT", "DELETE"}):
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)

        async def reject(status, detail):
            await JSONResponse({"detail": detail}, status_code=status,
                               headers={"Cache-Control": "no-store",
                                        "Referrer-Policy": "no-referrer",
                                        "X-Content-Type-Options": "nosniff"})(scope, receive, send)

        lengths = headers.getlist("content-length")
        if lengths:
            length = lengths[0]
            if len(lengths) != 1 or not length.isascii() or not length.isdecimal() or len(length) > 10:
                await reject(400, "Invalid request length")
                return
            if int(length) > MAX_API_BODY:
                await reject(413, "Request body too large")
                return
        if headers.get("content-encoding", "identity").strip().lower() != "identity":
            await reject(415, "Encoded request bodies are not supported")
            return

        content_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            if message["type"] != "http.request":
                await reject(400, "Invalid request body")
                return
            chunk = message.get("body", b"")
            if len(chunk) + len(body) > MAX_API_BODY:
                await reject(413, "Request body too large")
                return
            if chunk and content_type != "application/json":
                await reject(415, "Only JSON API requests are supported; do not upload documents")
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break
        if lengths and len(body) != int(lengths[0]):
            await reject(400, "Invalid request length")
            return

        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)

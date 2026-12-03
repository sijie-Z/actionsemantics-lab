"""ASGI-level capture of raw response status, headers and body chunks."""

from __future__ import annotations

from dataclasses import dataclass, field

from starlette.types import ASGIApp, Message, Receive, Scope, Send


@dataclass
class HttpRecord:
    method: str
    path: str
    status: int | None = None
    headers: dict[str, str] = field(default_factory=dict)
    body: bytearray = field(default_factory=bytearray)

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "")

    def body_text(self, limit: int | None = None) -> str:
        data = bytes(self.body)
        if limit is not None:
            data = data[:limit]
        return data.decode("utf-8", errors="replace")


class CaptureMiddleware:
    """Record every HTTP response sent by the wrapped ASGI app."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.records: list[HttpRecord] = []

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        record = HttpRecord(method=scope["method"], path=scope["path"])
        self.records.append(record)

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                record.status = message["status"]
                record.headers = {
                    key.decode("latin-1").lower(): value.decode("latin-1")
                    for key, value in message["headers"]
                }
            elif message["type"] == "http.response.body":
                record.body.extend(message.get("body", b""))
            await send(message)

        await self.app(scope, receive, send_wrapper)

    def find(self, *, content_type_contains: str = "", body_contains: str = "") -> list[HttpRecord]:
        matches: list[HttpRecord] = []
        for record in self.records:
            if content_type_contains and content_type_contains not in record.content_type:
                continue
            if body_contains and body_contains not in record.body_text():
                continue
            matches.append(record)
        return matches

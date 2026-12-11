"""JSON log formatting and request logging without request payloads or credentials."""

import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

request_id_context: ContextVar[str | None] = ContextVar("request_id", default=None)
logger = logging.getLogger("pebble_notes.requests")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        request_id = getattr(record, "request_id", request_id_context.get())
        if request_id:
            entry["request_id"] = request_id
        for field in (
            "method",
            "path",
            "status_code",
            "duration_ms",
            "note_id",
            "error_type",
        ):
            if hasattr(record, field):
                entry[field] = getattr(record, field)
        # Exception messages may contain user data; record only the exception class.
        if record.exc_info and record.exc_info[0]:
            entry["error_type"] = record.exc_info[0].__name__
        return json.dumps(entry)


class RequestLoggingMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        token = request_id_context.set(request_id)
        started = perf_counter()
        status_code = 500
        error_type = None

        async def send_response(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                message.setdefault("headers", []).append(
                    (b"x-request-id", request_id.encode("ascii"))
                )
            await send(message)

        try:
            await self.app(scope, receive, send_response)
        except Exception as error:
            error_type = type(error).__name__
            raise
        finally:
            try:
                route = scope.get("route")
                # Route templates exclude note IDs and arbitrary user-supplied paths.
                fields = {
                    "request_id": request_id,
                    "method": scope["method"],
                    "path": getattr(route, "path", "<unmatched>"),
                    "status_code": status_code,
                    "duration_ms": round((perf_counter() - started) * 1000, 3),
                }
                if error_type:
                    fields["error_type"] = error_type
                level = (
                    logging.ERROR if status_code >= 500 or error_type else logging.INFO
                )
                logger.log(level, "http_request", extra=fields)
            finally:
                request_id_context.reset(token)

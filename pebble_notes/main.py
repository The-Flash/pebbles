import logging
import os
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, ConfigDict, Field

from pebble_notes import __version__
from pebble_notes.logging import RequestLoggingMiddleware

logger = logging.getLogger("pebble_notes.app")


class NoteInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str = Field(
        min_length=1,
        max_length=200,
        description="Note title; surrounding whitespace is removed.",
        examples=["Learn Argo CD"],
    )
    content: str = Field(
        default="",
        max_length=10_000,
        description="Optional note text.",
        examples=["Deploy Pebble Notes to Kubernetes."],
    )


class Note(NoteInput):
    id: int = Field(description="Server-generated note identifier.", examples=[1])
    created_at: str = Field(
        description="Creation time in UTC; unchanged when a note is updated.",
        examples=["2026-12-01T12:00:00.000Z"],
    )


class ErrorResponse(BaseModel):
    detail: str = Field(description="Human-readable error message.")


class AppInfo(BaseModel):
    name: str
    docs: str
    health: str


class HealthResponse(BaseModel):
    status: str = Field(examples=["ok"])


def create_app(database_path: str | Path | None = None) -> FastAPI:
    path = Path(
        database_path
        if database_path is not None
        else os.environ.get("DATABASE_PATH", "data/pebble.db")
    )

    @contextmanager
    def database() -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        api_key = os.environ.get("API_KEY", "")
        if not api_key.strip():
            logger.error("startup_failed", extra={"error_type": "MissingAPIKey"})
            raise RuntimeError("API_KEY must be set to a non-empty secret")
        app.state.api_key = api_key.encode("utf-8")
        path.parent.mkdir(parents=True, exist_ok=True)
        with database() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT
                        (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                )"""
            )
        logger.info("application_started")
        try:
            yield
        finally:
            logger.info("application_stopped")

    app = FastAPI(
        title="Pebble Notes",
        description=(
            "Store notes in a local SQLite database. All **Notes** endpoints require "
            "an `X-API-Key` header. Click **Authorize** and enter your API key to try them. "
            "**System** endpoints and this documentation are public. "
            "Responses include an `X-Request-ID` header for finding the request in logs."
        ),
        version=__version__,
        lifespan=lifespan,
        openapi_tags=[
            {
                "name": "Notes",
                "description": "Create, list, read, replace, and delete notes.",
            },
            {
                "name": "System",
                "description": "Public application information and health checks.",
            },
        ],
    )
    app.add_middleware(RequestLoggingMiddleware)

    @app.exception_handler(Exception)
    async def internal_error(request: Request, error: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error"},
            headers={"X-Request-ID": request.state.request_id},
        )

    api_key_header = APIKeyHeader(
        name="X-API-Key",
        auto_error=False,
        description="The shared API key configured through the server's API_KEY environment variable.",
    )

    def require_api_key(key: str | None = Depends(api_key_header)) -> None:
        if key is None or not secrets.compare_digest(
            key.encode("utf-8"), app.state.api_key
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing or invalid API key",
                headers={"WWW-Authenticate": "APIKey"},
            )

    notes = APIRouter(
        prefix="/notes",
        tags=["Notes"],
        dependencies=[Depends(require_api_key)],
        responses={
            401: {
                "model": ErrorResponse,
                "description": "Missing or invalid X-API-Key header.",
            },
            500: {"model": ErrorResponse, "description": "Unexpected server error."},
        },
    )
    not_found = {
        404: {"model": ErrorResponse, "description": "No note exists with this ID."}
    }

    def find_note(connection: sqlite3.Connection, note_id: int) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM notes WHERE id = ?", (note_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Note not found")
        return row

    @app.get(
        "/",
        tags=["System"],
        summary="Get application information",
        response_model=AppInfo,
    )
    def root() -> dict[str, str]:
        return {"name": "Pebble Notes", "docs": "/docs", "health": "/health"}

    @app.get(
        "/health",
        tags=["System"],
        summary="Check server and database health",
        response_model=HealthResponse,
        responses={
            500: {"model": ErrorResponse, "description": "Database is unavailable."}
        },
    )
    def health() -> dict[str, str]:
        with database() as connection:
            connection.execute("SELECT id FROM notes LIMIT 1").fetchone()
        return {"status": "ok"}

    @notes.post(
        "",
        response_model=Note,
        status_code=status.HTTP_201_CREATED,
        summary="Create a note",
        responses={
            201: {
                "description": "Note created.",
                "headers": {
                    "Location": {
                        "description": "URL of the created note.",
                        "schema": {"type": "string"},
                    },
                },
            }
        },
    )
    def create_note(note: NoteInput, response: Response) -> dict:
        """Create a note with a required title and optional content."""
        with database() as connection:
            cursor = connection.execute(
                "INSERT INTO notes (title, content) VALUES (?, ?)",
                (note.title, note.content),
            )
            saved = dict(find_note(connection, cursor.lastrowid))
        response.headers["Location"] = f"/notes/{saved['id']}"
        logger.info("note_created", extra={"note_id": saved["id"]})
        return saved

    @notes.get("", response_model=list[Note], summary="List notes")
    def list_notes(
        limit: int = Query(
            default=50, ge=1, le=100, description="Maximum number of notes to return."
        ),
        offset: int = Query(default=0, ge=0, description="Number of notes to skip."),
    ) -> list[dict]:
        """Return notes newest first, using limit and offset for pagination."""
        with database() as connection:
            rows = connection.execute(
                "SELECT * FROM notes ORDER BY id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return [dict(row) for row in rows]

    @notes.get(
        "/{note_id}", response_model=Note, summary="Get a note", responses=not_found
    )
    def get_note(note_id: int) -> dict:
        with database() as connection:
            return dict(find_note(connection, note_id))

    @notes.put(
        "/{note_id}", response_model=Note, summary="Replace a note", responses=not_found
    )
    def update_note(note_id: int, note: NoteInput) -> dict:
        """Replace title and content. Omitting content resets it to an empty string."""
        with database() as connection:
            find_note(connection, note_id)
            connection.execute(
                "UPDATE notes SET title = ?, content = ? WHERE id = ?",
                (note.title, note.content, note_id),
            )
            saved = dict(find_note(connection, note_id))
        logger.info("note_updated", extra={"note_id": note_id})
        return saved

    @notes.delete(
        "/{note_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        summary="Delete a note",
        responses=not_found,
    )
    def delete_note(note_id: int) -> Response:
        """Permanently delete a note; successful responses have no body."""
        with database() as connection:
            cursor = connection.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="Note not found")
        logger.info("note_deleted", extra={"note_id": note_id})
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    app.include_router(notes)
    return app


app = create_app()

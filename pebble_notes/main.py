import os
import sqlite3
from contextlib import contextmanager, asynccontextmanager
from pathlib import Path
from typing import Iterator

from fastapi import FastAPI, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field


class NoteInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    content: str = Field(default="", max_length=10_000)


class Note(NoteInput):
    id: int
    created_at: str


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
        yield

    app = FastAPI(
        title="Pebble Notes",
        description="A small notes API. Everything lives in a local SQLite file.",
        version="0.1.0",
        lifespan=lifespan,
    )

    def find_note(connection: sqlite3.Connection, note_id: int) -> sqlite3.Row:
        row = connection.execute(
            "SELECT * FROM notes WHERE id = ?", (note_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Note not found")
        return row

    @app.get("/")
    def root() -> dict[str, str]:
        return {"name": "Pebble Notes", "docs": "/docs", "health": "/health"}

    @app.get("/health")
    def health() -> dict[str, str]:
        with database() as connection:
            connection.execute("SELECT id FROM notes LIMIT 1").fetchone()
        return {"status": "ok"}

    @app.post("/notes", response_model=Note, status_code=status.HTTP_201_CREATED)
    def create_note(note: NoteInput, response: Response) -> dict:
        with database() as connection:
            cursor = connection.execute(
                "INSERT INTO notes (title, content) VALUES (?, ?)",
                (note.title, note.content),
            )
            saved = dict(find_note(connection, cursor.lastrowid))
        response.headers["Location"] = f"/notes/{saved['id']}"
        return saved

    @app.get("/notes", response_model=list[Note])
    def list_notes(
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> list[dict]:
        with database() as connection:
            rows = connection.execute(
                "SELECT * FROM notes ORDER BY id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return [dict(row) for row in rows]

    @app.get("/notes/{note_id}", response_model=Note)
    def get_note(note_id: int) -> dict:
        with database() as connection:
            return dict(find_note(connection, note_id))

    @app.put("/notes/{note_id}", response_model=Note)
    def update_note(note_id: int, note: NoteInput) -> dict:
        with database() as connection:
            find_note(connection, note_id)
            connection.execute(
                "UPDATE notes SET title = ?, content = ? WHERE id = ?",
                (note.title, note.content, note_id),
            )
            return dict(find_note(connection, note_id))

    @app.delete("/notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_note(note_id: int) -> Response:
        with database() as connection:
            cursor = connection.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="Note not found")
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return app


app = create_app()

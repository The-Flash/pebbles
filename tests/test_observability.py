import json
import logging
import sqlite3
import sys

import pytest
from fastapi.testclient import TestClient

from pebble_notes.logging import JsonFormatter, request_id_context
from pebble_notes.main import create_app


def test_exception_logs_exclude_exception_messages():
    try:
        raise ValueError("private-exception-value")
    except ValueError:
        record = logging.LogRecord(
            "uvicorn.error",
            logging.ERROR,
            __file__,
            1,
            "Exception in ASGI application",
            (),
            sys.exc_info(),
        )
    output = JsonFormatter().format(record)
    assert json.loads(output)["error_type"] == "ValueError"
    assert "private-exception-value" not in output


def request_logs(caplog):
    return [
        json.loads(JsonFormatter().format(record))
        for record in caplog.records
        if record.name == "pebble_notes.requests"
    ]


def test_json_request_logs_exclude_credentials_and_payloads(
    tmp_path, monkeypatch, caplog
):
    key = "private-test-credential"
    monkeypatch.setenv("API_KEY", key)
    caplog.set_level(logging.INFO, logger="pebble_notes")
    with TestClient(create_app(tmp_path / "notes.db")) as client:
        created = client.post(
            "/notes?secret=private-query-value",
            headers={"X-API-Key": key},
            json={"title": "private-title", "content": "private-content"},
        )
        note_id = created.json()["id"]
        fetched = client.get(f"/notes/{note_id}", headers={"X-API-Key": key})
        unmatched = client.get("/private-path-value")

    entries = request_logs(caplog)
    assert [entry["status_code"] for entry in entries] == [201, 200, 404]
    assert [entry["path"] for entry in entries] == [
        "/notes",
        "/notes/{note_id}",
        "<unmatched>",
    ]
    for entry, response in zip(entries, [created, fetched, unmatched]):
        assert entry["request_id"] == response.headers["X-Request-ID"]
        assert entry["duration_ms"] >= 0
        assert entry["level"] == "INFO"
        assert entry["timestamp"].endswith("+00:00")
    assert len({entry["request_id"] for entry in entries}) == 3
    serialized = "\n".join(JsonFormatter().format(record) for record in caplog.records)
    for private_value in [
        key,
        "private-title",
        "private-content",
        "private-query-value",
        "private-path-value",
    ]:
        assert private_value not in serialized
    events = [record.getMessage() for record in caplog.records]
    assert "application_started" in events
    assert "note_created" in events
    assert "application_stopped" in events
    assert request_id_context.get() is None


@pytest.mark.parametrize(
    "headers,payload,expected_status",
    [({}, {"title": "Valid"}, 401), ({"X-API-Key": "test-key"}, {"title": ""}, 422)],
)
def test_rejected_requests_are_logged(
    tmp_path, monkeypatch, caplog, headers, payload, expected_status
):
    monkeypatch.setenv("API_KEY", "test-key")
    caplog.set_level(logging.INFO, logger="pebble_notes")
    with TestClient(create_app(tmp_path / "notes.db")) as client:
        response = client.post("/notes", headers=headers, json=payload)
    entries = request_logs(caplog)
    assert len(entries) == 1
    assert entries[0]["status_code"] == expected_status
    assert entries[0]["request_id"] == response.headers["X-Request-ID"]


def test_database_errors_return_and_log_request_id(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("API_KEY", "test-key")
    database = tmp_path / "notes.db"
    caplog.set_level(logging.INFO, logger="pebble_notes")
    with TestClient(create_app(database), raise_server_exceptions=False) as client:
        with sqlite3.connect(database) as connection:
            connection.execute("DROP TABLE notes")
        response = client.get("/health")
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    (entry,) = request_logs(caplog)
    assert entry["status_code"] == 500
    assert entry["level"] == "ERROR"
    assert entry["error_type"] == "OperationalError"
    assert entry["request_id"] == response.headers["X-Request-ID"]
    assert request_id_context.get() is None


def test_swagger_documents_api_contract(tmp_path, monkeypatch):
    monkeypatch.setenv("API_KEY", "test-key")
    with TestClient(create_app(tmp_path / "notes.db")) as client:
        docs = client.get("/docs")
        schema = client.get("/openapi.json").json()
    assert docs.status_code == 200
    assert "SwaggerUIBundle" in docs.text
    assert {tag["name"] for tag in schema["tags"]} == {"Notes", "System"}
    assert (
        schema["components"]["securitySchemes"]["APIKeyHeader"]["name"] == "X-API-Key"
    )
    assert schema["components"]["schemas"]["NoteInput"]["properties"]["title"][
        "examples"
    ]
    for path, methods in schema["paths"].items():
        for operation in methods.values():
            assert operation["summary"]
            if path.startswith("/notes"):
                assert operation["tags"] == ["Notes"]
                assert operation["security"] == [{"APIKeyHeader": []}]
                assert "401" in operation["responses"]
                if "{note_id}" in path:
                    assert "404" in operation["responses"]
            else:
                assert "security" not in operation
    created = schema["paths"]["/notes"]["post"]["responses"]["201"]
    assert "Location" in created["headers"]
    assert (
        "content"
        not in schema["paths"]["/notes/{note_id}"]["delete"]["responses"]["204"]
    )

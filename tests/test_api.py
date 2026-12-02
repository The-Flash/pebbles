import pytest
from fastapi.testclient import TestClient

from pebble_notes.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "notes.db")) as client:
        yield client


def test_note_lifecycle(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/notes").json() == []

    response = client.post("/notes", json={"title": "Learn Argo CD", "content": "Start small"})
    assert response.status_code == 201
    note = response.json()
    url = response.headers["Location"]
    assert note["created_at"].endswith("Z")
    assert client.get(url).json() == note
    assert client.get("/notes").json() == [note]

    response = client.put(url, json={"title": "Deploy Pebble", "content": "Use GitOps"})
    assert response.status_code == 200
    assert response.json()["title"] == "Deploy Pebble"
    assert response.json()["created_at"] == note["created_at"]
    assert client.get(url).json() == response.json()

    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    assert client.delete(url).status_code == 404
    assert client.put(url, json={"title": "Missing"}).status_code == 404


@pytest.mark.parametrize("title", ["", "   ", "x" * 201])
def test_rejects_invalid_titles(client, title):
    assert client.post("/notes", json={"title": title}).status_code == 422
    assert client.get("/notes").json() == []


def test_pagination_and_validation(client):
    for title in ["First", "Second", "Third"]:
        assert client.post("/notes", json={"title": title}).status_code == 201
    notes = client.get("/notes?limit=1&offset=1").json()
    assert [note["title"] for note in notes] == ["Second"]
    assert client.get("/notes?limit=101").status_code == 422
    assert client.get("/notes?offset=-1").status_code == 422


def test_notes_survive_restart(tmp_path):
    path = tmp_path / "nested" / "notes.db"
    with TestClient(create_app(path)) as client:
        response = client.post("/notes", json={"title": "Keep me"})
        assert response.status_code == 201
        note = response.json()
    with TestClient(create_app(path)) as client:
        assert client.get(f"/notes/{note['id']}").json() == note

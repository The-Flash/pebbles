import pytest
from fastapi.testclient import TestClient

from pebble_notes.main import create_app


@pytest.fixture(autouse=True)
def api_key(monkeypatch):
    key = "test-only-api-key"
    monkeypatch.setenv("API_KEY", key)
    return key


@pytest.fixture
def client(tmp_path, api_key):
    with TestClient(
        create_app(tmp_path / "notes.db"), headers={"X-API-Key": api_key}
    ) as client:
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


def test_notes_survive_restart(tmp_path, api_key):
    path = tmp_path / "nested" / "notes.db"
    with TestClient(create_app(path), headers={"X-API-Key": api_key}) as client:
        response = client.post("/notes", json={"title": "Keep me"})
        assert response.status_code == 201
        note = response.json()
    with TestClient(create_app(path), headers={"X-API-Key": api_key}) as client:
        assert client.get(f"/notes/{note['id']}").json() == note


@pytest.mark.parametrize("supplied_key", [None, "", "wrong-key"])
@pytest.mark.parametrize(
    "method,path,payload",
    [
        ("GET", "/notes", None),
        ("POST", "/notes", {"title": "Unauthorized"}),
        ("GET", "/notes/1", None),
        ("PUT", "/notes/1", {"title": "Unauthorized"}),
        ("DELETE", "/notes/1", None),
    ],
)
def test_notes_require_valid_key(tmp_path, supplied_key, method, path, payload):
    with TestClient(create_app(tmp_path / "notes.db")) as client:
        headers = {} if supplied_key is None else {"X-API-Key": supplied_key}
        response = client.request(method, path, headers=headers, json=payload)
        assert response.status_code == 401
        assert response.json() == {"detail": "Missing or invalid API key"}
        assert response.headers["WWW-Authenticate"] == "APIKey"


def test_public_endpoints_and_openapi(tmp_path):
    with TestClient(create_app(tmp_path / "notes.db")) as client:
        for path in ["/", "/health", "/docs", "/openapi.json"]:
            assert client.get(path).status_code == 200
        schema = client.get("/openapi.json").json()
        assert schema["paths"]["/notes"]["get"]["security"] == [{"APIKeyHeader": []}]
        assert "security" not in schema["paths"]["/health"]["get"]


@pytest.mark.parametrize("configured_key", [None, "", "   "])
def test_missing_secret_prevents_startup(tmp_path, monkeypatch, configured_key):
    if configured_key is None:
        monkeypatch.delenv("API_KEY", raising=False)
    else:
        monkeypatch.setenv("API_KEY", configured_key)
    with pytest.raises(RuntimeError, match="API_KEY must be set"):
        with TestClient(create_app(tmp_path / "notes.db")):
            pass


def test_rejected_writes_do_not_change_notes(client):
    note = client.post("/notes", json={"title": "Keep me"}).json()
    headers = {"X-API-Key": "wrong-key"}
    url = f"/notes/{note['id']}"
    assert client.post("/notes", json={"title": "New"}, headers=headers).status_code == 401
    assert client.put(url, json={"title": "Changed"}, headers=headers).status_code == 401
    assert client.delete(url, headers=headers).status_code == 401
    assert client.get("/notes").json() == [note]

# Pebble Notes

A small FastAPI server for storing notes, built as a simple application to practice deploying. SQLite stores notes in a local file; there are no external services or separate database containers.

Run all commands below from this repository's `pebble_notes/` directory. The nested `pebble_notes/` directory contains the Python package. The parent workspace can hold this application repository and a separate infrastructure/GitOps repository side by side.

## Run locally

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run:

```sh
uv sync --locked
uv run uvicorn pebble_notes.main:app --reload
```

Open the interactive API documentation at <http://localhost:8000/docs>.
The default database is `data/pebble.db`. Set `DATABASE_PATH` to use another file.
uv uses Python 3.12, as specified in `.python-version`.

## Run with Docker Compose

```sh
docker compose up --build -d
```

Visit <http://localhost:8000/docs>. Compose runs one application container and stores the SQLite database in the `pebble-data` named volume. The container runs as a non-root user and includes an HTTP health check.

```sh
docker compose logs -f
docker compose down
```

Notes survive container restarts and `docker compose down`. To delete the stored notes as well, run `docker compose down --volumes`.

Build and run the image directly:

```sh
docker build -t pebble-notes .
docker run --rm -p 127.0.0.1:8000:8000 -v pebble-data:/app/data pebble-notes
```

## API

| Method | Path | Description |
| --- | --- | --- |
| GET | `/` | Application information |
| GET | `/health` | Check the server and database |
| POST | `/notes` | Create a note |
| GET | `/notes?limit=50&offset=0` | List notes, newest first |
| GET | `/notes/{id}` | Get a note |
| PUT | `/notes/{id}` | Replace a note's title and content |
| DELETE | `/notes/{id}` | Delete a note |

```sh
curl -X POST http://localhost:8000/notes \
  -H 'Content-Type: application/json' \
  -d '{"title":"Learn Argo CD","content":"Deploy Pebble Notes to Kubernetes"}'

curl http://localhost:8000/notes
```

Titles are required and limited to 200 characters. Content is optional and limited to 10,000 characters. List requests return at most 100 notes. The API has no authentication and is intended for local learning; Compose binds it to localhost.

## Tests

```sh
uv run pytest
```

## Deploying with Argo CD later

This directory is the application repository: source code, dependencies, and image build configuration. Kubernetes manifests can live in a separate GitOps repository watched by Argo CD. Docker Compose is for running the application locally; Argo CD deploys Kubernetes resources.

For persistent notes on Kubernetes, mount a persistent volume at `/app/data`, make it writable by UID/GID `10001`, and set `DATABASE_PATH=/app/data/pebble.db`. Start with one replica and a `Recreate` deployment strategy so deployments don't overlap access to the SQLite file.

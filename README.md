# Pebble Notes

A small FastAPI server for storing notes, built as a simple application to practice deploying. SQLite stores notes in a local file; there are no external services or separate database containers.

Run all commands below from this repository's `pebble_notes/` directory. The nested `pebble_notes/` directory contains the Python package. The parent workspace can hold this application repository and a separate infrastructure/GitOps repository side by side.

## API key

All `/notes` endpoints require the shared secret in an `X-API-Key` header. The application refuses to start if `API_KEY` is missing, empty, or whitespace-only. `/`, `/health`, `/docs`, and `/openapi.json` remain public, so Kubernetes probes do not need the secret.

Generate a key in your shell before starting the server locally or with Docker:

```sh
export API_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
```

Keep the same key for clients that need access. Alternatively, for Compose, copy `.env.example` to `.env` and fill in `API_KEY` with your generated key. Compose reads `.env` automatically; the local uv command uses the exported environment variable. Real `.env` files are ignored by Git and excluded from Docker builds. The image contains no default API key.

In the interactive documentation at `/docs`, click **Authorize** and enter your key. Missing or incorrect keys return `401 Unauthorized`. This is one shared key for the entire notes API, without per-user accounts. Use HTTPS when accessing it beyond localhost.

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
docker run --rm -p 127.0.0.1:8000:8000 -e API_KEY -v pebble-data:/app/data pebble-notes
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
  -H "X-API-Key: $API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"title":"Learn Argo CD","content":"Deploy Pebble Notes to Kubernetes"}'

curl http://localhost:8000/notes -H "X-API-Key: $API_KEY"
```

Titles are required and limited to 200 characters. Content is optional and limited to 10,000 characters. List requests return at most 100 notes. Compose binds the API to localhost.

## Tests

```sh
uv run pytest
```

## Deploying with Argo CD later

This directory is the application repository: source code, dependencies, and image build configuration. Kubernetes manifests can live in a separate GitOps repository watched by Argo CD. Docker Compose is for running the application locally; Argo CD deploys Kubernetes resources.

For persistent notes on Kubernetes, mount a persistent volume at `/app/data`, make it writable by UID/GID `10001`, and set `DATABASE_PATH=/app/data/pebble.db`. Start with one replica and a `Recreate` deployment strategy so deployments don't overlap access to the SQLite file.

### Supply the API key through a Kubernetes Secret

Create the Secret in the same namespace as the application, using the key exported above. Add `--namespace <your-namespace>` if you are not using the current namespace:

```sh
kubectl create secret generic pebbles-api-key --from-literal=API_KEY="$API_KEY"
```

Reference it in your Deployment's container definition:

```yaml
env:
  - name: API_KEY
    valueFrom:
      secretKeyRef:
        name: pebbles-api-key
        key: API_KEY
  - name: DATABASE_PATH
    value: /app/data/pebble.db
```

The `secretKeyRef` can be committed to the GitOps repository; keep the actual secret value out of Git. Kubernetes injects it as an environment variable. After changing the Secret, restart the Pods to load the new key, for example with `kubectl rollout restart deployment/<your-deployment>`.

See the [Kubernetes Secret documentation](https://kubernetes.io/docs/concepts/configuration/secret/) for details.

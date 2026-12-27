# VitalMap stack (database, ingest, STAC API, tiler, agent, web)

## Requirements
- Docker Desktop (Windows) or Docker Engine (Linux)

## Start
From this directory:

1. Copy `.env.example` to `.env` if you do not already have one.
2. Run `docker compose up -d`.
3. Check the service status and ingestion logs as shown below.

## Services and ports (development)
| Service | Port | URL |
|---|---|---|
| database (PostgreSQL + pgstac) | 5439 | – |
| stac-api (stac-fastapi-pgstac) | 8080 | http://127.0.0.1:8080/stac (docs: /stac/api.html) |
| tiler (titiler-pgstac) | 8082 | http://127.0.0.1:8082/ |
| agent (VitalMap AI agent) | 8000 | http://127.0.0.1:8000/api/agent/health |
| web (React frontend, Nginx) | 5173 (`WEB_PORT`) | http://127.0.0.1:5173/ |

## Configuration
All settings are in `.env`. Never commit `.env`.

## Stop and reset
- Stop: `docker compose down`
- Reset all data: `docker compose down -v`

## Tests (quick check)
After `docker compose up -d`:

| Check | Command | Expected |
|---|---|---|
| Services running | `docker compose ps -a` | database, agent and web healthy; stac-api and tiler Up; ingest exited with code 0 after a successful import |
| Web frontend | `curl.exe -s -o NUL -w "%{http_code}" http://127.0.0.1:5173/` | `200` |
| API landing page | `curl.exe -s -o NUL -w "%{http_code}" http://127.0.0.1:8080/stac/` | `200` |
| Collection Search and Filter | open http://127.0.0.1:8080/stac/conformance | list contains `collection-search` and `filter` |
| Tiler | `curl.exe -s -o NUL -w "%{http_code}" http://127.0.0.1:8082/healthz` | `200` |

On Linux or macOS use `curl` instead of `curl.exe` and `/dev/null` instead of `NUL`.

## Troubleshooting
- API not reachable: `docker compose logs stac-api`
- Port already in use: change the left side of the port mapping.
- Ingestion is a one-shot job and exits when complete; inspect it with `docker compose logs ingest`.
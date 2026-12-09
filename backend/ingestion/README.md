The ingest job fills the catalogue. It validates the example collections, makes sure the pgstac schema is installed, loads the collections into the database and registers the queryables. It runs once as a service in the Docker Compose stack and exits.

## What it does

1. **Validate:** every collection file is checked with `stac-validator`, once against the core STAC schema and once against the Health Extension schema (`schemas/stac-health-extension/json-schema/schema.json`). Invalid files are rejected and named in the log.
2. **Migrate:** `pypgstac migrate` makes sure the pgstac schema is installed in the version that matches the database image.
3. **Upsert:** valid collections are loaded with `pypgstac load collections --method upsert`. New collections are inserted and existing ones are updated, so the job can be run repeatedly without creating duplicates.
4. **Queryables:** `pypgstac load_queryables` registers `backend/pgstac/queryables.json`, so the fields appear at `/queryables`.

The job exits with code `0` if everything was loaded and with `1` if a file was rejected or a step failed. Valid files are still loaded when others are rejected.

## Files

| File | Purpose |
|---|---|
| `ingest.py` | The job (validate, migrate, upsert, queryables) |
| `Dockerfile` | Python image with `pypgstac` (pinned to the database version) and `stac-validator` |

## Input

The Compose service mounts the following folders read-only:

| Path in container | Source in the repository | Content |
|---|---|---|
| `/data/collections` | `schemas/stac-health-extension/examples` | Collection files |
| `/schemas/json-schema` | `schemas/stac-health-extension/json-schema` | Health Extension schema |
| `/config/queryables.json` | `backend/pgstac/queryables.json` | Queryables |

By default, only files matching `d[0-9]-*.json` are loaded (the example datasets D1 to D6). The negative examples (`invalid-*.json`) and the generic `collection.json` / `item.json` are skipped.

## Configuration

All settings are environment variables with defaults.

| Variable | Default | Meaning |
|---|---|---|
| `INGEST_DATA_DIR` | `/data/collections` | Folder with the collection files |
| `INGEST_PATTERN` | `d[0-9]-*.json` | Which files to load |
| `HEALTH_SCHEMA` | `/schemas/json-schema/schema.json` | Schema for the extension validation |
| `QUERYABLES_FILE` | `/config/queryables.json` | Queryables file |
| `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE` | set in `docker/docker-compose.yml` | Database connection (used by `pypgstac`) |

## Run

Requirements: Docker Desktop (Windows) or Docker Engine (Linux).

```
cd docker
docker compose up -d --build     # starts the stack, the ingest job runs once
docker compose logs ingest       # shows the result
```

Run the job again at any time:

```
docker compose run --rm ingest
```

A successful run ends with `Done: <n> loaded, 0 rejected.`

## Check the result

- `http://127.0.0.1:8080/collections` lists the loaded collections.
- `http://127.0.0.1:8080/queryables` lists the Health Extension fields and `keywords`.

## Tests

| Test | How | Expected |
|---|---|---|
| Idempotent import | Run the job twice | The number of collections stays the same |
| Metadata update | Change a title in an example file, run the job again | The new title appears at `/collections` |
| Invalid files are rejected | `docker compose run --rm -e INGEST_PATTERN="invalid-*.json" ingest` | Every file is reported as `REJECTED`, nothing is loaded, exit code 1 |

# Backend Ingestion & Data Import

This directory contains the scripts for validating and loading STAC Collections, Queryables, and their associated raster and vector data into pgstac.

## Directory Structure

| File | Description |
|---|---|
| `Dockerfile` | Python 3.12 image including `gdal-bin`, `pypgstac`, `stac-validator`, and `httpx`. |
| `ingest.py` | Validates the reference Collections (D1–D6) against the STAC Core and STAC Health Extension schemas (v0.2.0), loads them into pgstac, and registers `queryables.json`. |
| `ingest_d3.py` | Downloads the annual DWD ASCII grids for hot days (1951–2025), reprojects them from EPSG:31467 to EPSG:4326, converts them into Cloud-Optimized GeoTIFFs (COGs), and registers all 75 STAC Items in pgstac. |

## Data Storage

Generated GeoTIFFs are not committed to Git (see `.gitignore`). Instead, they are stored in the project's root directory under `data/cogs/`.

The directory is mounted as a Docker volume in both the ingest and tiler containers:

```yaml
../data/cogs:/data/cogs
```

## Execution via Docker Compose

All commands should be executed from the repository's root directory.

### 1. Start the entire stack, including ingestion

```bash
docker compose -f docker/docker-compose.yml up -d --build
```

### 2. Run the D3 ingestion script separately

The database must already be running.

```bash
docker compose -f docker/docker-compose.yml run --rm --build ingest python ingest_d3.py
```

After successful execution, the converted files will be available locally under:

```text
data/cogs/d3/dwd_hot_days_<YEAR>_cog.tif
```

The corresponding STAC Items can be accessed through the STAC API:

[http://localhost:8080/stac/collections/dwd-hot-days-annual/items](http://localhost:8080/stac/collections/dwd-hot-days-annual/items)

## Troubleshooting

- **`0 loaded, n rejected` for valid files:** scroll up in the log to the `stac-validator` output. It names the failing rule.
- **`pip` cannot find `pypgstac==<version>` during the build:** pick the closest `0.9.x` version in the `Dockerfile`, the same minor version as the database image.
- **`load_queryables` fails because `queryables.json` is a directory:** the file did not exist when the stack was first started and Docker created an empty folder. Delete the folder, create the file and start again.
- **Connection refused to the database:** the stack is not running or the database is not healthy yet (`docker compose ps`).

## Notes

- The API's transaction endpoints (`ENABLE_TRANSACTIONS_EXTENSIONS`) are not needed for ingestion. They are only enabled for the R5 spike and are removed afterwards.
- The Health Extension schema is applied from the local file, so the `stac_extensions` URL does not have to be reachable.
# Backend Ingestion & Data Import

The Compose `ingest` service validates and loads the example STAC Collections,
registers queryables, and imports the DWD hot-days rasters and Items.

## What the current implementation does

1. Validates files matching `d[0-9]-*.json` in `/data/collections` against
   STAC Core and the Health Extension schema. Invalid files are reported.
2. Runs `pypgstac migrate`.
3. Upserts each valid Collection. **Currently, `ingest.py` has two identical
   Collection-loading loops, so each valid Collection is upserted twice.**
4. If the D3 Collection is valid, `ingest.py` calls `run_d3_ingest()`. This
   downloads the DWD annual grids for 1951–2025, converts them to COGs, and
   loads the corresponding STAC Items.
5. Loads the queryables.

There is a second duplicate in the current startup path: the ingestion
Dockerfile runs `ingest.py` and then runs `ingest_d3.py`. Since `ingest.py`
already runs the D3 importer, a normal Compose startup downloads and converts
the D3 rasters twice. The upserts are repeatable, but this takes extra time and
performs redundant work. This README describes the current behavior; it does
not mean that running the D3 importer twice is required.

## Data storage

Generated COGs are stored on the host under `data/cogs/d3/` and are excluded
from Git. Compose mounts `data/cogs/` into the ingestion container at
`/data/cogs` and mounts `data/` read-only into the tiler at `/data`. The STAC
Item assets refer to paths such as `/data/cogs/d3/dwd_hot_days_2025_cog.tif`.

## Run from the repository root

Start the stack, including the one-shot ingestion job:

```bash
docker compose -f docker/docker-compose.yml up -d --build
docker compose -f docker/docker-compose.yml logs ingest
```

The ingestion container exits when it finishes; check its logs for errors.
With the current startup path, D3 is processed twice as described above.

To run only the D3 importer manually (for example, to refresh its Items), use:

```bash
docker compose -f docker/docker-compose.yml run --rm --build ingest python /app/ingest_d3.py
```

This command is optional after the normal Compose startup; it runs the importer
once more.

After a successful import, the Items are available at:

```text
http://localhost:8080/stac/collections/dwd-hot-days-annual/items
```

The raster files are written locally as:

```text
data/cogs/d3/dwd_hot_days_<YEAR>_cog.tif
```

## Requirements and configuration

- Docker Desktop (Windows) or Docker Engine (Linux/macOS)
- Internet access for downloading the DWD source grids
- GDAL, included in the ingestion image

The default collection directory is `/data/collections`; `INGEST_PATTERN`
defaults to `d[0-9]-*.json`. The Health Extension schema and queryables are
mounted into the ingestion container by `docker/docker-compose.yml`.

## Troubleshooting

- **Ingestion exits with an error:** inspect `docker compose ... logs ingest`.
- **Database connection refused:** ensure the database is healthy with
  `docker compose -f docker/docker-compose.yml ps`.
- **A Collection is rejected:** inspect the validator output in the ingestion
  logs for the failing schema rule.

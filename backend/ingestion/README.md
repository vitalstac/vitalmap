# Backend Ingestion & Data Import

The Compose `ingest` service validates and loads the example STAC Collections,
registers queryables, and imports the available datasets.

## What the current implementation does

1. Validates files matching `d[0-9]-*.json` in `/data/collections` against
   STAC Core and the Health Extension schema. Invalid files are reported.
2. Runs `pypgstac migrate`.
3. Upserts each valid Collection once.
4. If D3 is valid, reuses existing local COGs and downloads missing DWD annual
   grids for 1951–2025. Unavailable years are skipped; available grids are
   loaded as STAC Items.
5. If D4 is valid, normalizes the local RKI CSV, adds BKG district geometries,
   and loads one time-series Item.
6. If D5 is valid, reads the Deutschlandatlas district CSV for Gebietsstand
   31.12.2022, joins its Hausärzte-per-100,000 indicator to BKG VG250
   districts (GF=4), writes simplified FlatGeobuf, and loads one vector Item.
7. If D6 is valid, downloads the current NRW OSM PBF (cached for seven days),
   extracts hospital points, and loads its STAC Item. If refresh fails, an
   existing cached extract is used.
8. Loads the queryables and prints an ingestion summary for D3–D6.

An unavailable or unusable dataset is skipped with its reason in the logs;
other datasets and the queryables are still processed. The job reports an
error if every configured source fails or a Collection is invalid. Unexpected
processing and database errors still fail the job.

## Data storage

Generated COGs are stored on the host under `data/cogs/d3/` and are excluded
from Git. Compose mounts `data/cogs/` into the ingestion container at
`/data/cogs` and mounts `data/` read-only into the tiler at `/data`. The STAC
Item assets refer to paths such as `/data/cogs/d3/dwd_hot_days_2025_cog.tif`.
The D6 source extract is cached under `data/raw/d6/`; its browser-facing
GeoJSON is written under `data/public/vectors/d6/`.
The original RKI/BKG files and manually downloaded Deutschlandatlas CSV
(`data/raw/d5/Deutschlandatlas_KRS1222.csv`) are mounted read-only from
`data/raw/d4/` and `data/raw/d5/`.

The optional D4 and D5 imports require these files under `data/raw/`:

- D4 (RKI): `data/raw/d4/rki_covid_incidence_2020_2023.csv` and
  `data/raw/d4/vg250_2022.zip`.
- D5 (Deutschlandatlas): `data/raw/d5/Deutschlandatlas_KRS1222.csv` and
  `data/raw/d4/vg250_2022.zip`.

If any required file is missing, or its dataset cannot be processed, that
dataset is skipped with a log message; it does not prevent the other datasets
or queryables from being loaded.

Vector and CSV assets that the browser reads directly belong under
`data/public/`. Compose mounts that directory read-write into ingestion at
`/data/public` and read-only into the agent, which serves it at
`http://localhost:8000/assets`. Use those `/data/public/...` paths as STAC asset
hrefs so map-layer actions receive browser-accessible URLs.

## Run from the repository root

Start the stack, including the one-shot ingestion job:

```bash
docker compose -f docker/docker-compose.yml up -d --build
docker compose -f docker/docker-compose.yml logs ingest
```

The ingestion container exits when it finishes; check its logs for errors.
To run only the D3 importer manually (for example, to refresh its Items), use:

```bash
docker compose -f docker/docker-compose.yml run --rm --build ingest python /app/ingest_d3.py
```

To refresh D6 independently, use:

```bash
docker compose -f docker/docker-compose.yml run --rm --build ingest python /app/ingest_d6.py
```

The D4 and D5 importers can also be run independently:

```bash
docker compose -f docker/docker-compose.yml run --rm ingest python /app/ingest_d4.py
docker compose -f docker/docker-compose.yml run --rm ingest python /app/ingest_d5.py
```

After a successful import, the Items are available at:

```text
http://localhost:8080/stac/collections/dwd-hot-days-annual/items
```

The raster files are written locally as:

```text
data/cogs/d3/dwd_hot_days_<YEAR>_cog.tif
```

D6 is available at:

```text
http://localhost:8080/stac/collections/osm-hospitals-nrw/items
data/public/vectors/d6/hospitals.geojson
```

D4 writes its browser assets to `data/public/tables/d4/incidence.csv` and
`data/public/vectors/d4/districts.geojson`. D5 writes
`data/public/vectors/d5/inkar_gp_density.fgb`.

D5 source: Deutschlandatlas (Destatis/BMWSB), indicator v_harzt, data basis:
Bundesärztekammer, 2022; geometries © BKG (VG250). Get the KRS1222 CSV from
Deutschlandatlas interaktiv's “Daten zum Deutschlandatlas” download. The
importer prints its header and first five rows once, then reports row/drop
counts. It fails if `v_harzt` is missing or any district value is `-9999`.
Geometry license: dl-de/by-2-0. Attribute license: license not yet confirmed
(TODO: verify with Deutschlandatlas).

## Requirements and configuration

- Docker Desktop (Windows) or Docker Engine (Linux/macOS)
- Internet access for downloading the DWD source grids
- Internet access for the current Geofabrik NRW extract (about 920 MB)
- GDAL, `osmium-tool`, pandas, and geopandas, included in the ingestion image

The default collection directory is `/data/collections`; `INGEST_PATTERN`
defaults to `d[0-9]-*.json`. The Health Extension schema and queryables are
mounted into the ingestion container by `docker/docker-compose.yml`.

## Troubleshooting

- **Ingestion exits with an error:** inspect `docker compose ... logs ingest`.
- **Database connection refused:** ensure the database is healthy with
  `docker compose -f docker/docker-compose.yml ps`.
- **A Collection is rejected:** inspect the validator output in the ingestion
  logs for the failing schema rule.

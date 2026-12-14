This folder holds the configuration of the catalogue database. The database itself runs from the official image `ghcr.io/stac-utils/pgstac` (PostgreSQL with PostGIS and pgstac installed), so there is no custom backend code here.

## Versions

| Component | Version |
|---|---|
| pgstac database image | `v0.9.11` |
| `pypgstac` (ingest job) | `0.9.11`, same as the database |
| stac-fastapi-pgstac | `7.1.0` |

The pgstac version of the database and the `pypgstac` version used for loading data must match. Update them together.

## Files

| File | Purpose |
|---|---|
| `queryables.json` | Fields that can be used in filters, with type and allowed values |

## Queryables

`queryables.json` is a JSON Schema. `pypgstac load_queryables` reads its `properties` and registers each one in the `pgstac.queryables` table. The STAC API then lists them at `GET /stac/queryables`, and clients such as the AI agent use the list to know which filters exist. In the local Compose stack, the STAC API base URL is `http://localhost:8080/stac` (port 8080); port 8082 is the tile server.

| Queryable | Type | pgstac wrapper | Use |
|---|---|---|---|
| `health:status` | string, enum | `to_text` | facet, agent ("only ongoing") |
| `health:update_frequency` | string, enum | `to_text` | facet, agent ("at least weekly") |
| `health:representation_type` | array of string, enum | `to_text_array` | facet, choice of representation |
| `health:spatial_resolution` | number | `to_float` | agent ("finer than 1 km") |
| `health:temporal_resolution` | string (ISO 8601 duration) | `to_text` | agent ("daily") |
| `health:scale` | integer | `to_int` | agent ("district level") |
| `health:format` | array of string, enum | `to_text_array` | facet |
| `keywords` | array of string | `to_text_array` | category facets, search terms |

`id`, `collection`, `datetime` and `geometry` are standard queryables that pgstac already provides.

The field names, types and allowed values come from the Health Extension schema in `schemas/stac-health-extension/json-schema/schema.json`. When that schema changes, update `queryables.json` to match.

## Loading

The ingest job loads the file automatically (see `backend/ingestion/README.md`). To load it manually:

```
cd docker
docker compose run --rm ingest
```

## Check

```
http://127.0.0.1:8080/stac/queryables
```

The response lists the eight queryables above together with `datetime`, `geometry` and `id`.

## Filter examples

Filters are passed to the collection search with `filter` and `filter-lang`. Paste the URLs into a browser, which encodes the quotes automatically.

```
http://127.0.0.1:8080/stac/collections?filter-lang=cql2-text&filter="health:status"='onGoing'
http://127.0.0.1:8080/stac/collections?filter-lang=cql2-text&filter=a_contains("health:representation_type",('timeSeries'))
```

Array fields (`health:representation_type`, `health:format`, `keywords`) need array operators such as `a_contains`. In CQL2 text, the array literal is written in parentheses, for example `('timeSeries')`.

## Database access (development)

| Setting | Value |
|---|---|
| Host | `127.0.0.1` |
| Port | `5439` |
| User, password, database | from `docker/.env` (defaults: `username`, `password`, `postgis`) |

## Reset

```
cd docker
docker compose down -v    # deletes the database volume
docker compose up -d --build
```
## Queryables

`queryables.json` defines the queryables of the STAC Health Extension for
pgstac. It is mounted into the ingest container and loaded after the
database migration:

```bash
pypgstac migrate
pypgstac load_queryables /config/queryables.json
```

After loading, the fields are served by the STAC API at `GET /stac/queryables`.

| Queryable | Type | Value list |
|---|---|---|
| `health:status` | string | ISO 19115 `MD_ProgressCode` (subset) |
| `health:update_frequency` | string | ISO 19115 `MD_MaintenanceFrequencyCode` |
| `health:representation_type` | array of string | `MD_SpatialRepresentationTypeCode` + `timeSeries` |
| `health:spatial_resolution` | number (metres) | - |
| `health:temporal_resolution` | string (ISO 8601 duration) | - |
| `health:scale` | integer | - |
| `health:format` | array of string | COG, GeoTIFF, NetCDF, Zarr, GeoJSON, FlatGeobuf, ... |
| `keywords` | array of string | - |

The file is currently maintained by hand. Types and value lists must stay in
sync with the JSON Schema of the extension (`schemas/stac-health-extension`).

### Tests

```bash
pip install pytest httpx
pytest backend/tests/test_queryables.py -v
```

The offline tests check `queryables.json`. The integration tests run against a running stack and are skipped if the API is
not reachable. The local Compose STAC API URL is
`http://localhost:8080/stac` (port 8082 is the tiler). Set `STAC_API_URL` only
if your STAC API uses a different address.
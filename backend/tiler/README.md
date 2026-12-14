# Tile Server (titiler-pgstac)

The tile server serves COG rasters from the STAC catalog (pgSTAC) as map tiles.
It runs as the `tiler` service in `docker/docker-compose.yml` on port **8082**.

## Start

From the repo root:

```bash
docker compose -f docker/docker-compose.yml up -d database stac-api tiler
```

The COG files are in `data/cogs/` and are mounted read-only into the container as `/data`.
The STAC assets reference them by container path, for example `/data/cogs/d3/dwd_hot_days_2025_cog.tif`.

## Example: D3 (DWD hot days)

| Value | |
|---|---|
| Collection | `dwd-hot-days-annual` |
| Item | `dwd-hot-days-2025` |
| Asset | `data` |

**Tile (PNG):**

```text
http://localhost:8082/collections/dwd-hot-days-annual/items/dwd-hot-days-2025/tiles/WebMercatorQuad/6/33/21.png?assets=data&rescale=0,50&colormap_name=viridis
```

**TileJSON (for map libraries such as MapLibre or Leaflet):**

```text
http://localhost:8082/collections/dwd-hot-days-annual/items/dwd-hot-days-2025/WebMercatorQuad/tilejson.json?assets=data&rescale=0,50&colormap_name=viridis
```

**Map preview in the browser:**

```text
http://localhost:8082/collections/dwd-hot-days-annual/items/dwd-hot-days-2025/WebMercatorQuad/map.html?assets=data&rescale=0,50&colormap_name=viridis
```

## Query parameters

- `assets=data`: STAC asset to render.
- `rescale=0,50`: value range mapped to the colormap. This affects display only. Adjust it to the data range.
- `colormap_name=viridis`: color scheme.

## Further information

- API documentation (Swagger UI): `http://localhost:8082/api.html`
- Health check: `http://localhost:8082/healthz`
- Value statistics: `http://localhost:8082/collections/dwd-hot-days-annual/items/dwd-hot-days-2025/statistics?assets=data`
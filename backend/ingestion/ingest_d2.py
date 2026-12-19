"""D2: WorldPop population count Germany 2020 -> COG -> STAC item -> pgSTAC."""

import json
import os
import subprocess
from pathlib import Path

if __package__:
    from .source_downloads import (
        D2_SOURCE_URL,
        REFRESH_SOURCE_DATA,
        ensure_downloaded,
    )
else:
    from source_downloads import (
        D2_SOURCE_URL,
        REFRESH_SOURCE_DATA,
        ensure_downloaded,
    )

OUT_DIR = Path("/data/cogs/d2")
COLLECTION_ID = "d2"  # must match the "id" in your d2 collection JSON
ITEM_ID = "worldpop-population-deu-2020"


def _run(cmd, **kwargs):
    """Run a command; failures become RuntimeError so ingest.py skips D2 instead of crashing."""
    try:
        return subprocess.run(cmd, check=True, **kwargs)
    except (subprocess.CalledProcessError, FileNotFoundError) as error:
        raise RuntimeError(
            f"D2: command failed: {' '.join(map(str, cmd))} ({error})"
        ) from error


def get_bounds(tif_path: Path) -> list[float]:
    """Read [west, south, east, north] from the file (it is already EPSG:4326)."""
    out = _run(
        ["gdalinfo", "-json", str(tif_path)],
        capture_output=True,
        text=True,
    )
    corners = json.loads(out.stdout)["cornerCoordinates"]
    west, south = corners["lowerLeft"]
    east, north = corners["upperRight"]
    return [west, south, east, north]


def run_d2_ingest():
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    raw_path = OUT_DIR / "deu_ppp_2020.tif"
    cog_path = OUT_DIR / "deu_ppp_2020_cog.tif"
    items_ndjson = Path("/tmp/d2_items.ndjson")

    # 1. Download (cached; set INGEST_REFRESH_SOURCE_DATA=1 to force)
    ensure_downloaded(D2_SOURCE_URL, raw_path, "WorldPop D2 population raster")

    # 2. Convert to COG (already EPSG:4326, so no reprojection needed)
    if cog_path.is_file() and cog_path.stat().st_size and not REFRESH_SOURCE_DATA:
        print(f"Using cached D2 COG: {cog_path}", flush=True)
    else:
        tmp_cog = cog_path.with_name(cog_path.stem + ".part.tif")
        _run(
            [
                "gdal_translate",
                "-of",
                "COG",
                "-co",
                "COMPRESS=DEFLATE",
                "-co",
                "PREDICTOR=3",
                "-co",
                "NUM_THREADS=ALL_CPUS",
                str(raw_path),
                str(tmp_cog),
            ]
        )
        os.replace(tmp_cog, cog_path)

    # 3. Create STAC Item
    west, south, east, north = get_bounds(cog_path)
    item = {
        "type": "Feature",
        "stac_version": "1.1.0",
        "stac_extensions": ["https://vitalstac.github.io/health/v0.2.0/schema.json"],
        "id": ITEM_ID,
        "collection": COLLECTION_ID,
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [
                    [west, south],
                    [east, south],
                    [east, north],
                    [west, north],
                    [west, south],
                ]
            ],
        },
        "bbox": [west, south, east, north],
        "properties": {
            "datetime": None,
            "start_datetime": "2020-01-01T00:00:00Z",
            "end_datetime": "2020-12-31T23:59:59Z",
            "health:representation_type": ["grid"],
            "health:spatial_resolution": 100,
            "health:temporal_resolution": "P1Y",
            "health:format": ["COG"],
        },
        "assets": {
            "data": {
                "href": str(cog_path),
                "type": "image/tiff; application=geotiff; profile=cloud-optimized",
                "title": "WorldPop Bevölkerungszahl Deutschland 2020 (COG)",
                "roles": ["data"],
            },
            "source_tif": {
                "href": D2_SOURCE_URL,
                "type": "image/tiff; application=geotiff",
                "title": "Originale WorldPop GeoTIFF 2020",
                "roles": ["source"],
            },
        },
        "links": [],
    }

    with items_ndjson.open("w", encoding="utf-8") as out_f:
        out_f.write(json.dumps(item) + "\n")

    # 4. Load into pgSTAC
    _run(
        [
            "pypgstac",
            "load",
            "items",
            str(items_ndjson),
            "--method",
            "upsert",
        ]
    )


if __name__ == "__main__":
    run_d2_ingest()
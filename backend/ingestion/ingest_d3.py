import gzip
import json
import subprocess
from pathlib import Path

import httpx

BASE_URL = (
    "https://opendata.dwd.de/climate_environment/CDC/grids_germany/annual/hot_days/"
)
OUT_DIR = Path("/data/cogs/d3")


def run_d3_ingest():
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    items_ndjson = Path("/tmp/d3_items.ndjson")

    with (
        httpx.Client(timeout=60) as client,
        items_ndjson.open("w", encoding="utf-8") as out_f,
    ):
        for year in range(1951, 2026):
            filename = f"grids_germany_annual_hot_days_{year}_17.asc.gz"
            source_url = f"{BASE_URL}{filename}"

            asc_path = OUT_DIR / f"dwd_hot_days_{year}.asc"
            cog_path = OUT_DIR / f"dwd_hot_days_{year}_cog.tif"

            # 1. Download and decompress
            resp = client.get(source_url)
            resp.raise_for_status()
            asc_path.write_bytes(gzip.decompress(resp.content))

            # 2. Reproject and save as COG
            subprocess.run(
                [
                    "gdalwarp",
                    "-overwrite",
                    "-s_srs",
                    "EPSG:31467",
                    "-t_srs",
                    "EPSG:4326",
                    "-of",
                    "COG",
                    "-co",
                    "COMPRESS=DEFLATE",
                    str(asc_path),
                    str(cog_path),
                ],
                check=True,
            )

            asc_path.unlink()

            # 3. Create STAC Item
            item = {
                "type": "Feature",
                "stac_version": "1.1.0",
                "stac_extensions": [
                    "https://vitalstac.github.io/health/v0.2.0/schema.json"
                ],
                "id": f"dwd-hot-days-{year}",
                "collection": "dwd-hot-days-annual",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [5.866, 47.270],
                            [15.042, 47.270],
                            [15.042, 55.058],
                            [5.866, 55.058],
                            [5.866, 47.270],
                        ]
                    ],
                },
                "bbox": [5.866, 47.270, 15.042, 55.058],
                "properties": {
                    "datetime": None,
                    "start_datetime": f"{year}-01-01T00:00:00Z",
                    "end_datetime": f"{year}-12-31T23:59:59Z",
                    "health:representation_type": ["grid"],
                    "health:spatial_resolution": 1000,
                    "health:temporal_resolution": "P1Y",
                    "health:format": ["COG"],
                },
                "assets": {
                    "data": {
                        "href": str(cog_path),
                        "type": (
                            "image/tiff; application=geotiff; profile=cloud-optimized"
                        ),
                        "title": f"Heiße Tage Deutschland {year} (COG)",
                        "roles": ["data"],
                    },
                    "source_ascii": {
                        "href": source_url,
                        "type": "application/gzip",
                        "title": f"Originales DWD ASCII-Grid {year}",
                        "roles": ["source"],
                    },
                },
                "links": [],
            }

            out_f.write(json.dumps(item) + "\n")

    # 4. Load all items into pgSTAC
    subprocess.run(
        [
            "pypgstac",
            "load",
            "items",
            str(items_ndjson),
            "--method",
            "upsert",
        ],
        check=True,
    )


if __name__ == "__main__":
    run_d3_ingest()

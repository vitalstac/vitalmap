"""Import RKI COVID-19 incidence as a district time series."""

from __future__ import annotations

import csv
import json
import math
import subprocess
from datetime import date
from pathlib import Path

if __package__:
    from .ingest_districts import VG250_PATH, export_districts
    from .source_downloads import D4_SOURCE_URL, VG250_SOURCE_URL, ensure_downloaded
else:
    from ingest_districts import VG250_PATH, export_districts
    from source_downloads import D4_SOURCE_URL, VG250_SOURCE_URL, ensure_downloaded

SOURCE_PATH = Path("/data/raw/d4/rki_covid_incidence_2020_2023.csv")
CSV_PATH = Path("/data/public/tables/d4/incidence.csv")
DISTRICTS_PATH = Path("/data/public/vectors/d4/districts.geojson")
COLLECTION_ID = "rki-covid19-incidence-districts"
BBOX = [5.866, 47.27, 15.042, 55.058]
TABLE_EXTENSION = "https://stac-extensions.github.io/table/v1.2.0/schema.json"


def _normalize_csv(source_path: Path, output_path: Path) -> tuple[str, str, int]:
    required = {
        "Meldedatum",
        "Landkreis_id",
        "Inzidenz_7-Tage",
    }
    start_date: date | None = None
    end_date: date | None = None
    row_count = 0

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with (
        source_path.open(encoding="utf-8-sig", newline="") as source,
        output_path.open("w", encoding="utf-8", newline="") as output,
    ):
        reader = csv.DictReader(source)
        if not required.issubset(reader.fieldnames or []):
            raise RuntimeError("The RKI CSV is missing required columns.")

        writer = csv.writer(output)
        writer.writerow(["ags", "datum", "inzidenz"])
        for row in reader:
            ags = (row["Landkreis_id"] or "").strip()
            raw_date = (row["Meldedatum"] or "").strip()
            raw_value = (row["Inzidenz_7-Tage"] or "").strip()
            if not ags or not raw_date or not raw_value:
                continue
            try:
                observation_date = date.fromisoformat(raw_date[:10])
                value = float(raw_value.replace(",", "."))
            except ValueError:
                continue
            if not math.isfinite(value):
                continue

            writer.writerow([ags.zfill(5), observation_date.isoformat(), value])
            start_date = (
                min(start_date, observation_date) if start_date else observation_date
            )
            end_date = max(end_date, observation_date) if end_date else observation_date
            row_count += 1

    if not row_count or not start_date or not end_date:
        raise RuntimeError("The RKI CSV contains no valid district observations.")
    return start_date.isoformat(), end_date.isoformat(), row_count


def _load_item(start_date: str, end_date: str, row_count: int) -> None:
    item = {
        "type": "Feature",
        "stac_version": "1.1.0",
        "stac_extensions": [
            "https://vitalstac.github.io/health/v0.2.0/schema.json",
            TABLE_EXTENSION,
        ],
        "id": "rki-covid19-incidence-daily",
        "collection": COLLECTION_ID,
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [
                    [BBOX[0], BBOX[1]],
                    [BBOX[2], BBOX[1]],
                    [BBOX[2], BBOX[3]],
                    [BBOX[0], BBOX[3]],
                    [BBOX[0], BBOX[1]],
                ]
            ],
        },
        "bbox": BBOX,
        "properties": {
            "datetime": None,
            "start_datetime": f"{start_date}T00:00:00Z",
            "end_datetime": f"{end_date}T23:59:59Z",
            "health:representation_type": ["textTable", "timeSeries"],
            "health:temporal_resolution": "P1D",
            "health:format": ["CSV", "GeoJSON"],
        },
        "assets": {
            "data": {
                "href": str(CSV_PATH),
                "type": "text/csv",
                "title": "RKI COVID-19 7-Tage-Inzidenz nach Landkreis und Datum",
                "roles": ["data"],
                "table:columns": [
                    {"name": "ags", "type": "string"},
                    {"name": "datum", "type": "date"},
                    {"name": "inzidenz", "type": "number"},
                ],
            },
            "locations": {
                "href": str(DISTRICTS_PATH),
                "type": "application/geo+json",
                "title": "BKG VG250 Landkreisgeometrien",
                "roles": ["locations"],
            },
        },
        "links": [],
    }

    items_path = Path("/tmp/d4_items.ndjson")
    items_path.write_text(json.dumps(item) + "\n", encoding="utf-8")
    subprocess.run(
        ["pypgstac", "load", "items", str(items_path), "--method", "upsert"],
        check=True,
    )
    print(f"Loaded D4 RKI observations: {row_count}", flush=True)


def run_d4_ingest() -> bool:
    ensure_downloaded(D4_SOURCE_URL, SOURCE_PATH, "D4 RKI incidence CSV")
    ensure_downloaded(VG250_SOURCE_URL, VG250_PATH, "BKG VG250 2022 archive")
    start_date, end_date, row_count = _normalize_csv(SOURCE_PATH, CSV_PATH)
    export_districts(DISTRICTS_PATH)
    _load_item(start_date, end_date, row_count)
    return True


if __name__ == "__main__":
    run_d4_ingest()

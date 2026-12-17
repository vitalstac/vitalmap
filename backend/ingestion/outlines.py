"""Replace bbox-rectangle item geometries with the real German boundary."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

import geopandas as gpd
import psycopg
from psycopg.rows import dict_row
from shapely.geometry import box, mapping, shape

if __package__:
    from .ingest_d5 import _read_districts
    from .ingest_districts import VG250_PATH
    from .source_downloads import VG250_SOURCE_URL, ensure_downloaded
else:
    from ingest_d5 import _read_districts
    from ingest_districts import VG250_PATH
    from source_downloads import VG250_SOURCE_URL, ensure_downloaded

OUTLINE_SIMPLIFY_METERS = 1000


def germany_outline(vg250_path: Path):
    """Union of all districts as one simplified WGS84 geometry."""
    districts = _read_districts(vg250_path).to_crs("EPSG:25832")
    merged = districts.geometry.union_all().simplify(
        OUTLINE_SIMPLIFY_METERS, preserve_topology=True
    )
    return gpd.GeoSeries([merged], crs="EPSG:25832").to_crs("EPSG:4326").iloc[0]


def is_bbox_rectangle(item: dict) -> bool:
    """True if the item geometry is only its bbox drawn as a rectangle."""
    bbox = item.get("bbox")
    geometry = item.get("geometry") or {}
    if not bbox or len(bbox) != 4 or geometry.get("type") != "Polygon":
        return False
    return shape(geometry).symmetric_difference(box(*bbox)).area < 1e-9


def outline_item(item: dict, outline) -> dict | None:
    """Return the item with the real outline, or None if it must stay as is."""
    clipped = outline.intersection(box(*item["bbox"]))
    if clipped.is_empty:
        return None  # dataset lies outside Germany
    item["geometry"] = mapping(clipped)
    item["bbox"] = [round(value, 3) for value in clipped.bounds]
    return item


def apply_outlines() -> int:
    """Replace bbox-rectangle geometries of all STAC items. Returns the count."""
    with psycopg.connect(row_factory=dict_row) as connection:
        rows = connection.execute(
            "SELECT pgstac.get_item(id, collection) AS item FROM pgstac.items "
            "WHERE ST_GeometryType(geometry) = 'ST_Polygon'"
        ).fetchall()
    items = [row["item"] for row in rows if is_bbox_rectangle(row["item"])]
    if not items:
        return 0
    ensure_downloaded(VG250_SOURCE_URL, VG250_PATH, "BKG VG250 2022 archive")
    outline = germany_outline(VG250_PATH)
    updated = [
        result for item in items if (result := outline_item(item, outline)) is not None
    ]
    if not updated:
        return 0
    with tempfile.TemporaryDirectory() as directory:
        items_path = Path(directory) / "outline_items.ndjson"
        items_path.write_text(
            "".join(json.dumps(item) + "\n" for item in updated), encoding="utf-8"
        )
        subprocess.run(
            ["pypgstac", "load", "items", str(items_path), "--method", "upsert"],
            check=True,
        )
    return len(updated)

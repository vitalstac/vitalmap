"""Import current OpenStreetMap hospital locations for North Rhine-Westphalia."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path

import httpx

SOURCE_URL = (
    "https://download.geofabrik.de/europe/germany/nordrhein-westfalen/"
    "nordrhein-westfalen-latest.osm.pbf"
)
PBF_PATH = Path(
    os.getenv(
        "D6_PBF_PATH",
        "/data/raw/d6/nordrhein-westfalen-latest.osm.pbf",
    )
)
OUTPUT_PATH = Path("/data/public/vectors/d6/hospitals.geojson")
COLLECTION_ID = "osm-hospitals-nrw"
COLLECTION_BBOX = [5.866, 50.323, 9.462, 52.531]
REFRESH_SECONDS = 7 * 24 * 60 * 60
PROCESSING_EXTENSION = (
    "https://stac-extensions.github.io/processing/v1.2.0/schema.json"
)


def _run_osmium(command: Sequence[str], step: str, input_path: Path) -> None:
    try:
        result = subprocess.run(command, check=False)
    except OSError as error:
        raise RuntimeError(
            f"D6 {step} failed for input file {input_path}: "
            f"expected output file {OUTPUT_PATH}; "
            f"could not run osmium: {error}"
        ) from error
    if result.returncode != 0:
        raise RuntimeError(
            f"D6 {step} failed for input file {input_path}: "
            f"expected output file {OUTPUT_PATH}; "
            f"osmium exited with code {result.returncode}."
        )


def _ensure_pbf() -> Path:
    if PBF_PATH.is_file() and time.time() - PBF_PATH.stat().st_mtime < REFRESH_SECONDS:
        validation = subprocess.run(
            ["osmium", "fileinfo", "-e", str(PBF_PATH)],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if validation.returncode == 0:
            return PBF_PATH
        print("Ignoring incomplete cached NRW OSM extract.", flush=True)

    PBF_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = PBF_PATH.with_suffix(".pbf.part")
    try:
        with (
            httpx.Client(timeout=300, follow_redirects=True) as client,
            client.stream("GET", SOURCE_URL) as response,
        ):
            response.raise_for_status()
            with temporary_path.open("wb") as output:
                for chunk in response.iter_bytes(1024 * 1024):
                    output.write(chunk)
        if temporary_path.stat().st_size == 0:
            raise RuntimeError("Geofabrik returned an empty NRW OSM extract.")
        temporary_path.replace(PBF_PATH)
    except httpx.HTTPError as error:
        if not PBF_PATH.is_file():
            raise
        print(
            f"Geofabrik refresh failed; using cached NRW OSM extract: {error}",
            flush=True,
        )
    finally:
        temporary_path.unlink(missing_ok=True)

    print(f"Downloaded NRW OSM extract: {PBF_PATH.stat().st_size} bytes", flush=True)
    return PBF_PATH


def _ring_centroid(
    ring: Sequence[Sequence[float]],
) -> tuple[float, float, float] | None:
    if len(ring) < 4:
        return None

    cross_sum = 0.0
    x_sum = 0.0
    y_sum = 0.0
    for current, following in pairwise(ring):
        x1, y1 = float(current[0]), float(current[1])
        x2, y2 = float(following[0]), float(following[1])
        cross = x1 * y2 - x2 * y1
        cross_sum += cross
        x_sum += (x1 + x2) * cross
        y_sum += (y1 + y2) * cross

    if abs(cross_sum) < 1e-12:
        return None
    return x_sum / (3 * cross_sum), y_sum / (3 * cross_sum), abs(cross_sum) / 2


def _polygon_centroid(
    rings: Sequence[Sequence[Sequence[float]]],
) -> tuple[float, float, float] | None:
    if not rings:
        return None

    area_sum = 0.0
    x_sum = 0.0
    y_sum = 0.0
    for index, ring in enumerate(rings):
        centroid = _ring_centroid(ring)
        if not centroid:
            continue
        x, y, area = centroid
        signed_area = area if index == 0 else -area
        area_sum += signed_area
        x_sum += x * signed_area
        y_sum += y * signed_area

    if area_sum <= 0:
        return None
    return x_sum / area_sum, y_sum / area_sum, area_sum


def _point_geometry(geometry: dict) -> dict | None:
    geometry_type = geometry.get("type")
    coordinates = geometry.get("coordinates")
    if geometry_type == "Point":
        return geometry
    if geometry_type == "Polygon":
        centroid = _polygon_centroid(coordinates)
        if centroid:
            return {"type": "Point", "coordinates": list(centroid[:2])}
        return None
    if geometry_type == "MultiPolygon":
        centroids = [_polygon_centroid(polygon) for polygon in coordinates]
        parts = [part for part in centroids if part]
        area = sum(part[2] for part in parts)
        if area:
            x = sum(part[0] * part[2] for part in parts) / area
            y = sum(part[1] * part[2] for part in parts) / area
            return {"type": "Point", "coordinates": [x, y]}
    return None


def _hospital_features(source: dict) -> list[dict]:
    features = []
    seen_ids = set()
    for feature in source.get("features", []):
        properties = feature.get("properties") or {}
        if properties.get("amenity") != "hospital":
            continue

        geometry = _point_geometry(feature.get("geometry") or {})
        if not geometry:
            continue

        feature_id = (properties.get("@type"), properties.get("@id"))
        if feature_id != (None, None) and feature_id in seen_ids:
            continue
        seen_ids.add(feature_id)
        feature["geometry"] = geometry
        features.append(feature)

    return features


def _load_items(features: list[dict], snapshot_time: datetime) -> None:
    if not features:
        raise RuntimeError("No OSM hospital features were found in the NRW extract.")

    item = {
        "type": "Feature",
        "stac_version": "1.1.0",
        "stac_extensions": [
            "https://vitalstac.github.io/health/v0.2.0/schema.json",
            PROCESSING_EXTENSION,
        ],
        "id": "osm-hospitals-nrw-current",
        "collection": COLLECTION_ID,
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [
                    [COLLECTION_BBOX[0], COLLECTION_BBOX[1]],
                    [COLLECTION_BBOX[2], COLLECTION_BBOX[1]],
                    [COLLECTION_BBOX[2], COLLECTION_BBOX[3]],
                    [COLLECTION_BBOX[0], COLLECTION_BBOX[3]],
                    [COLLECTION_BBOX[0], COLLECTION_BBOX[1]],
                ]
            ],
        },
        "bbox": COLLECTION_BBOX,
        "properties": {
            "datetime": snapshot_time.isoformat().replace("+00:00", "Z"),
            "health:representation_type": ["vector"],
            "health:format": ["GeoJSON"],
            "processing:lineage": (
                f"Geofabrik NRW extract downloaded "
                f"{snapshot_time.date().isoformat()}; filtered with osmium "
                "tags-filter using nwr/amenity=hospital; exported as GeoJSON "
                "in EPSG:4326; polygon and multipolygon features converted "
                "to centroid points."
            ),
        },
        "assets": {
            "data": {
                "href": str(OUTPUT_PATH),
                "type": "application/geo+json",
                "title": "OSM Krankenhausstandorte Nordrhein-Westfalen",
                "roles": ["data"],
            },
            "source": {
                "href": SOURCE_URL,
                "type": "application/octet-stream",
                "title": "Geofabrik NRW OpenStreetMap extract",
                "roles": ["source"],
            },
        },
        "links": [],
    }

    items_path = Path("/tmp/d6_items.ndjson")
    items_path.write_text(json.dumps(item) + "\n", encoding="utf-8")
    subprocess.run(
        ["pypgstac", "load", "items", str(items_path), "--method", "upsert"],
        check=True,
    )
    print(f"Loaded D6 hospital points: {len(features)}", flush=True)


def run_d6_ingest() -> None:
    pbf_path = _ensure_pbf()
    os.makedirs(OUTPUT_PATH.parent, exist_ok=True)

    if (
        not OUTPUT_PATH.is_file()
        or OUTPUT_PATH.stat().st_size == 0
        or OUTPUT_PATH.stat().st_mtime < pbf_path.stat().st_mtime
    ):
        with tempfile.TemporaryDirectory(prefix="d6-") as temporary_dir:
            filtered_path = Path(temporary_dir) / "hospitals.osm.pbf"
            exported_path = Path(temporary_dir) / "hospitals.geojson"
            _run_osmium(
                [
                    "osmium",
                    "tags-filter",
                    "--remove-tags",
                    "--output",
                    str(filtered_path),
                    str(pbf_path),
                    "nwr/amenity=hospital",
                ],
                "hospital amenity filtering",
                pbf_path,
            )
            _run_osmium(
                [
                    "osmium",
                    "export",
                    "--geometry-types=point,polygon",
                    "--attributes=id,type",
                    "--output",
                    str(exported_path),
                    str(filtered_path),
                ],
                "GeoJSON export",
                filtered_path,
            )

            source = json.loads(exported_path.read_text(encoding="utf-8"))
            features = _hospital_features(source)
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=f".{OUTPUT_PATH.stem}.",
                suffix=OUTPUT_PATH.suffix,
                dir=OUTPUT_PATH.parent,
            )
            os.close(descriptor)
            temporary_output = Path(temporary_name)
            try:
                temporary_output.write_text(
                    json.dumps(
                        {"type": "FeatureCollection", "features": features},
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                    encoding="utf-8",
                )
                os.replace(temporary_output, OUTPUT_PATH)
            finally:
                temporary_output.unlink(missing_ok=True)
    else:
        source = json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))
        features = source.get("features", [])

    if not OUTPUT_PATH.is_file() or OUTPUT_PATH.stat().st_size == 0:
        raise RuntimeError(
            f"D6 OSM hospitals dataset requires a non-empty GeoJSON file: "
            f"{OUTPUT_PATH}"
        )

    snapshot_time = datetime.fromtimestamp(pbf_path.stat().st_mtime, UTC)
    _load_items(features, snapshot_time)
    return True


if __name__ == "__main__":
    run_d6_ingest()

"""Shared access to BKG VG250 district boundaries."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

VG250_PATH = Path("/data/raw/d4/vg250_2022.zip")
VG250_LAYER = (
    "vg250_12-31.utm32s.shape.ebenen/vg250_ebenen_1231/VG250_KRS.shp"
)
BKG_LAYER = f"/vsizip/{VG250_PATH}/{VG250_LAYER}"


def export_districts(output_path: Path) -> list[dict]:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bkg-") as directory:
        raw_path = Path(directory) / "districts.geojson"
        subprocess.run(
            [
                "ogr2ogr",
                "-f",
                "GeoJSON",
                "-t_srs",
                "EPSG:4326",
                "-select",
                "AGS,GEN",
                "-lco",
                "RFC7946=YES",
                str(raw_path),
                BKG_LAYER,
            ],
            check=True,
        )
        data = json.loads(raw_path.read_text(encoding="utf-8"))

    features = []
    for feature in data.get("features", []):
        properties = feature.get("properties") or {}
        ags = str(properties.get("AGS") or "").strip()
        if not ags:
            continue
        feature["properties"] = {
            "ags": ags.zfill(5),
            "name": properties.get("GEN"),
        }
        features.append(feature)

    if not features:
        raise RuntimeError("The BKG VG250 archive contains no district features.")

    output_path.write_text(
        json.dumps(
            {"type": "FeatureCollection", "features": features},
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )
    return features

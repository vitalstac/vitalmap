"""Import Deutschlandatlas GP density joined to BKG district geometries."""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import geopandas as gpd
import pandas as pd

if __package__:
    from .ingest_districts import VG250_PATH
    from .source_downloads import D5_SOURCE_URL, VG250_SOURCE_URL, ensure_downloaded
else:
    from ingest_districts import VG250_PATH
    from source_downloads import D5_SOURCE_URL, VG250_SOURCE_URL, ensure_downloaded

log = logging.getLogger("ingest_d5")

SOURCE_PATH = Path("/data/raw/d5/Deutschlandatlas_Daten.xlsx")
OUTPUT_PATH = Path("/data/public/vectors/d5/inkar_gp_density.fgb")
COLLECTION_ID = "inkar-gp-density-districts"
ITEM_ID = "inkar-gp-density-latest"
VALUE_COLUMN = "v_harzt"
DATA_YEAR = 2022
AREA_STATUS = "2022-12-31"
MAX_UNMATCHED = 5
VALUE_MINIMUM, VALUE_MAXIMUM = 40.0, 140.0
SIMPLIFY_METERS = 250
BBOX = [5.866, 47.27, 15.042, 55.058]
TABLE_EXTENSION = "https://stac-extensions.github.io/table/v1.2.0/schema.json"
VG250_ZIP_LAYER = "vg250_12-31.utm32s.shape.ebenen/vg250_ebenen_1231/VG250_KRS.shp"
D5_EXCEL_SHEET = "Deutschlandatlas_KRS1222"
_SAMPLE_PRINTED = False


@dataclass(frozen=True)
class D5IngestSummary:
    joined_districts: int
    unmatched_geometry: list[str]
    unmatched_values: list[str]
    minimum: float
    maximum: float
    mean: float
    dropped_invalid_rows: list[dict[str, str]]


def _digits(value: object) -> str:
    if pd.isna(value):
        return ""
    if isinstance(value, float) and value.is_integer():
        value = str(int(value))
    return re.sub(r"\D", "", str(value).strip())


def _split_area_key(value: object) -> tuple[str | None, str, str]:
    raw_value = str(value).strip()
    match = re.match(r"^\s*(\d+)\s*(.*?)\s*$", raw_value)
    if not match:
        return None, "", raw_value
    key, name = match.groups()
    name = name.strip(" \t|,:;-")
    if 1 <= len(key) <= 5:
        return key.zfill(5), name, key
    if len(key) <= 8:
        regionalschluessel = key.zfill(8)
        if regionalschluessel.endswith("000"):
            return regionalschluessel[:5], name, key
    return None, name, key


def _geometry_ags(value: object) -> str | None:
    digits = _digits(value)
    return digits.zfill(5) if 1 <= len(digits) <= 5 else None


def _read_values(path: Path | None = None) -> pd.DataFrame:
    global _SAMPLE_PRINTED
    path = path or SOURCE_PATH
    if not path.is_file():
        raise FileNotFoundError(f"Deutschlandatlas source file not found: {path}")
    if path.suffix.lower() == ".xlsx":
        headers = pd.read_excel(
            path,
            sheet_name=D5_EXCEL_SHEET,
            header=None,
            nrows=4,
            dtype="string",
        )
        indicator_columns = [
            index
            for index, value in enumerate(headers.iloc[3].tolist())
            if VALUE_COLUMN in str(value)
        ]
        if len(indicator_columns) != 1:
            raise RuntimeError(
                f"Deutschlandatlas sheet {D5_EXCEL_SHEET!r} must contain exactly "
                f"one {VALUE_COLUMN!r} indicator column."
            )
        table = pd.read_excel(
            path,
            sheet_name=D5_EXCEL_SHEET,
            header=None,
            skiprows=4,
            usecols=[0, 1, indicator_columns[0]],
            dtype="string",
        )
        table.columns = ["Regionalschlüssel", "Kreisname", VALUE_COLUMN]
        table["Regionalschlüssel"] = (
            table["Regionalschlüssel"].fillna("").str.cat(
                table["Kreisname"].fillna(""), sep=" "
            )
        )
        table = table.drop(columns="Kreisname")
        log.info("Read D5 Excel workbook sheet %s.", D5_EXCEL_SHEET)
    else:
        table = None
        for encoding in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                table = pd.read_csv(path, sep=";", dtype="string", encoding=encoding)
                log.info("Read D5 CSV with %s encoding.", encoding)
                break
            except UnicodeDecodeError:
                continue
        if table is None:
            raise RuntimeError(f"Could not decode D5 CSV: {path}")

    if not _SAMPLE_PRINTED:
        print(f"D5 Deutschlandatlas CSV header: {table.columns.tolist()}", flush=True)
        print(
            f"D5 Deutschlandatlas first 5 rows: "
            f"{table.head(5).to_dict(orient='records')}",
            flush=True,
        )
        _SAMPLE_PRINTED = True
    if VALUE_COLUMN not in table.columns:
        raise RuntimeError(
            f"Deutschlandatlas CSV is missing required indicator column "
            f"{VALUE_COLUMN!r}."
        )
    if len(table.columns) < 2:
        raise RuntimeError("Deutschlandatlas CSV is missing its combined area column.")

    area_column = table.columns[0]
    parsed_areas = table[area_column].map(_split_area_key)
    table = table.copy()
    table["ags"] = parsed_areas.map(lambda parsed: parsed[0])
    table["name"] = parsed_areas.map(lambda parsed: parsed[1])
    rows_read = len(table)
    invalid_area = table["ags"].isna()
    dropped_invalid_rows = [
        {"key": parsed[2], "name": parsed[1]} for parsed in parsed_areas[invalid_area]
    ]
    table = table.loc[~invalid_area].copy()
    rows_dropped = int(invalid_area.sum())
    print(
        f"D5 source rows: read={rows_read}, dropped={rows_dropped} "
        f"(invalid/non-district area key={rows_dropped})",
        flush=True,
    )
    table["gp_per_100k"] = pd.to_numeric(
        table[VALUE_COLUMN].str.strip().str.replace(",", ".", regex=False),
        errors="coerce",
    )
    missing_values = table["gp_per_100k"].isna() | table["gp_per_100k"].eq(-9999)
    if missing_values.any():
        missing_ags = sorted(table.loc[missing_values, "ags"].unique().tolist())
        log.error("D5 missing Hausärzte values for AGS: %s", missing_ags)
        raise RuntimeError(f"D5 has missing Hausärzte values for AGS: {missing_ags}")
    if table["ags"].duplicated().any():
        duplicate_count = int(table["ags"].duplicated(False).sum())
        raise RuntimeError(
            f"Duplicate AGS in Deutschlandatlas CSV ({duplicate_count} duplicate rows)."
        )
    invalid = table.loc[
        ~table["gp_per_100k"].between(VALUE_MINIMUM, VALUE_MAXIMUM), "ags"
    ].tolist()
    if invalid:
        raise RuntimeError(
            f"Hausärzte values outside {VALUE_MINIMUM:g}-{VALUE_MAXIMUM:g} "
            f"per 100,000 ({len(invalid)} district rows)."
        )
    result = table[["ags", "name", "gp_per_100k"]].reset_index(drop=True)
    result.attrs["dropped_invalid_rows"] = dropped_invalid_rows
    return result


def _read_districts(path: Path | None = None) -> gpd.GeoDataFrame:
    path = path or VG250_PATH
    if not path.is_file():
        raise FileNotFoundError(f"D5 BKG VG250 file not found: {path}")
    if path.suffix.lower() == ".zip":
        districts = gpd.read_file(f"zip://{path}!{VG250_ZIP_LAYER}")
    elif path.suffix.lower() == ".gpkg":
        districts = gpd.read_file(path, layer="VG250_KRS")
    else:
        districts = gpd.read_file(path)
    districts.columns = [
        c.upper() if c.lower() != "geometry" else "geometry" for c in districts.columns
    ]
    if "GF" not in districts.columns:
        raise RuntimeError("BKG VG250 Kreise layer is missing mandatory GF column.")
    if "AGS" not in districts.columns:
        raise RuntimeError("BKG VG250 Kreise layer is missing AGS column.")
    if "GEN" not in districts.columns:
        raise RuntimeError("BKG VG250 Kreise layer is missing district names (GEN).")
    if districts.crs is None:
        raise RuntimeError("BKG VG250 Kreise layer has no CRS.")
    districts = districts.loc[
        pd.to_numeric(districts["GF"], errors="coerce") == 4
    ].copy()
    if districts.empty:
        raise RuntimeError("BKG VG250 GF=4 filter returned no districts.")
    districts["ags"] = districts["AGS"].map(_geometry_ags)
    if districts["ags"].isna().any():
        raise RuntimeError("BKG VG250 contains invalid AGS values after GF=4 filter.")
    if districts["ags"].duplicated().any():
        duplicates = sorted(
            districts.loc[districts["ags"].duplicated(False), "ags"].unique()
        )
        raise RuntimeError(f"BKG GF=4 filter leaves non-unique AGS: {duplicates}")
    return districts.rename(columns={"GEN": "name"})[["ags", "name", "geometry"]]


def _join_and_write() -> D5IngestSummary:
    table = _read_values()
    dropped_invalid_rows = table.attrs.get("dropped_invalid_rows", [])
    districts = _read_districts()
    merged = districts.merge(table, on="ags", how="outer", indicator=True)
    geometry_only = merged.loc[merged["_merge"] == "left_only"]
    values_only = merged.loc[merged["_merge"] == "right_only"]
    unmatched_geometry = sorted(geometry_only["ags"].tolist())
    unmatched_values = sorted(values_only["ags"].tolist())
    for row in geometry_only.itertuples():
        log.warning("D5 geometry without value: AGS=%s", row.ags)
    for row in values_only.itertuples():
        log.warning("D5 value without geometry: %s", row.ags)
    if len(geometry_only) + len(values_only) > MAX_UNMATCHED:
        raise RuntimeError(
            f"More than {MAX_UNMATCHED} unmatched districts: "
            f"geometry without value={len(geometry_only)}, "
            f"value without geometry={len(values_only)}"
        )
    joined = merged.loc[merged["_merge"] == "both"].drop(columns="_merge")
    if joined.empty:
        raise RuntimeError("Deutschlandatlas values do not match any BKG districts.")
    joined["name"] = joined["name_y"].replace("", pd.NA).fillna(joined["name_x"])
    joined = joined.drop(columns=["name_x", "name_y"])
    joined = gpd.GeoDataFrame(joined, geometry="geometry", crs=districts.crs)
    joined = joined.to_crs("EPSG:25832")
    joined["geometry"] = joined.geometry.simplify(
        SIMPLIFY_METERS, preserve_topology=True
    )
    joined = joined.to_crs("EPSG:4326")
    joined["year"] = DATA_YEAR
    joined = joined[["ags", "name", "gp_per_100k", "year", "geometry"]]
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{OUTPUT_PATH.stem}.",
        suffix=OUTPUT_PATH.suffix,
        dir=OUTPUT_PATH.parent,
    )
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        temp_path.unlink()
        joined.to_file(temp_path, driver="FlatGeobuf", index=False)
        os.replace(temp_path, OUTPUT_PATH)
    finally:
        temp_path.unlink(missing_ok=True)
    return D5IngestSummary(
        joined_districts=len(joined),
        unmatched_geometry=unmatched_geometry,
        unmatched_values=unmatched_values,
        minimum=float(joined["gp_per_100k"].min()),
        maximum=float(joined["gp_per_100k"].max()),
        mean=float(joined["gp_per_100k"].mean()),
        dropped_invalid_rows=dropped_invalid_rows,
    )


def _load_item(count: int, minimum: float, maximum: float) -> None:
    item = {
        "type": "Feature",
        "stac_version": "1.1.0",
        "stac_extensions": [
            "https://vitalstac.github.io/health/v0.2.0/schema.json",
            TABLE_EXTENSION,
        ],
        "id": ITEM_ID,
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
            "datetime": datetime(DATA_YEAR, 12, 31, 23, 59, 59, tzinfo=UTC)
            .isoformat()
            .replace("+00:00", "Z"),
            "area_status": f"Gebietsstand {AREA_STATUS}",
            "source": (
                "Deutschlandatlas (Destatis/BMWSB), indicator v_harzt, data basis: "
                "Bundesärztekammer, 2022; geometries © BKG (VG250)"
            ),
            "geometry_source": "BKG VG250 Kreise, GF=4; geometries © BKG VG250",
            "license": (
                "geometries dl-de/by-2-0; attributes license not yet confirmed "
                "(TODO: verify with Deutschlandatlas)"
            ),
            "geometry_license": "dl-de/by-2-0",
            "attribute_license": (
                "license not yet confirmed (TODO: verify with Deutschlandatlas)"
            ),
            "health:representation_type": ["vector"],
            "health:scale": 250000,
            "health:format": ["FlatGeobuf"],
            "processing:lineage": (
                "Deutschlandatlas KRS1222 v_harzt (2022; data basis: "
                "Bundesärztekammer), joined by 5-digit AGS to BKG VG250 "
                f"Kreise GF=4 (area status {AREA_STATUS}); topology-preserving "
                f"{SIMPLIFY_METERS} m simplification in EPSG:25832."
            ),
        },
        "assets": {
            "data": {
                "href": str(OUTPUT_PATH),
                "type": "application/vnd.flatgeobuf",
                "title": f"Hausärzte je 100.000 Einwohner, Kreise ({DATA_YEAR})",
                "roles": ["data"],
                "unit": "GP per 100,000 inhabitants",
                "table:columns": [
                    {"name": "ags", "type": "string"},
                    {"name": "name", "type": "string"},
                    {"name": "gp_per_100k", "type": "number"},
                    {"name": "year", "type": "integer"},
                ],
                "statistics": {"minimum": minimum, "maximum": maximum},
            }
        },
        "links": [
            {
                "rel": "via",
                "href": "https://deutschlandatlas.bund.de/",
                "title": "Deutschlandatlas (Destatis/BMWSB)",
            },
            {
                "rel": "via",
                "href": "https://gdz.bkg.bund.de/index.php/default/digitale-geodaten/verwaltungsgebiete/verwaltungsgebiete-1-250-000-stand-31-12-vg250-31-12.html",
                "title": "BKG VG250 geometries only; dl-de/by-2-0",
            },
            {
                "rel": "license",
                "href": "https://www.govdata.de/dl-de/by-2-0",
                "title": "BKG VG250 geometries only: dl-de/by-2-0",
            },
        ],
    }
    item_path = Path("/tmp/d5_items.ndjson")
    item_path.write_text(json.dumps(item) + "\n", encoding="utf-8")
    subprocess.run(
        ["pypgstac", "load", "items", str(item_path), "--method", "upsert"],
        check=True,
    )
    log.info("Loaded D5 Deutschlandatlas districts: %d (%d).", count, DATA_YEAR)


def run_d5_ingest() -> bool:
    ensure_downloaded(D5_SOURCE_URL, SOURCE_PATH, "D5 Deutschlandatlas workbook")
    ensure_downloaded(VG250_SOURCE_URL, VG250_PATH, "BKG VG250 2022 archive")
    summary = _join_and_write()
    _load_item(summary.joined_districts, summary.minimum, summary.maximum)
    unmatched_geometry = (
        f" {summary.unmatched_geometry}" if len(summary.unmatched_geometry) < 10 else ""
    )
    unmatched_values = (
        f" {summary.unmatched_values}" if len(summary.unmatched_values) < 10 else ""
    )
    dropped_rows = [
        f"key={row['key']!r}, name={row['name']!r}"
        for row in summary.dropped_invalid_rows
    ]
    print(
        "D5 summary: "
        f"joined_districts={summary.joined_districts}; "
        f"unmatched_geometry_count={len(summary.unmatched_geometry)}"
        f"{unmatched_geometry}; "
        f"unmatched_values_count={len(summary.unmatched_values)}"
        f"{unmatched_values}; "
        f"v_harzt_min={summary.minimum:g}, max={summary.maximum:g}, "
        f"mean={summary.mean:g}; "
        f"dropped_invalid_rows={len(dropped_rows)} [{'; '.join(dropped_rows)}]; "
        f"output={OUTPUT_PATH}; stac_item_id={ITEM_ID}",
        flush=True,
    )
    return True


if __name__ == "__main__":
    run_d5_ingest()

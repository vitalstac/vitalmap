from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import Polygon

from backend.ingestion import ingest_d5


def _csv(path, rows):
    path.write_text(
        "Regionalschlüssel;v_harzt\n" + rows,
        encoding="utf-8",
    )
    return path


def test_read_values_uses_exact_indicator_and_normalizes_ags(tmp_path):
    source = _csv(
        tmp_path / "districts.csv",
        "1001000 Flensburg;75,5\n01002 Kiel;83,25\n",
    )

    values = ingest_d5._read_values(source)

    assert values.to_dict("records") == [
        {"ags": "01001", "name": "Flensburg", "gp_per_100k": 75.5},
        {"ags": "01002", "name": "Kiel", "gp_per_100k": 83.25},
    ]


def test_read_values_reads_harzt_indicator_from_official_workbook(
    tmp_path, monkeypatch
):
    source = tmp_path / "Deutschlandatlas_Daten.xlsx"
    source.touch()
    header = pd.DataFrame(
        [
            [None] * 12,
            [None] * 12,
            [None] * 12,
            ["KRS1222", "Kreisname", *([None] * 9), "Indikatorkürzel: v_harzt"],
        ]
    )
    rows = pd.DataFrame(
        [["1001000", "Flensburg, Stadt", "65,1"], ["1002000", "Kiel", "67,2"]]
    )
    calls = []

    def read_excel(_path, **kwargs):
        calls.append(kwargs)
        return header if kwargs.get("nrows") == 4 else rows

    monkeypatch.setattr(ingest_d5.pd, "read_excel", read_excel)

    values = ingest_d5._read_values(source)

    assert values.to_dict("records") == [
        {"ags": "01001", "name": "Flensburg, Stadt", "gp_per_100k": 65.1},
        {"ags": "01002", "name": "Kiel", "gp_per_100k": 67.2},
    ]
    assert all(call["sheet_name"] == "Deutschlandatlas_KRS1222" for call in calls)
    assert calls[1]["usecols"] == [0, 1, 11]


def test_regionalschluessel_is_padded_to_eight_before_extracting_ags():
    assert ingest_d5._split_area_key("1001000 Flensburg") == (
        "01001",
        "Flensburg",
        "1001000",
    )


def test_read_values_keeps_invalid_row_key_and_name_for_summary(tmp_path):
    source = _csv(
        tmp_path / "districts.csv",
        "01001 Flensburg;75,5\n123456789 Invalid District;80,0\n",
    )

    values = ingest_d5._read_values(source)

    assert values.attrs["dropped_invalid_rows"] == [
        {"key": "123456789", "name": "Invalid District"}
    ]


def test_read_values_prints_source_sample_only_once(tmp_path, monkeypatch, capsys):
    source = _csv(tmp_path / "districts.csv", "01001 Flensburg;75,5\n")
    monkeypatch.setattr(ingest_d5, "_SAMPLE_PRINTED", False)

    ingest_d5._read_values(source)
    ingest_d5._read_values(source)

    output = capsys.readouterr().out
    assert output.count("CSV header:") == 1
    assert output.count("first 5 rows:") == 1


def test_read_values_rejects_missing_exact_field_null_duplicate_and_out_of_range(
    tmp_path, caplog
):
    source = tmp_path / "districts.csv"
    source.write_text(
        "Regionalschlüssel;v_harzt_10k\n01001;7,5\n",
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="missing required indicator column"):
        ingest_d5._read_values(source)

    _csv(source, "01001 Flensburg;-9999\n")
    with pytest.raises(RuntimeError, match="missing Hausärzte values"):
        ingest_d5._read_values(source)
    assert "01001" in caplog.text

    _csv(source, "01001 Flensburg;75\n01001 Test;80\n")
    with pytest.raises(RuntimeError, match="Duplicate AGS"):
        ingest_d5._read_values(source)

    _csv(source, "01001 Flensburg;141\n")
    with pytest.raises(RuntimeError, match="outside 40-140"):
        ingest_d5._read_values(source)


def test_read_districts_filters_gf4_and_rejects_missing_or_duplicate_columns(
    tmp_path, monkeypatch
):
    source_path = tmp_path / "vg250.zip"
    source_path.touch()
    monkeypatch.setattr(ingest_d5, "VG250_PATH", source_path)
    frame = gpd.GeoDataFrame(
        {
            "AGS": ["1001", "1002"],
            "GEN": ["A", "B"],
            "GF": [4, 3],
        },
        geometry=[Polygon(), Polygon()],
        crs="EPSG:25832",
    )
    monkeypatch.setattr(ingest_d5.gpd, "read_file", lambda *_args, **_kwargs: frame)

    districts = ingest_d5._read_districts()
    assert districts["ags"].tolist() == ["01001"]

    monkeypatch.setattr(
        ingest_d5.gpd,
        "read_file",
        lambda *_args, **_kwargs: frame.drop(columns="GF"),
    )
    with pytest.raises(RuntimeError, match="missing mandatory GF"):
        ingest_d5._read_districts()

    duplicate_frame = gpd.GeoDataFrame(
        {"AGS": ["01001", "01001"], "GEN": ["A", "A2"], "GF": [4, 4]},
        geometry=[Polygon(), Polygon()],
        crs="EPSG:25832",
    )
    monkeypatch.setattr(
        ingest_d5.gpd, "read_file", lambda *_args, **_kwargs: duplicate_frame
    )
    with pytest.raises(RuntimeError, match="non-unique AGS"):
        ingest_d5._read_districts()


def test_join_logs_unmatched_and_rejects_more_than_five(monkeypatch, caplog):
    values = pd.DataFrame(
        {
            "ags": [f"{number:05d}" for number in range(1, 8)],
            "name": ["district"] * 7,
            "gp_per_100k": [70.0] * 7,
        }
    )
    districts = gpd.GeoDataFrame(
        {"ags": ["00001"], "name": ["Test"]},
        geometry=[Polygon()],
        crs="EPSG:25832",
    )
    monkeypatch.setattr(ingest_d5, "_read_values", lambda: values)
    monkeypatch.setattr(ingest_d5, "_read_districts", lambda: districts)

    with pytest.raises(RuntimeError, match="More than 5 unmatched"):
        ingest_d5._join_and_write()
    assert "00002" in caplog.text


def test_join_summary_contains_unmatched_and_v_harzt_statistics(tmp_path, monkeypatch):
    values = pd.DataFrame(
        {
            "ags": ["01001", "01002"],
            "name": ["District 1", "District 2"],
            "gp_per_100k": [70.0, 80.0],
        }
    )
    districts = gpd.GeoDataFrame(
        {
            "ags": ["01001", "01002", "01003"],
            "name": ["BKG 1", "BKG 2", "BKG 3"],
        },
        geometry=[
            Polygon([(7, 52), (7.1, 52), (7.1, 52.1), (7, 52.1)]),
            Polygon([(8, 52), (8.1, 52), (8.1, 52.1), (8, 52.1)]),
            Polygon([(9, 52), (9.1, 52), (9.1, 52.1), (9, 52.1)]),
        ],
        crs="EPSG:4326",
    )
    monkeypatch.setattr(ingest_d5, "_read_values", lambda: values)
    monkeypatch.setattr(ingest_d5, "_read_districts", lambda: districts)
    monkeypatch.setattr(ingest_d5, "OUTPUT_PATH", tmp_path / "result.fgb")

    def write_fake_flatgeobuf(_self, path, **_kwargs):
        Path(path).write_bytes(b"flatgeobuf test")

    monkeypatch.setattr(gpd.GeoDataFrame, "to_file", write_fake_flatgeobuf)

    summary = ingest_d5._join_and_write()

    assert summary.joined_districts == 2
    assert summary.unmatched_geometry == ["01003"]
    assert summary.unmatched_values == []
    assert (summary.minimum, summary.maximum, summary.mean) == (70.0, 80.0, 75.0)


def test_run_ingest_logs_summary_fields(tmp_path, monkeypatch, capsys):
    source = tmp_path / "Deutschlandatlas_KRS1222.csv"
    monkeypatch.setattr(ingest_d5, "SOURCE_PATH", source)
    monkeypatch.setattr(ingest_d5, "OUTPUT_PATH", tmp_path / "out.fgb")
    downloads = []
    monkeypatch.setattr(
        ingest_d5, "ensure_downloaded", lambda *args: downloads.append(args)
    )
    summary = ingest_d5.D5IngestSummary(
        joined_districts=2,
        unmatched_geometry=["01003"],
        unmatched_values=["01004"],
        minimum=60.0,
        maximum=90.0,
        mean=75.0,
        dropped_invalid_rows=[{"key": "bad", "name": "Bad row"}],
    )
    monkeypatch.setattr(ingest_d5, "_join_and_write", lambda: summary)
    loaded_items = []
    monkeypatch.setattr(
        ingest_d5, "_load_item", lambda *args: loaded_items.append(args)
    )

    assert ingest_d5.run_d5_ingest()

    output = capsys.readouterr().out
    assert "joined_districts=2" in output
    assert "unmatched_geometry_count=1 ['01003']" in output
    assert "unmatched_values_count=1 ['01004']" in output
    assert "v_harzt_min=60, max=90, mean=75" in output
    assert "key='bad', name='Bad row'" in output
    assert str(ingest_d5.OUTPUT_PATH) in output
    assert ingest_d5.ITEM_ID in output
    assert loaded_items == [(2, 60.0, 90.0)]
    assert downloads == [
        (ingest_d5.D5_SOURCE_URL, source, "D5 Deutschlandatlas workbook"),
        (ingest_d5.VG250_SOURCE_URL, ingest_d5.VG250_PATH, "BKG VG250 2022 archive"),
    ]

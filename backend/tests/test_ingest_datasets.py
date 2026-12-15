import csv

import pytest

from backend.ingestion import ingest_d5
from backend.ingestion.ingest_d4 import _normalize_csv


def test_normalize_rki_rows(tmp_path):
    source = tmp_path / "source.csv"
    output = tmp_path / "incidence.csv"
    source.write_text(
        "Meldedatum,Landkreis_id,Inzidenz_7-Tage\n"
        "2020-03-01,01001,12.5\n"
        "2020-03-02,01001,\n"
        "2020-03-01,01002,8.2\n",
        encoding="utf-8",
    )

    start, end, count = _normalize_csv(source, output)

    with output.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert (start, end, count) == ("2020-03-01", "2020-03-01", 2)
    assert rows == [
        {"ags": "01001", "datum": "2020-03-01", "inzidenz": "12.5"},
        {"ags": "01002", "datum": "2020-03-01", "inzidenz": "8.2"},
    ]


def test_d5_reads_v_harzt_and_normalizes_ars_to_ags(tmp_path):
    source = tmp_path / "districts.csv"
    source.write_text(
        "Regionalschlüssel;v_harzt\n1001000;72,5\n01002000;83,25\n",
        encoding="utf-8",
    )

    values = ingest_d5._read_values(source)

    assert values.to_dict("records") == [
        {"ags": "01001", "name": "", "gp_per_100k": 72.5},
        {"ags": "01002", "name": "", "gp_per_100k": 83.25},
    ]


def test_d5_requires_exact_pdf_indicator_column(tmp_path):
    source = tmp_path / "districts.csv"
    source.write_text(
        "Regionalschlüssel;other\n01001000;72,5\n",
        encoding="utf-8",
    )
    with pytest.raises(
        RuntimeError, match="missing required indicator column.*v_harzt"
    ):
        ingest_d5._read_values(source)


def test_d5_rejects_duplicate_ags_and_null_or_implausible_values(tmp_path):
    source = tmp_path / "districts.csv"
    source.write_text(
        "Regionalschlüssel;v_harzt\n01001000;72,5\n01001000;73,0\n",
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="Duplicate AGS"):
        ingest_d5._read_values(source)

    source.write_text(
        "Regionalschlüssel;v_harzt\n01001000;\n",
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="missing Hausärzte"):
        ingest_d5._read_values(source)

    source.write_text(
        "Regionalschlüssel;v_harzt\n01001000;150,0\n",
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="outside 40-140"):
        ingest_d5._read_values(source)

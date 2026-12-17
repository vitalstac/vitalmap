import csv
import subprocess

import pytest

from backend.ingestion import ingest, ingest_d5
from backend.ingestion.ingest_d4 import _normalize_csv


def _configure_ingest(monkeypatch, files):
    commands = []
    monkeypatch.setattr(ingest.glob, "glob", lambda _pattern: files)
    monkeypatch.setattr(ingest, "validate", lambda *_args: True)

    def run(command):
        commands.append(command)
        return 0

    monkeypatch.setattr(ingest, "run", run)
    monkeypatch.delenv("INGEST_SKIP_D4_D6", raising=False)
    return commands


def test_ingest_skips_missing_d4_and_loads_queryables(monkeypatch, capsys):
    files = [
        "/data/collections/d3-dwd-hot-days-collection.json",
        "/data/collections/d4-rki-covid19-collection.json",
    ]
    commands = _configure_ingest(monkeypatch, files)
    monkeypatch.setattr(ingest.os.path, "isfile", lambda _path: True)
    calls = []

    def fail_d4():
        raise FileNotFoundError(2, "No such file or directory", "/data/raw/d4/rki.csv")

    monkeypatch.setattr(ingest, "run_d3_ingest", lambda: calls.append("D3"))
    monkeypatch.setattr(ingest, "run_d4_ingest", fail_d4)

    assert ingest.main() == 0
    assert calls == ["D3"]
    assert commands[-1][1:3] == ["load_queryables", ingest.QUERYABLES]
    output = capsys.readouterr().out
    assert "Skipping D4:" in output
    assert "/data/raw/d4/rki.csv" in output
    assert "D3: ingested" in output
    assert "D4: skipped:" in output


def test_ingest_fails_if_all_configured_sources_fail(monkeypatch, capsys):
    files = [
        "/data/collections/d3-dwd-hot-days-collection.json",
        "/data/collections/d4-rki-covid19-collection.json",
    ]
    commands = _configure_ingest(monkeypatch, files)
    monkeypatch.setattr(ingest.os.path, "isfile", lambda _path: True)

    def fail_d3():
        raise RuntimeError("empty DWD data")

    def fail_d4():
        raise FileNotFoundError("/data/raw/d4/rki.csv")

    monkeypatch.setattr(ingest, "run_d3_ingest", fail_d3)
    monkeypatch.setattr(ingest, "run_d4_ingest", fail_d4)

    assert ingest.main() == 1
    assert commands[-1][1:3] == ["load_queryables", ingest.QUERYABLES]
    output = capsys.readouterr().out
    assert "D3: skipped: empty DWD data" in output
    assert "D4: skipped:" in output


def test_ingest_does_not_swallow_unexpected_source_errors(monkeypatch):
    files = ["/data/collections/d3-dwd-hot-days-collection.json"]
    commands = _configure_ingest(monkeypatch, files)

    def fail_with_subprocess_error():
        raise subprocess.CalledProcessError(1, ["pypgstac", "load"])

    monkeypatch.setattr(ingest, "run_d3_ingest", fail_with_subprocess_error)

    with pytest.raises(subprocess.CalledProcessError):
        ingest.main()

    assert not any(command[1:2] == ["load_queryables"] for command in commands)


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

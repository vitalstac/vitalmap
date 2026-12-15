import csv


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



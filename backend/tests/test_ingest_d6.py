import subprocess

import httpx
import pytest

from backend.ingestion import ingest_d6
from backend.ingestion.ingest_d6 import (
    _ensure_pbf,
    _hospital_features,
    _ring_centroid,
)


def test_ring_centroid():
    ring = [[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]

    assert _ring_centroid(ring) == (1, 1, 4)


def test_hospital_areas_become_point_features():
    source = {
        "features": [
            {
                "type": "Feature",
                "properties": {"@type": "way", "@id": 12, "amenity": "hospital"},
                "geometry": {
                    "type": "MultiPolygon",
                    "coordinates": [[[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]]],
                },
            },
            {
                "type": "Feature",
                "properties": {"@type": "node", "@id": 13, "amenity": "clinic"},
                "geometry": {"type": "Point", "coordinates": [3, 4]},
            },
        ]
    }

    features = _hospital_features(source)

    assert len(features) == 1
    assert features[0]["geometry"] == {"type": "Point", "coordinates": [1, 1]}
    assert features[0]["properties"]["amenity"] == "hospital"


def test_stale_pbf_cache_is_used_when_refresh_fails(monkeypatch, tmp_path):
    pbf_path = tmp_path / "source.pbf"
    pbf_path.write_bytes(b"cached extract")
    monkeypatch.setattr(ingest_d6, "PBF_PATH", pbf_path)
    monkeypatch.setattr(ingest_d6, "REFRESH_SECONDS", 0)

    class UnavailableClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def stream(self, *args, **kwargs):
            raise httpx.ConnectError("source unavailable")

    monkeypatch.setattr(ingest_d6.httpx, "Client", UnavailableClient)

    assert _ensure_pbf() == pbf_path


def test_osmium_failure_does_not_leave_hospital_geojson(monkeypatch, tmp_path):
    pbf_path = tmp_path / "source.pbf"
    pbf_path.write_bytes(b"pbf")
    output_path = tmp_path / "public" / "vectors" / "d6" / "hospitals.geojson"
    monkeypatch.setattr(ingest_d6, "_ensure_pbf", lambda: pbf_path)
    monkeypatch.setattr(ingest_d6, "OUTPUT_PATH", output_path)

    commands = []

    def failed_osmium(command, **_kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, returncode=1)

    monkeypatch.setattr(ingest_d6.subprocess, "run", failed_osmium)

    with pytest.raises(
        RuntimeError,
        match="D6 hospital amenity filtering failed",
    ) as error:
        ingest_d6.run_d6_ingest()

    assert not output_path.exists()
    assert "source.pbf" in str(error.value)
    assert str(output_path) in str(error.value)
    assert "nwr/amenity=hospital" in commands[0]
    assert "--overwrite" not in commands[0]
    assert "--skipfailures" not in commands[0]

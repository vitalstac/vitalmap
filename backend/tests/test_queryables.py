import json
import os
from pathlib import Path

import httpx
import pytest

# ADJUST: base URL of the STAC API (port and path from docker-compose.yml)
STAC_API_URL = os.environ.get("STAC_API_URL", "http://localhost:8080/stac").rstrip("/")
QUERYABLES_FILE = Path(__file__).resolve().parents[1] / "pgstac" / "queryables.json"

# Table 8: queryable -> (JSON Schema type, has a value list)
TABLE_8 = {
    "health:status": ("string", True),
    "health:update_frequency": ("string", True),
    "health:representation_type": ("array", True),
    "health:spatial_resolution": ("number", False),
    "health:temporal_resolution": ("string", False),
    "health:scale": ("integer", False),
    "health:format": ("array", True),
    "keywords": ("array", False),
}

# ADJUST: these must match the "id" fields in the example files
D1 = "eea-pm25-annual-mean"
D4 = "rki-covid19-incidence-districts"
D5 = "inkar-gp-density-districts"


def _enum(prop: dict) -> list | None:
    return prop.get("enum") or prop.get("items", {}).get("enum")


def _eq(field: str, value):
    return {"op": "=", "args": [{"property": field}, value]}


def _contains(field: str, values: list):
    return {"op": "a_contains", "args": [{"property": field}, values]}


# (case name, CQL2 filter, collections that must match, collections that must not)
FILTER_CASES = [
    ("status=completed", _eq("health:status", "completed"), {D1}, set()),
    (
        "update_frequency=annually",
        _eq("health:update_frequency", "annually"),
        {D1},
        {D4},
    ),
    (
        "representation_type contains grid",
        _contains("health:representation_type", ["grid"]),
        {D1},
        {D4},
    ),
    (
        "representation_type contains timeSeries",
        _contains("health:representation_type", ["timeSeries"]),
        {D4},
        {D1},
    ),
    (
        "spatial_resolution <= 1000",
        {"op": "<=", "args": [{"property": "health:spatial_resolution"}, 1000]},
        {D1},
        {D4},  # area aggregates have no spatial_resolution
    ),
    ("temporal_resolution=P1D", _eq("health:temporal_resolution", "P1D"), {D4}, {D1}),
    ("format contains COG", _contains("health:format", ["COG"]), {D1}, {D4}),
    ("format contains CSV", _contains("health:format", ["CSV"]), {D4}, {D1}),
    # D5 (scale 1:250,000) is not in the catalogue before KW 49, so this is skipped
    ("scale=250000", _eq("health:scale", 250000), {D5}, {D1, D4}),
    # ADJUST: only valid if D4 has health:status "onGoing" in its example file
    (
        "ongoing time series",
        {
            "op": "and",
            "args": [
                _eq("health:status", "onGoing"),
                _contains("health:representation_type", ["timeSeries"]),
            ],
        },
        {D4},
        {D1},
    ),
]


# ---------- Offline: queryables.json against Table 8 ----------


@pytest.fixture(scope="module")
def queryables_file() -> dict:
    return json.loads(QUERYABLES_FILE.read_text(encoding="utf-8"))


@pytest.mark.parametrize("field", TABLE_8)
def test_queryables_file_contains_field(queryables_file, field):
    expected_type, has_enum = TABLE_8[field]
    prop = queryables_file["properties"][field]
    assert prop["type"] == expected_type
    if has_enum:
        assert _enum(prop), f"{field}: value list is missing"


# ---------- Integration: running STAC API ----------


@pytest.fixture(scope="session")
def api():
    with httpx.Client(base_url=STAC_API_URL, timeout=30) as client:
        try:
            client.get("/").raise_for_status()
        except httpx.HTTPError:
            pytest.skip(f"STAC API at {STAC_API_URL} is not reachable")
        yield client


def collection_ids(api: httpx.Client, cql2: dict | None = None) -> set[str]:
    params: dict = {"limit": 100}
    if cql2 is not None:
        params["filter"] = json.dumps(cql2)
        params["filter-lang"] = "cql2-json"
    resp = api.get("/collections", params=params)
    resp.raise_for_status()
    return {c["id"] for c in resp.json()["collections"]}


@pytest.fixture(scope="session")
def all_ids(api) -> set[str]:
    return collection_ids(api)


@pytest.mark.parametrize("field", TABLE_8)
def test_api_lists_queryable_with_type_and_value_list(api, field):
    expected_type, has_enum = TABLE_8[field]
    resp = api.get("/queryables")
    resp.raise_for_status()
    prop = resp.json()["properties"][field]
    assert prop["type"] == expected_type
    if has_enum:
        assert _enum(prop), f"{field}: value list is missing in /queryables"


@pytest.mark.parametrize(
    ("name", "cql2", "expected", "forbidden"),
    FILTER_CASES,
    ids=[case[0] for case in FILTER_CASES],
)
def test_cql2_filter_result_set(api, all_ids, name, cql2, expected, forbidden):
    missing = expected - all_ids
    if missing:
        pytest.skip(f"Dataset not in the catalogue yet: {sorted(missing)}")
    hits = collection_ids(api, cql2)
    assert expected <= hits, f"{name}: missing {sorted(expected - hits)}"
    assert not (forbidden & hits), f"{name}: unexpected {sorted(forbidden & hits)}"

import os

import httpx

STAC_API_URL = os.environ.get("STAC_API_URL", "http://localhost:8080/stac").rstrip("/")


def get(path, **params):
    r = httpx.get(f"{STAC_API_URL}{path}", params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def test_q_free_text():
    data = get("/collections", q="PM2.5")
    ids = {c["id"] for c in data["collections"]}
    assert "eea-pm25-annual-mean" in ids


def test_sortby():
    data = get("/collections", sortby="id")
    ids = [c["id"] for c in data["collections"]]
    assert ids == sorted(ids)


def test_pagination():
    first = get("/collections", limit=2)
    assert len(first["collections"]) == 2
    next_link = next(
        (link for link in first["links"] if link["rel"] == "next"),
        None,
    )
    assert next_link is not None, "Expected a next link for the second page"
    r = httpx.get(next_link["href"], timeout=30)
    r.raise_for_status()
    second_ids = {c["id"] for c in r.json()["collections"]}
    assert second_ids.isdisjoint({c["id"] for c in first["collections"]})


def test_filter():
    data = get(
        "/collections",
        filter="\"health:status\" = 'completed'",
        **{"filter-lang": "cql2-text"},
    )
    ids = {c["id"] for c in data["collections"]}
    assert "eea-pm25-annual-mean" in ids
    assert all(c["health:status"] == "completed" for c in data["collections"])

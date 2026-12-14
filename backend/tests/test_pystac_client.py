import os

from pystac_client import Client

STAC_API_URL = os.environ.get("STAC_API_URL", "http://localhost:8080/stac").rstrip("/")

EXPECTED = {
    "eea-pm25-annual-mean",
    "worldpop-deu-population",
    "dwd-hot-days-annual",
    "rki-covid19-incidence-districts",
    "inkar-gp-density-districts",
    "osm-hospitals-nrw",
}


def test_open_and_browse_catalog():
    client = Client.open(STAC_API_URL)
    ids = {c.id for c in client.get_collections()}
    assert EXPECTED <= ids, f"missing: {sorted(EXPECTED - ids)}"


def test_collection_search():
    client = Client.open(STAC_API_URL)
    results = list(client.collection_search(q="PM2.5").collections())
    ids = {c.id for c in results}
    assert "eea-pm25-annual-mean" in ids

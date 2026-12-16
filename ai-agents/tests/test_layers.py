"""Tests für vitalmap_agent.layers und das Tool show_on_map (US-AGT-07, US-WEB-04/05).

Grundlage sind die gekürzten Collections in tests/fixtures/collections.
"""

import json
from pathlib import Path

import pytest

from vitalmap_agent.layers import (
    LayerSettings,
    NotDisplayableError,
    RasterSource,
    TimeSeriesSource,
    VectorSource,
    add_layer_event,
    derive_layer_spec,
    describe_for_model,
    media_kind,
)

FIXTURES = Path(__file__).parent / "fixtures" / "collections"
SETTINGS = LayerSettings(tiler_url="http://localhost:8080/tiler")


def load(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


# -- Raster ----------------------------------------------------------------------


def test_raster_mit_zeitschritten_d1():
    items = load("eea-pm25-annual-mean.items")["features"]
    layer = derive_layer_spec(load("eea-pm25-annual-mean"), items, SETTINGS)

    assert layer.kind == "raster"
    assert isinstance(layer.source, RasterSource)
    # Zeitschritte sortiert, Beschriftung nach P1Y nur das Jahr, jüngster gewählt.
    assert [s.label for s in layer.source.time_steps] == [
        "2020",
        "2021",
        "2022",
        "2023",
    ]
    assert layer.source.selected_time_step == 3
    tile = layer.source.tiles[0]
    assert tile.startswith(
        "http://localhost:8080/tiler/collections/eea-pm25-annual-mean/items/eea-pm25-2023/"
        "tiles/WebMercatorQuad/{z}/{x}/{y}?"
    )
    assert "rescale=0%2C25" in tile and "colormap_name=cividis" in tile

    legend = layer.legend
    assert legend.title == "PM2.5 annual mean"  # Titel aus renders
    assert legend.unit == "ug/m3"
    assert legend.range == (0, 25)
    assert legend.source == "European Environment Agency"
    assert legend.license == "CC BY 4.0"  # Titel des Lizenz-Links
    assert layer.bbox == [-31.3, 27.6, 44.8, 71.2]


def test_raster_ohne_items_nutzt_collection_mosaik():
    layer = derive_layer_spec(load("eea-pm25-annual-mean"), [], SETTINGS)
    assert layer.source.time_steps == []
    assert "/collections/eea-pm25-annual-mean/tiles/" in layer.source.tiles[0]


def test_raster_ohne_renders_nimmt_statistics_d2():
    layer = derive_layer_spec(load("worldpop-deu-population"), None, SETTINGS)
    assert layer.legend.range == (0, 812.5)
    assert layer.legend.unit == "{persons}"  # aus dem Band
    assert layer.legend.colormap == "cividis"


def test_nicht_barrierefreie_farbskala_wird_ersetzt():
    collection = load("eea-pm25-annual-mean")
    collection["renders"]["pm25"]["colormap_name"] = "jet"
    layer = derive_layer_spec(collection, None, SETTINGS)
    assert layer.legend.colormap == "cividis"
    assert "colormap_name=cividis" in layer.source.tiles[0]


def test_fehlende_angaben_bleiben_leer():
    collection = load("worldpop-deu-population")
    band = collection["assets"]["data"]["bands"][0]
    del band["unit"], band["statistics"]
    collection.pop("providers")
    layer = derive_layer_spec(collection, None, SETTINGS)
    # Keine erfundenen Werte: Die Web-App zeigt „nicht angegeben“.
    assert layer.legend.unit is None
    assert layer.legend.range is None
    assert layer.legend.source is None


# -- Vektor ----------------------------------------------------------------------


def test_vektorflaechen_mit_klassen_d5():
    layer = derive_layer_spec(load("inkar-gp-density-districts"), None, SETTINGS)
    assert layer.kind == "vector"
    assert isinstance(layer.source, VectorSource)
    assert layer.source.format == "flatgeobuf"
    assert layer.source.value_property == "gp_per_100k"  # nicht der Schlüssel "ags"
    assert layer.legend.unit == "GP per 100,000 inhabitants"
    assert (
        "Einheit: GP per 100,000 inhabitants."
        in describe_for_model(layer)
    )
    classes = layer.legend.classes
    assert [c.label for c in classes][:2] == ["unter 60", "60 bis unter 65"]
    assert classes[-1].color == "#FDE725"
    assert layer.legend.range is None and layer.legend.colormap is None
    assert layer.legend.license.startswith("Datenlizenz Deutschland")


def test_punkte_ohne_werte_sind_einfarbig_d6():
    layer = derive_layer_spec(load("osm-hospitals-nrw"), None, SETTINGS)
    assert layer.source.format == "geojson"
    assert layer.legend.color == "#0072B2"
    assert layer.legend.colormap is None
    assert layer.legend.source == "OpenStreetMap contributors"


def test_vektordatenpfad_wird_browser_erreichbar(monkeypatch):
    monkeypatch.setenv("ASSET_PUBLIC_URL", "http://localhost:8000/assets/")
    collection = load("osm-hospitals-nrw")
    collection["assets"]["data"]["href"] = "/data/public/vectors/d6/hospitals.geojson"

    layer = derive_layer_spec(collection, None, SETTINGS)

    assert layer.source.url == (
        "http://localhost:8000/assets/vectors/d6/hospitals.geojson"
    )


def test_klassen_ohne_farbe_bekommen_viridis():
    collection = load("inkar-gp-density-districts")
    for entry in collection["assets"]["data"]["classification:classes"]:
        entry.pop("color_hint")
    layer = derive_layer_spec(collection, None, SETTINGS)
    colors = [c.color for c in layer.legend.classes]
    assert colors[0] == "#440154" and colors[-1] == "#FDE725"


def test_shapefile_ist_nicht_darstellbar():
    collection = load("osm-hospitals-nrw")
    collection["assets"]["data"]["type"] = "application/x-shapefile"
    with pytest.raises(NotDisplayableError):
        derive_layer_spec(collection, None, SETTINGS)


# -- Zeitreihe -------------------------------------------------------------------


def test_zeitreihe_d4():
    layer = derive_layer_spec(load("rki-covid19-incidence-districts"), None, SETTINGS)
    assert layer.kind == "timeseries"
    source = layer.source
    assert isinstance(source, TimeSeriesSource)
    assert source.locations_url.endswith("districts.geojson")
    assert (source.join_key, source.time_column, source.value_column) == (
        "ags",
        "datum",
        "inzidenz",
    )
    assert layer.legend.unit == "{cases}/10*5"
    assert "Diagramm" in describe_for_model(layer)


def test_zeitreihenpfade_werden_browser_erreichbar(monkeypatch):
    monkeypatch.setenv("ASSET_PUBLIC_URL", "http://localhost:8000/assets")
    collection = load("rki-covid19-incidence-districts")
    collection["assets"]["data"]["href"] = "/data/public/tables/d4/incidence.csv"
    collection["assets"]["locations"]["href"] = (
        "/data/public/vectors/d4/districts.geojson"
    )

    layer = derive_layer_spec(collection, None, SETTINGS)

    assert layer.source.data_url == (
        "http://localhost:8000/assets/tables/d4/incidence.csv"
    )
    assert layer.source.locations_url == (
        "http://localhost:8000/assets/vectors/d4/districts.geojson"
    )


def test_zeitreihe_ohne_geometrien():
    collection = load("rki-covid19-incidence-districts")
    del collection["assets"]["locations"]
    with pytest.raises(NotDisplayableError, match="Geometrien"):
        derive_layer_spec(collection, None, SETTINGS)


def test_tabelle_ohne_raumbezug():
    collection = load("rki-covid19-incidence-districts")
    collection["health:representation_type"] = ["textTable"]
    with pytest.raises(NotDisplayableError, match="Tabelle"):
        derive_layer_spec(collection, None, SETTINGS)


# -- Hilfsfunktionen und Ereignis --------------------------------------------------


def test_medientypen():
    assert (
        media_kind("image/tiff; application=geotiff; profile=cloud-optimized") == "cog"
    )
    assert media_kind("application/geo+json") == "geojson"
    assert media_kind("text/csv; header=present") == "csv"
    assert media_kind("application/x-netcdf") is None


@pytest.mark.parametrize(
    "name",
    [
        "eea-pm25-annual-mean",
        "worldpop-deu-population",
        "rki-covid19-incidence-districts",
        "inkar-gp-density-districts",
        "osm-hospitals-nrw",
    ],
)
def test_map_action_passt_zum_schema(interface_validator, name):
    items = (
        load("eea-pm25-annual-mean.items")["features"]
        if name == "eea-pm25-annual-mean"
        else None
    )
    event = add_layer_event(derive_layer_spec(load(name), items, SETTINGS))
    assert event["event"] == "map_action" and event["data"]["action"] == "add_layer"
    source = event["data"]["params"]["source"]
    if name == "eea-pm25-annual-mean":
        assert source["time_urls"]
        assert set(source["time_urls"]) == set(event["data"]["params"]["timesteps"])
    elif name == "inkar-gp-density-districts":
        assert source["format"] == "flatgeobuf"
        assert source["value_property"] == "gp_per_100k"
    elif name == "rki-covid19-incidence-districts":
        assert source["join_column"] == "ags"
        assert source["time_column"] == "datum"
        assert source["value_column"] == "inzidenz"
    json.dumps(event)  # muss serialisierbar sein
    interface_validator("sse-events").validate(event)

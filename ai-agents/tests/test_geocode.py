"""Tests für vitalmap_agent.geocode und das Tool geocode (US-AGT-03).

Nominatim wird mit respx gemockt. Uhr und sleep sind ersetzt, damit die
Drosselung (1 Anfrage/s) geprüft werden kann, ohne dass Tests warten.
"""

import asyncio

import httpx
import pytest
import respx

from vitalmap_agent.geocode import (
    Geocoder,
    GeocoderSettings,
    Place,
    bbox_iou,
    choose,
    parse_nominatim,
)

BASE = "http://nominatim.test"
SEARCH = f"{BASE}/search"


class FakeClock:
    """Uhr, die nur weiterläuft, wenn sleep aufgerufen oder advance genutzt wird."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def advance(self, seconds: float) -> None:
        self.now += seconds


def hit(name, display, bbox_snwe, importance, osm_id, osm_type="relation", kind="city"):
    """Ein Treffer im Format von Nominatim (format=jsonv2)."""
    south, north, west, east = bbox_snwe
    return {
        "osm_type": osm_type,
        "osm_id": osm_id,
        "lat": str((south + north) / 2),
        "lon": str((west + east) / 2),
        "addresstype": kind,
        "importance": importance,
        "name": name,
        "display_name": display,
        "boundingbox": [str(v) for v in bbox_snwe],
        "geojson": {
            "type": "Point",
            "coordinates": [(west + east) / 2, (south + north) / 2],
        },
    }


MUENSTER = hit(
    "Münster",
    "Münster, Nordrhein-Westfalen, Deutschland",
    (51.84, 52.06, 7.47, 7.77),
    0.73,
    62591,
)
MUENSTER_HESSEN = hit(
    "Münster",
    "Münster, Landkreis Darmstadt-Dieburg, Hessen, Deutschland",
    (49.90, 49.94, 8.84, 8.90),
    0.41,
    111,
    kind="town",
)
NEUSTADT = [
    hit(
        "Neustadt an der Weinstraße",
        "Neustadt an der Weinstraße, Rheinland-Pfalz, Deutschland",
        (49.28, 49.42, 8.03, 8.25),
        0.52,
        1,
    ),
    hit(
        "Neustadt in Holstein",
        "Neustadt in Holstein, Ostholstein, Schleswig-Holstein, Deutschland",
        (54.07, 54.14, 10.77, 10.86),
        0.49,
        2,
    ),
    hit(
        "Neustadt an der Aisch",
        "Neustadt an der Aisch, Mittelfranken, Bayern, Deutschland",
        (49.55, 49.62, 10.54, 10.64),
        0.45,
        3,
    ),
]


def make_geocoder(clock: FakeClock, **overrides) -> Geocoder:
    settings = GeocoderSettings(base_url=BASE, **overrides)
    return Geocoder(
        settings, client=httpx.AsyncClient(), clock=clock, sleep=clock.sleep
    )


@pytest.fixture(autouse=True)
def _schnelle_wiederholung(monkeypatch):
    # Keine echte Wartezeit vor Wiederholungen (resilience.py).
    monkeypatch.setenv("AGENT_TOOL_BACKOFF_S", "0")


# -- reine Logik ---------------------------------------------------------------


def test_bbox_reihenfolge_wird_auf_stac_umgestellt():
    place = parse_nominatim([MUENSTER])[0]
    assert place.bbox == (7.47, 51.84, 7.77, 52.06)  # West, Süd, Ost, Nord
    assert place.id == "R62591"
    assert place.label == "Münster, Nordrhein-Westfalen, Deutschland"


def test_unvollstaendige_treffer_werden_uebersprungen():
    assert parse_nominatim([{"display_name": "kaputt"}, MUENSTER])[0].name == "Münster"


def test_deutlich_wichtigster_treffer_gewinnt():
    result = choose("Münster", parse_nominatim([MUENSTER, MUENSTER_HESSEN]))
    assert result.status == "ok"
    assert "Nordrhein-Westfalen" in result.place.label


def test_gleich_wichtige_treffer_sind_mehrdeutig():
    result = choose("Neustadt", parse_nominatim(NEUSTADT))
    assert result.status == "ambiguous"
    assert len(result.candidates) == 3
    event = result.clarify_event()
    assert event["topic"] == "place"
    assert event["question"] == "Welchen Ort meinen Sie mit „Neustadt“?"
    assert event["options"][0]["label"].startswith("Neustadt an der Weinstraße")
    assert "Mehrdeutig" in result.to_tool_content()


def test_kartenausschnitt_entscheidet_bei_mehrdeutigkeit():
    pfalz_view = (7.5, 49.0, 8.6, 49.8)  # Kartenausschnitt in Rheinland-Pfalz
    result = choose("Neustadt", parse_nominatim(NEUSTADT), view_bbox=pfalz_view)
    assert result.status == "ok"
    assert result.place.name == "Neustadt an der Weinstraße"


def test_gleicher_ort_wird_zusammengefasst():
    # Nominatim liefert Münster als Grenze und zusätzlich als Ortspunkt mit
    # winziger BBox und fast gleicher Wichtigkeit: Das ist kein Grund zu fragen.
    point = hit(
        "Münster",
        "Münster, Nordrhein-Westfalen, Deutschland",
        (51.962, 51.963, 7.625, 7.626),
        0.70,
        9,
        osm_type="node",
    )
    result = choose("Münster", parse_nominatim([MUENSTER, point]))
    assert result.status == "ok"
    assert result.place.id == "R62591"  # die Grenze, weil wichtiger


def test_nicht_gefunden():
    result = choose("Atlantis", [])
    assert result.status == "not_found"
    assert result.clarify_event() is None
    assert "Kein Ort" in result.to_tool_content()


def test_iou():
    assert bbox_iou((0, 0, 2, 2), (0, 0, 2, 2)) == 1
    assert bbox_iou((0, 0, 1, 1), (2, 2, 3, 3)) == 0


# -- HTTP, Cache, Drosselung -------------------------------------------------------


@pytest.mark.asyncio
@respx.mock
async def test_anfrage_enthaelt_nur_ortsnamen_und_user_agent():
    route = respx.get(SEARCH).mock(return_value=httpx.Response(200, json=[MUENSTER]))
    geocoder = make_geocoder(FakeClock())
    result = await geocoder.geocode("Münster")
    assert result.status == "ok"
    request = route.calls.last.request
    assert request.url.params["q"] == "Münster"
    assert request.url.params["format"] == "jsonv2"
    assert request.headers["User-Agent"].startswith("VitalMap/")


@pytest.mark.asyncio
@respx.mock
async def test_cache_spart_anfragen():
    route = respx.get(SEARCH).mock(return_value=httpx.Response(200, json=[MUENSTER]))
    geocoder = make_geocoder(FakeClock())
    await geocoder.geocode("Münster")
    await geocoder.geocode("  münster ")  # gleiche Anfrage, anders geschrieben
    assert route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_cache_laeuft_ab():
    route = respx.get(SEARCH).mock(return_value=httpx.Response(200, json=[MUENSTER]))
    clock = FakeClock()
    geocoder = make_geocoder(clock, cache_ttl_s=60)
    await geocoder.geocode("Münster")
    clock.advance(61)
    await geocoder.geocode("Münster")
    assert route.call_count == 2


@pytest.mark.asyncio
@respx.mock
async def test_hoechstens_eine_anfrage_pro_sekunde():
    respx.get(SEARCH).mock(return_value=httpx.Response(200, json=[MUENSTER]))
    clock = FakeClock()
    geocoder = make_geocoder(clock)
    await geocoder.geocode("Münster")
    clock.advance(0.3)
    await geocoder.geocode("Bielefeld")  # andere Anfrage, nicht im Cache
    assert clock.sleeps == [pytest.approx(0.7)]


@pytest.mark.asyncio
@respx.mock
async def test_gleichzeitige_gleiche_anfragen_nur_einmal():
    route = respx.get(SEARCH).mock(return_value=httpx.Response(200, json=[MUENSTER]))
    geocoder = make_geocoder(FakeClock())
    first, second = await asyncio.gather(
        geocoder.geocode("Münster"), geocoder.geocode("Münster")
    )
    assert first.place == second.place
    assert route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_wiederholung_bei_503():
    route = respx.get(SEARCH).mock(
        side_effect=[httpx.Response(503), httpx.Response(200, json=[MUENSTER])]
    )
    geocoder = make_geocoder(FakeClock())
    result = await geocoder.geocode("Münster")
    assert result.status == "ok"
    assert route.call_count == 2


TOKIO = hit("Tokio", "Tokio, Japan", (35.5, 35.9, 139.5, 140.0), 0.8, 1543125)


@pytest.mark.asyncio
@respx.mock
async def test_standard_deutschland_mit_weltweitem_rueckfall():
    def nominatim(request):
        # Mit countrycodes=de gibt es Tokio nicht, weltweit schon.
        if request.url.params.get("countrycodes") == "de":
            return httpx.Response(200, json=[])
        return httpx.Response(200, json=[TOKIO])

    route = respx.get(f"{BASE}/search").mock(side_effect=nominatim)
    geocoder = make_geocoder(FakeClock(), countrycodes="de")
    result = await geocoder.geocode("Tokio")
    assert result.status == "ok" and result.place.label == "Tokio, Japan"
    assert route.call_count == 2
    assert route.calls[0].request.url.params["countrycodes"] == "de"
    assert "countrycodes" not in route.calls[1].request.url.params


def _ort(name, label, importance, country, osm_id):
    return Place(
        id=f"R{osm_id}",
        name=name,
        label=label,
        bbox=(osm_id, 0, osm_id + 0.5, 1),
        lon=osm_id + 0.25,
        lat=0.5,
        kind="city",
        importance=importance,
        country_code=country,
    )


def test_deutscher_ort_wird_bei_mehrdeutigkeit_bevorzugt():
    places = [
        _ort("Münster", "Münster, NRW", 0.676, "de", 1),
        _ort("Münster", "Münster, Moselle", 0.583, "fr", 5),
    ]
    assert choose("Münster", places).status == "ambiguous"
    result = choose("Münster", places, preferred_countries=("de",))
    assert result.status == "ok" and result.place.label == "Münster, NRW"


def test_mehrere_deutsche_orte_bleiben_zur_auswahl():
    places = [
        _ort("Neustadt", "Neustadt a. d. Weinstraße", 0.551, "de", 1),
        _ort("Neustadt", "Neustadt, Prag", 0.535, "cz", 5),
        _ort("Neustadt", "Neustadt in Holstein", 0.488, "de", 9),
    ]
    result = choose("Neustadt", places, preferred_countries=("de",))
    assert result.status == "ambiguous"
    assert [c.label for c in result.candidates] == [
        "Neustadt a. d. Weinstraße",
        "Neustadt in Holstein",
    ]


def test_laendercode_kommt_aus_addressdetails():
    raw = {**MUENSTER, "address": {"country_code": "de"}}
    assert parse_nominatim([raw])[0].country_code == "de"

"""Tests für STAC-Tools, LangGraph-Agent und SSE-Endpunkt – ohne Netzwerk und LLM.

Das Sprachmodell ist ein Skript (``ScriptedBackend``), die STAC API ist der
Demo-Katalog aus ``demo/stac_demo.py``, angesprochen über ASGI im Prozess.
"""

import json
from pathlib import Path

import httpx
import pytest
import respx

from demo.stac_demo import app as demo_stac_app
from vitalmap_agent import map_control
from vitalmap_agent.agent import VitalMapAgent, check_answer
from vitalmap_agent.api import create_app
from vitalmap_agent.evaluation.sse import parse_sse_lines
from vitalmap_agent.geocode import Place, choose
from vitalmap_agent.language import detect_language
from vitalmap_agent.resilience import AgentError, ErrorCode
from vitalmap_agent.stac import StacClient, normalize_datetime

PM25_CALL = {
    "id": "call-1",
    "type": "function",
    "function": {
        "name": "search_collections",
        "arguments": json.dumps(
            {"q": "PM2.5", "bbox": [5.8, 50.3, 9.5, 52.5], "datetime": "2020/2023"}
        ),
    },
}


class ScriptedBackend:
    """Liefert vorgegebene Antworten des Sprachmodells, Zug um Zug."""

    def __init__(self, *turns):
        self.turns = list(turns)
        self.seen = []

    async def complete(self, messages, tools, on_token):
        self.seen.append(messages)
        turn = self.turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        if turn.get("content"):
            for word in turn["content"].split(" "):
                on_token(word + " ")
        return {"role": "assistant", **turn}


def demo_stac() -> StacClient:
    transport = httpx.ASGITransport(app=demo_stac_app)
    return StacClient("http://demo", httpx.AsyncClient(transport=transport))


async def collect(agent, message="Frage?", session="s1"):
    return [e async for e in agent.run(session, message, "de", {})]


# -- STAC-Tools --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_collections_mit_bbox_und_zeitraum():
    stac = demo_stac()
    hits, event = await stac.search_collections(
        q="PM2.5", bbox=[5.8, 50.3, 9.5, 52.5], datetime="2020-01-01/2023-12-31"
    )
    assert [h["id"] for h in hits] == ["eea-pm25-annual-mean"]
    assert "bbox=5.8%2C50.3%2C9.5%2C52.5" in event["url"]
    assert event["collections"][0]["id"] == "eea-pm25-annual-mean"


@pytest.mark.parametrize(
    ("eingabe", "erwartet"),
    [
        ("2020", "2020-01-01T00:00:00Z/2020-12-31T23:59:59Z"),
        ("2024-02", "2024-02-01T00:00:00Z/2024-02-29T23:59:59Z"),
        ("2022-06-15", "2022-06-15T00:00:00Z/2022-06-15T23:59:59Z"),
        ("2020-01-01/2023-12-31", "2020-01-01T00:00:00Z/2023-12-31T23:59:59Z"),
        ("2020/2023", "2020-01-01T00:00:00Z/2023-12-31T23:59:59Z"),
        ("2022/..", "2022-01-01T00:00:00Z/.."),
        ("../2021", "../2021-12-31T23:59:59Z"),
        ("2020-01-01T00:00:00Z/..", "2020-01-01T00:00:00Z/.."),
        ("2021-03-01T12:00:00Z", "2021-03-01T12:00:00Z"),
    ],
)
def test_zeitraum_wird_zu_rfc3339_zeitstempeln(eingabe, erwartet):
    assert normalize_datetime(eingabe) == erwartet


def test_zeitraum_mit_mehr_als_zwei_teilen_ist_invalid_request():
    with pytest.raises(AgentError) as info:
        normalize_datetime("2020/2021/2022")
    assert info.value.code == ErrorCode.INVALID_REQUEST


@pytest.mark.asyncio
async def test_stac_anfrage_sendet_vollstaendige_zeitstempel():
    _, event = await demo_stac().search_collections(datetime="2022")
    assert (
        "datetime=2022-01-01T00%3A00%3A00Z%2F2022-12-31T23%3A59%3A59Z" in event["url"]
    )


@pytest.mark.asyncio
async def test_health_filter_wird_als_cql2_json_gesendet():
    stac = demo_stac()
    flt = {"op": "=", "args": [{"property": "health:status"}, "onGoing"]}
    hits, event = await stac.search_collections(filter=flt)
    assert {h["id"] for h in hits} == {
        "rki-covid19-incidence-districts",
        "dwd-hot-days-annual",
    }
    assert "filter-lang=cql2-json" in event["url"]


@pytest.mark.asyncio
async def test_get_collection_liefert_lizenzlink():
    summary, event = await demo_stac().get_collection("eea-pm25-annual-mean")
    assert summary["license"] == "CC-BY-4.0"
    assert any(link["rel"] == "license" for link in summary["links"])
    assert event["url"].endswith("/collections/eea-pm25-annual-mean")


@pytest.mark.asyncio
async def test_ungueltiger_filter_ist_invalid_request():
    with pytest.raises(AgentError) as info:
        await demo_stac().search_collections(filter={"op": "like", "args": []})
    assert info.value.code == ErrorCode.INVALID_REQUEST


# -- Grounding-Prüfung v1 (#4) -------------------------------------------------------

TOOL_RESULT = {
    "role": "tool",
    "tool_call_id": "x",
    "content": json.dumps(
        {
            "collections": [
                {
                    "type": "Collection",
                    "id": "eea-pm25-annual-mean",
                    "title": "PM2.5 annual mean",
                    "license": "CC-BY-4.0",
                }
            ]
        }
    ),
}


def test_grounding_entfernt_erfundene_datensaetze():
    answer = "Siehe [[eea-pm25-annual-mean]] und [[krebsregister-nrw-2019]]."
    checked, report = check_answer(answer, [TOOL_RESULT])
    assert "krebsregister" not in checked and "[nicht im Katalog]" in checked
    assert report == {
        "grounded": False,
        "removed": ["krebsregister-nrw-2019"],
        "citations": ["eea-pm25-annual-mean"],
    }


def test_belegte_markierung_wird_durch_den_titel_ersetzt():
    checked, _ = check_answer("Siehe [[eea-pm25-annual-mean]].", [TOOL_RESULT])
    assert checked == "Siehe PM2.5 annual mean."


def test_fettdruck_aus_markdown_wird_entfernt():
    checked, _ = check_answer("**Hinweis:** nichts gefunden.", [])
    assert checked == "Hinweis: nichts gefunden."


def test_grounding_entfernt_erfundene_links():
    answer = "Download: https://example.org/pm25.zip für [[eea-pm25-annual-mean]]."
    checked, report = check_answer(answer, [TOOL_RESULT])
    assert "example.org" not in checked and "[Link entfernt]" in checked
    assert report["removed"] == ["https://example.org/pm25.zip"]


def test_grounding_ohne_markierungen_bleibt_unveraendert():
    checked, report = check_answer("Keine passenden Datensätze im Katalog.", [])
    assert report["grounded"] and checked.startswith("Keine passenden")


def test_grounding_ignoriert_daten_und_lizenzen():
    answer = "[[eea-pm25-annual-mean]] (CC-BY-4.0) deckt 2020-01-01 bis 2023-12-31 ab."
    _, report = check_answer(answer, [TOOL_RESULT])
    assert report["grounded"]


# -- Agent -----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_agent_sucht_und_belegt_die_antwort():
    backend = ScriptedBackend(
        {"content": None, "tool_calls": [PM25_CALL]},
        {"content": "Gefunden: [[eea-pm25-annual-mean]] und [[erfunden-ab-cd]]."},
    )
    events = await collect(VitalMapAgent(backend, demo_stac()))
    kinds = [e["event"] for e in events]
    assert kinds[0] == "status" and kinds[-1] == "done"
    assert "stac_query" in kinds and "token" in kinds
    done = events[-1]["data"]
    assert done["grounding"]["citations"] == ["eea-pm25-annual-mean"]
    assert done["grounding"]["removed"] == ["erfunden-ab-cd"]


@pytest.mark.asyncio
async def test_tool_ergebnis_geht_ans_modell():
    backend = ScriptedBackend(
        {"content": None, "tool_calls": [PM25_CALL]}, {"content": "ok"}
    )
    await collect(VitalMapAgent(backend, demo_stac()))
    tool_message = backend.seen[1][-1]
    assert tool_message["role"] == "tool" and tool_message["tool_call_id"] == "call-1"
    assert "eea-pm25-annual-mean" in tool_message["content"]


MASERN_CALL = {
    "id": "call-m",
    "type": "function",
    "function": {
        "name": "search_collections",
        "arguments": json.dumps({"q": "Masern", "bbox": [5.8, 50.3, 9.5, 52.5]}),
    },
}


@pytest.mark.asyncio
async def test_leere_stichwortsuche_sucht_ohne_stichwort_erneut():
    backend = ScriptedBackend(
        {"content": None, "tool_calls": [MASERN_CALL]}, {"content": "ok"}
    )
    events = await collect(VitalMapAgent(backend, demo_stac()))
    urls = [e["data"]["url"] for e in events if e["event"] == "stac_query"]
    assert ["q=Masern" in u for u in urls] == [True, False]


@pytest.mark.asyncio
async def test_suche_ohne_stichwort_liefert_treffer_mit_hinweis_ans_modell():
    backend = ScriptedBackend(
        {"content": None, "tool_calls": [MASERN_CALL]}, {"content": "ok"}
    )
    await collect(VitalMapAgent(backend, demo_stac()))
    content = json.loads(backend.seen[1][-1]["content"])
    assert "hinweis" in content and content["count"] > 0


@pytest.mark.asyncio
async def test_folgefrage_kennt_den_verlauf():
    backend = ScriptedBackend({"content": "Erste"}, {"content": "Zweite"})
    agent = VitalMapAgent(backend, demo_stac())
    await collect(agent, "Frage 1", session="gleich")
    await collect(agent, "Frage 2", session="gleich")
    contents = [m.get("content") for m in backend.seen[1]]
    assert "Frage 1" in contents and "Erste" in contents and "Frage 2" in contents


class FakeClock:
    """Uhr für Tests, die sich per ``advance`` vorstellen lässt."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


TAG = 24 * 3600


@pytest.mark.asyncio
async def test_session_kennt_den_verlauf_knapp_vor_ablauf():
    backend = ScriptedBackend({"content": "Erste"}, {"content": "Zweite"})
    clock = FakeClock()
    agent = VitalMapAgent(backend, demo_stac(), clock=clock)
    await collect(agent, "Frage 1", session="s")
    clock.advance(TAG - 1)
    await collect(agent, "Frage 2", session="s")
    assert "Frage 1" in [m.get("content") for m in backend.seen[1]]


@pytest.mark.asyncio
async def test_session_beginnt_nach_24_stunden_ohne_verlauf():
    backend = ScriptedBackend({"content": "Erste"}, {"content": "Zweite"})
    clock = FakeClock()
    agent = VitalMapAgent(backend, demo_stac(), clock=clock)
    await collect(agent, "Frage 1", session="s")
    clock.advance(TAG)
    await collect(agent, "Frage 2", session="s")
    assert "Frage 1" not in [m.get("content") for m in backend.seen[1]]


@pytest.mark.asyncio
async def test_anfrage_einer_session_loescht_verfallene_andere_sessions():
    backend = ScriptedBackend({"content": "Alt"}, {"content": "Neu"})
    clock = FakeClock()
    agent = VitalMapAgent(backend, demo_stac(), clock=clock)
    await collect(agent, "Frage", session="alt")
    clock.advance(TAG)
    await collect(agent, "Frage", session="neu")
    state = await agent.graph.aget_state({"configurable": {"thread_id": "alt"}})
    assert state.values == {}


@pytest.mark.asyncio
async def test_session_ttl_laesst_sich_per_umgebung_setzen(monkeypatch):
    monkeypatch.setenv("AGENT_SESSION_TTL_S", "60")
    agent = VitalMapAgent(ScriptedBackend(), demo_stac())
    assert agent.session_ttl_s == 60


@pytest.mark.asyncio
async def test_kontext_bbox_steht_im_system_prompt():
    backend = ScriptedBackend({"content": "ok"})
    agent = VitalMapAgent(backend, demo_stac())
    context = {"bbox": [7.5, 51.8, 7.8, 52.1], "datetime": None}
    _ = [e async for e in agent.run("s", "Was gibt es hier?", "de", context)]
    assert "[7.5, 51.8, 7.8, 52.1]" in backend.seen[0][0]["content"]


# -- SSE-Endpunkt ----------------------------------------------------------------------


async def post_chat(app, payload):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://agent") as c:
        response = await c.post("/api/agent/chat", json=payload)
    return response, list(parse_sse_lines(response.text.splitlines()))


REQUEST = {
    "session_id": "t",
    "message": "Welche Datensätze zeigen PM2.5 in NRW?",
    "lang": "de",
    "context": {
        "bbox": [-180, -90, 180, 90],
        "zoom": 0,
        "layers": [],
        "datasets": [],
        "selected": [],
        "filters": {},
        "datetime": None,
    },
}


@pytest.mark.asyncio
async def test_endpunkt_streamt_ereignisse_nach_schema(interface_validator):
    backend = ScriptedBackend(
        {"content": None, "tool_calls": [PM25_CALL]},
        {"content": "Gefunden: [[eea-pm25-annual-mean]]"},
    )
    app = create_app(VitalMapAgent(backend, demo_stac()))
    response, events = await post_chat(app, REQUEST)
    assert response.headers["content-type"].startswith("text/event-stream")
    validator = interface_validator("sse-events")
    for kind, data in events:
        validator.validate({"event": kind, "data": data})
    assert events[-1][0] == "done"


@pytest.mark.asyncio
async def test_endpunkt_meldet_fehler_als_ereignis():
    backend = ScriptedBackend(AgentError(ErrorCode.UPSTREAM_UNAVAILABLE, tool="llm"))
    app = create_app(VitalMapAgent(backend, demo_stac()))
    _, events = await post_chat(app, REQUEST)
    kind, data = events[-1]
    assert kind == "error" and data["code"] == "UPSTREAM_UNAVAILABLE"
    assert data["retryable"] is True


@pytest.mark.asyncio
async def test_leere_frage_wird_abgelehnt():
    app = create_app(VitalMapAgent(ScriptedBackend(), demo_stac()))
    response, _ = await post_chat(app, {**REQUEST, "message": ""})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_public_assets_are_served_from_configured_directory(
    tmp_path, monkeypatch
):
    asset = tmp_path / "vectors" / "d6" / "hospitals.geojson"
    asset.parent.mkdir(parents=True)
    asset.write_text('{"type":"FeatureCollection","features":[]}', encoding="utf-8")
    monkeypatch.setenv("ASSET_DATA_DIR", str(tmp_path))
    app = create_app()
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(
        transport=transport, base_url="http://agent.test"
    ) as client:
        response = await client.get("/assets/vectors/d6/hospitals.geojson")

    assert response.status_code == 200
    assert response.json() == {"type": "FeatureCollection", "features": []}


# -- KW 49: Health-Filter und geocode -------------------------------------------------


@pytest.mark.asyncio
async def test_queryables_kommen_aus_der_api():
    result, event = await demo_stac().get_queryables()
    assert result["source"] == "STAC API"
    assert "onGoing" in result["queryables"]["health:status"]["enum"]
    assert event["url"].endswith("/queryables")


@pytest.mark.asyncio
@respx.mock
async def test_queryables_ohne_endpunkt_nutzen_das_pflichtenheft():
    respx.get("http://stac.test/queryables").mock(return_value=httpx.Response(404))
    result, _ = await StacClient("http://stac.test").get_queryables()
    assert result["source"] == "Pflichtenheft 3.3"
    assert "timeSeries" in str(result["queryables"]["health:representation_type"])


@pytest.mark.asyncio
async def test_filter_laufend_aktualisierte_zeitreihen():
    flt = {
        "op": "and",
        "args": [
            {"op": "=", "args": [{"property": "health:status"}, "onGoing"]},
            {
                "op": "a_contains",
                "args": [{"property": "health:representation_type"}, ["timeSeries"]],
            },
        ],
    }
    hits, _ = await demo_stac().search_collections(filter=flt)
    assert [h["id"] for h in hits] == ["rki-covid19-incidence-districts"]


@pytest.mark.asyncio
async def test_filter_feiner_als_1_km():
    flt = {"op": "<", "args": [{"property": "health:spatial_resolution"}, 1000]}
    hits, _ = await demo_stac().search_collections(filter=flt)
    assert [h["id"] for h in hits] == ["worldpop-deu-population"]


class FakeGeocoder:
    def __init__(self, places):
        self.places = places
        self.calls = []

    async def geocode(self, query, *, view_bbox=None):
        self.calls.append((query, view_bbox))
        return choose(query, self.places, view_bbox)


def place(name, label, bbox, importance, osm_id):
    west, south, east, north = bbox
    return Place(
        id=f"R{osm_id}",
        name=name,
        label=label,
        bbox=bbox,
        lon=(west + east) / 2,
        lat=(south + north) / 2,
        kind="town",
        importance=importance,
    )


def geocode_call(name):
    return {
        "id": "geo-1",
        "type": "function",
        "function": {"name": "geocode", "arguments": json.dumps({"place": name})},
    }


@pytest.mark.asyncio
async def test_geocode_liefert_bbox_an_das_modell():
    geocoder = FakeGeocoder(
        [place("Münster", "Münster, NRW", (7.47, 51.84, 7.77, 52.06), 0.7, 1)]
    )
    backend = ScriptedBackend(
        {"content": None, "tool_calls": [geocode_call("Münster")]}, {"content": "ok"}
    )
    events = await collect(VitalMapAgent(backend, demo_stac(), geocoder))
    assert geocoder.calls == [("Münster", None)]
    tool_message = backend.seen[1][-1]
    assert "7.4700" in tool_message["content"] and "52.0600" in tool_message["content"]
    assert "clarify" not in [e["event"] for e in events]


@pytest.mark.asyncio
async def test_mehrdeutiger_ort_fuehrt_zur_rueckfrage(interface_validator):
    geocoder = FakeGeocoder(
        [
            place(
                "Neustadt", "Neustadt an der Weinstraße", (8.0, 49.3, 8.3, 49.4), 0.6, 1
            ),
            place(
                "Neustadt", "Neustadt in Holstein", (10.7, 54.0, 10.9, 54.2), 0.55, 2
            ),
        ]
    )
    backend = ScriptedBackend(
        {"content": None, "tool_calls": [geocode_call("Neustadt")]},
        {"content": "Welches Neustadt meinen Sie?"},
    )
    events = await collect(VitalMapAgent(backend, demo_stac(), geocoder))
    clarify = [e for e in events if e["event"] == "clarify"]
    assert len(clarify) == 1 and len(clarify[0]["data"]["options"]) == 2
    interface_validator("sse-events").validate(clarify[0])
    assert "Mehrdeutig" in backend.seen[1][-1]["content"]


@pytest.mark.asyncio
async def test_suche_wartet_auf_geocode():
    geocoder = FakeGeocoder(
        [place("NRW", "Nordrhein-Westfalen", (5.87, 50.32, 9.46, 52.53), 0.8, 3)]
    )
    backend = ScriptedBackend(
        {"content": None, "tool_calls": [geocode_call("NRW"), {**PM25_CALL}]},
        {"content": "ok"},
    )
    events = await collect(VitalMapAgent(backend, demo_stac(), geocoder))
    assert "stac_query" not in [e["event"] for e in events]
    assert "Warte zuerst" in backend.seen[1][-1]["content"]


@pytest.mark.asyncio
async def test_leere_antwort_nach_vielen_runden_wird_ersetzt():
    endless = [{"content": None, "tool_calls": [PM25_CALL]}] * 7
    backend = ScriptedBackend(*endless, {"content": ""})
    events = await collect(VitalMapAgent(backend, demo_stac()))
    assert events[-1]["data"]["answer"].startswith("Dazu habe ich keine passenden")
    assert (
        backend.seen[-1] is not None
    )  # letzter Aufruf ohne Tools beendet die Schleife


# -- KW 50: show_on_map (#6) -----------------------------------------------------------


def show_call(collection_id):
    return {
        "id": "map-1",
        "type": "function",
        "function": {
            "name": "show_on_map",
            "arguments": json.dumps({"collection_id": collection_id}),
        },
    }


# -- zoom_to (#58) und nur ausgeführte Kartenaktionen (#57) --------------------------

KREFELD = [6.4890, 51.2537, 6.7104, 51.4092]


def zoom_call(bbox):
    return {
        "id": "zoom-1",
        "type": "function",
        "function": {"name": "zoom_to", "arguments": json.dumps({"bbox": bbox})},
    }


async def zoom_events(bbox):
    backend = ScriptedBackend(
        {"content": None, "tool_calls": [zoom_call(bbox)]}, {"content": "ok"}
    )
    events = await collect(VitalMapAgent(backend, demo_stac()))
    return events, backend


@pytest.mark.asyncio
async def test_zoom_to_sendet_kartenaktion_mit_bbox():
    events, _ = await zoom_events(KREFELD)
    actions = [e["data"] for e in events if e["event"] == "map_action"]
    assert actions == [{"action": "zoom_to", "params": {"bbox": KREFELD}}]


@pytest.mark.asyncio
async def test_zoom_to_passt_zum_schema(interface_validator):
    events, _ = await zoom_events(KREFELD)
    action = next(e for e in events if e["event"] == "map_action")
    interface_validator("sse-events").validate(action)


@pytest.mark.asyncio
async def test_zoom_to_meldet_dem_modell_die_ausfuehrung():
    _, backend = await zoom_events(KREFELD)
    assert backend.seen[1][-1]["content"].startswith("Ausgeführt")


@pytest.mark.parametrize(
    "bbox",
    [
        [6.7, 51.2, 6.4, 51.4],  # West größer als Ost
        [6.4, 51.2, 6.7],  # nur drei Werte
        [200, 51.2, 210, 51.4],  # außerhalb der Erde
        ["a", "b", "c", "d"],
    ],
)
@pytest.mark.asyncio
async def test_ungueltige_bbox_erzeugt_keine_kartenaktion(bbox):
    events, _ = await zoom_events(bbox)
    assert "map_action" not in [e["event"] for e in events]


@pytest.mark.asyncio
async def test_ungueltige_bbox_sagt_dem_modell_nicht_ausgefuehrt():
    _, backend = await zoom_events([6.7, 51.2, 6.4, 51.4])
    assert backend.seen[1][-1]["content"].startswith("Nicht ausgeführt")


@pytest.mark.asyncio
async def test_ohne_tool_aufruf_entsteht_keine_kartenaktion():
    backend = ScriptedBackend({"content": "Ich habe die Karte auf Krefeld gezoomt."})
    events = await collect(VitalMapAgent(backend, demo_stac()))
    assert "map_action" not in [e["event"] for e in events]


@pytest.mark.asyncio
async def test_show_on_map_raster_mit_zeitschritten(interface_validator):
    backend = ScriptedBackend(
        {"content": None, "tool_calls": [show_call("eea-pm25-annual-mean")]},
        {"content": "Die Karte zeigt [[eea-pm25-annual-mean]]."},
    )
    events = await collect(VitalMapAgent(backend, demo_stac()))
    actions = [e for e in events if e["event"] == "map_action"]
    assert len(actions) == 1
    interface_validator("sse-events").validate(actions[0])
    spec = actions[0]["data"]["params"]
    assert spec["representation_type"] == "grid"
    assert spec["legend"]["colormap"] == "cividis" and spec["legend"]["unit"] == "ug/m3"
    assert [t[:4] for t in spec["timesteps"]] == ["2020", "2021", "2022", "2023"]
    assert "4 Zeitschritte" in backend.seen[1][-1]["content"]
    assert events[-1]["data"]["grounding"]["citations"] == ["eea-pm25-annual-mean"]


class ItemAssetsStac:
    """Wie der echte Katalog bei RKI: Die Daten-Assets hängen am Item."""

    def __init__(self):
        path = Path(__file__).parent.parent / "demo/collections"
        collection = json.loads(
            (path / "rki-covid19-incidence-districts.json").read_text(encoding="utf-8")
        )
        self.item = {
            "type": "Feature",
            "id": "rki-covid19-latest",
            "collection": collection["id"],
            "geometry": None,
            "properties": {"datetime": "2023-12-31T00:00:00Z"},
            "assets": collection.pop("assets"),
        }
        self.collection = collection

    @staticmethod
    def _event(url):
        return {"method": "GET", "url": url, "body": None, "collections": []}

    async def get_collection_raw(self, collection_id):
        return self.collection, self._event(f"http://demo/collections/{collection_id}")

    async def get_items(self, collection_id, limit=100):
        url = f"http://demo/collections/{collection_id}/items"
        return [self.item], self._event(url)


async def show_with_item_assets():
    backend = ScriptedBackend(
        {
            "content": None,
            "tool_calls": [show_call("rki-covid19-incidence-districts")],
        },
        {"content": "ok"},
    )
    stac = ItemAssetsStac()
    events = await collect(VitalMapAgent(backend, stac))
    return [e["data"] for e in events if e["event"] == "map_action"], stac


@pytest.mark.asyncio
async def test_show_on_map_findet_daten_die_nur_am_item_haengen():
    actions, _ = await show_with_item_assets()
    assert [a["params"]["representation_type"] for a in actions] == ["timeSeries"]


@pytest.mark.asyncio
async def test_show_on_map_nutzt_die_datei_aus_dem_item():
    actions, stac = await show_with_item_assets()
    assert actions[0]["params"]["source"]["url"] == stac.item["assets"]["data"]["href"]


@pytest.mark.asyncio
async def test_show_on_map_raster_ohne_items_erzeugt_keine_karte():
    backend = ScriptedBackend(
        {"content": None, "tool_calls": [show_call("worldpop-deu-population")]},
        {"content": "Dafür gibt es noch keine Kartendaten."},
    )
    events = await collect(VitalMapAgent(backend, demo_stac()))
    assert "map_action" not in [e["event"] for e in events]


@pytest.mark.asyncio
async def test_show_on_map_raster_ohne_items_sagt_dem_modell_den_grund():
    backend = ScriptedBackend(
        {"content": None, "tool_calls": [show_call("worldpop-deu-population")]},
        {"content": "Dafür gibt es noch keine Kartendaten."},
    )
    await collect(VitalMapAgent(backend, demo_stac()))
    assert "noch keine Rasterdaten" in backend.seen[1][-1]["content"]


@pytest.mark.asyncio
async def test_show_on_map_unbekannte_id_erzeugt_keine_karte():
    backend = ScriptedBackend(
        {"content": None, "tool_calls": [show_call("erfunden-ab-cd")]},
        {"content": "Den Datensatz gibt es nicht."},
    )
    events = await collect(VitalMapAgent(backend, demo_stac()))
    assert "map_action" not in [e["event"] for e in events]
    assert "gibt es nicht im Katalog" in backend.seen[1][-1]["content"]


# -- remove_layer und set_time (#7, US-BON-05) ---------------------------------------


def map_call(name, **args):
    return {
        "id": f"{name}-1",
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }


async def map_control_run(call, layers=(), datasets=()):
    backend = ScriptedBackend(
        {"content": None, "tool_calls": [call]}, {"content": "ok"}
    )
    context = {"layers": list(layers), "datasets": list(datasets)}
    agent = VitalMapAgent(backend, demo_stac())
    events = [e async for e in agent.run("s1", "Frage?", "de", context)]
    actions = [e for e in events if e["event"] == "map_action"]
    result = json.loads(backend.seen[1][-1]["content"])["result"]
    return actions, result, backend


@pytest.mark.asyncio
async def test_remove_layer_entfernt_sichtbare_ebene(interface_validator):
    actions, content, _ = await map_control_run(
        map_call("remove_layer", layer_id="preset-inkar-gp"),
        layers=["preset-inkar-gp", "eea-pm25-annual-mean"],
    )
    assert [a["data"] for a in actions] == [
        {"action": "remove_layer", "params": {"layer_id": "preset-inkar-gp"}}
    ]
    interface_validator("sse-events").validate(actions[0])
    assert content.startswith("Ausgeführt")


@pytest.mark.asyncio
async def test_remove_layer_unbekannte_ebene_erzeugt_kein_ereignis():
    actions, content, _ = await map_control_run(
        map_call("remove_layer", layer_id="osm-hospitals-nrw"),
        layers=["preset-inkar-gp"],
    )
    assert actions == []
    assert content.startswith("Nicht ausgeführt") and "preset-inkar-gp" in content


@pytest.mark.asyncio
async def test_remove_layer_ohne_sichtbare_ebenen():
    actions, content, _ = await map_control_run(
        map_call("remove_layer", layer_id="eea-pm25-annual-mean")
    )
    assert actions == [] and content.startswith("Nicht ausgeführt")


@pytest.mark.asyncio
async def test_sichtbare_ebenen_stehen_im_kontext_fuer_das_modell():
    _, _, backend = await map_control_run(
        map_call("remove_layer", layer_id="x"), layers=["preset-inkar-gp"]
    )
    assert (
        "Sichtbare Ebenen (layer_id): preset-inkar-gp" in backend.seen[0][0]["content"]
    )


@pytest.mark.asyncio
async def test_set_time_raster_nutzt_den_exakten_zeitschluessel(interface_validator):
    actions, content, _ = await map_control_run(
        map_call("set_time", datetime="2021"), datasets=["eea-pm25-annual-mean"]
    )
    assert len(actions) == 1
    interface_validator("sse-events").validate(actions[0])
    key = actions[0]["data"]["params"]["datetime"]
    # Derselbe Schlüssel wie in source.time_urls von show_on_map.
    assert key.startswith("2021-") and "T" in key
    assert content.startswith("Ausgeführt")


@pytest.mark.asyncio
async def test_set_time_raster_ausserhalb_der_zeitschritte():
    actions, content, _ = await map_control_run(
        map_call("set_time", datetime="2019"), datasets=["eea-pm25-annual-mean"]
    )
    assert actions == []
    assert content.startswith("Nicht ausgeführt") and "2020 bis 2023" in content


@pytest.mark.asyncio
async def test_set_time_zeitreihe_schickt_den_zeitpunkt_wie_angegeben():
    actions, _, _ = await map_control_run(
        map_call("set_time", datetime="2021-03"),
        datasets=["rki-covid19-incidence-districts"],
    )
    assert [a["data"]["params"] for a in actions] == [{"datetime": "2021-03"}]


@pytest.mark.asyncio
async def test_set_time_zeitreihe_vor_beginn_der_daten():
    actions, content, _ = await map_control_run(
        map_call("set_time", datetime="2019"),
        datasets=["rki-covid19-incidence-districts"],
    )
    assert actions == [] and "außerhalb" in content


@pytest.mark.parametrize(
    ("value", "datasets"),
    [
        ("letztes Jahr", ["eea-pm25-annual-mean"]),  # kein Zeitpunkt
        ("2021", []),  # keine sichtbare Ebene
        ("2021", ["inkar-gp-density-districts"]),  # ohne Zeitdimension
    ],
)
@pytest.mark.asyncio
async def test_set_time_ohne_passende_ebene_erzeugt_kein_ereignis(value, datasets):
    actions, content, _ = await map_control_run(
        map_call("set_time", datetime=value), datasets=datasets
    )
    assert actions == [] and content.startswith("Nicht ausgeführt")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2021", "2021"),
        ("2022-03", "2022-03"),
        ("2022-03-01", "2022-03-01"),
        ("2022-03-01T00:00:00Z", "2022-03-01"),
        ("2021-01-01/2021-12-31", "2021-01-01"),
        ("März", None),
        (None, None),
    ],
)
def test_zeitpunkt_wird_normalisiert(value, expected):
    assert map_control.normalize_time(value) == expected


@pytest.mark.asyncio
async def test_kartenaktion_belegt_den_datensatz_fuer_das_grounding():
    backend = ScriptedBackend(
        {"content": None, "tool_calls": [map_call("set_time", datetime="2021")]},
        {"content": "Die Karte zeigt [[eea-pm25-annual-mean]] jetzt für 2021."},
    )
    context = {"layers": ["eea-pm25-annual-mean"], "datasets": ["eea-pm25-annual-mean"]}
    agent = VitalMapAgent(backend, demo_stac())
    events = [e async for e in agent.run("s1", "Zeig 2021.", "de", context)]
    done = events[-1]["data"]
    assert done["grounding"]["removed"] == []
    assert done["grounding"]["citations"] == ["eea-pm25-annual-mean"]
    assert "nicht im Katalog" not in done["answer"]


# -- Sprache der Frage (#59) ---------------------------------------------------------


@pytest.mark.asyncio
async def test_englische_frage_bekommt_englische_antwort_bei_deutscher_oberflaeche():
    backend = ScriptedBackend({"content": "No matching datasets."})
    agent = VitalMapAgent(backend, demo_stac())
    events = [
        e async for e in agent.run("s1", "Is there any data on heat stress?", "de", {})
    ]
    assert events[0]["data"]["message"] == "Understanding the question …"
    system = backend.seen[0][0]["content"]
    assert "Write your whole answer in English" in system


@pytest.mark.asyncio
async def test_deutsche_frage_bleibt_deutsch_auch_bei_englischer_oberflaeche():
    backend = ScriptedBackend({"content": "Keine passenden Datensätze."})
    agent = VitalMapAgent(backend, demo_stac())
    events = [
        e async for e in agent.run("s1", "Welche Daten gibt es zu Hitze?", "en", {})
    ]
    assert events[0]["data"]["message"] == "Frage wird verstanden …"
    assert "in English" not in backend.seen[0][0]["content"]


@pytest.mark.asyncio
async def test_unklare_sprache_nimmt_die_sprache_der_oberflaeche():
    backend = ScriptedBackend({"content": "PM2.5"})
    agent = VitalMapAgent(backend, demo_stac())
    events = [e async for e in agent.run("s1", "PM2.5 NRW 2022?", "en", {})]
    assert events[0]["data"]["message"] == "Understanding the question …"


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("Where are the hospitals in Bielefeld?", "en"),
        ("Which PM2.5 data is available for 2021?", "en"),
        ("Show me only time series that are still being updated.", "en"),
        ("Wo liegen Krankenhäuser in Münster?", "de"),
        ("Welche Datensätze gibt es für den Kreis Steinfurt?", "de"),
        ("Zeig mir nur laufend aktualisierte Zeitreihen.", "de"),
        ("PM2.5 NRW 2022?", None),
    ],
)
def test_spracherkennung_der_frage(text, lang):
    assert detect_language(text) == lang

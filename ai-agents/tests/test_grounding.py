"""Tests für vitalmap_agent.grounding (US-AGT-04).

Die Tool-Ergebnisse sind gekürzte STAC-Antworten mit Beispiel-URLs.
"""

import json

import pytest

from vitalmap_agent.grounding import (
    Evidence,
    ground_answer,
    grounding_node,
    normalize_url,
)

# Gekürzte Antwort einer Collection Search, wie sie search_collections liefert.
SEARCH_RESULT = {
    "collections": [
        {
            "type": "Collection",
            "id": "eea-pm25-annual-mean",
            "title": "PM2.5 annual mean concentration (interpolated), Europe",
            "license": "CC-BY-4.0",
            "links": [
                {
                    "rel": "license",
                    "href": "https://creativecommons.org/licenses/by/4.0/",
                    "title": "CC BY 4.0",
                },
                {"rel": "via", "href": "https://data.example.org/eea/pm25"},
            ],
        },
        {
            "type": "Collection",
            "id": "inkar-gp-density-districts",
            "title": "General practitioners per 100,000 inhabitants (INKAR)",
            "license": "dl-de/by-2-0",
        },
    ],
    "links": [{"rel": "self", "href": "http://stac-api:8080/stac/collections?q=pm2.5"}],
}


def _evidence() -> Evidence:
    evidence = Evidence()
    evidence.add_tool_output(SEARCH_RESULT)
    return evidence


# -- Belege sammeln -----------------------------------------------------------


def test_belege_aus_collection_search():
    evidence = _evidence()
    assert evidence.collections["eea-pm25-annual-mean"].startswith("PM2.5")
    assert evidence.has_url("https://creativecommons.org/licenses/by/4.0")
    assert evidence.has_url("HTTPS://data.example.org/eea/pm25/")  # normalisiert
    assert evidence.knows_token("dl-de/by-2-0")


def test_belege_aus_json_string_und_items():
    evidence = Evidence()
    item = {
        "type": "Feature",
        "id": "eea-pm25-2022",
        "collection": "eea-pm25-annual-mean",
        "assets": {"data": {"href": "https://data.example.org/pm25_2022.tif"}},
    }
    evidence.add_tool_output(json.dumps({"features": [item]}))
    assert "eea-pm25-2022" in evidence.item_ids
    assert "eea-pm25-annual-mean" in evidence.collections
    assert evidence.has_url("https://data.example.org/pm25_2022.tif")


def test_url_normalisierung():
    assert normalize_url("https://Example.ORG/Pfad/.") == "https://example.org/Pfad"
    assert normalize_url("https://example.org/a?b=1),") == "https://example.org/a?b=1"


# -- Marker -------------------------------------------------------------------


def test_belegter_marker_wird_durch_katalogtitel_ersetzt():
    result = ground_answer("Passend ist [[eea-pm25-annual-mean]].", _evidence())
    assert result.grounded
    assert "PM2.5 annual mean concentration" in result.text
    assert result.citations == [
        {
            "id": "eea-pm25-annual-mean",
            "title": "PM2.5 annual mean concentration (interpolated), Europe",
        }
    ]


def test_erfundener_marker_wird_entfernt_und_markiert():
    result = ground_answer("Siehe [[krebsregister-nrw-2019]].", _evidence())
    assert not result.grounded
    assert "krebsregister" not in result.text
    assert "[nicht im Katalog]" in result.text
    assert "Hinweis:" in result.text  # Antwort ist markiert
    assert result.removed[0].kind == "marker"
    assert result.citations == []


# -- URLs ---------------------------------------------------------------------


def test_belegte_url_bleibt_erfundene_wird_entfernt():
    text = (
        "Lizenz: https://creativecommons.org/licenses/by/4.0/. "
        "Download: https://example.com/erfunden.csv."
    )
    result = ground_answer(text, _evidence())
    assert "https://creativecommons.org/licenses/by/4.0/." in result.text
    assert "erfunden.csv" not in result.text
    assert "[Link entfernt]." in result.text  # Satzpunkt bleibt erhalten
    assert [r.kind for r in result.removed] == ["url"]


def test_markdown_link_behaelt_text():
    text = "[Originalquelle](https://data.example.org/eea/pm25) und [Bericht](https://fake.example/x)"
    result = ground_answer(text, _evidence(), append_note=False)
    assert "[Originalquelle](https://data.example.org/eea/pm25)" in result.text
    assert "Bericht [Link entfernt]" in result.text
    assert "Hinweis" not in result.text


# -- ID-artige Wörter -----------------------------------------------------------


def test_erfundene_id_wird_entfernt():
    result = ground_answer("Nutze osm-pharmacies-nrw dafür.", _evidence())
    assert "osm-pharmacies-nrw" not in result.text
    assert result.removed[0].kind == "id"


def test_belegte_id_in_backticks_wird_zitiert():
    result = ground_answer("Collection `inkar-gp-density-districts`.", _evidence())
    assert result.grounded
    assert result.citations[0]["id"] == "inkar-gp-density-districts"


def test_keine_fehlalarme_bei_datum_und_normalem_text():
    text = (
        "Zeitraum 2020-01-01 bis 2023-12-31, Lizenz dl-de/by-2-0, "
        "Covid-19-Daten sind `kebab` und Nord-Rhein-Westfalen."
    )
    result = ground_answer(text, _evidence())
    assert result.grounded, result.removed


def test_englische_platzhalter():
    result = ground_answer("See [[made-up-dataset]].", _evidence(), lang="en")
    assert "[not in catalogue]" in result.text
    assert "Note:" in result.text


# -- LangGraph-Knoten ------------------------------------------------------------


def test_knoten_mit_dict_nachrichten():
    state = {
        "lang": "de",
        "messages": [
            {"role": "human", "content": "PM2.5 in NRW?", "id": "1"},
            {
                "role": "assistant",
                "content": "",
                "id": "2",
                "tool_calls": [{"name": "search_collections"}],
            },
            {"role": "tool", "content": json.dumps(SEARCH_RESULT), "id": "3"},
            {
                "role": "assistant",
                "content": "Gefunden: [[eea-pm25-annual-mean]] und [[erfunden-x-y]].",
                "id": "4",
            },
        ],
    }
    update = grounding_node(state)
    new_message = update["messages"][0]
    assert new_message["id"] == "4"  # gleiche ID -> ersetzt die alte Nachricht
    assert "PM2.5 annual mean" in new_message["content"]
    assert update["grounding"]["grounded"] is False
    assert update["grounding"]["removed"] == [
        {"kind": "marker", "value": "erfunden-x-y"}
    ]


def test_knoten_ohne_aenderung_liefert_nur_bericht():
    state = {
        "messages": [
            {"role": "tool", "content": json.dumps(SEARCH_RESULT)},
            {
                "role": "assistant",
                "content": "Keine passenden Datensätze im Katalog.",
                "id": "9",
            },
        ]
    }
    update = grounding_node(state)
    assert "messages" not in update
    assert update["grounding"]["grounded"] is True


def test_knoten_mit_langchain_nachrichten():
    messages = pytest.importorskip("langchain_core.messages")
    tool_result = messages.ToolMessage(
        content="2 Treffer",  # Kurzfassung für das Modell
        artifact=SEARCH_RESULT,  # vollständiges Ergebnis
        tool_call_id="call-1",
    )
    answer = messages.AIMessage(content="Siehe [[eea-pm25-annual-mean]].", id="ai-1")
    update = grounding_node(
        {"messages": [messages.HumanMessage("Hi"), tool_result, answer]}
    )
    new_message = update["messages"][0]
    assert isinstance(new_message, messages.AIMessage)
    assert new_message.id == "ai-1"
    assert "PM2.5 annual mean" in new_message.content


def test_knoten_ohne_antwort_tut_nichts():
    assert grounding_node({"messages": [{"role": "human", "content": "Hallo"}]}) == {}

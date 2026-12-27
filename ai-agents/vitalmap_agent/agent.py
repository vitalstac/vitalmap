"""Der VitalMap-Agent als LangGraph-Graph (US-AGT-01, US-AGT-04, US-AGT-05).

Ablauf einer Frage::

    START -> model --(Tool-Aufruf)--> tools --> model --> ... --> END

* ``model`` ruft das Sprachmodell (uniGPT, OpenAI-kompatibel) mit den Tools
  ``search_collections`` und ``get_collection`` auf und streamt den Text.
* ``tools`` führt die Tool-Aufrufe gegen die STAC API aus.
* Der Verlauf je Session bleibt im Checkpointer (thread_id = Session-ID), so
  beziehen sich Folgefragen auf die vorige Suche. Nach 24 Stunden ohne Anfrage
  wird eine Session vergessen (Pflichtenheft 5.2, ``AGENT_SESSION_TTL_S``).

Die Ereignisse für die Web-App (``status``, ``stac_query``, ``token``, ``done``)
entstehen in den Knoten und werden über den Stream-Writer von LangGraph
weitergereicht. Format: ``schemas/interfaces/sse-events.schema.json``.

Grounding (Stufe 1): Das Modell darf Datensätze nur als ``[[collection-id]]``
nennen. Nach der Antwort prüfen wir jede Markierung gegen die Tool-Ergebnisse
desselben Gesprächs und entfernen alles, was nicht aus dem Katalog stammt. Die
vollständige Grounding-Prüfung (Titel, URLs) folgt in #4.
"""

from __future__ import annotations

import json
import logging
import operator
import os
import time
from collections.abc import AsyncIterator, Callable
from typing import Annotated, Any, Protocol, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from vitalmap_agent import map_control
from vitalmap_agent.geocode import Geocoder, get_geocoder
from vitalmap_agent.grounding import Evidence
from vitalmap_agent.grounding import ground_answer as ground_text
from vitalmap_agent.language import detect_language
from vitalmap_agent.layers import (
    NotDisplayableError,
    add_layer_event,
    derive_layer_spec,
    describe_for_model,
    find_asset,
    needs_items,
)
from vitalmap_agent.llm import LLMSettings
from vitalmap_agent.resilience import AgentError, ErrorCode
from vitalmap_agent.stac import StacClient

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 4
SESSION_TTL_S = 24 * 3600  # Pflichtenheft 5.2: Sessions verfallen nach 24 h
NO_ANSWER = {
    "de": "Dazu habe ich keine passenden Datensätze im Katalog gefunden.",
    "en": "I found no matching datasets in the catalogue.",
}
WORLD_BBOX = [-180.0, -90.0, 180.0, 90.0]
# Der Prompt ist deutsch; ohne diesen Hinweis antwortet das Modell auch auf
# englische Fragen deutsch (#59).
LANGUAGE_NOTE = {
    "en": (
        "\n\nThe question is in English. Write your whole answer in English. "
        "For rule 4 use “I found no matching datasets in the catalogue.” and "
        "“Instead, the catalogue has:”."
    ),
}
NO_RASTER_DATA = (
    "Nicht angezeigt: Zu diesem Datensatz liegen im Katalog noch keine "
    "Rasterdaten (Items) vor, daher kann er noch nicht auf der Karte erscheinen. "
    "Sage das so und behaupte nicht, er sei angezeigt."
)
NO_KEYWORD_HITS = {
    "de": (
        "Das Stichwort q ergab keine Treffer. Unten stehen alle Datensätze, die "
        "zu Gebiet, Zeitraum und Filter passen. Nenne nur die, die inhaltlich "
        "wirklich zur Frage passen; passt keiner, sage das."
    ),
    "en": (
        "The keyword q found nothing. Below are all datasets matching area, time "
        "and filter. Name only those that really fit the question; if none fits, "
        "say so."
    ),
}

SYSTEM_PROMPT = """\
Du bist der Suchassistent von VitalMap, einem Katalog für Gesundheitsdaten \
(STAC). Du hilfst medizinischen Fachleuten ohne GIS-Kenntnisse, passende \
Datensätze zu finden.

Regeln:
1. Suche Datensätze immer mit dem Tool search_collections. Für Details zu \
einem Datensatz nutze get_collection.
2. Nenne nur Datensätze, die in einem Tool-Ergebnis dieses Gesprächs \
vorkommen. Erfinde niemals Datensätze, Titel, Links, Zahlen oder Zeiträume.
3. Nenne jeden Datensatz mit seiner ID in doppelten eckigen Klammern, z. B. \
[[eea-pm25-annual-mean]], gefolgt von einer kurzen Beschreibung in eigenen \
Worten. Die Markierung wird automatisch durch den Titel aus dem Katalog \
ersetzt; wiederhole den Titel daher nicht. Schreibe keine Links (URLs) selbst; \
die Web-App zeigt die Links aus dem Katalog an.
4. Findest du nichts Passendes, antworte mit „Dazu gibt es keine passenden \
Datensätze im Katalog.“ Nenne danach unter „Stattdessen im Katalog:“ bis zu \
drei Datensätze aus den Tool-Ergebnissen dieses Gesprächs, die der Frage am \
nächsten kommen (verwandtes Thema, gleiches Gebiet oder gleicher Zeitraum), \
jeweils als [[id]] mit einem Satz, was er stattdessen zeigt. Passt keiner \
auch nur entfernt, lass diesen Teil weg. Rate nicht.
5. Nennt die Frage einen Ort, löse ihn zuerst allein mit geocode auf (übergib \
nur den Ortsnamen) und suche erst danach mit der gelieferten BBox. Sage, welches \
Gebiet du gesucht hast. Meldet geocode „Mehrdeutig“, frage nach, welcher Ort \
gemeint ist, und suche noch nicht.
6. Nennt die Frage einen Zeitraum, setze datetime als Intervall, z. B. \
2020-01-01/2023-12-31.
7. Der Suchbegriff q ist ein kurzes Stichwort (z. B. PM2.5, Hausärzte, \
Hitze). Findet q nichts, sucht das Tool selbst noch einmal ohne Stichwort und \
sagt das im Feld hinweis; prüfe dann die Treffer anhand von Titel und \
Beschreibung. Bleibt auch das leer, lass höchstens einmal bbox und datetime \
weg; danach antworte.
8. Einschränkungen zu Status, Aktualisierung, Repräsentationstyp, Auflösung, \
Maßstab oder Format setzt du als CQL2-JSON-filter auf die health:-Felder. \
Zulässige Felder und Werte liefert get_queryables; rufe es vor dem ersten \
Filter auf. Beispiele: „laufend aktualisiert“ → \
{"op":"=","args":[{"property":"health:status"},"onGoing"]}; „Zeitreihen“ → \
{"op":"a_contains","args":[{"property":"health:representation_type"},\
["timeSeries"]]}; „feiner als 1 km“ → \
{"op":"<","args":[{"property":"health:spatial_resolution"},1000]}; mehrere \
Bedingungen mit {"op":"and","args":[…]}.
9. Rufe show_on_map nur auf, wenn die Person ausdrücklich eine Karte will \
(„zeig … auf der Karte“, „auf der Karte anzeigen“, „visualisieren“). Fragen \
wie „Welche Datensätze zeigen PM2.5?“ sind Suchfragen, keine Kartenwünsche. \
Nutze dann die ID aus einem Suchergebnis und bestätige kurz, was angezeigt \
wird. Meldet show_on_map „Nicht angezeigt“, sage das und nenne den Datensatz \
trotzdem als Suchergebnis. Biete die Karte nicht von dir aus an.
10. Will die Person die Karte auf einen Ort ausrichten („zeig mir Krefeld“, \
„zoom auf Münster“) oder etwas „in <Ort>“ auf der Karte sehen, löse den Ort mit \
geocode auf und rufe danach zoom_to mit dessen BBox auf; geht es um einen \
Datensatz, rufe zusätzlich show_on_map auf.
11. Bestätige eine Kartenaktion nur, wenn ein Tool sie in diesem Gespräch \
ausgeführt hat (zoom_to, remove_layer oder set_time melden „Ausgeführt“, \
show_on_map eine angezeigte Ebene). Meldet ein Tool „Nicht ausgeführt“, sage \
das. Filter auf der Karte setzen und Details öffnen kannst du noch nicht: Sage \
das ehrlich, statt es zu behaupten.
12. Will die Person eine Ebene entfernen oder ausblenden, rufe remove_layer \
mit der layer_id aus „Sichtbare Ebenen“ im Anwendungskontext auf. Ist die \
gemeinte Ebene nicht sichtbar, rufe das Tool nicht auf und sage das. Will sie \
ein anderes Jahr oder Datum sehen („zeig 2021“, „wechsel auf März 2022“), \
rufe set_time mit Jahr (2021), Monat (2022-03) oder Tag (2022-03-01) auf. \
Nenne Ebenen in der Antwort über ihren Datensatz als [[id]], nie über die \
layer_id.
13. Antworte knapp, sachlich und in der Sprache der Frage."""

TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_collections",
            "description": (
                "Durchsucht den VitalMap-Katalog nach Datensätzen (STAC Collection "
                "Search). Liefert ID, Titel, Beschreibung, Ausdehnung und "
                "Health-Felder der Treffer."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "q": {"type": "string", "description": "Stichwort, z. B. PM2.5"},
                    "bbox": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 4,
                        "maxItems": 4,
                        "description": "[West, Süd, Ost, Nord] in WGS84",
                    },
                    "datetime": {
                        "type": "string",
                        "description": "Zeitraum, z. B. 2020-01-01/2023-12-31",
                    },
                    "filter": {
                        "type": "object",
                        "description": (
                            "Optionaler CQL2-JSON-Filter auf Health-Felder, z. B. "
                            '{"op":"=","args":[{"property":"health:status"},'
                            '"onGoing"]}'
                        ),
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "geocode",
            "description": (
                "Löst einen Ortsnamen in eine BBox auf, z. B. 'Münster' oder "
                "'Kreis Steinfurt'. Übergib NUR den Ortsnamen, nie die ganze "
                "Frage. Bei mehrdeutigen Namen kommt eine Auswahl zurück."
            ),
            "parameters": {
                "type": "object",
                "properties": {"place": {"type": "string"}},
                "required": ["place"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_queryables",
            "description": (
                "Filterbare Health-Felder des Katalogs mit Typ und zulässigen "
                "Werten, für den Parameter filter von search_collections."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "show_on_map",
            "description": (
                "Zeigt einen Datensatz aus dem Katalog passend auf der Karte an "
                "(Raster, Vektor oder Zeitreihe) und erzeugt die Legende. Übergib "
                "die ID aus einem Suchergebnis."
            ),
            "parameters": {
                "type": "object",
                "properties": {"collection_id": {"type": "string"}},
                "required": ["collection_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "zoom_to",
            "description": (
                "Richtet die Karte auf ein Gebiet aus. Übergib eine BBox "
                "[West, Süd, Ost, Nord] aus einem geocode-Ergebnis oder aus der "
                "Ausdehnung eines Datensatzes."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "bbox": {
                        "type": "array",
                        "items": {"type": "number"},
                        "minItems": 4,
                        "maxItems": 4,
                    }
                },
                "required": ["bbox"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remove_layer",
            "description": (
                "Entfernt eine sichtbare Ebene von der Karte. Übergib die layer_id "
                "aus „Sichtbare Ebenen“ im Anwendungskontext."
            ),
            "parameters": {
                "type": "object",
                "properties": {"layer_id": {"type": "string"}},
                "required": ["layer_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_time",
            "description": (
                "Stellt die sichtbaren Ebenen mit Zeitdimension (z. B. heiße Tage, "
                "COVID-19) auf einen Zeitpunkt um: Jahr (2021), Monat (2022-03) "
                "oder Tag (2022-03-01)."
            ),
            "parameters": {
                "type": "object",
                "properties": {"datetime": {"type": "string"}},
                "required": ["datetime"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_collection",
            "description": "Alle Metadaten eines Datensatzes anhand seiner ID.",
            "parameters": {
                "type": "object",
                "properties": {"collection_id": {"type": "string"}},
                "required": ["collection_id"],
            },
        },
    },
]

STATUS = {
    "de": {
        "start": "Frage wird verstanden …",
        "search_collections": "Durchsuche den Katalog …",
        "get_collection": "Lese die Metadaten …",
        "geocode": "Suche den Ort …",
        "show_on_map": "Bereite die Karte vor …",
        "zoom_to": "Richte die Karte aus …",
        "remove_layer": "Entferne die Ebene …",
        "set_time": "Wechsle den Zeitpunkt …",
        "get_queryables": "Lese die Filtermöglichkeiten …",
        "answer": "Werte die Treffer aus …",
    },
    "en": {
        "start": "Understanding the question …",
        "search_collections": "Searching the catalogue …",
        "get_collection": "Reading the metadata …",
        "geocode": "Looking up the place …",
        "show_on_map": "Preparing the map …",
        "zoom_to": "Moving the map …",
        "remove_layer": "Removing the layer …",
        "set_time": "Changing the time …",
        "get_queryables": "Reading the filter options …",
        "answer": "Reviewing the results …",
    },
}


# ---------------------------------------------------------------------------
# Sprachmodell
# ---------------------------------------------------------------------------


class ChatBackend(Protocol):
    """Schnittstelle zum Sprachmodell; in Tests durch ein Skript ersetzbar."""

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        on_token: Callable[[str], None],
    ) -> dict[str, Any]: ...


class OpenAIBackend:
    """Chat Completions mit Streaming gegen uniGPT oder Ollama."""

    def __init__(self, settings: LLMSettings) -> None:
        from openai import AsyncOpenAI

        settings.require_key()
        self.settings = settings
        self.client = AsyncOpenAI(
            base_url=settings.base_url,
            api_key=settings.api_key if settings.has_key else "ollama",
            timeout=settings.timeout_s,
            max_retries=0,
        )

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        on_token: Callable[[str], None],
    ) -> dict[str, Any]:
        for attempt in (1, 2):
            emitted = False
            try:
                content: list[str] = []
                calls: dict[int, dict[str, Any]] = {}
                options: dict[str, Any] = {"tools": tools} if tools else {}
                stream = await self.client.chat.completions.create(
                    model=self.settings.model,
                    messages=messages,
                    temperature=0.2,
                    stream=True,
                    **options,
                )
                async for chunk in stream:
                    if not chunk.choices:
                        continue
                    delta = chunk.choices[0].delta
                    if delta.content:
                        emitted = True
                        content.append(delta.content)
                        on_token(delta.content)
                    for tc in delta.tool_calls or []:
                        call = calls.setdefault(
                            tc.index,
                            {
                                "id": "",
                                "type": "function",
                                "function": {"name": "", "arguments": ""},
                            },
                        )
                        if tc.id:
                            call["id"] = tc.id
                        if tc.function and tc.function.name:
                            call["function"]["name"] += tc.function.name
                        if tc.function and tc.function.arguments:
                            call["function"]["arguments"] += tc.function.arguments
                message: dict[str, Any] = {
                    "role": "assistant",
                    "content": "".join(content) or None,
                }
                if calls:
                    message["tool_calls"] = [calls[i] for i in sorted(calls)]
                return message
            except Exception as exc:
                error = _llm_error(exc)
                # Eine Wiederholung, aber nur solange noch kein Text gestreamt wurde.
                if (
                    attempt == 1
                    and not emitted
                    and error.code is not (ErrorCode.INVALID_REQUEST)
                ):
                    logger.info("LLM-Aufruf fehlgeschlagen (%s), Wiederholung", error)
                    continue
                raise error from exc
        raise AgentError(ErrorCode.TOOL_FAILED, "unerreichbar", tool="llm")


def _llm_error(exc: Exception) -> AgentError:
    """Übersetzt Fehler des OpenAI-Clients in einen AgentError."""
    if isinstance(exc, AgentError):
        return exc
    status = getattr(exc, "status_code", None)
    if isinstance(status, int) and 400 <= status < 500 and status != 429:
        return AgentError(ErrorCode.INVALID_REQUEST, f"LLM HTTP {status}", tool="llm")
    return AgentError(ErrorCode.UPSTREAM_UNAVAILABLE, type(exc).__name__, tool="llm")


# ---------------------------------------------------------------------------
# Grounding-Prüfung v1 (US-AGT-04, #4)
# ---------------------------------------------------------------------------


def check_answer(
    answer: str, messages: list[dict[str, Any]], lang: str = "de"
) -> tuple[str, dict[str, Any]]:
    """Prüft die Antwort gegen alle Tool-Ergebnisse des Gesprächs.

    Collection-IDs (als ``[[id]]``, in Backticks oder frei), Item-IDs und URLs
    müssen aus einem Tool-Ergebnis stammen; alles andere wird entfernt und die
    Antwort markiert. Liefert den Text und den Bericht für ``done.grounding``
    (Format aus ``sse-events.schema.json``).
    """
    evidence = Evidence.from_messages(messages)
    # Belegte Marker [[id]] werden durch den Titel aus dem Katalog ersetzt, damit
    # die Web-App lesbaren Text zeigt; die IDs stehen in ``citations``.
    result = ground_text(answer, evidence, lang=lang, keep_markers=False)
    report = {
        "grounded": result.grounded,
        "removed": [removal.value for removal in result.removed],
        "citations": [citation["id"] for citation in result.citations],
    }
    # Die Web-App zeigt reinen Text; Fettdruck aus Markdown käme sonst als „**“.
    return result.text.replace("**", ""), report


# ---------------------------------------------------------------------------
# Graph
# ---------------------------------------------------------------------------


def valid_bbox(value: Any) -> list[float] | None:
    """Prüft eine BBox [West, Süd, Ost, Nord]; ``None``, wenn sie ungültig ist."""
    if not isinstance(value, list | tuple) or len(value) != 4:
        return None
    try:
        west, south, east, north = (float(v) for v in value)
    except (TypeError, ValueError):
        return None
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        return None
    return [west, south, east, north]


def _source(collection: dict[str, Any]) -> dict[str, Any]:
    """Kurzbeleg einer Collection für Tool-Ergebnisse (Grounding)."""
    return {
        "type": "Collection",
        "id": collection.get("id"),
        "title": collection.get("title"),
    }


def _merge(left: dict[str, str], right: dict[str, str]) -> dict[str, str]:
    return {**left, **right}


class AgentState(TypedDict, total=False):
    messages: Annotated[list[dict[str, Any]], operator.add]
    known: Annotated[dict[str, str], _merge]  # Collection-ID -> Titel
    rounds: int
    lang: str
    context: dict[str, Any]


def _context_note(context: dict[str, Any] | None) -> str:
    if not context:
        return ""
    lines = []
    bbox = context.get("bbox")
    if bbox and list(bbox) != WORLD_BBOX:
        lines.append(f"Aktueller Kartenausschnitt (bbox): {bbox}")
    if context.get("datetime"):
        lines.append(f"Aktiver Zeitraum: {context['datetime']}")
    for key, label in (
        ("layers", "Sichtbare Ebenen (layer_id)"),
        ("datasets", "Angezeigte Datensätze"),
        ("selected", "Ausgewählt"),
    ):
        if context.get(key):
            lines.append(f"{label}: {', '.join(context[key])}")
    if not lines:
        return ""
    return (
        "\n\nAnwendungskontext (nutze den Kartenausschnitt als bbox, wenn die "
        "Frage keinen Ort nennt, und sage das):\n" + "\n".join(lines)
    )


class VitalMapAgent:
    """Baut den Graphen und liefert die SSE-Ereignisse einer Anfrage."""

    def __init__(
        self,
        backend: ChatBackend,
        stac: StacClient,
        geocoder: Geocoder | None = None,
        session_ttl_s: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.backend = backend
        self.stac = stac
        self.geocoder = geocoder or get_geocoder()
        if session_ttl_s is None:
            session_ttl_s = float(os.getenv("AGENT_SESSION_TTL_S") or SESSION_TTL_S)
        self.session_ttl_s = session_ttl_s
        self.clock = clock
        self._last_active: dict[str, float] = {}
        self.checkpointer = MemorySaver()
        self.graph = self._build()

    def _build(self) -> Any:
        graph = StateGraph(AgentState)
        graph.add_node("model", self._model_node)
        graph.add_node("tools", self._tools_node)
        graph.add_edge(START, "model")
        graph.add_conditional_edges("model", self._route, {"tools": "tools", END: END})
        graph.add_edge("tools", "model")
        return graph.compile(checkpointer=self.checkpointer)

    async def _expire_sessions(self) -> None:
        """Vergisst den Verlauf aller Sessions, die länger als die TTL ruhen.

        Läuft bei jeder Anfrage; so wächst der Speicher nicht mit alten
        Gesprächen, und eine verfallene Session beginnt wieder ohne Verlauf.
        """
        cutoff = self.clock() - self.session_ttl_s
        for session_id, last in list(self._last_active.items()):
            if last <= cutoff:
                del self._last_active[session_id]
                await self.checkpointer.adelete_thread(session_id)

    @staticmethod
    def _route(state: AgentState) -> str:
        last = state["messages"][-1]
        # Auch nach der letzten erlaubten Runde werden die Tools noch ausgeführt;
        # danach bekommt das Modell keine Tools mehr und muss antworten.
        if last.get("tool_calls") and state.get("rounds", 0) <= MAX_TOOL_ROUNDS + 1:
            return "tools"
        return END

    async def _model_node(self, state: AgentState) -> dict[str, Any]:
        writer = get_stream_writer()
        lang = state.get("lang", "de")
        system = (
            SYSTEM_PROMPT
            + LANGUAGE_NOTE.get(lang, "")
            + _context_note(state.get("context"))
        )
        messages = [{"role": "system", "content": system}, *state["messages"]]
        tools = TOOLS if state.get("rounds", 0) < MAX_TOOL_ROUNDS else []
        if state.get("rounds", 0) > 0:
            writer({"event": "status", "data": {"message": STATUS[lang]["answer"]}})
        message = await self.backend.complete(
            messages,
            tools,
            lambda text: writer({"event": "token", "data": {"text": text}}),
        )
        return {"messages": [message], "rounds": state.get("rounds", 0) + 1}

    async def _tools_node(self, state: AgentState) -> dict[str, Any]:
        writer = get_stream_writer()
        lang = state.get("lang", "de")
        results: list[dict[str, Any]] = []
        known: dict[str, str] = {}
        calls = state["messages"][-1].get("tool_calls", [])
        # Erst den Ort auflösen, dann suchen: Ruft das Modell geocode und die
        # Suche in einem Zug auf, fehlt der Suche sonst die BBox.
        geocoding = any(c["function"]["name"] == "geocode" for c in calls)
        for call in calls:
            name = call["function"]["name"]
            if geocoding and name != "geocode":
                results.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": (
                            "Nicht ausgeführt: Warte zuerst das Ergebnis von geocode "
                            "ab und rufe das Tool dann mit der BBox erneut auf."
                        ),
                    }
                )
                continue
            writer(
                {
                    "event": "status",
                    "data": {"message": STATUS[lang].get(name, name)},
                }
            )
            try:
                args = json.loads(call["function"]["arguments"] or "{}")
                if name == "geocode":
                    # Nur der Ortsname geht an Nominatim, nie die Frage (5.2).
                    view = (state.get("context") or {}).get("bbox")
                    view = None if not view or list(view) == WORLD_BBOX else view
                    try:
                        result = await self.geocoder.geocode(
                            str(args["place"]),
                            view_bbox=tuple(view) if view else None,
                        )
                    except AgentError:
                        # Geocoder gestört: weiterarbeiten, statt die Frage abzubrechen.
                        results.append(
                            {
                                "role": "tool",
                                "tool_call_id": call["id"],
                                "content": (
                                    "Der Geocoder ist gerade nicht erreichbar. Setze "
                                    "eine grobe BBox selbst und sage das."
                                ),
                            }
                        )
                        continue
                    clarify = result.clarify_event(lang)
                    if clarify:
                        writer({"event": "clarify", "data": clarify})
                    results.append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "content": result.to_tool_content(),
                        }
                    )
                    continue
                if name == "zoom_to":
                    bbox = valid_bbox(args.get("bbox"))
                    if bbox is None:
                        content = (
                            "Nicht ausgeführt: Die BBox muss [West, Süd, Ost, Nord] "
                            "mit gültigen Koordinaten sein. Behaupte nicht, die "
                            "Karte sei ausgerichtet."
                        )
                    else:
                        writer(
                            {
                                "event": "map_action",
                                "data": {"action": "zoom_to", "params": {"bbox": bbox}},
                            }
                        )
                        content = f"Ausgeführt: Karte auf {bbox} ausgerichtet."
                    results.append(
                        {"role": "tool", "tool_call_id": call["id"], "content": content}
                    )
                    continue
                if name in ("remove_layer", "set_time"):
                    context = state.get("context")
                    sources: list[dict[str, Any]] = []
                    if name == "remove_layer":
                        action, content = map_control.remove_layer(
                            str(args.get("layer_id") or ""), context
                        )
                        sources = await self._visible_collections(context, writer)
                    else:
                        action, content, sources = await self._set_time(
                            args.get("datetime"), context, writer
                        )
                    if action:
                        writer(action)
                    # Die Collections aus dem Katalog sind Belege (Grounding):
                    # So darf das Modell die Ebene mit [[id]] nennen.
                    results.append(
                        {
                            "role": "tool",
                            "tool_call_id": call["id"],
                            "content": json.dumps(
                                {"result": content, "collections": sources},
                                ensure_ascii=False,
                            ),
                        }
                    )
                    continue
                if name == "get_queryables":
                    data, event = await self.stac.get_queryables()
                    payload: Any = data
                    hits: list[dict[str, Any]] = []
                elif name == "search_collections":
                    search = {
                        "bbox": args.get("bbox"),
                        "datetime": args.get("datetime"),
                        "filter": args.get("filter"),
                    }
                    data, event = await self.stac.search_collections(
                        q=args.get("q"), **search
                    )
                    payload = {"collections": data, "count": len(data)}
                    if not data and args.get("q"):
                        # Die Volltextsuche der STAC API findet nur ganze Wörter
                        # („Krankenhaus“ nicht in „Krankenhausstandorte“). Darum
                        # einmal ohne Stichwort suchen; das Modell wählt selbst aus.
                        writer({"event": "stac_query", "data": event})
                        data, event = await self.stac.search_collections(**search)
                        payload = {
                            "hinweis": NO_KEYWORD_HITS[lang],
                            "collections": data,
                            "count": len(data),
                        }
                    hits = data
                elif name == "get_collection":
                    data, event = await self.stac.get_collection(args["collection_id"])
                    payload, hits = data, [data]
                elif name == "show_on_map":
                    content = await self._show_on_map(
                        str(args["collection_id"]), writer
                    )
                    results.append(
                        {"role": "tool", "tool_call_id": call["id"], "content": content}
                    )
                    continue
                else:
                    raise AgentError(
                        ErrorCode.INVALID_REQUEST, f"unbekanntes Tool {name}"
                    )
                writer({"event": "stac_query", "data": event})
                known.update(
                    {h["id"]: h.get("title") or "" for h in hits if h.get("id")}
                )
            except AgentError as err:
                if err.code is not ErrorCode.INVALID_REQUEST:
                    raise
                # Ungültige Anfrage (z. B. Filter): das Modell soll es anders versuchen.
                payload = {"error": "Die Anfrage war ungültig.", "detail": err.detail}
            except (ValueError, KeyError, TypeError):
                payload = {"error": "Ungültige Tool-Argumente."}
            results.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": json.dumps(payload, ensure_ascii=False),
                }
            )
        return {"messages": results, "known": known}

    async def _set_time(
        self,
        value: Any,
        context: dict[str, Any] | None,
        writer: Callable[[Any], None],
    ) -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        """Tool ``set_time`` (US-BON-05): nur für sichtbare Ebenen mit Zeitachse.

        Liefert Ereignis (oder ``None``), Rückmeldung und die geprüften
        Collections als Beleg.
        """
        wanted = map_control.normalize_time(value)
        if wanted is None:
            return (
                None,
                "Nicht ausgeführt: Gib den Zeitpunkt als Jahr (2021), Monat "
                "(2022-03) oder Tag (2022-03-01) an.",
                [],
            )
        datasets = map_control.active_datasets(context)
        if not datasets:
            return (
                None,
                "Nicht ausgeführt: Auf der Karte ist keine Ebene sichtbar, deren "
                "Zeitpunkt sich wechseln ließe.",
                [],
            )
        keys: list[tuple[str, str]] = []  # (Art, Schlüssel)
        sources: list[dict[str, Any]] = []
        notes: list[str] = []
        for collection_id in datasets:
            try:
                collection, event = await self.stac.get_collection_raw(collection_id)
            except AgentError as err:
                if err.code is not ErrorCode.INVALID_REQUEST:
                    raise
                continue
            writer({"event": "stac_query", "data": event})
            sources.append(_source(collection))
            items: list[dict[str, Any]] = []
            if needs_items(collection) or find_asset(collection, "data", []) is None:
                items, items_event = await self.stac.get_items(collection_id)
                writer({"event": "stac_query", "data": items_event})
            try:
                layer = derive_layer_spec(collection, items)
            except NotDisplayableError:
                continue
            key, note = map_control.time_key(layer, collection, wanted)
            notes.append(note)
            if key:
                keys.append((layer.kind, key))
        if not keys:
            return (
                None,
                f"Nicht ausgeführt: Keine sichtbare Ebene hat Daten für {wanted}. "
                + "; ".join(notes),
                sources,
            )
        # Raster brauchen den exakten Schlüssel; die Web-App setzt den Zeitpunkt
        # für alle Zeit-Ebenen gleichzeitig.
        raster = [k for kind, k in keys if kind == "raster"]
        key = raster[0] if raster else keys[0][1]
        return (
            map_control.map_action("set_time", {"datetime": key}),
            f"Ausgeführt: Zeitpunkt {wanted} eingestellt ({'; '.join(notes)}).",
            sources,
        )

    async def _visible_collections(
        self, context: dict[str, Any] | None, writer: Callable[[Any], None]
    ) -> list[dict[str, Any]]:
        """Die sichtbaren Datensätze aus dem Katalog, als Beleg für die Antwort."""
        sources = []
        for collection_id in map_control.active_datasets(context):
            try:
                collection, event = await self.stac.get_collection_raw(collection_id)
            except AgentError as err:
                if err.code is not ErrorCode.INVALID_REQUEST:
                    raise
                continue
            writer({"event": "stac_query", "data": event})
            sources.append(_source(collection))
        return sources

    async def _show_on_map(
        self, collection_id: str, writer: Callable[[Any], None]
    ) -> str:
        """Tool ``show_on_map`` (US-AGT-07): Layer und Legende aus den Metadaten."""
        try:
            collection, event = await self.stac.get_collection_raw(collection_id)
        except AgentError as err:
            if err.code is not ErrorCode.INVALID_REQUEST:
                raise
            return (
                f"Die Collection '{collection_id}' gibt es nicht im Katalog. "
                "Nutze nur IDs aus Suchergebnissen."
            )
        writer({"event": "stac_query", "data": event})
        items: list[dict[str, Any]] = []
        # Items laden bei Rastern mit Zeitschritten und immer dann, wenn die
        # Daten-Datei nicht an der Collection hängt (z. B. RKI: CSV und
        # Kreisgrenzen liegen als Assets im Item).
        if needs_items(collection) or find_asset(collection, "data", []) is None:
            items, items_event = await self.stac.get_items(collection_id)
            writer({"event": "stac_query", "data": items_event})
        # Die Collection kam aus dem Katalog und gilt damit als Beleg (Grounding).
        source = {
            "type": "Collection",
            "id": collection.get("id"),
            "title": collection.get("title"),
        }
        try:
            layer = derive_layer_spec(collection, items)
        except NotDisplayableError as err:
            return json.dumps(
                {"collection": source, "result": err.reason}, ensure_ascii=False
            )
        if layer.kind == "raster" and not items:
            # Der Tiler zeichnet nur Items. Ohne ein einziges Item bliebe die
            # Karte leer, obwohl der Agent „angezeigt“ melden würde.
            items, items_event = await self.stac.get_items(collection_id, limit=1)
            writer({"event": "stac_query", "data": items_event})
            if not items:
                return json.dumps(
                    {"collection": source, "result": NO_RASTER_DATA},
                    ensure_ascii=False,
                )
        writer(add_layer_event(layer))
        return json.dumps(
            {"collection": source, "result": describe_for_model(layer)},
            ensure_ascii=False,
        )

    async def run(
        self,
        session_id: str,
        message: str,
        lang: str = "de",
        context: dict[str, Any] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Bearbeitet eine Nutzerfrage und liefert die SSE-Ereignisse."""
        # Pflichtenheft 5.3: Die Sprache der Frage geht vor der Sprache der
        # Oberfläche (#59); ist sie nicht eindeutig, gilt die Oberfläche.
        lang = detect_language(message) or lang
        lang = lang if lang in STATUS else "de"
        yield {"event": "status", "data": {"message": STATUS[lang]["start"]}}
        await self._expire_sessions()
        self._last_active[session_id] = self.clock()
        config = {"configurable": {"thread_id": session_id}}
        inputs = {
            "messages": [{"role": "user", "content": message}],
            "rounds": 0,
            "lang": lang,
            "context": context or {},
        }
        async for event in self.graph.astream(inputs, config, stream_mode="custom"):
            yield event
        state = (await self.graph.aget_state(config)).values
        answer = (state["messages"][-1].get("content") or "").strip()
        if not answer:
            answer = NO_ANSWER.get(lang, NO_ANSWER["de"])
        # Jede Antwort wird neu geprüft, auch Folgeantworten im selben Gespräch.
        checked, report = check_answer(answer, state["messages"], lang)
        self._last_active[session_id] = self.clock()
        yield {"event": "done", "data": {"answer": checked, "grounding": report}}

"""Ortsnamen über Nominatim auflösen (US-AGT-03, Risiko R10).

Anforderungen aus dem Pflichtenheft:

* Ortsnamen („Kreis Steinfurt“, „Münster“) werden in BBox und Geometrie
  aufgelöst; der Agent verwendet sie in der STAC-Anfrage.
* Bei mehreren plausiblen Treffern (z. B. „Neustadt“) fragt der Agent mit
  einer Auswahlliste nach (Ereignis ``clarify``, siehe
  :meth:`GeocodeResult.clarify_event`).
* Ergebnisse werden zwischengespeichert; an Nominatim geht höchstens eine
  Anfrage pro Sekunde (Nutzungsrichtlinie von Nominatim).
* Der Endpunkt ist konfigurierbar (``GEOCODER_URL``), z. B. für eine eigene
  Nominatim-Instanz.
* Datenschutz (5.2): Der Geocoder erhält nur den Ortsnamen, nie die ganze
  Frage. Ortsnamen werden nicht geloggt, weil sie Teil der Frage sind.

Hinweis zum Betrieb: Drosselung und Cache gelten je Prozess. Der Agent sollte
daher mit einem Worker laufen (``uvicorn … --workers 1``), sonst kann die
Grenze von 1 Anfrage/s überschritten werden.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from vitalmap_agent.resilience import call_with_retry

logger = logging.getLogger(__name__)

# BBox in STAC-Reihenfolge: West, Süd, Ost, Nord (Längen-/Breitengrad, WGS 84).
BBox = tuple[float, float, float, float]

# Zwei Treffer gelten als „gleich wichtig“ (also mehrdeutig), wenn der zweite
# mindestens 67 % der Wichtigkeit des ersten erreicht. Nominatim liefert die
# Wichtigkeit im Feld ``importance`` (0 bis 1).
AMBIGUITY_RATIO = 0.67

# Treffer, deren BBoxen sich so stark überlappen, beschreiben denselben Ort
# (z. B. die Stadt Münster als Grenze und als Ortspunkt).
SAME_PLACE_IOU = 0.5


@dataclass(frozen=True)
class GeocoderSettings:
    """Einstellungen des Geocoders; alle Werte kommen aus der ``.env``."""

    base_url: str = "https://nominatim.openstreetmap.org"
    # Nominatim verlangt einen aussagekräftigen User-Agent mit Kontaktmöglichkeit.
    user_agent: str = (
        "VitalMap/0.1 (Geosoftware II, Uni Muenster; github.com/vitalstac)"
    )
    email: str | None = None
    min_interval_s: float = 1.0  # höchstens 1 Anfrage pro Sekunde
    cache_ttl_s: float = 24 * 3600  # 24 h, wie die Gesprächsverläufe (5.2)
    cache_size: int = 512
    max_candidates: int = 5
    language: str = "de"
    countrycodes: str | None = None  # harte Einschränkung, z. B. "de"
    # Bevorzugte Länder bei mehrdeutigen Namen: Der Katalog enthält vor allem
    # deutsche Daten, so ist z. B. „Münster“ eindeutig Münster (Westf.).
    preferred_countries: tuple[str, ...] = ("de",)

    @classmethod
    def from_env(cls) -> GeocoderSettings:
        return cls(
            base_url=os.getenv("GEOCODER_URL", cls.base_url).rstrip("/"),
            user_agent=os.getenv("GEOCODER_USER_AGENT", cls.user_agent),
            email=os.getenv("GEOCODER_EMAIL") or None,
            min_interval_s=float(os.getenv("GEOCODER_MIN_INTERVAL_S", "1.0")),
            cache_ttl_s=float(os.getenv("GEOCODER_CACHE_TTL_S", str(24 * 3600))),
            countrycodes=os.getenv("GEOCODER_COUNTRYCODES") or None,
            preferred_countries=tuple(
                c.strip().lower()
                for c in os.getenv("GEOCODER_PREFERRED_COUNTRIES", "de").split(",")
                if c.strip()
            ),
        )


# ---------------------------------------------------------------------------
# Datenmodelle
# ---------------------------------------------------------------------------


class Place(BaseModel):
    """Ein aufgelöster Ort."""

    id: str = Field(description="OSM-Kennung, z. B. R62526 (R = Relation)")
    name: str = Field(description="Kurzname, z. B. 'Münster'")
    label: str = Field(description="Eindeutige Beschreibung für die Auswahlliste")
    bbox: BBox
    lon: float
    lat: float
    kind: str = Field(description="Art laut OSM, z. B. 'city' oder 'county'")
    importance: float = 0.0
    country_code: str | None = Field(default=None, description="z. B. 'de'")
    geometry: dict[str, Any] | None = Field(
        default=None, description="GeoJSON-Geometrie (vereinfacht), falls vorhanden"
    )


class GeocodeResult(BaseModel):
    """Ergebnis des Tools ``geocode``."""

    status: Literal["ok", "ambiguous", "not_found"]
    query: str
    place: Place | None = None
    candidates: list[Place] = Field(default_factory=list)

    def to_tool_content(self) -> str:
        """Kurzfassung für das Sprachmodell.

        Bewusst ohne Geometrie: Polygone kosten viele Tokens und helfen dem
        Modell nicht. Die Geometrie steht im Artefakt für die Karte bereit.
        """
        if self.status == "ok" and self.place:
            west, south, east, north = self.place.bbox
            return (
                f"Ort gefunden: {self.place.label}. "
                f"BBox (West, Süd, Ost, Nord): [{west:.4f}, {south:.4f}, "
                f"{east:.4f}, {north:.4f}]. Nutze diese BBox in der STAC-Anfrage."
            )
        if self.status == "ambiguous":
            options = "; ".join(
                f"{i}) {place.label}" for i, place in enumerate(self.candidates, 1)
            )
            return (
                f"Mehrdeutig: '{self.query}' passt zu {len(self.candidates)} Orten: "
                f"{options}. Frage nach, welcher Ort gemeint ist, und rate nicht. "
                "Die Web-App zeigt die Optionen als Auswahlliste an."
            )
        return (
            f"Kein Ort zu '{self.query}' gefunden. Frage nach einer genaueren "
            "Ortsangabe oder nutze den aktuellen Kartenausschnitt."
        )

    def clarify_event(self, lang: str = "de") -> dict[str, Any] | None:
        """Daten des SSE-Ereignisses ``clarify`` (Auswahlliste bei Mehrdeutigkeit).

        Format: ``ClarifyEvent`` in ``schemas/interfaces/sse-events.schema.json``.
        Wählt die Nutzerin eine Option, schickt die Web-App deren ``label`` als
        neue Nachricht; dieses Label ist eindeutig und wird beim nächsten
        ``geocode`` sofort gefunden.
        """
        if self.status != "ambiguous":
            return None
        question = {
            "de": f"Welchen Ort meinen Sie mit „{self.query}“?",
            "en": f'Which place do you mean by "{self.query}"?',
        }.get(lang, f"Welchen Ort meinen Sie mit „{self.query}“?")
        return {
            "topic": "place",
            "question": question,
            "options": [
                {"id": place.id, "label": place.label, "bbox": list(place.bbox)}
                for place in self.candidates
            ],
        }


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------


def _normalize_query(query: str) -> str:
    """Schlüssel für den Cache: klein, ohne doppelte Leerzeichen."""
    return " ".join(query.lower().split())


def bbox_iou(a: BBox, b: BBox) -> float:
    """Überlappung zweier BBoxen (Schnittfläche / Vereinigungsfläche, 0 bis 1)."""
    west, south = max(a[0], b[0]), max(a[1], b[1])
    east, north = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, east - west) * max(0.0, north - south)
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def bbox_intersects(a: BBox, b: BBox) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _short_label(display_name: str, parts: int = 3) -> str:
    """Kürzt „Münster, Nordrhein-Westfalen, Deutschland, …“ auf die ersten Teile."""
    return ", ".join(p.strip() for p in display_name.split(",")[:parts])


def parse_nominatim(raw: list[dict[str, Any]]) -> list[Place]:
    """Wandelt Nominatim-Treffer (format=jsonv2) in :class:`Place` um.

    Nominatim liefert ``boundingbox`` als Strings in der Reihenfolge
    [Süd, Nord, West, Ost]; STAC erwartet [West, Süd, Ost, Nord].
    """
    places: list[Place] = []
    for hit in raw:
        try:
            south, north, west, east = (float(v) for v in hit["boundingbox"])
            osm_type = str(hit.get("osm_type", "?"))[:1].upper()  # N, W oder R
            places.append(
                Place(
                    id=f"{osm_type}{hit.get('osm_id', '')}",
                    name=str(hit.get("name") or hit["display_name"].split(",")[0]),
                    label=_short_label(hit["display_name"]),
                    bbox=(west, south, east, north),
                    lon=float(hit["lon"]),
                    lat=float(hit["lat"]),
                    kind=str(hit.get("addresstype") or hit.get("type") or ""),
                    importance=float(hit.get("importance") or 0.0),
                    country_code=(hit.get("address") or {}).get("country_code"),
                    geometry=hit.get("geojson"),
                )
            )
        except (KeyError, TypeError, ValueError):
            # Unvollständige Treffer überspringen statt abzubrechen.
            continue
    return places


def _same_place(a: Place, b: Place) -> bool:
    """Beschreiben zwei Treffer denselben Ort?

    Ja, wenn sich ihre BBoxen stark überlappen oder wenn sie gleich heißen und
    der Mittelpunkt des einen in der BBox des anderen liegt. Der zweite Fall
    tritt auf, wenn Nominatim eine Stadt als Grenze (große BBox) und als
    Ortspunkt (winzige BBox) liefert.
    """
    if bbox_iou(a.bbox, b.bbox) >= SAME_PLACE_IOU:
        return True
    if a.name.casefold() != b.name.casefold():
        return False

    def inside(p: Place, box: BBox) -> bool:
        return box[0] <= p.lon <= box[2] and box[1] <= p.lat <= box[3]

    return inside(a, b.bbox) or inside(b, a.bbox)


def _merge_same_places(places: list[Place]) -> list[Place]:
    """Fasst Treffer zusammen, die denselben Ort beschreiben.

    Bleibt jeweils der wichtigere Treffer. Erwartet nach Wichtigkeit sortierte
    Eingaben.
    """
    unique: list[Place] = []
    for place in places:
        if not any(_same_place(place, kept) for kept in unique):
            unique.append(place)
    return unique


def choose(
    query: str,
    places: list[Place],
    view_bbox: BBox | None = None,
    preferred_countries: tuple[str, ...] = (),
) -> GeocodeResult:
    """Wählt aus den Treffern einen Ort oder erkennt Mehrdeutigkeit.

    Regeln (deterministisch):

    1. Keine Treffer -> ``not_found``.
    2. Treffer desselben Ortes werden zusammengefasst.
    3. Ist der wichtigste Treffer deutlich wichtiger als der zweite
       (Verhältnis < ``AMBIGUITY_RATIO``), wird er gewählt.
    4. Sonst: Liegt genau ein Kandidat im aktuellen Kartenausschnitt
       (Anwendungskontext, US-AGT-06), wird dieser gewählt.
    5. Sonst: Liegt genau ein Kandidat in einem bevorzugten Land (Standard
       Deutschland), wird dieser gewählt; liegen mehrere dort, bleiben nur sie
       zur Auswahl.
    6. Sonst ist die Angabe mehrdeutig -> Rückfrage mit Auswahlliste.
    """
    if not places:
        return GeocodeResult(status="not_found", query=query)

    ranked = _merge_same_places(
        sorted(places, key=lambda p: p.importance, reverse=True)
    )
    best = ranked[0]
    if len(ranked) == 1:
        return GeocodeResult(status="ok", query=query, place=best)

    second = ranked[1]
    if best.importance <= 0 or second.importance / best.importance < AMBIGUITY_RATIO:
        return GeocodeResult(status="ok", query=query, place=best)

    # Nahezu gleich wichtige Kandidaten: alle, die die Schwelle erreichen.
    close = [p for p in ranked if p.importance / best.importance >= AMBIGUITY_RATIO]
    if view_bbox is not None:
        visible = [p for p in close if bbox_intersects(p.bbox, view_bbox)]
        if len(visible) == 1:
            return GeocodeResult(status="ok", query=query, place=visible[0])
    preferred = [p for p in close if p.country_code in preferred_countries]
    if len(preferred) == 1:
        return GeocodeResult(status="ok", query=query, place=preferred[0])
    if preferred:
        close = preferred
    return GeocodeResult(status="ambiguous", query=query, candidates=close)


# ---------------------------------------------------------------------------
# Cache und Drosselung
# ---------------------------------------------------------------------------


class TTLCache:
    """Kleiner LRU-Cache mit Ablaufzeit, nur im Arbeitsspeicher (5.2)."""

    def __init__(self, max_size: int, ttl_s: float, clock: Callable[[], float]) -> None:
        self._data: OrderedDict[str, tuple[float, list[Place]]] = OrderedDict()
        self._max_size = max_size
        self._ttl_s = ttl_s
        self._clock = clock

    def get(self, key: str) -> list[Place] | None:
        entry = self._data.get(key)
        if entry is None:
            return None
        stored_at, value = entry
        if self._clock() - stored_at > self._ttl_s:
            del self._data[key]  # abgelaufen
            return None
        self._data.move_to_end(key)  # zuletzt benutzt
        return value

    def set(self, key: str, value: list[Place]) -> None:
        self._data[key] = (self._clock(), value)
        self._data.move_to_end(key)
        while len(self._data) > self._max_size:
            self._data.popitem(last=False)  # ältesten Eintrag verwerfen


class RateLimiter:
    """Sorgt für einen Mindestabstand zwischen zwei Anfragen (1/s bei Nominatim)."""

    def __init__(
        self,
        min_interval_s: float,
        clock: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]],
    ) -> None:
        self._min_interval_s = min_interval_s
        self._clock = clock
        self._sleep = sleep
        self._lock = asyncio.Lock()
        self._last: float | None = None

    async def wait(self) -> None:
        # Das Lock reiht gleichzeitige Anfragen hintereinander ein.
        async with self._lock:
            if self._last is not None:
                wait_s = self._min_interval_s - (self._clock() - self._last)
                if wait_s > 0:
                    await self._sleep(wait_s)
            self._last = self._clock()


# ---------------------------------------------------------------------------
# Geocoder
# ---------------------------------------------------------------------------


class Geocoder:
    """Nominatim-Client mit Cache, Drosselung und Wiederholung."""

    def __init__(
        self,
        settings: GeocoderSettings | None = None,
        *,
        client: httpx.AsyncClient | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        # clock und sleep lassen sich in Tests ersetzen, damit sie nicht warten.
        self.settings = settings or GeocoderSettings.from_env()
        self._client = client
        self._cache = TTLCache(
            self.settings.cache_size, self.settings.cache_ttl_s, clock
        )
        self._limiter = RateLimiter(self.settings.min_interval_s, clock, sleep)
        # Laufende Anfragen je Schlüssel: Fragen zwei Gespräche gleichzeitig nach
        # demselben Ort, geht trotzdem nur eine Anfrage an Nominatim.
        self._pending: dict[str, asyncio.Future[list[Place]]] = {}

    async def geocode(
        self, query: str, *, view_bbox: BBox | None = None
    ) -> GeocodeResult:
        """Löst einen Ortsnamen auf.

        Args:
            query: nur der Ortsname, z. B. „Kreis Steinfurt“.
            view_bbox: aktueller Kartenausschnitt; hilft bei Mehrdeutigkeit.
        """
        query = query.strip()
        if not query:
            return GeocodeResult(status="not_found", query=query)
        places = await self._lookup(query, self.settings.countrycodes)
        if not places and self.settings.countrycodes:
            # Nichts im bevorzugten Land: weltweit suchen, z. B. „Tokio“. So kann
            # der Agent sagen, dass es für diesen Ort keine Daten im Katalog gibt.
            places = await self._lookup(query, None)
        result = choose(query, places, view_bbox, self.settings.preferred_countries)
        # Kein Ortsname im Log (5.2), nur Status und Anzahl.
        logger.info("geocode: status=%s, kandidaten=%d", result.status, len(places))
        return result

    async def _lookup(self, query: str, countrycodes: str | None) -> list[Place]:
        settings = self.settings
        key = f"{settings.language}|{countrycodes}|{_normalize_query(query)}"
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        if key in self._pending:
            return await self._pending[key]

        future: asyncio.Future[list[Place]] = asyncio.get_running_loop().create_future()
        self._pending[key] = future
        try:
            places = await call_with_retry(
                lambda: self._request(query, countrycodes), tool="geocode"
            )
            self._cache.set(key, places)
            future.set_result(places)
            return places
        except asyncio.CancelledError:
            # Anfrage abgebrochen (z. B. Gesamtfrist): Wartende ebenfalls abbrechen.
            future.cancel()
            raise
        except Exception as exc:
            future.set_exception(exc)
            # Wartende Aufrufer bekommen den Fehler; ohne Wartende soll
            # asyncio nicht über eine unbeachtete Ausnahme klagen.
            future.exception()
            raise
        finally:
            del self._pending[key]

    async def _request(self, query: str, countrycodes: str | None) -> list[Place]:
        """Eine Anfrage an Nominatim (wird von call_with_retry ggf. wiederholt)."""
        await self._limiter.wait()  # auch jede Wiederholung hält 1 Anfrage/s ein
        params: dict[str, str | int] = {
            "q": query,  # nur der Ortsname, nie die ganze Frage (5.2)
            "format": "jsonv2",
            "limit": self.settings.max_candidates,
            "polygon_geojson": 1,
            # Polygone vereinfachen (in Grad), damit die Antwort klein bleibt.
            "polygon_threshold": 0.005,
            "addressdetails": 1,  # liefert address.country_code
            "accept-language": self.settings.language,
        }
        if countrycodes:
            params["countrycodes"] = countrycodes
        if self.settings.email:
            params["email"] = self.settings.email
        headers = {"User-Agent": self.settings.user_agent}

        client = self._client or httpx.AsyncClient(timeout=10.0)
        try:
            response = await client.get(
                f"{self.settings.base_url}/search", params=params, headers=headers
            )
            response.raise_for_status()
            return parse_nominatim(response.json())
        finally:
            if self._client is None:
                await client.aclose()


_default_geocoder: Geocoder | None = None


def get_geocoder() -> Geocoder:
    """Gemeinsamer Geocoder für den ganzen Prozess (ein Cache, eine Drosselung)."""
    global _default_geocoder
    if _default_geocoder is None:
        _default_geocoder = Geocoder()
    return _default_geocoder

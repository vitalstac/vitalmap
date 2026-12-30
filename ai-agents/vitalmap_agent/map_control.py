"""Kartenaktionen remove_layer und set_time (US-BON-05, #7).

Jede Aktion wird gegen den Anwendungskontext der Web-App geprüft
(``chat-request.schema.json``: ``layers`` und ``datasets`` sind die sichtbaren
Ebenen). Ungültige Aktionen erzeugen kein ``map_action``-Ereignis; das Modell
bekommt dann „Nicht ausgeführt“ und den Grund, damit es nichts behauptet.

Zeitformat für ``set_time``: Die Web-App sucht bei Rastern den Zeitschritt
über den exakten Schlüssel aus ``source.time_urls`` (z. B.
``2021-01-01T00:00:00Z``), bei Zeitreihen über den Anfang des Zeitstempels
(z. B. ``2021-03``). Darum schickt der Agent je nach Ebene das passende Format.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from vitalmap_agent.layers import LayerSpec, RasterSource

TIME_RE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")


def map_action(action: str, params: dict[str, Any]) -> dict[str, Any]:
    return {"event": "map_action", "data": {"action": action, "params": params}}


def active_layers(context: Mapping[str, Any] | None) -> list[str]:
    return [str(x) for x in (context or {}).get("layers") or []]


def active_datasets(context: Mapping[str, Any] | None) -> list[str]:
    return [str(x) for x in (context or {}).get("datasets") or []]


def remove_layer(
    layer_id: str, context: Mapping[str, Any] | None
) -> tuple[dict[str, Any] | None, str]:
    """Ereignis (oder ``None``) und Rückmeldung für das Modell."""
    layers = active_layers(context)
    if layer_id in layers:
        return (
            map_action("remove_layer", {"layer_id": layer_id}),
            f"Ausgeführt: Ebene {layer_id} von der Karte entfernt.",
        )
    if not layers:
        return None, (
            "Nicht ausgeführt: Auf der Karte ist gerade keine Ebene sichtbar. "
            "Behaupte nicht, etwas entfernt zu haben."
        )
    return None, (
        f"Nicht ausgeführt: Ebene {layer_id!r} ist nicht auf der Karte. Sichtbare "
        f"Ebenen (layer_id): {', '.join(layers)}. Wähle eine davon oder frage nach."
    )


def normalize_time(value: Any) -> str | None:
    """``2021``, ``2021-03`` oder ``2021-03-01``; sonst ``None``."""
    text = str(value or "").strip()
    if TIME_RE.match(text):
        return text
    # Das Modell schickt manchmal einen vollen Zeitstempel oder ein Intervall.
    head = text.split("/")[0][:10]
    return head if TIME_RE.match(head) else None


def _in_extent(collection: Mapping[str, Any], value: str) -> bool:
    intervals = collection.get("extent", {}).get("temporal", {}).get("interval") or [[]]
    for interval in intervals:
        start = (interval[0] if interval else None) or ""
        end = (interval[1] if len(interval) > 1 else None) or ""
        # Vergleich über gleich lange Präfixe: „2021“ liegt in 2020-03-01/..
        n = len(value)
        if (not start or start[:n] <= value) and (not end or value <= end[:n]):
            return True
    return False


def time_key(
    layer: LayerSpec, collection: Mapping[str, Any], value: str
) -> tuple[str | None, str]:
    """Zeitschlüssel für die Web-App und eine kurze Begründung.

    ``None`` heißt: Diese Ebene kann den Zeitpunkt nicht zeigen.
    """
    title = layer.title
    if isinstance(layer.source, RasterSource):
        steps = layer.source.time_steps
        if not steps:
            return None, f"{title}: keine Zeitschritte"
        for step in steps:
            if step.datetime.startswith(value):
                return step.datetime, f"{title}: {step.label}"
        return None, (
            f"{title}: kein Zeitschritt {value} (verfügbar {steps[0].label} bis "
            f"{steps[-1].label})"
        )
    if layer.kind == "timeseries":
        if _in_extent(collection, value):
            return value, f"{title}: {value}"
        return None, f"{title}: {value} liegt außerhalb des Zeitraums"
    return None, f"{title}: ohne Zeitdimension"

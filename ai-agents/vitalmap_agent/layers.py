"""Layer-Spezifikation und Legende aus STAC-Metadaten ableiten.

Umgesetzt werden US-AGT-07 (passende Darstellung) und US-WEB-04/05.

Das Tool ``show_on_map`` ruft :func:`derive_layer_spec` auf und schickt das
Ergebnis als ``map_action``-Ereignis an die Web-App. Die Web-App zeigt den
Layer dann ohne eigene Logik an.

Regeln für die Darstellung (Pflichtenheft 3.4 und 3.6):

==========================  =====================  ===========================
Repräsentationstyp          Darstellung            Quelle
==========================  =====================  ===========================
``timeSeries`` enthalten    Diagramm an Flächen    CSV (Rolle data) + GeoJSON
                                                   (Rolle locations)
``grid``                    Kachel-Layer           titiler-pgstac, je Item ein
                                                   Zeitschritt
``vector``                  Punkte/Linien/Flächen  GeoJSON oder FlatGeobuf
``textTable`` allein        nicht auf der Karte    –
==========================  =====================  ===========================

Legende (US-WEB-05): Titel, Einheit (``unit``), Wertebereich
(``renders.rescale``, sonst ``statistics``) oder Klassen
(``classification:classes``), Quelle und Lizenz. Fehlt eine Angabe, bleibt das
Feld ``None``; die Web-App zeigt dann „nicht angegeben“. Es werden keine Werte
erfunden. Farbskalen sind nur cividis und viridis (farbenblindtauglich).

Das Format von :class:`LayerSpec` ist ein Vorschlag. Es muss mit dem JSON
Schema der Schnittstelle übereinstimmen (mit Emily abstimmen, KW 48).
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import quote, urlencode

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Konstanten
# ---------------------------------------------------------------------------

# Farbenblindtaugliche kontinuierliche Farbskalen (US-WEB-05).
ALLOWED_COLORMAPS = ("cividis", "viridis")
DEFAULT_COLORMAP = "cividis"

# viridis in 9 Stufen; für Klassen ohne color_hint.
_VIRIDIS_9 = [
    "#440154",
    "#472D7B",
    "#3B528B",
    "#2C728E",
    "#21918C",
    "#28AE80",
    "#5EC962",
    "#ADDC30",
    "#FDE725",
]
# Okabe-Ito-Blau für einfarbige Vektorebenen (z. B. Krankenhauspunkte).
SINGLE_COLOR = "#0072B2"

# Spaltennamen, an denen wir Schlüssel, Zeit und Wert einer Zeitreihe erkennen.
KEY_COLUMNS = ("ags", "id", "location_id", "region_id", "code", "ort")
TIME_COLUMNS = ("datetime", "date", "datum", "time", "zeitpunkt", "zeit")
VALUE_COLUMNS = ("value", "wert", "inzidenz", "incidence")
NUMERIC_TYPES = (
    "number",
    "float",
    "double",
    "int",
    "integer",
    "int8",
    "int16",
    "int32",
    "int64",
    "uint8",
    "uint16",
    "uint32",
    "float32",
    "float64",
)

LayerKind = Literal["raster", "vector", "timeseries"]


class NotDisplayableError(Exception):
    """Der Datensatz lässt sich nicht auf der Karte darstellen.

    ``reason`` ist ein verständlicher Satz, den der Agent weitergeben kann.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class LayerSettings:
    """Einstellungen für die Layer-Ableitung (aus der ``.env``)."""

    # URL des Tilers, wie ihn der BROWSER erreicht (nicht der Container-Name).
    tiler_url: str = "http://localhost:8082"
    tile_matrix_set: str = "WebMercatorQuad"
    default_opacity: float = 0.8
    max_time_steps: int = 50

    @classmethod
    def from_env(cls) -> LayerSettings:
        return cls(tiler_url=os.getenv("TILER_PUBLIC_URL", cls.tiler_url).rstrip("/"))


# ---------------------------------------------------------------------------
# Datenmodell (Vorschlag für das JSON Schema)
# ---------------------------------------------------------------------------


class LegendClass(BaseModel):
    value: float | int | str
    label: str
    color: str  # "#RRGGBB"


class Legend(BaseModel):
    title: str
    unit: str | None = Field(
        None, description="None -> Web-App zeigt 'nicht angegeben'"
    )
    range: tuple[float, float] | None = None
    classes: list[LegendClass] | None = None
    colormap: str | None = None
    color: str | None = Field(None, description="Farbe einfarbiger Ebenen")
    source: str | None = None
    license: str | None = None


class TimeStep(BaseModel):
    label: str  # z. B. "2022"
    datetime: str
    tiles: list[str]


class RasterSource(BaseModel):
    type: Literal["raster"] = "raster"
    tiles: list[str]  # Kachel-URL des gewählten Zeitschritts
    tile_size: int = 256
    time_steps: list[TimeStep] = Field(default_factory=list)
    selected_time_step: int | None = None  # Index in time_steps


class VectorSource(BaseModel):
    type: Literal["vector"] = "vector"
    url: str
    format: Literal["geojson", "flatgeobuf"]
    value_property: str | None = None  # Attribut für die Einfärbung


class TimeSeriesSource(BaseModel):
    type: Literal["timeseries"] = "timeseries"
    data_url: str  # CSV im Langformat: Ort, Zeitpunkt, Wert
    locations_url: str  # GeoJSON der Raumeinheiten
    join_key: str | None = None  # Spalte, die CSV und GeoJSON verbindet
    time_column: str | None = None
    value_column: str | None = None


class LayerSpec(BaseModel):
    layer_id: str
    collection_id: str
    title: str
    kind: LayerKind
    source: RasterSource | VectorSource | TimeSeriesSource = Field(discriminator="type")
    opacity: float
    legend: Legend
    bbox: list[float] | None = None


# ---------------------------------------------------------------------------
# Hilfsfunktionen für STAC-Objekte
# ---------------------------------------------------------------------------


def media_kind(media_type: str | None) -> str | None:
    """Ordnet einen IANA-Medientyp einer Darstellungsart zu."""
    if not media_type:
        return None
    value = media_type.lower().replace(" ", "")
    if value.startswith("image/tiff"):
        return "cog" if "cloud-optimized" in value else "geotiff"
    if value in ("application/geo+json", "application/geojson"):
        return "geojson"
    if value == "application/vnd.flatgeobuf":
        return "flatgeobuf"
    if value.startswith("text/csv"):
        return "csv"
    return None


def _assets_with_role(
    assets: Mapping[str, Any] | None, role: str
) -> Iterable[tuple[str, dict]]:
    for key, asset in (assets or {}).items():
        if isinstance(asset, Mapping) and role in asset.get("roles", []):
            yield key, dict(asset)


def find_asset(
    collection: Mapping[str, Any],
    role: str,
    items: list[Mapping[str, Any]] | None = None,
) -> tuple[str, dict] | None:
    """Sucht ein Asset mit der Rolle ``role``.

    Reihenfolge: Collection-Assets, dann ``item_assets`` (Vorlage für Items),
    dann die Assets des ersten Items.
    """
    for source in (collection.get("assets"), collection.get("item_assets")):
        found = next(iter(_assets_with_role(source, role)), None)
        if found:
            return found
    for item in items or []:
        found = next(iter(_assets_with_role(item.get("assets"), role)), None)
        if found:
            return found
    return None


def band_info(asset: Mapping[str, Any]) -> dict[str, Any]:
    """Felder eines Assets zusammen mit denen des ersten Bandes (STAC 1.1 ``bands``).

    Angaben direkt am Asset haben Vorrang vor Angaben im Band.
    """
    merged: dict[str, Any] = {}
    bands = asset.get("bands") or []
    if bands and isinstance(bands[0], Mapping):
        merged.update(bands[0])
    for key in ("unit", "statistics", "classification:classes", "nodata", "data_type"):
        if key in asset:
            merged[key] = asset[key]
    return merged


def representation_kind(collection: Mapping[str, Any], media: str | None) -> LayerKind:
    """Wählt die Darstellung aus ``health:representation_type`` (Pflichtenheft 3.4)."""
    rep = collection.get("health:representation_type") or []
    if "timeSeries" in rep:
        return "timeseries"
    if rep:
        spatial = rep[0]
        if spatial == "grid":
            return "raster"
        if spatial == "vector":
            return "vector"
        if spatial == "textTable":
            raise NotDisplayableError(
                "Der Datensatz ist eine Tabelle ohne Raumbezug und kann nicht "
                "auf der Karte angezeigt werden."
            )
        raise NotDisplayableError(
            f"Die Darstellungsart '{spatial}' wird auf der Karte nicht unterstützt."
        )
    # Ohne Repräsentationstyp: am Medientyp des Daten-Assets entscheiden.
    if media in ("cog", "geotiff"):
        return "raster"
    if media in ("geojson", "flatgeobuf"):
        return "vector"
    raise NotDisplayableError(
        "Für diesen Datensatz ist keine Kartendarstellung hinterlegt."
    )


def _first_render(
    collection: Mapping[str, Any], asset_key: str | None
) -> dict[str, Any]:
    """Standarddarstellung aus der Render Extension, bevorzugt für das Daten-Asset."""
    renders = collection.get("renders") or {}
    for render in renders.values():
        if isinstance(render, Mapping) and asset_key in render.get("assets", []):
            return dict(render)
    first = next(iter(renders.values()), None)
    return dict(first) if isinstance(first, Mapping) else {}


def _value_range(
    render: Mapping[str, Any], info: Mapping[str, Any]
) -> tuple[float, float] | None:
    """Wertebereich: zuerst ``renders.rescale``, sonst ``statistics``, sonst keiner."""
    rescale = render.get("rescale")
    if rescale and isinstance(rescale[0], (list, tuple)) and len(rescale[0]) == 2:
        return float(rescale[0][0]), float(rescale[0][1])
    stats = info.get("statistics") or {}
    if "minimum" in stats and "maximum" in stats:
        return float(stats["minimum"]), float(stats["maximum"])
    return None


def _colormap(render: Mapping[str, Any]) -> str:
    """Nur farbenblindtaugliche Farbskalen; alles andere wird durch cividis ersetzt."""
    name = str(render.get("colormap_name", "")).lower()
    return name if name in ALLOWED_COLORMAPS else DEFAULT_COLORMAP


def _viridis(count: int) -> list[str]:
    """``count`` gleichmäßig verteilte viridis-Farben."""
    if count <= 1:
        return [_VIRIDIS_9[4]]
    step = (len(_VIRIDIS_9) - 1) / (count - 1)
    return [_VIRIDIS_9[round(i * step)] for i in range(count)]


def _classes(info: Mapping[str, Any]) -> list[LegendClass] | None:
    """Klassen aus ``classification:classes``; fehlende Farben kommen aus viridis."""
    raw = info.get("classification:classes")
    if not raw:
        return None
    fallback = _viridis(len(raw))
    classes = []
    for index, entry in enumerate(raw):
        hint = entry.get("color_hint")
        color = f"#{hint.lstrip('#').upper()}" if hint else fallback[index]
        label = entry.get("title") or entry.get("name") or str(entry.get("value"))
        classes.append(
            LegendClass(value=entry.get("value", index), label=label, color=color)
        )
    return classes


def _source_and_license(collection: Mapping[str, Any]) -> tuple[str | None, str | None]:
    """Quelle (Anbieter mit Rolle producer/licensor) und Lizenz für die Legende."""
    providers = collection.get("providers") or []
    preferred = [
        p["name"]
        for p in providers
        if p.get("name") and {"producer", "licensor"} & set(p.get("roles", []))
    ]
    names = preferred or [p["name"] for p in providers if p.get("name")]
    source = "; ".join(dict.fromkeys(names)) or None  # Reihenfolge, ohne Dubletten

    license_label = None
    for link in collection.get("links", []):
        if link.get("rel") == "license" and link.get("title"):
            license_label = link["title"]
            break
    return source, license_label or collection.get("license")


def _columns(
    asset: Mapping[str, Any], collection: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """Spaltenbeschreibung der Table Extension (am Asset oder an der Collection)."""
    return list(asset.get("table:columns") or collection.get("table:columns") or [])


def _pick_column(columns: list[dict[str, Any]], names: tuple[str, ...]) -> str | None:
    for column in columns:
        if str(column.get("name", "")).lower() in names:
            return column["name"]
    return None


def _pick_value_column(columns: list[dict[str, Any]], exclude: set[str]) -> str | None:
    by_name = _pick_column(columns, VALUE_COLUMNS)
    if by_name:
        return by_name
    for column in columns:
        if (
            column.get("name") not in exclude
            and str(column.get("type", "")).lower() in NUMERIC_TYPES
        ):
            return column["name"]
    return None


# ---------------------------------------------------------------------------
# Quellen je Darstellungsart
# ---------------------------------------------------------------------------


def _tile_url(
    settings: LayerSettings,
    collection_id: str,
    item_id: str | None,
    params: dict[str, str],
) -> str:
    """Kachel-URL für titiler-pgstac.

    Pfade gelten für titiler-pgstac 1.x; bitte mit der eingesetzten Version
    abgleichen. ``{z}/{x}/{y}`` bleiben unkodiert, MapLibre ersetzt sie.
    """
    cid = quote(collection_id, safe="")
    base = f"{settings.tiler_url}/collections/{cid}"
    if item_id:
        base += f"/items/{quote(item_id, safe='')}"
    return (
        f"{base}/tiles/{settings.tile_matrix_set}/{{z}}/{{x}}/{{y}}?{urlencode(params)}"
    )


def _item_datetime(item: Mapping[str, Any]) -> str:
    props = item.get("properties", {})
    return str(props.get("datetime") or props.get("start_datetime") or "")


def _step_label(value: str, temporal_resolution: str | None) -> str:
    """Beschriftung eines Zeitschritts passend zur zeitlichen Auflösung."""
    if temporal_resolution == "P1Y":
        return value[:4]
    if temporal_resolution == "P1M":
        return value[:7]
    return value[:10]


def _raster_source(
    collection: Mapping[str, Any],
    items: list[Mapping[str, Any]],
    asset_key: str,
    render: Mapping[str, Any],
    value_range: tuple[float, float] | None,
    colormap: str,
    settings: LayerSettings,
) -> RasterSource:
    params: dict[str, str] = {"assets": asset_key, "colormap_name": colormap}
    if value_range:
        params["rescale"] = f"{value_range[0]:g},{value_range[1]:g}"
    for key in ("nodata", "resampling", "expression"):
        if key in render:
            params[key] = str(render[key])

    collection_id = collection["id"]
    dated = sorted((i for i in items if _item_datetime(i)), key=_item_datetime)
    dated = dated[-settings.max_time_steps :]  # die jüngsten Zeitschritte
    if not dated:
        # Keine Items bekannt: Mosaik über die ganze Collection.
        return RasterSource(tiles=[_tile_url(settings, collection_id, None, params)])

    resolution = collection.get("health:temporal_resolution")
    steps = [
        TimeStep(
            label=_step_label(_item_datetime(item), resolution),
            datetime=_item_datetime(item),
            tiles=[_tile_url(settings, collection_id, item["id"], params)],
        )
        for item in dated
    ]
    # Standard: der jüngste Zeitschritt.
    return RasterSource(
        tiles=steps[-1].tiles, time_steps=steps, selected_time_step=len(steps) - 1
    )


def _vector_source(
    asset: Mapping[str, Any], media: str | None, value_property: str | None
) -> VectorSource:
    if media not in ("geojson", "flatgeobuf"):
        raise NotDisplayableError(
            "Die Vektordaten liegen in einem Format vor, das die Karte nicht direkt "
            "lesen kann (unterstützt: GeoJSON, FlatGeobuf). Nutzen Sie den Download."
        )
    return VectorSource(
        url=_public_asset_url(asset["href"]),
        format=media,
        value_property=value_property,
    )


def _public_asset_url(href: str) -> str:
    public_base = os.getenv("ASSET_PUBLIC_URL", "").rstrip("/")
    if public_base and href.startswith("/data/public/"):
        return f"{public_base}/{href.removeprefix('/data/public/')}"
    return href


def _timeseries_source(
    collection: Mapping[str, Any],
    data: Mapping[str, Any],
    items: list[Mapping[str, Any]],
) -> TimeSeriesSource:
    if media_kind(data.get("type")) != "csv":
        raise NotDisplayableError("Die Zeitreihe liegt nicht als CSV vor.")
    locations = find_asset(collection, "locations", items)
    if not locations:
        raise NotDisplayableError(
            "Zur Zeitreihe fehlen die Geometrien der Raumeinheiten (Asset mit Rolle "
            "'locations'); sie kann daher nicht an der Karte angezeigt werden."
        )
    columns = _columns(data, collection)
    key = _pick_column(columns, KEY_COLUMNS)
    time_column = _pick_column(columns, TIME_COLUMNS)
    value_column = _pick_value_column(columns, {key, time_column} - {None})
    return TimeSeriesSource(
        data_url=_public_asset_url(data["href"]),
        locations_url=_public_asset_url(locations[1]["href"]),
        join_key=key,
        time_column=time_column,
        value_column=value_column,
    )


# ---------------------------------------------------------------------------
# Hauptfunktion
# ---------------------------------------------------------------------------


def derive_layer_spec(
    collection: Mapping[str, Any],
    items: list[Mapping[str, Any]] | None = None,
    settings: LayerSettings | None = None,
) -> LayerSpec:
    """Leitet aus einer Collection (und ihren Items) die Layer-Spezifikation ab.

    Args:
        collection: STAC Collection als Dict (z. B. von ``GET /collections/{id}``).
        items: Items der Collection; bei Rastern ergibt jedes Item einen Zeitschritt.
        settings: Einstellungen, Standard aus der Umgebung.

    Raises:
        NotDisplayableError: wenn der Datensatz nicht auf der Karte darstellbar ist.
    """
    settings = settings or LayerSettings.from_env()
    items = list(items or [])
    collection_id = collection["id"]
    title = collection.get("title") or collection_id

    found = find_asset(collection, "data", items)
    if not found:
        raise NotDisplayableError("Der Datensatz hat kein Daten-Asset (Rolle 'data').")
    asset_key, asset = found
    media = media_kind(asset.get("type"))
    kind = representation_kind(collection, media)

    info = band_info(asset)
    render = _first_render(collection, asset_key)
    value_range = _value_range(render, info)
    classes = _classes(info)
    source_name, license_label = _source_and_license(collection)
    colormap: str | None = _colormap(render)
    color: str | None = None

    if kind == "raster":
        if media not in ("cog", "geotiff"):
            raise NotDisplayableError("Das Raster liegt nicht als GeoTIFF/COG vor.")
        source: RasterSource | VectorSource | TimeSeriesSource = _raster_source(
            collection, items, asset_key, render, value_range, colormap, settings
        )
    elif kind == "vector":
        columns = _columns(asset, collection)
        key = _pick_column(columns, KEY_COLUMNS)
        value_property = _pick_value_column(columns, {key} if key else set())
        source = _vector_source(asset, media, value_property)
        if not classes and not value_range:
            # Nichts zum Einfärben: einfarbige Darstellung, keine Farbskala.
            colormap, color = None, SINGLE_COLOR
    else:
        source = _timeseries_source(collection, asset, items)
        if not value_range:
            colormap = None

    extent = collection.get("extent", {}).get("spatial", {}).get("bbox") or [None]
    return LayerSpec(
        layer_id=collection_id,
        collection_id=collection_id,
        title=title,
        kind=kind,
        source=source,
        opacity=settings.default_opacity,
        legend=Legend(
            title=render.get("title") or title,
            unit=info.get("unit"),
            range=value_range if not classes else None,
            classes=classes,
            colormap=None if classes else colormap,
            color=color,
            source=source_name,
            license=license_label,
        ),
        bbox=extent[0],
    )


def needs_items(collection: Mapping[str, Any]) -> bool:
    """Items lohnen sich nur bei Rastern mit mehreren Zeitschritten."""
    rep = collection.get("health:representation_type") or []
    return bool(rep) and rep[0] == "grid" and "health:temporal_resolution" in collection


REPRESENTATION = {"raster": "grid", "vector": "vector", "timeseries": "timeSeries"}


def layer_spec_payload(layer: LayerSpec) -> dict[str, Any]:
    """Layer-Spezifikation im Format von ``layer-spec.schema.json`` (Issue #2).

    ``source.url`` ist bei Rastern die Kachel-URL des angezeigten Zeitschritts;
    ``timesteps`` nennt alle Zeitschritte. Vektoren zeigen ``source.url`` direkt,
    Zeitreihen verbinden ``source.url`` (CSV) über ``join_column`` mit
    ``locations_url`` (GeoJSON).
    """
    source: dict[str, Any]
    timesteps: list[str] | None = None
    if isinstance(layer.source, RasterSource):
        source = {"url": layer.source.tiles[0]}
        if layer.source.time_steps:
            timesteps = [step.datetime for step in layer.source.time_steps]
            source["time_urls"] = {
                step.datetime: step.tiles[0] for step in layer.source.time_steps
            }
    elif isinstance(layer.source, VectorSource):
        source = {
            "url": layer.source.url,
            "format": layer.source.format,
            "value_property": layer.source.value_property,
        }
    else:
        source = {
            "url": layer.source.data_url,
            "locations_url": layer.source.locations_url,
            "join_column": layer.source.join_key,
            "time_column": layer.source.time_column,
            "value_column": layer.source.value_column,
        }
    legend = layer.legend
    return {
        "layer_id": layer.layer_id,
        "collection_id": layer.collection_id,
        "title": layer.title,
        "representation_type": REPRESENTATION[layer.kind],
        "source": source,
        "timesteps": timesteps,
        "opacity": layer.opacity,
        "legend": {
            "title": legend.title,
            "unit": legend.unit,
            "colormap": legend.colormap,
            "rescale": list(legend.range) if legend.range else None,
            "classes": [
                {"value": c.value, "name": c.label, "color_hint": c.color}
                for c in legend.classes
            ]
            if legend.classes
            else None,
            "source": legend.source,
            "license": legend.license,
        },
    }


def add_layer_event(layer: LayerSpec) -> dict[str, Any]:
    """SSE-Ereignis ``map_action`` mit ``add_layer`` (US-AGT-07, sse-events.schema)."""
    return {
        "event": "map_action",
        "data": {"action": "add_layer", "params": layer_spec_payload(layer)},
    }


def describe_for_model(layer: LayerSpec) -> str:
    """Kurzbeschreibung für das Sprachmodell, damit es die Anzeige bestätigen kann."""
    kinds = {"raster": "Raster", "vector": "Vektor", "timeseries": "Zeitreihe"}
    parts = [
        f"Ebene '{layer.title}' ({kinds[layer.kind]}) wird auf der Karte angezeigt."
    ]
    if isinstance(layer.source, RasterSource) and layer.source.time_steps:
        steps = layer.source.time_steps
        parts.append(
            f"{len(steps)} Zeitschritte ({steps[0].label} bis {steps[-1].label}), "
            f"angezeigt: {steps[-1].label}."
        )
    legend = layer.legend
    if legend.unit:
        parts.append(f"Einheit: {legend.unit}.")
    if legend.range:
        parts.append(f"Wertebereich: {legend.range[0]:g} bis {legend.range[1]:g}.")
    if legend.classes:
        parts.append(f"{len(legend.classes)} Klassen in der Legende.")
    if isinstance(layer.source, TimeSeriesSource):
        parts.append("Ein Klick auf eine Fläche zeigt den Verlauf als Diagramm.")
    return " ".join(parts)

"""Deterministische Grounding-Prüfung der Agentenantworten (US-AGT-04, Risiko R4).

Ziel: Jede Collection-ID, jeder Titel und jede URL einer Antwort stammt aus
einem Tool-Ergebnis desselben Gesprächs. Alles andere wird entfernt, und die
Antwort wird markiert.

Die Prüfung arbeitet ohne Sprachmodell, nur mit festen Regeln. Sie ist damit
nachvollziehbar, testbar und kann nicht selbst „halluzinieren“.

Wie es funktioniert:

1. :class:`Evidence` sammelt aus allen Tool-Ergebnissen des Gesprächs die
   belegten Collection-IDs (mit Titel), Item-IDs, URLs und ID-artigen Wörter.
2. :func:`ground_answer` prüft den Antworttext:

   * **Marker** ``[[collection-id]]``: Das Sprachmodell soll Datensätze nur so
     nennen (Anweisung im System-Prompt). Belegte Marker werden durch den
     Titel aus dem Katalog ersetzt; das Modell schreibt Titel also nie selbst.
     Unbelegte Marker werden entfernt.
   * **URLs** (auch in Markdown-Links): Unbelegte URLs werden entfernt.
   * **ID-artige Wörter** (z. B. ``eea-pm25-annual-mean`` oder in
     Backticks): Unbelegte werden entfernt.

3. :func:`grounding_node` ist der LangGraph-Knoten, der die letzte Antwort
   prüft und ersetzt. Er kommt im Graphen direkt vor ``END``.

Grenze: Titel, die das Modell trotz Anweisung frei in den Text schreibt,
lassen sich nicht sicher erkennen. Dagegen helfen die Marker-Anweisung im
System-Prompt und die Fallenfragen im Testfragenkatalog.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

# ---------------------------------------------------------------------------
# Muster und Texte
# ---------------------------------------------------------------------------

# Marker, mit dem das Modell einen Datensatz nennt: [[eea-pm25-annual-mean]]
MARKER_RE = re.compile(r"\[\[\s*([A-Za-z0-9][\w.-]*)\s*\]\]")

# Markdown-Link: [Text](https://…)
MD_LINK_RE = re.compile(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)")

# Freistehende URL. Schließende Satzzeichen werden später abgeschnitten.
URL_RE = re.compile(r"https?://[^\s<>()\[\]\"'„“”»«]+")

# ID-artiges Wort: Kleinbuchstaben/Ziffern mit mindestens zwei Bindestrichen
# (also drei Teilen), wie unsere Collection-IDs. Davor und danach darf kein
# Teil einer URL oder eines Pfads stehen.
ID_TOKEN_RE = re.compile(r"(?<![\w/.-])([a-z0-9]+(?:-[a-z0-9]+){2,})(?![\w/-])")

# Wort in Backticks, z. B. `osm-hospitals-nrw`.
BACKTICK_RE = re.compile(r"`([a-z0-9][a-z0-9._-]*)`")

# Satzzeichen, die beim Erkennen einer URL am Ende nicht dazugehören.
_TRAILING = ".,;:!?)»“”'\""

PLACEHOLDER = {"de": "[nicht im Katalog]", "en": "[not in catalogue]"}
LINK_REMOVED = {"de": "[Link entfernt]", "en": "[link removed]"}
NOTE = {
    "de": (
        "Hinweis: Einige Angaben ließen sich nicht im Katalog belegen und "
        "wurden entfernt."
    ),
    "en": (
        "Note: Some details could not be verified in the catalogue and were removed."
    ),
}


def normalize_url(url: str) -> str:
    """Vergleichbare Form einer URL: ohne Satzzeichen am Ende und ohne ``/`` am Ende.

    Schema und Host sind in URLs nicht von Groß-/Kleinschreibung abhängig,
    der Pfad schon. Deshalb wird nur der vordere Teil kleingeschrieben.
    """
    url = url.strip().rstrip(_TRAILING)
    match = re.match(r"(https?://[^/?#]+)(.*)", url, flags=re.IGNORECASE)
    if match:
        url = match.group(1).lower() + match.group(2)
    return url.rstrip("/")


def _has_letter(token: str) -> bool:
    """Daten wie 2020-01-01 sind keine IDs: IDs enthalten einen Buchstaben."""
    return any(ch.isalpha() for ch in token)


# ---------------------------------------------------------------------------
# Belege aus Tool-Ergebnissen
# ---------------------------------------------------------------------------


@dataclass
class Evidence:
    """Alles, was die Tools in diesem Gespräch tatsächlich geliefert haben."""

    # Collection-ID -> Titel (leer, wenn das Tool keinen Titel lieferte)
    collections: dict[str, str] = field(default_factory=dict)
    item_ids: set[str] = field(default_factory=set)
    # normalisierte URLs
    urls: set[str] = field(default_factory=set)
    # ID-artige Wörter aus beliebigen Textwerten (z. B. Lizenzkennungen)
    tokens: set[str] = field(default_factory=set)

    # -- Sammeln ------------------------------------------------------------

    def add_tool_output(self, data: Any) -> None:
        """Nimmt ein Tool-Ergebnis auf (dict, list, JSON-String oder Text)."""
        if isinstance(data, str):
            parsed = _try_json(data)
            if parsed is None:
                self._add_text(data)
                return
            data = parsed
        self._walk(data)

    def _walk(self, node: Any) -> None:
        """Läuft rekursiv durch JSON und sammelt IDs, Titel und URLs."""
        if isinstance(node, Mapping):
            kind = node.get("type")
            node_id = node.get("id")
            if isinstance(node_id, str):
                if kind == "Collection":
                    title = node.get("title")
                    # Einen vorhandenen Titel nicht durch einen leeren überschreiben.
                    if isinstance(title, str) and title:
                        self.collections[node_id] = title
                    else:
                        self.collections.setdefault(node_id, "")
                elif kind == "Feature":
                    self.item_ids.add(node_id)
                    # Items verweisen auf ihre Collection; die ist damit belegt.
                    parent = node.get("collection")
                    if isinstance(parent, str):
                        self.collections.setdefault(parent, "")
            for value in node.values():
                self._walk(value)
        elif isinstance(node, (list, tuple)):
            for value in node:
                self._walk(value)
        elif isinstance(node, str):
            self._add_text(node)

    def _add_text(self, text: str) -> None:
        """Sammelt URLs und ID-artige Wörter aus einem Textwert."""
        for url in URL_RE.findall(text):
            self.urls.add(normalize_url(url))
        for token in ID_TOKEN_RE.findall(text):
            self.tokens.add(token)
        stripped = text.strip()
        # Ein ganzer Wert wie "eea-pm25-annual-mean" oder "dl-de/by-2-0"
        if stripped and " " not in stripped and len(stripped) <= 120:
            self.tokens.add(stripped)

    @classmethod
    def from_messages(cls, messages: Iterable[Any]) -> Evidence:
        """Sammelt Belege aus allen Tool-Nachrichten eines Gesprächs.

        Funktioniert mit LangChain-Nachrichten (``ToolMessage``) und mit
        einfachen Dicts (``{"role": "tool", "content": …}``).
        """
        evidence = cls()
        for message in messages:
            if _message_type(message) != "tool":
                continue
            evidence.add_tool_output(_get(message, "content"))
            # Bei response_format="content_and_artifact" liegt das vollständige
            # Ergebnis im Artefakt, der Inhalt ist nur eine Kurzfassung.
            artifact = _get(message, "artifact")
            if artifact is not None:
                evidence.add_tool_output(artifact)
        return evidence

    # -- Prüfen -------------------------------------------------------------

    def has_url(self, url: str) -> bool:
        return normalize_url(url) in self.urls

    def knows_token(self, token: str) -> bool:
        return (
            token in self.collections or token in self.item_ids or token in self.tokens
        )


def _try_json(text: str) -> Any | None:
    text = text.strip()
    if not text or text[0] not in "[{":
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def _get(message: Any, key: str, default: Any = None) -> Any:
    """Liest ein Feld aus einer LangChain-Nachricht oder einem Dict."""
    if isinstance(message, Mapping):
        return message.get(key, default)
    return getattr(message, key, default)


def _message_type(message: Any) -> str | None:
    """``ai``, ``tool``, ``human`` … für LangChain-Nachrichten und Dicts."""
    kind = _get(message, "type") or _get(message, "role")
    if kind == "assistant":
        return "ai"
    return kind


# ---------------------------------------------------------------------------
# Prüfung einer Antwort
# ---------------------------------------------------------------------------


@dataclass
class Removal:
    """Eine entfernte Angabe; für Logs, Tests und die Anzeige in der Web-App."""

    kind: str  # "marker", "url" oder "id"
    value: str


@dataclass
class GroundingResult:
    text: str
    # Collections, auf denen die Antwort beruht (für US-WEB-03), mit Katalogtitel
    citations: list[dict[str, str]]
    removed: list[Removal]

    @property
    def grounded(self) -> bool:
        """True, wenn nichts entfernt werden musste."""
        return not self.removed

    def as_dict(self) -> dict[str, Any]:
        """Zusammenfassung für den Graph-Zustand und das ``done``-Ereignis."""
        return {
            "grounded": self.grounded,
            "removed": [asdict(r) for r in self.removed],
            "citations": self.citations,
        }


def ground_answer(
    text: str,
    evidence: Evidence,
    *,
    lang: str = "de",
    append_note: bool = True,
    keep_markers: bool = False,
) -> GroundingResult:
    """Prüft einen Antworttext gegen die Belege und entfernt Unbelegtes.

    Args:
        text: Antwort des Sprachmodells (Markdown).
        evidence: Belege aus den Tool-Ergebnissen dieses Gesprächs.
        lang: Sprache der Antwort für Platzhalter und Hinweis (``de``/``en``).
        append_note: Bei Entfernungen einen Hinweis an die Antwort anhängen.
        keep_markers: Belegte Marker ``[[id]]`` stehen lassen, statt sie durch
            den Katalogtitel zu ersetzen (die Web-App zeigt dann den Titel).
    """
    lang = lang if lang in PLACEHOLDER else "de"
    removed: list[Removal] = []
    citations: dict[str, str] = {}

    # 1. Marker [[id]] durch Katalogtitel ersetzen oder entfernen.
    def replace_marker(match: re.Match[str]) -> str:
        cid = match.group(1)
        if cid in evidence.collections:
            title = evidence.collections[cid] or cid
            citations[cid] = title
            return f"[[{cid}]]" if keep_markers else title
        removed.append(Removal("marker", cid))
        return PLACEHOLDER[lang]

    text = MARKER_RE.sub(replace_marker, text)

    # 2. Markdown-Links: Text behalten, unbelegte URL entfernen.
    def replace_md_link(match: re.Match[str]) -> str:
        label, url = match.group(1), match.group(2)
        if evidence.has_url(url):
            return match.group(0)
        removed.append(Removal("url", url))
        return f"{label} {LINK_REMOVED[lang]}"

    text = MD_LINK_RE.sub(replace_md_link, text)

    # 3. Freistehende URLs.
    def replace_url(match: re.Match[str]) -> str:
        raw = match.group(0)
        url = raw.rstrip(_TRAILING)
        tail = raw[len(url) :]  # abgeschnittene Satzzeichen wieder anhängen
        if evidence.has_url(url):
            return raw
        removed.append(Removal("url", url))
        return LINK_REMOVED[lang] + tail

    text = URL_RE.sub(replace_url, text)

    # 4. ID-artige Wörter (mit und ohne Backticks).
    def check_token(token: str) -> bool:
        """True, wenn das Wort belegt ist oder gar keine ID sein kann."""
        if not _has_letter(token) or evidence.knows_token(token):
            if token in evidence.collections:
                citations.setdefault(token, evidence.collections[token] or token)
            return True
        removed.append(Removal("id", token))
        return False

    def replace_backtick(match: re.Match[str]) -> str:
        token = match.group(1)
        if "-" not in token and "_" not in token:
            return match.group(0)  # normales Wort in Backticks, keine ID
        return match.group(0) if check_token(token) else PLACEHOLDER[lang]

    text = BACKTICK_RE.sub(replace_backtick, text)

    def replace_id(match: re.Match[str]) -> str:
        token = match.group(1)
        return token if check_token(token) else PLACEHOLDER[lang]

    text = ID_TOKEN_RE.sub(replace_id, text)

    if removed and append_note:
        text = f"{text.rstrip()}\n\n_{NOTE[lang]}_"

    return GroundingResult(
        text=text,
        citations=[{"id": cid, "title": title} for cid, title in citations.items()],
        removed=removed,
    )


# ---------------------------------------------------------------------------
# LangGraph-Knoten
# ---------------------------------------------------------------------------


def _last_answer_index(messages: Sequence[Any]) -> int | None:
    """Index der letzten KI-Nachricht ohne offene Tool-Aufrufe (= finale Antwort)."""
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if _message_type(message) == "ai" and not _get(message, "tool_calls"):
            return index
    return None


def _text_of(message: Any) -> str:
    """Textinhalt einer Nachricht; Inhaltsblöcke werden zusammengefügt."""
    content = _get(message, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, Mapping) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        return "".join(parts)
    return str(content)


def _with_content(message: Any, text: str) -> Any:
    """Kopie der Nachricht mit neuem Text und gleicher ID.

    Bei gleicher ``id`` ersetzt der ``add_messages``-Reducer von LangGraph die
    alte Nachricht, statt eine neue anzuhängen.
    """
    if hasattr(message, "model_copy"):  # LangChain-Nachricht (Pydantic v2)
        return message.model_copy(update={"content": text})
    if isinstance(message, Mapping):
        return {**message, "content": text}
    raise TypeError(f"Unbekannter Nachrichtentyp: {type(message).__name__}")


def grounding_node(state: Mapping[str, Any]) -> dict[str, Any]:
    """LangGraph-Knoten: prüft die finale Antwort und ersetzt sie.

    Erwartete Schlüssel im Zustand:

    * ``messages``: Gesprächsverlauf (mit ``add_messages``-Reducer)
    * ``lang`` (optional): Sprache der Frage, ``de`` oder ``en``

    Rückgabe (Teil-Update des Zustands):

    * ``messages``: geprüfte Antwort mit derselben ID wie das Original
    * ``grounding``: Ergebnis für das ``done``-Ereignis (siehe
      :meth:`GroundingResult.as_dict`)
    """
    messages = list(state.get("messages", []))
    index = _last_answer_index(messages)
    if index is None:
        return {}

    # Nur Tool-Ergebnisse zählen als Beleg, nicht frühere Antworten des Modells.
    evidence = Evidence.from_messages(messages)
    answer = messages[index]
    result = ground_answer(_text_of(answer), evidence, lang=state.get("lang", "de"))

    update: dict[str, Any] = {"grounding": result.as_dict()}
    if not result.grounded or result.text != _text_of(answer):
        update["messages"] = [_with_content(answer, result.text)]
    return update

"""Grobe Spracherkennung für Fragen und Antworten (Pflichtenheft 5.3, #59).

Der Agent antwortet in der Sprache der Frage, unabhängig von der Sprache der
Oberfläche. Gezählt werden häufige Funktionswörter; Titel, Collection-IDs und
Zahlen spielen keine Rolle. Wörter, die es in beiden Sprachen gibt (in, an, was,
so), zählen nicht.
"""

from __future__ import annotations

import re

GERMAN_WORDS = frozenset(
    "der die das und ist nicht für mit ich es gibt keine kein zu im den dem ein "
    "eine auf von datensätze datensatz daten werden sind auch oder wurde welche "
    "welcher wo zeig zeige mir nur gib habe".split()
)
ENGLISH_WORDS = frozenset(
    "the and is not for with there are no to of on from datasets dataset data be "
    "or this that which where what show me only any available give have".split()
)
_WORD_RE = re.compile(r"[a-zäöüß]+")


def detect_language(text: str) -> str | None:
    """``de``, ``en`` oder ``None``, wenn die Sprache nicht eindeutig ist."""
    words = _WORD_RE.findall(text.lower())
    de = sum(w in GERMAN_WORDS for w in words)
    en = sum(w in ENGLISH_WORDS for w in words)
    if de == en:
        return None
    return "de" if de > en else "en"

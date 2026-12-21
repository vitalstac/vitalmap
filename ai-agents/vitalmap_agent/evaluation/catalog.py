"""Laden und Plausibilitätsprüfung des Testfragenkatalogs (eval/testfragen.yaml)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

CATEGORIES = {"raeumlich", "zeitlich", "thematisch", "kombiniert", "falle"}
LANGUAGES = {"de", "en"}


@dataclass
class Catalog:
    questions: list[dict[str, Any]]
    known_ids: set[str]
    places: dict[str, list[float]]
    min_passed: int
    # Englische Fragen (#59), getrennt gezählt, damit die Abnahme oben
    # (12 von 15) unverändert bleibt.
    questions_en: list[dict[str, Any]] = field(default_factory=list)
    min_passed_en: int = 0

    def for_lang(self, lang: str) -> tuple[list[dict[str, Any]], int]:
        """Fragen und Mindestzahl richtiger Antworten für eine Sprache."""
        if lang == "en":
            return self.questions_en, self.min_passed_en
        return self.questions, self.min_passed


def _check_question(
    q: dict[str, Any], lang: str, known: set[str], places: dict[str, list[float]]
) -> None:
    if q["kategorie"] not in CATEGORIES:
        raise ValueError(f"{q['id']}: unbekannte Kategorie {q['kategorie']!r}")
    if q.get("lang", "de") != lang:
        raise ValueError(f"{q['id']}: 'lang' muss {lang!r} sein")
    expected = q.get("erwartet") or {}
    if "bbox" in expected and expected["bbox"] not in places:
        raise ValueError(f"{q['id']}: Ort {expected['bbox']!r} fehlt unter 'orte'")
    unknown = set(expected.get("collections_enthalten", [])) - known
    if unknown:
        raise ValueError(f"{q['id']}: unbekannte Collections {sorted(unknown)}")
    if (q["kategorie"] == "falle") != bool(expected.get("keine_treffer")):
        raise ValueError(f"{q['id']}: Fallenfragen brauchen 'keine_treffer: true'")


def load_catalog(path: str | Path) -> Catalog:
    """Lädt den Katalog und prüft ihn auf Tippfehler, bevor Fragen gestellt werden."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    known = set(data["katalog_ids"])
    places = {k: [float(v) for v in bbox] for k, bbox in data["orte"].items()}
    questions = data["fragen"]
    questions_en = data.get("fragen_en") or []

    ids = [q["id"] for q in questions + questions_en]
    if len(ids) != len(set(ids)):
        raise ValueError("Frage-IDs sind nicht eindeutig.")
    for q in questions:
        _check_question(q, "de", known, places)
    for q in questions_en:
        _check_question(q, "en", known, places)
    return Catalog(
        questions,
        known,
        places,
        int(data.get("min_bestanden", 12)),
        questions_en,
        int(data.get("min_bestanden_en", len(questions_en))),
    )

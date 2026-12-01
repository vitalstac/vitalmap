"""
Berechnet Median und 90. Perzentil für:
* Zeit bis zum ersten SSE-Ereignis (≤ 5 s),
* Zeit bis zum ersten Text-Token,
* Gesamtzeit bis ``done`` (typisch ≤ 30 s bei uniGPT, keine Anfrage > 60 s).
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

MAX_FIRST_EVENT_S = 5.0
MAX_TYPICAL_DONE_S = 30.0
MAX_TIMEOUT_S = 60.0


@dataclass(frozen=True)
class LatencySample:
    """Messergebnis einer einzelnen Testfrage."""

    id: str
    category: str
    question: str
    t_first_event: float | None
    t_first_token: float | None
    t_done: float | None
    timed_out: bool = False
    error: str | None = None


@dataclass(frozen=True)
class LatencySummary:
    """Kennzahlen und Bewertung gegen Abschnitt 5.1."""

    count: int
    first_event_median: float | None
    first_event_p90: float | None
    first_event_max: float | None
    first_token_median: float | None
    first_token_p90: float | None
    done_median: float | None
    done_p90: float | None
    done_max: float | None
    timeouts: int
    errors: int
    local_mode: bool
    passed: bool
    failures: tuple[str, ...]


def percentile(values: list[float], p: float) -> float | None:
    """Berechnet das p-te Perzentil (0 <= p <= 100)."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (p / 100.0) * (len(ordered) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return ordered[low]
    weight = rank - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def summarize(
    samples: list[LatencySample], *, local_mode: bool = False
) -> LatencySummary:
    """Fasst die Messwerte zusammen und prüft die Kriterien aus Abschnitt 5.1."""
    first_events = [
        s.t_first_event for s in samples if s.t_first_event is not None
    ]
    first_tokens = [
        s.t_first_token for s in samples if s.t_first_token is not None
    ]
    dones = [s.t_done for s in samples if s.t_done is not None]
    timeouts = sum(1 for s in samples if s.timed_out)
    errors = sum(1 for s in samples if s.error is not None)

    fe_median = percentile(first_events, 50)
    fe_p90 = percentile(first_events, 90)
    fe_max = max(first_events) if first_events else None

    ft_median = percentile(first_tokens, 50)
    ft_p90 = percentile(first_tokens, 90)

    done_median = percentile(dones, 50)
    done_p90 = percentile(dones, 90)
    done_max = max(dones) if dones else None

    failures: list[str] = []
    if not samples:
        failures.append("Keine Messwerte vorhanden")
    if timeouts > 0:
        failures.append(f"{timeouts} Anfragen liefen in den 60-s-Timeout")
    if errors > 0:
        failures.append(f"{errors} Anfragen endeten mit Fehler")
    if fe_max is not None and fe_max > MAX_FIRST_EVENT_S:
        failures.append(
            f"Erstes Ereignis > {MAX_FIRST_EVENT_S:.0f} s (Max: {fe_max:.2f} s)"
        )
    if not local_mode and done_median is not None and done_median > MAX_TYPICAL_DONE_S:
        failures.append(
            f"Typische Antwortzeit (Median) > {MAX_TYPICAL_DONE_S:.0f} s "
            f"({done_median:.2f} s)"
        )
    if done_max is not None and done_max > MAX_TIMEOUT_S:
        failures.append(
            f"Antwortzeit > {MAX_TIMEOUT_S:.0f} s (Max: {done_max:.2f} s)"
        )

    return LatencySummary(
        count=len(samples),
        first_event_median=fe_median,
        first_event_p90=fe_p90,
        first_event_max=fe_max,
        first_token_median=ft_median,
        first_token_p90=ft_p90,
        done_median=done_median,
        done_p90=done_p90,
        done_max=done_max,
        timeouts=timeouts,
        errors=errors,
        local_mode=local_mode,
        passed=not failures,
        failures=tuple(failures),
    )


def _fmt(value: float | None) -> str:
    return f"{value:.2f}" if value is not None else "–"


def to_markdown(
    samples: list[LatencySample],
    summary: LatencySummary,
    *,
    label: str,
    browser: str,
    hardware: str,
    run_date: date | None = None,
) -> str:
    """Erzeugt den Markdown-Bericht für ``eval/results/``."""
    day = (run_date or date.today()).isoformat()
    mode = "lokal (Ollama, ohne 30-s-Grenze)" if summary.local_mode else "uniGPT"
    status = "**ja**" if summary.passed else "**nein**"

    lines = [
        f"# Antwortzeiten (Playwright) – {day} – {label}",
        "",
        f"* Modus: {mode}",
        f"* Browser: `{browser}`",
        f"* Messgerät (Referenzhardware): {hardware}",
        f"* Fragen: {summary.count} | Timeouts: {summary.timeouts} | "
        f"Fehler: {summary.errors}",
        f"* Vorgaben aus Abschnitt 5.1 erfüllt: {status}",
    ]
    if summary.failures:
        lines.append("* Abweichungen: " + "; ".join(summary.failures))

    lines.extend(
        [
            "",
            "## Zusammenfassung (Sekunden)",
            "",
            "| Kennzahl | Median | 90. Perzentil | Max | Vorgabe |",
            "| --- | ---: | ---: | ---: | --- |",
            f"| Erstes Ereignis (TTFT) | {_fmt(summary.first_event_median)} | "
            f"{_fmt(summary.first_event_p90)} | {_fmt(summary.first_event_max)} | "
            f"≤ {MAX_FIRST_EVENT_S:.0f} s |",
            f"| Erstes Text-Token | {_fmt(summary.first_token_median)} | "
            f"{_fmt(summary.first_token_p90)} | – | – |",
            f"| Gesamtzeit bis `done` | {_fmt(summary.done_median)} | "
            f"{_fmt(summary.done_p90)} | {_fmt(summary.done_max)} | "
            + (
                f"≤ {MAX_TIMEOUT_S:.0f} s (lokal)"
                if summary.local_mode
                else f"Median ≤ {MAX_TYPICAL_DONE_S:.0f} s, Max ≤ {MAX_TIMEOUT_S:.0f} s"
            )
            + " |",
            "",
            "## Einzelergebnisse",
            "",
            "| ID | Kategorie | Erstes Ereignis (s) | Erstes Token (s) | "
            "Bis `done` (s) | Status |",
            "| --- | --- | ---: | ---: | ---: | --- |",
        ]
    )

    for s in samples:
        if s.timed_out:
            row_status = "TIMEOUT"
        elif s.error:
            row_status = f"Fehler: {s.error}"
        else:
            row_status = "ok"
        lines.append(
            f"| {s.id} | {s.category} | {_fmt(s.t_first_event)} | "
            f"{_fmt(s.t_first_token)} | {_fmt(s.t_done)} | {row_status} |"
        )
    return "\n".join(lines) + "\n"


def to_json(
    samples: list[LatencySample],
    summary: LatencySummary,
    *,
    label: str,
    browser: str,
    hardware: str,
    run_date: date | None = None,
) -> str:
    """Erzeugt den JSON-Bericht für ``eval/results/``."""
    payload: dict[str, Any] = {
        "date": (run_date or date.today()).isoformat(),
        "label": label,
        "browser": browser,
        "hardware": hardware,
        "summary": asdict(summary),
        "samples": [asdict(s) for s in samples],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
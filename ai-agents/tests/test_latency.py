"""Offline-Unit-Tests für die Antwortzeiten-Auswertung (Issue #9)."""

import json
from datetime import date

import pytest

from vitalmap_agent.evaluation.latency import (
    LatencySample,
    percentile,
    summarize,
    to_json,
    to_markdown,
)


def sample(
    qid: str,
    *,
    first_event: float | None = 0.2,
    first_token: float | None = 1.5,
    done: float | None = 4.0,
    timed_out: bool = False,
    error: str | None = None,
) -> LatencySample:
    return LatencySample(
        id=qid,
        category="test",
        question="Frage?",
        t_first_event=first_event,
        t_first_token=first_token,
        t_done=done,
        timed_out=timed_out,
        error=error,
    )


def test_percentile_grundfaelle():
    assert percentile([], 50) is None
    assert percentile([3.0], 90) == 3.0
    assert percentile([1.0, 2.0, 3.0, 4.0, 5.0], 50) == 3.0
    assert percentile([1.0, 2.0, 3.0, 4.0, 5.0], 90) == pytest.approx(4.6)


def test_alle_vorgaben_erfuellt():
    samples = [sample(f"Q{i}", first_event=0.3, done=2.0 + i) for i in range(5)]
    summary = summarize(samples)
    assert summary.passed
    assert summary.failures == ()
    assert summary.done_median == 4.0
    assert summary.done_p90 == pytest.approx(5.6)


def test_erstes_ereignis_ueber_5s_schlaegt_fehl():
    samples = [sample("Q1", first_event=5.4, done=8.0)]
    summary = summarize(samples)
    assert not summary.passed
    assert any("Erstes Ereignis" in msg for msg in summary.failures)


def test_median_ueber_30s_nur_bei_unigpt_fehler():
    samples = [sample("Q1", done=35.0), sample("Q2", done=40.0)]
    assert not summarize(samples, local_mode=False).passed
    assert summarize(samples, local_mode=True).passed


def test_timeout_schlaegt_immer_fehl():
    samples = [sample("Q1", done=None, timed_out=True)]
    summary = summarize(samples, local_mode=True)
    assert not summary.passed
    assert summary.timeouts == 1


def test_markdown_und_json_enthalten_hardware_und_kennzahlen():
    samples = [sample("R1", first_event=0.1, first_token=1.2, done=3.4)]
    summary = summarize(samples)
    md = to_markdown(
        samples,
        summary,
        label="unigpt",
        browser="chromium",
        hardware="Windows 11, 16 GB RAM",
        run_date=date(2026, 12, 1),
    )
    assert "Windows 11, 16 GB RAM" in md
    assert "Median" in md and "90. Perzentil" in md
    assert "| R1 |" in md

    raw = to_json(
        samples,
        summary,
        label="unigpt",
        browser="chromium",
        hardware="Windows 11, 16 GB RAM",
        run_date=date(2026, 12, 1),
    )
    parsed = json.loads(raw)
    assert parsed["summary"]["passed"] is True
    assert parsed["samples"][0]["id"] == "R1"

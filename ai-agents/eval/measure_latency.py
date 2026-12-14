"""
Prüft die Vorgaben aus Pflichtenheft Abschnitt 5.1:
* Erstes SSE-Ereignis (TTFT) <= 5 s
* Typische Frage (Median bis ``done``) <= 30 s (entfällt bei ``--local``)
* Keine Anfrage > 60 s (Timeout)

Aufruf (im Ordner ``ai-agents/``, laufender Agent auf Port 8000)::

    python eval/measure_latency.py --label unigpt
    python eval/measure_latency.py --local --label ollama-qwen3-4b
    python eval/measure_latency.py --browser firefox --label unigpt
"""

from __future__ import annotations

import argparse
import platform
import sys
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from vitalmap_agent.evaluation.latency import (  # noqa: E402
    MAX_TIMEOUT_S,
    LatencySample,
    summarize,
    to_json,
    to_markdown,
)
from vitalmap_agent.evaluation.sse import NEUTRAL_CONTEXT  # noqa: E402

HERE = Path(__file__).resolve().parent
APP_ORIGIN = "http://127.0.0.1:8000/_bench"

MEASURE_HTML = """<!doctype html>
<html lang="de">
<head><meta charset="utf-8"><title>VitalMap Latency Benchmark</title></head>
<body>
<script>
window.measureQuestion = async (url, payload, timeoutMs) => {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const start = performance.now();
  let tFirstEvent = null;
  let tFirstToken = null;
  let tDone = null;
  let timedOut = false;
  let error = null;

  try {
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    if (!response.ok) {
      return {
        t_first_event: null,
        t_first_token: null,
        t_done: null,
        timed_out: false,
        error: `HTTP ${response.status}`,
      };
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";
    let currentEvent = null;

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split(/\\r?\\n/);
      buffer = lines.pop() || "";

      for (const line of lines) {
        if (line.startsWith("event:")) {
          currentEvent = line.slice(6).trim();
          const elapsed = (performance.now() - start) / 1000.0;
          if (tFirstEvent === null) tFirstEvent = elapsed;
          if (currentEvent === "token" && tFirstToken === null) {
            tFirstToken = elapsed;
          }
          if (currentEvent === "done") {
            tDone = elapsed;
          }
        } else if (line.startsWith("data:") && currentEvent === "error") {
          try {
            const parsed = JSON.parse(line.slice(5).trim());
            error = parsed.code || parsed.message || "error";
            if (parsed.code === "TIMEOUT") timedOut = true;
          } catch {
            error = "error";
          }
        }
      }
    }
    if (tDone === null && !error) {
      tDone = (performance.now() - start) / 1000.0;
    }
  } catch (err) {
    if (err && err.name === "AbortError") {
      timedOut = true;
    } else {
      error = String(err);
    }
  } finally {
    clearTimeout(timer);
  }

  return {
    t_first_event: tFirstEvent,
    t_first_token: tFirstToken,
    t_done: tDone,
    timed_out: timedOut,
    error,
  };
};
</script>
</body>
</html>
"""


def load_questions(path: Path) -> list[dict[str, str]]:
    """Liest die Testfragen aus ``eval/testfragen.yaml``."""
    raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        items = next(
            (
                v
                for v in raw.values()
                if isinstance(v, list) and v and isinstance(v[0], dict)
            ),
            [],
        )
    else:
        items = raw

    questions: list[dict[str, str]] = []
    for item in items:
        questions.append(
            {
                "id": str(item["id"]),
                "category": str(item.get("category") or item.get("kategorie", "")),
                "question": str(item.get("question") or item["frage"]),
            }
        )
    return questions


def default_hardware() -> str:
    cpu = platform.processor() or platform.machine()
    return f"{platform.system()} {platform.release()} ({cpu})"


def run_benchmark(
    *,
    url: str,
    browser_name: str,
    questions: list[dict[str, str]],
    timeout_s: float,
) -> list[LatencySample]:
    from playwright.sync_api import sync_playwright

    samples: list[LatencySample] = []
    with sync_playwright() as pw:
        browser_type = getattr(pw, browser_name)
        browser = browser_type.launch(headless=True)
        page = browser.new_page()
        page.route(
            APP_ORIGIN,
            lambda route: route.fulfill(
                status=200, content_type="text/html", body=MEASURE_HTML
            ),
        )
        page.goto(APP_ORIGIN)

        for entry in questions:
            payload = {
                "session_id": f"bench-{entry['id']}-{uuid.uuid4().hex[:8]}",
                "message": entry["question"],
                "lang": "de",
                "context": NEUTRAL_CONTEXT,
            }
            print(f"[{entry['id']}] {entry['question']}", flush=True)
            result = page.evaluate(
                "([u, p, t]) => window.measureQuestion(u, p, t)",
                [url, payload, int(timeout_s * 1000)],
            )
            sample = LatencySample(
                id=entry["id"],
                category=entry["category"],
                question=entry["question"],
                t_first_event=result["t_first_event"],
                t_first_token=result["t_first_token"],
                t_done=result["t_done"],
                timed_out=bool(result["timed_out"]),
                error=result["error"],
            )
            samples.append(sample)
            fe = f"{sample.t_first_event:.2f}s" if sample.t_first_event else "–"
            dn = f"{sample.t_done:.2f}s" if sample.t_done else "–"
            status = "TIMEOUT" if sample.timed_out else (sample.error or "ok")
            print(f"  -> TTFT={fe}, done={dn}, status={status}", flush=True)

        browser.close()
    return samples


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--url",
        default="http://127.0.0.1:8000/api/agent/chat",
        help="SSE-Endpunkt des Agenten",
    )
    parser.add_argument(
        "--browser",
        default="chromium",
        choices=("chromium", "firefox", "webkit"),
        help="Playwright-Browser",
    )
    parser.add_argument(
        "--local",
        action="store_true",
        help="Lokales Modell (Ollama): 30-s-Grenze fuer Median deaktivieren",
    )
    parser.add_argument("--label", default="", help="Bezeichnung fuer den Bericht")
    parser.add_argument(
        "--hardware",
        default=default_hardware(),
        help="Beschreibung der Referenzhardware fuer den Bericht",
    )
    parser.add_argument(
        "--questions",
        default=str(HERE / "testfragen.yaml"),
        help="Pfad zur testfragen.yaml",
    )
    parser.add_argument("--no-report", action="store_true")
    args = parser.parse_args()

    label = args.label or ("local" if args.local else "unigpt")
    questions = load_questions(Path(args.questions))
    samples = run_benchmark(
        url=args.url,
        browser_name=args.browser,
        questions=questions,
        timeout_s=MAX_TIMEOUT_S,
    )
    summary = summarize(samples, local_mode=args.local)

    md = to_markdown(
        samples,
        summary,
        label=label,
        browser=args.browser,
        hardware=args.hardware,
    )
    print("\n" + md)

    if not args.no_report:
        day = date.today().isoformat()
        stem = f"latency_{day}_{label}_{args.browser}"
        out_dir = HERE / "results"
        out_dir.mkdir(exist_ok=True)
        md_path = out_dir / f"{stem}.md"
        json_path = out_dir / f"{stem}.json"
        md_path.write_text(md, encoding="utf-8")
        json_path.write_text(
            to_json(
                samples,
                summary,
                label=label,
                browser=args.browser,
                hardware=args.hardware,
            ),
            encoding="utf-8",
        )
        print(f"Berichte gespeichert: {md_path} und {json_path}")

    return 0 if summary.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())

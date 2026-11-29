"""Startet Demo-Katalog und Agenten und stellt Beispielfragen im Terminal.

Voraussetzung: uniGPT-Schlüssel in der ``.env`` (siehe README, „uniGPT anbinden“).

Aufruf (im Ordner ``ai-agents/``)::

    python demo/run_demo.py                 # fünf Beispielfragen
    python demo/run_demo.py --praesentation # Vorführmodus (auch per Doppelklick)
    python demo/run_demo.py --dialog        # eigene Fragen eintippen
    python demo/run_demo.py --testfragen    # alle 15 Fragen des Testkatalogs
    python demo/run_demo.py --stac-url http://localhost:8080   # echter Katalog

Ohne ``--stac-url`` startet der Demo-Katalog aus ``demo/collections/`` auf
Port 8081. Beide Server werden am Ende wieder beendet.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
QUESTIONS = [
    "Welche Datensätze zeigen PM2.5 in NRW für 2020–2023?",
    "Welche Daten gibt es für den Kreis Steinfurt?",
    "Zeig mir nur laufend aktualisierte Zeitreihen.",
    "Zeig mir die Feinstaubbelastung auf der Karte.",
    "Gibt es Daten zu Masernfällen in Bayern?",
]

# Was jede Beispielfrage zeigt; erscheint im Vorführmodus vor der Frage.
SHOWS = [
    "Ort und Zeitraum werden zur Suchanfrage (geocode + STAC).",
    "Echte Grenze eines Kreises aus OpenStreetMap.",
    "Filter auf die Health-Felder der STAC Health Extension.",
    "Datensatz als Kartenebene mit Legende (map_action).",
    "Fallenfrage: Daten, die es nicht gibt. Der Agent erfindet nichts.",
]

INTRO = """
============================================================
  VitalMap – KI-Agent (Team VitalSTAC, Geosoftware II)
============================================================
  Fragen in natürlicher Sprache -> Suche im Gesundheitsdaten-Katalog
  Sprachmodell: {model} über uniGPT (Uni Münster)
  Katalog:      {catalog}

  Der Agent löst Orte auf, setzt Filter, zeigt Daten auf der
  Karte und nennt nur Datensätze, die wirklich im Katalog stehen.
============================================================"""


def presentation(cli: list[str], env: dict[str, str], info: dict) -> None:
    """Vorführmodus: Frage für Frage per Enter, danach eigene Fragen."""
    catalog = (
        "Demo-Katalog, 6 Beispieldatensätze"
        if "8081" in info["stac_api"]
        else (info["stac_api"])
    )
    print(INTRO.format(model=info["model"], catalog=catalog), flush=True)
    for number, (question, shows) in enumerate(zip(QUESTIONS, SHOWS, strict=True), 1):
        print(f"\n[{number}/{len(QUESTIONS)}] {question}")
        print(f"      zeigt: {shows}")
        try:
            answer = input(
                "      Enter = stellen, s = überspringen, e = eigene Fragen: "
            )
        except EOFError:
            return
        if answer.strip().lower() == "e":
            break
        if answer.strip().lower() == "s":
            continue
        subprocess.run([*cli, question], cwd=ROOT, env=env)
    print("\nEigene Fragen stellen (Folgefragen merken sich den Verlauf):", flush=True)
    subprocess.run(cli, cwd=ROOT, env=env)


def wait_for(url: str, seconds: float = 20.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if httpx.get(url, timeout=2).status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    return False


def start(args: list[str], env: dict[str, str]) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", *args, "--log-level", "warning"],
        cwd=ROOT,
        env=env,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dialog", action="store_true", help="eigene Fragen stellen")
    parser.add_argument(
        "--praesentation",
        action="store_true",
        help="Vorführmodus: Beispielfragen per Enter, danach eigene Fragen",
    )
    parser.add_argument(
        "--testfragen", action="store_true", help="Testkatalog auswerten (#8)"
    )
    parser.add_argument("--stac-url", default="", help="echter Katalog statt Demo")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    processes = []
    try:
        if args.stac_url:
            env["STAC_API_URL"] = args.stac_url
        else:
            env["STAC_API_URL"] = "http://127.0.0.1:8081"
            processes.append(start(["demo.stac_demo:app", "--port", "8081"], env))
            if not wait_for("http://127.0.0.1:8081/"):
                print("Demo-Katalog startet nicht.")
                return 1
        port = str(args.port)
        processes.append(start(["vitalmap_agent.api:app", "--port", port], env))
        health = f"http://127.0.0.1:{port}/api/agent/health"
        if not wait_for(health):
            print("Agent startet nicht (uniGPT-Schlüssel in der .env?).")
            return 1
        info = httpx.get(health).json()
        if not args.praesentation:
            print(
                f"Agent läuft: Modell {info['model']}, Katalog {info['stac_api']}",
                flush=True,
            )

        cli = [sys.executable, "-m", "vitalmap_agent.cli"]
        cli += ["--url", f"http://127.0.0.1:{port}/api/agent/chat"]
        if args.testfragen:
            label = "demo-katalog" if not args.stac_url else "katalog"
            run = [sys.executable, "eval/run_testfragen.py", "--label", label]
            run += ["--url", f"http://127.0.0.1:{port}/api/agent/chat"]
            return subprocess.run(run, cwd=ROOT, env=env).returncode
        if args.praesentation:
            presentation(cli, env, info)
        elif args.dialog:
            subprocess.run(cli, cwd=ROOT, env=env)
        else:
            for question in QUESTIONS:
                subprocess.run([*cli, question], cwd=ROOT, env=env)
        return 0
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            process.wait(timeout=10)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:  # Strg+C: Server sind im finally schon beendet
        print("\nDemo beendet.")
        raise SystemExit(0) from None

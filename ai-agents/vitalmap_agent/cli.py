"""Einfacher Terminal-Client für den Agenten.

Aufruf (Agent muss laufen, z. B. über ``python demo/run_demo.py``)::

    python -m vitalmap_agent.cli "Welche Datensätze zeigen PM2.5 in NRW?"
    python -m vitalmap_agent.cli            # Dialog, Folgefragen in derselben Session

Pro Frage zeigt er die Katalog-Anfragen des Agenten, eine Rückfrage oder
Kartenebene, falls es eine gibt, die geprüfte Antwort und die belegten
Datensätze. Beispielfragen stehen in ``demo/beispielfragen.md``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import uuid
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import httpx

from vitalmap_agent.evaluation.sse import NEUTRAL_CONTEXT, _aparse

DEFAULT_URL = "http://localhost:8000/api/agent/chat"
MARKER_RE = re.compile(r"\[\[([^\[\]]+)\]\]")


def cql_text(node: Any) -> str:
    """Schreibt einen CQL2-JSON-Filter kurz als Text, z. B. ``a = 1 and b > 2``."""
    if isinstance(node, dict):
        if "property" in node:
            return str(node["property"])
        op, args = node.get("op"), node.get("args", [])
        if op in ("and", "or"):
            return f" {op} ".join(cql_text(arg) for arg in args)
        if len(args) == 2:
            return f"{cql_text(args[0])} {op} {cql_text(args[1])}"
    return json.dumps(node, ensure_ascii=False)


def short_query(url: str) -> str:
    """Macht aus der STAC-URL eine kurze, lesbare Zeile."""
    parts = urlsplit(url)
    params = []
    for key, value in parse_qsl(parts.query):
        if key == "bbox":
            value = ",".join(f"{float(v):.2f}" for v in value.split(","))
        elif key == "filter":
            value = f"({cql_text(json.loads(value))})"
        elif key in ("filter-lang", "limit"):
            continue
        params.append(f"{key}={value}")
    return "  ".join([parts.path or "/", *params])


def layer_line(spec: dict[str, Any]) -> str:
    """Eine Zeile zu der Ebene, die die Web-App auf der Karte zeigen würde."""
    line = f"„{spec.get('title')}“ ({spec.get('representation_type')})"
    steps = spec.get("timesteps") or []
    if steps:
        line += f", {steps[0][:4]}–{steps[-1][:4]}"
    unit = (spec.get("legend") or {}).get("unit")
    if unit:
        line += f", Einheit {unit}"
    return line


async def ask(
    client: httpx.AsyncClient, url: str, session_id: str, question: str, lang: str
) -> None:
    payload = {
        "session_id": session_id,
        "message": question,
        "lang": lang,
        "context": NEUTRAL_CONTEXT,
    }
    print("  ...", flush=True)
    async with client.stream("POST", url, json=payload) as response:
        response.raise_for_status()
        async for kind, data in _aparse(response.aiter_lines()):
            if kind == "stac_query":
                query = str(data.get("url", ""))
                line = f"  Katalog: {short_query(query)}"
                if "/items" not in query and "/queryables" not in query:
                    line += f"  ->  {len(data.get('collections', []))} Treffer"
                print(line)
            elif kind == "clarify":
                print(f"  Rückfrage: {data.get('question')}")
                for number, option in enumerate(data.get("options", []), 1):
                    print(f"    {number}) {option.get('label')}")
            elif kind == "map_action" and data.get("action") == "add_layer":
                print(f"  Karte: {layer_line(data.get('params', {}))}")
            elif kind == "done":
                answer = MARKER_RE.sub(r"\1", data.get("answer", ""))
                print(f"\n{answer.replace('**', '')}\n")
                report = data.get("grounding", {})
                if report.get("citations"):
                    print(f"  Belegt: {', '.join(report['citations'])}")
                if report.get("removed"):
                    print(f"  Entfernt (nicht im Katalog): {report['removed']}")
            elif kind == "error":
                print(f"  Fehler: {data.get('message')}")


async def main() -> int:
    parser = argparse.ArgumentParser(description="Terminal-Client für den Agenten")
    parser.add_argument("question", nargs="*", help="Frage; leer = Dialog")
    parser.add_argument("--url", default=os.getenv("AGENT_CHAT_URL", DEFAULT_URL))
    parser.add_argument("--lang", default="de", choices=["de", "en"])
    args = parser.parse_args()
    session_id = f"cli-{uuid.uuid4()}"
    async with httpx.AsyncClient(timeout=httpx.Timeout(75.0, connect=5.0)) as client:
        try:
            if args.question:
                question = " ".join(args.question)
                print(f"> {question}")
                await ask(client, args.url, session_id, question, args.lang)
                return 0
            print("VitalMap – KI-Agent (Geosoftware II)")
            print("Frage eingeben, leere Zeile beendet.")
            print("Beispielfragen: demo/beispielfragen.md")
            while True:
                try:
                    question = input("\n> ").strip()
                except EOFError:  # Eingabe beendet (z. B. Strg+Z/Strg+D)
                    return 0
                if not question:
                    return 0
                await ask(client, args.url, session_id, question, args.lang)
        except httpx.ConnectError:
            print(f"Agent unter {args.url} nicht erreichbar.")
            return 1


def run() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        raise SystemExit(asyncio.run(main()))
    except KeyboardInterrupt:  # Strg+C beendet ohne Fehlermeldung
        raise SystemExit(0) from None


if __name__ == "__main__":
    run()

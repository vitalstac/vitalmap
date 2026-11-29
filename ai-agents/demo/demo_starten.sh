#!/usr/bin/env sh
# Vorführung des VitalMap-Agenten (macOS/Linux): sh demo/demo_starten.sh
set -e
cd "$(dirname "$0")/.."
export PYTHONIOENCODING=utf-8

if [ ! -x .venv/bin/python ]; then
  echo "Richte die Python-Umgebung einmalig ein ..."
  python3 -m venv .venv
  .venv/bin/python -m pip install --quiet -e ".[dev]"
fi

if ! grep -q "^LLM_API_KEY=sk-" ../.env 2>/dev/null; then
  echo "Kein uniGPT-Schlüssel: In ../.env fehlt LLM_API_KEY=sk-..."
  echo "Anleitung: ai-agents/README.md, Abschnitt „uniGPT anbinden“."
  exit 1
fi

.venv/bin/python demo/run_demo.py --praesentation

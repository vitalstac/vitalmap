@echo off
rem Vorfuehrung des VitalMap-Agenten per Doppelklick (Windows).
rem Startet Demo-Katalog und Agenten, stellt die Beispielfragen per Enter
rem und erlaubt danach eigene Fragen.
chcp 65001 >nul
setlocal
cd /d "%~dp0.."
set PYTHONIOENCODING=utf-8
title VitalMap - KI-Agent Demo

if not exist ".venv\Scripts\python.exe" (
  echo Richte die Python-Umgebung einmalig ein, das dauert etwa eine Minute ...
  py -3.12 -m venv .venv || python -m venv .venv
  ".venv\Scripts\python.exe" -m pip install --quiet -e ".[dev]"
)

findstr /b /c:"LLM_API_KEY=sk-" "..\.env" >nul 2>&1
if errorlevel 1 (
  echo.
  echo Kein uniGPT-Schluessel gefunden: In der Datei .env im Projektordner fehlt
  echo die Zeile LLM_API_KEY=sk-... - Anleitung: ai-agents\README.md, uniGPT anbinden.
  echo.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" demo\run_demo.py --praesentation
echo.
pause

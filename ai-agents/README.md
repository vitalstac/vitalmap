# VitalMap – KI-Agent

Der KI-Agent beantwortet Fragen in natürlicher Sprache zu Gesundheitsdaten und
sucht dafür selbst im STAC-Katalog von VitalMap.

**Beispiel:** „Welche Datensätze zeigen PM2.5 in NRW für 2020–2023?“ →
Der Agent löst „NRW“ in ein Gebiet auf, setzt den Zeitraum, fragt den Katalog
ab und nennt nur Datensätze, die dort wirklich stehen.

**Was er kann:**

- Orte auflösen (Nominatim), bei mehrdeutigen Orten nachfragen
- Katalog durchsuchen nach Stichwort, Gebiet, Zeitraum und Health-Feldern
- Datensätze als Kartenebene mit Legende an die Web-App schicken
- jede Antwort prüfen: Datensätze und Links, die nicht im Katalog stehen, werden entfernt

**Technik:** Python 3.12, FastAPI (Server-Sent Events), LangGraph, Sprachmodell
`DeepSeek-V4-Flash` über uniGPT der Uni Münster.

---

## Voraussetzungen

- **Docker Desktop** (Windows/macOS) oder Docker Engine (Linux)
- **uniGPT-Schlüssel:** unter https://gpt-api.uni-muenster.de mit der
  Uni-Kennung anmelden und „Generate Credential“ klicken
- Internetzugang (uniGPT, Nominatim)
- nur für Variante B: **Python 3.12**

---

## Variante A: Komplett mit Docker Compose (empfohlen)

Startet Datenbank, Katalog, Tiler und Agent zusammen. Alle Befehle im Ordner
`docker/`:

1. Konfiguration anlegen und den uniGPT-Schlüssel eintragen:

   ```bash
   cp .env.example .env          # Windows: copy .env.example .env
   ```

   In `docker/.env` eine Zeile ergänzen:

   ```text
   LLM_API_KEY=sk-...
   ```

2. Alles starten (beim ersten Mal dauert der Import der Daten einige Minuten):

   ```bash
   docker compose up -d --build
   ```

3. Prüfen, ob der Agent läuft:

   ```bash
   curl http://localhost:8000/api/agent/health      # Windows PowerShell: curl.exe
   ```

   Erwartet: `{"status":"ok","model":"DeepSeek-V4-Flash", ...}`

4. Eine Frage stellen:

   ```bash
   docker compose exec agent python -m vitalmap_agent.cli "Welche PM2.5-Daten gibt es für 2022?"
   ```

5. Beenden: `docker compose down`

| Dienst | Adresse |
| --- | --- |
| KI-Agent | http://localhost:8000/api/agent/chat (POST, SSE) |
| STAC API | http://localhost:8080/stac |
| Tiler | http://localhost:8082 |

---

## Variante B: Agent lokal mit Python, Katalog in Docker

Für Entwicklung und Tests. Einmalig im Ordner `ai-agents/`:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
```

Den uniGPT-Schlüssel in die `.env` im **Wurzelverzeichnis** des Repositorys
eintragen (`.env.example` kopieren, `LLM_API_KEY=sk-...` setzen).

Katalog ohne den Agent-Container starten (sonst ist Port 8000 belegt):

```bash
cd ../docker
docker compose up -d database ingest stac-api tiler
cd ../ai-agents
```

Agent starten und Fragen im Terminal stellen:

```bash
python demo/run_demo.py --stac-url http://localhost:8080/stac
```

Eine leere Zeile beendet den Agenten.

---

## Beispielfragen

| Frage | Was sie zeigt |
| --- | --- |
| Welche Datensätze zeigen PM2.5 in NRW für 2020–2023? | Ort, Zeitraum und Stichwort |
| Wo liegen Krankenhäuser in Münster? | Ortssuche über Nominatim |
| Zeig mir nur laufend aktualisierte Zeitreihen. | Filter auf die Health-Felder |
| Zeig mir die Feinstaubbelastung auf der Karte. | Kartenebene mit Legende |
| Gibt es Daten zu Krankenhäusern in Neustadt? | Rückfrage bei mehrdeutigem Ort |
| Gibt es Daten zu Masernfällen in Bayern? | Fallenfrage: Der Agent erfindet nichts. |

Weitere Fragen: `demo/beispielfragen.md`

---

## Tests

Im Ordner `ai-agents/`:

```bash
python -m pytest                     # Unit-Tests, ohne Netzwerk und ohne Sprachmodell
ruff check .                         # Linting
python demo/run_demo.py --stac-url http://localhost:8080/stac --testfragen
```

Der letzte Befehl stellt die 15 Fragen des Testkatalogs (davon 5 Fallenfragen)
und bewertet sie automatisch. Abnahme: mindestens 12/15 richtig und alle Fallen
bestanden. Letzter Stand gegen den echten Katalog: **15/15, Fallen 5/5**
(`eval/results/`).

---

## Konfiguration

Die wichtigsten Umgebungsvariablen (alle mit Standardwert):

| Variable | Standard | Bedeutung |
| --- | --- | --- |
| `LLM_API_KEY` | – | uniGPT-Schlüssel (Pflicht) |
| `LLM_MODEL` | `DeepSeek-V4-Flash` | Sprachmodell |
| `STAC_API_URL` | `http://localhost:8080/stac` | STAC API |
| `TILER_PUBLIC_URL` | `http://localhost:8082` | Tiler für die Kachel-URLs |
| `GEOCODER_URL` | `https://nominatim.openstreetmap.org` | Ortssuche |
| `AGENT_REQUEST_TIMEOUT_S` | `60` | Höchstdauer je Anfrage |
| `AGENT_SESSION_TTL_S` | `86400` | Gesprächsverlauf wird nach 24 h ohne Anfrage gelöscht |

---

## Aufbau

| Pfad | Inhalt |
| --- | --- |
| `vitalmap_agent/api.py` | Web-Dienst: `POST /api/agent/chat`, `GET /api/agent/health` |
| `vitalmap_agent/agent.py` | Ablauf des Agenten (LangGraph): Sprachmodell ↔ Tools |
| `vitalmap_agent/stac.py` | Suche im Katalog |
| `vitalmap_agent/geocode.py` | Ortssuche mit Rückfrage |
| `vitalmap_agent/layers.py` | Kartenebenen und Legenden |
| `vitalmap_agent/grounding.py` | Prüfung der Antworten gegen den Katalog |
| `vitalmap_agent/cli.py` | Terminal-Client |
| `demo/` | Demo-Katalog und Startskripte |
| `eval/` | Testfragenkatalog und Berichte |
| `tests/` | Unit-Tests |

Die Schnittstelle zur Web-App ist in `schemas/interfaces/` beschrieben.

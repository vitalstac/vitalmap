# Demo: KI-Agent mit uniGPT im Terminal

Kurze Vorführung: Der Agent versteht eine Frage, sucht selbst im Katalog,
antwortet und belegt jeden genannten Datensatz.

## Vorbereitung (einmalig)

1. uniGPT-Schlüssel in der `.env` im Wurzelverzeichnis (`LLM_API_KEY`), siehe
   `ai-agents/README.md`, Abschnitt „uniGPT anbinden“.
2. Python 3.12. Die Python-Umgebung richtet die Startdatei beim ersten Start
   selbst ein.

## Starten

- **Windows:** `ai-agents/demo/Demo starten.bat` doppelklicken.
- **macOS/Linux:** `sh ai-agents/demo/demo_starten.sh`
- **Terminal** (im Ordner `ai-agents/`): `python demo/run_demo.py`

Das startet den Demo-Katalog (6 Beispieldatensätze, Port 8081) und den Agenten
(Port 8000) und öffnet den Dialog. Fragen eintippen, Folgefragen merken sich
den Verlauf. Eine leere Zeile beendet die Demo, die Server stoppen dann von
selbst. Der Agent braucht Internet (uniGPT, Nominatim für Ortsnamen).

**Beispielfragen zum Kopieren: [`beispielfragen.md`](beispielfragen.md)**

`python demo/run_demo.py --testfragen` wertet alle 15 Fragen des Testkatalogs
aus (ca. 1 min).

## Was man sieht

```text
> Welche Datensätze zeigen PM2.5 in NRW für 2020–2023?
  ...
  Katalog: /collections  q=PM2.5  bbox=5.87,50.32,9.46,52.53  datetime=...  ->  1 Treffer

Im Katalog gibt es dazu den Datensatz ...

  Belegt: eea-pm25-annual-mean
```

| Zeile | Bedeutung |
| --- | --- |
| `Katalog: /collections q=… bbox=… datetime=…` | STAC-Anfrage, die das Sprachmodell selbst gebaut hat (Ort über Nominatim aufgelöst) |
| `Katalog: … filter=…` | Filter auf die Health-Felder als CQL2-JSON |
| `Rückfrage: …` | mehrdeutiger Ort; die Web-App zeigt das als Auswahlliste |
| `Karte: „…“ (grid), 2020–2023` | Ebene, die die Web-App auf der Karte anzeigen würde |
| `Belegt: …` | diese Datensätze stehen wirklich im Katalog |
| `Entfernt (nicht im Katalog): …` | die Prüfung hat einen erfundenen Datensatz oder Link gestrichen |

## Mit dem echten Katalog

Läuft der Katalog-Stack aus `docker/` (STAC API unter `http://localhost:8080/stac`) und sind dort
Collections geladen, nutzt die Demo ihn statt des Demo-Katalogs:

```bash
python demo/run_demo.py --stac-url http://localhost:8080/stac
```

Der Demo-Katalog ist nur ein Stellvertreter für Vorführung und Tests. Katalog,
Ingest und die Einbindung des Agenten in Docker Compose gehören zu den
Komponenten von Khang, Paul und Lukas. Für den Agenten liegt ein `Dockerfile`
in `ai-agents/` bereit.

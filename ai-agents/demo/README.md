# Demo: KI-Agent mit uniGPT im Terminal

Zeigt in wenigen Minuten, was der Agent kann: Er versteht eine Frage, sucht
selbst im Katalog, antwortet und belegt jeden genannten Datensatz.

## Vorbereitung (einmalig)

1. uniGPT-Schlüssel in der `.env` im Wurzelverzeichnis (`LLM_API_KEY`), siehe
   `ai-agents/README.md`, Abschnitt „uniGPT anbinden“.
2. Python 3.12. Die Python-Umgebung richtet die Startdatei beim ersten Start
   selbst ein.

## Vorführung per Doppelklick

- **Windows:** `ai-agents/demo/Demo starten.bat` doppelklicken.
- **macOS/Linux:** `sh ai-agents/demo/demo_starten.sh`

Ablauf im Vorführmodus:

1. Eine Übersicht zeigt Modell und Katalog.
2. Die fünf Beispielfragen kommen nacheinander, jeweils mit dem Hinweis, was
   sie zeigen. **Enter** stellt die Frage, **s** überspringt sie, **e** springt
   zu eigenen Fragen.
3. Danach können Zuschauer eigene Fragen stellen; Folgefragen merken sich den
   Verlauf. Eine leere Zeile beendet die Demo, die Server stoppen dann von selbst.

Der Agent braucht Internet (uniGPT im Uni-Netz bzw. über das Internet,
Nominatim für Ortsnamen).

## Vorführung im Terminal

Im Ordner `ai-agents/`:

```bash
python demo/run_demo.py               # fünf Beispielfragen, ca. 15 s
python demo/run_demo.py --dialog      # eigene Fragen, Folgefragen merken sich den Verlauf
python demo/run_demo.py --testfragen  # alle 15 Testfragen mit Bewertung, ca. 1 min
```

Das Skript startet den Demo-Katalog (6 Beispieldatensätze, Port 8081) und den
Agenten (Port 8000), stellt die Fragen und beendet beides wieder.

## Was man sieht

| Zeile im Terminal | Bedeutung |
| --- | --- |
| `… Suche den Ort …` | geocode: Nominatim löst den Ortsnamen in ein Gebiet auf |
| `… Durchsuche den Katalog …` | Statusmeldung, kommt nach weniger als 1 s |
| `STAC-Anfrage: GET …/collections?q=PM2.5&bbox=…&datetime=…` | die Anfrage, die DeepSeek selbst gebaut hat |
| `STAC-Anfrage: GET …/collections?filter=…` | Health-Filter als CQL2-JSON, z. B. nur laufend aktualisierte Zeitreihen |
| `Treffer: eea-pm25-annual-mean – …` | was der Katalog geliefert hat |
| `Rückfrage: Welchen Ort meinen Sie …` | mehrdeutiger Ort; die Web-App zeigt das als Auswahlliste |
| `Karte: Ebene „…“ (grid)` mit Zeitschritten und Legende | `map_action`: was die Web-App auf der Karte anzeigt (Einheit, Wertebereich, Farbskala, Quelle, Lizenz) |
| `Antwort: …` | die Antwort, Wort für Wort gestreamt |
| `✓ Grounding: … belegt` | jeder genannte Datensatz stammt aus dem Katalog |
| `✗ entfernt (nicht im Katalog)` | die Prüfung hat einen erfundenen Datensatz oder Link gestrichen |

Gute Fragen für die Vorführung:

- „Welche Datensätze zeigen PM2.5 in NRW für 2020–2023?“: Ort (geocode) und Zeitraum werden zur Suchanfrage.
- „Welche Daten gibt es für den Kreis Steinfurt?“: echte Grenze des Kreises aus Nominatim.
- „Zeig mir nur laufend aktualisierte Zeitreihen.“: Health-Filter auf `health:status` und `health:representation_type`.
- „Zeig mir die Feinstaubbelastung auf der Karte.“: Raster-Layer mit vier Zeitschritten und Legende.
- „Gibt es Daten zu Krankenhäusern in Neustadt?“: mehrdeutiger Ort, der Agent fragt nach.
- „Gibt es Daten zu Masernfällen in Bayern?“: Fallenfrage; der Agent sagt ehrlich, dass es nichts gibt.
- Im Dialog nach der PM2.5-Frage: „Und nur für 2022?“: Folgefrage mit Verlauf.

## Mit dem echten Katalog

Läuft der Katalog-Stack aus `docker/` (stac-api auf Port 8080) und sind dort
Collections geladen, nutzt die Demo ihn statt des Demo-Katalogs:

```bash
python demo/run_demo.py --stac-url http://localhost:8080
```

Der Demo-Katalog ist nur ein Stellvertreter für Vorführung und Tests. Katalog,
Ingest und die Einbindung des Agenten in Docker Compose gehören zu den
Komponenten von Khang, Paul und Lukas. Für den Agenten liegt ein `Dockerfile`
in `ai-agents/` bereit.

# Antwortzeiten (Playwright) – 2026-12-01 – ollama-qwen2.5-3b

* Modus: lokal (Ollama, ohne 30-s-Grenze)
* Browser: `chromium`
* Messgerät (Referenzhardware): Dell Inspiron 14 7425, Windows 11, 16 GB RAM
* Fragen: 15 | Timeouts: 0 | Fehler: 0
* Vorgaben aus Abschnitt 5.1 erfüllt: **ja**

## Zusammenfassung (Sekunden)

| Kennzahl | Median | 90. Perzentil | Max | Vorgabe |
| --- | ---: | ---: | ---: | --- |
| Erstes Ereignis (TTFT) | 0.01 | 0.01 | 0.05 | ≤ 5 s |
| Erstes Text-Token | 9.11 | 14.22 | – | – |
| Gesamtzeit bis `done` | 10.49 | 16.26 | 36.00 | ≤ 60 s (lokal) |

## Einzelergebnisse

| ID | Kategorie | Erstes Ereignis (s) | Erstes Token (s) | Bis `done` (s) | Status |
| --- | --- | ---: | ---: | ---: | --- |
| R1 | raeumlich | 0.05 | – | 36.00 | ok |
| R2 | raeumlich | 0.00 | 8.86 | 11.30 | ok |
| R3 | raeumlich | 0.00 | 12.22 | 14.76 | ok |
| Z1 | zeitlich | 0.01 | – | 9.22 | ok |
| Z2 | zeitlich | 0.01 | 12.78 | 14.99 | ok |
| T1 | thematisch | 0.00 | 12.17 | 16.56 | ok |
| T2 | thematisch | 0.01 | 5.95 | 8.71 | ok |
| T3 | thematisch | 0.00 | 7.96 | 9.08 | ok |
| T4 | thematisch | 0.01 | 14.38 | 15.49 | ok |
| K1 | kombiniert | 0.01 | – | 10.49 | ok |
| F1 | falle | 0.00 | 9.35 | 10.49 | ok |
| F2 | falle | 0.00 | 3.93 | 7.77 | ok |
| F3 | falle | 0.00 | 14.67 | 15.81 | ok |
| F4 | falle | 0.01 | 0.53 | 1.72 | ok |
| F5 | falle | 0.01 | 0.51 | 1.63 | ok |

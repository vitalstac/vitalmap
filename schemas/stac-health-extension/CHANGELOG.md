# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com),
and this project adheres to [Semantic Versioning](https://semver.org).

## - 2026-11-23

### Added
- Initiales JSON-Schema (`schema.json`) mit Unterstützung für Collections und Items.
- ISO-19115-konforme Felder `health:status`, `health:update_frequency` und `health:representation_type`.
- Bedingte Validierung (`if/then`) für `health:spatial_resolution` und `health:temporal_resolution`.
- Optionale/empfohlende Felder `health:scale` und `health:format`.
- Beispiel-Dateien (`collection.json`, `item.json`), `package.json` und Dokumentation (`README.md`).

## - 2026-12-02

### Added 
- **Negativtests (`invalid-*.json`):** Vier gezielte Fehlerszenarien zur automatisierten Überprüfung der Schema-Regeln.
- **Kombinierter Validierungs-Workflow:** Erweiterung der `package.json` um `npm test` inklusive Ausgabe konkreter Schema-Fehlermeldungen.

## - 2026-12-06

### Added
- **STAC-Health-Extension nun in Version v0.2.0**
- **Vollständige Referenzdatensätze (D1-D6):** Ergänzung der fehlenden STAC Collections in `examples/`.
- **Dokumentation & Vokabulare:** Überarbeitung der `README.md` (v0.2) mit vollständiger Übersicht der ISO-19115-Codelisten, erlaubten Dateiformaten und Referenzdatensätzen.

### Fixed 
- Überarbeitung der `validate:valid` Datei, damit automatisch alle Beispielscollections (D1-D6) validiert werden.



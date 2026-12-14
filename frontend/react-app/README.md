# VitalMap – Frontend

Das Frontend von **VitalMap** ist eine moderne React-Webanwendung zur interaktiven Visualisierung, Analyse und Abfrage von Geodaten und Zeitreihen.

## Features

- **Interaktive Kartenansicht (`MapView` & `LayerPanel`):** Darstellung von Geodaten-Layern mit flexibler Ebenensteuerung und Legende (`Legend`).
- **STAC-Suche & Filter (`SearchPanel` & `StacRequest`):** Räumliche und zeitliche Abfragen von Satelliten- und Geodaten über STAC-Schnittstellen.
- **Zeitreihenanalyse (`TimeSeriesPanel`):** Visuelle Auswertung zeitlicher Verläufe für ausgewählte Regionen oder Messpunkte.
- **KI-gestützter Chat-Assistent (`ChatPanel` & `ExampleQuestions`):** Interaktive Abfrage von Daten und Analysen über natürliche Sprache inklusive Beispiel-Prompts.
- **Ergebnisübersicht (`ResultsPanel` & `CopyButton`):** Strukturierte Darstellung der Such- und Analyseergebnisse mit direkter Kopierfunktion.

## Tech Stack

- **Framework:** React (Vite)
- **Sprache:** JavaScript / JSX & TypeScript-Konfiguration
- **Styling:** Modulares CSS (`tokens.css`, `base.css`, komponentenbezogene Stylesheets)
- **Code-Qualität:** ESLint & Prettier

## Lokale Entwicklung

1. **In das Frontend-Verzeichnis wechseln:**
   ```bash
   cd frontend/react-app
   ```

2. **Abhängigkeiten installieren:**
   ```bash
   npm install
   ```

3. **Entwicklungsserver starten:**
   ```bash
   npm run dev
   ```

4. **Linting & Formatierung prüfen:**
   ```bash
   npm run lint
   npx prettier --write .
   ```

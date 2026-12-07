# STAC Health Extension

- **Title:** STAC Health Extension
- **Identifier:** <https://vitalstac.github.io/health/v0.2.0/schema.json>
- **Field Name Prefix:** `health`
- **Scope** Item, Collection
- **Extension Maturity Clasification** Proposal

## Beschreibung

Die **STAC Health Extension** erweitert STAC Collections und STAC Items um Metadaten für Gesundheits- und Umweltdaten. Die Codelisten entsprechen **ISO-19115** (`MD_ProgressCode`, `MD_MaintenanceFrequencyCode`,`MD_SpatialRepresentationTypeCode`), sodass eine verlustfreie Abbildung auf ISO 19115 und DCAT möglich ist. 

## Felder

| Feld | Typ | Pflicht | Zulässige Werte / Regeln | Beschreibung |
| :--- | :--- | :--- | :--- | :--- |
| `health:status` | string | Ja (Collection) | `completed`, `onGoing`, `planned`, `underDevelopment`, `historicalArchive`, `obsolete` | Bearbeitungsstand |
| `health:update_frequency` | string | Ja (Collection) | `continual`, `daily`, `weekly`, `fortnightly`, `monthly`, `quarterly`, `biannually`, `annually`, `asNeeded`, `irregular`, `notPlanned`, `unknown` | Rhythmus der Aktualisierung |
| `health:representation_type` | \[string\] | Ja (Collection) | 1–2 eindeutige Einträge: Genau ein räumlicher Code (`vector`, `grid`, `textTable`, `tin`, `stereoModel`, `video`), optional mit `timeSeries` | Räumliche Struktur, ggf. Zeitreihe |
| `health:spatial_resolution` | number | Bedingt (`grid`) | `> 0` (Meter). Pflicht, wenn `grid` enthalten ist. | Rasterweite / Punktabstand |
| `health:temporal_resolution` | string | Bedingt (`timeSeries`) | ISO-8601-Dauer (z. B. `P1D`, `P7D`). Pflicht bei `timeSeries`. | Abstand zwischen Zeitschritten |
| `health:scale` | integer | Empfohlen (`vector`) | `>= 1` | Bezugsmaßstabszahl (Nenner) |
| `health:format` | \[string\] | Empfohlen | `COG`, `GeoTIFF`, `NetCDF`, `Zarr`, `GeoJSON`, `FlatGeobuf`, `GeoParquet`, `GeoPackage`, `Shapefile`, `CSV`, `XLSX`, `Database`, `API` | Lesbare Formatangabe |

## Vokabulare

### `health:status` (ISO-19115 `MD_ProgressCode`)

| Wert | Beschreibung |
| :--- | :--- |
| `completed` | Erstellung und Bearbeitung der Daten sind abgeschlossen |
| `onGoing` | Daten werden laufend fortgeführt und aktualisiert |
| `planned` | Datenerhebung ist geplant, noch nicht begonnen |
| `underDevelopment` | Daten befinden sich aktuell in der Erstellung |
| `historicalArchive` | Daten wurden ins Langzeitarchiv überführt |
| `obsolete` | Daten sind veraltet und nicht mehr relevant | 

### `health:update_frequency` (ISO-19115 `MD_MaintenanceFrequencyCode`)

| Wert | Beschreibung |
| :--- | :--- |
| `continual` | Laufende / kontinuierliche Aktualisierung |
| `daily` | Tägliche Aktualisierung | 
| `weekly` | Wöchentliche Aktualisierung | 
| `fortNightly` | Zweiwöchentliche Aktualisierung |
| `monthly` | Monatliche Aktualisierung | 
| `quarterly` | Vierteljährliche Aktualisierung | 
| `biannually` | Halbjährigche Aktualisierung | 
| `annually` | Jährliche Aktualisierung |
| `asNeeded` | Aktualisierung bei Bedarf |
| `irregular` | Unregelmäßige Aktualisierung | 
| `notPlanned` | Keine weitere Aktualisierung geplant | 
| `unknown` | Aktualisierungsintervall unbekannt |

### `health:representation_type` (ISO-19115 `MD_SpatialRepresentationTypeCode` + Zeitreihen)

| Wert | Beschreibung | Bedingte Pflichtfelder | 
| :--- | :--- | :--- |
| `grid` | Regelmäßiges Raster / Pixeldaten | Erzwingt `health:spatial_resolution` |
| `vector` | Vektordaten (Punkte, Linien, Polygone) | Optional: `health:scale` |
| `textTable` | Tabellarische Daten (z.B. CSV, XLSX) | - |
| `tin` | Triangulated Irregular Network | - | 
| `stereoModel` | Stereoskopisches 3D-Modell | - |
| `video` | Videoaufzeichnung | - |
| `timeSeries` | Zeitreihe (kombinierbar mit genau einem räumlichen Code) | Erzwingt `health:temporal_resolution` |

### `health:format` (Zulässige Datenformate)

- **Raster & Arrays:** `COG`, `GeoTIFF`, `NetCDF`, `Zarr`
- **Vektor:** `GeoJSON`, `FlatGeobuff`, `GeoParquet`, `GeoPackage`, `Shapefile`
- **Tabellen & Dienste:** `CSV`, `XLSX`, `Database`, `API`

## Beispiele (`examples/`)

### Referenzdatensätze (D1-D6)

| ID | Datei | Beschreibung | Typ & Format | 
| :--- | :--- | :--- | :--- | 
| **D1** | `examples/d1-eea-pm25-collection.json` | EEA PM2.5-Jahresmittel, Europa (2020-2023), 1 km | `grid` (`1000` m), `COG` |
| **D2** | `examples/d2-worldpop-deu-collection.json` | WorldPop Bevölkerungsverteilung Deutschland (2020), 100 m | `grid` (`100` m), `COG` |
| **D3** | `examples/d3-dwd-hot-days-collection.json` | DWD Anzahl heißer Tage ($T_{\max} \ge 30\,^\circ\text{C}$), Deutschland, 1 km | `grid` (`1000` m), `COG` |
| **D4** | `examples/d4-rki-covid19-collection.json` | RKI COVID-19-7-Tage-Inzidenz je Landkreis, täglich | `textTable` + `timeSeries` (`P1D`), `CSV`, `GeoJSON` |
| **D5** | `examples/d5-inkar-gp-density-collection.json` | INKAR Hausärzte je 100.000 Einwohner auf Kreisebene | `vector` (Maßstab `250000`), `FlatGeobuf` |
| **D6** | `examples/d6-osm-hospitals-collection.json` | OpenStreetMap Krankenhausstandorte in Nordrhein-Westfalen | `vector`, `GeoJSON` |

- **Basisbeispiele:** `examples/collection.json` (minimale Collection) und `examples/item.json` (minimales STAC Item).

### Negativbeispiele (`invalid-*.json`)

- `examples/invalid-missing-spatial-res.json` (`grid` ohne Pflichtfeld `health:spatial_resolution`)
- `examples/invalid-missing-temporal-res.json` (`timeSeries` ohne Pflichtfeld `health:temporal_resolution`)
- `examples/invalid-representation-type.json` ( ungültige Kombination zweier räumlicher Codes: `grid` + `vector`)
- `examples/invalid-collection-fields.json` (fehlendes Pflichtfeld `health:update_frequency` und ungültiger Status)

## Validierung 

Abhängigkeiten installieren und alle Positiv- sowie Negativbeispiele gegen `json-schema/schema.json` prüfen: 

```bash
npm install
npm test
```

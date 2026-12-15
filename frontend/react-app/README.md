# VitalMap Frontend

The VitalMap frontend is a React application built with Vite. It provides the
map interface, assistant and search panels, results, and time-series view.

## Requirements

- Node.js and npm

## Run locally

From this directory:

```bash
npm install
npm run dev
```

Open the URL printed by Vite (by default, http://localhost:5173).

## Map data

The map uses MapLibre GL JS with OpenStreetMap tiles and the DWD annual hot-days
raster from the local TiTiler service. The raster defaults to 2025; the layer
panel controls its year and opacity. OpenStreetMap tiles require an internet
connection.

The default TiTiler URL is `http://localhost:8082`. To use another URL, set
`VITE_TILER_URL` in a local `.env.local` file.

## Checks

```bash
npm run lint
npm run build
npx prettier --check .
```

To format files, run `npm run format -- <file paths>`.

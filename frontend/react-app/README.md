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

## Checks

```bash
npm run lint
npm run build
npx prettier --check .
```

To format files, run `npm run format -- <file paths>`.

## Development status

Some interface data is currently mocked. Chat submission has not yet been
connected to the AI agent API.

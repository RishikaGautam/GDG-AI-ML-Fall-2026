# DebateLens demo — web

Live debate speech-emotion demo (Vite + React). Two speakers take turns; each turn's audio
(live mic or an uploaded file) is scored in 3 s windows by the backend and shown as
agar.io-style emotion bubbles. The analysis page compares the two speakers.

## Run (dev)

```bash
npm install --no-audit --no-fund --prefer-offline

# backend: either the real scorer (anderson/demo/server, port 8100) or the mock
node mock-server.mjs      # random-but-smooth scores, shows a "FAKE SCORER" badge

npm run dev               # http://localhost:5173 — /api is proxied to localhost:8100
```

## Build

```bash
npm run build             # dist/ — served by the backend at /, calls relative /api/...
```

## Layout

- `src/content.js` — all editable home-page / caption copy
- `src/emotions.js` — emotion names and colors
- `src/analysis.js` — pure aggregation helpers (mixes, stats, summary, CSV)
- `src/audio.js` — mic capture (AudioWorklet → 16 kHz) and file decoding
- `src/EmotionBubbles.jsx` — the bubble canvas
- `mock-server.mjs` — no-dependency stand-in for `/api/info` and `/api/score`

The current debate is kept in localStorage; "New debate" on the analysis page clears it.
Live mic needs `localhost` or https.

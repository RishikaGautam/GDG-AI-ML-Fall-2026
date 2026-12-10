// Stand-in for the FastAPI scorer: same endpoints, random-but-smooth probabilities.
// Usage: node mock-server.mjs   (PORT env var overrides 8100)
import http from "node:http";

const PORT = Number(process.env.PORT) || 8100;
const RATE = 16000;
const EMOTIONS = ["ANG", "DIS", "FEA", "HAP", "NEU", "SAD"];
const INFO = { model: "mock scorer (random)", emotions: EMOTIONS, sample_rate: RATE, win: 3.0, hop: 1.0, fake: true };

// Random walk in logit space, shared across requests so consecutive live ticks drift smoothly.
const BASE = { ANG: -1, DIS: -2, FEA: -2, HAP: -1.5, NEU: 0.8, SAD: -1.8 };
const logits = { ...BASE };
function nextProbs() {
  for (const e of EMOTIONS) logits[e] += (Math.random() - 0.5) * 0.8 - (logits[e] - BASE[e]) * 0.08;
  const exp = EMOTIONS.map((e) => Math.exp(logits[e]));
  const sum = exp.reduce((a, b) => a + b, 0);
  return Object.fromEntries(EMOTIONS.map((e, i) => [e, +(exp[i] / sum).toFixed(4)]));
}

function rmsDb(pcm, a, b) {
  let s = 0;
  for (let i = a; i < b; i++) s += pcm[i] * pcm[i];
  return +(10 * Math.log10(s / Math.max(1, b - a) + 1e-10)).toFixed(1);
}

function score(pcm, win, hop) {
  const duration = pcm.length / RATE;
  if (duration < 0.5) return { duration, windows: [] };
  const spans = [];
  if (duration <= win) spans.push([0, duration]);
  else for (let s = 0; s + win <= duration + 1e-6; s += hop) spans.push([s, s + win]);
  const windows = spans.map(([start, end]) => {
    const rms_db = rmsDb(pcm, Math.round(start * RATE), Math.round(end * RATE));
    const silent = rms_db < -55;
    return { start: +start.toFixed(3), end: +end.toFixed(3), probs: silent ? null : nextProbs(), rms_db, silent };
  });
  return { duration: +duration.toFixed(3), windows };
}

const send = (res, code, body) => {
  res.writeHead(code, { "Content-Type": "application/json" });
  res.end(JSON.stringify(body));
};

http.createServer((req, res) => {
  const url = new URL(req.url, "http://x");
  if (req.method === "GET" && url.pathname === "/api/info") return send(res, 200, INFO);
  if (req.method === "POST" && url.pathname === "/api/score") {
    const parts = [];
    req.on("data", (c) => parts.push(c));
    req.on("end", () => {
      const bytes = new Uint8Array(Buffer.concat(parts));
      const pcm = new Float32Array(bytes.buffer, 0, Math.floor(bytes.length / 4));
      const win = Number(url.searchParams.get("win")) || INFO.win;
      const hop = Number(url.searchParams.get("hop")) || INFO.hop;
      setTimeout(() => send(res, 200, score(pcm, win, hop)), 80);
    });
    return;
  }
  send(res, 404, { detail: "Not found" });
}).listen(PORT, () => console.log(`mock scorer on http://localhost:${PORT}`));

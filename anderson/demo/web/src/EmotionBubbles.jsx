import { useEffect, useRef } from "react";
import { EMOTIONS, EMO } from "./emotions.js";

const SPLIT = 0.03;
const MERGE = 0.02;
const FILL = 0.45;
const GRID = 28;

export function normalizeMix(mix) {
  const m = Object.fromEntries(EMOTIONS.map((e) => [e, Math.max(0, mix?.[e] || 0)]));
  const s = EMOTIONS.reduce((t, e) => t + m[e], 0);
  if (!s) return { ...m, NEU: 1 };
  for (const e of EMOTIONS) m[e] /= s;
  return m;
}

const darker = (hex, k = 0.75) =>
  "#" + [1, 3, 5].map((i) => Math.round(parseInt(hex.slice(i, i + 2), 16) * k).toString(16).padStart(2, "0")).join("");
const STROKE = Object.fromEntries(EMOTIONS.map((e) => [e, darker(EMO[e].color)]));

function largest(list, except) {
  let best = null;
  for (const b of list) if (b !== except && !b.dying && (!best || b.r > best.r)) best = b;
  return best;
}

/** Agar.io-style bubbles: one circle per emotion, area proportional to its share of `mix`. */
export default function EmotionBubbles({ mix, size = 400 }) {
  const canvasRef = useRef(null);
  const mixRef = useRef(normalizeMix(mix));
  const sim = useRef({ bubbles: [], size, hover: null });

  useEffect(() => { mixRef.current = normalizeMix(mix); }, [mix]);

  useEffect(() => {
    const S = sim.current;
    const scale = size / S.size;
    for (const b of S.bubbles) { b.x *= scale; b.y *= scale; b.r *= scale; }
    S.size = size;

    const canvas = canvasRef.current;
    const ctx = canvas.getContext("2d");
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(size * dpr);
    canvas.height = Math.round(size * dpr);
    const c = size / 2;
    const area = FILL * size * size;
    const radiusFor = (share) => Math.sqrt((share * area) / Math.PI);

    const spawn = (e, x, y, vx = 0, vy = 0) => {
      const b = { e, x, y, vx, vy, r: 0, share: 0, dying: false, phase: Math.random() * 6.28 };
      S.bubbles.push(b);
      return b;
    };
    if (!S.bubbles.length) spawn("NEU", c, c).r = radiusFor(1);

    function update(f, t) {
      const m = mixRef.current;
      const list = S.bubbles;
      const find = (e) => list.find((b) => b.e === e);

      if (!list.some((b) => !b.dying)) {
        const top = EMOTIONS.reduce((a, e) => (m[e] > m[a] ? e : a));
        (find(top) || spawn(top, c, c)).dying = false;
      }
      for (const e of EMOTIONS) {
        const b = find(e);
        if (m[e] >= SPLIT && (!b || b.dying)) {
          if (b) { b.dying = false; continue; }
          const p = largest(list);
          const a = Math.random() * Math.PI * 2;
          spawn(e, p.x + Math.cos(a), p.y + Math.sin(a), Math.cos(a) * 5, Math.sin(a) * 5);
        }
      }
      for (const b of list) {
        b.share = m[b.e];
        if (!b.dying && b.share < MERGE && largest(list, b)) b.dying = true;
        b.target = b.dying ? 0 : radiusFor(b.share);
        b.into = b.dying ? largest(list, b) : null;
      }

      const ease = 1 - Math.pow(0.92, f);
      const damp = Math.pow(0.88, f);
      for (const b of list) {
        b.r += (b.target - b.r) * ease;
        const [tx, ty, k] = b.into ? [b.into.x, b.into.y, 0.012] : [c, c, 0.0016];
        b.vx += ((tx - b.x) * k + Math.cos(t * 0.0011 + b.phase) * 0.03) * f;
        b.vy += ((ty - b.y) * k + Math.sin(t * 0.0013 + b.phase * 1.7) * 0.03) * f;
        b.vx *= damp;
        b.vy *= damp;
        b.x += b.vx * f;
        b.y += b.vy * f;
      }

      const maxPush = 3 * f;
      for (let iter = 0; iter < 3; iter++) {
        for (let i = 0; i < list.length; i++) {
          for (let j = i + 1; j < list.length; j++) {
            const p = list[i], q = list[j];
            if (p.into === q || q.into === p) continue;
            let dx = q.x - p.x, dy = q.y - p.y;
            let d = Math.hypot(dx, dy);
            const overlap = p.r + q.r + 2 - d;
            if (overlap <= 0) continue;
            if (d < 1e-3) { const a = Math.random() * 6.28; dx = Math.cos(a); dy = Math.sin(a); d = 1; }
            const nx = dx / d, ny = dy / d;
            const push = Math.min(overlap * 0.3, maxPush);
            const mp = p.r * p.r + 1, mq = q.r * q.r + 1;
            const wp = mq / (mp + mq), wq = mp / (mp + mq);
            p.x -= nx * push * wp; p.y -= ny * push * wp;
            q.x += nx * push * wq; q.y += ny * push * wq;
            p.vx -= nx * push * wp * 0.1; p.vy -= ny * push * wp * 0.1;
            q.vx += nx * push * wq * 0.1; q.vy += ny * push * wq * 0.1;
          }
        }
      }

      for (const b of list) {
        const lo = Math.min(b.r, c), hi = size - lo;
        if (b.x < lo) { b.x = lo; b.vx = Math.abs(b.vx) * 0.3; }
        if (b.x > hi) { b.x = hi; b.vx = -Math.abs(b.vx) * 0.3; }
        if (b.y < lo) { b.y = lo; b.vy = Math.abs(b.vy) * 0.3; }
        if (b.y > hi) { b.y = hi; b.vy = -Math.abs(b.vy) * 0.3; }
      }
      S.bubbles = list.filter((b) => !(b.dying && b.r < 0.5));
    }

    function draw() {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.fillStyle = "#fbfcfd";
      ctx.fillRect(0, 0, size, size);
      ctx.strokeStyle = "#e8ebef";
      ctx.lineWidth = 1;
      ctx.beginPath();
      for (let g = (c % GRID) + 0.5; g < size; g += GRID) {
        ctx.moveTo(g, 0); ctx.lineTo(g, size);
        ctx.moveTo(0, g); ctx.lineTo(size, g);
      }
      ctx.stroke();

      const order = [...S.bubbles].sort((p, q) => q.r - p.r);
      for (const b of order) {
        if (b.r < 0.5) continue;
        const border = Math.max(2, Math.min(8, b.r * 0.07));
        ctx.beginPath();
        ctx.arc(b.x, b.y, Math.max(0.5, b.r - border / 2), 0, Math.PI * 2);
        ctx.fillStyle = EMO[b.e].color;
        ctx.fill();
        ctx.lineWidth = border;
        ctx.strokeStyle = STROKE[b.e];
        ctx.stroke();
      }

      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillStyle = "#fff";
      ctx.shadowColor = "rgba(0,0,0,0.28)";
      ctx.shadowBlur = 4;
      for (const b of order) {
        const pctText = `${Math.round(b.share * 100)}%`;
        if (b.r >= 46) {
          const fs = Math.max(13, Math.min(30, b.r * 0.27));
          ctx.font = `700 ${fs}px Inter, system-ui, sans-serif`;
          ctx.fillText(EMO[b.e].name, b.x, b.y - fs * 0.55);
          ctx.font = `600 ${fs * 0.9}px Inter, system-ui, sans-serif`;
          ctx.fillText(pctText, b.x, b.y + fs * 0.6);
        } else if (b.r >= 16) {
          ctx.font = `700 ${Math.max(11, b.r * 0.55)}px Inter, system-ui, sans-serif`;
          ctx.fillText(pctText, b.x, b.y);
        }
      }
      ctx.shadowBlur = 0;

      const h = S.hover && [...order].reverse().find((b) => Math.hypot(b.x - S.hover.x, b.y - S.hover.y) <= b.r);
      canvas.style.cursor = h ? "pointer" : "default";
      if (h) {
        const text = `${EMO[h.e].name} ${Math.round(h.share * 100)}%`;
        ctx.font = "600 15px Inter, system-ui, sans-serif";
        const w = ctx.measureText(text).width + 20;
        const x = Math.min(Math.max(S.hover.x - w / 2, 4), size - w - 4);
        const y = Math.max(S.hover.y - 44, 4);
        ctx.fillStyle = "rgba(17,24,39,0.92)";
        ctx.beginPath();
        ctx.roundRect(x, y, w, 30, 8);
        ctx.fill();
        ctx.fillStyle = "#fff";
        ctx.textAlign = "left";
        ctx.fillText(text, x + 10, y + 15);
      }
    }

    let raf, last = performance.now();
    const frame = (t) => {
      const f = Math.min((t - last) / 16.67, 3);
      last = t;
      update(f, t);
      draw();
      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(raf);
  }, [size]);

  const onMove = (e) => {
    const r = canvasRef.current.getBoundingClientRect();
    sim.current.hover = { x: e.clientX - r.left, y: e.clientY - r.top };
  };
  const m = normalizeMix(mix);
  const label = EMOTIONS.filter((e) => m[e] >= 0.01).map((e) => `${EMO[e].name} ${Math.round(m[e] * 100)}%`).join(", ");

  return (
    <canvas
      ref={canvasRef}
      className="bubbles"
      style={{ width: size, height: size }}
      onMouseMove={onMove}
      onMouseLeave={() => { sim.current.hover = null; }}
      role="img"
      aria-label={label}
    />
  );
}

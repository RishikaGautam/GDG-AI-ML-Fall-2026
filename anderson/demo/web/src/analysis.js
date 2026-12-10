import { EMOTIONS, EMO, SIDES } from "./emotions.js";

const zero = () => Object.fromEntries(EMOTIONS.map((e) => [e, 0]));
export const spoken = (windows) => windows.filter((w) => !w.silent && w.probs);

/** Duration-weighted average of non-silent window probabilities; null if there are none. */
export function cumulativeMix(windows) {
  const acc = zero();
  let total = 0;
  for (const w of spoken(windows)) {
    const d = Math.max(w.end - w.start, 1e-3);
    total += d;
    for (const e of EMOTIONS) acc[e] += (w.probs[e] || 0) * d;
  }
  if (!total) return null;
  for (const e of EMOTIONS) acc[e] /= total;
  return acc;
}

/** Exponential moving average over non-silent windows (recent windows weigh most). */
export function emaMix(windows, alpha = 0.5) {
  let m = null;
  for (const w of spoken(windows)) {
    m = m ? Object.fromEntries(EMOTIONS.map((e) => [e, alpha * (w.probs[e] || 0) + (1 - alpha) * m[e]]))
          : { ...zero(), ...w.probs };
  }
  return m;
}

export function dominant(mix) {
  if (!mix) return null;
  const e = EMOTIONS.reduce((best, e) => (mix[e] > mix[best] ? e : best));
  return { emotion: e, p: mix[e] };
}

export const turnsOf = (debate, side) => debate.turns.filter((t) => t.speaker === side);
export const overallMix = (turns) => cumulativeMix(turns.flatMap((t) => t.windows));

/** Mean total-variation distance between consecutive non-silent windows within a turn. */
export function variability(turns) {
  let sum = 0, n = 0;
  for (const t of turns) {
    const ws = spoken(t.windows);
    for (let i = 1; i < ws.length; i++) {
      sum += EMOTIONS.reduce((s, e) => s + Math.abs((ws[i].probs[e] || 0) - (ws[i - 1].probs[e] || 0)), 0) / 2;
      n++;
    }
  }
  return n ? sum / n : null;
}

/** Window with the highest single non-neutral probability. */
export function mostEmotional(debate, side) {
  let best = null;
  debate.turns.forEach((t, i) => {
    if (t.speaker !== side) return;
    for (const w of spoken(t.windows)) {
      for (const e of EMOTIONS) {
        if (e !== "NEU" && (!best || w.probs[e] > best.p)) best = { turn: i + 1, start: w.start, end: w.end, emotion: e, p: w.probs[e] };
      }
    }
  });
  return best;
}

export function speakerStats(debate, side) {
  const turns = turnsOf(debate, side);
  const mix = overallMix(turns);
  return {
    name: debate[side],
    turns: turns.length,
    time: turns.reduce((s, t) => s + t.duration, 0),
    mix,
    dominant: dominant(mix),
    intensity: mix ? 1 - mix.NEU : null,
    variability: variability(turns),
    moment: mostEmotional(debate, side),
  };
}

export const compare = (debate) => Object.fromEntries(SIDES.map((s) => [s, speakerStats(debate, s)]));

/** Plain-English comparison sentences. */
export function summarize({ a, b }) {
  if (!a.mix || !b.mix) {
    const only = a.mix ? a : b.mix ? b : null;
    return only
      ? [`Only ${only.name} has scored speech so far; mostly ${EMO[only.dominant.emotion].name.toLowerCase()} (${Math.round(only.dominant.p * 100)}%).`]
      : ["No scored speech yet."];
  }
  const out = [];
  const diffs = EMOTIONS.filter((e) => e !== "NEU")
    .map((e) => ({ e, d: a.mix[e] - b.mix[e] }))
    .filter(({ d }) => Math.abs(d) >= 0.03)
    .sort((x, y) => Math.abs(y.d) - Math.abs(x.d))
    .slice(0, 3);
  for (const { e, d } of diffs) {
    const [hi, lo] = d > 0 ? [a, b] : [b, a];
    out.push(`${hi.name} sounded ${EMO[e].more} than ${lo.name} (+${Math.round(Math.abs(d) * 100)} pts ${EMO[e].name.toLowerCase()}).`);
  }
  if (!diffs.length) out.push(`${a.name} and ${b.name} had very similar emotion mixes (no emotion differs by 3+ pts).`);
  const di = a.intensity - b.intensity;
  if (Math.abs(di) >= 0.03) {
    const [hi, lo] = di > 0 ? [a, b] : [b, a];
    out.push(`Overall, ${hi.name} was more emotionally intense: ${Math.round(hi.intensity * 100)}% non-neutral vs ${Math.round(lo.intensity * 100)}% for ${lo.name}.`);
  }
  if (a.variability != null && b.variability != null && Math.abs(a.variability - b.variability) >= 0.02) {
    const [hi, lo] = a.variability > b.variability ? [a, b] : [b, a];
    out.push(`${hi.name}'s tone shifted more from moment to moment than ${lo.name}'s.`);
  }
  return out;
}

/** Turns laid end to end on a single debate clock. */
export function timeline(debate) {
  let offset = 0;
  return debate.turns.map((t, i) => {
    const seg = { index: i + 1, speaker: t.speaker, offset, duration: t.duration, windows: t.windows };
    offset += t.duration;
    return seg;
  });
}

export function toCSV(debate) {
  const head = ["turn", "speaker_side", "speaker", "source", "start", "end", "debate_start", "silent", "rms_db", ...EMOTIONS.map((e) => `p_${e}`)];
  const esc = (v) => (/[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : v);
  const rows = timeline(debate).flatMap((seg) =>
    seg.windows.map((w) => [
      seg.index, seg.speaker, debate[seg.speaker], debate.turns[seg.index - 1].source,
      w.start.toFixed(2), w.end.toFixed(2), (seg.offset + w.start).toFixed(2), !!w.silent, w.rms_db ?? "",
      ...EMOTIONS.map((e) => (w.probs ? (w.probs[e] ?? 0).toFixed(4) : "")),
    ])
  );
  return [head, ...rows].map((r) => r.map(esc).join(",")).join("\n") + "\n";
}

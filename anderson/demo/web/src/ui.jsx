import { useEffect, useRef, useState } from "react";
import { EMOTIONS, EMO } from "./emotions.js";
import { pct } from "./format.js";

/** Tracks an element's content width. */
export function useWidth() {
  const ref = useRef(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const ro = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, width];
}

export function EmotionChip({ emotion, p }) {
  if (!emotion) return <span className="chip muted">—</span>;
  return (
    <span className="chip">
      <i className="dot" style={{ background: EMO[emotion].color }} />
      {EMO[emotion].name}{p != null && ` ${pct(p)}`}
    </span>
  );
}

export function StackBar({ mix, height = 10 }) {
  return (
    <div className="stackbar" style={{ height }}>
      {mix && EMOTIONS.map((e) => (
        <span key={e} title={`${EMO[e].name} ${pct(mix[e])}`} style={{ width: `${mix[e] * 100}%`, background: EMO[e].color }} />
      ))}
    </div>
  );
}

export function MixBars({ mix }) {
  return (
    <div className="mixbars">
      {EMOTIONS.map((e) => (
        <div key={e} className="mixbar">
          <span className="mixbar-name">{EMO[e].name}</span>
          <span className="mixbar-track">
            <span style={{ width: `${(mix?.[e] || 0) * 100}%`, background: EMO[e].color }} />
          </span>
          <span className="mixbar-pct">{pct(mix?.[e] ?? null)}</span>
        </div>
      ))}
    </div>
  );
}

const svg = { width: 24, height: 24, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor",
  strokeWidth: 2, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true };

export const MicIcon = (p) => (
  <svg {...svg} {...p}><rect x="9" y="2" width="6" height="12" rx="3" /><path d="M19 10v1a7 7 0 0 1-14 0v-1M12 18v4" /></svg>
);
export const UploadIcon = (p) => (
  <svg {...svg} {...p}><path d="M12 3v12M7 8l5-5 5 5M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /></svg>
);

/**
 * Scrolling bar waveform of the real mic level (newest bar on the right).
 * Samples `getLevel()` every 70 ms and writes bar heights directly, so it never re-renders.
 */
export function LiveWaveform({ getLevel, bars = 40 }) {
  const box = useRef(null);
  useEffect(() => {
    const levels = new Array(bars).fill(0);
    const els = [...box.current.children];
    const id = setInterval(() => {
      levels.shift();
      levels.push(getLevel());
      els.forEach((el, i) => { el.style.transform = `scaleY(${Math.max(0.08, levels[i])})`; });
    }, 70);
    return () => clearInterval(id);
  }, [getLevel, bars]);
  return (
    <div ref={box} className="wave" aria-hidden="true">
      {Array.from({ length: bars }, (_, i) => <span key={i} />)}
    </div>
  );
}

/** Dashed drop area for one audio file; also opens the file picker. */
export function AudioDropzone({ onFile }) {
  const [dragging, setDragging] = useState(false);
  const input = useRef(null);
  const drop = (e) => {
    e.preventDefault();
    setDragging(false);
    const f = e.dataTransfer.files[0];
    if (f) onFile(f);
  };
  return (
    <div
      className="dropzone" data-dragging={dragging || undefined}
      onDragEnter={(e) => { e.preventDefault(); setDragging(true); }}
      onDragOver={(e) => e.preventDefault()}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setDragging(false); }}
      onDrop={drop}
    >
      <span className="dz-icon"><UploadIcon width={18} height={18} /></span>
      <b>{dragging ? "Drop to score it" : "Drop an audio file"}</b>
      <span className="muted small">mp3, wav, m4a or webm</span>
      <button type="button" className="btn" onClick={() => input.current.click()}>Choose file</button>
      <input
        ref={input} type="file" accept="audio/*,.mp3,.wav,.m4a,.webm" hidden
        onChange={(e) => { const f = e.target.files[0]; e.target.value = ""; if (f) onFile(f); }}
      />
    </div>
  );
}

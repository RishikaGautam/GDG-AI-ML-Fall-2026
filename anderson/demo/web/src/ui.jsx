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

/** Mic level meter; reads `getLevel()` every animation frame without re-rendering. */
export function LevelMeter({ getLevel }) {
  const bar = useRef(null);
  useEffect(() => {
    let raf;
    const tick = () => {
      bar.current.style.transform = `scaleX(${getLevel()})`;
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [getLevel]);
  return <div className="meter"><span ref={bar} /></div>;
}

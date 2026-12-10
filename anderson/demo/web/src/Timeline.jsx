import { EMO, SIDES, SIDE_COLOR } from "./emotions.js";
import { spoken, timeline } from "./analysis.js";
import { clock } from "./format.js";
import { useWidth } from "./ui.jsx";

const STACK = ["ANG", "DIS", "FEA", "SAD", "HAP", "NEU"];
const LEFT = 130;
const ROW = 110;
const TOP = 26;
const GAP = 18;

function tickStep(total) {
  return [5, 10, 15, 30, 60, 120, 300, 600].find((s) => total / s <= 10) || 1200;
}

/** Stacked emotion columns per speaker across the whole debate; turns shaded by speaker. */
export default function Timeline({ debate, hop = 1 }) {
  const [ref, width] = useWidth();
  const segs = timeline(debate);
  const total = segs.reduce((s, g) => s + g.duration, 0) || 1;
  const plotW = Math.max(width - LEFT - 10, 100);
  const x = (t) => LEFT + (t / total) * plotW;
  const height = TOP + SIDES.length * (ROW + GAP) + 20;
  const step = tickStep(total);
  const ticks = Array.from({ length: Math.floor(total / step) + 1 }, (_, i) => i * step);

  return (
    <div ref={ref} className="timeline">
      {width > 0 && (
        <svg width={width} height={height} role="img" aria-label="Emotion timeline per speaker">
          {segs.map((g) => (
            <text key={g.index} x={x(g.offset + g.duration / 2)} y={16} className="tl-turn" fill={SIDE_COLOR[g.speaker]}>
              {g.duration / total * plotW > 26 ? `T${g.index}` : ""}
            </text>
          ))}
          {SIDES.map((side, r) => {
            const y0 = TOP + r * (ROW + GAP);
            return (
              <g key={side}>
                <text x={0} y={y0 + ROW / 2} className="tl-name" fill={SIDE_COLOR[side]}>{debate[side]}</text>
                <rect x={LEFT} y={y0} width={plotW} height={ROW} fill="#f3f4f6" />
                {segs.map((g) => (
                  <rect key={g.index} x={x(g.offset)} y={y0} width={x(g.duration) - LEFT} height={ROW}
                        fill={SIDE_COLOR[g.speaker]} opacity={g.speaker === side ? 0.1 : 0.03} />
                ))}
                {segs.filter((g) => g.speaker === side).flatMap((g) =>
                  spoken(g.windows).map((w, i) => {
                    const mid = (w.start + w.end) / 2;
                    const a = g.offset + Math.max(0, mid - hop / 2);
                    const b = g.offset + Math.min(g.duration, mid + hop / 2);
                    let acc = 0;
                    return (
                      <g key={`${g.index}-${i}`}>
                        {STACK.map((e) => {
                          const h = (w.probs[e] || 0) * ROW;
                          acc += h;
                          return <rect key={e} x={x(a)} y={y0 + ROW - acc} width={Math.max(x(b) - x(a), 0.5)} height={h} fill={EMO[e].color} />;
                        })}
                      </g>
                    );
                  })
                )}
                {segs.map((g) => <line key={g.index} x1={x(g.offset)} x2={x(g.offset)} y1={y0} y2={y0 + ROW} stroke="#fff" strokeWidth={2} />)}
              </g>
            );
          })}
          {ticks.map((t) => (
            <text key={t} x={x(t)} y={height - 4} className="tl-tick">{clock(t)}</text>
          ))}
        </svg>
      )}
    </div>
  );
}

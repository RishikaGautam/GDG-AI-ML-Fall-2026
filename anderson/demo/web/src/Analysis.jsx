import { compare, summarize, toCSV } from "./analysis.js";
import { EMOTIONS, EMO, SIDES, SIDE_COLOR } from "./emotions.js";
import { ANALYSIS_CAPTION } from "./content.js";
import { clock, pct, pts } from "./format.js";
import EmotionBubbles from "./EmotionBubbles.jsx";
import Timeline from "./Timeline.jsx";
import { EmotionChip, MixBars, useWidth } from "./ui.jsx";

function download(name, text, type) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click();
  URL.revokeObjectURL(url);
}

function Moment({ m }) {
  if (!m) return "—";
  return <>Turn {m.turn} · {clock(m.start)}–{clock(m.end)} · <EmotionChip emotion={m.emotion} p={m.p} /></>;
}

function SpeakerCard({ side, s }) {
  const [ref, w] = useWidth();
  return (
    <section className="card speaker">
      <h2 style={{ color: SIDE_COLOR[side] }}>{s.name}</h2>
      <p className="muted">{s.turns} {s.turns === 1 ? "turn" : "turns"} · {clock(s.time)} speaking</p>
      <div ref={ref} className="field-box">
        {w > 0 && <EmotionBubbles mix={s.mix} size={Math.min(w, 380)} />}
      </div>
      <MixBars mix={s.mix} />
    </section>
  );
}

export default function Analysis({ debate, setDebate, info }) {
  const cmp = compare(debate);
  const { a, b } = cmp;
  const slug = new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-");

  const newDebate = () => {
    if (!confirm("Clear this debate and start a new one?")) return;
    setDebate(null);
    location.hash = "/new";
  };

  const exportJSON = () =>
    download(`debatelens-${slug}.json`, JSON.stringify({ model: info?.model, fake: info?.fake, exported: new Date().toISOString(), debate, stats: cmp }, null, 2), "application/json");

  const diffCell = (x, y) => (x == null || y == null ? "—" : `${pts(x - y)} pts`);

  return (
    <div className="analysis">
      <div className="turn-head">
        <h1>
          <span style={{ color: SIDE_COLOR.a }}>{a.name}</span> <span className="muted">vs</span>{" "}
          <span style={{ color: SIDE_COLOR.b }}>{b.name}</span>
        </h1>
        {debate.topic && <p className="topic">{debate.topic}</p>}
      </div>

      <section className="card summary">
        <h2>What we heard</h2>
        <ul>{summarize(cmp).map((s, i) => <li key={i}>{s}</li>)}</ul>
      </section>

      <div className="versus">
        {SIDES.map((side) => <SpeakerCard key={side} side={side} s={cmp[side]} />)}
      </div>

      <section className="card">
        <h2>Timeline</h2>
        <p className="muted small">Emotion mix of each 3 s window across the debate. Shaded bands are turns.</p>
        <Timeline debate={debate} hop={info?.hop ?? 1} />
        <div className="legend">
          {EMOTIONS.map((e) => <EmotionChip key={e} emotion={e} />)}
        </div>
      </section>

      <section className="card">
        <h2>Side by side</h2>
        <table className="stats">
          <thead>
            <tr><th />{SIDES.map((s) => <th key={s} style={{ color: SIDE_COLOR[s] }}>{cmp[s].name}</th>)}<th className="nowrap">A − B</th></tr>
          </thead>
          <tbody>
            <tr><td>Total speaking time</td><td>{clock(a.time)}</td><td>{clock(b.time)}</td><td>{a.time >= b.time ? "+" : "−"}{clock(Math.abs(a.time - b.time))}</td></tr>
            <tr><td>Dominant emotion</td>{SIDES.map((s) => <td key={s}><EmotionChip emotion={cmp[s].dominant?.emotion} p={cmp[s].dominant?.p} /></td>)}<td /></tr>
            <tr><td>Emotional intensity <span className="muted">(1 − neutral)</span></td><td>{pct(a.intensity)}</td><td>{pct(b.intensity)}</td><td>{diffCell(a.intensity, b.intensity)}</td></tr>
            <tr><td>Emotional variability <span className="muted">(avg shift between windows)</span></td><td>{pct(a.variability)}</td><td>{pct(b.variability)}</td><td>{diffCell(a.variability, b.variability)}</td></tr>
            <tr><td>Most emotional moment</td>{SIDES.map((s) => <td key={s}><Moment m={cmp[s].moment} /></td>)}<td /></tr>
            {EMOTIONS.map((e) => (
              <tr key={e} className="emo-row">
                <td><EmotionChip emotion={e} /></td>
                <td>{pct(a.mix?.[e] ?? null)}</td>
                <td>{pct(b.mix?.[e] ?? null)}</td>
                <td>{diffCell(a.mix?.[e], b.mix?.[e])}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <p className="caption">{ANALYSIS_CAPTION} Model: {info?.model ?? "unknown"}.</p>

      <div className="actions">
        <button className="btn" onClick={exportJSON}>Download results (JSON)</button>
        <button className="btn" onClick={() => download(`debatelens-${slug}.csv`, toCSV(debate), "text/csv")}>Download windows (CSV)</button>
        <a className="btn" href="#/debate">Back to debate</a>
        <button className="btn primary" onClick={newDebate}>New debate</button>
      </div>
    </div>
  );
}

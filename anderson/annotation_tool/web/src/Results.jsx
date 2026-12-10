import { useCallback, useEffect, useRef, useState } from "react";
import { api, downloadExport, getAnnotator } from "./api.js";
import { TopBar } from "./Layout.jsx";
import { fmtPrecise } from "./util.js";

const NAMES = { ANG: "Angry", DIS: "Disgusted", FEA: "Afraid", HAP: "Happy", NEU: "Neutral", SAD: "Sad" };
const HOW = {
  official_judge_decision: "Judge's decision", official_ballot_score: "Ballot / score",
  post_debate_audience_vote: "Audience vote", post_debate_poll: "Poll",
};
const REFRESH_MS = 30000;

const mixText = (m) => Object.keys(NAMES).filter((e) => m?.[e] > 0.005).sort((a, b) => m[b] - m[a])
  .map((e) => `${NAMES[e]} ${Math.round(m[e] * 100)}%`).join(", ");
const clipMix = (c) => mixText(Object.fromEntries(Object.keys(NAMES).map((e) => [e, c[`p_${e}`]])));

function emotion(c) {
  if (c.final_emotion) return NAMES[c.final_emotion];
  return c.n_valid_raters ? "Tie" : "—";
}

function verdict(d) {
  if (!d.winner) return "Winner not entered";
  return d.winner === "tie" ? "Tie" : `Winner: ${d.winner}`;
}

// Clips grouped by debate and speaker. Anyone can fix things; raters' answers are never changed.
export default function Results() {
  const me = getAnnotator();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [playing, setPlaying] = useState(null);
  const audio = useRef(null);

  const load = useCallback(() => api.results().then((r) => { setData(r); setError(""); })
    .catch((e) => setError(e.message)), []);
  useEffect(() => {
    load();
    const id = setInterval(() => { if (!document.hidden) load(); }, REFRESH_MS);
    return () => clearInterval(id);
  }, [load]);

  const [zipping, setZipping] = useState(false);
  async function download() {
    try { await downloadExport("/api/results.csv", "results.csv"); setError(""); } catch (e) { setError(e.message); }
  }
  async function downloadClips() {
    setZipping(true);
    try { await downloadExport("/api/export/training_data.zip", "debatelens_training_data.zip"); setError(""); }
    catch (e) { setError(e.message); }
    finally { setZipping(false); }
  }
  function play(id) {
    const a = audio.current;
    if (playing === id) { a.pause(); return; }
    a.src = `/api/clips/${encodeURIComponent(id)}/audio?annotator_id=${encodeURIComponent(me)}`;
    a.play().then(() => setPlaying(id)).catch(() => setError("Couldn't play that clip."));
  }

  const sp = data?.debates.flatMap((d) => d.speakers) ?? [];
  const total = sp.reduce((n, s) => n + s.summary.n_clips, 0);
  const rated = sp.reduce((n, s) => n + s.summary.n_rated, 0);

  return (
    <div className="app">
      <TopBar back="home" />
      <main className="page wide">
        <h1>Results</h1>
        <p className="lede">Anyone can fix a result, remove a clip, or enter who won. Raters' original answers are always
          kept. Rate clips before looking here, so you aren't swayed.</p>
        {error && <div className="alert error">{error}</div>}
        {!data && !error && <p className="muted">Loading…</p>}
        <audio ref={audio} preload="none" onPause={() => setPlaying(null)} onEnded={() => setPlaying(null)} />
        {data && (
          <>
            <div className="row">
              <button className="btn primary" onClick={download}>Download results.csv</button>
              <button className="btn" disabled={zipping} onClick={downloadClips}>
                {zipping ? "Preparing…" : "Download rated clips + training table (.zip)"}
              </button>
              <span className="muted">{rated} of {total} clips rated</span>
            </div>
            {data.debates.length === 0 && <div className="empty">No clips yet.</div>}
            {data.debates.map((d) => (
              <Debate key={d.debate_id} d={d} me={me} reload={load} play={play} playing={playing} />
            ))}
          </>
        )}
      </main>
    </div>
  );
}

function useSave(fn, done) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const run = async (...args) => {
    setBusy(true);
    setErr("");
    try { await fn(...args); await done(); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  return { busy, err, run };
}

function Debate({ d, me, reload, play, playing }) {
  const [editing, setEditing] = useState(false);
  return (
    <section className="card stack result-debate">
      <div className="row-between">
        <div>
          <h2>{d.title}</h2>
          <div className="muted small">{[d.debate_id, d.side_a && d.side_b && `${d.side_a} vs ${d.side_b}`].filter(Boolean).join(" · ")}</div>
        </div>
        <div className="row">
          <span className={`pill ${d.winner ? "done" : "open"}`}>{verdict(d)}</span>
          {d.winner && HOW[d.outcome_type] && (
            <span className="muted small">{HOW[d.outcome_type]}
              {d.result_source_url && <> · <a href={d.result_source_url} target="_blank" rel="noreferrer">source</a></>}
            </span>
          )}
          {d.editable && !editing && <button className="btn small" onClick={() => setEditing(true)}>Edit debate</button>}
        </div>
      </div>
      {editing && <DebateForm d={d} me={me} onCancel={() => setEditing(false)}
                              onSaved={async () => { setEditing(false); await reload(); }} />}
      {d.speakers.map((s) => (
        <Speaker key={s.speaker_id} d={d} s={s} me={me} reload={reload} play={play} playing={playing} />
      ))}
    </section>
  );
}

function DebateForm({ d, me, onCancel, onSaved }) {
  const [f, setF] = useState({
    side_a: d.side_a || "", side_b: d.side_b || "",
    winner: !d.winner ? "" : d.winner === "tie" ? "tie" : d.winner === d.side_a ? "a" : d.winner === d.side_b ? "b" : "",
    outcome_type: d.outcome_type || "unknown", result_source_url: d.result_source_url || "",
  });
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const s = useSave(() => api.editDebate(d.debate_id, { ...f, annotator_id: me }), onSaved);
  return (
    <form className="panel stack" onSubmit={(e) => { e.preventDefault(); s.run(); }}>
      <div className="row">
        <label className="field"><span>Side A</span><input maxLength={80} value={f.side_a} onChange={set("side_a")} /></label>
        <label className="field"><span>Side B</span><input maxLength={80} value={f.side_b} onChange={set("side_b")} /></label>
        <label className="field"><span>Winner</span>
          <select value={f.winner} onChange={set("winner")}>
            <option value="">Not known</option>
            <option value="a" disabled={!f.side_a.trim()}>{f.side_a || "Side A"}</option>
            <option value="b" disabled={!f.side_b.trim()}>{f.side_b || "Side B"}</option>
            <option value="tie">Tie</option>
          </select>
        </label>
        {f.winner && (
          <>
            <label className="field"><span>How it was decided</span>
              <select value={f.outcome_type} onChange={set("outcome_type")}>
                <option value="unknown">Pick one</option>
                {Object.entries(HOW).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </label>
            <label className="field"><span>Link to result (optional)</span>
              <input value={f.result_source_url} maxLength={500} placeholder="https://" onChange={set("result_source_url")} /></label>
          </>
        )}
      </div>
      {s.err && <div className="err-text small">{s.err}</div>}
      <div className="row">
        <button className="btn primary small" disabled={s.busy || (f.winner && f.outcome_type === "unknown")}>Save</button>
        <button type="button" className="btn small" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

function Speaker({ d, s, me, reload, play, playing }) {
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const kept = s.clips.filter((c) => !c.removed);
  const removed = s.clips.filter((c) => c.removed);
  const m = s.summary;
  const rows = (list) => list.map((c) => (
    <ClipRow key={c.clip_id} c={c} me={me} reload={reload} play={play} playing={playing === c.clip_id} />
  ));
  return (
    <div className="result-speaker">
      <div className="row-between">
        <div>
          <b>{s.label}</b>{s.side && <span className="muted"> · {s.side}</span>}{" "}
          {s.result && <span className={`pill ${s.result === "won" ? "done" : "open"}`}>{s.result === "tie" ? "Tie" : s.result === "won" ? "Won" : "Lost"}</span>}
          <div className="muted small">
            {m.n_rated} of {m.n_clips} clips rated
            {m.mix && ` · ${mixText(m.mix)}`}
            {m.mean_strength != null && ` · delivery ${m.mean_strength.toFixed(1)}`}
          </div>
        </div>
        <div className="row">
          {s.editable && !editing && <button className="btn small" onClick={() => setEditing(true)}>Edit speaker</button>}
          <button className="btn small" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide clips" : "Show clips"}</button>
        </div>
      </div>
      {editing && <SpeakerForm d={d} s={s} me={me} onCancel={() => setEditing(false)}
                               onSaved={async () => { setEditing(false); await reload(); }} />}
      {open && (
        <>
          <div className="tablewrap">
            <table>
              <thead><tr><th /><th>Time</th><th>Emotion</th><th>Raters' mix</th><th>Delivery</th><th>Ratings</th><th /></tr></thead>
              <tbody>{rows(kept)}</tbody>
            </table>
          </div>
          {removed.length > 0 && (
            <details>
              <summary className="muted small">Removed ({removed.length})</summary>
              <div className="tablewrap"><table><tbody>{rows(removed)}</tbody></table></div>
            </details>
          )}
        </>
      )}
    </div>
  );
}

function SpeakerForm({ d, s, me, onCancel, onSaved }) {
  const [label, setLabel] = useState(s.label);
  const [side, setSide] = useState(s.side || "");
  const save = useSave(() => api.editSpeaker(d.debate_id, s.speaker_id, { annotator_id: me, label, side }), onSaved);
  const sides = [...new Set([d.side_a, d.side_b, s.side].filter(Boolean))];
  return (
    <form className="panel stack" onSubmit={(e) => { e.preventDefault(); save.run(); }}>
      <div className="row">
        <label className="field"><span>Name</span><input maxLength={80} value={label} onChange={(e) => setLabel(e.target.value)} /></label>
        <label className="field"><span>Side</span>
          <select value={side} onChange={(e) => setSide(e.target.value)}>
            <option value="">None (moderator, etc.)</option>
            {sides.map((x) => <option key={x} value={x}>{x}</option>)}
          </select>
        </label>
      </div>
      {save.err && <div className="err-text small">{save.err}</div>}
      <div className="row">
        <button className="btn primary small" disabled={save.busy || !label.trim()}>Save</button>
        <button type="button" className="btn small" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

function ClipRow({ c, me, reload, play, playing }) {
  const [form, setForm] = useState(null); // {emotion, strength, note} while editing
  const s = useSave(
    (body) => api.editClip(c.clip_id, { annotator_id: me, ...body }),
    async () => { setForm(null); await reload(); });
  const current = { emotion: c.edit_emotion, strength: c.edit_strength, note: c.edit_note };
  const other = [c.n_uncertain && `${c.n_uncertain} can't tell`, c.n_unusable && `${c.n_unusable} bad audio`].filter(Boolean).join(", ");
  return (
    <>
      <tr>
        <td><button className="btn small" aria-label={playing ? "Pause" : "Play"} onClick={() => play(c.clip_id)}>{playing ? "❚❚" : "▶"}</button></td>
        <td title={c.clip_id}>{fmtPrecise(c.start_sec)}</td>
        <td>{emotion(c)}
          {c.edited_by && <div className="muted small" title={c.edit_note || ""}>{c.removed ? "removed" : "edited"} by {c.edited_by_name || c.edited_by}</div>}</td>
        <td className="muted">{c.n_valid_raters ? clipMix(c) : "—"}
          {c.n_valid_raters > 1 && c.agreement_flag === "review" && <> <span className="pill other" title={c.review_reasons.join(", ")}>Raters differ</span></>}</td>
        <td>{c.final_strength == null ? "—" : Number(c.final_strength).toFixed(1)}</td>
        <td>{c.n_valid_raters}{other && <div className="muted small">{other}</div>}</td>
        <td>
          <div className="row tight">
            {c.removed ? (
              <button className="btn small" disabled={s.busy} onClick={() => s.run({ ...current, removed: false })}>Restore</button>
            ) : (
              <>
                <button className="btn small" disabled={s.busy} onClick={() => setForm(form ? null : {
                  emotion: c.edit_emotion || "", strength: c.edit_strength || "", note: c.edit_note || "" })}>Edit</button>
                <button className="btn small danger-text" disabled={s.busy} onClick={() => s.run({ ...current, removed: true })}>Remove</button>
              </>
            )}
          </div>
          {s.err && <div className="err-text small">{s.err}</div>}
        </td>
      </tr>
      {form && !c.removed && (
        <tr><td colSpan={7}>
          <div className="row">
            <label className="field inline"><span>Emotion</span>
              <select value={form.emotion} onChange={(e) => setForm({ ...form, emotion: e.target.value })}>
                <option value="">Use raters' answer</option>
                {Object.entries(NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select></label>
            <label className="field inline"><span>Delivery</span>
              <select value={form.strength} onChange={(e) => setForm({ ...form, strength: e.target.value })}>
                <option value="">Use raters' answer</option>
                {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
              </select></label>
            <input className="small-input" placeholder="Why? (optional)" maxLength={500} value={form.note}
                   onChange={(e) => setForm({ ...form, note: e.target.value })} />
            <button className="btn primary small" disabled={s.busy} onClick={() => s.run({
              emotion: form.emotion || null, strength: form.strength ? Number(form.strength) : null, note: form.note || null })}>Save</button>
            <button className="btn small" onClick={() => setForm(null)}>Cancel</button>
            {c.edited && <button className="linklike small" onClick={() => s.run({})}>Undo edit</button>}
          </div>
        </td></tr>
      )}
    </>
  );
}

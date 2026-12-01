import { useCallback, useEffect, useState } from "react";
import { api, downloadExport, getAdminToken, setAdminToken } from "./api.js";
import { fmt } from "./util.js";

function Section({ title, hint, children }) {
  return (
    <section className="card stack admin-section">
      <div>
        <h2>{title}</h2>
        {hint && <p className="muted small">{hint}</p>}
      </div>
      {children}
    </section>
  );
}

function Msg({ state }) {
  if (!state) return null;
  return <div className={`alert ${state.error ? "error" : "ok"}`}>{state.error || state.ok}</div>;
}

// Wraps an async action with busy + message state.
function useAction() {
  const [state, setState] = useState(null);
  const [busy, setBusy] = useState(false);
  const run = async (fn, okMsg) => {
    setBusy(true);
    setState(null);
    try {
      const r = await fn();
      if (okMsg) setState({ ok: typeof okMsg === "function" ? okMsg(r) : okMsg });
      return r;
    } catch (e) {
      setState({ error: e.message });
      return undefined;
    } finally {
      setBusy(false);
    }
  };
  return { state, busy, run, setState };
}

const readFile = (f) => f.text();

function ClipImportReport({ report }) {
  const rejected = report.rows.filter((r) => r.outcome === "rejected");
  const warned = report.rows.filter((r) => r.warnings.length > 0);
  return (
    <div className="stack">
      <div className={`alert ${report.ok ? "ok" : "error"}`}>
        {report.dry_run ? "Check only — nothing was saved. " : ""}
        {report.ok ? "Looks good." : "Some rows have problems."}{" "}
        {Object.entries(report.counts).map(([k, v]) => `${v} ${k}`).join(" · ")}
      </div>
      {report.header_errors.length > 0 && <ul className="errors">{report.header_errors.map((e, i) => <li key={i}>{e}</li>)}</ul>}
      {[...rejected, ...warned.filter((w) => w.outcome !== "rejected")].length > 0 && (
        <div className="tablewrap">
          <table>
            <thead><tr><th>Row</th><th>Clip</th><th>Result</th><th>Problems</th></tr></thead>
            <tbody>
              {[...rejected, ...warned.filter((w) => w.outcome !== "rejected")].map((r) => (
                <tr key={r.row}><td>{r.row}</td><td className="mono">{r.clip_id || "—"}</td><td>{r.outcome}</td>
                  <td>{[...r.errors, ...r.warnings].join("; ")}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function ReviewRow({ item, onDone }) {
  const [note, setNote] = useState("");
  const a = useAction();
  return (
    <tr>
      <td className="mono">{item.clip_id}</td>
      <td>{item.n_valid_raters}</td>
      <td>{item.n_unusable}</td>
      <td>{item.reasons.join("; ")}</td>
      <td>
        <div className="row tight">
          <button className="btn small" disabled={a.busy}
                  onClick={async () => { if (await a.run(() => api.addRater(item.clip_id), (r) => `Given to ${r.annotator_id}`)) onDone(); }}>
            Add rater
          </button>
          <input className="small-input" placeholder="note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
          <button className="btn small" disabled={a.busy}
                  onClick={async () => { if (await a.run(() => api.flag(item.clip_id, note || null), "Flagged")) onDone(); }}>
            Flag
          </button>
        </div>
        {a.state && <div className={`small ${a.state.error ? "err-text" : "ok-text"}`}>{a.state.error || a.state.ok}</div>}
      </td>
    </tr>
  );
}

export default function Admin() {
  const [token, setToken] = useState(getAdminToken());
  const [people, setPeople] = useState(null);
  const [newIds, setNewIds] = useState("");
  const [rounds, setRounds] = useState(null);
  const [roundsNote, setRoundsNote] = useState("");
  const [roundReport, setRoundReport] = useState(null);
  const [clipReport, setClipReport] = useState(null);
  const [checkOnly, setCheckOnly] = useState(true);
  const [raters, setRaters] = useState(2);
  const [seed, setSeed] = useState(0);
  const [coverage, setCoverage] = useState(null);
  const [latestOnly, setLatestOnly] = useState(false);

  const keyA = useAction();
  const peopleA = useAction();
  const roundsA = useAction();
  const clipsA = useAction();
  const assignA = useAction();
  const covA = useAction();
  const dlA = useAction();

  const loadRounds = useCallback(async () => {
    try {
      setRounds(await api.adminRounds());
      setRoundsNote("");
    } catch (e) {
      setRoundsNote(e.message);
    }
  }, []);

  const refresh = useCallback(async () => {
    const list = await peopleA.run(() => api.listAnnotators());
    if (list) { setPeople(list); loadRounds(list); }
    const c = await covA.run(() => api.coverage());
    if (c) setCoverage(c);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { refresh(); }, [refresh]);

  return (
    <div className="app">
      <header className="topbar">
        <a className="back" href="#/">← Home</a>
        <span className="muted small">Admin</span>
      </header>
      <main className="page wide admin">
        <h1>Admin</h1>

        <Section title="Admin key" hint="Only needed if the server was started with an admin key. Saved in this browser.">
          <div className="row">
            <input type="password" value={token} placeholder="Admin key" onChange={(e) => setToken(e.target.value)} />
            <button className="btn" onClick={() => { setAdminToken(token.trim()); keyA.setState({ ok: "Saved" }); refresh(); }}>Save</button>
          </div>
          <Msg state={keyA.state} />
        </Section>

        <Section title="People" hint="IDs people type to sign in. Letters, numbers, - or _ only.">
          {people && (
            <div className="tags">
              {people.length === 0 && <span className="muted">Nobody yet.</span>}
              {people.map((p) => <span key={p.annotator_id} className={`tag ${p.active ? "" : "off"}`}>{p.annotator_id}</span>)}
            </div>
          )}
          <div className="row">
            <input value={newIds} placeholder="e.g. A04 A05" onChange={(e) => setNewIds(e.target.value)} />
            <button className="btn primary" disabled={peopleA.busy || !newIds.trim()} onClick={async () => {
              const ids = newIds.split(/[\s,]+/).filter(Boolean);
              const list = await peopleA.run(() => api.addAnnotators(ids), `Added ${ids.length}`);
              if (list) { setPeople(list); setNewIds(""); loadRounds(list); }
            }}>Add</button>
          </div>
          <Msg state={peopleA.state} />
        </Section>

        <Section title="Rounds" hint="Full debate recordings for “Mark who's speaking”. Upload rounds.csv (round_id, source_id, title, audio_path, side_a, side_b).">
          <label className="file">
            <input type="file" accept=".csv,text/csv" disabled={roundsA.busy} onChange={async (e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (!f) return;
              const r = await roundsA.run(async () => api.importRounds(await readFile(f)));
              if (r) { setRoundReport(r); loadRounds(people); }
            }} />
            <span className="btn">Upload rounds.csv</span>
          </label>
          <Msg state={roundsA.state} />
          {roundReport && (
            <div className="stack">
              <div className={`alert ${roundReport.ok ? "ok" : "error"}`}>
                {roundReport.ok ? "Imported." : "Some rows have problems."}{" "}
                {roundReport.rows.map((x) => `${x.round_id || "row " + x.row}: ${x.outcome}`).join(" · ")}
              </div>
              {roundReport.header_errors.map((h, i) => <div key={i} className="err-text">{h}</div>)}
              {roundReport.rows.filter((x) => x.errors.length).map((x) => (
                <div key={x.row} className="err-text small">Row {x.row}: {x.errors.join("; ")}</div>
              ))}
            </div>
          )}
          {roundsNote && <p className="muted small">{roundsNote}</p>}
          {rounds && rounds.length > 0 && (
            <div className="tablewrap">
              <table>
                <thead><tr><th>Round</th><th>Length</th><th>Status</th><th>Who</th><th>Marked</th><th /></tr></thead>
                <tbody>
                  {rounds.map((r) => (
                    <RoundRow key={r.round_id} r={r} onDone={() => loadRounds(people)} />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Section>

        <Section title="Clips" hint="Short clips for “Rate clips”. Upload clips.csv, then hand them out.">
          <div className="row">
            <label className="file">
              <input type="file" accept=".csv,text/csv" disabled={clipsA.busy} onChange={async (e) => {
                const f = e.target.files?.[0];
                e.target.value = "";
                if (!f) return;
                const r = await clipsA.run(async () => api.importClips(await readFile(f), checkOnly));
                if (r) { setClipReport(r); if (!checkOnly) refresh(); }
              }} />
              <span className="btn">Upload clips.csv</span>
            </label>
            <label className="check">
              <input type="checkbox" checked={checkOnly} onChange={(e) => setCheckOnly(e.target.checked)} />
              Check only (don't save)
            </label>
          </div>
          <Msg state={clipsA.state} />
          {clipReport && <ClipImportReport report={clipReport} />}
          <div className="divider" />
          <div className="row">
            <label className="field inline">
              <span>Raters per clip</span>
              <input type="number" min={1} max={10} value={raters} onChange={(e) => setRaters(e.target.value)} className="num" />
            </label>
            <label className="field inline">
              <span>Shuffle seed</span>
              <input type="number" value={seed} onChange={(e) => setSeed(e.target.value)} className="num" />
            </label>
            <button className="btn primary" disabled={assignA.busy} onClick={async () => {
              const r = await assignA.run(() => api.assign(Number(raters) || null, Number(seed) || 0),
                (x) => `Handed out ${x.new_assignments} new clip${x.new_assignments === 1 ? "" : "s"}.`);
              if (r) refresh();
            }}>Hand out clips</button>
          </div>
          <Msg state={assignA.state} />
        </Section>

        <Section title="Progress" hint="Clip-rating coverage.">
          <div><button className="btn small" disabled={covA.busy} onClick={refresh}>Refresh</button></div>
          <Msg state={covA.state?.error ? covA.state : null} />
          {coverage && (
            <>
              <div className="stats">
                <Stat n={coverage.clips_total} label="clips" />
                <Stat n={coverage.clips_with_enough_valid} label={`with ${coverage.raters_per_clip}+ good ratings`} />
                <Stat n={coverage.clips_under_assigned} label="need more raters" />
                <Stat n={coverage.latest_status_counts.uncertain} label="“can't tell”" />
                <Stat n={coverage.latest_status_counts.unusable} label="“bad audio”" />
              </div>
              <div className="tablewrap">
                <table>
                  <thead><tr><th>Person</th><th>Given</th><th>Done</th><th>Skipped</th><th>Left</th></tr></thead>
                  <tbody>
                    {coverage.per_annotator.map((p) => (
                      <tr key={p.annotator_id}><td>{p.annotator_id}</td><td>{p.assigned}</td><td>{p.complete}</td><td>{p.skipped}</td><td>{p.pending}</td></tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <h3>Needs a look ({coverage.needs_review.length})</h3>
              {coverage.needs_review.length === 0 ? <p className="muted small">Nothing right now.</p> : (
                <div className="tablewrap">
                  <table>
                    <thead><tr><th>Clip</th><th>Good ratings</th><th>Bad audio</th><th>Why</th><th /></tr></thead>
                    <tbody>{coverage.needs_review.map((it) => <ReviewRow key={it.clip_id} item={it} onDone={refresh} />)}</tbody>
                  </table>
                </div>
              )}
              {coverage.flags.length > 0 && (
                <>
                  <h3>Flagged ({coverage.flags.length})</h3>
                  <ul className="small">{coverage.flags.map((f) => <li key={f.id}><span className="mono">{f.clip_id}</span>{f.note ? ` — ${f.note}` : ""}</li>)}</ul>
                </>
              )}
            </>
          )}
        </Section>

        <Section title="Downloads">
          <div className="row">
            <button className="btn" onClick={() => dlA.run(() => downloadExport(`/api/export/annotations.csv${latestOnly ? "?latest_only=true" : ""}`, "annotations.csv"))}>Ratings (annotations.csv)</button>
            <label className="check"><input type="checkbox" checked={latestOnly} onChange={(e) => setLatestOnly(e.target.checked)} /> latest version only</label>
          </div>
          <div className="row">
            <button className="btn" onClick={() => dlA.run(() => downloadExport("/api/export/labels.csv", "labels.csv"))}>Combined labels (labels.csv)</button>
            <button className="btn" onClick={() => dlA.run(() => downloadExport("/api/export/assignment_status.csv", "assignment_status.csv"))}>Who has what (assignment_status.csv)</button>
            <button className="btn" onClick={() => dlA.run(() => downloadExport("/api/export/speaker_segments.csv", "speaker_segments.csv"))}>Speaker sections (speaker_segments.csv)</button>
          </div>
          <Msg state={dlA.state} />
        </Section>
      </main>
    </div>
  );
}

function Stat({ n, label }) {
  return <div className="stat"><div className="n">{n}</div><div className="label">{label}</div></div>;
}

function RoundRow({ r, onDone }) {
  const a = useAction();
  const pct = r.duration_sec ? Math.round((100 * r.marked_sec) / r.duration_sec) : 0;
  const status = { open: "Not started", in_progress: "In progress", done: "Done" }[r.status] || r.status;
  return (
    <tr>
      <td>{r.title} <span className="muted small mono">{r.round_id}</span></td>
      <td>{fmt(r.duration_sec)}</td>
      <td>{status}</td>
      <td>{r.claimed_by || "—"}</td>
      <td>{pct}% · {r.n_segments} sections</td>
      <td>
        {r.claimed_by && (
          <button className="btn small" disabled={a.busy} onClick={async () => {
            if (!window.confirm(`Release ${r.title}? ${r.claimed_by} will lose ownership and anyone can pick it up. Marked sections are kept.`)) return;
            if (await a.run(() => api.releaseRound(r.round_id))) onDone();
          }}>Release</button>
        )}
        {a.state?.error && <div className="err-text small">{a.state.error}</div>}
      </td>
    </tr>
  );
}

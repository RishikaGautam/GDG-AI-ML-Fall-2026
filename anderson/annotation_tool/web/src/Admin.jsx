import { useCallback, useEffect, useState } from "react";
import { api, authRequired, currentUser, downloadExport, getAdminToken, isAdmin, setAdminToken } from "./api.js";
import { TopBar } from "./Layout.jsx";
import { PERMISSIONS, recordingStatus, shortUrl } from "./AddRecording.jsx";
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
  const [recs, setRecs] = useState(null);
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

  const loadRecs = useCallback(async () => {
    try { setRecs(await api.recordings()); } catch { /* shown by other sections */ }
  }, []);

  const refresh = useCallback(async () => {
    const list = await peopleA.run(() => api.people());
    if (list) { setPeople(list); loadRounds(); loadRecs(); }
    const c = await covA.run(() => api.coverage());
    if (c) setCoverage(c);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { refresh(); }, [refresh]);

  const nameOf = (id) => people?.find((p) => p.annotator_id === id)?.name || id;

  if (authRequired() && !isAdmin()) {
    return (
      <div className="app">
        <TopBar back="home" />
        <main className="page"><h1>Admin</h1><div className="empty">This page is for organisers only.</div></main>
      </div>
    );
  }

  return (
    <div className="app">
      <TopBar back="home" right={<span className="muted small">Admin</span>} />
      <main className="page wide admin">
        <h1>Admin</h1>

        <PeopleSection people={people} setPeople={setPeople} loadState={peopleA.state} />

        <Section title="Recordings" hint="Everything added with “Add a recording”. Recordings waiting for permission aren't downloaded until you set one of the cleared options.">
          <div><button className="btn small" onClick={loadRecs}>Refresh</button></div>
          {recs && recs.length === 0 && <p className="muted small">Nothing added yet. <a href="#/add">Add a recording</a></p>}
          {recs && recs.length > 0 && (
            <div className="tablewrap">
              <table>
                <thead><tr><th>Recording</th><th>Added by</th><th>Permission</th><th>Status</th></tr></thead>
                <tbody>{recs.map((r) => <RecordingRow key={r.id} r={r} nameOf={nameOf} onDone={loadRecs} />)}</tbody>
              </table>
            </div>
          )}
        </Section>

        <Section title="Rounds" hint="Full debate recordings for “Mark who's speaking”. Upload rounds.csv (round_id, source_id, title, audio_path, side_a, side_b).">
          <label className="file">
            <input type="file" accept=".csv,text/csv" disabled={roundsA.busy} onChange={async (e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (!f) return;
              const r = await roundsA.run(async () => api.importRounds(await readFile(f)));
              if (r) { setRoundReport(r); loadRounds(); }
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
                    <RoundRow key={r.round_id} r={r} nameOf={nameOf} onDone={loadRounds} />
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
                      <tr key={p.annotator_id}><td>{nameOf(p.annotator_id)}</td><td>{p.assigned}</td><td>{p.complete}</td><td>{p.skipped}</td><td>{p.pending}</td></tr>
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
          <div className="row">
            <button className="btn" onClick={() => dlA.run(() => downloadExport("/api/export/sources.csv", "sources.csv"))}>Recordings &amp; permissions (sources.csv)</button>
            <button className="btn" onClick={() => dlA.run(() => downloadExport("/api/export/debates.csv", "debates.csv"))}>Teams &amp; results (debates.csv)</button>
          </div>
          <Msg state={dlA.state} />
        </Section>

        {!authRequired() && (
          <details className="more advanced">
            <summary>Advanced</summary>
            <Section title="Admin key" hint="Only needed if the server was started with an admin key. Saved in this browser.">
              <div className="row">
                <input type="password" value={token} placeholder="Admin key" onChange={(e) => setToken(e.target.value)} />
                <button className="btn" onClick={() => { setAdminToken(token.trim()); keyA.setState({ ok: "Saved" }); refresh(); }}>Save</button>
              </div>
              <Msg state={keyA.state} />
            </Section>
          </details>
        )}
      </main>
    </div>
  );
}

function Stat({ n, label }) {
  return <div className="stat"><div className="n">{n}</div><div className="label">{label}</div></div>;
}

function RoundRow({ r, nameOf, onDone }) {
  const a = useAction();
  const pct = r.duration_sec ? Math.round((100 * r.marked_sec) / r.duration_sec) : 0;
  const status = { open: "Not started", in_progress: "In progress", done: "Done" }[r.status] || r.status;
  return (
    <tr>
      <td><a href={`#/round/${encodeURIComponent(r.round_id)}`}>{r.title}</a> <span className="muted small mono">{r.round_id}</span>
        {r.status === "done" && <div><a className="small" href={`#/round/${encodeURIComponent(r.round_id)}/clips`}>Check clips</a></div>}</td>
      <td>{fmt(r.duration_sec)}</td>
      <td>{status}</td>
      <td>{r.claimed_by ? nameOf(r.claimed_by) : "—"}</td>
      <td>{pct}% · {r.n_segments} sections</td>
      <td>
        {r.claimed_by && (
          <button className="btn small" disabled={a.busy} onClick={async () => {
            if (!window.confirm(`Release ${r.title}? ${nameOf(r.claimed_by)} will lose ownership and anyone can pick it up. Marked sections are kept.`)) return;
            if (await a.run(() => api.releaseRound(r.round_id))) onDone();
          }}>Release</button>
        )}
        {a.state?.error && <div className="err-text small">{a.state.error}</div>}
      </td>
    </tr>
  );
}

// ------------------------------------------------------------------ people

function CodeBox({ person, code, onClose }) {
  const link = `${window.location.origin}${window.location.pathname}#/login?code=${encodeURIComponent(code)}`;
  const [copied, setCopied] = useState("");
  const copy = async (text, what) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(what);
    } catch {
      window.prompt("Copy this:", text);
    }
  };
  return (
    <div className="code-box" role="status">
      <div className="row-between">
        <b>Access code for {person}</b>
        <button className="linklike small" onClick={onClose}>Done</button>
      </div>
      <div className="code">{code}</div>
      <div className="row">
        <button className="btn primary" onClick={() => copy(code, "code")}>{copied === "code" ? "Copied ✓" : "Copy code"}</button>
        <button className="btn" onClick={() => copy(link, "link")}>{copied === "link" ? "Copied ✓" : "Copy sign-in link"}</button>
      </div>
      <p className="small">This is shown only once. Send it to them privately (a direct message, not a group chat).</p>
    </div>
  );
}

function PeopleSection({ people, setPeople, loadState }) {
  const [name, setName] = useState("");
  const [role, setRole] = useState("rater");
  const [shown, setShown] = useState(null); // {person, code}
  const a = useAction();
  const me = currentUser()?.annotator_id;

  const reload = async () => { const l = await api.people(); setPeople(l); };

  async function add(e) {
    e.preventDefault();
    const n = name.trim();
    if (!n) return;
    const r = await a.run(() => api.addPerson(n, role));
    if (r) {
      setShown({ person: r.name, code: r.code });
      setName("");
      setRole("rater");
      reload().catch(() => {});
    }
  }

  return (
    <Section title="People" hint="Everyone who can sign in. Each person gets their own access code.">
      <Msg state={loadState?.error ? loadState : null} />
      {shown && <CodeBox person={shown.person} code={shown.code} onClose={() => setShown(null)} />}
      <form className="row" onSubmit={add}>
        <input value={name} maxLength={80} placeholder="Name, e.g. Rae Kim" aria-label="Name" onChange={(e) => setName(e.target.value)} />
        <select value={role} aria-label="Role" className="auto" onChange={(e) => setRole(e.target.value)}>
          <option value="rater">Teammate</option>
          <option value="admin">Organiser (admin)</option>
        </select>
        <button className="btn primary" disabled={a.busy || !name.trim()}>Add person</button>
      </form>
      <Msg state={a.state} />
      {people && people.length === 0 && <p className="muted small">Nobody yet.</p>}
      {people && people.length > 0 && (
        <div className="tablewrap">
          <table>
            <thead><tr><th>Name</th><th>ID</th><th>Role</th><th>Status</th><th /></tr></thead>
            <tbody>
              {people.map((p) => (
                <PersonRow key={p.annotator_id} p={p} isMe={p.annotator_id === me} setPeople={setPeople}
                           onCode={(code) => setShown({ person: p.name || p.annotator_id, code })} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  );
}

function PersonRow({ p, isMe, setPeople, onCode }) {
  const a = useAction();
  const label = p.name || p.annotator_id;
  return (
    <tr className={p.active ? "" : "inactive"}>
      <td>{label}{isMe && <span className="muted small"> (you)</span>}</td>
      <td className="mono">{p.annotator_id}</td>
      <td>{p.role === "admin" ? "Organiser" : "Teammate"}</td>
      <td>{p.active ? (p.has_code ? "Active" : "Active · no code yet") : "Deactivated"}</td>
      <td>
        <div className="row tight wrap">
          <button className="btn small" disabled={a.busy} onClick={async () => {
            if (!window.confirm(isMe
              ? "Make a new code for yourself? Your old code stops working and you'll be signed out — copy the new code before leaving this page."
              : `Make a new code for ${label}? Their old code stops working and they'll be signed out.`)) return;
            const r = await a.run(() => api.resetCode(p.annotator_id));
            if (r) onCode(r.code);
          }}>New code</button>
          <button className="btn small" disabled={a.busy || isMe} onClick={async () => {
            const to = p.role === "admin" ? "rater" : "admin";
            const r = await a.run(() => api.setRole(p.annotator_id, to));
            if (r) setPeople(r);
          }}>{p.role === "admin" ? "Make teammate" : "Make organiser"}</button>
          <button className={`btn small ${p.active ? "danger-text" : ""}`} disabled={a.busy || isMe} onClick={async () => {
            if (p.active && !window.confirm(`Deactivate ${label}? They'll be signed out and can't sign in until reactivated.`)) return;
            const r = await a.run(() => api.setActive(p.annotator_id, !p.active));
            if (r) setPeople(r);
          }}>{p.active ? "Deactivate" : "Reactivate"}</button>
        </div>
        {a.state?.error && <div className="err-text small">{a.state.error}</div>}
      </td>
    </tr>
  );
}

// ------------------------------------------------------------------ recordings

function RecordingRow({ r, nameOf, onDone }) {
  const a = useAction();
  const [perm, setPerm] = useState("");
  const [notes, setNotes] = useState("");
  const st = recordingStatus(r);
  const permLabel = PERMISSIONS.find((p) => p.value === r.license_permission)?.label || r.license_permission;
  return (
    <tr>
      <td>
        <div>{r.round_id && r.status === "ready" ? <a href={`#/round/${encodeURIComponent(r.round_id)}`}>{r.title}</a> : r.title}</div>
        <div className="muted small">{r.method === "upload" ? "Uploaded file" : <a href={r.source_url} target="_blank" rel="noreferrer">{shortUrl(r.source_url)}</a>}</div>
      </td>
      <td>{r.created_by ? nameOf(r.created_by) : "—"}</td>
      <td>
        {r.status === "needs_permission" ? (
          <div className="stack tight">
            <select value={perm} onChange={(e) => setPerm(e.target.value)} aria-label="Permission">
              <option value="">Set permission…</option>
              {PERMISSIONS.filter((p) => p.value !== "permission_pending").map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
            </select>
            {perm && (
              <>
                <input className="small-input wide" value={notes} placeholder="Where's the permission? (optional)" onChange={(e) => setNotes(e.target.value)} />
                <button className="btn small primary" disabled={a.busy} onClick={async () => {
                  const res = await a.run(() => api.setPermission(r.id, perm, notes.trim()));
                  if (res) onDone();
                }}>Save and start download</button>
              </>
            )}
          </div>
        ) : permLabel}
        {a.state?.error && <div className="err-text small">{a.state.error}</div>}
      </td>
      <td>
        <span className={`pill ${st.tone}`}>{st.text}</span>
        {r.status === "failed" && r.error && <div className="err-text small">{r.error}</div>}
      </td>
    </tr>
  );
}

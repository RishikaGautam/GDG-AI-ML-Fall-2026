import { useEffect, useState } from "react";
import { api, getAnnotator } from "./api.js";
import { TopBar } from "./Layout.jsx";
import { fmt } from "./util.js";

export function roundStatus(r, me) {
  if (r.status === "done") return { text: r.claimed_by && r.claimed_by !== me ? `Done — ${r.claimed_by}` : "Done", tone: "done" };
  if (r.status === "in_progress" && r.claimed_by) {
    return r.claimed_by === me
      ? { text: "In progress — you", tone: "mine" }
      : { text: `In progress — ${r.claimed_by}`, tone: "other" };
  }
  return { text: "Not started", tone: "open" };
}

export default function Rounds() {
  const me = getAnnotator();
  const [rounds, setRounds] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.rounds(me).then(setRounds).catch((e) => setError(e.message));
  }, [me]);

  // Your own unfinished rounds first, then open ones, then everything else.
  const order = (r) => {
    const s = roundStatus(r, me).tone;
    return { mine: 0, open: 1, other: 2, done: 3 }[s];
  };
  const sorted = rounds ? [...rounds].sort((a, b) => order(a) - order(b)) : null;

  return (
    <div className="app">
      <TopBar back="home" />
      <main className="page">
        <h1>Mark who's speaking</h1>
        <p className="lede">Pick a round. You'll listen and press a button each time a different person starts talking.</p>
        {error && <div className="alert error">{error}</div>}
        {!sorted && !error && <p className="muted">Loading…</p>}
        {sorted && sorted.length === 0 && (
          <div className="empty">No rounds yet. Check back once the organiser has added some.</div>
        )}
        <div className="list">
          {sorted?.map((r) => {
            const st = roundStatus(r, me);
            const pct = r.duration_sec ? Math.min(100, (100 * r.marked_sec) / r.duration_sec) : 0;
            const locked = st.tone === "other" || (st.tone === "done" && r.claimed_by && r.claimed_by !== me);
            return (
              <a key={r.round_id} className={`round-card ${locked ? "locked" : ""}`}
                 href={`#/round/${encodeURIComponent(r.round_id)}`}>
                <div className="round-main">
                  <h2>{r.title}</h2>
                  <div className="muted small">{fmt(r.duration_sec)} long</div>
                </div>
                <div className="round-side">
                  <span className={`pill ${st.tone}`}>{st.text}</span>
                  <div className="mini-progress" title={`${Math.round(pct)}% of the audio marked`}>
                    <div className="bar"><div style={{ width: `${pct}%` }} /></div>
                    <span className="small muted">{Math.round(pct)}% marked</span>
                  </div>
                </div>
                {st.tone === "other" && (
                  <div className="round-note">{r.claimed_by} is working on this — you can look but not change it.</div>
                )}
              </a>
            );
          })}
        </div>
      </main>
    </div>
  );
}

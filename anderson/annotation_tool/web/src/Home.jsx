import { useEffect, useState } from "react";
import { api, displayName, getAnnotator, isAdmin } from "./api.js";
import { TopBar } from "./Layout.jsx";

const Icon = ({ children }) => (
  <div className="task-icon" aria-hidden>
    <svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" strokeWidth="1.8"
         strokeLinecap="round" strokeLinejoin="round">{children}</svg>
  </div>
);

export default function Home() {
  const me = getAnnotator();
  const [rounds, setRounds] = useState(null);
  const [progress, setProgress] = useState(null);
  const [recs, setRecs] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.rounds(me).then(setRounds).catch((e) => setError(e.message));
    api.progress(me).then(setProgress).catch((e) => setError(e.message));
    api.recordings().then((l) => setRecs(l.filter((r) => !r.deleted_at))).catch(() => {});
  }, [me]);

  const left = rounds ? rounds.filter((r) => r.status !== "done").length : null;
  const ratePct = progress?.assigned ? (100 * progress.complete) / progress.assigned : 0;
  const working = recs ? recs.filter((r) => ["queued", "downloading", "converting"].includes(r.status)).length : 0;
  const name = displayName();

  return (
    <div className="app">
      <TopBar />
      <main className="page wide">
        <h1 className="greeting">Hi {name}. What would you like to do?</h1>
        {error && <div className="alert error">{error}</div>}
        <div className="task-grid three">
          <a className="task-card" href="#/add">
            <Icon><path d="M12 5v14M5 12h14" /></Icon>
            <h2>Add a recording</h2>
            <p>Upload an MP3 of a debate.</p>
            <div className="task-foot">
              {working ? `${working} getting ready…` : recs ? `${recs.length} added so far` : ""}
            </div>
          </a>
          <a className="task-card" href="#/rounds">
            <Icon><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></Icon>
            <h2>Mark who's speaking</h2>
            <p>Listen to a full debate round and mark when each person talks.</p>
            <div className="task-foot">
              {left == null ? "…" : left === 0 ? "All rounds done" : `${left} round${left === 1 ? "" : "s"} to do`}
            </div>
          </a>
          <a className="task-card" href="#/rate">
            <Icon><path d="M4 15v-3a8 8 0 0 1 16 0v3" /><rect x="3" y="14" width="4" height="6" rx="1.5" /><rect x="17" y="14" width="4" height="6" rx="1.5" /></Icon>
            <h2>Rate clips</h2>
            <p>Listen to short clips and say what emotion you hear.</p>
            <div className="task-foot">
              {progress ? (
                progress.assigned === 0 ? <span className="muted">No clips yet</span> : (
                  <>
                    <span>You rated {progress.complete} of {progress.assigned}{progress.needed ? ` · ${progress.needed} still need ratings` : ""}</span>
                    <div className="bar"><div style={{ width: `${ratePct}%` }} /></div>
                  </>
                )
              ) : "…"}
            </div>
          </a>
        </div>
        <p className="admin-link"><a href="#/clips">All clips: pick any clip to rate →</a></p>
        <p className="admin-link"><a href="#/results">Results: by debate and speaker →</a></p>
        {isAdmin() && (
          <p className="admin-link"><a href="#/admin">Admin: people, recordings and downloads →</a></p>
        )}
      </main>
    </div>
  );
}

import { useEffect, useState } from "react";
import { api, getAnnotator } from "./api.js";
import { TopBar } from "./Layout.jsx";

export default function Home() {
  const me = getAnnotator();
  const [rounds, setRounds] = useState(null);
  const [progress, setProgress] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.rounds(me).then(setRounds).catch((e) => setError(e.message));
    api.progress(me).then(setProgress).catch((e) => setError(e.message));
  }, [me]);

  const left = rounds ? rounds.filter((r) => r.status !== "done").length : null;
  const ratePct = progress?.assigned ? (100 * progress.complete) / progress.assigned : 0;

  return (
    <div className="app">
      <TopBar />
      <main className="page">
        <h1 className="greeting">Hi {me}. What would you like to do?</h1>
        {error && <div className="alert error">{error}</div>}
        <div className="task-grid">
          <a className="task-card" href="#/rounds">
            <div className="task-icon" aria-hidden><svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></svg></div>
            <h2>Mark who's speaking</h2>
            <p>Listen to a full debate round and mark when each person talks.</p>
            <div className="task-foot">
              {left == null ? "…" : left === 0 ? "All rounds done" : `${left} round${left === 1 ? "" : "s"} to do`}
            </div>
          </a>
          <a className="task-card" href="#/rate">
            <div className="task-icon" aria-hidden><svg viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><path d="M4 15v-3a8 8 0 0 1 16 0v3" /><rect x="3" y="14" width="4" height="6" rx="1.5" /><rect x="17" y="14" width="4" height="6" rx="1.5" /></svg></div>
            <h2>Rate clips</h2>
            <p>Listen to short clips and say what emotion you hear.</p>
            <div className="task-foot">
              {progress ? (
                <>
                  <span>{progress.complete} of {progress.assigned} done</span>
                  <div className="bar"><div style={{ width: `${ratePct}%` }} /></div>
                </>
              ) : "…"}
            </div>
          </a>
        </div>
      </main>
      <footer className="footer"><a href="#/admin">Admin</a></footer>
    </div>
  );
}

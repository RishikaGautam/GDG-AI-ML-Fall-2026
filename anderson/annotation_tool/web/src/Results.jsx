import { useCallback, useEffect, useState } from "react";
import { api, downloadExport } from "./api.js";
import { TopBar } from "./Layout.jsx";

const NAMES = { ANG: "Angry", DIS: "Disgusted", FEA: "Afraid", HAP: "Happy", NEU: "Neutral", SAD: "Sad" };
const REFRESH_MS = 15000;

function mix(r) {
  return Object.keys(NAMES).filter((e) => r[`p_${e}`] > 0)
    .sort((a, b) => r[`p_${b}`] - r[`p_${a}`])
    .map((e) => `${NAMES[e]} ${Math.round(r[`p_${e}`] * 100)}%`).join(", ");
}

function emotion(r) {
  if (r.n_valid_raters === 0) return "—";
  return NAMES[r.consensus_emotion] || "Tie";
}

// Combined labels for every kept clip; refreshes on its own.
export default function Results() {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const load = useCallback(() => api.results().then((r) => { setRows(r); setError(""); })
    .catch((e) => setError(e.message)), []);
  useEffect(() => {
    load();
    const id = setInterval(load, REFRESH_MS);
    return () => clearInterval(id);
  }, [load]);

  async function download() {
    try { await downloadExport("/api/results.csv", "labels.csv"); setError(""); } catch (e) { setError(e.message); }
  }
  const rated = rows?.filter((r) => r.n_valid_raters > 0).length ?? 0;

  return (
    <div className="app">
      <TopBar back="home" />
      <main className="page wide">
        <h1>Results</h1>
        <p className="lede">Emotion labels so far, combined across raters. Updates by itself.</p>
        {error && <div className="alert error">{error}</div>}
        {!rows && !error && <p className="muted">Loading…</p>}
        {rows && (
          <>
            <div className="row">
              <button className="btn primary" onClick={download}>Download labels.csv</button>
              <span className="muted">{rated} of {rows.length} clips rated</span>
            </div>
            {rows.length === 0 ? <div className="empty">No clips yet.</div> : (
              <div className="tablewrap">
                <table>
                  <thead><tr><th>Clip</th><th>Emotion</th><th>Mix</th><th>Delivery</th><th>Ratings</th><th>Other answers</th><th></th></tr></thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={r.clip_id}>
                        <td>{r.clip_id}</td>
                        <td>{emotion(r)}</td>
                        <td className="muted">{mix(r) || "—"}</td>
                        <td>{r.mean_strength == null ? "—" : r.mean_strength.toFixed(1)}</td>
                        <td>{r.n_valid_raters} of {r.n_assigned}</td>
                        <td className="muted">{[r.n_uncertain && `${r.n_uncertain} can't tell`, r.n_unusable && `${r.n_unusable} bad audio`].filter(Boolean).join(", ")}</td>
                        <td>{r.n_valid_raters > 1 && r.agreement_flag === "review" ? <span className="pill other" title={r.review_reasons.join(", ")}>Raters differ</span> : ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </main>
    </div>
  );
}

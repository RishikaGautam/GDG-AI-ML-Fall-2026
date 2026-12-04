import { useEffect, useRef, useState } from "react";
import { api, getAnnotator } from "./api.js";
import { TopBar } from "./Layout.jsx";
import { fmtPrecise } from "./util.js";

// Every kept clip, open to everyone. Shows no labels, so ratings stay blind.
export default function AllClips() {
  const me = getAnnotator();
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const [show, setShow] = useState("all");
  const [playing, setPlaying] = useState(null);
  const audio = useRef(null);
  useEffect(() => { api.allClips(me).then(setRows).catch((e) => setError(e.message)); }, [me]);

  function play(id) {
    const a = audio.current;
    if (playing === id) { a.pause(); return; }
    a.src = `/api/clips/${encodeURIComponent(id)}/audio?annotator_id=${encodeURIComponent(me)}`;
    a.play().then(() => setPlaying(id)).catch(() => setError("Couldn't play that clip."));
  }
  const list = (rows || []).filter((r) => show === "all" || (show === "mine") === (r.status === "complete"));
  const groups = [...new Set(list.map((r) => r.debate_id))];

  return (
    <div className="app">
      <TopBar back="home" />
      <main className="page">
        <h1>All clips</h1>
        <p className="lede">Rate any clip, even if others already have.</p>
        {error && <div className="alert error">{error}</div>}
        {!rows && !error && <p className="muted">Loading…</p>}
        <audio ref={audio} preload="none" onPause={() => setPlaying(null)} onEnded={() => setPlaying(null)} />
        {rows && (
          <>
            <label className="field inline"><span>Show</span>
              <select value={show} onChange={(e) => setShow(e.target.value)}>
                <option value="all">All clips</option>
                <option value="todo">Clips I haven't rated</option>
                <option value="mine">Clips I rated</option>
              </select></label>
            {list.length === 0 && <div className="empty">No clips here.</div>}
            {groups.map((g) => (
              <details key={g} open={groups.length === 1} className="result-speaker">
                <summary><b>{g}</b> <span className="muted">({list.filter((r) => r.debate_id === g).length})</span></summary>
                <div className="tablewrap"><table>
                  <thead><tr><th /><th>Time</th><th>Length</th><th>Answers so far</th><th /></tr></thead>
                  <tbody>
                    {list.filter((r) => r.debate_id === g).map((r) => (
                      <tr key={r.clip_id}>
                        <td><button className="btn small" aria-label={playing === r.clip_id ? "Pause" : "Play"} onClick={() => play(r.clip_id)}>{playing === r.clip_id ? "❚❚" : "▶"}</button></td>
                        <td>{fmtPrecise(r.start_sec)}</td>
                        <td>{(r.end_sec - r.start_sec).toFixed(1)}s</td>
                        <td>{r.answers}</td>
                        <td><a className="btn small" href={`#/rate/${encodeURIComponent(r.clip_id)}`}>{r.status === "complete" ? "Change my answer" : "Rate"}</a></td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              </details>
            ))}
          </>
        )}
      </main>
    </div>
  );
}

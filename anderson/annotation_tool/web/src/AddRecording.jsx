import { useCallback, useEffect, useRef, useState } from "react";
import { api, authRequired, getAnnotator, uploadForm } from "./api.js";
import { TopBar } from "./Layout.jsx";

const DEBATE_TYPES = [
  { value: "college", label: "College" },
  { value: "high_school", label: "High school" },
  { value: "political", label: "Political" },
];
const BUSY = ["queued", "downloading", "converting"];

const BLANK = { title: "", recording_date: "", debate_type: "college", side_a: "", side_b: "" };
const isMp3 = (file) => /\.mp3$/i.test(file.name);

export function fmtSize(bytes) {
  if (bytes == null) return "";
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  if (bytes >= 1e6) return `${Math.round(bytes / 1e6)} MB`;
  return `${Math.max(1, Math.round(bytes / 1e3))} KB`;
}

export function recordingStatus(r) {
  switch (r.status) {
    case "needs_permission": return { text: "Waiting for permission", tone: "other" };
    case "queued": return { text: "Queued", tone: "open" };
    case "downloading": return { text: "Downloading…", tone: "mine" };
    case "converting": return { text: "Converting…", tone: "mine" };
    case "ready": return { text: "Ready to mark", tone: "done" };
    case "failed": return { text: "Failed", tone: "failed" };
    default: return { text: r.status, tone: "open" };
  }
}

export default function AddRecording() {
  const [f, setF] = useState(BLANK);
  const [file, setFile] = useState(null);
  const [progress, setProgress] = useState(null); // 0..1 while uploading
  const [error, setError] = useState("");
  const [added, setAdded] = useState(null);
  const set = (patch) => setF((x) => ({ ...x, ...patch }));
  const fileRef = useRef(null);

  function problem() {
    if (!f.title.trim()) return "Give it a short name.";
    if (!file) return "Choose an MP3 file.";
    if (!isMp3(file)) return "That isn't an MP3 file. Please choose an .mp3.";
    return "";
  }

  async function submit(e) {
    e.preventDefault();
    const p = problem();
    if (p) { setError(p); return; }
    setError("");
    setAdded(null);
    const fd = new FormData();
    const fields = {
      title: f.title.trim(), debate_type: f.debate_type, recording_date: f.recording_date,
      side_a: f.side_a.trim(), side_b: f.side_b.trim(),
    };
    if (!authRequired()) fields.annotator_id = getAnnotator();
    for (const [k, v] of Object.entries(fields)) fd.append(k, v);
    fd.append("file", file);
    setProgress(0);
    try {
      const rec = await uploadForm("/api/recordings", fd, setProgress);
      setAdded(rec);
      setF(BLANK);
      setFile(null);
      if (fileRef.current) fileRef.current.value = "";
      window.dispatchEvent(new Event("annot:recordings-changed"));
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (err) {
      setError(err.message);
    } finally {
      setProgress(null);
    }
  }

  const uploading = progress != null;

  return (
    <div className="app">
      <TopBar back="home" />
      <main className="page">
        <h1>Add a recording</h1>
        <p className="lede">Upload an MP3 of a debate. It shows up in “Mark who's speaking” when it's ready.</p>

        {added && (
          <div className="alert ok">
            Added “{added.title}”.{" "}
            It's being prepared now. See the list below.
          </div>
        )}

        <form className="card stack form" onSubmit={submit} noValidate>
          <label className="field">
            <span>Name</span>
            <input value={f.title} maxLength={200} onChange={(e) => set({ title: e.target.value })}
                   placeholder="e.g. GSL 2016 Finals: Oregon vs. Washburn" />
            <small className="muted">A short name so people can find it.</small>
          </label>

          <fieldset className="choice">
            <legend>MP3 file</legend>
            <label className="file-pick">
              <input ref={fileRef} type="file" accept=".mp3,audio/mpeg"
                     onChange={(e) => { setFile(e.target.files?.[0] || null); setError(""); }} />
              <span className="btn">{file ? "Choose a different file" : "Choose an MP3…"}</span>
              <span className="muted small">{file ? `${file.name} · ${fmtSize(file.size)}` : "MP3 only"}</span>
            </label>
          </fieldset>

          <div className="grid2">
            <label className="field">
              <span>Date of the debate <Opt /></span>
              <input type="date" value={f.recording_date} onChange={(e) => set({ recording_date: e.target.value })} />
            </label>
            <label className="field">
              <span>Kind of debate</span>
              <select value={f.debate_type} onChange={(e) => set({ debate_type: e.target.value })}>
                {DEBATE_TYPES.map((d) => <option key={d.value} value={d.value}>{d.label}</option>)}
              </select>
            </label>
            <label className="field">
              <span>Side A <Opt /></span>
              <input value={f.side_a} onChange={(e) => set({ side_a: e.target.value })} placeholder="e.g. Oregon" />
            </label>
            <label className="field">
              <span>Side B <Opt /></span>
              <input value={f.side_b} onChange={(e) => set({ side_b: e.target.value })} placeholder="e.g. Washburn" />
            </label>
          </div>

          {error && <div className="alert error">{error}</div>}
          {uploading && (
            <div className="upload-progress" aria-live="polite">
              <div className="bar"><div style={{ width: `${Math.round(progress * 100)}%` }} /></div>
              <span className="small muted">
                {progress < 1 ? `Uploading… ${Math.round(progress * 100)}% — keep this page open` : "Uploaded, saving…"}
              </span>
            </div>
          )}
          <div>
            <button className="btn primary big" disabled={uploading}>
              {uploading ? "Uploading…" : "Add recording"}
            </button>
          </div>
        </form>

        <RecordingList />
      </main>
    </div>
  );
}

const Opt = () => <span className="muted opt">(optional)</span>;

function RecordingList() {
  const [list, setList] = useState(null);
  const [error, setError] = useState("");
  const [retrying, setRetrying] = useState(null);

  const load = useCallback(async () => {
    try {
      setList(await api.recordings());
      setError("");
    } catch (e) {
      setError(e.message);
    }
  }, []);

  useEffect(() => {
    load();
    const h = () => load();
    window.addEventListener("annot:recordings-changed", h);
    return () => window.removeEventListener("annot:recordings-changed", h);
  }, [load]);

  // Poll while anything is still being fetched.
  const busy = list?.some((r) => BUSY.includes(r.status));
  useEffect(() => {
    if (!busy) return;
    const id = setInterval(load, 5000);
    return () => clearInterval(id);
  }, [busy, load]);

  async function retry(r) {
    setRetrying(r.id);
    try {
      await api.retryRecording(r.id);
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setRetrying(null);
    }
  }

  async function remove(r) {
    const n = r.n_ratings;
    const msg = `Delete “${r.title}”? It will be hidden for everyone, including ${r.n_clips} clips and ${n} rating${n === 1 ? "" : "s"}. `
      + "Anyone can restore it from the Deleted list on this page.";
    if (!window.confirm(msg)) return;
    await change(() => api.deleteRecording(r.id, getAnnotator()), r.id);
  }

  async function change(fn, id) {
    setRetrying(id);
    try {
      await fn();
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setRetrying(null);
    }
  }

  const live = list?.filter((r) => !r.deleted_at);
  const gone = list?.filter((r) => r.deleted_at) || [];

  return (
    <section className="recordings">
      <h2>Recordings</h2>
      {error && <div className="alert error">{error}</div>}
      {!list && !error && <p className="muted">Loading…</p>}
      {live && live.length === 0 && <p className="muted">Nothing added yet.</p>}
      <ul className="rec-list">
        {live?.map((r) => {
          const st = recordingStatus(r);
          return (
            <li key={r.id} className="rec-row">
              <div className="rec-main">
                <div className="rec-title">{r.title}</div>
                <div className="muted small">
                  {r.method === "upload" ? "Uploaded file" : <a href={r.source_url} target="_blank" rel="noreferrer">{shortUrl(r.source_url)}</a>}
                </div>
                {r.status === "failed" && (
                  <div className="small err-text">
                    {r.error || "Something went wrong."}
                    {r.method === "url" && " Upload it as an MP3 instead."}
                  </div>
                )}
              </div>
              <div className="rec-side">
                <span className={`pill ${st.tone}`}>{st.text}</span>
                {r.status === "ready" && r.round_id && (
                  <a className="btn small" href={`#/round/${encodeURIComponent(r.round_id)}`}>Mark speakers</a>
                )}
                {r.status === "failed" && (
                  <button className="btn small" disabled={retrying === r.id} onClick={() => retry(r)}>
                    {retrying === r.id ? "Trying…" : "Try again"}
                  </button>
                )}
                {!BUSY.includes(r.status) && (
                  <button className="btn small danger-text" disabled={retrying === r.id} onClick={() => remove(r)}>Delete</button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {gone.length > 0 && (
        <details>
          <summary className="muted">Deleted ({gone.length})</summary>
          <ul className="rec-list">
            {gone.map((r) => (
              <li key={r.id} className="rec-row">
                <div className="rec-main">
                  <div className="rec-title">{r.title}</div>
                  <div className="muted small">Deleted{r.deleted_by ? ` by ${r.deleted_by}` : ""} · {r.n_clips} clips, {r.n_ratings} ratings kept</div>
                </div>
                <div className="rec-side">
                  <button className="btn small" disabled={retrying === r.id}
                          onClick={() => change(() => api.restoreRecording(r.id, getAnnotator()), r.id)}>Restore</button>
                </div>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

export function shortUrl(u) {
  if (!u) return "";
  try {
    const x = new URL(u);
    const s = x.host.replace(/^www\./, "") + x.pathname + x.search;
    return s.length > 48 ? s.slice(0, 47) + "…" : s;
  } catch {
    return u;
  }
}

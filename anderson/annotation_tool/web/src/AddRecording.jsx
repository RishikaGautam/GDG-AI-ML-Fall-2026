import { useCallback, useEffect, useRef, useState } from "react";
import { api, authRequired, getAnnotator, uploadForm } from "./api.js";
import { TopBar } from "./Layout.jsx";

export const PERMISSIONS = [
  { value: "granted", label: "The owner gave us permission" },
  { value: "official_download", label: "The owner offers a download" },
  { value: "public_license", label: "It has a reuse license (e.g. Creative Commons)" },
  { value: "permission_pending", label: "Not yet — save it for later" },
];
const DEBATE_TYPES = [
  { value: "college", label: "College" },
  { value: "high_school", label: "High school" },
  { value: "political", label: "Political" },
];
const OUTCOMES = [
  { value: "unknown", label: "No official result" },
  { value: "official_judge_decision", label: "Judges' decision" },
  { value: "official_ballot_score", label: "Official ballot / score" },
  { value: "post_debate_audience_vote", label: "Audience vote after the debate" },
  { value: "post_debate_poll", label: "Poll after the debate" },
];
const ACCEPT = "audio/*,video/*,.mp3,.m4a,.mp4,.webm,.wav,.flac,.ogg,.opus,.mov,.aac,.mkv";
const BUSY = ["queued", "downloading", "converting"];

const BLANK = {
  title: "", how: "link", source_url: "", tournament: "", round_name: "", recording_date: "",
  debate_type: "college", side_a: "", side_b: "", license_permission: "", access_notes: "",
  outcome_type: "unknown", winner_side: "", result_source_url: "",
};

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

  const teams = [f.side_a.trim(), f.side_b.trim()].filter(Boolean);
  const hasResult = f.outcome_type !== "unknown";

  function problem() {
    if (!f.title.trim()) return "Give it a short name.";
    if (f.how === "link") {
      if (!f.source_url.trim()) return "Paste the link.";
      if (!/^https?:\/\//i.test(f.source_url.trim())) return "The link should start with http:// or https://";
    } else if (!file) return "Choose a file to upload.";
    if (!f.license_permission) return "Pick one of the permission options.";
    if (f.winner_side && !teams.includes(f.winner_side)) return "The winner has to be one of the two teams.";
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
      title: f.title.trim(), license_permission: f.license_permission, access_notes: f.access_notes.trim(),
      debate_type: f.debate_type, recording_date: f.recording_date, tournament: f.tournament.trim(),
      round_name: f.round_name.trim(), side_a: f.side_a.trim(), side_b: f.side_b.trim(),
      outcome_type: f.outcome_type, winner_side: hasResult ? f.winner_side : "",
      result_source_url: hasResult ? f.result_source_url.trim() : "",
    };
    if (f.how === "link") fields.source_url = f.source_url.trim();
    if (!authRequired()) fields.annotator_id = getAnnotator();
    for (const [k, v] of Object.entries(fields)) fd.append(k, v);
    if (f.how === "file") fd.append("file", file);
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
        <p className="lede">Paste a link to a debate or upload the file. The site fetches the audio and it shows up in “Mark who's speaking” when it's ready.</p>

        {added && (
          <div className="alert ok">
            Added “{added.title}”.{" "}
            {added.status === "needs_permission"
              ? "It's saved and will be fetched once someone confirms permission."
              : "It's being fetched now — see the list below."}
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
            <legend>Where's the recording?</legend>
            <div className="seg" role="radiogroup">
              <label className={f.how === "link" ? "on" : ""}>
                <input type="radio" name="how" checked={f.how === "link"} onChange={() => set({ how: "link" })} />
                Paste a link
              </label>
              <label className={f.how === "file" ? "on" : ""}>
                <input type="radio" name="how" checked={f.how === "file"} onChange={() => set({ how: "file" })} />
                Upload a file
              </label>
            </div>
            {f.how === "link" ? (
              <label className="field">
                <span className="sr-only">Link</span>
                <input type="url" inputMode="url" value={f.source_url} placeholder="https://www.youtube.com/watch?v=…"
                       onChange={(e) => set({ source_url: e.target.value })} />
                <small className="muted">YouTube, Vimeo or a direct link to an audio/video file. If a YouTube link fails, download the file and upload it instead.</small>
              </label>
            ) : (
              <div className="stack tight">
                <label className="file-pick">
                  <input ref={fileRef} type="file" accept={ACCEPT}
                         onChange={(e) => setFile(e.target.files?.[0] || null)} />
                  <span className="btn">{file ? "Choose a different file" : "Choose a file…"}</span>
                  <span className="muted small">{file ? `${file.name} · ${fmtSize(file.size)}` : "Audio or video, e.g. .mp3, .m4a, .mp4, .wav"}</span>
                </label>
              </div>
            )}
          </fieldset>

          <div className="grid2">
            <label className="field">
              <span>Tournament <Opt /></span>
              <input value={f.tournament} onChange={(e) => set({ tournament: e.target.value })} placeholder="e.g. Golden State League 2016" />
            </label>
            <label className="field">
              <span>Round <Opt /></span>
              <input value={f.round_name} onChange={(e) => set({ round_name: e.target.value })} placeholder="e.g. Finals" />
            </label>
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
              <span>First team <Opt /></span>
              <input value={f.side_a} onChange={(e) => set({ side_a: e.target.value })} placeholder="e.g. Oregon" />
            </label>
            <label className="field">
              <span>Second team <Opt /></span>
              <input value={f.side_b} onChange={(e) => set({ side_b: e.target.value })} placeholder="e.g. Washburn" />
            </label>
          </div>

          <fieldset className="choice">
            <legend>Are we allowed to use it?</legend>
            <div className="radios">
              {PERMISSIONS.map((p) => (
                <label key={p.value} className={`radio-row ${f.license_permission === p.value ? "on" : ""}`}>
                  <input type="radio" name="perm" value={p.value} checked={f.license_permission === p.value}
                         onChange={() => set({ license_permission: p.value })} />
                  {p.label}
                </label>
              ))}
            </div>
            {f.license_permission === "permission_pending" && (
              <p className="muted small">We'll save the details but won't fetch the audio until someone confirms permission.</p>
            )}
            <label className="field">
              <span>Where's the permission? <Opt /></span>
              <input value={f.access_notes} onChange={(e) => set({ access_notes: e.target.value })}
                     placeholder="e.g. email from Utah debate, 3 Dec" />
            </label>
          </fieldset>

          <details className="more">
            <summary>Official result (only if you found one)</summary>
            <div className="stack">
              <p className="muted small">
                Only fill this in if there's a published result. Please don't guess who won. Nobody who
                marks or rates this recording will see it.
              </p>
              <label className="field">
                <span>Kind of result</span>
                <select value={f.outcome_type} onChange={(e) => set({ outcome_type: e.target.value, ...(e.target.value === "unknown" ? { winner_side: "" } : {}) })}>
                  {OUTCOMES.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              </label>
              {hasResult && (
                <>
                  <label className="field">
                    <span>Winner</span>
                    <select value={f.winner_side} onChange={(e) => set({ winner_side: e.target.value })}
                            disabled={teams.length === 0}>
                      <option value="">{teams.length ? "Pick a team" : "Enter the team names above first"}</option>
                      {teams.map((t) => <option key={t} value={t}>{t}</option>)}
                    </select>
                  </label>
                  <label className="field">
                    <span>Link to the result</span>
                    <input type="url" value={f.result_source_url} placeholder="https://…"
                           onChange={(e) => set({ result_source_url: e.target.value })} />
                  </label>
                </>
              )}
            </div>
          </details>

          {error && <div className="alert error">{error}</div>}
          {uploading && f.how === "file" && (
            <div className="upload-progress" aria-live="polite">
              <div className="bar"><div style={{ width: `${Math.round(progress * 100)}%` }} /></div>
              <span className="small muted">
                {progress < 1 ? `Uploading… ${Math.round(progress * 100)}% — keep this page open` : "Uploaded, saving…"}
              </span>
            </div>
          )}
          <div>
            <button className="btn primary big" disabled={uploading}>
              {uploading ? (f.how === "file" ? "Uploading…" : "Adding…") : "Add recording"}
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

  return (
    <section className="recordings">
      <h2>Recordings</h2>
      {error && <div className="alert error">{error}</div>}
      {!list && !error && <p className="muted">Loading…</p>}
      {list && list.length === 0 && <p className="muted">Nothing added yet.</p>}
      <ul className="rec-list">
        {list?.map((r) => {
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
                    {r.method === "url" && " If this is a YouTube link, try downloading the file and uploading it instead."}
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
              </div>
            </li>
          );
        })}
      </ul>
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

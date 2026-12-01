import { useState } from "react";
import { api, getAnnotator, setAnnotator } from "./api.js";
import { navigate } from "./util.js";

export default function Login({ onDone }) {
  const [id, setId] = useState(getAnnotator());
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    const v = id.trim();
    if (!v) return;
    setBusy(true);
    setError("");
    try {
      const r = await api.login(v);
      setAnnotator(r.annotator_id);
      navigate("");
      onDone?.();
    } catch (err) {
      setError(err.status === 404
        ? `We don't recognise "${v}". Check the ID you were given, or ask the organiser.`
        : err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="page signin">
      <div className="signin-box">
        <h1>DebateLens</h1>
        <p className="muted">Help us label debate audio.</p>
        <form className="stack" onSubmit={submit}>
          <label className="field">
            <span>Your ID (e.g. A01)</span>
            <input autoFocus value={id} onChange={(e) => setId(e.target.value)}
                   autoComplete="username" autoCapitalize="characters" spellCheck={false} />
          </label>
          <button className="btn primary big" disabled={busy || !id.trim()}>
            {busy ? "Signing in…" : "Continue"}
          </button>
          {error && <div className="alert error">{error}</div>}
        </form>
      </div>
    </main>
  );
}

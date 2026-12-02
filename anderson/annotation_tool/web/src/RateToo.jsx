import { useState } from "react";
import { api } from "./api.js";

// Whoever added or marked a recording can choose to be one of its raters.
export default function RateToo({ round, me, onChange }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  if (round.claimed_by !== me && round.uploaded_by !== me) return null;
  if (round.volunteer && round.volunteer !== me) {
    return <p className="muted small">{round.volunteer} chose to rate this recording's clips.</p>;
  }
  async function toggle(rate) {
    setBusy(true); setMsg(""); setError("");
    try {
      const r = await api.rateToo(round.round_id, me, rate);
      setMsg(!rate ? "Okay. Clips you haven't rated went back to the group."
        : r.already_full ? `You're a rater. ${r.already_full} clip(s) already had all their ratings, so you won't get those.`
        : "You're now one of the raters for this recording.");
      await onChange();
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  return (
    <div className="stack">
      <label className="row">
        <input type="checkbox" checked={round.volunteer === me} disabled={busy}
               onChange={(e) => toggle(e.target.checked)} />
        <span>I want to rate these clips too (you'll be one of the raters)</span>
      </label>
      {msg && <div className="alert ok">{msg} {round.volunteer === me && <a href="#/rate">Go to Rate clips</a>}</div>}
      {error && <div className="alert error">{error}</div>}
    </div>
  );
}

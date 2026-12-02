import { useCallback, useEffect, useRef, useState } from "react";
import { api, getAnnotator, isAdmin } from "./api.js";
import RateToo from "./RateToo.jsx";
import { TopBar } from "./Layout.jsx";
import { fmtPrecise, isTypingTarget } from "./util.js";

const REASONS = ["Two people talking", "Noise/applause", "Cut off mid-word", "Wrong speaker", "Silence"];

// "I'm done" on the round page may report a clip-cutting error; it's passed here by round id.
export const clipsErrors = {};

const draftKey = (id) => `annot.qc.${id}`;
function loadDraft(id) {
  try { return JSON.parse(localStorage.getItem(draftKey(id)) || "{}") || {}; } catch { return {}; }
}
function saveDraft(id, d) {
  try {
    if (Object.keys(d).length) localStorage.setItem(draftKey(id), JSON.stringify(d));
    else localStorage.removeItem(draftKey(id));
  } catch { /* ignore */ }
}

export default function ClipReview({ roundId }) {
  const me = getAnnotator();
  const [round, setRound] = useState(null);
  const [clips, setClips] = useState(null);
  const [local, setLocal] = useState(() => loadDraft(roundId)); // clip_id -> {qc_status, reason}
  const [cur, setCur] = useState(0);
  const [playingId, setPlayingId] = useState(null);
  const [loadError, setLoadError] = useState(clipsErrors[roundId] || "");
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  const audioRef = useRef(null);
  const rowRefs = useRef({});

  const load = useCallback(async () => {
    try {
      const r = await api.round(roundId, me);
      setRound(r);
      if (r.status === "done" && (r.claimed_by === me || isAdmin())) {
        const list = await api.roundClips(roundId, me);
        setClips(list);
        // Drop saved choices that no longer apply (clips re-cut, or already with raters).
        setLocal((d) => {
          const ids = new Map(list.map((c) => [c.clip_id, c]));
          const next = Object.fromEntries(Object.entries(d).filter(([k, v]) => {
            const c = ids.get(k);
            return c && !(c.n_assigned > 0) && !(c.qc_status === v.qc_status && (c.qc_reason || "") === (v.reason || ""));
          }));
          return next;
        });
      }
    } catch (e) {
      setLoadError(e.message);
    }
  }, [roundId, me]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { saveDraft(roundId, local); }, [roundId, local]);

  const statusOf = (c) => local[c.clip_id]?.qc_status ?? c.qc_status;
  const reasonOf = (c) => (local[c.clip_id] ? local[c.clip_id].reason : c.qc_reason) || "";
  const locked = (c) => c.n_assigned > 0;
  const changed = Object.keys(local).length;

  useEffect(() => {
    if (!changed) return;
    const warn = (e) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [changed]);

  // ------------------------------------------------------------ audio
  const play = (c) => {
    const a = audioRef.current;
    if (!a || !c) return;
    if (playingId === c.clip_id && !a.paused) { a.pause(); return; }
    if (a.dataset.clip !== c.clip_id) {
      a.src = c.audio_url;
      a.dataset.clip = c.clip_id;
    } else {
      a.currentTime = 0;
    }
    a.play().catch((e) => setError(`Couldn't play the clip: ${e.message}`));
  };

  // ------------------------------------------------------------ decisions
  function decide(c, qc_status, reason = null) {
    if (locked(c) && qc_status !== "approved") {
      setError("That clip is already with raters, so it has to stay kept.");
      return;
    }
    setError("");
    setDone("");
    setLocal((d) => {
      const next = { ...d };
      const same = c.qc_status === qc_status && (c.qc_reason || "") === (reason || "");
      if (same) delete next[c.clip_id];
      else next[c.clip_id] = { qc_status, reason: qc_status === "rejected" ? reason : null };
      return next;
    });
  }

  const go = (i, autoplay) => {
    if (!clips?.length) return;
    const n = Math.max(0, Math.min(clips.length - 1, i));
    setCur(n);
    rowRefs.current[clips[n].clip_id]?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    if (autoplay && n !== cur) play(clips[n]);
  };

  // ------------------------------------------------------------ keyboard
  const keyRef = useRef(null);
  keyRef.current = (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || isTypingTarget(e.target) || !clips?.length) return;
    const c = clips[cur];
    let handled = true;
    if (e.code === "Space") play(c);
    else if (e.code === "KeyK") { decide(c, "approved"); go(cur + 1, true); }
    else if (e.code === "KeyX") { if (!locked(c)) { decide(c, "rejected", reasonOf(c) || null); go(cur + 1, true); } }
    else if (e.code === "ArrowDown") go(cur + 1, false);
    else if (e.code === "ArrowUp") go(cur - 1, false);
    else handled = false;
    if (handled) {
      e.preventDefault();
      const ae = document.activeElement;
      if (ae && ae.tagName === "BUTTON") ae.blur();
    }
  };
  useEffect(() => {
    const h = (e) => keyRef.current(e);
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);

  // ------------------------------------------------------------ send
  async function send(extra = {}) {
    const all = { ...local, ...extra };
    let decisions = Object.entries(all).map(([clip_id, v]) => ({ clip_id, qc_status: v.qc_status, reason: v.reason || null }));
    if (!decisions.length) {
      // Nothing changed: re-send the kept clips so any that weren't handed out yet go out now.
      decisions = clips.filter((c) => c.qc_status === "approved").map((c) => ({ clip_id: c.clip_id, qc_status: "approved", reason: null }));
    }
    if (!decisions.length) { setError("Keep at least one clip first."); return; }
    const before = new Set(clips.filter(locked).map((c) => c.clip_id));
    setBusy(true);
    setError("");
    setDone("");
    try {
      await api.reviewClips(roundId, me, decisions);
      setLocal({});
      const list = await api.roundClips(roundId, me);
      setClips(list);
      const sent = list.filter((c) => locked(c) && !before.has(c.clip_id)).length;
      const waiting = list.filter((c) => c.qc_status === "approved" && !locked(c)).length;
      if (waiting > 0) {
        setDone(`Saved. ${sent ? `Sent ${sent} clip${sent === 1 ? "" : "s"} to raters. ` : ""}${waiting} kept clip${waiting === 1 ? " is" : "s are"} waiting for raters — there aren't enough people signed up yet. An admin can hand them out later.`);
      } else {
        setDone(sent ? `Sent ${sent} clip${sent === 1 ? "" : "s"} to raters. Thank you!` : "Saved.");
      }
    } catch (e) {
      setError(e.message);
      if (e.status === 409) load();
    } finally {
      setBusy(false);
    }
  }

  function keepAllRemaining() {
    const pending = clips.filter((c) => statusOf(c) === "pending");
    if (!window.confirm(`Keep all ${pending.length} clips you haven't checked and send every kept clip to raters?`)) return;
    const extra = Object.fromEntries(pending.map((c) => [c.clip_id, { qc_status: "approved", reason: null }]));
    setLocal((d) => ({ ...d, ...extra }));
    send(extra);
  }

  async function recut() {
    if (!window.confirm("Cut the clips again from your marked sections? Any keep / throw-out choices on this page will be cleared.")) return;
    setBusy(true);
    setError("");
    setDone("");
    try {
      const r = await api.makeClips(roundId, me);
      delete clipsErrors[roundId];
      setLoadError("");
      setLocal({});
      setDone(r.clips ? `Cut ${r.clips} clips.` : "");
      if (!r.clips) setError("No clips could be cut. Clips come from single-speaker sections at least 3 seconds long — reopen the round and check the marked sections.");
      setClips(await api.roundClips(roundId, me));
      setCur(0);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  // ------------------------------------------------------------ render
  const back = `round/${encodeURIComponent(roundId)}`;
  const shell = (body) => (
    <div className="app">
      <TopBar back={back} backLabel="Back to the round" />
      <main className="page">{body}</main>
    </div>
  );

  if (!round) {
    return shell(loadError
      ? <><div className="alert error">{loadError}</div><button className="btn" onClick={load}>Try again</button></>
      : <p className="muted">Loading…</p>);
  }
  if (round.status !== "done") {
    return shell(<>
      <h1>Check the clips</h1>
      <div className="empty">Finish marking this round first. Press “I'm done” on the <a href={`#/${back}`}>round page</a>.</div>
    </>);
  }
  if (!(round.claimed_by === me || isAdmin())) {
    return shell(<>
      <h1>{round.title}</h1>
      <div className="alert ok">Done. {round.claimed_by} marked this round and is checking its clips.</div>
    </>);
  }
  if (!clips) return shell(loadError ? <div className="alert error">{loadError}</div> : <p className="muted">Loading clips…</p>);

  const kept = clips.filter((c) => statusOf(c) === "approved").length;
  const tossed = clips.filter((c) => statusOf(c) === "rejected").length;
  const unchecked = clips.length - kept - tossed;
  const withRaters = clips.filter(locked).length;
  const anyToSend = changed > 0 || clips.some((c) => c.qc_status === "approved" && !locked(c));

  return (
    <div className="app">
      <TopBar back={back} backLabel="Back to the round" />
      <main className="page review">
        <h1>Check the clips</h1>
        <p className="lede">
          {round.title}: we cut {clips.length} short clip{clips.length === 1 ? "" : "s"} from the sections you marked.
          Listen to each one. Keep it if you hear <b>one person</b> clearly. Throw it out if not.
          Emotions are rated later, under Rate clips.
        </p>

        <RateToo round={round} me={me} onChange={load} />
        {loadError && <div className="alert error">{loadError}</div>}
        {clips.length === 0 && (
          <div className="empty stack center">
            <p>No clips were cut from this round yet.</p>
            <div><button className="btn primary" disabled={busy} onClick={recut}>{busy ? "Cutting…" : "Cut clips again"}</button></div>
          </div>
        )}

        {clips.length > 0 && (
          <>
            <details className="shortcuts">
              <summary>Keyboard shortcuts</summary>
              <ul>
                <li><kbd>Space</kbd> play the highlighted clip</li>
                <li><kbd>K</kbd> keep and go to the next · <kbd>X</kbd> throw out and go to the next</li>
                <li><kbd>↑</kbd> <kbd>↓</kbd> move up / down</li>
              </ul>
            </details>
            <audio ref={audioRef} preload="none"
                   onPlay={(e) => setPlayingId(e.currentTarget.dataset.clip)}
                   onPause={() => setPlayingId(null)} onEnded={() => setPlayingId(null)}
                   onError={() => { if (audioRef.current?.dataset.clip) setError("That clip's audio didn't load. Try again, or throw it out."); }} />
            <ul className="clip-list">
              {clips.map((c, i) => {
                const st = statusOf(c);
                const isLocked = locked(c);
                return (
                  <li key={c.clip_id} ref={(el) => { rowRefs.current[c.clip_id] = el; }}
                      className={`clip-row ${i === cur ? "current" : ""} ${st}`}
                      onClick={() => setCur(i)}>
                    <button className={`clip-play ${playingId === c.clip_id ? "on" : ""}`}
                            aria-label={playingId === c.clip_id ? "Pause" : "Play"}
                            onClick={(e) => { e.stopPropagation(); setCur(i); play(c); }}>
                      {playingId === c.clip_id ? "❚❚" : "▶"}
                    </button>
                    <div className="clip-info">
                      <div className="clip-speaker">{c.speaker_label || "Unknown speaker"}</div>
                      <div className="muted small">{fmtPrecise(c.start_sec)} – {fmtPrecise(c.end_sec)}</div>
                    </div>
                    <div className="clip-actions">
                      {isLocked ? (
                        <span className="pill done" title="Raters already have this clip">Kept · with raters</span>
                      ) : (
                        <div className="toggle" role="group" aria-label="Keep or throw out">
                          <button className={st === "approved" ? "on keep" : ""} aria-pressed={st === "approved"}
                                  onClick={(e) => { e.stopPropagation(); setCur(i); decide(c, st === "approved" ? "pending" : "approved"); }}>
                            Keep
                          </button>
                          <button className={st === "rejected" ? "on toss" : ""} aria-pressed={st === "rejected"}
                                  onClick={(e) => { e.stopPropagation(); setCur(i); decide(c, st === "rejected" ? "pending" : "rejected", reasonOf(c) || null); }}>
                            Throw out
                          </button>
                        </div>
                      )}
                    </div>
                    {st === "rejected" && !isLocked && (
                      <div className="clip-reasons">
                        <span className="muted small">Why? (optional)</span>
                        {REASONS.map((r) => (
                          <button key={r} className={`chip small ${reasonOf(c) === r ? "on" : ""}`}
                                  onClick={(e) => { e.stopPropagation(); decide(c, "rejected", reasonOf(c) === r ? null : r); }}>
                            {r}
                          </button>
                        ))}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>

            <div className="review-tools">
              <span className="muted small">Something wrong with the clips?</span>
              <button className="linklike small" disabled={busy || withRaters > 0} onClick={recut}
                      title={withRaters ? "Some clips are already with raters" : ""}>
                Cut clips again
              </button>
            </div>
          </>
        )}

        {error && <div className="alert error">{error}</div>}
        {done && <div className="alert ok">{done}</div>}
      </main>

      {clips.length > 0 && (
        <div className="sticky-bar">
          <div className="sticky-inner">
            <span className="counts">
              <b>{kept}</b> kept · <b>{tossed}</b> thrown out · <b>{unchecked}</b> not checked
              {withRaters > 0 && <span className="muted"> · {withRaters} with raters</span>}
            </span>
            <span className="row">
              {unchecked > 0 && (
                <button className="btn" disabled={busy} onClick={keepAllRemaining}>Keep all remaining</button>
              )}
              <button className="btn primary" disabled={busy || !anyToSend} onClick={() => send()}>
                {busy ? "Sending…" : "Send kept clips to raters"}
              </button>
            </span>
          </div>
        </div>
      )}
    </div>
  );
}

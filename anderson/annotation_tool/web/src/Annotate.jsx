import { useCallback, useEffect, useRef, useState } from "react";
import { api, getAnnotator } from "./api.js";
import { TopBar } from "./Layout.jsx";
import { isTypingTarget } from "./util.js";

const EMOTIONS = [
  { code: "ANG", label: "Angry", key: "A" },
  { code: "DIS", label: "Disgusted", key: "D" },
  { code: "FEA", label: "Afraid", key: "F" },
  { code: "HAP", label: "Happy", key: "H" },
  { code: "NEU", label: "Neutral", sub: "calm / no clear emotion", key: "N" },
  { code: "SAD", label: "Sad", key: "S" },
];
const DELIVERY_NAMES = { 1: "Very unclear", 2: "Unclear", 3: "OK", 4: "Clear", 5: "Very clear" };
const BAD_REASONS = ["Other people talking", "Applause/noise", "No speech", "Wrong speaker"];

const BLANK = { primary: null, secondary: null, strength: null, status: "valid",
                reasonChoice: "", reasonOther: "", notes: "" };

function formFrom(a) {
  if (!a) return { ...BLANK };
  const reason = a.reason || "";
  const known = BAD_REASONS.includes(reason);
  return {
    primary: a.primary_emotion || null,
    secondary: a.secondary_emotion || null,
    strength: a.strength ?? null,
    status: a.status || "valid",
    reasonChoice: reason ? (known ? reason : "Other") : "",
    reasonOther: reason && !known ? reason : "",
    notes: a.notes || "",
  };
}

const reasonOf = (f) => (f.reasonChoice === "Other" ? f.reasonOther.trim() : f.reasonChoice);

function missing(f) {
  if (f.status === "valid") {
    if (!f.primary && !f.strength) return "Pick an emotion and a delivery score to continue.";
    if (!f.primary) return "Pick the emotion you hear.";
    if (!f.strength) return "Pick a delivery score (1–5).";
  }
  if (f.status === "unusable" && !reasonOf(f)) {
    return f.reasonChoice === "Other" ? "Type what was wrong with the audio." : "Pick what was wrong with the audio.";
  }
  return "";
}

function ratedBy(c) {
  const n = c.n_answers;
  if (c.my_annotation) {
    const others = Math.max(0, n - 1);
    return others ? `rated by you and ${others} other${others === 1 ? "" : "s"}` : "rated by you only so far";
  }
  return n ? `rated by ${n} ${n === 1 ? "person" : "people"} so far` : "not rated by anyone yet";
}

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

export default function Annotate({ clipId = null }) {
  const me = getAnnotator();
  const [anchors, setAnchors] = useState(null);
  const [clip, setClip] = useState(null);
  const [queue, setQueue] = useState([]);
  const [progress, setProgress] = useState(null);
  const [form, setForm] = useState({ ...BLANK });
  const [initial, setInitial] = useState({ ...BLANK });
  const [finished, setFinished] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [saveError, setSaveError] = useState("");
  const [saved, setSaved] = useState("");
  const [playing, setPlaying] = useState(false);
  const [pos, setPos] = useState(0);
  const [audioError, setAudioError] = useState("");
  const audioRef = useRef(null);

  const refreshSide = useCallback(async () => {
    try {
      const [q, p] = await Promise.all([api.queue(me), api.progress(me)]);
      setQueue(q);
      setProgress(p);
    } catch (e) {
      setLoadError(e.message);
    }
  }, [me]);

  const showClip = useCallback((c) => {
    setClip(c);
    setFinished(false);
    const f = formFrom(c.my_annotation);
    setForm(f);
    setInitial(f);
    setSaveError("");
    setAudioError("");
    setPlaying(false);
    setPos(0);
  }, []);

  const loadNext = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const r = await api.next(me);
      if (r.done) { setFinished(true); setClip(null); } else showClip(r.clip);
      await refreshSide();
    } catch (e) {
      setLoadError(e.message);
    } finally {
      setLoading(false);
    }
  }, [me, refreshSide, showClip]);

  const loadClip = useCallback(async (id) => {
    setLoading(true);
    setLoadError("");
    try {
      showClip(await api.clip(id, me));
      await refreshSide();
    } catch (e) {
      setLoadError(e.message);
    } finally {
      setLoading(false);
    }
  }, [me, refreshSide, showClip]);

  useEffect(() => {
    api.meta().then((m) => setAnchors(m.strength_anchors)).catch((e) => setLoadError(e.message));
    if (clipId) loadClip(clipId); else loadNext();
  }, [clipId, loadClip, loadNext]);

  // Autoplay each new clip.
  useEffect(() => {
    const a = audioRef.current;
    if (!a || !clip) return;
    a.load();
    a.play().catch(() => {});
  }, [clip?.clip_id]); // eslint-disable-line react-hooks/exhaustive-deps

  // ------------------------------------------------------------ form updates
  const setPrimary = (code) => setForm((f) => (
    f.status === "unusable" ? f : { ...f, primary: code, secondary: f.secondary === code ? null : f.secondary }));
  const setSecondary = (code) => setForm((f) => {
    if (f.status === "unusable" || !f.primary || code === f.primary) return f;
    return { ...f, secondary: f.secondary === code ? null : code };
  });
  const setStrength = (n) => setForm((f) => (f.status === "unusable" ? f : { ...f, strength: n }));
  const setStatus = (s) => setForm((f) => ({ ...f, status: s }));

  // ------------------------------------------------------------ audio
  const togglePlay = () => {
    const a = audioRef.current;
    if (!a) return;
    if (a.paused) a.play().catch((e) => setAudioError(`Couldn't play: ${e.message}`));
    else a.pause();
  };
  const replay = () => {
    const a = audioRef.current;
    if (!a) return;
    a.currentTime = 0;
    a.play().catch((e) => setAudioError(`Couldn't play: ${e.message}`));
  };

  // ------------------------------------------------------------ actions
  const need = missing(form);
  const canSave = !!clip && !busy && !loading && !need;
  const dirty = !!clip && !same(form, initial);

  async function save() {
    if (!canSave) return;
    setBusy(true);
    setSaveError("");
    const bad = form.status === "unusable";
    const fields = {
      annotator_id: me,
      primary_emotion: bad ? null : form.primary,
      secondary_emotion: bad || !form.primary ? null : form.secondary,
      strength: bad ? null : form.strength,
      status: form.status,
      reason: bad ? reasonOf(form) : null,
      notes: form.notes.trim() || null, // kept even if the panel is closed so revisions never drop old notes
    };
    try {
      if (clip.my_annotation) await api.reviseAnnotation(clip.my_annotation.annotation_id, fields);
      else await api.createAnnotation({ ...fields, clip_id: clip.clip_id });
      setSaved("Saved");
      setTimeout(() => setSaved(""), 1800);
      await loadNext();
    } catch (e) {
      setSaveError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function skip() {
    if (!clip || busy) return;
    setBusy(true);
    setSaveError("");
    try {
      await api.skip(me, clip.clip_id);
      await loadNext();
    } catch (e) {
      setSaveError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const idx = clip ? clip.queue_index : 0; // 1-based
  const prevId = clip ? queue[idx - 2]?.clip_id : queue[queue.length - 1]?.clip_id;
  const nextId = clip ? queue[idx]?.clip_id : null;

  function go(id) {
    if (!id || busy) return;
    if (dirty && !window.confirm("You have changes on this clip that aren't saved. Leave anyway?")) return;
    loadClip(id);
  }

  // ------------------------------------------------------------ keyboard
  const keyRef = useRef(null);
  keyRef.current = (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (isTypingTarget(e.target) || !clip) return;
    const code = e.code || "";
    const letter = code.startsWith("Key") ? code.slice(3) : null;
    const emo = letter && EMOTIONS.find((x) => x.key === letter);
    let handled = true;
    if (code === "Space") togglePlay();
    else if (letter === "R" && !e.shiftKey) replay();
    else if (emo && e.shiftKey) setSecondary(emo.code);
    else if (emo) setPrimary(emo.code);
    else if (/^(Digit|Numpad)[1-5]$/.test(code)) setStrength(Number(code.slice(-1)));
    else if (code === "Enter" || code === "NumpadEnter") save();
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

  // ------------------------------------------------------------ render
  const pct = progress?.assigned ? (100 * progress.complete) / progress.assigned : 0;
  const progressText = progress && (
    <div className="rate-progress">
      <span>{progress.complete} of {progress.assigned} done</span>
      <div className="bar"><div style={{ width: `${pct}%` }} /></div>
    </div>
  );

  if (finished) {
    return (
      <div className="app">
        <TopBar back="home" right={progressText} />
        <main className="page narrow">
          <div className="done-box">
            {progress?.assigned !== 0 && <div className="done-check" aria-hidden>✓</div>}
            {progress?.assigned === 0 ? (
              <>
                <h1>No clips yet</h1>
                <p className="muted">Clips show up here once someone keeps them on “Check the clips”.</p>
              </>
            ) : (
              <>
                <h1>All done — thank you!</h1>
                <p className="muted">You've rated every clip. You can still go back and change an answer.</p>
              </>
            )}
            <div className="row center">
              <button className="btn" disabled={!prevId} onClick={() => go(prevId)}>← Review my last clip</button>
              <a className="btn primary" href="#/">Back to home</a>
            </div>
            {progress?.skipped > 0 && <p className="muted small">You skipped {progress.skipped}. They'll come back when you press "Check again".</p>}
            <button className="linklike small" onClick={loadNext}>Check again</button>
          </div>
        </main>
      </div>
    );
  }

  const bad = form.status === "unusable";
  const unsure = form.status === "uncertain";
  const dur = clip?.duration_sec || audioRef.current?.duration || 0;
  const saveLabel = bad ? "Save as “Bad audio” & next" : unsure ? "Save as “Can't tell” & next" : "Save & next";

  return (
    <div className="app">
      <TopBar back="home" right={progressText} />
      {loadError && <div className="page"><div className="alert error">{loadError}</div></div>}
      <main className="page narrow rate">
        <div className="clip-head">
          <span className="muted small">
            {clip ? `Clip ${clip.queue_index} of ${queue.length}` : loading ? "Loading…" : ""}
            {clip?.my_annotation && " · you already answered this one — saving will update it"}
            {clip && ` · ${ratedBy(clip)}`}
            {clip?.assignment_status === "skipped" && !clip.my_annotation && " · skipped earlier"}
          </span>
          {saved && <span className="saved-toast">✓ {saved}</span>}
        </div>

        <div className="clip-player">
          <audio ref={audioRef} src={clip?.audio_url} preload="auto"
                 onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)}
                 onEnded={() => setPlaying(false)}
                 onTimeUpdate={(e) => setPos(e.currentTarget.currentTime)}
                 onError={() => clip && setAudioError("This clip's audio didn't load. Try “Bad audio” or Skip.")} />
          <button className="playbtn huge" onClick={togglePlay} disabled={!clip} aria-label={playing ? "Pause" : "Play"}>
            {playing
              ? <svg viewBox="0 0 24 24" width="40" height="40" aria-hidden><path d="M6 5h4v14H6zM14 5h4v14h-4z" fill="currentColor" /></svg>
              : <svg viewBox="0 0 24 24" width="40" height="40" aria-hidden><path d="M8 5v14l11-7z" fill="currentColor" /></svg>}
          </button>
          <div className="clip-bar"><div style={{ width: `${dur ? Math.min(100, (100 * pos) / dur) : 0}%` }} /></div>
          <button className="linklike" onClick={replay} disabled={!clip}>↺ Play again</button>
          {audioError && <div className="alert error">{audioError}</div>}
        </div>

        {!bad && (
          <>
        <fieldset className="q">
          <legend>What emotion do you hear in the voice?</legend>
          <div className="chips big">
            {EMOTIONS.map((e) => (
              <button key={e.code} type="button" className={`chip ${form.primary === e.code ? "on" : ""}`}
                      aria-pressed={form.primary === e.code} onClick={() => setPrimary(e.code)}>
                {e.label}{e.sub && <small>{e.sub}</small>}
              </button>
            ))}
          </div>
        </fieldset>

        <fieldset className="q" disabled={!form.primary}>
          <legend>Anything else? <span className="muted">(optional)</span></legend>
          <div className="chips">
            <button type="button" className={`chip small ${!form.secondary ? "on" : ""}`}
                    aria-pressed={!form.secondary} onClick={() => setForm((f) => ({ ...f, secondary: null }))}>No</button>
            {EMOTIONS.map((e) => (
              <button key={e.code} type="button" className={`chip small ${form.secondary === e.code ? "on" : ""}`}
                      disabled={e.code === form.primary} aria-pressed={form.secondary === e.code}
                      onClick={() => setSecondary(e.code)}>
                {e.label}
              </button>
            ))}
          </div>
        </fieldset>

        <fieldset className="q">
          <legend>How clear and controlled is the delivery?</legend>
          <div className="scale">
            {[1, 2, 3, 4, 5].map((n) => (
              <button key={n} type="button" className={`scale-row ${form.strength === n ? "on" : ""}`}
                      aria-pressed={form.strength === n} onClick={() => setStrength(n)}>
                <span className="scale-n">{n}</span>
                <span className="scale-text">
                  <b>{DELIVERY_NAMES[n]}</b>
                  {anchors?.[n] && <span className="muted"> — {anchors[n]}</span>}
                </span>
              </button>
            ))}
          </div>
        </fieldset>

          </>
        )}

        {unsure && (
          <div className="panel">
            <div className="row-between">
              <b>Can't tell</b>
              <button className="linklike small" onClick={() => setStatus("valid")}>Cancel</button>
            </div>
            <p className="muted small">That's fine. Fill in what you can above, and add a note if it helps (optional).</p>
            <textarea rows={2} maxLength={1000} value={form.notes} placeholder="Optional note"
                      onChange={(e) => setForm({ ...form, notes: e.target.value })} />
          </div>
        )}
        {bad && (
          <div className="panel">
            <div className="row-between">
              <b>Bad audio — what's wrong?</b>
              <button className="linklike small" onClick={() => setStatus("valid")}>Cancel</button>
            </div>
            <div className="chips">
              {[...BAD_REASONS, "Other"].map((x) => (
                <button key={x} type="button" className={`chip small ${form.reasonChoice === x ? "on" : ""}`}
                        aria-pressed={form.reasonChoice === x}
                        onClick={() => setForm({ ...form, reasonChoice: x })}>
                  {x === "Other" ? "Other…" : x}
                </button>
              ))}
            </div>
            {form.reasonChoice === "Other" && (
              <input autoFocus maxLength={1000} value={form.reasonOther} placeholder="What was wrong?"
                     onChange={(e) => setForm({ ...form, reasonOther: e.target.value })} />
            )}
          </div>
        )}

        {saveError && <div className="alert error">{saveError}</div>}

        <div className="rate-actions">
          <button className="btn primary big wide" disabled={!canSave} onClick={save}>
            {busy ? "Saving…" : saveLabel}
          </button>
          {need && clip && <p className="muted small center">{need}</p>}
          <div className="text-actions">
            <button className="linklike" disabled={!prevId || busy} onClick={() => go(prevId)}>← Back</button>
            {!unsure && !bad && <button className="linklike" onClick={() => setStatus("uncertain")}>Can't tell</button>}
            {!bad && <button className="linklike" onClick={() => setStatus("unusable")}>Bad audio</button>}
            {clip && !clip.my_annotation && <button className="linklike" disabled={busy} onClick={skip}>Skip</button>}
            {clip?.my_annotation && nextId && <button className="linklike" disabled={busy} onClick={() => go(nextId)}>Forward →</button>}
          </div>
        </div>

        <details className="helpbox">
          <summary>How to rate</summary>
          <ul>
            <li>Rate the <b>voice</b>, not the argument or whether you agree.</li>
            <li>Loud doesn't mean angry. Fast doesn't mean afraid.</li>
            <li><b>Neutral</b> means no clear emotion — use it often if that's what you hear.</li>
            <li>Only add a second emotion if you clearly hear one.</li>
            <li><b>Delivery</b> is about clarity, pace and control — not accent, opinion, or who won.</li>
            <li>Not sure? Use <b>Can't tell</b>. Noise, other voices, or no speech? Use <b>Bad audio</b>.</li>
          </ul>
        </details>
        <details className="helpbox">
          <summary>Keyboard shortcuts</summary>
          <ul className="kbd-list">
            <li><kbd>Space</kbd> play / pause, <kbd>R</kbd> play again</li>
            <li><kbd>A</kbd> <kbd>D</kbd> <kbd>F</kbd> <kbd>H</kbd> <kbd>N</kbd> <kbd>S</kbd> pick the emotion</li>
            <li><kbd>Shift</kbd> + letter: second emotion (press again to clear)</li>
            <li><kbd>1</kbd>–<kbd>5</kbd> delivery score</li>
            <li><kbd>Enter</kbd> save &amp; next</li>
          </ul>
        </details>
      </main>
    </div>
  );
}

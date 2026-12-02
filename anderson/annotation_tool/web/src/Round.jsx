import { useCallback, useEffect, useRef, useState } from "react";
import { api, getAnnotator, isAdmin } from "./api.js";
import { clipsErrors } from "./ClipReview.jsx";
import RateToo from "./RateToo.jsx";
import { TopBar } from "./Layout.jsx";
import { roundStatus } from "./Rounds.jsx";
import { fmt, fmtPrecise, isTypingTarget, navigate, parseTime } from "./util.js";

// One color per speaker (white text on all of them, fine in light and dark).
const COLORS = ["#2f6fdf", "#d9480f", "#2b8a3e", "#9c36b5", "#c2255c", "#0b7285", "#9a6b00", "#5f3dc4", "#4c6ef5"];
const SPEEDS = [1, 1.25, 1.5, 2];
const MIN_LEN = 0.3; // sections shorter than this are ignored

const optValue = (kind, speakerId) => (kind === "speaker" ? `s:${speakerId}` : kind);
const fromOpt = (v) => (v.startsWith("s:") ? { kind: "speaker", speaker_id: v.slice(2) } : { kind: v, speaker_id: null });
const r2 = (x) => Math.round(x * 100) / 100;

let draftSeq = 0;

// Server says "overlaps another section (12.5s–40.0s)"; show times as m:ss.
const human = (msg) => msg
  .replace(/^Overlaps another section/i, "This overlaps a section you already marked")
  .replace(/(\d+(?:\.\d+)?)s\b/g, (_, n) => fmtPrecise(parseFloat(n)));

export default function Round({ roundId }) {
  const me = getAnnotator();
  const [r, setR] = useState(null);
  const [loadError, setLoadError] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [open, setOpenState] = useState(null); // {kind, speaker_id, start}
  const [drafts, setDrafts] = useState([]);    // unsaved sections the server refused
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [rate, setRate] = useState(1);
  const [editingSpeakers, setEditingSpeakers] = useState(false);
  const [busy, setBusy] = useState(false);
  const [clipsNote, setClipsNote] = useState("");
  const [showHelp, setShowHelp] = useState(() => {
    try { return localStorage.getItem("annot.hideMarkHelp") !== "1"; } catch { return true; }
  });

  const audioRef = useRef(null);
  const openRef = useRef(null);
  const timeRef = useRef(0);
  const chain = useRef(Promise.resolve()); // serialises saves so responses can't arrive out of order

  const setOpen = (v) => { openRef.current = v; setOpenState(v); };

  const load = useCallback(async () => {
    try {
      setR(await api.round(roundId, me));
      setLoadError("");
    } catch (e) {
      setLoadError(e.message);
    }
  }, [roundId, me]);

  useEffect(() => { load(); }, [load]);

  const flash = (msg) => { setNotice(msg); setTimeout(() => setNotice(""), 3000); };

  // ------------------------------------------------------------ saving
  function saveSection(sec) {
    const body = { annotator_id: me, kind: sec.kind, speaker_id: sec.speaker_id,
                   start_sec: r2(sec.start_sec), end_sec: r2(sec.end_sec) };
    const p = chain.current.then(async () => {
      try {
        setR(await api.addSegment(roundId, body));
        setError("");
        return true;
      } catch (e) {
        setDrafts((d) => [...d, { ...body, id: `draft-${++draftSeq}`, draft: true, error: human(e.message) }]);
        setError("One section wasn't saved. It's kept below (dashed red) so you can fix the times and try again.");
        return false;
      }
    });
    chain.current = p.catch(() => {});
    return p;
  }

  function closeOpen(t) {
    const cur = openRef.current;
    if (!cur) return;
    setOpen(null);
    const end = Math.min(t, r?.duration_sec ?? t);
    if (end - cur.start >= MIN_LEN) {
      saveSection({ kind: cur.kind, speaker_id: cur.speaker_id, start_sec: cur.start, end_sec: end });
    } else if (end < cur.start) {
      flash("That section was dropped because you jumped back before it started.");
    }
  }

  // Save anything still recording if the person leaves the page.
  useEffect(() => {
    const warn = (e) => { if (openRef.current) { e.preventDefault(); e.returnValue = ""; } };
    window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("beforeunload", warn);
      const cur = openRef.current;
      if (cur && timeRef.current - cur.start >= MIN_LEN) {
        api.addSegment(roundId, { annotator_id: me, kind: cur.kind, speaker_id: cur.speaker_id,
                                  start_sec: r2(cur.start), end_sec: r2(timeRef.current) }).catch(() => {});
      }
    };
  }, [roundId, me]);

  // ------------------------------------------------------------ audio
  const audio = () => audioRef.current;
  const now = () => audio()?.currentTime ?? timeRef.current;
  const togglePlay = () => {
    const a = audio();
    if (!a) return;
    if (a.paused) a.play().catch((e) => setError(`Couldn't play the audio: ${e.message}`));
    else a.pause();
  };
  const seek = (t) => {
    const a = audio();
    if (!a) return;
    const dur = r?.duration_sec || a.duration || 0;
    a.currentTime = Math.max(0, Math.min(dur, t));
    timeRef.current = a.currentTime;
    setTime(a.currentTime);
  };
  const skip = (d) => seek(now() + d);
  const playFrom = (t) => { seek(t); audio()?.play().catch(() => {}); };

  useEffect(() => { if (audio()) audio().playbackRate = rate; }, [rate, r?.round_id]);

  // Smooth playhead while playing.
  useEffect(() => {
    if (!playing) return;
    let id;
    const tick = () => {
      const a = audio();
      if (a) { timeRef.current = a.currentTime; setTime(a.currentTime); }
      id = requestAnimationFrame(tick);
    };
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  }, [playing]);

  // ------------------------------------------------------------ marking
  function press(btn) {
    const t = now();
    const cur = openRef.current;
    if (cur && cur.kind === btn.kind && cur.speaker_id === btn.speaker_id) return; // already on
    closeOpen(t);
    setOpen({ kind: btn.kind, speaker_id: btn.speaker_id, start: t });
  }
  const stop = () => closeOpen(now());

  // ------------------------------------------------------------ derived
  const speakers = r?.speakers || [];
  const colorOf = (kind, speakerId) => {
    if (kind !== "speaker") return null;
    const i = speakers.findIndex((s) => s.speaker_id === speakerId);
    return COLORS[(i < 0 ? 0 : i) % COLORS.length];
  };
  const labelOf = (kind, speakerId) => {
    if (kind === "crosstalk") return "Several people";
    if (kind === "other") return "Not a debater";
    return speakers.find((s) => s.speaker_id === speakerId)?.label || "Unknown speaker";
  };
  const buttons = [
    ...speakers.map((s, i) => ({ key: i < 9 ? String(i + 1) : null, kind: "speaker", speaker_id: s.speaker_id,
                                 label: s.label, color: COLORS[i % COLORS.length] })),
  ];
  const extraButtons = [
    { key: "C", kind: "crosstalk", speaker_id: null, label: "Several people at once" },
    { key: "O", kind: "other", speaker_id: null, label: "Not a debater", sub: "judge, host or silence" },
  ];

  const readOnly = !!r && (r.status === "done" || (r.claimed_by && r.claimed_by !== me));
  const othersRound = !!r && r.claimed_by && r.claimed_by !== me;
  const needsSpeakers = !!r && !readOnly && (speakers.length === 0 || editingSpeakers);
  const marking = !!r && !readOnly && !needsSpeakers;

  // ------------------------------------------------------------ keyboard
  const keyRef = useRef(null);
  keyRef.current = (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (isTypingTarget(e.target) || !r || needsSpeakers) return;
    const c = e.code || "";
    let handled = true;
    if (c === "Space") togglePlay();
    else if (c === "ArrowLeft") skip(e.shiftKey ? -15 : -5);
    else if (c === "ArrowRight") skip(e.shiftKey ? 15 : 5);
    else if (marking && /^(Digit|Numpad)[1-9]$/.test(c)) {
      const b = buttons[Number(c.slice(-1)) - 1];
      if (b) press(b); else handled = false;
    } else if (marking && c === "KeyC") press(extraButtons[0]);
    else if (marking && c === "KeyO") press(extraButtons[1]);
    else if (marking && (c === "Digit0" || c === "Numpad0" || c === "Escape")) stop();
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

  // ------------------------------------------------------------ actions
  async function finish() {
    if (!window.confirm("Mark this round as done? We'll cut it into short clips for you to check next.")) return;
    audio()?.pause();
    stop();
    setBusy(true);
    try {
      await chain.current;
      const out = await api.roundDone(roundId, me);
      setR(out);
      setError("");
      if (out.clips_error) clipsErrors[roundId] = out.clips_error;
      else delete clipsErrors[roundId];
      if (out.clips_made > 0) navigate(`round/${encodeURIComponent(roundId)}/clips`);
      else setClipsNote(out.clips_error || "No clips could be cut from this round. Clips come from single-speaker sections at least 3 seconds long.");
    } catch (e) {
      setError(human(e.message));
    } finally {
      setBusy(false);
    }
  }
  async function reopen() {
    setBusy(true);
    try {
      setR(await api.roundReopen(roundId, me));
      setError("");
    } catch (e) {
      setError(human(e.message));
    } finally {
      setBusy(false);
    }
  }
  const updateSaved = async (seg, body) => {
    setR(await api.editSegment(roundId, seg.id, { annotator_id: me, ...body }));
  };
  const deleteSaved = async (seg) => {
    if (!window.confirm(`Delete this section (${labelOf(seg.kind, seg.speaker_id)}, ${fmt(seg.start_sec)}–${fmt(seg.end_sec)})?`)) return;
    try {
      setR(await api.deleteSegment(roundId, seg.id, me));
    } catch (e) {
      setError(human(e.message));
    }
  };
  const retryDraft = async (d, body) => {
    setR(await api.addSegment(roundId, { annotator_id: me, ...body }));
    setDrafts((ds) => ds.filter((x) => x.id !== d.id));
    setError("");
  };
  const discardDraft = (d) => setDrafts((ds) => ds.filter((x) => x.id !== d.id));

  // ------------------------------------------------------------ render
  if (loadError && !r) {
    return (
      <div className="app">
        <TopBar back="rounds" backLabel="All rounds" />
        <main className="page"><div className="alert error">{loadError}</div>
          <button className="btn" onClick={load}>Try again</button></main>
      </div>
    );
  }
  if (!r) {
    return <div className="app"><TopBar back="rounds" backLabel="All rounds" /><main className="page"><p className="muted">Loading…</p></main></div>;
  }

  const st = roundStatus(r, me);
  const dur = r.duration_sec || 0;
  const marked = r.segments.reduce((s, x) => s + (x.end_sec - x.start_sec), 0);
  const sections = [...drafts, ...[...r.segments].sort((a, b) => b.start_sec - a.start_sec)];

  return (
    <div className="app">
      <TopBar back="rounds" backLabel="All rounds" />
      <main className="page wide">
        <div className="title-row">
          <div>
            <h1>{r.title}</h1>
            <div className="muted small">
              {fmt(dur)} long · {Math.round(dur ? (100 * marked) / dur : 0)}% marked
              {marking && speakers.length > 0 && (
                <> · <button className="linklike" onClick={() => setEditingSpeakers(true)}>Edit speakers</button></>
              )}
            </div>
          </div>
          <span className={`pill ${st.tone}`}>{st.text}</span>
        </div>

        {othersRound && (
          <div className="alert info">{r.claimed_by} is working on this round. You can listen, but only {r.claimed_by} can change it.</div>
        )}
        {r.status === "done" && !othersRound && (
          <div className="alert ok row-between">
            <span>This round is done. Thank you!</span>
            <span className="row">
              <button className="btn" disabled={busy} onClick={reopen}>Reopen to make changes</button>
              <a className="btn primary" href={`#/round/${encodeURIComponent(roundId)}/clips`}>Check the clips →</a>
            </span>
          </div>
        )}
        {r.status === "done" && othersRound && isAdmin() && (
          <div className="alert info row-between">
            <span>Admin: you can check this round's clips.</span>
            <a className="btn" href={`#/round/${encodeURIComponent(roundId)}/clips`}>Check the clips →</a>
          </div>
        )}
        {r.status === "done" && othersRound && (
          <RateToo round={r} me={me} onChange={async () => setR(await api.round(roundId, me))} />
        )}
        {clipsNote && r.status === "done" && (
          <div className="alert error">
            {clipsNote} You can reopen the round to fix sections, or try cutting again on the{" "}
            <a href={`#/round/${encodeURIComponent(roundId)}/clips`}>clips page</a>.
          </div>
        )}
        {error && <div className="alert error">{error}</div>}
        {notice && <div className="alert info">{notice}</div>}

        {needsSpeakers ? (
          <SpeakerSetup r={r} me={me} first={speakers.length === 0}
                        onSaved={(d) => { setR(d); setEditingSpeakers(false); }}
                        onCancel={speakers.length ? () => setEditingSpeakers(false) : null} />
        ) : (
          <>
            {marking && showHelp && (
              <div className="help">
                <div>
                  <p><b>How this works</b></p>
                  <p>Press a speaker's button when they start talking. Press the next person's button when someone else takes over.</p>
                  <p>Mark cross-examination or people talking over each other as <b>Several people</b>. You don't need to be perfect to the second.</p>
                </div>
                <button className="linklike small" onClick={() => {
                  setShowHelp(false);
                  try { localStorage.setItem("annot.hideMarkHelp", "1"); } catch { /* ignore */ }
                }}>Hide</button>
              </div>
            )}

            <section className="card player">
              <audio ref={audioRef} preload="metadata"
                     src={`${r.audio_url}?annotator_id=${encodeURIComponent(me)}`}
                     onPlay={() => setPlaying(true)} onPause={() => setPlaying(false)}
                     onLoadedMetadata={(e) => { e.currentTarget.playbackRate = rate; }}
                     onTimeUpdate={(e) => { timeRef.current = e.currentTarget.currentTime; setTime(e.currentTarget.currentTime); }}
                     onEnded={() => { setPlaying(false); closeOpen(dur); }}
                     onError={() => setError("The audio couldn't be loaded. Try refreshing the page.")} />
              <div className="player-controls">
                <button className="skip" onClick={() => skip(-15)} aria-label="Back 15 seconds">−15s</button>
                <button className="skip" onClick={() => skip(-5)} aria-label="Back 5 seconds">−5s</button>
                <button className="playbtn" onClick={togglePlay} aria-label={playing ? "Pause" : "Play"}>
                  {playing ? <PauseIcon /> : <PlayIcon />}
                </button>
                <button className="skip" onClick={() => skip(5)} aria-label="Forward 5 seconds">+5s</button>
                <button className="skip" onClick={() => skip(15)} aria-label="Forward 15 seconds">+15s</button>
              </div>
              <div className="player-meta">
                <span className="clock">{fmt(time)} <span className="muted">/ {fmt(dur)}</span></span>
                <div className="speeds" role="group" aria-label="Speed">
                  {SPEEDS.map((s) => (
                    <button key={s} className={rate === s ? "on" : ""} onClick={() => setRate(s)}>{s}×</button>
                  ))}
                </div>
              </div>
              <Timeline duration={dur} segments={r.segments} drafts={drafts} open={open} time={time}
                        colorOf={colorOf} onSeek={seek} />
            </section>

            {marking && (
              <section className="marker">
                <div className={`recording ${open ? "on" : ""}`}>
                  {open ? (
                    <>
                      <span className="dot" style={{ background: colorOf(open.kind, open.speaker_id) || "var(--muted)" }} />
                      Recording: <b>{labelOf(open.kind, open.speaker_id)}</b> since {fmt(open.start)}
                    </>
                  ) : playing ? "Not recording. Press a person's button when they start talking."
                    : "Press play, then press a person's button when they start talking."}
                </div>
                <div className="speaker-grid">
                  {buttons.map((b) => {
                    const active = open && open.kind === "speaker" && open.speaker_id === b.speaker_id;
                    return (
                      <button key={b.speaker_id} className={`spk ${active ? "active" : ""}`}
                              style={{ "--c": b.color }} onClick={() => press(b)}>
                        <span className="spk-label">{b.label}</span>
                        {b.key && <kbd>{b.key}</kbd>}
                      </button>
                    );
                  })}
                </div>
                <div className="extra-grid">
                  {extraButtons.map((b) => {
                    const active = open && open.kind === b.kind;
                    return (
                      <button key={b.kind} className={`spk alt ${b.kind} ${active ? "active" : ""}`} onClick={() => press(b)}>
                        <span className="spk-label">{b.label}{b.sub && <small>{b.sub}</small>}</span>
                        <kbd>{b.key}</kbd>
                      </button>
                    );
                  })}
                  <button className="spk stop" onClick={stop} disabled={!open}>
                    <span className="spk-label">Stop<small>nobody / pause marking</small></span><kbd>0</kbd>
                  </button>
                </div>
                <details className="shortcuts">
                  <summary>Keyboard shortcuts</summary>
                  <ul>
                    <li><kbd>Space</kbd> play / pause</li>
                    <li><kbd>←</kbd> <kbd>→</kbd> back / forward 5 s (hold Shift for 15 s)</li>
                    <li><kbd>1</kbd>–<kbd>9</kbd> speakers, <kbd>C</kbd> several people, <kbd>O</kbd> not a debater</li>
                    <li><kbd>0</kbd> or <kbd>Esc</kbd> stop</li>
                  </ul>
                </details>
              </section>
            )}

            <section className="sections">
              <h2>Marked sections <span className="muted">({r.segments.length})</span></h2>
              {sections.length === 0 && <p className="muted">Nothing marked yet. Sections will show up here as you go.</p>}
              <ul className="section-list">
                {sections.map((s) => (
                  <SectionRow key={s.id} seg={s} speakers={speakers} readOnly={readOnly}
                              color={colorOf(s.kind, s.speaker_id)} label={labelOf(s.kind, s.speaker_id)}
                              duration={dur} now={now}
                              onPlay={() => playFrom(s.start_sec)}
                              onSave={(body) => (s.draft ? retryDraft(s, body) : updateSaved(s, body))}
                              onDelete={() => (s.draft ? discardDraft(s) : deleteSaved(s))} />
                ))}
              </ul>
            </section>

            {marking && (
              <div className="finish">
                <button className="btn primary big" disabled={busy || r.segments.length === 0} onClick={finish}>
                  I'm done with this round
                </button>
                {r.segments.length === 0 && <p className="muted small">Mark at least one section first.</p>}
              </div>
            )}
          </>
        )}
      </main>
    </div>
  );
}

// ------------------------------------------------------------------ timeline
function Timeline({ duration, segments, drafts, open, time, colorOf, onSeek }) {
  const ref = useRef(null);
  const dragging = useRef(false);
  const pct = (t) => `${duration ? (100 * t) / duration : 0}%`;
  const seekAt = (e) => {
    const b = ref.current.getBoundingClientRect();
    onSeek(((e.clientX - b.left) / b.width) * duration);
  };
  const block = (s, extra = "") => {
    const c = colorOf(s.kind, s.speaker_id);
    return (
      <div key={s.id} className={`tl-block ${s.kind} ${extra}`}
           style={{ left: pct(s.start_sec), width: pct(s.end_sec - s.start_sec), ...(c ? { background: c } : {}) }} />
    );
  };
  const ticks = duration ? [0, 0.25, 0.5, 0.75, 1] : [];
  return (
    <div className="timeline-wrap">
      <div className="timeline" ref={ref} role="slider" aria-label="Position in the round"
           aria-valuemin={0} aria-valuemax={Math.round(duration)} aria-valuenow={Math.round(time)}
           onPointerDown={(e) => { dragging.current = true; e.currentTarget.setPointerCapture(e.pointerId); seekAt(e); }}
           onPointerMove={(e) => { if (dragging.current) seekAt(e); }}
           onPointerUp={() => { dragging.current = false; }}>
        {segments.map((s) => block(s))}
        {drafts.map((s) => block(s, "draft"))}
        {open && time > open.start && block({ id: "open", kind: open.kind, speaker_id: open.speaker_id,
                                              start_sec: open.start, end_sec: time }, "live")}
        <div className="playhead" style={{ left: pct(time) }} />
      </div>
      <div className="ticks">
        {ticks.map((f) => <span key={f} style={{ left: `${f * 100}%` }}>{fmt(f * duration)}</span>)}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ section row
function SectionRow({ seg, speakers, readOnly, color, label, duration, now, onPlay, onSave, onDelete }) {
  const [editing, setEditing] = useState(!!seg.draft);
  const [who, setWho] = useState(optValue(seg.kind, seg.speaker_id));
  const [start, setStart] = useState(seg.start_sec);
  const [end, setEnd] = useState(seg.end_sec);
  const [err, setErr] = useState(seg.error || "");
  const [busy, setBusy] = useState(false);

  const reset = () => {
    setWho(optValue(seg.kind, seg.speaker_id)); setStart(seg.start_sec); setEnd(seg.end_sec); setErr("");
  };
  useEffect(() => { if (!editing) reset(); }, [seg.start_sec, seg.end_sec, seg.kind, seg.speaker_id]); // eslint-disable-line react-hooks/exhaustive-deps

  async function save() {
    if (end <= start) { setErr("The end has to be after the start."); return; }
    setBusy(true);
    setErr("");
    try {
      await onSave({ ...fromOpt(who), start_sec: r2(start), end_sec: r2(end) });
      setEditing(false);
    } catch (e) {
      setErr(human(e.message));
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className={`section-row ${seg.draft ? "unsaved" : ""}`}>
      <div className="section-summary">
        <span className={`swatch ${seg.kind}`} style={color ? { background: color } : {}} />
        <span className="section-label">{label}</span>
        <span className="section-time">{fmt(seg.start_sec)} – {fmt(seg.end_sec)}</span>
        <span className="muted small">{fmt(seg.end_sec - seg.start_sec)}</span>
        <span className="section-actions">
          <button className="btn small" onClick={onPlay}>▶ Play</button>
          {!readOnly && !editing && <button className="btn small" onClick={() => setEditing(true)}>Edit</button>}
          {!readOnly && (
            <button className="btn small danger-text" onClick={onDelete}>{seg.draft ? "Discard" : "Delete"}</button>
          )}
        </span>
      </div>
      {seg.draft && <div className="small err-text">Not saved yet.</div>}
      {editing && !readOnly && (
        <div className="section-edit">
          <label className="field inline">
            <span>Who</span>
            <select value={who} onChange={(e) => setWho(e.target.value)}>
              {speakers.map((s) => <option key={s.speaker_id} value={`s:${s.speaker_id}`}>{s.label}</option>)}
              <option value="crosstalk">Several people</option>
              <option value="other">Not a debater</option>
            </select>
          </label>
          <TimeEdit label="Starts" value={start} onChange={setStart} max={duration} now={now} />
          <TimeEdit label="Ends" value={end} onChange={setEnd} max={duration} now={now} />
          {err && <div className="alert error">{err}</div>}
          <div className="row">
            <button className="btn primary" disabled={busy} onClick={save}>{seg.draft ? "Try saving again" : "Save changes"}</button>
            {!seg.draft && <button className="btn ghost" disabled={busy} onClick={() => { reset(); setEditing(false); }}>Cancel</button>}
          </div>
        </div>
      )}
    </li>
  );
}

function TimeEdit({ label, value, onChange, max, now }) {
  const [text, setText] = useState(fmtPrecise(value));
  const [bad, setBad] = useState(false);
  useEffect(() => { setText(fmtPrecise(value)); setBad(false); }, [value]);
  const set = (v) => onChange(r2(Math.max(0, Math.min(max || v, v))));
  const commit = () => {
    const v = parseTime(text);
    if (v == null) { setBad(true); return; }
    set(v);
  };
  return (
    <div className="time-edit">
      <span className="time-label">{label}</span>
      <button className="nudge" onClick={() => set(value - 1)}>−1s</button>
      <button className="nudge" onClick={() => set(value - 0.25)}>−¼</button>
      <input className={`time-input ${bad ? "bad" : ""}`} value={text} aria-label={`${label} time`}
             onChange={(e) => setText(e.target.value)} onBlur={commit}
             onKeyDown={(e) => { if (e.key === "Enter") commit(); }} />
      <button className="nudge" onClick={() => set(value + 0.25)}>+¼</button>
      <button className="nudge" onClick={() => set(value + 1)}>+1s</button>
      <button className="linklike small" onClick={() => set(now())}>Use current time</button>
    </div>
  );
}

// ------------------------------------------------------------------ speakers
function SpeakerSetup({ r, me, first, onSaved, onCancel }) {
  const A = r.side_a || "Side A";
  const B = r.side_b || "Side B";
  const [rows, setRows] = useState(() => (r.speakers.length
    ? r.speakers.map((s) => ({ ...s, side: s.side || "" }))
    : [
      { label: `${A} 1st speaker`, side: A }, { label: `${A} 2nd speaker`, side: A },
      { label: `${B} 1st speaker`, side: B }, { label: `${B} 2nd speaker`, side: B },
    ]));
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const sides = [A, B];

  const update = (i, patch) => setRows((rs) => rs.map((x, j) => (j === i ? { ...x, ...patch } : x)));

  async function save() {
    const clean = rows.map((x) => ({ ...x, label: x.label.trim() })).filter((x) => x.label);
    if (!clean.length) { setErr("Add at least one person."); return; }
    setBusy(true);
    setErr("");
    try {
      onSaved(await api.setSpeakers(r.round_id, me, clean.map((x) => ({
        ...(x.speaker_id ? { speaker_id: x.speaker_id } : {}), label: x.label, side: x.side || null,
      }))));
    } catch (e) {
      setErr(e.status === 409 ? "That person already has marked sections. Delete or reassign their sections first, then remove them." : e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card setup">
      <h2>{first ? "Step 1: Who's in this round?" : "Edit speakers"}</h2>
      <p className="muted">
        {first
          ? "We've guessed two speakers per side. Rename them, add or remove people as needed. You can change this later."
          : "Rename, add or remove people. Someone with marked sections can't be removed until those sections are reassigned."}
      </p>
      <ul className="setup-rows">
        {rows.map((x, i) => (
          <li key={x.speaker_id || `new-${i}`}>
            <span className="swatch" style={{ background: COLORS[i % COLORS.length] }} />
            <input value={x.label} aria-label="Name or role" placeholder="e.g. Aff 1st speaker"
                   onChange={(e) => update(i, { label: e.target.value })} />
            <select value={x.side} aria-label="Side" onChange={(e) => update(i, { side: e.target.value })}>
              {sides.map((s) => <option key={s} value={s}>{s}</option>)}
              {x.side && !sides.includes(x.side) && <option value={x.side}>{x.side}</option>}
              <option value="">Other</option>
            </select>
            <button className="btn small ghost" aria-label="Remove" onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))}>Remove</button>
          </li>
        ))}
      </ul>
      <button className="btn ghost" onClick={() => setRows((rs) => [...rs, { label: "", side: "" }])}>+ Add a person</button>
      {err && <div className="alert error">{err}</div>}
      <div className="row">
        <button className="btn primary big" disabled={busy} onClick={save}>{first ? "Save and start marking" : "Save speakers"}</button>
        {onCancel && <button className="btn ghost" onClick={onCancel}>Cancel</button>}
      </div>
    </section>
  );
}

const PlayIcon = () => <svg viewBox="0 0 24 24" width="30" height="30" aria-hidden><path d="M8 5v14l11-7z" fill="currentColor" /></svg>;
const PauseIcon = () => <svg viewBox="0 0 24 24" width="30" height="30" aria-hidden><path d="M6 5h4v14H6zM14 5h4v14h-4z" fill="currentColor" /></svg>;

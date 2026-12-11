import { useEffect, useRef, useState } from "react";
import { score } from "./api.js";
import { openMic, decodeFile, RATE } from "./audio.js";
import { cumulativeMix, emaMix, dominant, overallMix, turnsOf } from "./analysis.js";
import { SIDE_COLOR, other } from "./emotions.js";
import { clock } from "./format.js";
import EmotionBubbles from "./EmotionBubbles.jsx";
import { AudioDropzone, EmotionChip, LiveWaveform, MicIcon, StackBar, useWidth } from "./ui.jsx";

const noLevel = () => 0;

function micErrorMessage(e) {
  if (!navigator.mediaDevices) return "The microphone needs a secure page (https or localhost).";
  if (e.name === "NotAllowedError") return "Microphone access was blocked. Allow it in the browser's address bar, then try again.";
  if (e.name === "NotFoundError") return "No microphone found. Plug one in or upload an audio file instead.";
  return `Couldn't start the microphone: ${e.message}`;
}

export default function Debate({ debate, setDebate, info }) {
  const win = info?.win ?? 3;
  const hop = info?.hop ?? 1;
  const last = debate.turns.at(-1);

  const [phase, setPhase] = useState("idle");
  const [windows, setWindows] = useState([]);
  const [elapsed, setElapsed] = useState(0);
  const [duration, setDuration] = useState(0);
  const [paused, setPaused] = useState(false);
  const [mode, setMode] = useState("turn");
  const [error, setError] = useState(null);

  const windowsRef = useRef([]);
  const turnRef = useRef(null);
  const micRef = useRef(null);
  const timers = useRef([]);
  const pendingRef = useRef(null);
  const audioRef = useRef(null);
  const allRef = useRef([]);
  const rafRef = useRef(0);

  const [mainRef, mainW] = useWidth();
  const [sideRef, sideW] = useWidth();

  const speaker = phase === "done" ? last.speaker : last ? other(last.speaker) : "a";
  const turnNo = debate.turns.length + (phase === "done" ? 0 : 1);
  const busy = phase === "recording" || phase === "scoring" || phase === "playing";

  const setWin = (ws) => { windowsRef.current = ws; setWindows(ws); };

  function teardown() {
    timers.current.forEach(clearInterval);
    timers.current = [];
    cancelAnimationFrame(rafRef.current);
    micRef.current?.stop();
    micRef.current = null;
    const a = audioRef.current;
    if (a?.src) { a.pause(); URL.revokeObjectURL(a.src); a.removeAttribute("src"); }
  }
  useEffect(() => teardown, []);

  function begin(source, fileName) {
    turnRef.current = { speaker, source, fileName };
    setWin([]);
    setElapsed(0);
    setError(null);
  }

  function commit(ws, dur) {
    const turn = { ...turnRef.current, duration: dur, windows: ws, at: new Date().toISOString() };
    setDebate((d) => ({ ...d, turns: [...d.turns, turn] }));
    setPhase("done");
  }

  async function startMic() {
    let mic;
    try { mic = await openMic(win + 1); } catch (e) { setError(micErrorMessage(e)); return; }
    begin("mic");
    micRef.current = mic;
    setPhase("recording");
    const tick = () => {
      if (pendingRef.current) return;
      const { pcm, t0 } = mic.tail(win);
      pendingRef.current = score(pcm, { win, hop })
        .then((res) => {
          const w = res.windows.at(-1);
          if (w) setWin([...windowsRef.current, { ...w, start: t0 + w.start, end: t0 + w.end }]);
        })
        .catch((e) => setError(e.message))
        .finally(() => { pendingRef.current = null; });
    };
    timers.current.push(setInterval(tick, hop * 1000), setInterval(() => setElapsed(mic.elapsed()), 200));
  }

  async function stopMic() {
    const dur = micRef.current.elapsed();
    teardown();
    setPhase("scoring");
    await pendingRef.current;
    commit(windowsRef.current, dur);
  }

  async function onFile(file) {
    begin("file", file.name);
    setPhase("scoring");
    try {
      const pcm = await decodeFile(file);
      const res = await score(pcm, { win, hop });
      allRef.current = res.windows;
      setDuration(pcm.length / RATE);
    } catch (err) {
      setError(err.name === "EncodingError" ? "The browser couldn't decode that file. Try mp3, wav, m4a or webm." : err.message);
      setPhase("idle");
      return;
    }
    const a = audioRef.current;
    a.src = URL.createObjectURL(file);
    setPhase("playing");
    setPaused(false);
    a.play().catch(() => setPaused(true));
    const reveal = () => {
      const t = a.currentTime;
      const n = allRef.current.filter((w) => w.end <= t + 0.05).length;
      if (n !== windowsRef.current.length) setWin(allRef.current.slice(0, n));
      setElapsed(Math.floor(t * 10) / 10);
      rafRef.current = requestAnimationFrame(reveal);
    };
    rafRef.current = requestAnimationFrame(reveal);
  }

  function finishUpload() {
    teardown();
    setWin(allRef.current);
    commit(allRef.current, duration);
  }

  function togglePause() {
    const a = audioRef.current;
    if (a.paused) { a.play(); setPaused(false); } else { a.pause(); setPaused(true); }
  }

  function redo() {
    setDebate((d) => ({ ...d, turns: d.turns.slice(0, -1) }));
    setWin([]);
    setPhase("idle");
  }

  function next() {
    setWin([]);
    setPhase("idle");
  }

  const mix = mode === "turn" ? cumulativeMix(windows) : emaMix(windows);
  const latest = windows.at(-1);
  const latestDom = latest && !latest.silent ? dominant(latest.probs) : null;
  const opp = other(speaker);
  const oppMix = overallMix(turnsOf(debate, opp));

  return (
    <div className="debate">
      <div className="turn-head">
        <h1>
          <span className="muted">Turn {turnNo} ·</span>{" "}
          <span style={{ color: SIDE_COLOR[speaker] }}>{debate[speaker]}</span> speaking
        </h1>
        {debate.topic && <p className="topic">{debate.topic}</p>}
      </div>

      {error && <div className="banner error">{error}</div>}

      <div className="stage">
        <section className="card main-field">
          <div className="field-head">
            <h2>{debate[speaker]}</h2>
            <div className="toggle" role="group">
              <button className={mode === "turn" ? "on" : ""} onClick={() => setMode("turn")}>This turn</button>
              <button className={mode === "now" ? "on" : ""} onClick={() => setMode("now")}>Right now (EMA)</button>
            </div>
          </div>
          <div ref={mainRef} className="field-box">
            {mainW > 0 && <EmotionBubbles mix={mix} size={Math.min(mainW, 560)} />}
          </div>
          <div className="now">
            <span className="now-label">Right now</span>
            {!latest && <span className="muted">{busy ? "Waiting for the first window…" : "No audio yet"}</span>}
            {latest?.silent && <span className="muted">Silence (not scored)</span>}
            {latestDom && <EmotionChip emotion={latestDom.emotion} p={latestDom.p} />}
            <StackBar mix={latest?.probs} />
          </div>
        </section>

        <aside className="side">
          <section className="card">
            <h3 style={{ color: SIDE_COLOR[opp] }}>{debate[opp]}</h3>
            <p className="muted small">Running total · {turnsOf(debate, opp).length} turns</p>
            <div ref={sideRef} className="field-box">
              {sideW > 0 && <EmotionBubbles mix={oppMix} size={Math.min(sideW, 280)} />}
            </div>
          </section>

          <section className="card controls">
            {phase === "idle" && (
              <>
                <div className="recorder">
                  <button className="mic-btn" onClick={startMic} aria-label={`Record ${debate[speaker]} live`}>
                    <MicIcon width={30} height={30} />
                  </button>
                  <span className="rec-time idle">0:00</span>
                  <span className="muted small">Record {debate[speaker]} live</span>
                </div>
                <div className="or"><span>or</span></div>
                <AudioDropzone onFile={onFile} />
                {debate.turns.length > 0 && <a className="btn ghost" href="#/analysis">End debate → analysis</a>}
              </>
            )}
            {phase === "recording" && (
              <>
                <div className="recorder live">
                  <button className="mic-btn stop" onClick={stopMic} aria-label="Stop recording">
                    <i className="stop-square" />
                  </button>
                  <span className="rec-time"><i className="rec-dot" /> {clock(elapsed)}</span>
                  <LiveWaveform getLevel={micRef.current?.level ?? noLevel} />
                  <span className="muted small">Listening · {windows.length} windows scored</span>
                </div>
              </>
            )}
            {phase === "scoring" && <div className="loading"><i className="spinner" /> Scoring audio…</div>}
            {phase === "playing" && (
              <>
                <div className="rec">{turnRef.current.fileName}<b>{clock(elapsed)} / {clock(duration)}</b></div>
                <div className="progress"><span style={{ width: `${(elapsed / duration) * 100}%` }} /></div>
                <button className="btn big" onClick={togglePause}>{paused ? "Resume" : "Pause"}</button>
                <button className="btn" onClick={finishUpload}>Skip to end</button>
              </>
            )}
            {phase === "done" && (
              <>
                <button className="btn primary big" onClick={next}>Next: {debate[other(speaker)]} speaks</button>
                <button className="btn" onClick={redo}>Redo this turn</button>
                <a className="btn ghost" href="#/analysis">End debate → analysis</a>
              </>
            )}
          </section>
        </aside>
      </div>

      {debate.turns.length > 0 && (
        <div className="history">
          {debate.turns.map((t, i) => {
            const d = dominant(cumulativeMix(t.windows));
            return (
              <div key={i} className="turn-pill" style={{ borderColor: SIDE_COLOR[t.speaker] }}>
                <b>#{i + 1}</b> {debate[t.speaker]} <span className="muted">{clock(t.duration)}</span>
                <EmotionChip emotion={d?.emotion} />
              </div>
            );
          })}
        </div>
      )}

      <audio ref={audioRef} onEnded={finishUpload} />
    </div>
  );
}

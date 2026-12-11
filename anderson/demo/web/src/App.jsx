import { useEffect, useState } from "react";
import { getInfo } from "./api.js";
import { loadDebate, saveDebate } from "./store.js";
import { TITLE } from "./content.js";
import Home from "./Home.jsx";
import Setup from "./Setup.jsx";
import Debate from "./Debate.jsx";
import Analysis from "./Analysis.jsx";

const route = () => location.hash.replace(/^#/, "") || "/";
const go = (path) => { location.hash = path; };

/** Which scorer the backend loaded: green = a real model, amber = fake scorer, red = unreachable. */
function ModelStatus({ info, error }) {
  const state = error ? "down" : !info ? "wait" : info.fake ? "fake" : "ok";
  const label = error ? "Server offline" : !info ? "Connecting…" : info.model.replace(/\s*\(.*\)$/, "");
  return (
    <span className={`model-status ${state}`} title={info?.model ?? error ?? ""}>
      <i /> {label}
    </span>
  );
}

export default function App() {
  const [path, setPath] = useState(route);
  const [info, setInfo] = useState(null);
  const [infoError, setInfoError] = useState(null);
  const [debate, setDebateState] = useState(loadDebate);

  useEffect(() => {
    const on = () => setPath(route());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  useEffect(() => {
    getInfo().then(setInfo, (e) => setInfoError(e.message));
  }, []);

  const setDebate = (next) => {
    setDebateState((prev) => {
      const d = typeof next === "function" ? next(prev) : next;
      saveDebate(d);
      return d;
    });
  };

  useEffect(() => {
    if (!debate && (path === "/debate" || path === "/analysis")) go("/new");
  }, [debate, path]);

  let page;
  if (path === "/new") page = <Setup debate={debate} setDebate={setDebate} />;
  else if (path === "/debate" && debate) page = <Debate debate={debate} setDebate={setDebate} info={info} />;
  else if (path === "/analysis" && debate) page = <Analysis debate={debate} setDebate={setDebate} info={info} />;
  else page = <Home debate={debate} info={info} />;

  return (
    <div className="app">
      <header className="topbar">
        <a href="#/" className="brand"><img src="/gdg-logo.png" alt="GDG" className="brand-logo" />{TITLE}</a>
        {info?.fake && <span className="badge-fake">FAKE SCORER</span>}
        <ModelStatus info={info} error={infoError} />
        <nav>
          {debate && <a href="#/debate" className={path === "/debate" ? "active" : ""}>Debate</a>}
          {debate?.turns.length > 0 && <a href="#/analysis" className={path === "/analysis" ? "active" : ""}>Analysis</a>}
        </nav>
      </header>
      {infoError && <div className="banner error">Can't reach the scoring server ({infoError}). Is the backend running on port 8100?</div>}
      <main>{page}</main>
      <footer className="site-footer">Model by Tyler</footer>
    </div>
  );
}

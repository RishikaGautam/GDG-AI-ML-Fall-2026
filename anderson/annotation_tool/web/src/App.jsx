import { useEffect, useState } from "react";
import Login from "./Login.jsx";
import Home from "./Home.jsx";
import Rounds from "./Rounds.jsx";
import Round from "./Round.jsx";
import ClipReview from "./ClipReview.jsx";
import Annotate from "./Annotate.jsx";
import AllClips from "./AllClips.jsx";
import Results from "./Results.jsx";
import Admin from "./Admin.jsx";
import AddRecording from "./AddRecording.jsx";
import { UNAUTHORIZED_EVENT, authRequired, getAnnotator, loadSession } from "./api.js";

function currentRoute() {
  return window.location.hash.replace(/^#\/?/, "").split("?")[0];
}

export default function App() {
  const [route, setRoute] = useState(currentRoute());
  const [ready, setReady] = useState(false);
  const [bootError, setBootError] = useState("");
  const [, setTick] = useState(0); // re-render after sign-in / sign-out
  const [signInNote, setSignInNote] = useState("");

  const boot = () => {
    setBootError("");
    loadSession().then(() => setReady(true)).catch((e) => setBootError(e.message));
  };

  useEffect(() => {
    boot();
    const onHash = () => { setRoute(currentRoute()); window.scrollTo(0, 0); };
    const onUnauth = () => { setSignInNote("Please sign in again."); setTick((t) => t + 1); };
    window.addEventListener("hashchange", onHash);
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauth);
    return () => {
      window.removeEventListener("hashchange", onHash);
      window.removeEventListener(UNAUTHORIZED_EVENT, onUnauth);
    };
  }, []);

  if (bootError) {
    return (
      <main className="page signin">
        <div className="signin-box stack">
          <h1>DebateLens</h1>
          <div className="alert error">{bootError}</div>
          <button className="btn" onClick={boot}>Try again</button>
        </div>
      </main>
    );
  }
  if (!ready) return <main className="page"><p className="muted">Loading…</p></main>;

  // Local dev (sign-in off): the admin page works without an ID so the first people can be added.
  if (route === "admin" && !authRequired()) return <Admin />;

  // One-click sign-in links (#/login?code=...) always go to the sign-in screen, even if someone
  // else is signed in on this browser.
  if (route === "login" || !getAnnotator()) {
    return <Login key={window.location.hash} note={signInNote} onDone={() => { setSignInNote(""); setTick((t) => t + 1); setRoute(currentRoute()); }} />;
  }

  const [head, ...rest] = route.split("/");
  if (head === "admin") return <Admin />;
  if (head === "add") return <AddRecording />;
  if (head === "results") return <Results />;
  if (head === "clips") return <AllClips />;
  if (head === "rounds") return <Rounds />;
  if (head === "round" && rest.length) {
    if (rest.length > 1 && rest[rest.length - 1] === "clips") {
      const id = decodeURIComponent(rest.slice(0, -1).join("/"));
      return <ClipReview key={id} roundId={id} />;
    }
    return <Round key={rest.join("/")} roundId={decodeURIComponent(rest.join("/"))} />;
  }
  if (head === "rate" || head === "annotate") {
    const id = rest.length ? decodeURIComponent(rest.join("/")) : null;
    return <Annotate key={id || "next"} clipId={id} />;
  }
  return <Home />;
}

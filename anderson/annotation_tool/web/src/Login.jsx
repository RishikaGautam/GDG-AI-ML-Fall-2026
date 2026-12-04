import { useEffect, useRef, useState } from "react";
import { api, authRequired, getAnnotator, setUser } from "./api.js";

// Code from a one-click link: #/login?code=maple-otter-river-42
function codeFromLink() {
  const h = window.location.hash;
  const i = h.indexOf("?");
  if (!h.replace(/^#\/?/, "").startsWith("login") || i < 0) return "";
  return (new URLSearchParams(h.slice(i + 1)).get("code") || "").trim();
}

// Drop the code from the address bar (and history) so it isn't left on screen or bookmarked.
function goHomeClean() {
  window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}#/`);
}

export default function Login({ onDone, note }) {
  const withCode = authRequired();
  const [value, setValue] = useState(() => (withCode ? codeFromLink() : getAnnotator()));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const autoTried = useRef(false);

  async function signIn(v) {
    if (!v) return;
    setBusy(true);
    setError("");
    try {
      const user = withCode ? await api.loginWithCode(v) : await api.login(v);
      setUser(user);
      goHomeClean();
      onDone?.();
    } catch (err) {
      if (withCode) {
        setError(err.status === 401 || err.status === 422
          ? "That code didn't work. Check it and try again, or ask the organiser for a new one."
          : err.message);
        if (codeFromLink()) goHomeCleanKeepLogin();
      } else {
        setError(err.status === 404
          ? `We don't recognise "${v}". Check the ID you were given, or ask the organiser.`
          : err.message);
      }
    } finally {
      setBusy(false);
    }
  }

  // One-click link: sign in straight away.
  useEffect(() => {
    const code = withCode ? codeFromLink() : "";
    if (code && !autoTried.current) {
      autoTried.current = true;
      signIn(code);
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const submit = (e) => { e.preventDefault(); signIn(value.trim()); };

  return (
    <main className="page signin">
      <div className="signin-box">
        <h1>DebateLens</h1>
        <p className="muted">Help us label debate audio.</p>
        {note && !error && <div className="alert info">{note}</div>}
        <form className="stack" onSubmit={submit}>
          {withCode ? (
            <label className="field">
              <span>Your access code</span>
              <input autoFocus value={value} onChange={(e) => setValue(e.target.value)}
                     placeholder="maple-otter-river-42" autoComplete="current-password"
                     autoCapitalize="none" autoCorrect="off" spellCheck={false} />
            </label>
          ) : (
            <label className="field">
              <span>Your ID (e.g. A01)</span>
              <input autoFocus value={value} onChange={(e) => setValue(e.target.value)}
                     autoComplete="username" autoCapitalize="characters" spellCheck={false} />
            </label>
          )}
          <button className="btn primary big" disabled={busy || !value.trim()}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
          {error && <div className="alert error">{error}</div>}
          {withCode && (
            <p className="muted small">
              The organiser sent you a code or a sign-in link. Lost it? Ask them for a new one.
            </p>
          )}
        </form>
      </div>
    </main>
  );
}

// After a failed link sign-in, keep the sign-in screen but remove the code from the address bar.
function goHomeCleanKeepLogin() {
  window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}#/login`);
}

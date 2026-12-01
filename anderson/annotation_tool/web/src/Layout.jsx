import { authRequired, displayName, getAnnotator, signOut } from "./api.js";
import { navigate } from "./util.js";

export function TopBar({ back, backLabel = "Home", right }) {
  const me = getAnnotator();
  const out = async () => {
    await signOut();
    navigate("");
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  };
  return (
    <header className="topbar">
      {back ? (
        <a className="back" href={`#/${back === "home" ? "" : back}`}>← {backLabel}</a>
      ) : (
        <a className="brand" href="#/">DebateLens</a>
      )}
      <div className="topbar-right">
        {right}
        {me && (
          <span className="me">
            {displayName()} ·{" "}
            <button className="linklike" onClick={out}>{authRequired() ? "Sign out" : "Switch user"}</button>
          </span>
        )}
      </div>
    </header>
  );
}

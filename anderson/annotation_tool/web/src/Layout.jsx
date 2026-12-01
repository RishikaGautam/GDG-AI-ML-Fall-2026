import { getAnnotator, setAnnotator } from "./api.js";
import { navigate } from "./util.js";

export function TopBar({ back, backLabel = "Home", right }) {
  const me = getAnnotator();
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
            {me} ·{" "}
            <button className="linklike" onClick={() => { setAnnotator(""); navigate(""); window.dispatchEvent(new HashChangeEvent("hashchange")); }}>
              Switch user
            </button>
          </span>
        )}
      </div>
    </header>
  );
}

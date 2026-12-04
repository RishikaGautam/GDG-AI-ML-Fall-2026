// Small shared helpers.

export function navigate(route) {
  window.location.hash = "#/" + route;
}

/** 75 -> "1:15", 3725 -> "1:02:05". */
export function fmt(sec) {
  if (sec == null || !isFinite(sec)) return "–:––";
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

/** Like fmt but keeps tenths when present: 72.25 -> "1:12.3". */
export function fmtPrecise(sec) {
  if (sec == null || !isFinite(sec)) return "";
  const whole = Math.floor(sec + 1e-6);
  const tenths = Math.round((sec - whole) * 10);
  if (tenths === 0) return fmt(whole);
  if (tenths === 10) return fmt(whole + 1);
  return `${fmt(whole)}.${tenths}`;
}

/** Parse "1:12", "1:02:05", "75", "1:12.5" -> seconds, or null. */
export function parseTime(text) {
  const t = String(text).trim();
  if (!/^\d+(:\d{1,2}){0,2}(\.\d+)?$/.test(t)) return null;
  const parts = t.split(":");
  let sec = 0;
  for (const p of parts) sec = sec * 60 + parseFloat(p);
  return isFinite(sec) ? sec : null;
}

export function isTypingTarget(el) {
  if (!el) return false;
  const tag = el.tagName;
  if (tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable) return true;
  if (tag === "INPUT") {
    const t = (el.type || "text").toLowerCase();
    return !["radio", "checkbox", "button", "submit", "range"].includes(t);
  }
  return false;
}

export const pct = (x) => (x == null ? "—" : `${Math.round(x * 100)}%`);

export function pts(x) {
  const v = Math.round(x * 100);
  return v > 0 ? `+${v}` : `${v}`;
}

export function clock(sec) {
  const s = Math.max(0, Math.floor(sec || 0));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

const KEY = "debatelens.demo.debate";

export function loadDebate() {
  try { return JSON.parse(localStorage.getItem(KEY)) || null; } catch { return null; }
}

export function saveDebate(debate) {
  try {
    debate ? localStorage.setItem(KEY, JSON.stringify(debate)) : localStorage.removeItem(KEY);
  } catch { /* storage full or disabled */ }
}

export const newDebate = (a, b, topic) => ({ a, b, topic, created: new Date().toISOString(), turns: [] });

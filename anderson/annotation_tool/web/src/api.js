// Thin fetch wrapper. All errors become ApiError with a plain-language message.

const ANN_KEY = "annot.annotator_id";
const TOKEN_KEY = "annot.admin_token";

function lsGet(k) {
  try { return localStorage.getItem(k) || ""; } catch { return ""; }
}
function lsSet(k, v) {
  try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch { /* ignore */ }
}

export const getAnnotator = () => lsGet(ANN_KEY);
export const setAnnotator = (v) => lsSet(ANN_KEY, v);
export const getAdminToken = () => lsGet(TOKEN_KEY);
export const setAdminToken = (v) => lsSet(TOKEN_KEY, v);

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status; // 0 = network failure
  }
}

const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);

function formatDetail(detail) {
  if (detail == null) return "";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    // FastAPI/pydantic 422: [{loc, msg, ...}] — show just the human message.
    return detail
      .map((d) => (d.msg || JSON.stringify(d)).replace(/^Value error, /, ""))
      .join("; ");
  }
  return JSON.stringify(detail);
}

async function raw(path, { method = "GET", body, admin = false, headers = {} } = {}) {
  const h = { ...headers };
  let payload = body;
  if (body !== undefined && typeof body !== "string") {
    h["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  if (admin) {
    const t = getAdminToken();
    if (t) h["X-Admin-Token"] = t;
  }
  let res;
  try {
    res = await fetch(path, { method, headers: h, body: payload });
  } catch {
    throw new ApiError(
      method === "GET" ? "Couldn't load — check connection" : "Not saved — check connection", 0);
  }
  if (!res.ok) {
    let detail = "";
    try {
      const j = await res.json();
      detail = formatDetail(j.detail ?? j);
    } catch {
      try { detail = await res.text(); } catch { /* ignore */ }
    }
    if (res.status === 401 && admin) detail = "Wrong or missing admin key";
    throw new ApiError(cap(detail) || `Something went wrong (error ${res.status})`, res.status);
  }
  return res;
}

export async function request(path, opts) {
  const res = await raw(path, opts);
  if (res.status === 204) return null;
  const ct = res.headers.get("content-type") || "";
  return ct.includes("application/json") ? res.json() : res.text();
}

const q = encodeURIComponent;
const post = (body) => ({ method: "POST", body });

export const api = {
  meta: () => request("/api/meta"),
  login: (annotator_id) => request("/api/login", post({ annotator_id })),
  progress: (a) => request(`/api/progress?annotator_id=${q(a)}`),
  queue: (a) => request(`/api/assignments?annotator_id=${q(a)}`),
  next: (a) => request(`/api/assignments/next?annotator_id=${q(a)}`),
  skip: (annotator_id, clip_id) => request("/api/assignments/skip", post({ annotator_id, clip_id })),
  clip: (id, a) => request(`/api/clips/${q(id)}?annotator_id=${q(a)}`),
  createAnnotation: (body) => request("/api/annotations", post(body)),
  reviseAnnotation: (annId, body) =>
    request(`/api/annotations/${q(annId)}`, { method: "PUT", body }),

  // speaker marking
  rounds: (a) => request(`/api/rounds?annotator_id=${q(a)}`),
  round: (id, a) => request(`/api/rounds/${q(id)}?annotator_id=${q(a)}`),
  setSpeakers: (id, annotator_id, speakers) =>
    request(`/api/rounds/${q(id)}/speakers`, { method: "PUT", body: { annotator_id, speakers } }),
  addSegment: (id, body) => request(`/api/rounds/${q(id)}/segments`, post(body)),
  editSegment: (id, segId, body) =>
    request(`/api/rounds/${q(id)}/segments/${q(segId)}`, { method: "PUT", body }),
  deleteSegment: (id, segId, a) =>
    request(`/api/rounds/${q(id)}/segments/${q(segId)}?annotator_id=${q(a)}`, { method: "DELETE" }),
  roundDone: (id, annotator_id) => request(`/api/rounds/${q(id)}/done`, post({ annotator_id })),
  roundReopen: (id, annotator_id) => request(`/api/rounds/${q(id)}/reopen`, post({ annotator_id })),

  // admin
  addAnnotators: (ids) =>
    request("/api/admin/annotators", { ...post({ annotator_ids: ids }), admin: true }),
  listAnnotators: () => request("/api/admin/annotators", { admin: true }),
  adminRounds: () => request("/api/admin/rounds", { admin: true }),
  importClips: (csvText, dryRun) =>
    request(`/api/import-clips${dryRun ? "?dry_run=true" : ""}`, {
      method: "POST", body: csvText, admin: true, headers: { "Content-Type": "text/csv" },
    }),
  importRounds: (csvText) =>
    request("/api/admin/import-rounds", {
      method: "POST", body: csvText, admin: true, headers: { "Content-Type": "text/csv" },
    }),
  releaseRound: (id) => request(`/api/admin/rounds/${q(id)}/release`, { method: "POST", admin: true }),
  assign: (raters_per_clip, seed) =>
    request("/api/admin/assign", { ...post({ raters_per_clip, seed }), admin: true }),
  coverage: () => request("/api/admin/coverage", { admin: true }),
  addRater: (id) => request(`/api/admin/clips/${q(id)}/add-rater`, { method: "POST", admin: true }),
  flag: (id, note) => request(`/api/admin/clips/${q(id)}/flag`, { ...post({ note }), admin: true }),
};

export async function downloadExport(path, filename) {
  const res = await raw(path, { admin: true });
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

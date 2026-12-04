// Thin fetch wrapper. All errors become ApiError with a plain-language message.

const ANN_KEY = "annot.annotator_id";
const TOKEN_KEY = "annot.admin_token";

function lsGet(k) {
  try { return localStorage.getItem(k) || ""; } catch { return ""; }
}
function lsSet(k, v) {
  try { v ? localStorage.setItem(k, v) : localStorage.removeItem(k); } catch { /* ignore */ }
}

const PROFILE_KEY = "annot.profile";

// Who is signed in. With sign-in on (hosted), the server's cookie session is the source of truth
// and this is filled from /api/me or /api/login. With sign-in off (local dev), the ID is kept in
// localStorage like before.
const session = { authRequired: false, user: null };

export const authRequired = () => session.authRequired;
export const currentUser = () => session.user;
export const isAdmin = () => !session.authRequired || session.user?.role === "admin";
export const getAnnotator = () => session.user?.annotator_id || (session.authRequired ? "" : lsGet(ANN_KEY));
export const displayName = () => session.user?.name || getAnnotator();

export function setUser(user) {
  session.user = user || null;
  if (!session.authRequired) {
    lsSet(ANN_KEY, user?.annotator_id || "");
    lsSet(PROFILE_KEY, user ? JSON.stringify(user) : "");
  }
}
// Kept for older callers: sets / clears the local-dev ID.
export const setAnnotator = (v) => setUser(v ? { annotator_id: v, name: null, role: "rater" } : null);

/** Ask the server whether sign-in is on and who we are. Call once before rendering. */
export async function loadSession() {
  const me = await request("/api/me");
  session.authRequired = !!me.auth_required;
  if (session.authRequired) {
    session.user = me.user || null;
  } else {
    let saved = null;
    try { saved = JSON.parse(lsGet(PROFILE_KEY) || "null"); } catch { /* ignore */ }
    const id = lsGet(ANN_KEY);
    session.user = id ? { annotator_id: id, name: saved?.annotator_id === id ? saved.name : null,
                          role: saved?.annotator_id === id ? saved.role : "rater" } : null;
  }
  return session;
}

export async function signOut() {
  if (session.authRequired) {
    try { await request("/api/logout", { method: "POST" }); } catch { /* signed out locally anyway */ }
  }
  setUser(null);
}

// Any 401 while signed in means the session expired or was revoked (e.g. new code issued).
export const UNAUTHORIZED_EVENT = "annot:unauthorized";
function signedOutByServer() {
  session.user = null;
  window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
}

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
    res = await fetch(path, { method, headers: h, body: payload, credentials: "same-origin" });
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
    if (res.status === 401 && session.authRequired && !path.startsWith("/api/login")) {
      signedOutByServer();
      detail = "Please sign in again.";
    } else if (res.status === 401 && admin) {
      detail = "Wrong or missing admin key";
    }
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
  loginWithCode: (code) => request("/api/login", post({ code })),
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

  // checking clips after a round is done
  roundClips: (id, a) => request(`/api/rounds/${q(id)}/clips?annotator_id=${q(a)}`),
  reviewClips: (id, annotator_id, decisions) =>
    request(`/api/rounds/${q(id)}/clips/review`, post({ annotator_id, decisions })),
  results: () => request("/api/results"),
  editClip: (id, body) => request(`/api/results/clips/${q(id)}`, { method: "PUT", body }),
  editDebate: (id, body) => request(`/api/results/debates/${q(id)}`, { method: "PUT", body }),
  editSpeaker: (id, sp, body) =>
    request(`/api/results/debates/${q(id)}/speakers/${q(sp)}`, { method: "PUT", body }),
  allClips: (a) => request(`/api/all-clips?annotator_id=${q(a)}`),
  makeClips: (id, annotator_id) => request(`/api/rounds/${q(id)}/make-clips`, post({ annotator_id })),

  // recordings
  recordings: () => request("/api/recordings"),
  deleteRecording: (id, annotator_id) => request(`/api/recordings/${q(id)}/delete`, post({ annotator_id })),
  restoreRecording: (id, annotator_id) => request(`/api/recordings/${q(id)}/restore`, post({ annotator_id })),
  retryRecording: (id) => request(`/api/recordings/${q(id)}/retry`, { method: "POST" }),

  // admin
  people: () => request("/api/admin/people", { admin: true }),
  addPerson: (name, role) => request("/api/admin/people", { ...post({ name, role }), admin: true }),
  resetCode: (id) => request(`/api/admin/people/${q(id)}/reset-code`, { method: "POST", admin: true }),
  setActive: (id, active) => request(`/api/admin/people/${q(id)}/active`, { ...post({ active }), admin: true }),
  setRole: (id, role) => request(`/api/admin/people/${q(id)}/role`, { ...post({ role }), admin: true }),
  setPermission: (id, license_permission, access_notes) =>
    request(`/api/admin/recordings/${q(id)}/permission`,
            { ...post({ license_permission, access_notes: access_notes || null }), admin: true }),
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
  coverage: () => request("/api/admin/coverage", { admin: true }),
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

/**
 * POST a multipart form with upload progress (fetch can't report upload progress).
 * onProgress(fraction 0..1). Resolves with the parsed JSON response.
 */
export function uploadForm(path, formData, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", path);
    xhr.withCredentials = true;
    xhr.responseType = "text";
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress?.(e.loaded / e.total); };
    xhr.onerror = () => reject(new ApiError("Upload failed — check your connection and try again", 0));
    xhr.onabort = () => reject(new ApiError("Upload cancelled", 0));
    xhr.onload = () => {
      let body = null;
      try { body = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) { resolve(body); return; }
      if (xhr.status === 401 && session.authRequired) signedOutByServer();
      let msg = formatDetail(body?.detail ?? body) || xhr.responseText;
      if (xhr.status === 401) msg = "Please sign in again.";
      if (xhr.status === 413 && !body) msg = "That file is too big for the server.";
      reject(new ApiError(cap(msg) || `Something went wrong (error ${xhr.status})`, xhr.status));
    };
    xhr.send(formData);
  });
}

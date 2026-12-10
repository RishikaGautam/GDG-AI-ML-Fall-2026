"""Personal access codes + cookie sessions.

An admin adds a person; the site generates a code like "maple-otter-river-42", shown once.
The person signs in with it (or a one-click link /#/login?code=...), which sets an HttpOnly
session cookie. Every /api request is then checked against that session:
  * any annotator_id in the query string or JSON body must be the signed-in person
  * /api/admin/*, /api/export/* (except the training zip), /api/import-clips need role 'admin'
    (or X-Admin-Token)
Only a SHA-256 of each code and session token is stored.
"""
import hashlib
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request

from .db import connect, utcnow

COOKIE = "dl_session"
SESSION_DAYS = 60
PUBLIC_PATHS = {"/api/health", "/api/meta", "/api/login", "/api/logout", "/api/me"}
ADMIN_PREFIXES = ("/api/admin/", "/api/export/", "/api/import-clips")
OPEN_TO_ALL = ("/api/export/training_data.zip",)  # rated clips: anyone signed in
MAX_FAILURES, FAILURE_WINDOW = 10, 600  # per client IP

WORDS = (
    "acorn amber anchor apple arrow aspen atlas autumn badger bamboo basil beacon birch bison "
    "blossom breeze brook cactus canyon cedar cherry cinder citrus clover cobalt comet coral "
    "cosmos cotton crane crystal cypress daisy delta desert dolphin dune eagle echo ember falcon "
    "fern fig finch fjord flint forest fossil fox garnet geyser ginger glacier granite grove "
    "harbor hazel heron hickory honey horizon iris island ivory jade jasmine juniper kelp kestrel "
    "lagoon lantern lark laurel lemon lichen lily linen lotus lunar maple marble meadow mesa "
    "meteor mint moss nectar nova oak oasis ocean olive onyx orbit orchid osprey otter owl "
    "palm pebble pepper pine planet plum pollen poppy prairie quartz quill rain raven reef "
    "ridge river robin saffron sage salmon sequoia shell sierra silver sparrow spruce stone "
    "summit swan thistle thunder tide timber topaz tulip tundra valley velvet violet walnut "
    "willow wren yarrow zephyr"
).split()


@dataclass(frozen=True)
class User:
    annotator_id: str
    name: str | None
    role: str


TOKEN_ADMIN = User("admin-token", "Admin token", "admin")


def new_code() -> str:
    """142^3 * 90 ≈ 2.6e+08 combinations; plenty with login rate limiting."""
    return "-".join(secrets.choice(WORDS) for _ in range(3)) + f"-{secrets.randbelow(90) + 10}"


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def hash_code(code: str) -> str:
    return _h("code:" + code.strip().lower())


class LoginLimiter:
    def __init__(self):
        self._fails: dict[str, deque] = {}
        self._lock = threading.Lock()

    def check(self, ip: str):
        with self._lock:
            q = self._fails.get(ip, deque())
            while q and q[0] < time.time() - FAILURE_WINDOW:
                q.popleft()
            if len(q) >= MAX_FAILURES:
                raise HTTPException(429, "Too many wrong codes. Wait 10 minutes and try again.")

    def fail(self, ip: str):
        with self._lock:
            self._fails.setdefault(ip, deque()).append(time.time())


def create_session(conn, annotator_id: str) -> str:
    token = secrets.token_urlsafe(32)
    exp = (datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with conn:
        conn.execute("INSERT INTO sessions (token_hash, annotator_id, created_at, expires_at) "
                     "VALUES (?, ?, ?, ?)", (_h(token), annotator_id, utcnow(), exp))
    return token


def end_session(conn, token: str | None):
    if token:
        with conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_h(token),))


def drop_sessions(conn, annotator_id: str):
    conn.execute("DELETE FROM sessions WHERE annotator_id = ?", (annotator_id,))


def session_user(conn, token: str | None) -> User | None:
    if not token:
        return None
    r = conn.execute(
        "SELECT a.annotator_id, a.display_name, a.role FROM sessions s "
        "JOIN annotators a ON a.annotator_id = s.annotator_id "
        "WHERE s.token_hash = ? AND s.expires_at > ? AND a.active = 1",
        (_h(token), utcnow())).fetchone()
    return User(r[0], r[1], r[2] or "rater") if r else None


def user_by_code(conn, code: str) -> User | None:
    r = conn.execute("SELECT annotator_id, display_name, role FROM annotators "
                     "WHERE code_hash = ? AND active = 1", (hash_code(code),)).fetchone()
    return User(r[0], r[1], r[2] or "rater") if r else None


def next_annotator_id(conn) -> str:
    n = 0
    for (a,) in conn.execute("SELECT annotator_id FROM annotators"):
        if a.startswith("A") and a[1:].isdigit():
            n = max(n, int(a[1:]))
    return f"A{n + 1:02d}"


def add_person(conn, name: str, role: str = "rater") -> tuple[str, str]:
    """Create a person with a fresh code. Returns (annotator_id, code); the code isn't stored."""
    code = new_code()
    with conn:
        aid = next_annotator_id(conn)
        conn.execute("INSERT INTO annotators (annotator_id, active, created_at, display_name, role, "
                     "code_hash) VALUES (?, 1, ?, ?, ?, ?)", (aid, utcnow(), name, role, hash_code(code)))
    return aid, code


def reset_code(conn, annotator_id: str) -> str:
    code = new_code()
    with conn:
        conn.execute("UPDATE annotators SET code_hash = ? WHERE annotator_id = ?",
                     (hash_code(code), annotator_id))
        drop_sessions(conn, annotator_id)
    return code


def make_guard(settings):
    """App-wide dependency enforcing the rules in the module docstring."""

    async def guard(request: Request):
        path = request.url.path
        if not path.startswith("/api/") or path in PUBLIC_PATHS:
            return
        tok = settings.admin_token
        header = request.headers.get("x-admin-token")
        if tok and header and secrets.compare_digest(header, tok):
            request.state.user = TOKEN_ADMIN
            return
        if not settings.auth_required:
            return
        conn = connect(settings.db_path)
        try:
            user = session_user(conn, request.cookies.get(COOKIE))
        finally:
            conn.close()
        if user is None:
            raise HTTPException(401, "Please sign in again.")
        request.state.user = user
        if path.startswith(ADMIN_PREFIXES) and path not in OPEN_TO_ALL and user.role != "admin":
            raise HTTPException(403, "Admins only.")
        claimed = [request.query_params.get("annotator_id")]
        if request.method in ("POST", "PUT", "PATCH") and \
                request.headers.get("content-type", "").startswith("application/json"):
            try:
                body = await request.json()
            except ValueError:
                body = None
            if isinstance(body, dict):
                claimed.append(body.get("annotator_id"))
        if any(c is not None and c != user.annotator_id for c in claimed):
            raise HTTPException(403, "That belongs to someone else.")

    return guard

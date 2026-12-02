"""People, recordings ("Add a recording" form), and clip review.

Recording flow: form (link or upload) -> sources + debates rows -> background job downloads
and converts -> round appears under "Mark who's speaking". Recordings without a cleared
license_permission are saved but not downloaded until an admin updates the permission.

Clip flow: marker presses "I'm done" -> clips are cut (qc_status 'pending') -> the marker
keeps/rejects each one -> kept clips are 'approved' and handed to raters automatically.
"""
import re
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, Field

from . import auth, clipper, media
from .assign import AssignmentError, assign_all, unvolunteer, volunteer
from .db import connect, utcnow
from .importer import probe_wav
from .schemas import sanitize

CLEARED = {"granted", "official_download", "public_license"}
PERMISSIONS = CLEARED | {"permission_pending"}
OUTCOME_TYPES = {"official_judge_decision", "official_ballot_score", "post_debate_audience_vote",
                 "post_debate_poll", "unknown"}
SOURCE_HEADERS = ["source_id", "source_url", "title", "debate_type", "recording_date",
                  "license_permission", "access_notes", "tournament", "round_name", "submitted_by"]
DEBATE_HEADERS = ["debate_id", "source_id", "side_a", "side_b", "outcome_type", "winner_side",
                  "result_value", "result_source_url", "outcome_confidence"]
UPLOAD_EXT = {".mp3", ".m4a", ".mp4", ".webm", ".wav", ".flac", ".ogg", ".opus", ".mov", ".aac", ".mkv"}


class PersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    role: Literal["rater", "admin"] = "rater"


class ActiveIn(BaseModel):
    active: bool


class RoleIn(BaseModel):
    role: Literal["rater", "admin"]


class PermissionIn(BaseModel):
    license_permission: Literal["granted", "official_download", "public_license", "permission_pending"]
    access_notes: Optional[str] = None


class LoginIn(BaseModel):
    code: Optional[str] = None
    annotator_id: Optional[str] = None  # only when sign-in is off (local dev)


class QcDecision(BaseModel):
    clip_id: str
    qc_status: Literal["approved", "rejected", "pending"]
    reason: Optional[str] = None


class AnnotatorBody(BaseModel):
    annotator_id: str


class RateTooIn(BaseModel):
    annotator_id: str
    rate: bool


class QcIn(BaseModel):
    annotator_id: str
    decisions: list[QcDecision] = Field(min_length=1)


def _next_id(conn, table, col, prefix, width=3):
    n = 0
    for (v,) in conn.execute(f"SELECT {col} FROM {table}"):
        m = re.fullmatch(rf"{prefix}(\d+)", v or "")
        if m:
            n = max(n, int(m.group(1)))
    return f"{prefix}{n + 1:0{width}d}"


# ----------------------------------------------------------------------------- jobs
class Jobs:
    def __init__(self, settings):
        self.settings = settings
        self.pool = None if settings.run_jobs_inline else ThreadPoolExecutor(1, thread_name_prefix="ingest")

    def submit(self, job_id: int):
        if self.pool is None:
            self.run(job_id)
        else:
            self.pool.submit(self.run, job_id)

    def resume(self):
        """After a restart, pick unfinished jobs back up (downloads/conversion are idempotent)."""
        conn = connect(self.settings.db_path)
        try:
            ids = [r[0] for r in conn.execute("SELECT id FROM recordings WHERE status IN "
                                              "('queued', 'downloading', 'converting') ORDER BY id")]
        finally:
            conn.close()
        for i in ids:
            self.submit(i)

    def run(self, job_id: int):
        s = self.settings
        conn = connect(s.db_path)

        def status(st, err=None):
            with conn:
                conn.execute("UPDATE recordings SET status = ?, error = ?, updated_at = ? WHERE id = ?",
                             (st, err, utcnow(), job_id))
        try:
            job = conn.execute(
                "SELECT r.*, s.source_url, s.title, d.side_a, d.side_b FROM recordings r "
                "JOIN sources s ON s.source_id = r.source_id "
                "JOIN debates d ON d.debate_id = r.debate_id WHERE r.id = ?", (job_id,)).fetchone()
            sid, rid = job["source_id"], job["debate_id"]
            raw_dir = s.data_dir / "raw"
            if job["method"] == "url":
                status("downloading")
                raw = media.fetch(job["source_url"], raw_dir, sid)
            else:
                files = media.raw_files(raw_dir, sid)
                if not files:
                    raise media.MediaError("uploaded file is missing on the server; upload it again")
                raw = files[0]
            status("converting")
            wav = s.data_dir / "rounds" / f"{sid}.wav"
            media.to_wav(raw, wav)
            dur, _, _ = probe_wav(wav)
            now = utcnow()
            with conn:
                conn.execute(
                    "INSERT OR IGNORE INTO rounds (round_id, source_id, title, audio_path, duration_sec, "
                    "side_a, side_b, imported_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (rid, sid, job["title"], f"rounds/{sid}.wav", round(dur, 3),
                     job["side_a"], job["side_b"], now, now))
            status("ready")
        except Exception as e:  # noqa: BLE001 - shown to the user as the job's error
            status("failed", str(e)[:500] or e.__class__.__name__)
        finally:
            conn.close()


# ----------------------------------------------------------------------------- clips
def make_clips(conn: sqlite3.Connection, data_dir: Path, round_id: str) -> int:
    """(Re)cut a round's clips. Refuses once any of its clips were handed to raters."""
    r = conn.execute("SELECT * FROM rounds WHERE round_id = ?", (round_id,)).fetchone()
    handed = conn.execute("SELECT COUNT(*) FROM assignments a JOIN clips c ON c.clip_id = a.clip_id "
                          "WHERE c.debate_id = ?", (round_id,)).fetchone()[0]
    if handed:
        raise HTTPException(409, "This round's clips are already with raters, so they can't be "
                                 "re-cut. Ask an admin if something is wrong.")
    segs = [dict(x) for x in conn.execute(
        "SELECT s.id, s.kind, s.speaker_id, s.start_sec, s.end_sec, sp.side FROM segments s "
        "LEFT JOIN round_speakers sp ON sp.round_id = s.round_id AND sp.speaker_id = s.speaker_id "
        "WHERE s.round_id = ?", (round_id,))]
    audio = clipper.read_wav(data_dir / r["audio_path"])
    cuts = clipper.plan_round(audio, round_id, segs)
    old = [x[0] for x in conn.execute("SELECT clip_id FROM clips WHERE debate_id = ?", (round_id,))]
    now = utcnow()
    with conn:
        conn.executemany("DELETE FROM review_flags WHERE clip_id = ?", [(c,) for c in old])
        conn.execute("DELETE FROM clips WHERE debate_id = ?", (round_id,))
        for c in cuts:
            path = f"clips/{c.clip_id}.wav"
            clipper.write_clip(audio, c, data_dir / path)
            conn.execute(
                "INSERT INTO clips (clip_id, debate_id, source_id, speech_id, speaker_id, side, "
                "start_sec, end_sec, audio_path, transcript, qc_status, duration_sec, sample_rate, "
                "channels, imported_at) VALUES (?,?,?,?,?,?,?,?,?,NULL,'pending',?,16000,1,?)",
                (c.clip_id, round_id, r["source_id"], f"{round_id}-SEG{c.segment['id']}",
                 c.segment["speaker_id"], c.segment["side"], round(c.start, 3), round(c.end, 3),
                 path, round(c.end - c.start, 3), now))
    keep = {c.clip_id for c in cuts}
    for cid in old:
        if cid not in keep:
            (data_dir / "clips" / f"{cid}.wav").unlink(missing_ok=True)
    return len(cuts)


def hand_out(conn, raters_per_clip: int) -> tuple[int, str | None]:
    try:
        return assign_all(conn, raters_per_clip)["new_assignments"], None
    except AssignmentError:  # not enough people yet; kept clips wait until an admin hands out
        return 0, (f"Kept clips are saved but need at least {raters_per_clip} active people "
                   "before they can go to raters. Ask an admin to add people.")


# ----------------------------------------------------------------------------- router
def build_router(settings, get_conn, require_admin, require_annotator, jobs: Jobs) -> APIRouter:
    router = APIRouter()
    admin = [Depends(require_admin)]
    limiter = auth.LoginLimiter()

    def current(request: Request) -> str | None:
        u = getattr(request.state, "user", None)
        return u.annotator_id if u else None

    # ------------------------------------------------------------------ sign-in
    @router.post("/api/login")
    def login(body: LoginIn, request: Request, response: Response, conn=Depends(get_conn)):
        if settings.auth_required:
            ip = request.client.host if request.client else "?"
            limiter.check(ip)
            user = auth.user_by_code(conn, body.code or "")
            if user is None:
                limiter.fail(ip)
                raise HTTPException(401, "That code didn't work. Check it and try again.")
            token = auth.create_session(conn, user.annotator_id)
            response.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True,
                                samesite="lax", secure=request.url.scheme == "https")
            return {"annotator_id": user.annotator_id, "name": user.name, "role": user.role}
        aid = (body.annotator_id or "").strip()
        require_annotator(conn, aid)
        r = conn.execute("SELECT display_name, role FROM annotators WHERE annotator_id = ?", (aid,)).fetchone()
        return {"annotator_id": aid, "name": r["display_name"], "role": r["role"] or "rater"}

    @router.get("/api/me")
    def me(request: Request, conn=Depends(get_conn)):
        if not settings.auth_required:
            return {"auth_required": False, "user": None}
        u = auth.session_user(conn, request.cookies.get(auth.COOKIE))
        return {"auth_required": True,
                "user": {"annotator_id": u.annotator_id, "name": u.name, "role": u.role} if u else None}

    @router.post("/api/logout")
    def logout(request: Request, response: Response, conn=Depends(get_conn)):
        auth.end_session(conn, request.cookies.get(auth.COOKIE))
        response.delete_cookie(auth.COOKIE)
        return {"ok": True}

    # ------------------------------------------------------------------ people (admin)
    def people(conn):
        return [{"annotator_id": r[0], "name": r[1], "role": r[2] or "rater", "active": bool(r[3]),
                 "has_code": r[4] is not None, "created_at": r[5]}
                for r in conn.execute("SELECT annotator_id, display_name, role, active, code_hash, "
                                      "created_at FROM annotators ORDER BY annotator_id")]

    @router.get("/api/admin/people", dependencies=admin)
    def list_people(conn=Depends(get_conn)):
        return people(conn)

    @router.post("/api/admin/people", dependencies=admin)
    def create_person(body: PersonIn, conn=Depends(get_conn)):
        aid, code = auth.add_person(conn, sanitize(body.name), body.role)
        return {"annotator_id": aid, "name": body.name, "role": body.role, "code": code}

    @router.post("/api/admin/people/{aid}/reset-code", dependencies=admin)
    def reset(aid: str, conn=Depends(get_conn)):
        if not any(p["annotator_id"] == aid for p in people(conn)):
            raise HTTPException(404, "unknown person")
        return {"annotator_id": aid, "code": auth.reset_code(conn, aid)}

    @router.post("/api/admin/people/{aid}/active", dependencies=admin)
    def set_active(aid: str, body: ActiveIn, conn=Depends(get_conn)):
        with conn:
            conn.execute("UPDATE annotators SET active = ? WHERE annotator_id = ?", (int(body.active), aid))
            if not body.active:
                auth.drop_sessions(conn, aid)
        return people(conn)

    @router.post("/api/admin/people/{aid}/role", dependencies=admin)
    def set_role(aid: str, body: RoleIn, conn=Depends(get_conn)):
        with conn:
            conn.execute("UPDATE annotators SET role = ? WHERE annotator_id = ?", (body.role, aid))
        return people(conn)

    # ------------------------------------------------------------------ recordings
    def recording_rows(conn):
        rows = conn.execute(
            "SELECT r.id, r.source_id, r.debate_id AS round_id, r.method, r.status, r.error, "
            "r.created_by, r.created_at, r.updated_at, s.title, s.source_url, s.license_permission "
            "FROM recordings r JOIN sources s ON s.source_id = r.source_id ORDER BY r.id DESC")
        return [dict(x) for x in rows]

    @router.get("/api/recordings")
    def list_recordings(request: Request, conn=Depends(get_conn)):
        if settings.auth_required and current(request) is None:
            raise HTTPException(401, "Please sign in again.")
        return recording_rows(conn)

    @router.post("/api/recordings", status_code=201)
    async def add_recording(
        request: Request,
        title: str = Form(..., min_length=1, max_length=200),
        source_url: str = Form(""),
        license_permission: str = Form(...),
        access_notes: str = Form(""),
        debate_type: str = Form("college"),
        recording_date: str = Form(""),
        tournament: str = Form(""),
        round_name: str = Form(""),
        side_a: str = Form(""),
        side_b: str = Form(""),
        outcome_type: str = Form("unknown"),
        winner_side: str = Form(""),
        result_source_url: str = Form(""),
        annotator_id: str = Form(""),
        file: Optional[UploadFile] = File(None),
    ):
        who = current(request) or annotator_id or None
        if settings.auth_required and who is None:
            raise HTTPException(401, "Please sign in again.")
        if license_permission not in PERMISSIONS:
            raise HTTPException(422, "pick a permission option")
        if outcome_type not in OUTCOME_TYPES:
            raise HTTPException(422, "pick a result type")
        if winner_side and outcome_type == "unknown":
            raise HTTPException(422, "only fill in the winner when you have an official result")
        if winner_side and winner_side not in (side_a, side_b):
            raise HTTPException(422, "winner must be one of the two teams, written the same way")
        has_file = file is not None and file.filename
        url = source_url.strip()
        if not has_file and not url:
            raise HTTPException(422, "paste a link or choose a file")
        if url and not re.match(r"https?://", url):
            raise HTTPException(422, "link must start with http:// or https://")
        ext = Path(file.filename).suffix.lower() if has_file else ""
        if has_file and ext not in UPLOAD_EXT:
            raise HTTPException(422, f"unsupported file type {ext or '(none)'}; use audio or video")

        conn = connect(settings.db_path)
        try:
            now = utcnow()
            with conn:
                sid = _next_id(conn, "sources", "source_id", "SRC")
                did = _next_id(conn, "debates", "debate_id", "D")
                conn.execute(
                    f"INSERT INTO sources ({', '.join(SOURCE_HEADERS)}, created_at) "
                    f"VALUES ({', '.join('?' * (len(SOURCE_HEADERS) + 1))})",
                    (sid, url or None, sanitize(title), debate_type, recording_date or None,
                     license_permission, sanitize(access_notes), sanitize(tournament),
                     sanitize(round_name), who, now))
                conn.execute(
                    "INSERT INTO debates (debate_id, source_id, side_a, side_b, outcome_type, "
                    "winner_side, result_source_url, outcome_confidence) VALUES (?,?,?,?,?,?,?,?)",
                    (did, sid, sanitize(side_a), sanitize(side_b), outcome_type,
                     sanitize(winner_side), sanitize(result_source_url),
                     "verified" if winner_side and result_source_url else "unknown"))
                status = "queued" if license_permission in CLEARED else "needs_permission"
                cur = conn.execute(
                    "INSERT INTO recordings (source_id, debate_id, method, status, created_by, "
                    "created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                    (sid, did, "upload" if has_file else "url", status, who, now, now))
                job_id = cur.lastrowid
            if has_file:
                raw_dir = settings.data_dir / "raw"
                raw_dir.mkdir(parents=True, exist_ok=True)
                dest, limit, size = raw_dir / f"{sid}{ext}", settings.max_upload_mb * 1024 * 1024, 0
                with open(dest, "wb") as out:
                    while chunk := await file.read(1024 * 1024):
                        size += len(chunk)
                        if size > limit:
                            out.close()
                            dest.unlink(missing_ok=True)
                            with conn:
                                conn.execute("UPDATE recordings SET status = 'failed', error = ? "
                                             "WHERE id = ?", ("file too large", job_id))
                            raise HTTPException(413, f"file is over {settings.max_upload_mb} MB")
                        out.write(chunk)
        finally:
            conn.close()
        if status == "queued":
            jobs.submit(job_id)
        conn = connect(settings.db_path)
        try:
            return next(r for r in recording_rows(conn) if r["id"] == job_id)
        finally:
            conn.close()

    @router.post("/api/recordings/{job_id}/retry")
    def retry(job_id: int, request: Request, conn=Depends(get_conn)):
        if settings.auth_required and current(request) is None:
            raise HTTPException(401, "Please sign in again.")
        r = conn.execute("SELECT r.status, s.license_permission FROM recordings r JOIN sources s "
                         "ON s.source_id = r.source_id WHERE r.id = ?", (job_id,)).fetchone()
        if r is None:
            raise HTTPException(404, "unknown recording")
        if r["status"] != "failed":
            raise HTTPException(409, "only failed recordings can be retried")
        with conn:
            conn.execute("UPDATE recordings SET status = 'queued', error = NULL, updated_at = ? "
                         "WHERE id = ?", (utcnow(), job_id))
        jobs.submit(job_id)
        return {"ok": True}

    @router.post("/api/admin/recordings/{job_id}/permission", dependencies=admin)
    def set_permission(job_id: int, body: PermissionIn, conn=Depends(get_conn)):
        r = conn.execute("SELECT source_id, status FROM recordings WHERE id = ?", (job_id,)).fetchone()
        if r is None:
            raise HTTPException(404, "unknown recording")
        start = body.license_permission in CLEARED and r["status"] == "needs_permission"
        with conn:
            conn.execute("UPDATE sources SET license_permission = ?, access_notes = "
                         "COALESCE(?, access_notes) WHERE source_id = ?",
                         (body.license_permission, sanitize(body.access_notes), r["source_id"]))
            if start:
                conn.execute("UPDATE recordings SET status = 'queued', updated_at = ? WHERE id = ?",
                             (utcnow(), job_id))
        if start:
            jobs.submit(job_id)
        return {"ok": True, "started": start}

    # ------------------------------------------------------------------ clip review
    def reviewer(conn, round_id, annotator_id, request):
        u = getattr(request.state, "user", None)
        r = conn.execute("SELECT claimed_by FROM rounds WHERE round_id = ?", (round_id,)).fetchone()
        if r is None:
            raise HTTPException(404, "unknown round")
        if u is not None and u.role == "admin":
            return
        require_annotator(conn, annotator_id)
        if r["claimed_by"] != annotator_id:
            raise HTTPException(403, "only the person who marked this round reviews its clips")

    @router.get("/api/rounds/{round_id}/clips")
    def round_clips(round_id: str, annotator_id: str, request: Request, conn=Depends(get_conn)):
        reviewer(conn, round_id, annotator_id, request)
        rows = conn.execute(
            "SELECT c.clip_id, c.start_sec, c.end_sec, c.speaker_id, c.qc_status, c.qc_reason, "
            "sp.label AS speaker_label, (SELECT COUNT(*) FROM assignments a WHERE a.clip_id = c.clip_id) "
            "AS n_assigned FROM clips c LEFT JOIN round_speakers sp ON sp.round_id = c.debate_id "
            "AND sp.speaker_id = c.speaker_id WHERE c.debate_id = ? ORDER BY c.start_sec", (round_id,))
        return [{**dict(r), "audio_url": f"/api/clips/{quote(r['clip_id'])}/audio?"
                                         f"annotator_id={quote(annotator_id)}"}
                for r in rows]

    @router.post("/api/rounds/{round_id}/make-clips")
    def remake(round_id: str, body: AnnotatorBody, request: Request, conn=Depends(get_conn)):
        reviewer(conn, round_id, body.annotator_id, request)
        st = conn.execute("SELECT status FROM rounds WHERE round_id = ?", (round_id,)).fetchone()[0]
        if st != "done":
            raise HTTPException(409, "press \"I'm done\" on the round first")
        return {"clips": make_clips(conn, settings.data_dir, round_id)}

    @router.post("/api/rounds/{round_id}/clips/review")
    def review(round_id: str, body: QcIn, request: Request, conn=Depends(get_conn)):
        reviewer(conn, round_id, body.annotator_id, request)
        ids = {d.clip_id for d in body.decisions}
        rows = {r[0]: r[1] for r in conn.execute(
            f"SELECT c.clip_id, (SELECT COUNT(*) FROM assignments a WHERE a.clip_id = c.clip_id) "
            f"FROM clips c WHERE c.debate_id = ? AND c.clip_id IN ({','.join('?' * len(ids))})",
            (round_id, *ids))}
        if missing := ids - set(rows):
            raise HTTPException(404, f"not clips of this round: {sorted(missing)[:5]}")
        if locked := [d.clip_id for d in body.decisions if rows[d.clip_id] and d.qc_status != "approved"]:
            raise HTTPException(409, f"already with raters, can't un-keep: {locked[:5]}")
        with conn:
            conn.executemany("UPDATE clips SET qc_status = ?, qc_reason = ? WHERE clip_id = ?",
                             [(d.qc_status, sanitize(d.reason) if d.qc_status == "rejected" else None,
                               d.clip_id) for d in body.decisions])
        handed, note = hand_out(conn, settings.raters_per_clip)
        return {"ok": True, "handed_out": handed, "note": note}

    @router.post("/api/rounds/{round_id}/rate-too")
    def rate_too(round_id: str, body: RateTooIn, conn=Depends(get_conn)):
        """Marker/uploader opts in (or back out) as one of the raters for this round's clips."""
        require_annotator(conn, body.annotator_id)
        r = conn.execute("SELECT r.claimed_by, c.created_by FROM rounds r LEFT JOIN recordings c "
                         "ON c.debate_id = r.round_id WHERE r.round_id = ?", (round_id,)).fetchone()
        if r is None:
            raise HTTPException(404, "unknown round")
        if body.annotator_id not in (r["claimed_by"], r["created_by"]):
            raise HTTPException(403, "only the person who added or marked this recording can choose this")
        out = {"added": 0, "already_full": 0}
        try:
            if body.rate:
                out = volunteer(conn, round_id, body.annotator_id, settings.raters_per_clip)
            else:
                unvolunteer(conn, round_id, body.annotator_id)
        except AssignmentError as e:
            raise HTTPException(409, str(e)) from e
        hand_out(conn, settings.raters_per_clip)
        return {"rating": body.rate, **out}

    return router


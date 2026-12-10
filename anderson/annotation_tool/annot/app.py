"""FastAPI app. Run: uvicorn annot.app:app --reload (from anderson/annotation_tool)."""
import secrets
import sqlite3
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse
from starlette.background import BackgroundTask
from fastapi.staticfiles import StaticFiles

from . import aggregate, auth, recordings, results, rounds, training
from .assign import assign_all, next_assignment, open_clips
from .config import EMOTION_NAMES, EMOTIONS, STRENGTH_ANCHORS, Settings, settings_from_env
from .db import DELETED_ROUNDS, annotation_id, connect, init_db, parse_annotation_id, utcnow
from .importer import import_manifest, resolve_audio
from .schemas import (AnnotationIn, AnnotationOut, AnnotatorsIn, AssignIn, ClipView, FlagIn,
                      Progress, RatingFields, SkipIn)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or settings_from_env()
    init_db(settings.db_path)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    app = FastAPI(title="DebateLens Annotation Tool",
                  dependencies=[Depends(auth.make_guard(settings))])
    app.state.settings = settings

    # ------------------------------------------------------------------ deps
    def get_conn():
        conn = connect(settings.db_path)
        try:
            yield conn
        finally:
            conn.close()

    def require_admin(request: Request, x_admin_token: str | None = Header(default=None)):
        user = getattr(request.state, "user", None)
        if user is not None and user.role == "admin":
            return
        if settings.auth_required:
            raise HTTPException(403, "Admins only.")
        if settings.admin_token and not (
                x_admin_token and secrets.compare_digest(x_admin_token, settings.admin_token)):
            raise HTTPException(401, "admin token required (X-Admin-Token header)")

    def require_annotator(conn: sqlite3.Connection, annotator_id: str) -> None:
        row = conn.execute("SELECT active FROM annotators WHERE annotator_id = ?",
                           (annotator_id,)).fetchone()
        if row is None or not row["active"]:
            raise HTTPException(404, f"unknown or inactive annotator {annotator_id!r}")

    def assignment(conn, clip_id, annotator_id):
        row = conn.execute("SELECT * FROM live_assignments WHERE clip_id = ? AND annotator_id = ?",
                           (clip_id, annotator_id)).fetchone()
        if row is None:
            # Every kept clip is open to everyone: add any that are missing, then look again.
            assign_all(conn, only=annotator_id)
            row = conn.execute("SELECT * FROM live_assignments WHERE clip_id = ? AND annotator_id = ?",
                               (clip_id, annotator_id)).fetchone()
        if row is None:
            raise HTTPException(404, "unknown clip")
        return row

    def latest_own(conn, clip_id, annotator_id) -> AnnotationOut | None:
        r = conn.execute("SELECT * FROM annotations WHERE clip_id = ? AND annotator_id = ? "
                         "ORDER BY version DESC LIMIT 1", (clip_id, annotator_id)).fetchone()
        return AnnotationOut(**aggregate.annotation_row(r)) if r else None

    def clip_view(conn, clip_id, annotator_id) -> ClipView:
        a = assignment(conn, clip_id, annotator_id)
        clip = conn.execute("SELECT speaker_id, duration_sec FROM clips WHERE clip_id = ?",
                            (clip_id,)).fetchone()
        idx = conn.execute("SELECT COUNT(*) FROM live_assignments WHERE annotator_id = ? "
                           "AND queue_pos <= ?", (annotator_id, a["queue_pos"])).fetchone()[0]
        n = conn.execute("SELECT COUNT(*) FROM assignments WHERE clip_id = ? AND status = 'complete'",
                         (clip_id,)).fetchone()[0]
        return ClipView(
            clip_id=clip_id,
            speaker_id=clip["speaker_id"] if settings.show_speaker_id else None,
            duration_sec=clip["duration_sec"],
            audio_url=f"/api/clips/{quote(clip_id)}/audio?annotator_id={quote(annotator_id)}",
            queue_index=idx, n_answers=n, goal=settings.raters_per_clip, assignment_status=a["status"],
            my_annotation=latest_own(conn, clip_id, annotator_id))

    def insert_annotation(conn, clip_id, body: RatingFields, version: int) -> AnnotationOut:
        try:
            with conn:
                cur = conn.execute(
                    "INSERT INTO annotations (clip_id, annotator_id, primary_emotion, "
                    "secondary_emotion, strength, status, reason, notes, submitted_at, version) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (clip_id, body.annotator_id, body.primary_emotion, body.secondary_emotion,
                     body.strength, body.status, body.reason, body.notes, utcnow(), version))
                done = conn.execute("UPDATE assignments SET status = 'complete' WHERE clip_id = ? "
                                    "AND annotator_id = ? AND clip_id IN (SELECT clip_id FROM clips "
                                    "WHERE qc_status = 'approved')", (clip_id, body.annotator_id))
                if done.rowcount == 0:  # clip was un-kept meanwhile: roll back
                    raise HTTPException(404, "this clip was taken out")
        except sqlite3.IntegrityError as e:
            raise HTTPException(409, f"conflicting submission: {e}") from e
        r = conn.execute("SELECT * FROM annotations WHERE id = ?", (cur.lastrowid,)).fetchone()
        return AnnotationOut(**aggregate.annotation_row(r))

    # ------------------------------------------------------------------ annotator API
    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/api/meta")
    def meta():
        return {"emotions": [{"code": e, "name": EMOTION_NAMES[e]} for e in EMOTIONS],
                "strength_anchors": STRENGTH_ANCHORS}

    @app.get("/api/progress", response_model=Progress)
    def progress(annotator_id: str, conn=Depends(get_conn)):
        require_annotator(conn, annotator_id)
        assign_all(conn, only=annotator_id)
        needed = sum(r["answers"] < settings.raters_per_clip for r in open_clips(conn, annotator_id))
        counts = dict(conn.execute("SELECT status, COUNT(*) FROM live_assignments "
                                   "WHERE annotator_id = ? GROUP BY status", (annotator_id,)))
        return Progress(annotator_id=annotator_id, assigned=sum(counts.values()),
                        complete=counts.get("complete", 0), skipped=counts.get("skipped", 0),
                        pending=counts.get("pending", 0), needed=needed)

    @app.get("/api/assignments")
    def my_queue(annotator_id: str, conn=Depends(get_conn)):
        """Own queue in order (clip_id + status only), used for Previous/Next navigation."""
        require_annotator(conn, annotator_id)
        assign_all(conn, only=annotator_id)
        rows = conn.execute("SELECT clip_id, status FROM live_assignments WHERE annotator_id = ? "
                            "ORDER BY queue_pos", (annotator_id,)).fetchall()
        return [{"clip_id": r[0], "status": r[1]} for r in rows]

    @app.get("/api/all-clips")
    def all_clips(annotator_id: str, conn=Depends(get_conn)):
        """Every kept clip, with this person's status. No labels or verdicts."""
        require_annotator(conn, annotator_id)
        assign_all(conn, only=annotator_id)
        return [dict(r) for r in conn.execute(
            "SELECT c.clip_id, c.debate_id, c.start_sec, c.end_sec, a.status, (SELECT COUNT(*) FROM assignments b WHERE b.clip_id = c.clip_id "
            "AND b.status = 'complete') AS answers FROM clips c JOIN assignments a ON "
            "a.clip_id = c.clip_id AND a.annotator_id = ? "
            "WHERE c.qc_status = 'approved' ORDER BY c.debate_id, c.start_sec, c.clip_id", (annotator_id,))]

    @app.get("/api/assignments/next")
    def next_clip(annotator_id: str, conn=Depends(get_conn)):
        require_annotator(conn, annotator_id)
        assign_all(conn, only=annotator_id)
        cid = next_assignment(conn, annotator_id, settings.raters_per_clip)
        return {"done": cid is None, "clip": clip_view(conn, cid, annotator_id) if cid else None}

    @app.post("/api/assignments/skip")
    def skip(body: SkipIn, conn=Depends(get_conn)):
        require_annotator(conn, body.annotator_id)
        a = assignment(conn, body.clip_id, body.annotator_id)
        if a["status"] == "complete":
            raise HTTPException(409, "already submitted; revise instead of skipping")
        with conn:
            # Move to the back of the queue so other pending clips come first.
            conn.execute("UPDATE assignments SET status = 'skipped', queue_pos = "
                         "(SELECT MAX(queue_pos) + 1 FROM assignments WHERE annotator_id = ?) "
                         "WHERE clip_id = ? AND annotator_id = ?",
                         (body.annotator_id, body.clip_id, body.annotator_id))
        return {"ok": True}

    @app.get("/api/clips/{clip_id}", response_model=ClipView)
    def get_clip(clip_id: str, annotator_id: str, conn=Depends(get_conn)):
        require_annotator(conn, annotator_id)
        return clip_view(conn, clip_id, annotator_id)

    @app.get("/api/clips/{clip_id}/audio")
    def audio(clip_id: str, annotator_id: str, request: Request, conn=Depends(get_conn)):
        require_annotator(conn, annotator_id)
        row = conn.execute("SELECT c.audio_path, r.claimed_by FROM clips c LEFT JOIN rounds r "
                           "ON r.round_id = c.debate_id WHERE c.clip_id = ? AND c.qc_status NOT LIKE 'deleted:%'", (clip_id,)).fetchone()
        user = getattr(request.state, "user", None)
        if row is None or not (row["claimed_by"] == annotator_id
                               or (user is not None and user.role == "admin")):
            assignment(conn, clip_id, annotator_id)
        try:
            path = resolve_audio(settings.data_dir, row["audio_path"])
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        if not path.is_file():
            raise HTTPException(404, "audio file missing on server")
        return FileResponse(path, media_type="audio/wav")

    @app.post("/api/annotations", response_model=AnnotationOut, status_code=201)
    def create_annotation(body: AnnotationIn, conn=Depends(get_conn)):
        require_annotator(conn, body.annotator_id)
        assignment(conn, body.clip_id, body.annotator_id)
        prior = conn.execute("SELECT id FROM annotations WHERE clip_id = ? AND annotator_id = ? "
                             "LIMIT 1", (body.clip_id, body.annotator_id)).fetchone()
        if prior:
            raise HTTPException(409, f"already submitted ({annotation_id(prior[0])}); "
                                     "use PUT /api/annotations/{id} to revise")
        return insert_annotation(conn, body.clip_id, body, version=1)

    @app.put("/api/annotations/{ann_id}", response_model=AnnotationOut)
    def revise_annotation(ann_id: str, body: RatingFields, conn=Depends(get_conn)):
        require_annotator(conn, body.annotator_id)
        rid = parse_annotation_id(ann_id)
        orig = conn.execute("SELECT * FROM annotations WHERE id = ?", (rid,)).fetchone() if rid else None
        if orig is None:
            raise HTTPException(404, "unknown annotation")
        if orig["annotator_id"] != body.annotator_id:
            raise HTTPException(403, "you can only revise your own annotations")
        v = conn.execute("SELECT MAX(version) FROM annotations WHERE clip_id = ? AND "
                         "annotator_id = ?", (orig["clip_id"], body.annotator_id)).fetchone()[0]
        return insert_annotation(conn, orig["clip_id"], body, version=v + 1)

    # ------------------------------------------------------------------ admin API
    admin = [Depends(require_admin)]

    @app.post("/api/import-clips", dependencies=admin)
    async def import_clips(request: Request, dry_run: bool = False):
        text = (await request.body()).decode("utf-8-sig", errors="replace")
        if not text.strip():
            raise HTTPException(400, "send clips.csv as the request body")
        conn = connect(settings.db_path)
        try:
            return import_manifest(conn, text, settings.data_dir, dry_run).to_dict()
        finally:
            conn.close()

    @app.get("/api/admin/annotators", dependencies=admin)
    def list_annotators(conn=Depends(get_conn)):
        return [dict(r) for r in conn.execute(
            "SELECT annotator_id, display_name, role, active, created_at FROM annotators "
            "ORDER BY annotator_id")]

    @app.post("/api/admin/annotators", dependencies=admin)
    def add_annotators(body: AnnotatorsIn, conn=Depends(get_conn)):
        with conn:
            conn.executemany("INSERT INTO annotators (annotator_id, active, created_at) "
                             "VALUES (?, 1, ?) ON CONFLICT(annotator_id) DO UPDATE SET active = 1",
                             [(a, utcnow()) for a in body.annotator_ids])
        return list_annotators(conn)

    @app.post("/api/admin/assign", dependencies=admin)
    def run_assign(body: AssignIn, conn=Depends(get_conn)):
        return assign_all(conn, seed=body.seed)

    @app.post("/api/admin/clips/{clip_id}/flag", dependencies=admin)
    def flag(clip_id: str, body: FlagIn, conn=Depends(get_conn)):
        if conn.execute("SELECT 1 FROM clips WHERE clip_id = ?", (clip_id,)).fetchone() is None:
            raise HTTPException(404, "unknown clip")
        with conn:
            conn.execute("INSERT INTO review_flags (clip_id, note, created_at) VALUES (?, ?, ?)",
                         (clip_id, body.note, utcnow()))
        return {"ok": True}

    @app.get("/api/admin/coverage", dependencies=admin)
    def coverage(conn=Depends(get_conn)):
        k = settings.raters_per_clip
        per_ann = {}
        for r in conn.execute("SELECT a.annotator_id, s.status, COUNT(s.clip_id) FROM annotators a "
                              "LEFT JOIN live_assignments s ON s.annotator_id = a.annotator_id "
                              "GROUP BY a.annotator_id, s.status"):
            d = per_ann.setdefault(r[0], {"annotator_id": r[0], "assigned": 0, "pending": 0,
                                          "skipped": 0, "complete": 0})
            if r[1]:
                d[r[1]] = r[2]
                d["assigned"] += r[2]
        done = {r[0]: (r[1], r[2]) for r in conn.execute(
            "SELECT clip_id, COUNT(*), SUM(status = 'complete') FROM assignments GROUP BY clip_id")}
        labels = aggregate.label_rows(conn)
        review = [{"clip_id": row["clip_id"], "n_valid_raters": row["n_valid_raters"],
                   "n_unusable": row["n_unusable"], "reasons": reasons}
                  for row, reasons in labels
                  if reasons and (done.get(row["clip_id"], (0, 0))[1] or 0) >= 1
                  and done[row["clip_id"]][1] >= k]
        status_counts = {"valid": 0, "uncertain": 0, "unusable": 0}
        for r in aggregate.latest_annotations(conn):
            status_counts[r["status"]] += 1
        return {
            "raters_per_clip": k,
            "clips_total": len(labels),
            "clips_under_assigned": sum(1 for row, _ in labels if (done.get(row["clip_id"], (0, 0))[1] or 0) < k),
            "clips_with_enough_valid": sum(1 for row, _ in labels if row["n_valid_raters"] >= k),
            "latest_status_counts": status_counts,
            "per_annotator": sorted(per_ann.values(), key=lambda d: d["annotator_id"]),
            "needs_review": review,
            "flags": [dict(r) for r in conn.execute("SELECT * FROM review_flags ORDER BY id")],
        }

    def csv_response(text: str, name: str):
        return PlainTextResponse(text, media_type="text/csv",
                                 headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/export/annotations.csv", dependencies=admin)
    def export_annotations(latest_only: bool = Query(False), conn=Depends(get_conn)):
        rows = aggregate.annotation_rows(conn, latest_only)
        return csv_response(aggregate.to_csv(rows, aggregate.ANNOTATION_HEADERS), "annotations.csv")

    @app.get("/api/export/labels.csv", dependencies=admin)
    def export_labels(conn=Depends(get_conn)):
        rows = [row for row, _ in aggregate.label_rows(conn)]
        return csv_response(aggregate.to_csv(rows, aggregate.LABEL_HEADERS), "labels.csv")

    @app.get("/api/export/training_data.zip")  # anyone signed in (global guard)
    def export_training(conn=Depends(get_conn)):
        path, n = training.build_zip(conn, settings.data_dir)
        done = BackgroundTask(lambda: Path(path).unlink(missing_ok=True))
        if n == 0:
            Path(path).unlink(missing_ok=True)
            raise HTTPException(409, "No rated clips yet. Rate some clips first.")
        return FileResponse(path, media_type="application/zip",
                            filename="debatelens_training_data.zip", background=done)

    @app.get("/api/export/assignment_status.csv", dependencies=admin)
    def export_assignments(conn=Depends(get_conn)):
        return csv_response(aggregate.to_csv(aggregate.assignment_rows(conn),
                                             aggregate.ASSIGNMENT_HEADERS), "assignment_status.csv")

    @app.get("/api/export/speaker_segments.csv", dependencies=admin)
    def export_segments(conn=Depends(get_conn)):
        return csv_response(aggregate.to_csv(rounds.segment_rows(conn), rounds.SEGMENT_HEADERS,
                                             text_fields=("speaker_label",)),
                            "speaker_segments.csv")

    @app.get("/api/export/sources.csv", dependencies=admin)
    def export_sources(conn=Depends(get_conn)):
        rows = [dict(r) for r in conn.execute(f"SELECT * FROM sources WHERE source_id NOT IN (SELECT source_id FROM recordings WHERE deleted_at IS NOT NULL) ORDER BY source_id")]
        return csv_response(aggregate.to_csv(rows, recordings.SOURCE_HEADERS,
                                             text_fields=("title", "access_notes")), "sources.csv")

    @app.get("/api/export/debates.csv", dependencies=admin)
    def export_debates(conn=Depends(get_conn)):
        rows = [dict(r) for r in conn.execute(f"SELECT * FROM debates WHERE debate_id NOT IN {DELETED_ROUNDS} ORDER BY debate_id")]
        return csv_response(aggregate.to_csv(rows, recordings.DEBATE_HEADERS, text_fields=()),
                            "debates.csv")

    jobs = recordings.Jobs(settings)
    app.state.jobs = jobs
    app.include_router(recordings.build_router(settings, get_conn, require_admin, require_annotator, jobs))
    app.include_router(results.build_router(settings, get_conn, require_annotator))
    app.include_router(rounds.build_router(settings, get_conn, require_admin, require_annotator))
    jobs.resume()

    # ------------------------------------------------------------------ built frontend
    dist = Path(__file__).resolve().parent.parent / "web" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")

    return app


app = create_app()

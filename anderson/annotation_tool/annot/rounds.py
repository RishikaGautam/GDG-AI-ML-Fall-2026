"""Speaker-turn marking on full debate rounds (the spec's "manual speaker tracking").

A teammate claims a round, names its speakers, then marks who is talking when.
Segments are working data (editable), unlike emotion annotations. The export
speaker_segments.csv feeds pipeline/make_clips.py, which cuts 3-5 s single-speaker clips.

Rounds never carry outcome/winner data, so markers can't leak it into clips.
"""
import csv
import io
import re
import sqlite3
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

from .db import connect, utcnow
from .importer import SAFE_ID, probe_wav, resolve_audio
from .schemas import sanitize

ROUND_COLUMNS = ["round_id", "source_id", "title", "audio_path", "side_a", "side_b"]
SEGMENT_HEADERS = ["round_id", "source_id", "segment_id", "kind", "speaker_id", "speaker_label",
                   "side", "start_sec", "end_sec", "annotator_id", "round_status"]
END_TOLERANCE = 0.5  # seconds past the file end allowed (player rounding)


class SpeakerIn(BaseModel):
    speaker_id: Optional[str] = None  # omit to create
    label: str = Field(min_length=1, max_length=80)
    side: Optional[str] = Field(default=None, max_length=40)

    @field_validator("label", "side")
    @classmethod
    def _clean(cls, v):
        return sanitize(v)


class SpeakersIn(BaseModel):
    annotator_id: str
    speakers: list[SpeakerIn]


class SegmentIn(BaseModel):
    annotator_id: str
    kind: Literal["speaker", "crosstalk", "other"]
    speaker_id: Optional[str] = None
    start_sec: float = Field(ge=0)
    end_sec: float = Field(gt=0)


class AnnotatorIn(BaseModel):
    annotator_id: str


def import_rounds(conn: sqlite3.Connection, csv_text: str, data_dir: Path) -> dict:
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("﻿")))
    header = [h.strip() for h in (reader.fieldnames or [])]
    missing = [c for c in ROUND_COLUMNS if c not in header]
    if missing:
        return {"ok": False, "header_errors": [f"missing columns: {', '.join(missing)}"], "rows": []}
    reader.fieldnames = header
    rows, now = [], utcnow()
    for i, raw in enumerate(reader, start=1):
        r = {c: (raw.get(c) or "").strip() for c in ROUND_COLUMNS}
        errors = []
        if not SAFE_ID.fullmatch(r["round_id"]):
            errors.append("round_id must be letters, digits, '_', '-' or '.'")
        if not r["source_id"]:
            errors.append("source_id is empty")
        dur = None
        try:
            path = resolve_audio(data_dir, r["audio_path"])
            if not path.is_file():
                errors.append(f"audio file not found: {r['audio_path']}")
            else:
                dur, sr, ch = probe_wav(path)
                if sr != 16000 or ch != 1:
                    errors.append(f"audio is {sr} Hz / {ch} ch; run pipeline/ingest.py (16 kHz mono)")
        except Exception as e:  # noqa: BLE001
            errors.append(f"audio problem: {e}")
        outcome = "rejected"
        if not errors:
            existing = conn.execute("SELECT * FROM rounds WHERE round_id = ?", (r["round_id"],)).fetchone()
            if existing is None:
                with conn:
                    conn.execute(
                        "INSERT INTO rounds (round_id, source_id, title, audio_path, duration_sec, "
                        "side_a, side_b, imported_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                        (r["round_id"], r["source_id"], r["title"] or r["round_id"], r["audio_path"],
                         round(dur, 3), r["side_a"] or None, r["side_b"] or None, now, now))
                outcome = "imported"
            elif existing["audio_path"] == r["audio_path"]:
                outcome = "unchanged"
            else:
                errors.append("round_id already imported with a different audio_path")
        rows.append({"row": i, "round_id": r["round_id"], "outcome": outcome, "errors": errors})
    return {"ok": all(r["outcome"] != "rejected" for r in rows), "header_errors": [], "rows": rows}


def segment_rows(conn: sqlite3.Connection) -> list[dict]:
    q = ("SELECT s.*, r.source_id, r.status AS round_status, sp.label AS speaker_label, sp.side "
         "FROM segments s JOIN rounds r ON r.round_id = s.round_id "
         "LEFT JOIN round_speakers sp ON sp.round_id = s.round_id AND sp.speaker_id = s.speaker_id "
         "ORDER BY s.round_id, s.start_sec")
    return [{**{k: r[k] for k in r.keys()}, "segment_id": r["id"]} for r in conn.execute(q)]


def build_router(settings, get_conn, require_admin, require_annotator) -> APIRouter:
    router = APIRouter()
    admin = [Depends(require_admin)]

    def get_round(conn, round_id):
        r = conn.execute("SELECT * FROM rounds WHERE round_id = ?", (round_id,)).fetchone()
        if r is None:
            raise HTTPException(404, "unknown round")
        return r

    def require_editor(conn, round_id, annotator_id):
        """Editing auto-claims an open round; a round claimed by someone else is read-only."""
        require_annotator(conn, annotator_id)
        r = get_round(conn, round_id)
        if r["claimed_by"] and r["claimed_by"] != annotator_id:
            raise HTTPException(409, f"{r['claimed_by']} is marking this round")
        if r["status"] == "done":
            raise HTTPException(409, "round is marked done; reopen it to edit")
        if r["claimed_by"] is None:
            with conn:
                conn.execute("UPDATE rounds SET claimed_by = ?, status = 'in_progress', updated_at = ? "
                             "WHERE round_id = ?", (annotator_id, utcnow(), round_id))
        return r

    def touch(conn, round_id):
        conn.execute("UPDATE rounds SET updated_at = ? WHERE round_id = ?", (utcnow(), round_id))

    def round_detail(conn, round_id):
        r = get_round(conn, round_id)
        speakers = [dict(x) for x in conn.execute(
            "SELECT speaker_id, label, side FROM round_speakers WHERE round_id = ? "
            "ORDER BY rowid", (round_id,))]
        segs = [dict(x) for x in conn.execute(
            "SELECT id, kind, speaker_id, start_sec, end_sec, annotator_id FROM segments "
            "WHERE round_id = ? ORDER BY start_sec", (round_id,))]
        up = conn.execute("SELECT created_by FROM recordings WHERE debate_id = ?", (round_id,)).fetchone()
        vol = conn.execute("SELECT annotator_id FROM round_volunteers WHERE round_id = ?",
                           (round_id,)).fetchone()
        return {"round_id": r["round_id"], "title": r["title"], "duration_sec": r["duration_sec"],
                "side_a": r["side_a"], "side_b": r["side_b"], "status": r["status"],
                "claimed_by": r["claimed_by"], "uploaded_by": up[0] if up else None,
                "volunteer": vol[0] if vol else None, "speakers": speakers, "segments": segs,
                "audio_url": f"/api/rounds/{round_id}/audio"}

    def check_segment(conn, r, body: SegmentIn, exclude_id=None):
        if body.end_sec <= body.start_sec:
            raise HTTPException(422, "end must be after start")
        if body.end_sec > r["duration_sec"] + END_TOLERANCE:
            raise HTTPException(422, "end is past the end of the recording")
        if body.kind == "speaker":
            if not body.speaker_id or conn.execute(
                    "SELECT 1 FROM round_speakers WHERE round_id = ? AND speaker_id = ?",
                    (r["round_id"], body.speaker_id)).fetchone() is None:
                raise HTTPException(422, "pick one of this round's speakers")
        elif body.speaker_id:
            raise HTTPException(422, "only 'speaker' segments have a speaker")
        clash = conn.execute(
            "SELECT id, start_sec, end_sec FROM segments WHERE round_id = ? AND id IS NOT ? "
            "AND start_sec < ? AND end_sec > ? LIMIT 1",
            (r["round_id"], exclude_id, body.end_sec, body.start_sec)).fetchone()
        if clash:
            raise HTTPException(409, f"overlaps another section ({clash['start_sec']:.1f}s–"
                                     f"{clash['end_sec']:.1f}s)")

    def summaries(conn):
        rows = conn.execute(
            "SELECT r.round_id, r.title, r.duration_sec, r.status, r.claimed_by, "
            "COUNT(s.id) AS n_segments, COALESCE(SUM(s.end_sec - s.start_sec), 0) AS marked_sec "
            "FROM rounds r LEFT JOIN segments s ON s.round_id = r.round_id "
            "GROUP BY r.round_id ORDER BY r.round_id").fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ annotator
    @router.get("/api/rounds")
    def list_rounds(annotator_id: str, conn=Depends(get_conn)):
        require_annotator(conn, annotator_id)
        return summaries(conn)

    @router.get("/api/rounds/{round_id}")
    def get_round_detail(round_id: str, annotator_id: str, conn=Depends(get_conn)):
        require_annotator(conn, annotator_id)
        return round_detail(conn, round_id)

    @router.get("/api/rounds/{round_id}/audio")
    def round_audio(round_id: str, annotator_id: str, conn=Depends(get_conn)):
        require_annotator(conn, annotator_id)
        r = get_round(conn, round_id)
        try:
            path = resolve_audio(settings.data_dir, r["audio_path"])
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        if not path.is_file():
            raise HTTPException(404, "audio file missing on server")
        return FileResponse(path, media_type="audio/wav")  # supports Range -> seeking

    @router.put("/api/rounds/{round_id}/speakers")
    def set_speakers(round_id: str, body: SpeakersIn, conn=Depends(get_conn)):
        require_editor(conn, round_id, body.annotator_id)
        existing = {r[0] for r in conn.execute(
            "SELECT speaker_id FROM round_speakers WHERE round_id = ?", (round_id,))}
        keep = {s.speaker_id for s in body.speakers if s.speaker_id}
        if unknown := keep - existing:
            raise HTTPException(422, f"unknown speaker ids {sorted(unknown)}")
        removed = existing - keep
        used = [r[0] for r in conn.execute(
            f"SELECT DISTINCT speaker_id FROM segments WHERE round_id = ? AND speaker_id IN "
            f"({','.join('?' * len(removed))})", (round_id, *removed))] if removed else []
        if used:
            raise HTTPException(409, "remove that speaker's sections before deleting the speaker")
        n = max([int(m.group(1)) for s in existing if (m := re.search(r"-S(\d+)$", s))] or [0])
        with conn:
            conn.executemany("DELETE FROM round_speakers WHERE round_id = ? AND speaker_id = ?",
                             [(round_id, s) for s in removed])
            for s in body.speakers:
                if s.speaker_id:
                    conn.execute("UPDATE round_speakers SET label = ?, side = ? "
                                 "WHERE round_id = ? AND speaker_id = ?",
                                 (s.label, s.side, round_id, s.speaker_id))
                else:
                    n += 1
                    conn.execute("INSERT INTO round_speakers (round_id, speaker_id, label, side) "
                                 "VALUES (?, ?, ?, ?)", (round_id, f"{round_id}-S{n}", s.label, s.side))
            touch(conn, round_id)
        return round_detail(conn, round_id)

    @router.post("/api/rounds/{round_id}/segments", status_code=201)
    def add_segment(round_id: str, body: SegmentIn, conn=Depends(get_conn)):
        r = require_editor(conn, round_id, body.annotator_id)
        check_segment(conn, r, body)
        with conn:
            conn.execute("INSERT INTO segments (round_id, kind, speaker_id, start_sec, end_sec, "
                         "annotator_id, updated_at) VALUES (?,?,?,?,?,?,?)",
                         (round_id, body.kind, body.speaker_id, round(body.start_sec, 2),
                          round(body.end_sec, 2), body.annotator_id, utcnow()))
            touch(conn, round_id)
        return round_detail(conn, round_id)

    @router.put("/api/rounds/{round_id}/segments/{seg_id}")
    def edit_segment(round_id: str, seg_id: int, body: SegmentIn, conn=Depends(get_conn)):
        r = require_editor(conn, round_id, body.annotator_id)
        if conn.execute("SELECT 1 FROM segments WHERE id = ? AND round_id = ?",
                        (seg_id, round_id)).fetchone() is None:
            raise HTTPException(404, "unknown section")
        check_segment(conn, r, body, exclude_id=seg_id)
        with conn:
            conn.execute("UPDATE segments SET kind = ?, speaker_id = ?, start_sec = ?, end_sec = ?, "
                         "annotator_id = ?, updated_at = ? WHERE id = ?",
                         (body.kind, body.speaker_id, round(body.start_sec, 2), round(body.end_sec, 2),
                          body.annotator_id, utcnow(), seg_id))
            touch(conn, round_id)
        return round_detail(conn, round_id)

    @router.delete("/api/rounds/{round_id}/segments/{seg_id}")
    def delete_segment(round_id: str, seg_id: int, annotator_id: str, conn=Depends(get_conn)):
        require_editor(conn, round_id, annotator_id)
        with conn:
            cur = conn.execute("DELETE FROM segments WHERE id = ? AND round_id = ?", (seg_id, round_id))
            if cur.rowcount == 0:
                raise HTTPException(404, "unknown section")
            touch(conn, round_id)
        return round_detail(conn, round_id)

    @router.post("/api/rounds/{round_id}/done")
    def mark_done(round_id: str, body: AnnotatorIn, conn=Depends(get_conn)):
        require_editor(conn, round_id, body.annotator_id)
        if conn.execute("SELECT 1 FROM segments WHERE round_id = ? AND kind = 'speaker' LIMIT 1",
                        (round_id,)).fetchone() is None:
            raise HTTPException(422, "mark at least one speaker section first")
        with conn:
            conn.execute("UPDATE rounds SET status = 'done', updated_at = ? WHERE round_id = ?",
                         (utcnow(), round_id))
        from .recordings import make_clips  # local import: recordings imports this module's deps
        out = round_detail(conn, round_id)
        try:
            out["clips_made"] = make_clips(conn, settings.data_dir, round_id)
        except HTTPException as e:
            out["clips_made"], out["clips_error"] = None, e.detail
        except Exception as e:  # noqa: BLE001 - round stays done; user can retry from review page
            out["clips_made"], out["clips_error"] = None, f"couldn't cut clips: {e}"
        return out

    @router.post("/api/rounds/{round_id}/reopen")
    def reopen(round_id: str, body: AnnotatorIn, conn=Depends(get_conn)):
        require_annotator(conn, body.annotator_id)
        r = get_round(conn, round_id)
        if r["claimed_by"] != body.annotator_id:
            raise HTTPException(403, "only the person who marked it can reopen it")
        with conn:
            conn.execute("UPDATE rounds SET status = 'in_progress', updated_at = ? WHERE round_id = ?",
                         (utcnow(), round_id))
        return round_detail(conn, round_id)

    # ------------------------------------------------------------------ admin
    @router.get("/api/admin/rounds", dependencies=admin)
    def admin_rounds(conn=Depends(get_conn)):
        return summaries(conn)

    @router.post("/api/admin/import-rounds", dependencies=admin)
    async def import_rounds_ep(request: Request):
        text = (await request.body()).decode("utf-8-sig", errors="replace")
        if not text.strip():
            raise HTTPException(400, "send rounds.csv as the request body")
        conn = connect(settings.db_path)
        try:
            return import_rounds(conn, text, settings.data_dir)
        finally:
            conn.close()

    @router.post("/api/admin/rounds/{round_id}/release", dependencies=admin)
    def release(round_id: str, conn=Depends(get_conn)):
        get_round(conn, round_id)
        with conn:
            # Back to 'open' (even if done) so anyone can pick it up; segments are kept.
            conn.execute("UPDATE rounds SET claimed_by = NULL, status = 'open', updated_at = ? "
                         "WHERE round_id = ?",
                         (utcnow(), round_id))
        return {"ok": True}

    return router

"""Team results: grouped by debate and speaker, with the verdict, editable by anyone signed in.

Original ratings are never changed. Clip edits are appended to result_edits (the latest row is
in effect); debate/speaker edits are logged in edit_log with the old values.
Nothing here is used by the rating page, so raters don't see verdicts while rating.
"""
import json
import sqlite3
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, field_validator

from . import aggregate
from .config import EMOTIONS
from .db import DELETED_ROUNDS, utcnow
from .schemas import Emotion, sanitize

RESULT_HEADERS = (["debate_id", "debate", "side_a", "side_b", "winner", "result_type", "result_source",
                   "speaker_id", "speaker", "side", "speaker_result", "clip_id", "start_sec", "end_sec",
                   "final_emotion", "final_strength", "edited", "edited_by", "edit_note",
                   "rater_emotion", "rater_mean_strength"] + [f"p_{e}" for e in EMOTIONS]
                  + ["n_valid_raters", "n_uncertain", "n_unusable", "agreement_flag"])
TEXT_FIELDS = ("debate", "side_a", "side_b", "winner", "result_source", "speaker", "side", "edit_note")


class _Clean(BaseModel):
    annotator_id: str

    @field_validator("note", "side_a", "side_b", "result_source_url", "label", "side",
                     check_fields=False)
    @classmethod
    def _c(cls, v):
        return sanitize(v)


class ClipEdit(_Clean):
    removed: bool = False
    emotion: Optional[Emotion] = None          # None = use the raters' answer
    strength: Optional[int] = Field(default=None, ge=1, le=5)
    note: Optional[str] = None


class DebateEdit(_Clean):
    side_a: Optional[str] = Field(default=None, max_length=80)
    side_b: Optional[str] = Field(default=None, max_length=80)
    winner: Literal["", "a", "b", "tie"] = ""
    outcome_type: Literal["official_judge_decision", "official_ballot_score",
                          "post_debate_audience_vote", "post_debate_poll", "unknown"] = "unknown"
    result_source_url: Optional[str] = Field(default=None, max_length=500)


class SpeakerEdit(_Clean):
    label: str = Field(min_length=1, max_length=80)
    side: Optional[str] = Field(default=None, max_length=80)


def current_edits(conn: sqlite3.Connection) -> dict[str, dict]:
    return {r["clip_id"]: dict(r) for r in conn.execute(
        "SELECT e.*, a.display_name FROM result_edits e LEFT JOIN annotators a "
        "ON a.annotator_id = e.annotator_id "
        "WHERE e.id IN (SELECT MAX(id) FROM result_edits GROUP BY clip_id)")}


def effective_clips(conn: sqlite3.Connection) -> list[dict]:
    """Every kept clip: rater labels + the edit in effect + final values."""
    clips = {r["clip_id"]: r for r in conn.execute("SELECT * FROM clips WHERE qc_status = 'approved'")}
    edits, out = current_edits(conn), []
    for row, why in aggregate.label_rows(conn):
        c, e = clips[row["clip_id"]], edits.get(row["clip_id"], {})
        edited = bool(e.get("emotion") or e.get("strength"))
        out.append({
            **row, "review_reasons": why, "debate_id": c["debate_id"], "speaker_id": c["speaker_id"],
            "clip_side": c["side"], "speech_id": c["speech_id"], "start_sec": c["start_sec"],
            "end_sec": c["end_sec"], "removed": bool(e.get("removed")), "edited": edited,
            "edit_emotion": e.get("emotion"), "edit_strength": e.get("strength"),
            "edit_note": e.get("note"), "edited_by": e.get("annotator_id") if edited or e.get("removed") else None,
            "edited_by_name": e.get("display_name") if edited or e.get("removed") else None,
            "final_emotion": e.get("emotion") or row["consensus_emotion"],
            "final_strength": e.get("strength") or row["mean_strength"]})
    return out


def final_probs(c: dict) -> dict[str, float] | None:
    if c["edit_emotion"]:
        return {e: float(e == c["edit_emotion"]) for e in EMOTIONS}
    if c["n_valid_raters"]:
        return {e: c[f"p_{e}"] for e in EMOTIONS}
    return None


def _outcome(side, d) -> str:
    if d["winner"] == "tie":
        return "tie"
    if not d["winner"] or not side or side not in (d["side_a"], d["side_b"]):
        return ""
    return "won" if side == d["winner"] else "lost"


def grouped(conn: sqlite3.Connection) -> list[dict]:
    debates: dict[str, dict] = {}
    for r in conn.execute(
            "SELECT r.round_id, r.title, r.side_a, r.side_b, d.outcome_type, d.winner_side, "
            "d.result_source_url FROM rounds r LEFT JOIN debates d ON d.debate_id = r.round_id"):
        debates[r["round_id"]] = {
            "debate_id": r["round_id"], "title": r["title"], "side_a": r["side_a"], "side_b": r["side_b"],
            "winner": r["winner_side"] or "", "outcome_type": r["outcome_type"] or "unknown",
            "result_source_url": r["result_source_url"], "editable": True}
    names = {(r["round_id"], r["speaker_id"]): r for r in conn.execute("SELECT * FROM round_speakers")}
    out: dict[str, dict] = {}
    for c in effective_clips(conn):
        did = c["debate_id"]
        d = out.setdefault(did, {**debates.get(did, {
            "debate_id": did, "title": did, "side_a": None, "side_b": None, "winner": "",
            "outcome_type": "unknown", "result_source_url": None, "editable": False}), "speakers": {}})
        sp = names.get((did, c["speaker_id"]))
        s = d["speakers"].setdefault(c["speaker_id"], {
            "speaker_id": c["speaker_id"], "label": sp["label"] if sp else c["speaker_id"],
            "side": sp["side"] if sp else c["clip_side"], "editable": sp is not None, "clips": []})
        s["clips"].append(c)
    for d in out.values():
        for s in d["speakers"].values():
            s["result"] = _outcome(s["side"], d)
            s["clips"].sort(key=lambda c: c["start_sec"])
            kept = [c for c in s["clips"] if not c["removed"]]
            rated = [(c, p) for c in kept if (p := final_probs(c))]
            sec = sum(c["end_sec"] - c["start_sec"] for c, _ in rated)
            st = [c["final_strength"] for c in kept if c["final_strength"] is not None]
            # Average weighted by clip length (dataset spec section 6).
            s["summary"] = {
                "n_clips": len(kept), "n_rated": len(rated),
                "mix": {e: sum(p[e] * (c["end_sec"] - c["start_sec"]) for c, p in rated) / sec
                        for e in EMOTIONS} if sec else None,
                "mean_strength": sum(st) / len(st) if st else None}
        order = {d["side_a"]: 0, d["side_b"]: 1}
        d["speakers"] = sorted(d["speakers"].values(),
                               key=lambda s: (order.get(s["side"], 2), s["label"], s["speaker_id"]))
    return [out[k] for k in sorted(out)]


def csv_rows(conn) -> list[dict]:
    """One row per clip, ordered by debate, speaker, time. Removed clips are left out."""
    return [{**c, "debate": d["title"], "side_a": d["side_a"], "side_b": d["side_b"],
             "winner": d["winner"], "result_type": d["outcome_type"], "result_source": d["result_source_url"],
             "speaker": s["label"], "side": s["side"], "speaker_result": s["result"],
             "edited": "yes" if c["edited"] else "", "rater_emotion": c["consensus_emotion"],
             "rater_mean_strength": c["mean_strength"]}
            for d in grouped(conn) for s in d["speakers"] for c in s["clips"] if not c["removed"]]


def build_router(settings, get_conn, require_annotator) -> APIRouter:
    router = APIRouter()

    def log(conn, kind, target, old, who):
        conn.execute("INSERT INTO edit_log (kind, target, old_values, annotator_id, created_at) "
                     "VALUES (?,?,?,?,?)", (kind, target, json.dumps(old), who, utcnow()))

    @router.get("/api/results")
    def results(conn=Depends(get_conn)):
        return {"goal": settings.raters_per_clip, "debates": grouped(conn)}

    @router.get("/api/results.csv")
    def results_csv(conn=Depends(get_conn)):
        return PlainTextResponse(
            aggregate.to_csv(csv_rows(conn), RESULT_HEADERS, text_fields=TEXT_FIELDS),
            media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="results.csv"'})

    @router.put("/api/results/clips/{clip_id}")
    def edit_clip(clip_id: str, body: ClipEdit, conn=Depends(get_conn)):
        require_annotator(conn, body.annotator_id)
        if conn.execute("SELECT 1 FROM clips WHERE clip_id = ? AND qc_status = 'approved'",
                        (clip_id,)).fetchone() is None:
            raise HTTPException(404, "unknown clip")
        with conn:
            conn.execute("INSERT INTO result_edits (clip_id, removed, emotion, strength, note, "
                         "annotator_id, created_at) VALUES (?,?,?,?,?,?,?)",
                         (clip_id, int(body.removed), body.emotion, body.strength, body.note,
                          body.annotator_id, utcnow()))
        return {"ok": True}

    @router.put("/api/results/debates/{debate_id}")
    def edit_debate(debate_id: str, body: DebateEdit, conn=Depends(get_conn)):
        require_annotator(conn, body.annotator_id)
        r = conn.execute("SELECT * FROM rounds WHERE round_id = ? AND round_id NOT IN "
                         + DELETED_ROUNDS, (debate_id,)).fetchone()
        if r is None:
            raise HTTPException(404, "unknown debate")
        a, b = body.side_a, body.side_b
        if a and a == b:
            raise HTTPException(422, "the two sides need different names")
        if "tie" in (a, b):
            raise HTTPException(422, "a side can't be named 'tie'")
        winner = {"a": a, "b": b, "tie": "tie", "": None}[body.winner]
        if body.winner and not winner:
            raise HTTPException(422, "name that side first")
        if winner and body.outcome_type == "unknown":
            raise HTTPException(422, "pick how the result was decided")
        if body.result_source_url and not body.result_source_url.startswith(("http://", "https://")):
            raise HTTPException(422, "the source link must start with http:// or https://")
        with conn:
            d = conn.execute("SELECT * FROM debates WHERE debate_id = ?", (debate_id,)).fetchone()
            log(conn, "debate", debate_id, dict(d) if d else {"side_a": r["side_a"], "side_b": r["side_b"]},
                body.annotator_id)
            conn.execute("INSERT OR IGNORE INTO sources (source_id, title, license_permission, created_at) "
                         "VALUES (?, ?, 'granted', ?)", (r["source_id"], r["title"], utcnow()))
            conn.execute(
                "INSERT INTO debates (debate_id, source_id, side_a, side_b, outcome_type, winner_side, "
                "result_source_url, outcome_confidence) VALUES (?,?,?,?,?,?,?,?) "
                "ON CONFLICT(debate_id) DO UPDATE SET side_a=excluded.side_a, side_b=excluded.side_b, "
                "outcome_type=excluded.outcome_type, winner_side=excluded.winner_side, "
                "result_source_url=excluded.result_source_url, "
                "outcome_confidence=excluded.outcome_confidence",
                (debate_id, r["source_id"], a, b, body.outcome_type if winner else "unknown", winner,
                 body.result_source_url, "verified" if winner and body.result_source_url else "unknown"))
            conn.execute("UPDATE rounds SET side_a = ?, side_b = ?, updated_at = ? WHERE round_id = ?",
                         (a, b, utcnow(), debate_id))
            # Renamed sides carry over to speakers and clips. CASE: safe even if names are swapped.
            for table, key in (("round_speakers", "round_id"), ("clips", "debate_id")):
                conn.execute(f"UPDATE {table} SET side = CASE WHEN side = ? THEN ? WHEN side = ? THEN ? "
                             f"ELSE side END WHERE {key} = ?", (r["side_a"], a, r["side_b"], b, debate_id))
        return {"ok": True}

    @router.put("/api/results/debates/{debate_id}/speakers/{speaker_id}")
    def edit_speaker(debate_id: str, speaker_id: str, body: SpeakerEdit, conn=Depends(get_conn)):
        require_annotator(conn, body.annotator_id)
        s = conn.execute("SELECT * FROM round_speakers WHERE round_id = ? AND speaker_id = ? "
                         f"AND round_id NOT IN {DELETED_ROUNDS}",
                         (debate_id, speaker_id)).fetchone()
        if s is None:
            raise HTTPException(404, "unknown speaker")
        if not body.label:
            raise HTTPException(422, "enter a name")
        with conn:
            log(conn, "speaker", f"{debate_id}/{speaker_id}", dict(s), body.annotator_id)
            conn.execute("UPDATE round_speakers SET label = ?, side = ? WHERE round_id = ? AND speaker_id = ?",
                         (body.label, body.side, debate_id, speaker_id))
            conn.execute("UPDATE clips SET side = ? WHERE debate_id = ? AND speaker_id = ?",
                         (body.side, debate_id, speaker_id))
        return {"ok": True}

    return router

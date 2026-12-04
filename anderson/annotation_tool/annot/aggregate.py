"""Build annotations.csv / labels.csv / assignment_status.csv.

Emotion soft labels: each *valid* rater's choice becomes a 6-dim vector (primary only ->
1.0; primary + secondary -> 2/3 and 1/3, i.e. secondary gets half the primary's weight),
then vectors are averaged equally across valid raters. Strength is averaged separately.
Uncertain/unusable ratings are counted but excluded. Only each rater's latest version counts.
No valid raters -> probability and strength fields are blank, never zero.
"""
import csv
import io
import sqlite3

from .config import EMOTIONS, STRENGTH_SPREAD_REVIEW
from .db import annotation_id

ANNOTATION_HEADERS = ["annotation_id", "clip_id", "annotator_id", "primary_emotion",
                      "secondary_emotion", "strength", "status", "reason", "notes",
                      "submitted_at", "version"]
LABEL_HEADERS = (["clip_id", "n_assigned", "n_valid_raters", "n_uncertain", "n_unusable"]
                 + [f"p_{e}" for e in EMOTIONS]
                 + ["consensus_emotion", "mean_strength", "strength_n", "agreement_flag"])
ASSIGNMENT_HEADERS = ["clip_id", "annotator_id", "assignment_status"]


def emotion_vector(primary: str, secondary: str | None) -> dict[str, float]:
    vec = {e: 0.0 for e in EMOTIONS}
    if secondary and secondary != primary:
        vec[primary], vec[secondary] = 2 / 3, 1 / 3
    else:
        vec[primary] = 1.0
    return vec


def aggregate_clip(clip_id: str, n_assigned: int, anns: list[dict]) -> tuple[dict, list[str]]:
    """anns: latest annotation per rater for this clip. Returns (labels row, review reasons)."""
    valid = [a for a in anns if a["status"] == "valid"]
    row = {"clip_id": clip_id, "n_assigned": n_assigned, "n_valid_raters": len(valid),
           "n_uncertain": sum(a["status"] == "uncertain" for a in anns),
           "n_unusable": sum(a["status"] == "unusable" for a in anns)}
    reasons = []
    if valid:
        vecs = [emotion_vector(a["primary_emotion"], a["secondary_emotion"]) for a in valid]
        probs = {e: sum(v[e] for v in vecs) / len(vecs) for e in EMOTIONS}
        for e in EMOTIONS:
            row[f"p_{e}"] = probs[e]
        top = max(probs.values())
        winners = [e for e in EMOTIONS if abs(probs[e] - top) < 1e-9]
        row["consensus_emotion"] = winners[0] if len(winners) == 1 else ""
        if len(winners) > 1:
            reasons.append("tied consensus")
        strengths = [a["strength"] for a in valid]
        row["mean_strength"] = sum(strengths) / len(strengths)
        row["strength_n"] = len(strengths)
        if max(strengths) - min(strengths) >= STRENGTH_SPREAD_REVIEW:
            reasons.append(f"strength spread {max(strengths) - min(strengths)}")
        if len({a["primary_emotion"] for a in valid}) > 1:
            reasons.append("primary emotions disagree")
    else:
        for e in EMOTIONS:
            row[f"p_{e}"] = None
        row.update(consensus_emotion="", mean_strength=None, strength_n=0)
    if len(valid) < 2:
        reasons.append(f"only {len(valid)} valid rating(s)")
    row["agreement_flag"] = "review" if reasons else "ok"
    return row, reasons


def latest_annotations(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT a.* FROM annotations a JOIN ("
        "  SELECT clip_id, annotator_id, MAX(version) AS v FROM annotations "
        "  GROUP BY clip_id, annotator_id) m "
        "ON a.clip_id = m.clip_id AND a.annotator_id = m.annotator_id AND a.version = m.v "
        "WHERE a.clip_id NOT IN (SELECT clip_id FROM clips WHERE qc_status LIKE 'deleted:%') "
        "ORDER BY a.clip_id, a.annotator_id").fetchall()


def annotation_row(r) -> dict:
    d = {k: r[k] for k in ANNOTATION_HEADERS if k != "annotation_id"}
    d["annotation_id"] = annotation_id(r["id"])
    return d


def annotation_rows(conn: sqlite3.Connection, latest_only: bool = False) -> list[dict]:
    rows = latest_annotations(conn) if latest_only else conn.execute(
        "SELECT * FROM annotations WHERE clip_id NOT IN (SELECT clip_id FROM clips WHERE "
        "qc_status LIKE 'deleted:%') ORDER BY clip_id, annotator_id, version").fetchall()
    return [annotation_row(r) for r in rows]


def label_rows(conn: sqlite3.Connection) -> list[tuple[dict, list[str]]]:
    n_assigned = {r[0]: r[1] for r in conn.execute(
        "SELECT clip_id, COUNT(*) FROM assignments GROUP BY clip_id")}
    by_clip: dict[str, list[dict]] = {}
    for r in latest_annotations(conn):
        by_clip.setdefault(r["clip_id"], []).append(dict(r))
    out = []
    for (cid,) in conn.execute("SELECT clip_id FROM clips WHERE qc_status = 'approved' "
                               "ORDER BY clip_id"):
        out.append(aggregate_clip(cid, n_assigned.get(cid, 0), by_clip.get(cid, [])))
    return out


def assignment_rows(conn: sqlite3.Connection) -> list[dict]:
    return [{"clip_id": r[0], "annotator_id": r[1], "assignment_status": r[2]}
            for r in conn.execute("SELECT clip_id, annotator_id, status FROM live_assignments "
                                  "ORDER BY clip_id, annotator_id")]


# ----------------------------------------------------------------------------- CSV
def fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        v = round(v, 4)
        return str(int(v)) if v == int(v) else repr(v)
    return str(v)


def _safe_text(s: str) -> str:
    # Spreadsheet formula injection guard for free-text fields.
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s


def to_csv(rows: list[dict], headers: list[str], text_fields=("reason", "notes")) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(headers)
    for r in rows:
        w.writerow([_safe_text(fmt(r.get(h))) if h in text_fields else fmt(r.get(h))
                    for h in headers])
    return buf.getvalue()

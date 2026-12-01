"""Balanced assignment of clips to annotators and per-annotator queues.

Each clip gets `raters_per_clip` distinct annotators, picking the least-loaded ones.
Each annotator's queue is shuffled (seeded) so nobody hears clips in source order,
which would leak speech/debate context and invite order effects.
"""
import random
import sqlite3

from .db import utcnow


class AssignmentError(ValueError):
    pass


def _loads(conn) -> dict[str, int]:
    rows = conn.execute(
        "SELECT a.annotator_id, COUNT(s.clip_id) AS n FROM annotators a "
        "LEFT JOIN assignments s ON s.annotator_id = a.annotator_id "
        "WHERE a.active = 1 GROUP BY a.annotator_id").fetchall()
    return {r["annotator_id"]: r["n"] for r in rows}


def _next_pos(conn, annotator_id) -> int:
    row = conn.execute("SELECT COALESCE(MAX(queue_pos), -1) + 1 FROM assignments "
                       "WHERE annotator_id = ?", (annotator_id,)).fetchone()
    return row[0]


def _insert(conn, new: dict[str, list[str]], rng: random.Random) -> None:
    now = utcnow()
    for ann in sorted(new):
        clips = new[ann]
        rng.shuffle(clips)
        start = _next_pos(conn, ann)
        conn.executemany(
            "INSERT INTO assignments (clip_id, annotator_id, queue_pos, status, assigned_at) "
            "VALUES (?, ?, ?, 'pending', ?)",
            [(c, ann, start + i, now) for i, c in enumerate(clips)])


def assign_all(conn: sqlite3.Connection, raters_per_clip: int = 2, seed: int = 0) -> dict:
    """Top up every clip to `raters_per_clip` assignments. Idempotent."""
    loads = _loads(conn)
    if len(loads) < raters_per_clip:
        raise AssignmentError(
            f"need at least {raters_per_clip} active annotators, have {len(loads)}")
    rng = random.Random(seed)
    marker = {r[0]: r[1] for r in conn.execute(
        "SELECT c.clip_id, r.claimed_by FROM clips c JOIN rounds r ON r.round_id = c.debate_id "
        "WHERE c.qc_status = 'approved'")}
    clip_ids = [r[0] for r in conn.execute(
        "SELECT clip_id FROM clips WHERE qc_status = 'approved' ORDER BY clip_id")]
    rng.shuffle(clip_ids)
    existing: dict[str, set] = {}
    for r in conn.execute("SELECT clip_id, annotator_id FROM assignments"):
        existing.setdefault(r[0], set()).add(r[1])

    new: dict[str, list[str]] = {}
    tiebreak = {a: rng.random() for a in loads}
    for cid in clip_ids:
        have = existing.get(cid, set())
        need = raters_per_clip - len(have)
        if need <= 0:
            continue
        # The person who marked a round heard its context: use them only if nobody else is free.
        candidates = sorted((a for a in loads if a not in have),
                            key=lambda a: (a == marker.get(cid), loads[a], tiebreak[a]))
        for a in candidates[:need]:
            new.setdefault(a, []).append(cid)
            loads[a] += 1
    with conn:
        _insert(conn, new, rng)
    return {"new_assignments": sum(len(v) for v in new.values()),
            "per_annotator_load": loads}


def add_rater(conn: sqlite3.Connection, clip_id: str, seed: int = 0) -> str:
    """Assign one more (least-loaded) annotator to a clip, e.g. for a disagreement."""
    if conn.execute("SELECT 1 FROM clips WHERE clip_id = ?", (clip_id,)).fetchone() is None:
        raise AssignmentError(f"unknown clip {clip_id}")
    have = {r[0] for r in conn.execute(
        "SELECT annotator_id FROM assignments WHERE clip_id = ?", (clip_id,))}
    loads = _loads(conn)
    rng = random.Random(f"{seed}:{clip_id}")
    candidates = sorted((a for a in loads if a not in have), key=lambda a: (loads[a], rng.random()))
    if not candidates:
        raise AssignmentError("every active annotator is already assigned to this clip")
    pick = candidates[0]
    with conn:
        conn.execute(
            "INSERT INTO assignments (clip_id, annotator_id, queue_pos, status, assigned_at) "
            "VALUES (?, ?, ?, 'pending', ?)", (clip_id, pick, _next_pos(conn, pick), utcnow()))
    return pick


def next_assignment(conn: sqlite3.Connection, annotator_id: str):
    """Next pending clip in queue order; once none are pending, revisit skipped ones."""
    for status in ("pending", "skipped"):
        row = conn.execute(
            "SELECT clip_id FROM assignments WHERE annotator_id = ? AND status = ? "
            "ORDER BY queue_pos LIMIT 1", (annotator_id, status)).fetchone()
        if row:
            return row["clip_id"]
    return None

"""Rating queues. Every kept clip is open to every active person.

raters_per_clip is a soft goal, not a cap: queues serve clips below the goal first (fewest
answers first), then the rest as extras. Each person's order is shuffled (seeded) so nobody
hears clips in source order.
"""
import random
import sqlite3

from .db import utcnow

REMOVED = ("(SELECT e.clip_id FROM result_edits e WHERE e.removed = 1 AND e.id IN "
           "(SELECT MAX(id) FROM result_edits GROUP BY clip_id))")


def assign_all(conn: sqlite3.Connection, raters_per_clip: int | None = None, seed: int = 0,
               only: str | None = None) -> dict:
    """Put every kept clip in every active person's queue (or just `only`'s). Idempotent."""
    people = [r[0] for r in conn.execute(
        "SELECT annotator_id FROM annotators WHERE active = 1 AND (? IS NULL OR annotator_id = ?) "
        "ORDER BY annotator_id", (only, only))]
    total = 0
    for a in people:
        sql = ("SELECT clip_id FROM clips WHERE qc_status = 'approved' AND clip_id NOT IN "
               "(SELECT clip_id FROM assignments WHERE annotator_id = ?) ORDER BY clip_id")
        if conn.execute(sql + " LIMIT 1", (a,)).fetchone() is None:
            continue
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            new = [r[0] for r in conn.execute(sql, (a,))]
            random.Random(f"{seed}:{a}:{len(new)}").shuffle(new)
            start = conn.execute("SELECT COALESCE(MAX(queue_pos), -1) + 1 FROM assignments "
                                 "WHERE annotator_id = ?", (a,)).fetchone()[0]
            conn.executemany(
                "INSERT INTO assignments (clip_id, annotator_id, queue_pos, status, assigned_at) "
                "VALUES (?, ?, ?, 'pending', ?)",
                [(c, a, start + i, utcnow()) for i, c in enumerate(new)])
            total += len(new)
    return {"new_assignments": total, "people": len(people)}


def open_clips(conn: sqlite3.Connection, annotator_id: str) -> list[sqlite3.Row]:
    """This person's unrated clips with how many people have answered each, in serving order key."""
    return conn.execute(
        "SELECT a.clip_id, a.status, a.queue_pos, (SELECT COUNT(*) FROM assignments b WHERE "
        "b.clip_id = a.clip_id AND b.status = 'complete') AS answers FROM assignments a "
        "JOIN clips c ON c.clip_id = a.clip_id AND c.qc_status = 'approved' "
        f"WHERE a.annotator_id = ? AND a.status != 'complete' AND a.clip_id NOT IN {REMOVED}",
        (annotator_id,)).fetchall()


def next_assignment(conn: sqlite3.Connection, annotator_id: str, goal: int = 2) -> str | None:
    """Below-goal clips first; within each group unskipped, then fewest answers, then queue order."""
    rows = open_clips(conn, annotator_id)
    if not rows:
        return None
    return min(rows, key=lambda r: (r["answers"] >= goal, r["status"] == "skipped",
                                    r["answers"], r["queue_pos"]))["clip_id"]

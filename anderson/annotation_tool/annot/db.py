"""SQLite schema. annotations rows are immutable: revisions insert a new version."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS clips (
    clip_id      TEXT PRIMARY KEY,
    debate_id    TEXT NOT NULL,
    source_id    TEXT NOT NULL,
    speech_id    TEXT NOT NULL,
    speaker_id   TEXT NOT NULL,
    side         TEXT,
    start_sec    REAL NOT NULL,
    end_sec      REAL NOT NULL,
    audio_path   TEXT NOT NULL,
    transcript   TEXT,
    qc_status    TEXT NOT NULL,
    duration_sec REAL,
    sample_rate  INTEGER,
    channels     INTEGER,
    imported_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS annotators (
    annotator_id TEXT PRIMARY KEY,
    active       INTEGER NOT NULL DEFAULT 1,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assignments (
    clip_id      TEXT NOT NULL REFERENCES clips(clip_id),
    annotator_id TEXT NOT NULL REFERENCES annotators(annotator_id),
    queue_pos    INTEGER NOT NULL,
    status       TEXT NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'skipped', 'complete')),
    assigned_at  TEXT NOT NULL,
    PRIMARY KEY (clip_id, annotator_id)
);

CREATE TABLE IF NOT EXISTS annotations (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    clip_id           TEXT NOT NULL REFERENCES clips(clip_id),
    annotator_id      TEXT NOT NULL REFERENCES annotators(annotator_id),
    primary_emotion   TEXT,
    secondary_emotion TEXT,
    strength          INTEGER CHECK (strength IS NULL OR strength BETWEEN 1 AND 5),
    status            TEXT NOT NULL CHECK (status IN ('valid', 'uncertain', 'unusable')),
    reason            TEXT,
    notes             TEXT,
    submitted_at      TEXT NOT NULL,
    version           INTEGER NOT NULL,
    UNIQUE (clip_id, annotator_id, version)
);

CREATE TRIGGER IF NOT EXISTS annotations_no_update BEFORE UPDATE ON annotations
BEGIN SELECT RAISE(ABORT, 'annotations are immutable; insert a new version'); END;
CREATE TRIGGER IF NOT EXISTS annotations_no_delete BEFORE DELETE ON annotations
BEGIN SELECT RAISE(ABORT, 'annotations are immutable'); END;

CREATE TABLE IF NOT EXISTS review_flags (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    clip_id    TEXT NOT NULL REFERENCES clips(clip_id),
    note       TEXT,
    created_at TEXT NOT NULL
);

-- Speaker-turn marking on full rounds (upstream of clips). No outcome data lives here.
CREATE TABLE IF NOT EXISTS rounds (
    round_id     TEXT PRIMARY KEY,           -- = debate_id
    source_id    TEXT NOT NULL,
    title        TEXT,
    audio_path   TEXT NOT NULL,              -- full-round 16 kHz mono WAV, source timeline
    duration_sec REAL NOT NULL,
    side_a       TEXT,
    side_b       TEXT,
    status       TEXT NOT NULL DEFAULT 'open'
                 CHECK (status IN ('open', 'in_progress', 'done')),
    claimed_by   TEXT REFERENCES annotators(annotator_id),
    imported_at  TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS round_speakers (
    round_id   TEXT NOT NULL REFERENCES rounds(round_id),
    speaker_id TEXT NOT NULL,
    label      TEXT NOT NULL,
    side       TEXT,
    PRIMARY KEY (round_id, speaker_id)
);

CREATE TABLE IF NOT EXISTS segments (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    round_id     TEXT NOT NULL REFERENCES rounds(round_id),
    kind         TEXT NOT NULL CHECK (kind IN ('speaker', 'crosstalk', 'other')),
    speaker_id   TEXT,
    start_sec    REAL NOT NULL,
    end_sec      REAL NOT NULL,
    annotator_id TEXT NOT NULL REFERENCES annotators(annotator_id),
    updated_at   TEXT NOT NULL,
    CHECK (start_sec >= 0 AND start_sec < end_sec),
    CHECK ((kind = 'speaker') = (speaker_id IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash   TEXT PRIMARY KEY,
    annotator_id TEXT NOT NULL REFERENCES annotators(annotator_id),
    created_at   TEXT NOT NULL,
    expires_at   TEXT NOT NULL
);

-- Spec sources.csv / debates.csv, filled by the "Add a recording" form.
CREATE TABLE IF NOT EXISTS sources (
    source_id          TEXT PRIMARY KEY,
    source_url         TEXT,
    title              TEXT NOT NULL,
    debate_type        TEXT,
    recording_date     TEXT,
    license_permission TEXT NOT NULL,
    access_notes       TEXT,
    tournament         TEXT,
    round_name         TEXT,
    submitted_by       TEXT,
    created_at         TEXT NOT NULL
);

-- Outcomes live only here; no annotator-facing endpoint reads this table.
CREATE TABLE IF NOT EXISTS debates (
    debate_id          TEXT PRIMARY KEY,
    source_id          TEXT NOT NULL REFERENCES sources(source_id),
    side_a             TEXT,
    side_b             TEXT,
    outcome_type       TEXT NOT NULL DEFAULT 'unknown',
    winner_side        TEXT,
    result_value       TEXT,
    result_source_url  TEXT,
    outcome_confidence TEXT NOT NULL DEFAULT 'unknown'
);

-- Team edits to results. Append-only: the latest row per clip is in effect.
CREATE TABLE IF NOT EXISTS result_edits (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    clip_id      TEXT NOT NULL REFERENCES clips(clip_id),
    removed      INTEGER NOT NULL DEFAULT 0,
    emotion      TEXT,
    strength     INTEGER CHECK (strength IS NULL OR strength BETWEEN 1 AND 5),
    note         TEXT,
    annotator_id TEXT NOT NULL REFERENCES annotators(annotator_id),
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_result_edits ON result_edits(clip_id, id);

-- Old values of edited debates/speakers.
CREATE TABLE IF NOT EXISTS edit_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kind         TEXT NOT NULL,
    target       TEXT NOT NULL,
    old_values   TEXT NOT NULL,
    annotator_id TEXT NOT NULL,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recordings (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id   TEXT NOT NULL REFERENCES sources(source_id),
    debate_id   TEXT NOT NULL REFERENCES debates(debate_id),
    method      TEXT NOT NULL CHECK (method IN ('url', 'upload')),
    status      TEXT NOT NULL CHECK (status IN ('needs_permission', 'queued', 'downloading',
                                                'converting', 'ready', 'failed')),
    error       TEXT,
    created_by  TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- Queue rows for kept clips only (leaves out clips of deleted recordings).
CREATE VIEW IF NOT EXISTS live_assignments AS
    SELECT a.* FROM assignments a JOIN clips c ON c.clip_id = a.clip_id AND c.qc_status = 'approved';

CREATE INDEX IF NOT EXISTS idx_seg_round ON segments(round_id, start_sec);
CREATE INDEX IF NOT EXISTS idx_assign_queue ON assignments(annotator_id, status, queue_pos);
CREATE INDEX IF NOT EXISTS idx_ann_clip ON annotations(clip_id, annotator_id, version);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def annotation_id(row_id: int) -> str:
    return f"AN{row_id:05d}"


def parse_annotation_id(s: str) -> int | None:
    if s.startswith("AN") and s[2:].isdigit():
        return int(s[2:])
    return None


def connect(path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


# Deleted recordings are hidden, not erased. Their clips get this qc_status prefix, so every
# "approved" filter skips them; restoring strips it.
DELETED = "deleted:"
DELETED_ROUNDS = "(SELECT debate_id FROM recordings WHERE deleted_at IS NOT NULL)"

# Columns added after the first release; ALTERed into older databases.
MIGRATIONS = [
    ("annotators", "display_name", "TEXT"),
    ("annotators", "role", "TEXT NOT NULL DEFAULT 'rater'"),
    ("annotators", "code_hash", "TEXT"),
    ("clips", "qc_reason", "TEXT"),
    ("recordings", "deleted_at", "TEXT"),
    ("recordings", "deleted_by", "TEXT"),
]


def init_db(path: Path | str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        for table, col, decl in MIGRATIONS:
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            if col not in cols:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_code ON annotators(code_hash) "
                     "WHERE code_hash IS NOT NULL")
        conn.commit()
    finally:
        conn.close()

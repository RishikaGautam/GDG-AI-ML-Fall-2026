"""Validate and import clips.csv (produced by the segmentation workstream).

Good rows are imported; bad rows are rejected with a per-row report. Re-importing the
same manifest is idempotent. A clip_id that already exists with different metadata is
rejected, because IDs must stay stable.
"""
import csv
import io
import re
import sqlite3
import wave
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .db import utcnow

COLUMNS = ["clip_id", "debate_id", "source_id", "speech_id", "speaker_id", "side",
           "start_sec", "end_sec", "audio_path", "transcript", "qc_status"]
REQUIRED_NONEMPTY = ["clip_id", "debate_id", "source_id", "speech_id", "speaker_id",
                     "start_sec", "end_sec", "audio_path", "qc_status"]
SAFE_ID = re.compile(r"[A-Za-z0-9_.-]{1,128}")  # clip_id goes into URLs
TARGET_SR = 16000
MIN_DURATION = 0.5          # shorter than this cannot be judged reliably -> reject
SOFT_DURATION = (2.0, 8.0)  # outside this -> warning (target is 3-5 s)
DURATION_TOLERANCE = 0.25   # |file duration - (end-start)| above this -> warning


@dataclass
class RowResult:
    row: int                 # 1-based data row number (header = row 0)
    clip_id: str | None
    outcome: str             # imported | unchanged | rejected
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class ImportReport:
    ok: bool
    dry_run: bool
    header_errors: list[str]
    counts: dict
    rows: list[RowResult]

    def to_dict(self):
        return asdict(self)


def probe_wav(path: Path) -> tuple[float, int, int]:
    """Return (duration_sec, sample_rate, channels); raise if it doesn't decode."""
    try:
        import soundfile as sf  # handles float WAV too, if installed
        info = sf.info(str(path))
        if info.frames <= 0:
            raise ValueError("no audio frames")
        return info.frames / info.samplerate, info.samplerate, info.channels
    except ImportError:
        pass
    with wave.open(str(path), "rb") as w:
        frames, sr, ch = w.getnframes(), w.getframerate(), w.getnchannels()
    if frames <= 0:
        raise ValueError("no audio frames")
    return frames / sr, sr, ch


def resolve_audio(data_dir: Path, audio_path: str) -> Path:
    """Resolve audio_path under data_dir; refuse absolute paths and '..' escapes."""
    p = Path(audio_path)
    if p.is_absolute():
        raise ValueError("audio_path must be relative to the dataset directory")
    full = (data_dir / p).resolve()
    if not full.is_relative_to(data_dir.resolve()):
        raise ValueError("audio_path escapes the dataset directory")
    return full


def _clean(row: dict) -> dict:
    return {c: (row.get(c) or "").strip() for c in COLUMNS}


def _validate_row(r: dict, data_dir: Path) -> tuple[dict | None, list[str], list[str]]:
    errors, warnings = [], []
    for c in REQUIRED_NONEMPTY:
        if not r[c]:
            errors.append(f"{c} is empty")
    if r["clip_id"] and not SAFE_ID.fullmatch(r["clip_id"]):
        errors.append("clip_id may only contain letters, digits, '_', '-' and '.'")
    if r["qc_status"] and r["qc_status"] != "approved":
        errors.append(f"qc_status is '{r['qc_status']}', only 'approved' clips are imported")

    start = end = None
    try:
        start, end = float(r["start_sec"]), float(r["end_sec"])
        if start < 0:
            errors.append("start_sec is negative")
        if not start < end:
            errors.append("start_sec must be < end_sec")
    except ValueError:
        errors.append("start_sec/end_sec must be numbers")

    probe = None
    if r["audio_path"]:
        try:
            full = resolve_audio(data_dir, r["audio_path"])
            if not full.is_file():
                errors.append(f"audio file not found: {r['audio_path']}")
            else:
                probe = probe_wav(full)
        except Exception as e:  # noqa: BLE001 - any decode failure is a row error
            errors.append(f"audio does not decode: {e}")

    if probe:
        dur, sr, ch = probe
        if dur < MIN_DURATION:
            errors.append(f"audio is {dur:.2f}s, too short to judge (< {MIN_DURATION}s)")
        elif not SOFT_DURATION[0] <= dur <= SOFT_DURATION[1]:
            warnings.append(f"audio is {dur:.2f}s (target 3-5s)")
        if sr != TARGET_SR:
            warnings.append(f"sample rate {sr} Hz, expected {TARGET_SR}")
        if ch != 1:
            warnings.append(f"{ch} channels, expected mono")
        if start is not None and end is not None and abs(dur - (end - start)) > DURATION_TOLERANCE:
            warnings.append(f"file is {dur:.2f}s but end-start is {end - start:.2f}s")

    if errors:
        return None, errors, warnings
    dur, sr, ch = probe
    rec = {**r, "start_sec": start, "end_sec": end, "side": r["side"] or None,
           "transcript": r["transcript"] or None,
           "duration_sec": round(dur, 4), "sample_rate": sr, "channels": ch}
    return rec, errors, warnings


_META = ["debate_id", "source_id", "speech_id", "speaker_id", "side",
         "start_sec", "end_sec", "audio_path", "transcript", "qc_status"]


def import_manifest(conn: sqlite3.Connection, csv_text: str, data_dir: Path,
                    dry_run: bool = False) -> ImportReport:
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("﻿")))
    header = [h.strip() for h in (reader.fieldnames or [])]
    missing = [c for c in COLUMNS if c not in header]
    if missing:
        return ImportReport(False, dry_run, [f"missing columns: {', '.join(missing)}"],
                            {"imported": 0, "unchanged": 0, "rejected": 0}, [])
    reader.fieldnames = header

    raw = [_clean(row) for row in reader]
    id_counts: dict[str, int] = {}
    for r in raw:
        id_counts[r["clip_id"]] = id_counts.get(r["clip_id"], 0) + 1

    results, to_insert = [], []
    for i, r in enumerate(raw, start=1):
        cid = r["clip_id"] or None
        rec, errors, warnings = _validate_row(r, data_dir)
        if cid and id_counts[cid] > 1:
            errors.append(f"clip_id {cid} appears {id_counts[cid]} times in the manifest")
            rec = None
        outcome = "rejected"
        if rec is not None:
            existing = conn.execute("SELECT * FROM clips WHERE clip_id = ?", (cid,)).fetchone()
            if existing is None:
                outcome = "imported"
                to_insert.append(rec)
            elif all(existing[k] == rec[k] for k in _META):
                outcome = "unchanged"
            else:
                diff = [k for k in _META if existing[k] != rec[k]]
                errors.append(f"clip_id already imported with different {', '.join(diff)}; "
                              "IDs must be stable")
        results.append(RowResult(i, cid, outcome, errors, warnings))

    if not dry_run and to_insert:
        now = utcnow()
        with conn:
            conn.executemany(
                f"INSERT INTO clips ({', '.join(COLUMNS)}, duration_sec, sample_rate, channels, "
                f"imported_at) VALUES ({', '.join('?' * (len(COLUMNS) + 4))})",
                [tuple(rec[c] for c in COLUMNS)
                 + (rec["duration_sec"], rec["sample_rate"], rec["channels"], now)
                 for rec in to_insert])

    counts = {k: sum(r.outcome == k for r in results) for k in ("imported", "unchanged", "rejected")}
    return ImportReport(counts["rejected"] == 0, dry_run, [], counts, results)

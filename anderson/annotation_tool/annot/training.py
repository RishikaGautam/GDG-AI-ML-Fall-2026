"""Zip of rated clips + a table in tyler/'s format (path, actor, intended, p_*). No winners."""
import os
import tempfile
import zipfile
from pathlib import Path

from . import aggregate, results
from .config import EMOTIONS
from .importer import resolve_audio

TABLE_HEADERS = (["clip", "path", "actor", "debate_id", "speech_id", "start_sec", "end_sec", "intended"]
                 + [f"p_{e}" for e in EMOTIONS]
                 + ["mean_strength", "n_valid_raters", "agreement_flag", "edited"])

README = """DebateLens training data
========================
debate_table.csv  one row per rated clip, in the format Tyler's data.py reads
labels.csv        raters' combined answers for every kept clip, before any team edits
clips/            the audio: 16 kHz mono WAV

{n} clips with an emotion are included. {missing} rated clip(s) were left out because their audio was missing.

How to use
- Run your script from inside this folder, because paths in the table start with clips/.
- p_ANG ... p_SAD are the share of raters' answers for each emotion. They add up to 1.
- Team edits from the Results page are applied: removed clips are left out, and edited=yes means
  the team picked the emotion by hand, so its p_ value is 1.
- "intended" holds the final emotion (blank on a tie). Here it is NOT an actor's intent.
- "actor" is the speaker, and is numbered per recording. If one debater is in two recordings,
  give both the same actor name before splitting into train and test.
- n_valid_raters = 1 means only one person has rated the clip so far. For final results, use
  rows with 2 or more.

Please don't share the audio outside the team.
"""


def build_zip(conn, data_dir: Path) -> tuple[str, int]:
    """Write the zip to a temp file (not memory: small droplet). Caller deletes it."""
    labels = [row for row, _ in aggregate.label_rows(conn)]
    clips = {r["clip_id"]: r for r in conn.execute("SELECT * FROM clips")}
    fd, name = tempfile.mkstemp(suffix=".zip", prefix="training-")
    os.close(fd)
    try:
        table, missing = [], 0
        with zipfile.ZipFile(name, "w", zipfile.ZIP_STORED) as z:
            for row in results.effective_clips(conn):
                probs = results.final_probs(row)
                if row["removed"] or probs is None:
                    continue
                c = clips[row["clip_id"]]
                try:
                    src = resolve_audio(data_dir, c["audio_path"])
                except ValueError:
                    src = None
                if src is None or not src.is_file():
                    missing += 1
                    continue
                path = f"clips/{row['clip_id']}.wav"
                z.write(src, path)
                table.append({**row, **{f"p_{e}": v for e, v in probs.items()}, "clip": row["clip_id"], "path": path, "actor": c["speaker_id"],
                              "debate_id": c["debate_id"], "speech_id": c["speech_id"],
                              "start_sec": c["start_sec"], "end_sec": c["end_sec"],
                              "intended": row["final_emotion"], "mean_strength": row["final_strength"],
                              "edited": "yes" if row["edited"] else ""})
            z.writestr("debate_table.csv", aggregate.to_csv(table, TABLE_HEADERS))
            z.writestr("labels.csv", aggregate.to_csv(labels, aggregate.LABEL_HEADERS))
            z.writestr("README.txt", README.format(n=len(table), missing=missing))
        return name, len(table)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise

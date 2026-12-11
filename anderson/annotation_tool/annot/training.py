"""Zip of every kept clip + a table of the rated ones in tyler/'s format (path, actor, intended, p_*). No winners."""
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

ALL_HEADERS = ["clip", "path", "rated", "actor", "debate_id", "speech_id", "start_sec", "end_sec",
               "duration_sec", "intended"]

README = """DebateLens training data
========================
debate_table.csv  one row per rated clip, in the format Tyler's data.py reads
all_clips.csv     one row per clip in clips/, rated or not (rated=yes if it has an emotion)
labels.csv        raters' combined answers for every kept clip, before any team edits
clips/            the audio for every kept clip: 16 kHz mono WAV

{total} clips are included; {n} of them are rated and in debate_table.csv.
{missing} clip(s) were left out because their audio was missing.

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
    """Returns (path, number of clips). Write the zip to a temp file (not memory: small droplet). Caller deletes it."""
    labels = [row for row, _ in aggregate.label_rows(conn)]
    clips = {r["clip_id"]: r for r in conn.execute("SELECT * FROM clips")}
    fd, name = tempfile.mkstemp(suffix=".zip", prefix="training-")
    os.close(fd)
    try:
        table, every, missing = [], [], 0
        with zipfile.ZipFile(name, "w", zipfile.ZIP_STORED) as z:
            for row in results.effective_clips(conn):
                if row["removed"]:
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
                probs = results.final_probs(row)
                every.append({"clip": row["clip_id"], "path": path, "rated": "yes" if probs else "",
                              "actor": c["speaker_id"], "debate_id": c["debate_id"],
                              "speech_id": c["speech_id"], "start_sec": c["start_sec"],
                              "end_sec": c["end_sec"], "duration_sec": c["duration_sec"],
                              "intended": row["final_emotion"] if probs else ""})
                if probs is None:
                    continue
                table.append({**row, **{f"p_{e}": v for e, v in probs.items()}, "clip": row["clip_id"], "path": path, "actor": c["speaker_id"],
                              "debate_id": c["debate_id"], "speech_id": c["speech_id"],
                              "start_sec": c["start_sec"], "end_sec": c["end_sec"],
                              "intended": row["final_emotion"], "mean_strength": row["final_strength"],
                              "edited": "yes" if row["edited"] else ""})
            z.writestr("all_clips.csv", aggregate.to_csv(every, ALL_HEADERS))
            z.writestr("debate_table.csv", aggregate.to_csv(table, TABLE_HEADERS))
            z.writestr("labels.csv", aggregate.to_csv(labels, aggregate.LABEL_HEADERS))
            z.writestr("README.txt", README.format(n=len(table), total=len(every), missing=missing))
        return name, len(every)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise

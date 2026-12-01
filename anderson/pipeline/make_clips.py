"""Offline/bulk version of the website's automatic clip cutting.

The website already cuts clips when someone presses "I'm done" on a round, so you only need
this for bulk re-cuts or for rounds marked outside the site:

    python make_clips.py --segments speaker_segments.csv --data_dir ../annotation_tool/data \
        [--per_speaker_sec 120] [--include_unfinished]

It uses the same cutting code as the server (annotation_tool/annot/clipper.py), so clip IDs
match. Writes clips/ and clips.csv (qc_status approved by default, for CSV import).
"""
import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "annotation_tool"))
from annot import clipper  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--segments", required=True)
    ap.add_argument("--data_dir", required=True)
    ap.add_argument("--rounds", help="rounds.csv (default <data_dir>/rounds.csv)")
    ap.add_argument("--min_sec", type=float, default=3.0)
    ap.add_argument("--max_sec", type=float, default=5.0)
    ap.add_argument("--target_sec", type=float, default=4.0)
    ap.add_argument("--per_speaker_sec", type=float, default=None)
    ap.add_argument("--min_voiced", type=float, default=0.5)
    ap.add_argument("--include_unfinished", action="store_true")
    ap.add_argument("--qc_status", default="approved")
    args = ap.parse_args()

    data = Path(args.data_dir)
    rounds = {r["round_id"]: r for r in csv.DictReader(open(args.rounds or data / "rounds.csv"))}
    by_round: dict[str, list[dict]] = {}
    for s in csv.DictReader(open(args.segments)):
        if args.include_unfinished or s["round_status"] == "done":
            by_round.setdefault(s["round_id"], []).append({**s, "id": s["segment_id"]})

    rows = []
    for rid, segs in sorted(by_round.items()):
        if rid not in rounds:
            print(f"SKIP round {rid}: not in rounds.csv")
            continue
        audio = clipper.read_wav(data / rounds[rid]["audio_path"])
        for c in clipper.plan_round(audio, rid, segs, lo=args.min_sec, hi=args.max_sec,
                                    target=args.target_sec, min_voiced=args.min_voiced,
                                    per_speaker_sec=args.per_speaker_sec):
            clipper.write_clip(audio, c, data / "clips" / f"{c.clip_id}.wav")
            rows.append({"clip_id": c.clip_id, "debate_id": rid, "source_id": c.segment["source_id"],
                         "speech_id": f"{rid}-SEG{c.segment['id']}", "speaker_id": c.segment["speaker_id"],
                         "side": c.segment["side"], "start_sec": round(c.start, 3),
                         "end_sec": round(c.end, 3), "audio_path": f"clips/{c.clip_id}.wav",
                         "transcript": "", "qc_status": args.qc_status})
    out = data / "clips.csv"
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["clip_id"])
        w.writeheader()
        w.writerows(rows)
    secs = sum(r["end_sec"] - r["start_sec"] for r in rows)
    print(f"wrote {len(rows)} clips ({secs / 60:.1f} min) -> {out}")


if __name__ == "__main__":
    main()

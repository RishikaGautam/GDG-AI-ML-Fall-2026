"""Join labels.csv + clips.csv into tyler/'s model table format
(path, actor, intended, p_ANG..p_SAD), so CremaSoftLabelDataset / eval code can read
the human-labelled debate clips directly. actor = speaker_id, so actor_split() keeps
speakers disjoint, as the dataset spec requires.

Only clips with >= --min_valid valid raters are kept (blank p_* rows have no labels).

    python scripts/to_model_table.py --labels exports/labels.csv \
        --clips data/clips.csv --data_dir data --out debate_table.csv
"""
import argparse
import csv
from pathlib import Path

EMOTIONS = ["ANG", "DIS", "FEA", "HAP", "NEU", "SAD"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", required=True)
    ap.add_argument("--clips", required=True)
    ap.add_argument("--data_dir", required=True, help="root that clips.csv audio_path is relative to")
    ap.add_argument("--out", default="debate_table.csv")
    ap.add_argument("--min_valid", type=int, default=2)
    args = ap.parse_args()

    clips = {r["clip_id"]: r for r in csv.DictReader(open(args.clips, encoding="utf-8-sig"))}
    root = Path(args.data_dir).resolve()
    out_rows, skipped = [], 0
    for r in csv.DictReader(open(args.labels, encoding="utf-8-sig")):
        c = clips.get(r["clip_id"])
        if c is None or int(r["n_valid_raters"] or 0) < args.min_valid:
            skipped += 1
            continue
        out_rows.append({
            "clip": r["clip_id"], "path": str(root / c["audio_path"]),
            "actor": c["speaker_id"], "debate_id": c["debate_id"],
            "intended": r["consensus_emotion"],  # human consensus; blank when tied
            **{f"p_{e}": r[f"p_{e}"] for e in EMOTIONS},
            "mean_strength": r["mean_strength"], "agreement_flag": r["agreement_flag"],
        })
    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0]) if out_rows else ["clip"])
        w.writeheader()
        w.writerows(out_rows)
    print(f"wrote {len(out_rows)} rows to {args.out} ({skipped} skipped)")


if __name__ == "__main__":
    main()

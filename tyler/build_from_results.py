"""Turn the team's results.csv (one row per labelled clip) into the table train.py and evaluate.py read.

results.csv already holds soft labels (p_ANG..p_SAD) and n_valid_raters per clip, so no vote
counting is needed. This script:
  - keeps clips with at least --min_raters ratings (default 1)
  - smooths each clip's labels toward uniform, more when it had fewer raters
    (with the default --alpha 0.1, a single rater's 100% NEU becomes about 70% NEU)
  - holds out whole debates for testing (--test_debates)
  - cuts each clip out of its debate's recording as a 16 kHz WAV

Where the recordings are: either
  --audio_dir DIR     with one file per debate named by its id, e.g. DIR/D003.mp3 or DIR/D003.mp4
  --sources FILE.csv  with columns debate_id,source (any file names/paths)

Usage:
    python build_from_results.py --results results.csv --audio_dir debates \
        --test_debates D007,D012 --out debate_votes.csv
"""
import argparse
import glob
import os
import random

import numpy as np
import pandas as pd

from build_debate_table import write_clips

EMOTIONS = ["ANG", "DIS", "FEA", "HAP", "NEU", "SAD"]
AUDIO_EXT = (".wav", ".mp3", ".m4a", ".mp4", ".mkv", ".webm", ".flac", ".aac", ".ogg", ".mov")


def find_sources(ids, audio_dir, sources_csv):
    found = {}
    if sources_csv:
        s = pd.read_csv(sources_csv)
        found.update(dict(zip(s["debate_id"].astype(str).str.strip(), s["source"].astype(str).str.strip())))
    if audio_dir:
        for i in ids:
            if i in found:
                continue
            # D003.mp3, or names like "D003_oxford.mp4" / "D003 - Oxford Union.mp3"
            hits = [p for p in glob.glob(os.path.join(audio_dir, f"{i}*"))
                    if p.lower().endswith(AUDIO_EXT)
                    and (os.path.splitext(os.path.basename(p))[0] == i
                         or os.path.basename(p)[len(i)] in " _-.")]
            if hits:
                found[i] = sorted(hits)[0]
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", default="results.csv")
    ap.add_argument("--out", default="debate_votes.csv")
    ap.add_argument("--audio_dir", default=None, help="folder with one recording per debate, named by debate_id")
    ap.add_argument("--sources", default=None, help="CSV with debate_id,source")
    ap.add_argument("--clips_dir", default="data/debate_clips")
    ap.add_argument("--test_debates", default="D007,D012", help="comma-separated debate_ids held out for testing")
    ap.add_argument("--val_debates", default="", help="optional; otherwise a random share of training clips")
    ap.add_argument("--val_frac", type=float, default=0.15)
    ap.add_argument("--min_raters", type=int, default=1)
    ap.add_argument("--alpha", type=float, default=0.1,
                    help="smoothing per class; 0.1 turns one rater's 100%% NEU into ~70%% and three "
                         "unanimous raters into ~86%% (your raters' labels are already soft)")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    d = pd.read_csv(args.results)
    d["debate_id"] = d["debate_id"].astype(str).str.strip()
    n0 = len(d)
    d = d[d["n_valid_raters"] >= args.min_raters].copy()
    print(f"{len(d)} of {n0} clips have at least {args.min_raters} rating(s)")

    p = d[[f"p_{e}" for e in EMOTIONS]].fillna(0).to_numpy(dtype=float)
    p = p / p.sum(1, keepdims=True)
    n = d["n_valid_raters"].to_numpy(dtype=float)[:, None]
    p = (p * n + args.alpha) / (n + args.alpha * len(EMOTIONS))

    out = pd.DataFrame({
        "clip": d["clip_id"].astype(str).values,
        "debate_id": d["debate_id"].values,
        "speaker": d["speaker_id"].astype(str).values,
        "speaker_name": d["speaker"].values,
        "start": d["start_sec"].round(3).values,
        "end": d["end_sec"].round(3).values,
        "n_raters": d["n_valid_raters"].values,
        "strength": d.get("final_strength", pd.Series(np.nan, index=d.index)).values,
    }).set_index("clip")
    out["actor"] = out["speaker"]
    out["intended"] = ""
    for j, e in enumerate(EMOTIONS):
        out[f"p_{e}"] = p[:, j]
    top = p.max(1, keepdims=True)
    tied = (p >= top - 1e-9).sum(1) > 1
    out["crowd_top"] = np.where(tied, "TIE", np.array(EMOTIONS)[p.argmax(1)])

    # Splits: whole debates.
    test = {x.strip() for x in args.test_debates.split(",") if x.strip()}
    val = {x.strip() for x in args.val_debates.split(",") if x.strip()}
    unknown = (test | val) - set(out["debate_id"])
    if unknown:
        raise SystemExit(f"Debate ids not found among rated clips: {sorted(unknown)}")
    out["split"] = "train"
    out.loc[out["debate_id"].isin(test), "split"] = "test"
    if val:
        out.loc[out["debate_id"].isin(val), "split"] = "val"
    else:
        idx = out.index[out["split"] == "train"].tolist()
        random.Random(args.seed).shuffle(idx)
        out.loc[idx[:max(1, round(len(idx) * args.val_frac))], "split"] = "val"

    print("\nSplits")
    for s in ("train", "val", "test"):
        sub = out[out["split"] == s]
        dist = sub["crowd_top"].value_counts().to_dict()
        print(f"  {s:5s}: {len(sub):4d} clips, {sub['speaker'].nunique():2d} speakers, "
              f"debates {sorted(sub['debate_id'].unique())}  labels {dist}")

    # Audio.
    ids = sorted(out["debate_id"].unique())
    found = find_sources(ids, args.audio_dir, args.sources)
    missing = [i for i in ids if i not in found or not os.path.exists(found[i])]
    if missing:
        lost = out["debate_id"].isin(missing)
        print(f"\nNo recording found for {missing} ({int(lost.sum())} clips).")
        if not (args.audio_dir or args.sources):
            raise SystemExit("Pass --audio_dir or --sources so I know where the recordings are.")
        print("Those clips are left out. Add the files and run again to include them.")
        out = out[~lost]
    out["source"] = out["debate_id"].map(found)
    for i in ids:
        if i in found and i not in missing:
            print(f"  {i}: {found[i]}")

    out = write_clips(out, args.clips_dir, pad=0.0)
    out.index.name = "clip"
    out.reset_index().to_csv(args.out, index=False)
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()

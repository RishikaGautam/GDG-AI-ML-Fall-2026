"""Turn the DebateLens export (debate_table.csv + clips/) into the table train.py and evaluate.py read.

The export already has cut 16 kHz clips and soft labels. This adds what training needs:
  - a `split` column that holds out whole debates for testing (--test_debates)
  - smoothing toward uniform, stronger for clips with fewer raters
    (default --alpha 0.1: one rater's 100% NEU becomes ~70%, three agreeing raters' ~86%)
  - clip paths that work from the folder you run train.py in

Note: in the export, `intended` is the team's final emotion (blank on a tie), not an actor's
intent, so train.py's "vs intended" metrics mean "vs the team's final label" here.

Usage (from tyler/, with the export unzipped to data/debatelens/):
    python prepare_debatelens.py --export data/debatelens --out debate_votes.csv
"""
import argparse
import os
import random

import numpy as np
import pandas as pd

EMOTIONS = ["ANG", "DIS", "FEA", "HAP", "NEU", "SAD"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--export", default="data/debatelens", help="unzipped folder with debate_table.csv and clips/")
    ap.add_argument("--out", default="debate_votes.csv")
    ap.add_argument("--test_debates", default="D007,D012")
    ap.add_argument("--val_debates", default="", help="optional; otherwise a random share of training clips")
    ap.add_argument("--val_frac", type=float, default=0.15)
    ap.add_argument("--min_raters", type=int, default=1)
    ap.add_argument("--alpha", type=float, default=0.1)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    d = pd.read_csv(os.path.join(args.export, "debate_table.csv"), dtype={"actor": str})
    n0 = len(d)
    d = d[d["n_valid_raters"] >= args.min_raters].copy()
    d["path"] = [os.path.join(args.export, p) for p in d["path"]]
    missing = [p for p in d["path"] if not os.path.exists(p)]
    if missing:
        print(f"Warning: {len(missing)} clip files not found (e.g. {missing[:2]}); leaving them out")
        d = d[d["path"].map(os.path.exists)]
    print(f"{len(d)} of {n0} clips kept (at least {args.min_raters} rating(s), audio present)")

    cols = [f"p_{e}" for e in EMOTIONS]
    p = d[cols].fillna(0).to_numpy(dtype=float)
    p = p / p.sum(1, keepdims=True)
    n = d["n_valid_raters"].to_numpy(dtype=float)[:, None]
    d[cols] = (p * n + args.alpha) / (n + args.alpha * len(EMOTIONS))
    d["speaker"] = d["actor"]
    d["intended"] = d["intended"].fillna("")

    test = {x.strip() for x in args.test_debates.split(",") if x.strip()}
    val = {x.strip() for x in args.val_debates.split(",") if x.strip()}
    unknown = (test | val) - set(d["debate_id"])
    if unknown:
        raise SystemExit(f"Debate ids not found: {sorted(unknown)}; have {sorted(d['debate_id'].unique())}")
    d["split"] = "train"
    d.loc[d["debate_id"].isin(test), "split"] = "test"
    if val:
        d.loc[d["debate_id"].isin(val), "split"] = "val"
    else:
        idx = d.index[d["split"] == "train"].tolist()
        random.Random(args.seed).shuffle(idx)
        d.loc[idx[:max(1, round(len(idx) * args.val_frac))], "split"] = "val"

    print("\nSplits")
    for s in ("train", "val", "test"):
        sub = d[d["split"] == s]
        labels = sub["intended"].replace("", "TIE").value_counts().to_dict()
        print(f"  {s:5s}: {len(sub):4d} clips, {sub['speaker'].nunique():2d} speakers, "
              f"debates {sorted(sub['debate_id'].unique())}\n         team labels {labels}")

    d.to_csv(args.out, index=False)
    print(f"\nWrote {args.out}")


if __name__ == "__main__":
    main()

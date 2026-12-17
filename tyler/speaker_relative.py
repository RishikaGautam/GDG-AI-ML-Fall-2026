"""Correct each speaker's predictions for how that person normally sounds.

A naturally loud speaker can read as ANG all debate, a soft-spoken one as SAD. This removes
each speaker's average lean and puts the overall average back:

    adjusted log p = log p  -  speaker's average log p  +  everyone's average log p

so a segment only stands out if it differs from how *that* speaker usually sounds.
The speaker average is shrunk toward the overall average (--shrink k acts like k
"neutral" segments), so a speaker with only a few segments is barely adjusted.

  offline (default): each speaker's average uses all their segments, for analysing a
                     finished recording.
  --causal:          uses only earlier segments (sorted by `start`), the way a live
                     frontend would have to.

Input: any CSV with a speaker column and probability columns:
  - evaluate.py output (pred_p_* columns; human p_* columns are used for scoring), or
  - infer.py --segments output (p_* columns; needs a speaker column in your segments CSV).

When human labels are present it prints raw vs adjusted agreement, so you can see
whether the correction helps on your data.

Usage:
    python speaker_relative.py --preds runs/wavlm_base/debate_test_preds.csv \
        --out runs/wavlm_base/debate_test_relative.csv
"""
import argparse

import numpy as np
import pandas as pd

EMOTIONS = ["ANG", "DIS", "FEA", "HAP", "NEU", "SAD"]
EPS = 1e-6


def softmax(z):
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def adjust_offline(z, speakers, k):
    g = z.mean(0)
    out = np.empty_like(z)
    for s in np.unique(speakers):
        m = speakers == s
        spk_mean = (z[m].sum(0) + k * g) / (m.sum() + k)
        out[m] = z[m] - spk_mean + g
    return out


def adjust_causal(z, speakers, k):
    """Row i only sees rows before it. Rows must already be in time order."""
    out = z.copy()
    tot, n_all = np.zeros(z.shape[1]), 0
    spk_sum, spk_n = {}, {}
    for i, s in enumerate(speakers):
        if n_all:
            g = tot / n_all
            n_s = spk_n.get(s, 0)
            spk_mean = (spk_sum.get(s, 0) + k * g) / (n_s + k)
            out[i] = z[i] - spk_mean + g
        tot += z[i]
        n_all += 1
        spk_sum[s] = spk_sum.get(s, 0) + z[i]
        spk_n[s] = spk_n.get(s, 0) + 1
    return out


def score(pred, human):
    """KL(human || pred) and agreement with the raters' top label (any tied label counts)."""
    kl = np.mean(np.sum(human * (np.log(human + EPS) - np.log(pred + EPS)), axis=1))
    top = pred.argmax(1)
    hit = human[np.arange(len(human)), top] >= human.max(1) - 1e-6
    return kl, np.mean(hit)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--preds", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--speaker_col", default="speaker")
    ap.add_argument("--prefix", default=None,
                    help="model probability column prefix (default: pred_p_ if present, else p_)")
    ap.add_argument("--shrink", type=float, default=5.0,
                    help="pull speaker averages toward the overall average (0 = none)")
    ap.add_argument("--causal", action="store_true", help="only use earlier segments (needs `start`)")
    args = ap.parse_args()

    df = pd.read_csv(args.preds, dtype={args.speaker_col: str})
    if args.speaker_col not in df.columns:
        raise SystemExit(f"No '{args.speaker_col}' column in {args.preds}; columns: {list(df.columns)}")
    prefix = args.prefix or ("pred_p_" if f"pred_p_{EMOTIONS[0]}" in df.columns else "p_")
    cols = [f"{prefix}{e}" for e in EMOTIONS]
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise SystemExit(f"Missing probability columns {missing}")

    if args.causal:
        if "start" not in df.columns:
            raise SystemExit("--causal needs a `start` column to order segments in time")
        order = [c for c in ("source", "start") if c in df.columns]
        df = df.sort_values(order, kind="stable").reset_index(drop=True)
        if "source" in df.columns and df["source"].nunique() > 1:
            print("Note: several recordings found; each is processed separately.")

    p = df[cols].to_numpy(dtype=float)
    p = p / p.sum(1, keepdims=True)
    z = np.log(p + EPS)
    spk = df[args.speaker_col].fillna("unknown").astype(str).to_numpy()

    if args.causal and "source" in df.columns:
        z_adj = np.empty_like(z)
        for _, idx in df.groupby("source").groups.items():
            idx = np.asarray(idx)
            z_adj[idx] = adjust_causal(z[idx], spk[idx], args.shrink)
    elif args.causal:
        z_adj = adjust_causal(z, spk, args.shrink)
    else:
        z_adj = adjust_offline(z, spk, args.shrink)
    p_adj = softmax(z_adj)

    print(f"{len(df)} segments, {len(np.unique(spk))} speakers, "
          f"{'causal' if args.causal else 'offline'}, shrink={args.shrink}")
    print("\nEach speaker's average lean before correction (avg probability):")
    lean = pd.DataFrame(p, columns=EMOTIONS).groupby(spk).mean()
    print(lean.map(lambda v: f"{v:.0%}").to_string())

    human_cols = [f"p_{e}" for e in EMOTIONS]
    if prefix != "p_" and all(c in df.columns for c in human_cols):
        human = df[human_cols].to_numpy(dtype=float)
        human = human / human.sum(1, keepdims=True)
        kl_r, acc_r = score(p, human)
        kl_a, acc_a = score(p_adj, human)
        print("\nAgainst your raters (lower KL is better):")
        print(f"  raw:      KL {kl_r:.4f}   agrees with majority {acc_r:.1%}")
        print(f"  adjusted: KL {kl_a:.4f}   agrees with majority {acc_a:.1%}")
        better = kl_a < kl_r
        print("  -> the speaker correction " + ("helps" if better else "does not help")
              + " on this set" + ("" if better else "; keep the raw outputs") + ".")
        print("  With few segments per speaker this comparison is noisy; check it on your full held-out set.")

    if args.out:
        out = df.copy()
        for j, e in enumerate(EMOTIONS):
            out[f"rel_p_{e}"] = p_adj[:, j]
        out["rel_top"] = [EMOTIONS[i] for i in p_adj.argmax(1)]
        out.to_csv(args.out, index=False)
        print(f"\nWrote {args.out}")


if __name__ == "__main__":
    main()

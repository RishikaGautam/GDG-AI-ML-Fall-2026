"""Turn hand-labelled debate ratings into a training/eval table for train.py and evaluate.py.

Input: a CSV of ratings in either layout.

  Long (one row per rating):
      source,start,end,speaker,rater,label
      debates/round1.mp4,0,5,Alice,r1,NEU
      debates/round1.mp4,0,5,Alice,r2,ANG
      ...

  Wide (one row per clip, one column per rater), pass --label_cols:
      source,start,end,speaker,rater1,rater2,rater3
      debates/round1.mp4,0,5,Alice,NEU,ANG,NEU

  If your clips are already cut into separate files, use a `path` column instead of
  source/start/end (or point --path_col at it).

Labels can be ANG/DIS/FEA/HAP/NEU/SAD, single letters (A/D/F/H/N/S) or words
(anger, happy, ...). Anything else (blank, "skip", "unsure") is dropped with a warning.

Output: one row per clip with the same columns train.py reads for CREMA-D
(path, actor, intended, p_ANG..p_SAD) plus speaker, vote counts and a `split` column.
The speakers you list in --test_speakers become the test set; train.py and evaluate.py
use the `split` column when it is present.

Usage:
    python build_debate_table.py --ratings debate_ratings.csv --out debate_votes.csv \
        --clips_dir data/debate_clips --test_speakers "Alice,Bob"

Needs ffmpeg for video or non-WAV sources (macOS: brew install ffmpeg).
"""
import argparse
import hashlib
import os
import random
import shutil
import subprocess
import wave

import numpy as np
import pandas as pd

from crema_votes import EMOTIONS, normalize_emotion

SR = 16000


# --------------------------------------------------------------------------- audio
def _read_wav16(path):
    with wave.open(path, "rb") as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1 or w.getframerate() != SR:
            return None
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)


def _write_wav16(path, samples):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(samples.astype(np.int16).tobytes())


def load_source(src, cache_dir):
    """Decode a whole source file (video or audio) once to 16 kHz mono int16."""
    direct = _read_wav16(src) if src.lower().endswith(".wav") else None
    if direct is not None:
        return direct
    if shutil.which("ffmpeg") is None:
        raise SystemExit(f"ffmpeg is needed to read {src} (macOS: brew install ffmpeg)")
    os.makedirs(cache_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(src))[0]
    tag = hashlib.md5(os.path.abspath(src).encode()).hexdigest()[:8]
    out = os.path.join(cache_dir, f"{stem}_{tag}.wav")
    if not os.path.exists(out):
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", src,
                        "-vn", "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", out], check=True)
    return _read_wav16(out)


# --------------------------------------------------------------------------- ratings
def read_ratings(args):
    df = pd.read_csv(args.ratings)
    df.columns = [c.strip() for c in df.columns]

    if args.label_cols:  # wide -> long
        cols = [c.strip() for c in args.label_cols.split(",")]
        missing = [c for c in cols if c not in df.columns]
        if missing:
            raise SystemExit(f"--label_cols not found in {args.ratings}: {missing}; columns are {list(df.columns)}")
        id_cols = [c for c in df.columns if c not in cols]
        df = df.melt(id_vars=id_cols, value_vars=cols, var_name="rater", value_name=args.label_col)

    use_path = args.path_col in df.columns
    need = [args.speaker_col, args.label_col] + ([args.path_col] if use_path else
                                                [args.source_col, args.start_col, args.end_col])
    missing = [c for c in need if c not in df.columns]
    if missing:
        raise SystemExit(f"{args.ratings} is missing columns {missing}; columns are {list(df.columns)}. "
                         f"Rename them or pass the matching --*_col options.")

    df["emo"] = df[args.label_col].map(normalize_emotion)
    bad = df["emo"].isna() & df[args.label_col].notna()
    if bad.any():
        print(f"Dropping {int(bad.sum())} ratings with unrecognised labels: "
              f"{sorted(df.loc[bad, args.label_col].astype(str).unique())[:10]}")
    df = df.dropna(subset=["emo"]).copy()
    df["speaker"] = df[args.speaker_col].astype(str).str.strip()

    if use_path:
        df["clip"] = df[args.path_col].astype(str).str.strip()
    else:
        df["source"] = df[args.source_col].astype(str).str.strip()
        df["start"] = pd.to_numeric(df[args.start_col], errors="coerce").round(3)
        df["end"] = pd.to_numeric(df[args.end_col], errors="coerce").round(3)
        bad_t = df["start"].isna() | df["end"].isna() | (df["end"] <= df["start"])
        if bad_t.any():
            print(f"Dropping {int(bad_t.sum())} ratings with missing or reversed start/end times")
            df = df[~bad_t]
        df["clip"] = df["source"] + "|" + df["start"].astype(str) + "|" + df["end"].astype(str)
    return df, use_path


def aggregate(df, use_path, alpha, min_raters):
    counts = pd.crosstab(df["clip"], df["emo"]).reindex(columns=EMOTIONS, fill_value=0).astype(int)
    n = counts.sum(axis=1)

    spk = df.groupby("clip")["speaker"].agg(lambda s: s.value_counts().index[0])
    n_spk = df.groupby("clip")["speaker"].nunique()
    if (n_spk > 1).any():
        print(f"Warning: {int((n_spk > 1).sum())} clips have conflicting speaker labels; "
              f"using the most common one (e.g. {n_spk[n_spk > 1].index[:3].tolist()})")

    keep = n >= min_raters
    if (~keep).any():
        print(f"Dropping {int((~keep).sum())} clips with fewer than {min_raters} ratings")
    counts, n = counts[keep], n[keep]

    probs = (counts + alpha).div(n + alpha * len(EMOTIONS), axis=0)
    out = pd.DataFrame(index=counts.index)
    out["speaker"] = spk.reindex(out.index)
    out["actor"] = out["speaker"]          # train.py groups splits by `actor`
    out["intended"] = ""                   # no acted intent in real debates
    if not use_path:
        first = df.drop_duplicates("clip").set_index("clip")
        for c in ("source", "start", "end"):
            out[c] = first[c].reindex(out.index)
    for e in EMOTIONS:
        out[f"n_{e}"] = counts[e]
    out["n_raters"] = n
    for e in EMOTIONS:
        out[f"p_{e}"] = probs[e]
    tied = counts.eq(counts.max(axis=1), axis=0).sum(axis=1) > 1
    out["crowd_top"] = counts.idxmax(axis=1).where(~tied, "TIE")  # e.g. 1 ANG vs 1 NEU
    return out


def agreement_report(out):
    counts = out[[f"n_{e}" for e in EMOTIONS]].to_numpy()
    n = counts.sum(1)
    top = counts.max(1)
    print("\nRater agreement")
    print(f"  clips: {len(out)}, mean ratings per clip: {n.mean():.2f}")
    print(f"  all raters agree:        {np.mean(top == n):.1%}")
    print(f"  clear majority (>half):  {np.mean(top > n / 2):.1%}")
    print(f"  no majority:             {np.mean(top <= n / 2):.1%}")

    # Fleiss' kappa on the clips that have the most common number of raters.
    k = int(pd.Series(n).mode().iloc[0])
    c = counts[n == k]
    if k >= 2 and len(c) >= 2:
        p_j = c.sum(0) / c.sum()
        p_i = ((c * (c - 1)).sum(1)) / (k * (k - 1))
        p_bar, p_e = p_i.mean(), (p_j ** 2).sum()
        kappa = (p_bar - p_e) / (1 - p_e) if p_e < 1 else float("nan")
        print(f"  Fleiss' kappa ({len(c)} clips with {k} raters): {kappa:.2f}"
              "   (rough guide: <0.2 slight, 0.2-0.4 fair, 0.4-0.6 moderate, >0.6 substantial)")

    dist = out["crowd_top"].value_counts(normalize=True).reindex(EMOTIONS + ["TIE"], fill_value=0)
    print("  top label distribution: " + "  ".join(f"{e} {v:.0%}" for e, v in dist.items()))


# --------------------------------------------------------------------------- splits
def assign_splits(out, test_speakers, val_speakers, val_frac, seed):
    norm = lambda s: s.strip().lower()
    spk_l = out["speaker"].map(norm)
    test = {norm(s) for s in test_speakers if s.strip()}
    val = {norm(s) for s in val_speakers if s.strip()}
    unknown = (test | val) - set(spk_l)
    if unknown:
        raise SystemExit(f"Speakers not found in the ratings: {sorted(unknown)}. "
                         f"Known speakers: {sorted(out['speaker'].unique())}")

    out["split"] = "train"
    out.loc[spk_l.isin(test), "split"] = "test"
    if val:
        out.loc[spk_l.isin(val), "split"] = "val"
    else:
        # Not enough speakers for a separate val group: hold out a random share of the
        # training speakers' clips. Val is only used to pick the best epoch and the
        # temperature, so the speaker overlap matters less here than in test.
        idx = out.index[out["split"] == "train"].tolist()
        random.Random(seed).shuffle(idx)
        out.loc[idx[:max(1, round(len(idx) * val_frac))], "split"] = "val"
    if not test:
        print("Warning: no --test_speakers given, so there is no test split.")

    print("\nSplits")
    for s in ("train", "val", "test"):
        sub = out[out["split"] == s]
        print(f"  {s:5s}: {len(sub):4d} clips, speakers: {', '.join(sorted(sub['speaker'].unique())) or '-'}")
    return out


# --------------------------------------------------------------------------- clips
def write_clips(out, clips_dir, pad):
    os.makedirs(clips_dir, exist_ok=True)
    cache = os.path.join(clips_dir, "_sources")
    paths = {}
    for src, group in out.groupby("source"):
        if not os.path.exists(src):
            raise SystemExit(f"Source file not found: {src} (paths are relative to where you run this)")
        audio = load_source(src, cache)
        stem = os.path.splitext(os.path.basename(src))[0]
        for clip, r in group.iterrows():
            s = max(0, int((r["start"] - pad) * SR))
            e = min(len(audio), int((r["end"] + pad) * SR))
            if e - s < SR // 4:
                print(f"Warning: {clip} is shorter than 0.25 s after cutting; skipped")
                continue
            p = os.path.join(clips_dir, f"{stem}_{r['start']:09.3f}_{r['end']:09.3f}.wav")
            _write_wav16(p, audio[s:e])
            paths[clip] = p
    out = out.loc[list(paths)].copy()
    out["path"] = [paths[c] for c in out.index]
    print(f"\nWrote {len(out)} clips to {clips_dir}")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ratings", required=True, help="CSV of ratings (long or wide layout)")
    ap.add_argument("--out", default="debate_votes.csv")
    ap.add_argument("--clips_dir", default="data/debate_clips", help="where cut 16 kHz WAV clips go")
    ap.add_argument("--test_speakers", default="", help="comma-separated speakers held out for testing")
    ap.add_argument("--val_speakers", default="", help="comma-separated speakers for validation (optional)")
    ap.add_argument("--val_frac", type=float, default=0.15, help="share of training clips used as val "
                                                                  "when --val_speakers is not given")
    ap.add_argument("--alpha", type=float, default=0.5, help="additive smoothing, same as crema_votes.py")
    ap.add_argument("--min_raters", type=int, default=2)
    ap.add_argument("--pad", type=float, default=0.0, help="seconds of context added on each side of a clip")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--label_cols", default="", help="wide layout: comma-separated rater columns")
    ap.add_argument("--label_col", default="label")
    ap.add_argument("--speaker_col", default="speaker")
    ap.add_argument("--source_col", default="source")
    ap.add_argument("--start_col", default="start")
    ap.add_argument("--end_col", default="end")
    ap.add_argument("--path_col", default="path")
    args = ap.parse_args()

    df, use_path = read_ratings(args)
    out = aggregate(df, use_path, args.alpha, args.min_raters)
    if out.empty:
        raise SystemExit("No clips left after filtering.")
    agreement_report(out)
    out = assign_splits(out, args.test_speakers.split(","), args.val_speakers.split(","),
                        args.val_frac, args.seed)
    if use_path:
        out["path"] = out.index
        missing = [p for p in out["path"] if not os.path.exists(p)]
        if missing:
            print(f"Warning: {len(missing)} clip files not found (e.g. {missing[:3]})")
    else:
        out = write_clips(out, args.clips_dir, args.pad)

    out.index.name = "clip"
    out.reset_index().to_csv(args.out, index=False)
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()

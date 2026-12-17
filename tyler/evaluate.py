"""Score a checkpoint on labelled clips (e.g. your held-out debate speakers).

Reports the same metrics as train.py, plus the things that matter for debates:
  - how often the model's top emotion matches the raters' majority, per emotion and per speaker
  - a confusion matrix (rows = raters' majority, columns = model)
  - whether the model's overall emotion mix matches the raters' mix (debates skew heavily,
    so this shows whether the skew lines up with human labelling)
It also writes one row per clip with the model's probabilities, which speaker_relative.py reads.

Usage:
    python evaluate.py --ckpt runs/wavlm_base/best.pt --table debate_votes.csv \
        --split test --out runs/wavlm_base/debate_test_preds.csv
"""
import argparse
import json

import numpy as np
import pandas as pd
import torch
import torch.nn.functional as F
from torch.utils.data import DataLoader

from data import EMOTIONS, CremaSoftLabelDataset, collate_pad
from infer import load_model
from train import collect, compute_metrics, fit_temperature, pick_device


def print_table(title, df, fmt="{:>6}"):
    print(f"\n{title}")
    cols = [str(c) for c in df.columns]
    width = max(len(str(i)) for i in df.index) + 2
    print(" " * width + "".join(fmt.format(c) for c in cols))
    for i, row in df.iterrows():
        print(f"{str(i):<{width}}" + "".join(fmt.format(v) for v in row))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--table", required=True, help="output of build_debate_table.py (or any table with p_* columns)")
    ap.add_argument("--split", default="test", help="which `split` rows to score, or 'all'")
    ap.add_argument("--out", default=None, help="per-clip predictions CSV")
    ap.add_argument("--temperature", type=float, default=None, help="override the checkpoint's T")
    ap.add_argument("--fit_temperature_on", default=None,
                    help="refit T on another split of the table first (e.g. 'val'), as the README suggests")
    ap.add_argument("--batch_size", type=int, default=16)
    ap.add_argument("--num_workers", type=int, default=0)
    args = ap.parse_args()

    device = pick_device()
    model, meta = load_model(args.ckpt, device)
    if meta["emotions"] != EMOTIONS:
        raise SystemExit(f"Checkpoint emotions {meta['emotions']} differ from {EMOTIONS}")

    table = pd.read_csv(args.table, dtype={"actor": str, "speaker": str})
    if "intended" not in table.columns:
        table["intended"] = ""
    if "speaker" not in table.columns:
        table["speaker"] = table.get("actor", "unknown")

    def loader(rows):
        ds = CremaSoftLabelDataset(rows, train=False, normalize=meta["normalize"])
        return DataLoader(ds, batch_size=args.batch_size, shuffle=False,
                          num_workers=args.num_workers, collate_fn=collate_pad)

    T = args.temperature or meta.get("temperature", 1.0)
    if args.fit_temperature_on:
        rows = table[table["split"] == args.fit_temperature_on]
        if rows.empty:
            raise SystemExit(f"No rows with split == {args.fit_temperature_on!r}")
        logits, targets, _ = collect(model, loader(rows), device, None)
        T = fit_temperature(logits, targets)
        print(f"Refitted temperature on {len(rows)} '{args.fit_temperature_on}' clips: T = {T:.2f}")

    rows = table if args.split == "all" else table[table["split"] == args.split]
    if rows.empty:
        raise SystemExit(f"No rows with split == {args.split!r} in {args.table}")
    rows = rows.reset_index(drop=True)
    logits, targets, intended = collect(model, loader(rows), device, None)
    print(f"\nScored {len(rows)} clips from {rows['speaker'].nunique()} speakers "
          f"with {args.ckpt} (T = {T:.2f})")

    metrics = compute_metrics(logits, targets, intended, temperature=T)
    print(json.dumps({k: round(v, 4) for k, v in metrics.items() if v == v}, indent=2))

    probs = F.softmax(logits / T, dim=-1).numpy()
    human = targets.numpy()
    pred_top = probs.argmax(1)
    is_top = human >= human.max(1, keepdims=True) - 1e-6     # raters' top label(s)
    tied = is_top.sum(1) > 1
    hit = is_top[np.arange(len(rows)), pred_top]              # model picked a top label
    human_top = np.where(tied, -1, human.argmax(1))           # -1 = tie
    print(f"{int(tied.sum())} of {len(rows)} clips have a tie for the raters' top label; "
          f"picking any tied label counts as agreeing.")

    # Confusion matrix: raters' top label vs model's top choice (ties get their own row).
    labels = EMOTIONS + ["TIE"]
    cm = pd.DataFrame(0, index=[f"human {e}" for e in labels], columns=EMOTIONS)
    for h, p in zip(human_top, pred_top):
        cm.iloc[h, p] += 1  # h = -1 lands on the TIE row
    print_table("Confusion matrix (rows: raters' top label, columns: model's top emotion)", cm)

    # Does the model's emotion mix match the raters'? Tied clips split their share.
    human_share = (is_top / is_top.sum(1, keepdims=True)).mean(0)
    mix = pd.DataFrame({
        "human top": human_share,
        "model top": np.bincount(pred_top, minlength=len(EMOTIONS)) / len(rows),
        "human avg p": human.mean(0),
        "model avg p": probs.mean(0),
    }, index=EMOTIONS).T.map(lambda v: f"{v:.0%}")
    print_table("Emotion mix: share of clips / average probability", mix, fmt="{:>7}")

    print("\nPer emotion (clips where the raters clearly picked it): clips, model agrees")
    for c, e in enumerate(EMOTIONS):
        m = human_top == c
        print(f"  {e}: {int(m.sum()):4d}  " + (f"{(pred_top[m] == c).mean():.0%}" if m.any() else "-"))

    print("\nPer speaker: clips, model agrees with raters")
    for spk, idx in rows.groupby("speaker").groups.items():
        idx = np.asarray(idx)
        print(f"  {spk}: {len(idx):4d}  {hit[idx].mean():.0%}")

    if args.out:
        out = rows.copy()
        for j, e in enumerate(EMOTIONS):
            out[f"pred_p_{e}"] = probs[:, j]
        out["pred_top"] = [EMOTIONS[i] for i in pred_top]
        out["human_top"] = [labels[i] for i in human_top]
        out["agrees"] = hit
        out.to_csv(args.out, index=False)
        print(f"\nWrote {args.out}")


if __name__ == "__main__":
    main()

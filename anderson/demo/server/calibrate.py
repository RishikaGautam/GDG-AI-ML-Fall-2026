"""Fit the softening temperature T on human-rated clips, for whichever model DEMO_SCORER selects.

Input: a CSV with `path` (WAV, 16 kHz mono PCM) and human soft labels `p_ANG..p_SAD`, e.g. the table in
the annotation site's training download. Picks the T that minimizes cross-entropy to the human labels,
then prints it and fit quality per debate (leave-one-debate-out if the CSV has a `debate_id` column).

    python -m server.calibrate --table debate_table.csv --audio-dir <unzipped training folder>
    DEMO_SCORER=tyler DEMO_CKPT=best.pt python -m server.calibrate --table ... --audio-dir ...
"""
import argparse
import csv
import wave
from pathlib import Path

import numpy as np

from .scorers import EMOTIONS, load_scorer, softmax

GRID = np.round(np.arange(0.5, 20.01, 0.25), 2)


def load_wav(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2, path
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768


def cross_entropy(Z: np.ndarray, H: np.ndarray, T: float) -> float:
    P = np.array([softmax(z / T) for z in Z])
    return float(-(H * np.log(P + 1e-9)).sum(1).mean())


def best_T(Z, H) -> float:
    return float(min(GRID, key=lambda T: cross_entropy(Z, H, T)))


def report(Z, H, T, label):
    P = np.array([softmax(z / T) for z in Z])
    agree = np.mean(P.argmax(1) == H.argmax(1))
    mix = " ".join(f"{e} {m:.0%}" for e, m in zip(EMOTIONS, P.mean(0)))
    print(f"{label:>14}  T={T:<5} CE={cross_entropy(Z, H, T):.3f}  top-1 agree={agree:.0%}  mean mix: {mix}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--table", required=True)
    ap.add_argument("--audio-dir", default=".")
    args = ap.parse_args()

    rows = list(csv.DictReader(open(args.table)))
    model = load_scorer()  # same DEMO_SCORER / DEMO_CKPT as the server
    print(f"model: {model.name}")
    Z = np.array([model.logits(load_wav(Path(args.audio_dir) / r["path"])) for r in rows])
    H = np.array([[float(r[f"p_{e}"]) for e in EMOTIONS] for r in rows])
    H /= H.sum(1, keepdims=True)

    print(f"{len(rows)} clips; human mean mix: " + " ".join(f"{e} {m:.0%}" for e, m in zip(EMOTIONS, H.mean(0))))
    report(Z, H, 1.0, "raw model")
    T = best_T(Z, H)
    report(Z, H, T, "fitted")
    key = next((k for k in ("debate_id", "debate") if rows and k in rows[0]), None)
    if key:
        debates = np.array([r[key] for r in rows])
        for d in sorted(set(debates)):
            held = debates == d
            if held.sum() >= 5 and (~held).sum() >= 5:
                report(Z[held], H[held], best_T(Z[~held], H[~held]), f"held-out {d}")
    print(f"\nRun the server with DEMO_TEMPERATURE={T}"
          " (for emotion2vec you can instead set DEFAULT_T in server/scorers.py).")


if __name__ == "__main__":
    main()

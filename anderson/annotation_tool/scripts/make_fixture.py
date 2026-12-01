"""Generate synthetic 16 kHz mono WAV clips + clips.csv for testing the tool before real
debate clips exist (spec section 9: test with legally shareable synthetic recordings).

    python scripts/make_fixture.py --out data --n 20 [--with-errors]
"""
import argparse
import csv
import math
import random
import struct
import wave
from pathlib import Path

SR = 16000
COLUMNS = ["clip_id", "debate_id", "source_id", "speech_id", "speaker_id", "side",
           "start_sec", "end_sec", "audio_path", "transcript", "qc_status"]


def write_tone(path: Path, seconds: float, f0: float, rng: random.Random):
    """Voice-ish: a pitch-wobbling harmonic tone with syllable-rate amplitude modulation."""
    n = int(seconds * SR)
    frames = bytearray()
    phase = 0.0
    for i in range(n):
        t = i / SR
        f = f0 * (1 + 0.08 * math.sin(2 * math.pi * 0.7 * t))
        phase += 2 * math.pi * f / SR
        env = 0.5 + 0.5 * math.sin(2 * math.pi * 4 * t) ** 2
        x = env * (0.6 * math.sin(phase) + 0.25 * math.sin(2 * phase) + 0.1 * math.sin(3 * phase))
        x += 0.01 * rng.uniform(-1, 1)
        frames += struct.pack("<h", int(max(-1, min(1, 0.3 * x)) * 32767))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(bytes(frames))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data")
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--with-errors", action="store_true", help="append intentionally bad rows")
    ap.add_argument("--rounds", type=int, default=0, help="also write N full ~2-min rounds + rounds.csv")
    args = ap.parse_args()

    rng = random.Random(args.seed)
    out = Path(args.out)
    (out / "clips").mkdir(parents=True, exist_ok=True)
    rows = []
    t = {}
    for i in range(1, args.n + 1):
        debate = f"D{(i - 1) % 3 + 1:03d}"
        speaker = f"S{(i - 1) % 6 + 1:02d}"
        dur = round(rng.uniform(3.0, 5.0), 2)
        start = round(t.get(speaker, rng.uniform(10, 60)), 2)
        t[speaker] = start + dur + rng.uniform(1, 8)
        cid = f"C{i:04d}"
        write_tone(out / "clips" / f"{cid}.wav", dur, rng.uniform(100, 220), rng)
        rows.append({"clip_id": cid, "debate_id": debate, "source_id": f"SRC{debate[1:]}",
                     "speech_id": f"SP{speaker[1:]}", "speaker_id": speaker,
                     "side": "affirmative" if int(speaker[1:]) % 2 else "negative",
                     "start_sec": start, "end_sec": round(start + dur, 2),
                     "audio_path": f"clips/{cid}.wav", "transcript": "", "qc_status": "approved"})
    if args.with_errors:
        base = dict(rows[0])
        rows += [
            {**base, "clip_id": "BAD_MISSING", "audio_path": "clips/nope.wav"},
            {**base, "clip_id": "BAD_TIMES", "start_sec": 10, "end_sec": 5},
            {**base, "clip_id": "BAD_QC", "qc_status": "rejected"},
            {**base},  # duplicate C0001
        ]
    with open(out / "clips.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {args.n} clips + {out / 'clips.csv'}")
    if args.rounds:
        write_rounds(out, args.rounds, rng)


def write_rounds(out: Path, n: int, rng: random.Random):
    """Fake full rounds: alternating 'speakers' (different pitches) with pauses between turns."""
    (out / "rounds").mkdir(parents=True, exist_ok=True)
    rows = []
    for r in range(1, n + 1):
        rid = f"R{r:03d}"
        tmp = out / "rounds" / "_part.wav"
        pcm = bytearray()
        for turn in range(6):
            write_tone(tmp, rng.uniform(12, 25), [110, 190, 140, 230][turn % 4], rng)
            with wave.open(str(tmp), "rb") as w:
                pcm += w.readframes(w.getnframes())
            pcm += b"\x00\x00" * int(SR * rng.uniform(1, 3))  # pause between speakers
        tmp.unlink()
        with wave.open(str(out / "rounds" / f"{rid}.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
            w.writeframes(bytes(pcm))
        rows.append({"round_id": rid, "source_id": f"SRC{r:03d}", "title": f"Practice round {r}",
                     "audio_path": f"rounds/{rid}.wav", "side_a": "Affirmative", "side_b": "Negative"})
    with open(out / "rounds.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {n} rounds + {out / 'rounds.csv'}")


if __name__ == "__main__":
    main()

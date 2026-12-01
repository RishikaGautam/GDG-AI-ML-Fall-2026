"""Cut marked speaker sections into ~3-5 s single-speaker clips + clips.csv.

    python make_clips.py --segments speaker_segments.csv --data_dir ../annotation_tool/data \
        [--per_speaker_sec 120] [--include_unfinished]

Input: speaker_segments.csv (admin page -> Downloads) and the round WAVs from ingest.py.
Only `speaker` sections from rounds marked done are used; crosstalk/other are skipped.

Cuts fall at the quietest point between 3 and 5 s, so clips usually end in a pause rather
than mid-word. Windows that are mostly silence are dropped. --per_speaker_sec caps the audio
taken from each speaker with evenly spaced (systematic) sampling, so no single speech
dominates and nobody hand-picks the dramatic moments.

Clip IDs are <round_id>_<start in ms>: re-running gives the same IDs (importing again
reports them as unchanged). Times stay on the original source timeline.
"""
import argparse
import csv
import wave
from pathlib import Path

import numpy as np

SR = 16000
FRAME = 320  # 20 ms
MARGIN = 0.25  # seconds trimmed from each section edge (speaker hand-off is fuzzy)


def read_round(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        if w.getframerate() != SR or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(f"{path} is not 16 kHz mono 16-bit; run ingest.py")
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)


def frame_rms(x: np.ndarray) -> np.ndarray:
    n = len(x) // FRAME
    f = x[: n * FRAME].astype(np.float32).reshape(n, FRAME)
    return np.sqrt((f ** 2).mean(axis=1) + 1e-9)


def cut_section(rms, start, end, lo, hi, target, speech_thresh, min_voiced):
    """Yield (s, e) in seconds covering [start, end) in lo..hi second pieces."""
    pos = start
    while end - pos >= lo:
        a, b = pos + lo, min(pos + hi, end)
        if end - pos <= hi:
            cut = end
        else:
            fa, fb = int(a * SR / FRAME), int(b * SR / FRAME)
            window = rms[fa:fb]
            if len(window) == 0:
                break
            # quietest frame, nudged toward the target length on ties
            bias = np.abs(np.arange(fa, fb) * FRAME / SR - (pos + target)) * 1e-3
            cut = (fa + int(np.argmin(window / (window.max() + 1e-9) + bias))) * FRAME / SR
        seg = rms[int(pos * SR / FRAME): int(cut * SR / FRAME)]
        if len(seg) and (seg > speech_thresh).mean() >= min_voiced:
            yield pos, cut
        pos = cut


def systematic(items, keep_sec):
    """Keep ~keep_sec of clips, evenly spaced through the speaker's (chronological) clips."""
    total = sum(e - s for s, e, *_ in items)
    if keep_sec is None or total <= keep_sec:
        return items
    n = len(items)
    n_keep = max(1, round(n * keep_sec / total))
    return [items[i] for i in sorted({int(j * n / n_keep) for j in range(n_keep)})]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--segments", required=True)
    ap.add_argument("--data_dir", required=True)
    ap.add_argument("--rounds", help="rounds.csv (default <data_dir>/rounds.csv)")
    ap.add_argument("--min_sec", type=float, default=3.0)
    ap.add_argument("--max_sec", type=float, default=5.0)
    ap.add_argument("--target_sec", type=float, default=4.0)
    ap.add_argument("--per_speaker_sec", type=float, default=None)
    ap.add_argument("--min_voiced", type=float, default=0.5, help="min fraction of non-silent frames")
    ap.add_argument("--include_unfinished", action="store_true", help="also use rounds not marked done")
    ap.add_argument("--qc_status", default="approved")
    args = ap.parse_args()

    data = Path(args.data_dir)
    rounds = {r["round_id"]: r for r in csv.DictReader(open(args.rounds or data / "rounds.csv"))}
    segs = [s for s in csv.DictReader(open(args.segments))
            if s["kind"] == "speaker" and (args.include_unfinished or s["round_status"] == "done")]
    (data / "clips").mkdir(parents=True, exist_ok=True)

    by_speaker: dict[str, list] = {}
    audio_cache: dict[str, tuple] = {}
    for s in segs:
        rid = s["round_id"]
        if rid not in rounds:
            print(f"SKIP section {s['segment_id']}: round {rid} not in rounds.csv")
            continue
        if rid not in audio_cache:
            x = read_round(data / rounds[rid]["audio_path"])
            rms = frame_rms(x)
            audio_cache = {rid: (x, rms, 0.1 * float(np.percentile(rms, 95)))}  # keep one round in memory
        x, rms, thresh = audio_cache[rid]
        start, end = float(s["start_sec"]) + MARGIN, float(s["end_sec"]) - MARGIN
        for a, b in cut_section(rms, start, end, args.min_sec, args.max_sec, args.target_sec,
                                thresh, args.min_voiced):
            by_speaker.setdefault(s["speaker_id"], []).append((a, b, s, x))

    rows = []
    for spk in sorted(by_speaker):
        for a, b, s, x in systematic(by_speaker[spk], args.per_speaker_sec):
            rid = s["round_id"]
            cid = f"{rid}_{int(round(a * 1000)):08d}"
            path = data / "clips" / f"{cid}.wav"
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
                w.writeframes(x[int(a * SR): int(b * SR)].tobytes())
            rows.append({"clip_id": cid, "debate_id": rid, "source_id": s["source_id"],
                         "speech_id": f"{rid}-SEG{s['segment_id']}", "speaker_id": spk,
                         "side": s["side"], "start_sec": round(a, 3), "end_sec": round(b, 3),
                         "audio_path": f"clips/{cid}.wav", "transcript": "",
                         "qc_status": args.qc_status})
    rows.sort(key=lambda r: r["clip_id"])
    out = data / "clips.csv"
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["clip_id"])
        w.writeheader()
        w.writerows(rows)
    secs = sum(r["end_sec"] - r["start_sec"] for r in rows)
    print(f"wrote {len(rows)} clips ({secs / 60:.1f} min) from {len(by_speaker)} speakers -> {out}")


if __name__ == "__main__":
    main()

"""Find who speaks when in a debate recording (pyannote), for infer.py --segments.

Runs in the separate diarization environment (.venv-diar), not the training one.
Writes a CSV with start,end,speaker (seconds), which infer.py and speaker_relative.py read.
Speakers come out as SPEAKER_00, SPEAKER_01, ...: anonymous, but consistent within a recording.

One-time setup: accept the terms at hf.co/pyannote/speaker-diarization-community-1,
then `.venv-diar/bin/hf auth login`.

Usage (from the repo root):
    .venv-diar/bin/python tyler/diarize.py --audio "debate.mp3" --out debate_segments.csv \
        --num_speakers 4

Then:
    cd tyler && .venv/bin/python infer.py --ckpt runs/wavlm_base/best.pt \
        --audio ../debate_16k.wav --segments ../debate_segments.csv --out ../debate_scored.csv
"""
import argparse
import csv
import os
import shutil
import subprocess
import time
from collections import defaultdict

SR = 16000


def to_wav16k(src, dst):
    """Decode anything ffmpeg reads (mp3, mp4, ...) to 16 kHz mono WAV, the model's input format."""
    if shutil.which("ffmpeg") is None:
        raise SystemExit("ffmpeg not found (macOS: brew install ffmpeg)")
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", src,
                    "-vn", "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", dst], check=True)


def merge_segments(segs, gap):
    """Join consecutive turns by the same speaker separated by less than `gap` seconds."""
    out = []
    for s, e, spk in sorted(segs):
        if out and out[-1][2] == spk and s - out[-1][1] < gap:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e, spk])
    return [tuple(x) for x in out]


def iter_turns(output):
    """Handle pyannote 4.x (DiarizeOutput) and 3.x (Annotation) results."""
    ann = getattr(output, "exclusive_speaker_diarization", None)  # no overlapping turns
    if ann is None:
        ann = getattr(output, "speaker_diarization", output)
    if hasattr(ann, "itertracks"):
        for turn, _, spk in ann.itertracks(yield_label=True):
            yield turn.start, turn.end, spk
    else:
        for turn, spk in ann:
            yield turn.start, turn.end, spk


def pick_device(torch, name):
    if name != "auto":
        return torch.device(name)
    if torch.cuda.is_available():
        return torch.device("cuda")
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--audio", required=True, help="recording (mp3, mp4, wav, ...)")
    ap.add_argument("--out", default=None, help="segments CSV (default: <audio name>_segments.csv)")
    ap.add_argument("--wav_out", default=None,
                    help="where to keep the 16 kHz WAV for infer.py (default: <audio name>_16k.wav)")
    ap.add_argument("--num_speakers", type=int, default=None, help="exact number of speakers, if known")
    ap.add_argument("--min_speakers", type=int, default=None)
    ap.add_argument("--max_speakers", type=int, default=None)
    ap.add_argument("--merge_gap", type=float, default=0.5,
                    help="merge same-speaker turns separated by less than this many seconds")
    ap.add_argument("--device", default="auto", help="auto, mps, cuda or cpu")
    ap.add_argument("--pipeline", default="pyannote/speaker-diarization-community-1")
    args = ap.parse_args()

    import torch
    from pyannote.audio import Pipeline

    stem = os.path.splitext(args.audio)[0]
    wav = args.wav_out or f"{stem}_16k.wav"
    out_csv = args.out or f"{stem}_segments.csv"
    if not os.path.exists(wav):
        print(f"Converting {args.audio} -> {wav}")
        to_wav16k(args.audio, wav)

    pipeline = Pipeline.from_pretrained(args.pipeline)
    device = pick_device(torch, args.device)
    try:
        pipeline.to(device)
    except Exception as e:  # some ops are not implemented on MPS in some versions
        print(f"Could not use {device} ({e}); falling back to CPU")
        device = torch.device("cpu")
        pipeline.to(device)
    print(f"Diarizing on {device} ... (a 1-hour recording can take several minutes)")

    kwargs = {k: v for k, v in (("num_speakers", args.num_speakers),
                                ("min_speakers", args.min_speakers),
                                ("max_speakers", args.max_speakers)) if v is not None}
    t0 = time.time()
    try:
        from pyannote.audio.pipelines.utils.hook import ProgressHook
        with ProgressHook() as hook:
            output = pipeline(wav, hook=hook, **kwargs)
    except ImportError:
        output = pipeline(wav, **kwargs)
    print(f"Done in {(time.time() - t0) / 60:.1f} min")

    segs = merge_segments(list(iter_turns(output)), args.merge_gap)
    with open(out_csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["start", "end", "speaker"])
        for s, e, spk in segs:
            w.writerow([f"{s:.2f}", f"{e:.2f}", spk])

    talk, turns, first = defaultdict(float), defaultdict(int), {}
    for s, e, spk in segs:
        talk[spk] += e - s
        turns[spk] += 1
        first.setdefault(spk, s)
    total = sum(talk.values()) or 1
    print(f"\n{len(segs)} turns, {len(talk)} speakers")
    print(f"{'speaker':12s} {'talk time':>10s} {'share':>6s} {'turns':>6s}  first heard at")
    for spk in sorted(talk, key=talk.get, reverse=True):
        m, s = divmod(int(first[spk]), 60)
        print(f"{spk:12s} {talk[spk] / 60:8.1f} m {talk[spk] / total:6.0%} {turns[spk]:6d}  {m:02d}:{s:02d}")
    print(f"\nWrote {out_csv} (and kept {wav} for infer.py)")
    print("Check: play the recording at each speaker's 'first heard at' time and note who it is.")


if __name__ == "__main__":
    main()

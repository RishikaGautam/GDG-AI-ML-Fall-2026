"""Cut marked speaker sections into ~3-5 s single-speaker clips.

Cuts fall at the quietest point between min_sec and max_sec, so clips usually end in a pause
instead of mid-word. Mostly-silent windows are dropped. Section edges are trimmed by MARGIN,
because the hand-off between speakers is fuzzy. Clip IDs are <round_id>_<start ms>, so
re-cutting the same sections gives the same IDs. Times are on the original source timeline.
"""
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SR = 16000
FRAME = 320    # 20 ms
MARGIN = 0.25  # s


@dataclass
class Cut:
    clip_id: str
    start: float
    end: float
    segment: dict


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        if w.getframerate() != SR or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(f"{path.name} is not 16 kHz mono 16-bit")
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)


def frame_rms(x: np.ndarray, block_frames: int = 3000) -> np.ndarray:
    """Per-20 ms RMS, computed one minute at a time so a 1-hour round needs a few MB extra
    instead of ~500 MB (the droplet has 1 GB RAM shared with other projects)."""
    n = len(x) // FRAME
    out = np.empty(n, dtype=np.float32)
    for i in range(0, n, block_frames):
        j = min(i + block_frames, n)
        f = x[i * FRAME: j * FRAME].astype(np.float32).reshape(j - i, FRAME)
        out[i:j] = np.sqrt((f * f).mean(axis=1) + 1e-9)
    return out


def cut_section(rms, start, end, lo=3.0, hi=5.0, target=4.0, speech_thresh=0.0, min_voiced=0.5):
    """Yield (s, e) seconds covering [start, end) in lo..hi second pieces."""
    pos = start
    while end - pos >= lo:
        if end - pos <= hi:
            cut = end
        else:
            fa, fb = int((pos + lo) * SR / FRAME), int(min(pos + hi, end) * SR / FRAME)
            window = rms[fa:fb]
            if len(window) == 0:
                break
            bias = np.abs(np.arange(fa, fb) * FRAME / SR - (pos + target)) * 1e-3
            cut = (fa + int(np.argmin(window / (window.max() + 1e-9) + bias))) * FRAME / SR
        seg = rms[int(pos * SR / FRAME): int(cut * SR / FRAME)]
        if len(seg) and (seg > speech_thresh).mean() >= min_voiced:
            yield pos, cut
        pos = cut


def systematic(items: list, keep_sec: float | None) -> list:
    """Keep ~keep_sec of clips, evenly spaced through the (chronological) list."""
    total = sum(c.end - c.start for c in items)
    if keep_sec is None or total <= keep_sec:
        return items
    n = len(items)
    n_keep = max(1, round(n * keep_sec / total))
    return [items[i] for i in sorted({int(j * n / n_keep) for j in range(n_keep)})]


def plan_round(audio: np.ndarray, round_id: str, segments: list[dict], *, lo=3.0, hi=5.0,
               target=4.0, min_voiced=0.5, per_speaker_sec=None) -> list[Cut]:
    """segments: dicts with kind, speaker_id, start_sec, end_sec (+ anything to carry along)."""
    rms = frame_rms(audio)
    thresh = 0.1 * float(np.percentile(rms, 95)) if len(rms) else 0.0
    by_speaker: dict[str, list[Cut]] = {}
    for s in sorted(segments, key=lambda s: float(s["start_sec"])):
        if s["kind"] != "speaker":
            continue
        a, b = float(s["start_sec"]) + MARGIN, float(s["end_sec"]) - MARGIN
        for cs, ce in cut_section(rms, a, b, lo, hi, target, thresh, min_voiced):
            by_speaker.setdefault(s["speaker_id"], []).append(
                Cut(f"{round_id}_{int(round(cs * 1000)):08d}", cs, ce, s))
    cuts = [c for spk in sorted(by_speaker) for c in systematic(by_speaker[spk], per_speaker_sec)]
    return sorted(cuts, key=lambda c: c.start)


def write_clip(audio: np.ndarray, cut: Cut, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(audio[int(cut.start * SR): int(cut.end * SR)].tobytes())

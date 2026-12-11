"""DebateLens demo API: score raw 16 kHz PCM in sliding windows; serves the built web app."""
import os
import threading
from collections import deque
from functools import lru_cache
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles

from .scorers import EMOTIONS, SR, load_scorer, rms_db

DEFAULT_WIN, DEFAULT_HOP = 3.0, 1.0
MIN_SECONDS = 0.5
MAX_SECONDS = 20 * 60
SILENCE_DB = float(os.environ.get("DEMO_SILENCE_DB", "-45"))
DIST = Path(__file__).resolve().parent.parent / "web" / "dist"

app = FastAPI(title="DebateLens demo")


@lru_cache(maxsize=1)
def scorer():
    return load_scorer()


def spans(n: int, win: int, hop: int) -> list[tuple[int, int]]:
    """Windows of `win` samples every `hop`; short audio is one window; a tail of 0.5 s+ gets its own."""
    if n < MIN_SECONDS * SR:
        return []
    if n <= win:
        return [(0, n)]
    out = [(s, s + win) for s in range(0, n - win + 1, hop)]
    if n - out[-1][1] >= MIN_SECONDS * SR:  # tail worth its own window
        out.append((n - win, n))
    return out


class FairLock:
    """First come, first served. Taken once per window, so a long upload and several live mics
    take turns window by window instead of one request blocking the others until it finishes."""

    def __init__(self):
        self._cond = threading.Condition()
        self._queue = deque()

    def __enter__(self):
        me = object()
        with self._cond:
            self._queue.append(me)
            self._cond.wait_for(lambda: self._queue[0] is me)

    def __exit__(self, *exc):
        with self._cond:
            self._queue.popleft()
            self._cond.notify_all()


MODEL_TURN = FairLock()


def score_window(chunk: np.ndarray) -> dict:
    with MODEL_TURN:
        return scorer().score(chunk)


def score_audio(wav: np.ndarray, win_s: float, hop_s: float) -> list[dict]:
    rows = []
    for s, e in spans(len(wav), int(win_s * SR), int(hop_s * SR)):
        chunk = wav[s:e]
        db = rms_db(chunk)
        silent = db < SILENCE_DB
        rows.append({"start": round(s / SR, 3), "end": round(e / SR, 3), "rms_db": round(db, 1),
                     "silent": silent, "probs": None if silent else score_window(chunk)})
    return rows


@app.get("/api/info")
def info():
    s = scorer()
    return {"model": s.name, "emotions": EMOTIONS, "sample_rate": SR,
            "win": DEFAULT_WIN, "hop": DEFAULT_HOP, "fake": s.fake}


@app.post("/api/score")
async def score(request: Request, win: float = Query(DEFAULT_WIN, ge=1, le=10),
                hop: float = Query(DEFAULT_HOP, ge=0.25, le=10)):
    body = await request.body()
    if len(body) % 4:
        raise HTTPException(400, "body must be float32 PCM (length multiple of 4)")
    if len(body) > MAX_SECONDS * SR * 4:
        raise HTTPException(413, f"audio longer than {MAX_SECONDS // 60} min")
    wav = np.frombuffer(body, dtype="<f4").astype(np.float32)
    if not np.isfinite(wav).all():
        raise HTTPException(400, "audio contains NaN/inf")
    # In a worker thread, so a long upload doesn't stall the server for everyone else.
    windows = await run_in_threadpool(score_audio, wav, win, hop)
    return {"duration": round(len(wav) / SR, 3), "windows": windows}


if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="web")

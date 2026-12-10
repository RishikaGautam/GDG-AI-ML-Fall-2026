"""Emotion scorers: 16 kHz mono float32 window in, {ANG..SAD: prob} out."""
import json
import os
import sys
from pathlib import Path

import numpy as np

EMOTIONS = ["ANG", "DIS", "FEA", "HAP", "NEU", "SAD"]
SR = 16000
MODELS = Path(__file__).resolve().parent.parent / "models"

# emotion2vec+ labels -> our codes; "other", "surprised", "unknown" are dropped and the rest renormalized.
E2V_MAP = {"angry": "ANG", "disgusted": "DIS", "fearful": "FEA", "happy": "HAP", "neutral": "NEU", "sad": "SAD"}


def standardize(x: np.ndarray) -> np.ndarray:
    return (x - x.mean()) / (x.std() + 1e-5)


class Emotion2Vec:
    """emotion2vec+ base, ONNX export: backbone -> mean pool -> linear head."""

    name = "emotion2vec+ base (pretrained, not trained on our data)"
    fake = False

    def __init__(self, model_dir: Path = MODELS):
        import onnxruntime as ort

        onnx = model_dir / "emotion2vec_plus_base.onnx"
        if not onnx.exists():
            raise FileNotFoundError(f"{onnx} missing; run: python -m server.fetch_model")
        head = json.loads((model_dir / "emotion2vec_head.json").read_text())
        self.W = np.asarray(head["weight"], dtype=np.float32)
        self.b = np.asarray(head["bias"], dtype=np.float32)
        self.keep = [(i, E2V_MAP[l]) for i, l in enumerate(head["labels"]) if l in E2V_MAP]
        self.sess = ort.InferenceSession(str(onnx), providers=["CPUExecutionProvider"])
        self.input = self.sess.get_inputs()[0].name

    def score(self, wav: np.ndarray) -> dict:
        feats = self.sess.run(None, {self.input: standardize(wav)[None].astype(np.float32)})[0]
        logits = self.W @ feats[0].mean(axis=0) + self.b
        p = np.exp(logits - logits.max())
        kept = {code: float(p[i]) for i, code in self.keep}
        total = sum(kept.values())
        return {e: kept[e] / total for e in EMOTIONS}


class TylerCheckpoint:
    """Tyler's WavLM model (tyler/train.py output). Needs torch + transformers installed."""

    fake = False

    def __init__(self, ckpt: str):
        import torch
        import torch.nn.functional as F

        sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tyler"))
        from infer import load_model  # noqa: E402

        self.torch, self.F = torch, F
        self.model, self.meta = load_model(ckpt, torch.device("cpu"))
        self.T = self.meta.get("temperature", 1.0)
        self.name = f"Tyler's {self.meta['encoder']} (CREMA-D)"

    def score(self, wav: np.ndarray) -> dict:
        x = standardize(wav) if self.meta["normalize"] else wav
        t = self.torch.from_numpy(x.astype(np.float32))[None]
        with self.torch.no_grad():
            logits = self.model(t, self.torch.tensor([t.shape[1]]))[0]
        p = self.F.softmax(logits / self.T, dim=-1).tolist()
        probs = dict(zip(self.meta["emotions"], p))
        return {e: probs.get(e, 0.0) for e in EMOTIONS}


class Fake:
    """Deterministic stand-in for tests and UI work: louder = angrier. Clearly flagged as fake."""

    name = "FAKE scorer (loudness only)"
    fake = True

    def score(self, wav: np.ndarray) -> dict:
        loud = float(np.clip((rms_db(wav) + 40) / 30, 0, 1))
        raw = {"ANG": loud, "DIS": 0.05, "FEA": 0.05, "HAP": 0.1, "NEU": 1 - loud + 0.1, "SAD": 0.05}
        total = sum(raw.values())
        return {e: raw[e] / total for e in EMOTIONS}


def rms_db(wav: np.ndarray) -> float:
    return float(20 * np.log10(np.sqrt(np.mean(np.square(wav))) + 1e-9))


def load_scorer():
    """DEMO_SCORER=emotion2vec (default) | fake | tyler (with DEMO_CKPT=path/to/best.pt)."""
    kind = os.environ.get("DEMO_SCORER", "emotion2vec")
    if kind == "fake":
        return Fake()
    if kind == "tyler":
        return TylerCheckpoint(os.environ["DEMO_CKPT"])
    return Emotion2Vec()

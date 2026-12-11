"""Emotion scorers: 16 kHz mono float32 window in, {ANG..SAD: prob} out."""
import ast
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


# Softens the raw model, which is near 100% sure on most windows. On our 97 human-rated clips
# (Dec 10, `python -m server.calibrate`) the best fit was T=12, but that flattens every clip to
# ~10%+ per emotion; T=8 fits almost as well (CE 1.59 vs 1.53) and keeps clips distinct.
# A per-emotion bias was also tried and overfit (17% agreement on held-out debates).
DEFAULT_T = 8.0


def softmax(z: np.ndarray) -> np.ndarray:
    p = np.exp(z - z.max())
    return p / p.sum()


def standardize(x: np.ndarray) -> np.ndarray:
    return (x - x.mean()) / (x.std() + 1e-5)


class Emotion2Vec:
    """emotion2vec+ base, ONNX export: backbone -> mean pool -> linear head."""

    fake = False

    def __init__(self, model_dir: Path = MODELS, temperature: float | None = None):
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
        self.T = temperature or float(os.environ.get("DEMO_TEMPERATURE", DEFAULT_T))
        self.name = f"emotion2vec+ base (pretrained, softened T={self.T:g})"

    def logits(self, wav: np.ndarray) -> np.ndarray:
        """Logits for EMOTIONS, in order."""
        feats = self.sess.run(None, {self.input: standardize(wav)[None].astype(np.float32)})[0]
        z = self.W @ feats[0].mean(axis=0) + self.b
        kept = {code: z[i] for i, code in self.keep}
        return np.array([kept[e] for e in EMOTIONS])

    def score(self, wav: np.ndarray) -> dict:
        return dict(zip(EMOTIONS, softmax(self.logits(wav) / self.T).tolist()))


class TylerCheckpoint:
    """Our model: a checkpoint from tyler/train.py. Needs tyler/requirements.txt installed."""

    fake = False

    def __init__(self, ckpt: str, temperature: float | None = None):
        import torch

        sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tyler"))
        from infer import load_model  # noqa: E402

        self.torch = torch
        self.device = torch.device(os.environ.get("DEMO_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu"))
        self.model, self.meta = load_model(ckpt, self.device)
        if sorted(self.meta["emotions"]) != sorted(EMOTIONS):
            raise ValueError(f"checkpoint emotions {self.meta['emotions']} != {EMOTIONS}")
        self.order = [self.meta["emotions"].index(e) for e in EMOTIONS]
        env_T = os.environ.get("DEMO_TEMPERATURE")
        self.T = temperature or (float(env_T) if env_T else self.meta.get("temperature", 1.0))
        args = self.meta.get("args", {})
        args = args if isinstance(args, dict) else ({} if not args else ast.literal_eval(args))
        trained_on = "CREMA-D + debate clips" if args.get("init_ckpt") else "CREMA-D"
        self.name = f"GDG's {self.meta['encoder']} ({trained_on}, T={self.T:.2g})"

    def logits(self, wav: np.ndarray) -> np.ndarray:
        """Logits for EMOTIONS, in order."""
        x = standardize(wav) if self.meta["normalize"] else wav
        t = self.torch.from_numpy(x.astype(np.float32))[None].to(self.device)
        with self.torch.no_grad():
            z = self.model(t, self.torch.tensor([t.shape[1]], device=self.device))[0].float().cpu().numpy()
        return z[self.order]

    def score(self, wav: np.ndarray) -> dict:
        return dict(zip(EMOTIONS, softmax(self.logits(wav) / self.T).tolist()))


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

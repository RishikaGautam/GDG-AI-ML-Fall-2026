"""Shared fixtures. Env vars are set before annot.app is imported so its module-level
`app = create_app()` writes its DB to a temp dir, not the repo."""
import math
import os
import struct
import sys
import tempfile
import wave
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="annot-test-"))
os.environ["ANNOT_DB"] = str(_TMP / "module.db")
os.environ["ANNOT_DATA_DIR"] = str(_TMP / "data")
os.environ.pop("ANNOT_ADMIN_TOKEN", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from annot.app import create_app  # noqa: E402
from annot.config import Settings  # noqa: E402

HEADER = ("clip_id,debate_id,source_id,speech_id,speaker_id,side,start_sec,end_sec,"
          "audio_path,transcript,qc_status")


def make_wav(path: Path, seconds: float = 4.0, sr: int = 16000, channels: int = 1) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(seconds * sr)
    frames = bytearray()
    for i in range(n):
        s = struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / sr)))
        frames += s * channels
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(bytes(frames))
    return path


def row(cid, start=10.0, end=14.0, path=None, qc="approved", debate="D001",
        side="affirmative", transcript="secret words", speaker="S01"):
    path = path if path is not None else f"clips/{cid}.wav"
    return f"{cid},{debate},SRC001,SP001,{speaker},{side},{start},{end},{path},{transcript},{qc}"


def manifest(*rows) -> str:
    return "\n".join([HEADER, *rows]) + "\n"


@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    return d


@pytest.fixture
def make_app(tmp_path, data_dir):
    def _make(admin_token=None, **kw):
        s = Settings(db_path=tmp_path / "t.db", data_dir=data_dir, admin_token=admin_token, **kw)
        return create_app(s)
    return _make


@pytest.fixture
def client(make_app):
    with TestClient(make_app()) as c:
        yield c


@pytest.fixture
def seeded(client, data_dir):
    """Factory: n clips imported, annotators added, assignments made."""
    def _seed(n=4, annotators=("A01", "A02"), seed=0):
        rows = []
        for i in range(1, n + 1):
            cid = f"C{i:04d}"
            make_wav(data_dir / "clips" / f"{cid}.wav")
            rows.append(row(cid))
        r = client.post("/api/import-clips", content=manifest(*rows))
        assert r.status_code == 200 and r.json()["ok"], r.text
        r = client.post("/api/admin/annotators", json={"annotator_ids": list(annotators)})
        assert r.status_code == 200, r.text
        r = client.post("/api/admin/assign", json={"seed": seed})
        assert r.status_code == 200, r.text
        return client
    return _seed


def valid(cid, ann, primary="ANG", strength=4, secondary=None, **kw):
    return {"clip_id": cid, "annotator_id": ann, "primary_emotion": primary,
            "secondary_emotion": secondary, "strength": strength, "status": "valid", **kw}

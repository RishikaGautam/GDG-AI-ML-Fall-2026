import numpy as np
import pytest
from fastapi.testclient import TestClient

from server import app as appmod
from server.scorers import EMOTIONS, MODELS, SR, Emotion2Vec, Fake


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(appmod, "scorer", lambda: Fake())
    return TestClient(appmod.app)


def pcm(seconds, amp=0.1, seed=0):
    return np.random.default_rng(seed).normal(0, amp, int(seconds * SR)).astype("<f4").tobytes()


def test_info(client):
    r = client.get("/api/info").json()
    assert r["emotions"] == EMOTIONS and r["sample_rate"] == SR and r["fake"] is True


def test_windows_cover_audio(client):
    r = client.post("/api/score?win=3&hop=1", content=pcm(7.5)).json()
    assert r["duration"] == 7.5
    starts = [w["start"] for w in r["windows"]]
    assert starts == [0, 1, 2, 3, 4, 4.5]
    assert all(abs(sum(w["probs"].values()) - 1) < 1e-6 for w in r["windows"])


def test_short_and_tiny_audio(client):
    assert len(client.post("/api/score", content=pcm(2)).json()["windows"]) == 1
    assert client.post("/api/score", content=pcm(0.2)).json()["windows"] == []


def test_silence_is_not_neutral(client):
    w = client.post("/api/score", content=pcm(3, amp=1e-4)).json()["windows"][0]
    assert w["silent"] is True and w["probs"] is None


def test_bad_body(client):
    assert client.post("/api/score", content=b"abc").status_code == 400
    nan = np.full(SR, np.nan, dtype="<f4").tobytes()
    assert client.post("/api/score", content=nan).status_code == 400


@pytest.mark.skipif(not (MODELS / "emotion2vec_plus_base.onnx").exists(), reason="model not downloaded")
def test_emotion2vec_probs():
    p = Emotion2Vec().score(np.frombuffer(pcm(3), dtype="<f4"))
    assert set(p) == set(EMOTIONS) and abs(sum(p.values()) - 1) < 1e-5


@pytest.mark.skipif(not (MODELS / "emotion2vec_plus_base.onnx").exists(), reason="model not downloaded")
def test_temperature_softens():
    wav = np.frombuffer(pcm(3), dtype="<f4")
    sharp, soft = Emotion2Vec(temperature=1.0).score(wav), Emotion2Vec(temperature=8.0).score(wav)
    assert max(soft.values()) < max(sharp.values())

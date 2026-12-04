"""Speaker-turn marking API + pipeline/make_clips.py."""
import csv
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import make_wav

ROUNDS_HEADER = "round_id,source_id,title,audio_path,side_a,side_b\n"
PIPELINE = Path(__file__).resolve().parents[2] / "pipeline"


@pytest.fixture
def round_client(client, data_dir):
    make_wav(data_dir / "rounds" / "R001.wav", seconds=60)
    client.post("/api/admin/annotators", json={"annotator_ids": ["A01", "A02"]})
    rep = client.post("/api/admin/import-rounds",
                      content=ROUNDS_HEADER + "R001,SRC001,Round 1,rounds/R001.wav,Aff,Neg\n").json()
    assert rep["ok"], rep
    return client


def speakers(c, ann="A01"):
    d = c.put("/api/rounds/R001/speakers", json={"annotator_id": ann, "speakers": [
        {"label": "Aff 1", "side": "Aff"}, {"label": "Neg 1", "side": "Neg"}]})
    return d


def seg(c, sp, a, b, ann="A01", kind="speaker"):
    return c.post("/api/rounds/R001/segments", json={
        "annotator_id": ann, "kind": kind, "speaker_id": sp, "start_sec": a, "end_sec": b})


def test_import_rejects_bad_rows(client, data_dir):
    make_wav(data_dir / "rounds" / "stereo.wav", seconds=5, channels=2)
    rep = client.post("/api/admin/import-rounds", content=ROUNDS_HEADER
                      + "R9,SRC9,x,rounds/missing.wav,,\n"
                      + "R8,SRC8,x,rounds/stereo.wav,,\n"
                      + "bad/id,SRC7,x,rounds/stereo.wav,,\n").json()
    assert not rep["ok"]
    assert all(r["outcome"] == "rejected" for r in rep["rows"])


def test_rounds_never_expose_outcomes(round_client):
    d = round_client.get("/api/rounds/R001?annotator_id=A01").json()
    assert not {"winner_side", "outcome_type", "result_value"} & set(d)


def test_mark_flow_and_claiming(round_client):
    d = speakers(round_client).json()
    assert d["status"] == "in_progress" and d["claimed_by"] == "A01"
    s1, s2 = [s["speaker_id"] for s in d["speakers"]]
    assert (s1, s2) == ("R001-S1", "R001-S2")
    assert seg(round_client, s1, 0, 20).status_code == 201
    assert seg(round_client, s2, 15, 30).status_code == 409          # overlap
    assert seg(round_client, s2, 20, 30, ann="A02").status_code == 409  # claimed by A01
    assert seg(round_client, s2, 20, 70).status_code == 422          # past end
    assert seg(round_client, None, 20, 25, kind="crosstalk").status_code == 201
    assert seg(round_client, s1, 25, 30, kind="crosstalk").status_code == 422
    assert seg(round_client, "nope", 30, 35).status_code == 422
    lst = round_client.get("/api/rounds?annotator_id=A01").json()
    assert lst[0]["n_segments"] == 2 and lst[0]["marked_sec"] == 25


def test_edit_delete_and_speaker_removal(round_client):
    s1, s2 = [s["speaker_id"] for s in speakers(round_client).json()["speakers"]]
    d = seg(round_client, s1, 0, 10).json()
    sid = d["segments"][0]["id"]
    r = round_client.put(f"/api/rounds/R001/segments/{sid}", json={
        "annotator_id": "A01", "kind": "speaker", "speaker_id": s2, "start_sec": 1, "end_sec": 12})
    assert r.status_code == 200 and r.json()["segments"][0]["speaker_id"] == s2
    # can't delete a speaker that still has sections
    r = round_client.put("/api/rounds/R001/speakers", json={"annotator_id": "A01", "speakers": [
        {"speaker_id": s1, "label": "Aff 1"}]})
    assert r.status_code == 409
    assert round_client.delete(f"/api/rounds/R001/segments/{sid}?annotator_id=A01").status_code == 200
    r = round_client.put("/api/rounds/R001/speakers", json={"annotator_id": "A01", "speakers": [
        {"speaker_id": s1, "label": "Aff first"}, {"label": "Aff 2"}]})
    assert [s["speaker_id"] for s in r.json()["speakers"]] == ["R001-S1", "R001-S3"]


def test_done_reopen_release(round_client):
    s1 = speakers(round_client).json()["speakers"][0]["speaker_id"]
    assert round_client.post("/api/rounds/R001/done", json={"annotator_id": "A01"}).status_code == 422
    seg(round_client, s1, 0, 10)
    assert round_client.post("/api/rounds/R001/done", json={"annotator_id": "A01"}).json()["status"] == "done"
    assert seg(round_client, s1, 20, 30).status_code == 409  # done -> read-only
    assert round_client.post("/api/rounds/R001/reopen", json={"annotator_id": "A02"}).status_code == 403
    assert round_client.post("/api/rounds/R001/reopen", json={"annotator_id": "A01"}).status_code == 200
    round_client.post("/api/admin/rounds/R001/release")
    assert seg(round_client, s1, 20, 30, ann="A02").status_code == 201  # A02 can take over


def test_audio_range(round_client):
    r = round_client.get("/api/rounds/R001/audio?annotator_id=A01", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and len(r.content) == 100


def test_export_and_make_clips(round_client, data_dir, tmp_path):
    s1, s2 = [s["speaker_id"] for s in speakers(round_client).json()["speakers"]]
    seg(round_client, s1, 0, 25)
    seg(round_client, None, 25, 30, kind="crosstalk")
    seg(round_client, s2, 30, 59)
    done = round_client.post("/api/rounds/R001/done", json={"annotator_id": "A01"}).json()
    assert done["clips_made"] > 0  # "I'm done" cuts clips on the server
    server_ids = [c["clip_id"] for c in round_client.get(
        "/api/rounds/R001/clips?annotator_id=A01").json()]
    text = round_client.get("/api/export/speaker_segments.csv").text
    assert text.splitlines()[0] == ("round_id,source_id,segment_id,kind,speaker_id,speaker_label,"
                                    "side,start_sec,end_sec,annotator_id,round_status")
    (tmp_path / "segs.csv").write_text(text)
    (data_dir / "rounds.csv").write_text(ROUNDS_HEADER + "R001,SRC001,Round 1,rounds/R001.wav,Aff,Neg\n")
    subprocess.run([sys.executable, str(PIPELINE / "make_clips.py"), "--segments",
                    str(tmp_path / "segs.csv"), "--data_dir", str(data_dir)], check=True)
    rows = list(csv.DictReader(open(data_dir / "clips.csv")))
    assert rows and {r["speaker_id"] for r in rows} == {s1, s2}
    for r in rows:
        a, b = float(r["start_sec"]), float(r["end_sec"])
        assert 3.0 - 1e-6 <= b - a <= 5.0 + 1e-6
        assert not (25 < a < 30)  # nothing from the crosstalk section
    assert [r["clip_id"] for r in rows] == server_ids  # offline script == server cutting

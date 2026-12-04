import sqlite3

import pytest
from conftest import valid
from fastapi.testclient import TestClient

from annot.db import connect

FORBIDDEN = ["debate_id", "side", "source_id", "transcript", "speech_id", "affirmative",
             "D001", "SRC001", "secret words", "start_sec", "end_sec", "audio_path"]


def assigned(c, ann):
    return [q["clip_id"] for q in c.get("/api/assignments", params={"annotator_id": ann}).json()]


def unassigned_clip(c, ann):
    """With 3 annotators x 2 raters, each annotator misses some clip."""
    mine = set(assigned(c, ann))
    return next(f"C{i:04d}" for i in range(1, 100) if f"C{i:04d}" not in mine)


# ------------------------------------------------------------------ validation rules
def test_valid_submit(seeded):
    c = seeded()
    r = c.post("/api/annotations", json=valid("C0001", "A01", secondary="NEU", notes="hi"))
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["version"] == 1 and d["annotation_id"].startswith("AN")
    assert d["submitted_at"].endswith("Z") and d["secondary_emotion"] == "NEU"
    prog = c.get("/api/progress", params={"annotator_id": "A01"}).json()
    assert prog["complete"] == 1 and prog["assigned"] == 4


@pytest.mark.parametrize("drop", ["primary_emotion", "strength"])
def test_valid_requires_primary_and_strength(seeded, drop):
    c = seeded()
    body = valid("C0001", "A01")
    body[drop] = None
    assert c.post("/api/annotations", json=body).status_code == 422


def test_secondary_equal_primary_rejected(seeded):
    c = seeded()
    r = c.post("/api/annotations", json=valid("C0001", "A01", primary="ANG", secondary="ANG"))
    assert r.status_code == 422


def test_bad_emotion_code(seeded):
    c = seeded()
    assert c.post("/api/annotations", json=valid("C0001", "A01", primary="XYZ")).status_code == 422


@pytest.mark.parametrize("s", [0, 6, -1])
def test_strength_out_of_range(seeded, s):
    c = seeded()
    assert c.post("/api/annotations", json=valid("C0001", "A01", strength=s)).status_code == 422


def test_unusable_rules(seeded):
    c = seeded()
    base = {"clip_id": "C0001", "annotator_id": "A01", "status": "unusable"}
    assert c.post("/api/annotations", json=base).status_code == 422  # no reason
    assert c.post("/api/annotations", json={**base, "reason": "   "}).status_code == 422
    assert c.post("/api/annotations", json={**base, "reason": "noise",
                                            "primary_emotion": "ANG"}).status_code == 422
    assert c.post("/api/annotations", json={**base, "reason": "noise",
                                            "strength": 3}).status_code == 422
    r = c.post("/api/annotations", json={**base, "reason": "music only"})
    assert r.status_code == 201 and r.json()["primary_emotion"] is None


def test_uncertain_allows_partial(seeded):
    c = seeded()
    r = c.post("/api/annotations", json={"clip_id": "C0001", "annotator_id": "A01",
                                         "status": "uncertain", "primary_emotion": "SAD"})
    assert r.status_code == 201 and r.json()["strength"] is None
    r = c.post("/api/annotations", json={"clip_id": "C0002", "annotator_id": "A01",
                                         "status": "uncertain"})
    assert r.status_code == 201


def test_unassigned_clip_404(seeded):
    c = seeded(annotators=("A01", "A02", "A03"))
    cid = unassigned_clip(c, "A01")
    assert c.post("/api/annotations", json=valid(cid, "A01")).status_code == 404
    assert c.post("/api/annotations", json=valid("NOPE", "A01")).status_code == 404


def test_unknown_annotator_404(seeded):
    c = seeded()
    assert c.post("/api/annotations", json=valid("C0001", "ZZZ")).status_code == 404
    assert c.get("/api/assignments/next", params={"annotator_id": "ZZZ"}).status_code == 404
    assert c.post("/api/login", json={"annotator_id": "ZZZ"}).status_code == 404
    assert c.post("/api/login", json={"annotator_id": "A01"}).status_code == 200


def test_second_post_409(seeded):
    c = seeded()
    assert c.post("/api/annotations", json=valid("C0001", "A01")).status_code == 201
    assert c.post("/api/annotations", json=valid("C0001", "A01", primary="SAD")).status_code == 409


def test_put_creates_new_version(seeded, tmp_path):
    c = seeded()
    orig = c.post("/api/annotations", json=valid("C0001", "A01", primary="ANG", strength=4)).json()
    body = {"annotator_id": "A01", "status": "valid", "primary_emotion": "SAD", "strength": 2}
    r = c.put(f"/api/annotations/{orig['annotation_id']}", json=body)
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["version"] == 2 and new["annotation_id"] != orig["annotation_id"]
    assert new["clip_id"] == "C0001" and new["primary_emotion"] == "SAD"
    # Original row unchanged in DB and in full export.
    conn = connect(tmp_path / "t.db")
    rows = conn.execute("SELECT primary_emotion, strength, version FROM annotations "
                        "WHERE clip_id='C0001' AND annotator_id='A01' ORDER BY version").fetchall()
    conn.close()
    assert [tuple(x) for x in rows] == [("ANG", 4, 1), ("SAD", 2, 2)]
    # Revising from the original id again still bumps to v3.
    r3 = c.put(f"/api/annotations/{orig['annotation_id']}", json={**body, "strength": 3})
    assert r3.json()["version"] == 3
    # my_annotation shows latest.
    v = c.get("/api/clips/C0001", params={"annotator_id": "A01"}).json()
    assert v["my_annotation"]["version"] == 3


def test_put_by_other_annotator_403(seeded):
    c = seeded()
    orig = c.post("/api/annotations", json=valid("C0001", "A01")).json()
    body = {"annotator_id": "A02", "status": "valid", "primary_emotion": "SAD", "strength": 2}
    assert c.put(f"/api/annotations/{orig['annotation_id']}", json=body).status_code == 403


def test_put_unknown_id_404(seeded):
    c = seeded()
    body = {"annotator_id": "A01", "status": "valid", "primary_emotion": "SAD", "strength": 2}
    assert c.put("/api/annotations/AN99999", json=body).status_code == 404
    assert c.put("/api/annotations/garbage", json=body).status_code == 404


def test_put_validates_body(seeded):
    c = seeded()
    orig = c.post("/api/annotations", json=valid("C0001", "A01")).json()
    body = {"annotator_id": "A01", "status": "unusable"}
    assert c.put(f"/api/annotations/{orig['annotation_id']}", json=body).status_code == 422


def test_db_trigger_blocks_update_delete(seeded, tmp_path):
    c = seeded()
    c.post("/api/annotations", json=valid("C0001", "A01"))
    conn = sqlite3.connect(tmp_path / "t.db")
    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        conn.execute("UPDATE annotations SET strength = 1")
    with pytest.raises(sqlite3.DatabaseError, match="immutable"):
        conn.execute("DELETE FROM annotations")
    conn.close()


def test_notes_sanitized(seeded):
    c = seeded()
    r = c.post("/api/annotations", json=valid("C0001", "A01", notes="  a\x00b\x07c  " + "x" * 2000))
    n = r.json()["notes"]
    assert n.startswith("abc") and len(n) == 1000


# ------------------------------------------------------------------ no leakage
def test_no_leakage_in_clip_views(seeded):
    c = seeded()
    c.post("/api/annotations", json=valid("C0001", "A02", primary="HAP", notes="peer-note"))
    responses = [
        c.get("/api/assignments/next", params={"annotator_id": "A01"}),
        c.get("/api/clips/C0001", params={"annotator_id": "A01"}),
        c.get("/api/assignments", params={"annotator_id": "A01"}),
        c.get("/api/progress", params={"annotator_id": "A01"}),
    ]
    for r in responses:
        assert r.status_code == 200
        for bad in FORBIDDEN + ["HAP", "peer-note", "A02"]:
            assert bad not in r.text, (bad, r.text)
    view = responses[1].json()
    assert set(view) == {"clip_id", "speaker_id", "duration_sec", "audio_url", "queue_index",
                         "assignment_status", "my_annotation", "n_answers", "goal"}
    assert view["speaker_id"] is None and view["my_annotation"] is None
    nxt = responses[0].json()
    assert set(nxt) == {"done", "clip"} and set(nxt["clip"]) == set(view)


def test_speaker_shown_when_enabled(make_app, data_dir):
    from conftest import make_wav, manifest, row
    with TestClient(make_app(show_speaker_id=True)) as c:
        make_wav(data_dir / "clips/C0001.wav")
        c.post("/api/import-clips", content=manifest(row("C0001")))
        c.post("/api/admin/annotators", json={"annotator_ids": ["A01", "A02"]})
        c.post("/api/admin/assign", json={})
        assert c.get("/api/clips/C0001", params={"annotator_id": "A01"}).json()["speaker_id"] == "S01"


def test_audio_only_for_assigned(seeded):
    c = seeded(annotators=("A01", "A02", "A03"))
    mine = assigned(c, "A01")[0]
    r = c.get(f"/api/clips/{mine}/audio", params={"annotator_id": "A01"})
    assert r.status_code == 200 and r.content[:4] == b"RIFF"
    assert r.headers["content-type"].startswith("audio/wav")
    other = unassigned_clip(c, "A01")
    assert c.get(f"/api/clips/{other}/audio", params={"annotator_id": "A01"}).status_code == 404
    assert c.get(f"/api/clips/{other}", params={"annotator_id": "A01"}).status_code == 404
    assert c.get(f"/api/clips/{mine}/audio", params={"annotator_id": "ZZZ"}).status_code == 404


def test_audio_url_works(seeded):
    c = seeded()
    url = c.get("/api/assignments/next", params={"annotator_id": "A01"}).json()["clip"]["audio_url"]
    assert c.get(url).status_code == 200


# ------------------------------------------------------------------ skip / queue
def test_skip_moves_to_back(seeded):
    c = seeded(n=3)
    q = assigned(c, "A01")
    first = c.get("/api/assignments/next", params={"annotator_id": "A01"}).json()["clip"]["clip_id"]
    assert first == q[0]
    assert c.post("/api/assignments/skip", json={"annotator_id": "A01", "clip_id": first}).json()["ok"]
    q2 = c.get("/api/assignments", params={"annotator_id": "A01"}).json()
    assert q2[-1] == {"clip_id": first, "status": "skipped"}
    nxt = c.get("/api/assignments/next", params={"annotator_id": "A01"}).json()["clip"]
    assert nxt["clip_id"] == q[1]
    # Finish the pending ones; then skipped clip comes back.
    for cid in q[1:]:
        assert c.post("/api/annotations", json=valid(cid, "A01")).status_code == 201
    nxt = c.get("/api/assignments/next", params={"annotator_id": "A01"}).json()
    assert nxt["clip"]["clip_id"] == first and nxt["clip"]["assignment_status"] == "skipped"
    c.post("/api/annotations", json=valid(first, "A01"))
    assert c.get("/api/assignments/next", params={"annotator_id": "A01"}).json() == {
        "done": True, "clip": None}


def test_pending_before_skipped_even_if_skipped_earlier_in_queue(seeded):
    c = seeded(n=3)
    q = assigned(c, "A01")
    c.post("/api/assignments/skip", json={"annotator_id": "A01", "clip_id": q[0]})
    c.post("/api/assignments/skip", json={"annotator_id": "A01", "clip_id": q[1]})
    assert c.get("/api/assignments/next", params={"annotator_id": "A01"}).json()["clip"]["clip_id"] == q[2]


def test_skip_complete_409_and_unassigned_404(seeded):
    c = seeded(annotators=("A01", "A02", "A03"))
    mine = assigned(c, "A01")[0]
    c.post("/api/annotations", json=valid(mine, "A01"))
    assert c.post("/api/assignments/skip", json={"annotator_id": "A01", "clip_id": mine}).status_code == 409
    other = unassigned_clip(c, "A01")
    assert c.post("/api/assignments/skip", json={"annotator_id": "A01", "clip_id": other}).status_code == 404


# ------------------------------------------------------------------ persistence
def test_persists_across_app_restart(seeded, make_app):
    c = seeded()
    a = c.post("/api/annotations", json=valid("C0001", "A01", primary="FEA", strength=5)).json()
    with TestClient(make_app()) as c2:
        v = c2.get("/api/clips/C0001", params={"annotator_id": "A01"}).json()
        assert v["my_annotation"] == a
        assert v["assignment_status"] == "complete"
        csv = c2.get("/api/export/annotations.csv").text
        assert "C0001,A01,FEA,,5,valid" in csv

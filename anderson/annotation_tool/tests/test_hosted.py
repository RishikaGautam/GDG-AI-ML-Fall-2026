"""Hosted mode: access-code sign-in, Add-a-recording form, auto clip cutting + review."""
import pytest
from fastapi.testclient import TestClient

from annot import auth
from annot.app import create_app
from annot.config import Settings
from annot.db import connect
from conftest import make_wav


@pytest.fixture
def hosted(tmp_path, data_dir):
    s = Settings(db_path=tmp_path / "t.db", data_dir=data_dir, admin_token=None,
                 auth_required=True, run_jobs_inline=True)
    app = create_app(s)
    conn = connect(s.db_path)
    codes = {name: auth.add_person(conn, name, role)
             for name, role in [("Admin", "admin"), ("Rae", "rater"), ("Sam", "rater"), ("Kai", "rater")]}
    conn.close()

    def client_for(name=None):
        c = TestClient(app)
        if name:
            r = c.post("/api/login", json={"code": codes[name][1]})
            assert r.status_code == 200, r.text
        return c
    return client_for, codes, s


def test_code_login_and_session(hosted):
    client_for, codes, _ = hosted
    anon = client_for()
    assert anon.get("/api/me").json() == {"auth_required": True, "user": None}
    assert anon.get("/api/progress?annotator_id=A02").status_code == 401
    assert anon.post("/api/login", json={"code": "wrong-code-xx-10"}).status_code == 401
    rae = client_for("Rae")
    me = rae.get("/api/me").json()["user"]
    assert me["name"] == "Rae" and me["role"] == "rater"
    # codes are case/whitespace-insensitive
    assert anon.post("/api/login", json={"code": "  " + codes["Sam"][1].upper()}).status_code == 200
    rae.post("/api/logout")
    assert rae.get("/api/progress?annotator_id=A02").status_code == 401


def test_cannot_act_as_someone_else(hosted):
    client_for, codes, _ = hosted
    rae = client_for("Rae")
    rae_id, sam_id = codes["Rae"][0], codes["Sam"][0]
    assert rae.get(f"/api/progress?annotator_id={rae_id}").status_code == 200
    assert rae.get(f"/api/progress?annotator_id={sam_id}").status_code == 403
    r = rae.post("/api/assignments/skip", json={"annotator_id": sam_id, "clip_id": "x"})
    assert r.status_code == 403


def test_admin_only_routes(hosted):
    client_for, _, _ = hosted
    assert client_for("Rae").get("/api/admin/people").status_code == 403
    assert client_for("Rae").get("/api/export/labels.csv").status_code == 403
    # clips zip is open to anyone signed in (409 = no clips yet), not to strangers
    assert client_for("Rae").get("/api/export/training_data.zip").status_code == 409
    assert client_for().get("/api/export/training_data.zip").status_code == 401
    people = client_for("Admin").get("/api/admin/people").json()
    assert {p["name"] for p in people} == {"Admin", "Rae", "Sam", "Kai"}
    assert all("code_hash" not in p for p in people)


def test_add_person_reset_and_deactivate(hosted):
    client_for, codes, _ = hosted
    adm = client_for("Admin")
    new = adm.post("/api/admin/people", json={"name": "Lee"}).json()
    assert new["annotator_id"] == "A05" and new["code"].count("-") == 3
    lee = TestClient(adm.app)
    assert lee.post("/api/login", json={"code": new["code"]}).status_code == 200
    code2 = adm.post("/api/admin/people/A05/reset-code").json()["code"]
    assert lee.get("/api/progress?annotator_id=A05").status_code == 401  # old session dropped
    assert lee.post("/api/login", json={"code": new["code"]}).status_code == 401
    assert lee.post("/api/login", json={"code": code2}).status_code == 200
    adm.post("/api/admin/people/A05/active", json={"active": False})
    assert lee.get("/api/progress?annotator_id=A05").status_code == 401


def test_login_rate_limit(hosted):
    client_for, _, _ = hosted
    c = client_for()
    for _ in range(auth.MAX_FAILURES):
        c.post("/api/login", json={"code": "nope"})
    assert c.post("/api/login", json={"code": "nope"}).status_code == 429


def add_upload(c, data_dir, permission="granted", **extra):
    wav = make_wav(data_dir / "upload_src.wav", seconds=60)
    form = {"title": "Practice", "license_permission": permission, "side_a": "Aff", "side_b": "Neg",
            **extra}
    with open(wav, "rb") as f:
        return c.post("/api/recordings", data=form, files={"file": ("round.mp3", f, "audio/mpeg")})


def test_upload_recording_becomes_round(hosted, data_dir):
    client_for, _, _ = hosted
    rae = client_for("Rae")
    r = add_upload(rae, data_dir)
    assert r.status_code == 201, r.text
    rec = rae.get("/api/recordings").json()[0]
    assert rec["status"] == "ready" and rec["round_id"] == "D001"
    rounds = rae.get(f"/api/rounds?annotator_id=A02").json()
    assert rounds[0]["round_id"] == "D001" and rounds[0]["duration_sec"] == pytest.approx(60, abs=0.1)
    # outcomes are never exposed to annotator endpoints
    detail = rae.get("/api/rounds/D001?annotator_id=A02").json()
    assert "winner_side" not in detail


def test_recording_validation_and_permission_gate(hosted, data_dir):
    client_for, _, _ = hosted
    rae, adm = client_for("Rae"), client_for("Admin")
    assert rae.post("/api/recordings", data={"title": "x", "license_permission": "granted"}).status_code == 422
    assert rae.post("/api/recordings", data={"title": "x"},
                    files={"file": ("a.wav", b"x", "audio/wav")}).status_code == 422  # MP3 only
    assert rae.post("/api/recordings", data={"title": "x", "source_url": "https://e.com/a.mp3"}).status_code == 422
    assert add_upload(rae, data_dir, outcome_type="unknown", winner_side="Aff").status_code == 422
    assert add_upload(rae, data_dir, outcome_type="official_judge_decision",
                      winner_side="Someone").status_code == 422
    r = add_upload(rae, data_dir, permission="permission_pending")
    assert r.json()["status"] == "needs_permission"
    assert rae.get("/api/rounds?annotator_id=A02").json() == []
    adm.post(f"/api/admin/recordings/{r.json()['id']}/permission",
             json={"license_permission": "granted", "access_notes": "email 3 Dec"})
    assert rae.get("/api/recordings").json()[0]["status"] == "ready"
    debates = adm.get("/api/export/debates.csv").text
    assert debates.splitlines()[0].startswith("debate_id,source_id,side_a,side_b,outcome_type")


def test_bad_file_fails_cleanly(hosted, data_dir):
    client_for, _, _ = hosted
    rae = client_for("Rae")
    bad = data_dir / "bad.mp3"
    bad.write_bytes(b"not audio")
    with open(bad, "rb") as f:
        r = rae.post("/api/recordings", data={"title": "x", "license_permission": "granted"},
                     files={"file": ("bad.mp3", f, "audio/mpeg")})
    assert r.status_code == 201
    rec = rae.get("/api/recordings").json()[0]
    assert rec["status"] == "failed" and rec["error"]


def mark_round(c, aid):
    d = c.put("/api/rounds/D001/speakers", json={"annotator_id": aid, "speakers": [
        {"label": "Aff 1", "side": "Aff"}, {"label": "Neg 1", "side": "Neg"}]}).json()
    s1, s2 = [s["speaker_id"] for s in d["speakers"]]
    for sp, a, b in [(s1, 0, 25), (s2, 30, 58)]:
        assert c.post("/api/rounds/D001/segments", json={
            "annotator_id": aid, "kind": "speaker", "speaker_id": sp, "start_sec": a,
            "end_sec": b}).status_code == 201
    return c.post("/api/rounds/D001/done", json={"annotator_id": aid}).json()


def test_done_cuts_clips_review_and_hand_out(hosted, data_dir):
    client_for, codes, _ = hosted
    rae, sam = client_for("Rae"), client_for("Sam")
    add_upload(rae, data_dir)
    done = mark_round(rae, "A02")
    assert done["clips_made"] > 0
    clips = rae.get("/api/rounds/D001/clips?annotator_id=A02").json()
    assert all(c["qc_status"] == "pending" for c in clips)
    assert sam.get("/api/rounds/D001/clips?annotator_id=A03").status_code == 403
    # marker can play pending clips; others can't
    assert rae.get(clips[0]["audio_url"]).status_code == 200
    assert sam.get(f"/api/clips/{clips[0]['clip_id']}/audio?annotator_id=A03").status_code == 404
    # pending clips are never handed out
    assert sam.get("/api/progress?annotator_id=A03").json()["assigned"] == 0
    decisions = [{"clip_id": c["clip_id"], "qc_status": "approved"} for c in clips[1:]]
    decisions.append({"clip_id": clips[0]["clip_id"], "qc_status": "rejected", "reason": "noise"})
    r = rae.post("/api/rounds/D001/clips/review", json={"annotator_id": "A02", "decisions": decisions})
    assert r.status_code == 200
    # open to everyone, the marker included; thrown-out clips to nobody
    for c, a in ((rae, "A02"), (sam, "A03")):
        assert c.get(f"/api/progress?annotator_id={a}").json()["assigned"] == len(clips) - 1
    assert submit(sam, "A03", clips[0]["clip_id"]).status_code == 404
    # labels only cover kept clips
    labels = client_for("Admin").get("/api/export/labels.csv").text.splitlines()
    assert len(labels) - 1 == len(clips) - 1
    # unrated clips can still be un-kept; rated ones are locked
    un = {"annotator_id": "A02", "decisions": [{"clip_id": clips[2]["clip_id"], "qc_status": "rejected"}]}
    assert rae.post("/api/rounds/D001/clips/review", json=un).status_code == 200
    assert submit(sam, "A03", clips[2]["clip_id"]).status_code == 404
    assert submit(sam, "A03", clips[1]["clip_id"]).status_code == 201
    r = rae.post("/api/rounds/D001/clips/review", json={"annotator_id": "A02", "decisions": [
        {"clip_id": clips[1]["clip_id"], "qc_status": "rejected"}]})
    assert r.status_code == 409
    assert rae.post("/api/rounds/D001/make-clips", json={"annotator_id": "A02"}).status_code == 409


def test_recut_before_hand_out(hosted, data_dir):
    client_for, _, _ = hosted
    rae = client_for("Rae")
    add_upload(rae, data_dir)
    n = mark_round(rae, "A02")["clips_made"]
    r = rae.post("/api/rounds/D001/make-clips", json={"annotator_id": "A02"})
    assert r.status_code == 200 and r.json()["clips"] == n


def setup_sent(client_for, data_dir):
    rae = client_for("Rae")
    add_upload(rae, data_dir)
    mark_round(rae, "A02")
    ids = [c["clip_id"] for c in rae.get("/api/rounds/D001/clips?annotator_id=A02").json()]
    return rae, ids, [{"clip_id": i, "qc_status": "approved"} for i in ids]


def rows(client_for):
    text = client_for("Admin").get("/api/export/assignment_status.csv").text.splitlines()[1:]
    return [r.split(",") for r in text]


def submit(c, aid, cid):
    return c.post("/api/annotations", json={"annotator_id": aid, "clip_id": cid, "status": "valid",
                                            "primary_emotion": "ANG", "strength": 3})


def test_results_grouped_open_and_editable(hosted, data_dir):
    import csv
    import io
    client_for, _, _ = hosted
    rae, ids, dec = setup_sent(client_for, data_dir)
    rae.post("/api/rounds/D001/clips/review", json={"annotator_id": "A02", "decisions": dec})
    assert client_for().get("/api/results").status_code == 401
    sam, kai = client_for("Sam"), client_for("Kai")
    submit(sam, "A03", ids[0])
    raw = client_for("Admin").get("/api/export/labels.csv").text

    def deb():
        return rae.get("/api/results").json()["debates"][0]

    def table():
        return list(csv.DictReader(io.StringIO(rae.get("/api/results.csv").text)))
    d = deb()
    assert d["debate_id"] == "D001" and sum(len(s["clips"]) for s in d["speakers"]) == len(ids)
    assert "A03" not in rae.get("/api/results").text  # raters stay unnamed

    # can't act as someone else
    url = f"/api/results/clips/{ids[0]}"
    assert sam.put(url, json={"annotator_id": "A02", "removed": True}).status_code == 403
    # anyone can change or remove a result; raw labels don't change
    assert kai.put(url, json={"annotator_id": "A04", "emotion": "SAD", "strength": 5}).status_code == 200
    row = next(r for r in table() if r["clip_id"] == ids[0])
    assert (row["final_emotion"], row["rater_emotion"], row["edited_by"]) == ("SAD", "ANG", "A04")
    assert kai.put(url, json={"annotator_id": "A04", "removed": True, "emotion": "SAD"}).status_code == 200
    assert ids[0] not in [r["clip_id"] for r in table()]
    assert client_for("Admin").get("/api/export/labels.csv").text == raw
    assert kai.put(url, json={"annotator_id": "A04"}).status_code == 200
    assert next(r for r in table() if r["clip_id"] == ids[0])["final_emotion"] == "ANG"

    # verdict, with swapped side names carried to speakers
    sp = d["speakers"][0]
    body = {"annotator_id": "A04", "side_a": d["side_b"], "side_b": d["side_a"], "winner": "a"}
    u = "/api/results/debates/D001"
    assert kai.put(u, json=body).status_code == 422  # must say how it was decided
    body["outcome_type"] = "official_judge_decision"
    assert kai.put(u, json={**body, "result_source_url": "javascript:x"}).status_code == 422
    assert kai.put(u, json=body).status_code == 200
    new = deb()
    assert new["winner"] == d["side_b"]
    flip = {d["side_a"]: d["side_b"], d["side_b"]: d["side_a"]}
    got = next(s for s in new["speakers"] if s["speaker_id"] == sp["speaker_id"])
    assert got["side"] == flip[sp["side"]] and got["result"] == ("won" if got["side"] == new["winner"] else "lost")
    assert sam.put(f"{u}/speakers/{sp['speaker_id']}", json={
        "annotator_id": "A03", "label": "Jo", "side": new["side_a"]}).status_code == 200
    r = next(r for r in table() if r["speaker_id"] == sp["speaker_id"])
    assert (r["speaker"], r["speaker_result"], r["winner"]) == ("Jo", "won", new["side_a"])
    # rating screens still never show the verdict
    for path in (f"/api/clips/{ids[0]}", "/api/assignments/next", "/api/all-clips"):
        t = sam.get(f"{path}?annotator_id=A03").text
        assert "winner" not in t and "ANG" not in t.replace('"primary_emotion":"ANG"', "")


def test_anyone_can_delete_and_restore_recording(hosted, data_dir):
    client_for, _, _ = hosted
    rae, ids, dec = setup_sent(client_for, data_dir)
    rae.post("/api/rounds/D001/clips/review", json={"annotator_id": "A02", "decisions": dec})
    sam, kai, adm = client_for("Sam"), client_for("Kai"), client_for("Admin")
    ann = submit(sam, "A03", ids[0]).json()
    labels, raw = (adm.get(f"/api/export/{n}.csv").text for n in ("labels", "annotations"))
    rec = kai.get("/api/recordings").json()[0]
    assert rec["n_clips"] == len(ids) and rec["n_ratings"] == 1
    url = f"/api/recordings/{rec['id']}"
    assert client_for().post(f"{url}/delete", json={"annotator_id": "A04"}).status_code == 401
    assert kai.post(f"{url}/delete", json={"annotator_id": "A03"}).status_code == 403
    for _ in range(2):  # repeating is harmless
        assert kai.post(f"{url}/delete", json={"annotator_id": "A04"}).status_code == 200
    # gone everywhere
    assert sam.get("/api/rounds?annotator_id=A03").json() == []
    assert rae.get("/api/rounds/D001?annotator_id=A02").status_code == 404
    assert rae.get("/api/rounds/D001/clips?annotator_id=A02").status_code == 404
    assert adm.post("/api/rounds/D001/make-clips", json={"annotator_id": "A01"}).status_code == 404
    assert sam.get("/api/progress?annotator_id=A03").json()["assigned"] == 0
    assert sam.get("/api/assignments/next?annotator_id=A03").json()["done"] is True
    assert sam.get("/api/all-clips?annotator_id=A03").json() == []
    for c, a in ((sam, "A03"), (rae, "A02"), (adm, "A01")):
        assert c.get(f"/api/clips/{ids[0]}/audio?annotator_id={a}").status_code == 404
    assert submit(kai, "A04", ids[1]).status_code == 404
    assert sam.put(f"/api/annotations/{ann['annotation_id']}", json={
        "annotator_id": "A03", "status": "valid", "primary_emotion": "SAD", "strength": 2}).status_code == 404
    assert sam.get("/api/results").json()["debates"] == []
    for n in ("labels", "annotations", "debates", "sources", "speaker_segments", "assignment_status"):
        assert len(adm.get(f"/api/export/{n}.csv").text.splitlines()) == 1, n
    assert adm.get("/api/export/training_data.zip").status_code == 409
    # a different person brings it all back
    assert sam.post(f"{url}/restore", json={"annotator_id": "A03"}).status_code == 200
    assert adm.get("/api/export/labels.csv").text == labels
    assert adm.get("/api/export/annotations.csv").text == raw
    assert sam.get("/api/progress?annotator_id=A03").json()["complete"] == 1


def test_training_zip(hosted, data_dir):
    import csv
    import io
    import zipfile
    client_for, _, _ = hosted
    adm = client_for("Admin")
    rae, ids, dec = setup_sent(client_for, data_dir)
    rae.post("/api/rounds/D001/clips/review", json={"annotator_id": "A02", "decisions": dec})
    url = "/api/export/training_data.zip"
    r = rae.get(url)  # open to raters too; all kept clips even before any rating
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.content))
    every = list(csv.DictReader(io.StringIO(z.read("all_clips.csv").decode())))
    assert sorted(e["clip"] for e in every) == sorted(ids) and not any(e["rated"] for e in every)
    assert len(z.read("debate_table.csv").decode().splitlines()) == 1
    mine = [r[0] for r in rows(client_for) if r[1] == "A03"][:2]
    for cid in mine:
        submit(client_for("Sam"), "A03", cid)
    r = rae.get(url)
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.content))
    table = list(csv.DictReader(io.StringIO(z.read("debate_table.csv").decode())))
    assert sorted(t["clip"] for t in table) == sorted(mine)
    for t in table:
        assert z.read(t["path"])[:4] == b"RIFF"
        assert t["actor"].startswith("D001-S") and t["intended"] == "ANG" and t["p_ANG"] == "1"
    assert "winner" not in z.read("debate_table.csv").decode()
    every = list(csv.DictReader(io.StringIO(z.read("all_clips.csv").decode())))
    assert len(every) == len(ids) and sorted(e["clip"] for e in every if e["rated"]) == sorted(mine)
    assert len(z.read("labels.csv").decode().splitlines()) - 1 == len(ids)

import csv
import io

import pytest
from conftest import valid
from fastapi.testclient import TestClient

from annot.aggregate import (LABEL_HEADERS, aggregate_clip, emotion_vector, fmt, to_csv)
from annot.config import EMOTIONS

SPEC_ANN_HEADER = ("annotation_id,clip_id,annotator_id,primary_emotion,secondary_emotion,"
                   "strength,status,reason,notes,submitted_at,version")
SPEC_LABEL_HEADER = ("clip_id,n_assigned,n_valid_raters,n_uncertain,n_unusable,p_ANG,p_DIS,"
                     "p_FEA,p_HAP,p_NEU,p_SAD,consensus_emotion,mean_strength,strength_n,"
                     "agreement_flag")
SPEC_ASSIGN_HEADER = "clip_id,annotator_id,assignment_status"
SPEC_LABEL_ROW = "C0001,2,2,0,0,0.8333,0,0,0,0.1667,0,ANG,3.5,2,ok"


def A(primary=None, strength=None, status="valid", secondary=None):
    return {"primary_emotion": primary, "secondary_emotion": secondary,
            "strength": strength, "status": status}


def label_line(row):
    return to_csv([row], LABEL_HEADERS).splitlines()[1]


# ------------------------------------------------------------------ pure
def test_spec_example():
    row, reasons = aggregate_clip("C0001", 2, [A("ANG", 4, secondary="NEU"), A("ANG", 3)])
    assert row["p_ANG"] == pytest.approx(5 / 6) and row["p_NEU"] == pytest.approx(1 / 6)
    assert all(row[f"p_{e}"] == 0 for e in ("DIS", "FEA", "HAP", "SAD"))
    assert row["consensus_emotion"] == "ANG"
    assert row["mean_strength"] == 3.5 and row["strength_n"] == 2
    assert row["agreement_flag"] == "ok" and reasons == []
    assert label_line(row) == SPEC_LABEL_ROW


def test_emotion_vector():
    assert emotion_vector("ANG", None)["ANG"] == 1.0
    v = emotion_vector("HAP", "SAD")
    assert v["HAP"] == pytest.approx(2 / 3) and v["SAD"] == pytest.approx(1 / 3)
    assert sum(v.values()) == pytest.approx(1)


def test_disagreement_review():
    row, reasons = aggregate_clip("C", 2, [A("ANG", 3), A("SAD", 3)])
    assert row["agreement_flag"] == "review"
    assert any("disagree" in r for r in reasons)
    assert row["consensus_emotion"] == ""  # 0.5/0.5 tie


def test_disagreement_without_tie():
    row, reasons = aggregate_clip("C", 3, [A("ANG", 3), A("ANG", 3), A("SAD", 3)])
    assert row["consensus_emotion"] == "ANG" and row["agreement_flag"] == "review"
    assert any("disagree" in r for r in reasons)


def test_spread_review():
    row, reasons = aggregate_clip("C", 2, [A("ANG", 2), A("ANG", 4)])
    assert row["agreement_flag"] == "review" and any("spread" in r for r in reasons)
    row, _ = aggregate_clip("C", 2, [A("ANG", 3), A("ANG", 4)])
    assert row["agreement_flag"] == "ok"


def test_tie_blank_consensus():
    row, reasons = aggregate_clip("C", 2, [A("ANG", 3, secondary="NEU"), A("NEU", 3, secondary="ANG")])
    assert row["p_ANG"] == pytest.approx(0.5) and row["p_NEU"] == pytest.approx(0.5)
    assert row["consensus_emotion"] == "" and "tied consensus" in reasons


def test_uncertain_unusable_excluded():
    anns = [A("ANG", 4), A("SAD", 1, status="uncertain"), A(status="unusable"), A("ANG", 4)]
    row, _ = aggregate_clip("C", 4, anns)
    assert row["n_valid_raters"] == 2 and row["n_uncertain"] == 1 and row["n_unusable"] == 1
    assert row["p_ANG"] == 1.0 and row["p_SAD"] == 0
    assert row["mean_strength"] == 4 and row["strength_n"] == 2
    assert row["agreement_flag"] == "ok"


def test_no_valid_blank_not_zero():
    row, reasons = aggregate_clip("C0009", 2, [A(status="unusable"), A("ANG", status="uncertain")])
    assert all(row[f"p_{e}"] is None for e in EMOTIONS)
    assert row["mean_strength"] is None and row["consensus_emotion"] == ""
    assert row["agreement_flag"] == "review"
    assert label_line(row) == "C0009,2,0,1,1,,,,,,,,,0,review"


def test_single_valid_review():
    row, reasons = aggregate_clip("C", 2, [A("ANG", 3)])
    assert row["agreement_flag"] == "review" and any("only 1" in r for r in reasons)


@pytest.mark.parametrize("anns", [
    [A("ANG", 3, secondary="NEU"), A("HAP", 2, secondary="SAD"), A("FEA", 5)],
    [A("DIS", 1, secondary="FEA")] * 7,
    [A(e, 3, secondary=EMOTIONS[(i + 1) % 6]) for i, e in enumerate(EMOTIONS)],
])
def test_probabilities_sum_to_one(anns):
    row, _ = aggregate_clip("C", len(anns), anns)
    assert sum(row[f"p_{e}"] for e in EMOTIONS) == pytest.approx(1)


def test_fmt():
    assert fmt(None) == "" and fmt(0.0) == "0" and fmt(1.0) == "1"
    assert fmt(2 / 3) == "0.6667" and fmt(3.5) == "3.5" and fmt(7) == "7"


def test_formula_injection_guard():
    out = to_csv([{"notes": "=HYPERLINK(1)", "reason": "+x", "clip_id": "=C"}],
                 ["clip_id", "reason", "notes"])
    line = out.splitlines()[1]
    assert line == "=C,'+x,'=HYPERLINK(1)"


# ------------------------------------------------------------------ via export endpoints
def export(c, name):
    r = c.get(f"/api/export/{name}")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    return r.text


def test_export_spec_example(seeded):
    c = seeded(n=2)
    c.post("/api/annotations", json=valid("C0001", "A01", primary="ANG", secondary="NEU", strength=4))
    c.post("/api/annotations", json=valid("C0001", "A02", primary="ANG", strength=3))
    labels = export(c, "labels.csv").splitlines()
    assert labels[0] == SPEC_LABEL_HEADER
    assert labels[1] == SPEC_LABEL_ROW
    assert labels[2] == "C0002,2,0,0,0,,,,,,,,,0,review"

    ann = export(c, "annotations.csv").splitlines()
    assert ann[0] == SPEC_ANN_HEADER
    rows = list(csv.DictReader(io.StringIO("\n".join(ann))))
    assert [(r["annotator_id"], r["primary_emotion"], r["secondary_emotion"], r["strength"],
             r["status"], r["version"]) for r in rows] == [
        ("A01", "ANG", "NEU", "4", "valid", "1"), ("A02", "ANG", "", "3", "valid", "1")]
    assert all(r["annotation_id"].startswith("AN") and r["submitted_at"].endswith("Z") for r in rows)

    st = export(c, "assignment_status.csv").splitlines()
    assert st[0] == SPEC_ASSIGN_HEADER
    assert st[1:] == ["C0001,A01,complete", "C0001,A02,complete",
                      "C0002,A01,pending", "C0002,A02,pending"]


def test_export_only_latest_version_counts(seeded):
    c = seeded(n=1)
    a = c.post("/api/annotations", json=valid("C0001", "A01", primary="SAD", strength=1)).json()
    c.post("/api/annotations", json=valid("C0001", "A02", primary="ANG", strength=4))
    c.put(f"/api/annotations/{a['annotation_id']}",
          json={"annotator_id": "A01", "status": "valid", "primary_emotion": "ANG", "strength": 4})
    labels = export(c, "labels.csv").splitlines()
    assert labels[1] == "C0001,2,2,0,0,1,0,0,0,0,0,ANG,4,2,ok"
    full = export(c, "annotations.csv").splitlines()
    assert len(full) == 4  # header + 3 rows (history kept)
    latest = c.get("/api/export/annotations.csv", params={"latest_only": True}).text.splitlines()
    assert len(latest) == 3 and not any(",SAD," in line for line in latest)


def test_export_uncertain_unusable(seeded):
    c = seeded(n=1)
    c.post("/api/annotations", json={"clip_id": "C0001", "annotator_id": "A01",
                                     "status": "unusable", "reason": "=cmd|' /C calc'!A0"})
    c.post("/api/annotations", json={"clip_id": "C0001", "annotator_id": "A02",
                                     "status": "uncertain", "primary_emotion": "HAP",
                                     "notes": "=SUM(A1)"})
    labels = export(c, "labels.csv").splitlines()
    assert labels[1] == "C0001,2,0,1,1,,,,,,,,,0,review"
    rows = list(csv.DictReader(io.StringIO(export(c, "annotations.csv"))))
    assert rows[0]["reason"].startswith("'=") and rows[1]["notes"] == "'=SUM(A1)"


def test_export_deterministic_sorted(seeded):
    c = seeded(n=5, annotators=("A03", "A01", "A02"))
    # submit in scrambled order
    pairs = []
    for ann in ("A03", "A01", "A02"):
        for item in c.get("/api/assignments", params={"annotator_id": ann}).json():
            pairs.append((item["clip_id"], ann))
    for cid, ann in reversed(pairs):
        c.post("/api/annotations", json=valid(cid, ann, primary="NEU", strength=3))
    outs = {name: export(c, name) for name in ("labels.csv", "annotations.csv",
                                                "assignment_status.csv")}
    for name, text in outs.items():
        assert export(c, name) == text
    lab = [l.split(",")[0] for l in outs["labels.csv"].splitlines()[1:]]
    assert lab == sorted(lab) == [f"C000{i}" for i in range(1, 6)]
    ann = list(csv.DictReader(io.StringIO(outs["annotations.csv"])))
    keys = [(r["clip_id"], r["annotator_id"], int(r["version"])) for r in ann]
    assert keys == sorted(keys) and len(keys) == 10
    st = [tuple(l.split(",")[:2]) for l in outs["assignment_status.csv"].splitlines()[1:]]
    assert st == sorted(st)


# ------------------------------------------------------------------ admin token
ADMIN_ROUTES = [
    ("get", "/api/admin/annotators", None),
    ("get", "/api/admin/coverage", None),
    ("post", "/api/admin/assign", {}),
    ("get", "/api/export/annotations.csv", None),
    ("get", "/api/export/labels.csv", None),
    ("get", "/api/export/assignment_status.csv", None),
]


def test_admin_token(make_app):
    with TestClient(make_app(admin_token="secret")) as c:
        for method, url, body in ADMIN_ROUTES:
            kw = {"json": body} if body is not None else {}
            assert getattr(c, method)(url, **kw).status_code == 401, url
            assert getattr(c, method)(url, headers={"X-Admin-Token": "wrong"}, **kw).status_code == 401
        assert c.post("/api/import-clips", content=b"x").status_code == 401
        assert c.post("/api/admin/annotators", json={"annotator_ids": ["A01"]}).status_code == 401
        h = {"X-Admin-Token": "secret"}
        assert c.post("/api/admin/annotators", json={"annotator_ids": ["A01", "A02"]},
                      headers=h).status_code == 200
        for method, url, body in ADMIN_ROUTES:
            kw = {"json": body} if body is not None else {}
            assert getattr(c, method)(url, headers=h, **kw).status_code == 200, url
        # annotator endpoints don't need the token
        assert c.get("/api/health").status_code == 200
        assert c.get("/api/progress", params={"annotator_id": "A01"}).status_code == 200


def test_no_token_configured_open(client):
    assert client.get("/api/admin/coverage").status_code == 200


# ------------------------------------------------------------------ coverage
def test_coverage_shape(seeded):
    c = seeded(n=3, annotators=("A01", "A02", "A03"))
    c.post("/api/annotations", json=valid(
        c.get("/api/assignments", params={"annotator_id": "A01"}).json()[0]["clip_id"], "A01"))
    assert c.post("/api/admin/clips/C0001/flag", json={"note": "check"}).status_code == 200
    assert c.post("/api/admin/clips/NOPE/flag", json={}).status_code == 404
    cov = c.get("/api/admin/coverage").json()
    assert set(cov) == {"raters_per_clip", "clips_total", "clips_under_assigned",
                        "clips_with_enough_valid", "latest_status_counts", "per_annotator",
                        "needs_review", "flags"}
    assert cov["raters_per_clip"] == 2 and cov["clips_total"] == 3
    assert cov["clips_under_assigned"] == 0 and cov["clips_with_enough_valid"] == 0
    assert cov["latest_status_counts"] == {"valid": 1, "uncertain": 0, "unusable": 0}
    pa = cov["per_annotator"]
    assert [p["annotator_id"] for p in pa] == ["A01", "A02", "A03"]
    assert sum(p["assigned"] for p in pa) == 6
    assert all(p["assigned"] == p["pending"] + p["skipped"] + p["complete"] for p in pa)
    assert pa[0]["complete"] == 1
    assert cov["flags"][0]["clip_id"] == "C0001" and cov["flags"][0]["note"] == "check"
    assert cov["needs_review"] == []  # no clip fully complete yet


def test_coverage_needs_review_after_disagreement(seeded):
    c = seeded(n=1)
    c.post("/api/annotations", json=valid("C0001", "A01", primary="ANG", strength=1))
    c.post("/api/annotations", json=valid("C0001", "A02", primary="SAD", strength=5))
    rev = c.get("/api/admin/coverage").json()["needs_review"]
    assert len(rev) == 1 and rev[0]["clip_id"] == "C0001"
    assert any("disagree" in r for r in rev[0]["reasons"])
    assert any("spread" in r for r in rev[0]["reasons"])


def test_meta(client):
    m = client.get("/api/meta").json()
    assert [e["code"] for e in m["emotions"]] == EMOTIONS
    assert set(m["strength_anchors"]) == {"1", "2", "3", "4", "5"}

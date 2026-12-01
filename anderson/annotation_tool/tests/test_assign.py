import pytest
from conftest import make_wav, manifest, row

from annot.assign import AssignmentError, add_rater, assign_all, next_assignment
from annot.db import connect, init_db, utcnow
from annot.importer import import_manifest


@pytest.fixture
def setup(tmp_path, data_dir):
    init_db(tmp_path / "a.db")
    conn = connect(tmp_path / "a.db")

    def _setup(n_clips, annotators):
        rows = []
        for i in range(1, n_clips + 1):
            cid = f"C{i:04d}"
            make_wav(data_dir / f"clips/{cid}.wav", seconds=3.0)
            rows.append(row(cid, end=13.0))
        assert import_manifest(conn, manifest(*rows), data_dir).ok
        with conn:
            conn.executemany("INSERT INTO annotators (annotator_id, created_at) VALUES (?, ?)",
                             [(a, utcnow()) for a in annotators])
        return conn
    yield _setup
    conn.close()


def per_clip(conn):
    out = {}
    for r in conn.execute("SELECT clip_id, annotator_id FROM assignments"):
        out.setdefault(r[0], []).append(r[1])
    return out


def loads(conn):
    return {r[0]: r[1] for r in conn.execute(
        "SELECT annotator_id, COUNT(*) FROM assignments GROUP BY annotator_id")}


def test_two_distinct_and_balanced(setup):
    conn = setup(10, ["A01", "A02", "A03"])
    res = assign_all(conn, 2)
    assert res["new_assignments"] == 20
    pc = per_clip(conn)
    assert len(pc) == 10
    assert all(len(v) == 2 and len(set(v)) == 2 for v in pc.values())
    ld = loads(conn)
    assert set(ld) == {"A01", "A02", "A03"}
    assert max(ld.values()) - min(ld.values()) <= 1


def test_balanced_many_annotators(setup):
    conn = setup(13, [f"A{i:02d}" for i in range(1, 6)])
    assign_all(conn, 2)
    ld = loads(conn)
    assert sum(ld.values()) == 26 and max(ld.values()) - min(ld.values()) <= 1


def test_idempotent(setup):
    conn = setup(6, ["A01", "A02", "A03"])
    assign_all(conn, 2)
    before = sorted(map(tuple, conn.execute("SELECT clip_id, annotator_id, queue_pos FROM assignments")))
    res = assign_all(conn, 2)
    assert res["new_assignments"] == 0
    after = sorted(map(tuple, conn.execute("SELECT clip_id, annotator_id, queue_pos FROM assignments")))
    assert before == after


def test_too_few_annotators(setup):
    conn = setup(3, ["A01"])
    with pytest.raises(AssignmentError):
        assign_all(conn, 2)


def test_too_few_annotators_endpoint(client, data_dir):
    make_wav(data_dir / "clips/C0001.wav")
    client.post("/api/import-clips", content=manifest(row("C0001")))
    client.post("/api/admin/annotators", json={"annotator_ids": ["A01"]})
    r = client.post("/api/admin/assign", json={})
    assert r.status_code == 400


def test_add_rater(setup):
    conn = setup(4, ["A01", "A02", "A03"])
    assign_all(conn, 2)
    have = set(per_clip(conn)["C0001"])
    pick = add_rater(conn, "C0001")
    assert pick not in have
    assert len(set(per_clip(conn)["C0001"])) == 3
    with pytest.raises(AssignmentError):
        add_rater(conn, "C0001")  # all 3 already assigned
    with pytest.raises(AssignmentError):
        add_rater(conn, "NOPE")


def test_add_rater_endpoint(seeded):
    c = seeded(n=2, annotators=("A01", "A02", "A03"))
    r = c.post("/api/admin/clips/C0001/add-rater")
    assert r.status_code == 200 and r.json()["annotator_id"] in {"A01", "A02", "A03"}
    assert c.post("/api/admin/clips/C0001/add-rater").status_code == 400


def test_queue_shuffled(setup):
    conn = setup(30, ["A01", "A02"])
    assign_all(conn, 2)
    ids = sorted(f"C{i:04d}" for i in range(1, 31))
    for a in ("A01", "A02"):
        q = [r[0] for r in conn.execute(
            "SELECT clip_id FROM assignments WHERE annotator_id = ? ORDER BY queue_pos", (a,))]
        assert sorted(q) == ids
        assert q != ids
        assert next_assignment(conn, a) == q[0]


def test_new_clips_topped_up(setup, data_dir):
    conn = setup(4, ["A01", "A02"])
    assign_all(conn, 2)
    make_wav(data_dir / "clips/C0099.wav")
    import_manifest(conn, manifest(row("C0099")), data_dir)
    res = assign_all(conn, 2)
    assert res["new_assignments"] == 2
    assert sorted(per_clip(conn)["C0099"]) == ["A01", "A02"]

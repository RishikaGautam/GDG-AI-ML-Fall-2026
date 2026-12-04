import pytest
from conftest import make_wav, manifest, row, valid

from annot.assign import assign_all, next_assignment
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


def test_everyone_gets_every_clip(setup):
    conn = setup(10, ["A01", "A02", "A03"])
    assert assign_all(conn)["new_assignments"] == 30
    assert all(sorted(v) == ["A01", "A02", "A03"] for v in per_clip(conn).values())
    assert assign_all(conn)["new_assignments"] == 0


def test_one_person_is_enough(setup):
    conn = setup(3, ["A01"])
    assert assign_all(conn)["new_assignments"] == 3


def test_next_serves_clips_below_goal_first(seeded):
    c = seeded(n=3, annotators=("A01", "A02", "A03"))
    for a in ("A01", "A02"):
        c.post("/api/annotations", json=valid("C0001", a))
    c.post("/api/annotations", json=valid("C0002", "A01"))
    p = {"annotator_id": "A03"}
    assert c.get("/api/progress", params=p).json()["needed"] == 2
    order = []
    while not (r := c.get("/api/assignments/next", params=p).json())["done"]:
        order.append(r["clip"]["clip_id"])
        c.post("/api/annotations", json=valid(order[-1], "A03"))
    assert order == ["C0003", "C0002", "C0001"]  # the full one is still offered, last


def test_next_skips_removed_clips(seeded):
    c = seeded(n=2)
    c.put("/api/results/clips/C0001", json={"annotator_id": "A01", "removed": True})
    assert c.get("/api/assignments/next", params={"annotator_id": "A01"}).json()["clip"]["clip_id"] == "C0002"
    c.put("/api/results/clips/C0001", json={"annotator_id": "A02"})
    assert len(c.get("/api/all-clips", params={"annotator_id": "A01"}).json()) == 2
    assert c.get("/api/progress", params={"annotator_id": "A01"}).json()["needed"] == 2


def test_new_person_sees_all_without_hand_out(seeded):
    c = seeded(n=2)
    c.post("/api/admin/annotators", json={"annotator_ids": ["A09"]})
    assert c.post("/api/annotations", json=valid("C0001", "A09")).status_code == 201
    assert c.get("/api/progress", params={"annotator_id": "A09"}).json()["assigned"] == 2


def test_queue_shuffled(setup):
    conn = setup(30, ["A01", "A02"])
    assign_all(conn)
    ids = sorted(f"C{i:04d}" for i in range(1, 31))
    for a in ("A01", "A02"):
        q = [r[0] for r in conn.execute(
            "SELECT clip_id FROM assignments WHERE annotator_id = ? ORDER BY queue_pos", (a,))]
        assert sorted(q) == ids
        assert q != ids
        assert next_assignment(conn, a) == q[0]


def test_new_clips_topped_up(setup, data_dir):
    conn = setup(4, ["A01", "A02"])
    assign_all(conn)
    make_wav(data_dir / "clips/C0099.wav")
    import_manifest(conn, manifest(row("C0099")), data_dir)
    res = assign_all(conn)
    assert res["new_assignments"] == 2
    assert sorted(per_clip(conn)["C0099"]) == ["A01", "A02"]

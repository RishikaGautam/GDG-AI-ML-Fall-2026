from conftest import HEADER, make_wav, manifest, row

from annot.db import connect, init_db
from annot.importer import import_manifest

import pytest


@pytest.fixture
def conn(tmp_path):
    init_db(tmp_path / "i.db")
    c = connect(tmp_path / "i.db")
    yield c
    c.close()


def clip_count(conn):
    return conn.execute("SELECT COUNT(*) FROM clips").fetchone()[0]


def test_valid_manifest_imports(conn, data_dir):
    make_wav(data_dir / "clips/C0001.wav")
    make_wav(data_dir / "clips/C0002.wav")
    rep = import_manifest(conn, manifest(row("C0001"), row("C0002")), data_dir)
    assert rep.ok and rep.counts == {"imported": 2, "unchanged": 0, "rejected": 0}
    assert [r.outcome for r in rep.rows] == ["imported", "imported"]
    assert all(not r.warnings for r in rep.rows)
    c = conn.execute("SELECT * FROM clips WHERE clip_id='C0001'").fetchone()
    assert c["sample_rate"] == 16000 and c["channels"] == 1 and c["duration_sec"] == 4.0
    assert c["transcript"] == "secret words"  # stored, just not shown


def test_bom_and_endpoint(client, data_dir):
    make_wav(data_dir / "clips/C0001.wav")
    r = client.post("/api/import-clips", content=("﻿" + manifest(row("C0001"))).encode())
    assert r.status_code == 200 and r.json()["counts"]["imported"] == 1


def test_empty_body_400(client):
    assert client.post("/api/import-clips", content=b"  ").status_code == 400


def test_missing_column_header_error(conn, data_dir):
    hdr = HEADER.replace(",qc_status", "")
    rep = import_manifest(conn, hdr + "\nC0001,D,S,SP,S01,aff,1,5,clips/C0001.wav,\n", data_dir)
    assert not rep.ok and rep.rows == []
    assert any("qc_status" in e for e in rep.header_errors)
    assert clip_count(conn) == 0


def test_duplicate_clip_id_rejected(conn, data_dir):
    make_wav(data_dir / "clips/C0001.wav")
    rep = import_manifest(conn, manifest(row("C0001"), row("C0001")), data_dir)
    assert not rep.ok and rep.counts["rejected"] == 2
    assert all(any("appears 2 times" in e for e in r.errors) for r in rep.rows)
    assert clip_count(conn) == 0


def test_missing_file(conn, data_dir):
    rep = import_manifest(conn, manifest(row("C0001")), data_dir)
    assert rep.rows[0].outcome == "rejected"
    assert any("not found" in e and "clips/C0001.wav" in e for e in rep.rows[0].errors)


def test_non_decodable_file(conn, data_dir):
    p = data_dir / "clips/C0001.wav"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"this is not a wav file at all")
    rep = import_manifest(conn, manifest(row("C0001")), data_dir)
    assert rep.rows[0].outcome == "rejected"
    assert any("decode" in e for e in rep.rows[0].errors)


def test_empty_wav_rejected(conn, data_dir):
    make_wav(data_dir / "clips/C0001.wav", seconds=0)
    rep = import_manifest(conn, manifest(row("C0001")), data_dir)
    assert rep.rows[0].outcome == "rejected"


@pytest.mark.parametrize("start,end", [(5, 5), (6, 5)])
def test_start_not_before_end(conn, data_dir, start, end):
    make_wav(data_dir / "clips/C0001.wav")
    rep = import_manifest(conn, manifest(row("C0001", start=start, end=end)), data_dir)
    assert rep.rows[0].outcome == "rejected"
    assert any("start_sec must be < end_sec" in e for e in rep.rows[0].errors)


def test_non_numeric_times(conn, data_dir):
    make_wav(data_dir / "clips/C0001.wav")
    rep = import_manifest(conn, manifest(row("C0001", start="abc")), data_dir)
    assert any("numbers" in e for e in rep.rows[0].errors)


@pytest.mark.parametrize("qc", ["pending", "rejected", "Approved"])
def test_qc_status_not_approved(conn, data_dir, qc):
    make_wav(data_dir / "clips/C0001.wav")
    rep = import_manifest(conn, manifest(row("C0001", qc=qc)), data_dir)
    assert rep.rows[0].outcome == "rejected"
    assert any("qc_status" in e for e in rep.rows[0].errors)


def test_empty_required_field(conn, data_dir):
    make_wav(data_dir / "clips/C0001.wav")
    rep = import_manifest(conn, manifest(row("C0001", debate="")), data_dir)
    assert any("debate_id is empty" in e for e in rep.rows[0].errors)


def test_path_traversal_rejected(conn, data_dir, tmp_path):
    outside = make_wav(tmp_path / "x.wav")
    make_wav(data_dir / "clips/C0003.wav")
    rep = import_manifest(conn, manifest(
        row("C0001", path="../x.wav"),
        row("C0002", path=str(outside)),
        row("C0003", path="clips/../../x.wav"),
    ), data_dir)
    assert [r.outcome for r in rep.rows] == ["rejected"] * 3
    assert any("escapes" in e for e in rep.rows[0].errors)
    assert any("relative" in e for e in rep.rows[1].errors)
    assert any("escapes" in e for e in rep.rows[2].errors)
    assert clip_count(conn) == 0


def test_partial_import_keeps_good_rows(conn, data_dir):
    make_wav(data_dir / "clips/C0001.wav")
    rep = import_manifest(conn, manifest(row("C0001"), row("C0002")), data_dir)
    assert not rep.ok
    assert rep.counts == {"imported": 1, "unchanged": 0, "rejected": 1}
    assert rep.rows[1].row == 2 and rep.rows[1].clip_id == "C0002"
    assert clip_count(conn) == 1


def test_reimport_idempotent(conn, data_dir):
    make_wav(data_dir / "clips/C0001.wav")
    text = manifest(row("C0001"))
    import_manifest(conn, text, data_dir)
    rep = import_manifest(conn, text, data_dir)
    assert rep.ok and rep.rows[0].outcome == "unchanged"
    assert rep.counts == {"imported": 0, "unchanged": 1, "rejected": 0}
    assert clip_count(conn) == 1


def test_same_id_different_metadata_rejected(conn, data_dir):
    make_wav(data_dir / "clips/C0001.wav")
    import_manifest(conn, manifest(row("C0001")), data_dir)
    rep = import_manifest(conn, manifest(row("C0001", debate="D999")), data_dir)
    assert rep.rows[0].outcome == "rejected"
    assert any("debate_id" in e and "stable" in e for e in rep.rows[0].errors)
    assert conn.execute("SELECT debate_id FROM clips").fetchone()[0] == "D001"


def test_dry_run_writes_nothing(conn, data_dir):
    make_wav(data_dir / "clips/C0001.wav")
    rep = import_manifest(conn, manifest(row("C0001")), data_dir, dry_run=True)
    assert rep.dry_run and rep.rows[0].outcome == "imported"
    assert clip_count(conn) == 0


def test_dry_run_via_endpoint(client, data_dir, tmp_path):
    make_wav(data_dir / "clips/C0001.wav")
    r = client.post("/api/import-clips?dry_run=true", content=manifest(row("C0001")))
    assert r.json()["dry_run"] is True
    c = connect(tmp_path / "t.db")
    assert c.execute("SELECT COUNT(*) FROM clips").fetchone()[0] == 0
    c.close()


def test_warnings_sr_stereo_duration(conn, data_dir):
    make_wav(data_dir / "clips/C0001.wav", sr=44100)
    make_wav(data_dir / "clips/C0002.wav", channels=2)
    make_wav(data_dir / "clips/C0003.wav", seconds=1.5)
    make_wav(data_dir / "clips/C0004.wav", seconds=4.0)
    rep = import_manifest(conn, manifest(
        row("C0001"), row("C0002"), row("C0003", end=11.5), row("C0004", end=17.0)), data_dir)
    assert rep.ok and rep.counts["imported"] == 4
    w = [r.warnings for r in rep.rows]
    assert any("44100" in x for x in w[0])
    assert any("channels" in x for x in w[1])
    assert any("target 3-5s" in x for x in w[2])
    assert any("end-start" in x for x in w[3])


def test_too_short_rejected(conn, data_dir):
    make_wav(data_dir / "clips/C0001.wav", seconds=0.2)
    rep = import_manifest(conn, manifest(row("C0001", end=10.2)), data_dir)
    assert rep.rows[0].outcome == "rejected"
    assert any("too short" in e for e in rep.rows[0].errors)

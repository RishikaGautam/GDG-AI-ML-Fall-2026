"""Bulk/offline version of the website's "Add a recording" form.

Download permitted sources and convert them to full-round 16 kHz mono WAV + rounds.csv.

    brew install yt-dlp ffmpeg
    python ingest.py --sources sources.csv --debates debates.csv \
        --data_dir ../annotation_tool/data

For each source whose license_permission allows it:
  1. raw/<source_id>.<ext>   original audio stream, NOT re-encoded (yt-dlp -f bestaudio),
                             plus <source_id>.info.json for provenance. A local file path or
                             file:// URL in source_url (e.g. a file the organizer sent) is copied.
  2. rounds/<source_id>.wav  one conversion: mono, 16 kHz, 16-bit PCM. No trimming,
                             denoising or loudness normalization, so times stay on the original
                             source timeline and expressiveness is kept.
Then rounds.csv gets one row per debate (round_id = debate_id). It has NO outcome columns:
winners stay in debates.csv, which markers and raters never see.

Re-running is safe: finished files are skipped.
"""
import argparse
import csv
import sys
from pathlib import Path

ALLOWED = {"granted", "official_download", "public_license"}

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "annotation_tool"))
from annot.media import fetch as _fetch, to_wav  # noqa: E402  (same code the website uses)


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{k.strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]


def fetch(src: dict, raw_dir: Path) -> Path:
    return _fetch(src["source_url"], raw_dir, src["source_id"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sources", required=True)
    ap.add_argument("--debates", required=True)
    ap.add_argument("--data_dir", required=True, help="annotation tool data dir (ANNOT_DATA_DIR)")
    ap.add_argument("--only", nargs="*", help="limit to these source_ids")
    args = ap.parse_args()

    data = Path(args.data_dir)
    raw_dir, round_dir = data / "raw", data / "rounds"
    raw_dir.mkdir(parents=True, exist_ok=True)
    round_dir.mkdir(parents=True, exist_ok=True)

    sources = {s["source_id"]: s for s in read_csv(args.sources) if s.get("source_id")}
    ready = set()
    for sid, s in sources.items():
        if args.only and sid not in args.only:
            continue
        perm = s.get("license_permission", "")
        if perm not in ALLOWED:
            print(f"SKIP {sid}: license_permission is '{perm or 'blank'}' "
                  f"(needs one of {sorted(ALLOWED)}, see SUBMITTING.md)")
            continue
        try:
            raw = fetch(s, raw_dir)
            to_wav(raw, round_dir / f"{sid}.wav")
            ready.add(sid)
            print(f"OK   {sid}: {raw.name} -> rounds/{sid}.wav")
        except Exception as e:  # noqa: BLE001 - report and keep going
            print(f"FAIL {sid}: {e}")

    rounds, per_source = [], {}
    for d in read_csv(args.debates):
        sid = d.get("source_id", "")
        if sid in ready or (round_dir / f"{sid}.wav").exists():
            per_source[sid] = per_source.get(sid, 0) + 1
            rounds.append({"round_id": d["debate_id"], "source_id": sid,
                           "title": sources.get(sid, {}).get("title", d["debate_id"]),
                           "audio_path": f"rounds/{sid}.wav",
                           "side_a": d.get("side_a", ""), "side_b": d.get("side_b", "")})
    for sid, n in per_source.items():
        if n > 1:
            print(f"NOTE {sid} holds {n} debates; markers should only mark their own round's part")
    out = data / "rounds.csv"
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["round_id", "source_id", "title", "audio_path",
                                          "side_a", "side_b"])
        w.writeheader()
        w.writerows(rounds)
    print(f"wrote {out} ({len(rounds)} rounds). Next: Admin page -> Rounds -> upload rounds.csv")


if __name__ == "__main__":
    main()

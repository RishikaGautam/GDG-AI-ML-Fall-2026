"""Download permitted sources and convert them to full-round 16 kHz mono WAV + rounds.csv.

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
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

ALLOWED = {"granted", "official_download", "public_license"}


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{k.strip(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]


def need(tool):
    if shutil.which(tool) is None:
        sys.exit(f"{tool} not found: brew install {tool}")


def fetch(src: dict, raw_dir: Path) -> Path:
    sid, url = src["source_id"], src["source_url"]
    existing = [p for p in raw_dir.glob(f"{sid}.*") if p.suffix not in (".json", ".part")]
    if existing:
        return existing[0]
    parsed = urlparse(url)
    if parsed.scheme in ("", "file"):
        local = Path(parsed.path if parsed.scheme == "file" else url).expanduser()
        if not local.is_file():
            raise RuntimeError(f"local file not found: {local}")
        dest = raw_dir / f"{sid}{local.suffix}"
        shutil.copy2(local, dest)
        return dest
    need("yt-dlp")
    subprocess.run(["yt-dlp", "--no-playlist", "-f", "bestaudio/best", "--write-info-json",
                    "-o", str(raw_dir / f"{sid}.%(ext)s"), url], check=True)
    files = [p for p in raw_dir.glob(f"{sid}.*") if p.suffix not in (".json", ".part")]
    if not files:
        raise RuntimeError("yt-dlp finished but produced no audio file")
    return files[0]


def to_wav(raw: Path, wav: Path):
    if wav.exists():
        return
    need("ffmpeg")
    tmp = wav.with_suffix(".tmp.wav")
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw),
                    "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(tmp)], check=True)
    tmp.rename(wav)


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

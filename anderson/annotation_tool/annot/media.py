"""Fetch source audio and convert it once to 16 kHz mono 16-bit WAV.

Used by the server (recordings form) and pipeline/ingest.py. The original download is kept
as-is (no re-encode). Conversion is a single ffmpeg pass with no trimming, denoising or
loudness normalization, so times stay on the source timeline.
"""
import shutil
import subprocess
import wave
from pathlib import Path
from urllib.parse import urlparse

SR = 16000
DOWNLOAD_TIMEOUT = 60 * 60
CONVERT_TIMEOUT = 30 * 60


class MediaError(RuntimeError):
    pass


def _need(tool: str):
    if shutil.which(tool) is None:
        raise MediaError(f"{tool} is not installed on the server")


def raw_files(raw_dir: Path, sid: str) -> list[Path]:
    return sorted(p for p in raw_dir.glob(f"{sid}.*")
                  if p.suffix not in (".json", ".part", ".ytdl") and not p.name.endswith(".part"))


def fetch(url: str, raw_dir: Path, sid: str) -> Path:
    """Download (yt-dlp, best audio, no re-encode) or copy a local file into raw/<sid>.<ext>."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    if existing := raw_files(raw_dir, sid):
        return existing[0]
    parsed = urlparse(url)
    if parsed.scheme in ("", "file"):
        local = Path(parsed.path if parsed.scheme == "file" else url).expanduser()
        if not local.is_file():
            raise MediaError(f"local file not found: {local}")
        dest = raw_dir / f"{sid}{local.suffix.lower()}"
        shutil.copy2(local, dest)
        return dest
    if parsed.scheme not in ("http", "https"):
        raise MediaError("link must start with http:// or https://")
    _need("yt-dlp")
    try:
        p = subprocess.run(
            ["yt-dlp", "--no-playlist", "--no-progress", "-f", "bestaudio/best", "--write-info-json",
             "-o", str(raw_dir / f"{sid}.%(ext)s"), url],
            capture_output=True, text=True, timeout=DOWNLOAD_TIMEOUT)
    except subprocess.TimeoutExpired as e:
        raise MediaError("download took over an hour and was stopped") from e
    if p.returncode != 0:
        msg = (p.stderr.strip().splitlines() or ["unknown error"])[-1]
        if "Sign in to confirm" in p.stderr or "bot" in p.stderr.lower():
            msg = ("YouTube blocked the server's download. Upload the file instead. "
                   f"({msg})")
        raise MediaError(msg[:500])
    if not (files := raw_files(raw_dir, sid)):
        raise MediaError("download finished but produced no audio file")
    return files[0]


def is_target_wav(path: Path) -> bool:
    try:
        with wave.open(str(path), "rb") as w:
            return w.getframerate() == SR and w.getnchannels() == 1 and w.getsampwidth() == 2
    except (wave.Error, EOFError, OSError):
        return False


def to_wav(raw: Path, wav: Path) -> None:
    if wav.exists():
        return
    wav.parent.mkdir(parents=True, exist_ok=True)
    tmp = wav.with_suffix(".tmp.wav")
    if is_target_wav(raw):  # already 16 kHz mono 16-bit: nothing to convert
        shutil.copy2(raw, tmp)
    else:
        _need("ffmpeg")
        try:
            p = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                                "-i", str(raw), "-vn", "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le",
                                str(tmp)], capture_output=True, text=True, timeout=CONVERT_TIMEOUT)
        except subprocess.TimeoutExpired as e:
            raise MediaError("audio conversion timed out") from e
        if p.returncode != 0:
            tmp.unlink(missing_ok=True)
            raise MediaError(f"couldn't read that file as audio/video: {p.stderr.strip()[-300:]}")
    tmp.rename(wav)

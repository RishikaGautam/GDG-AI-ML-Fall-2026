# Pipeline: recordings → clips

For whoever runs the processing. Teammates who are only adding recordings should read
[SUBMITTING.md](SUBMITTING.md).

```
sources.csv + debates.csv  (teammates fill in, templates/)
  → ingest.py         download permitted audio (no re-encode) → rounds/<source>.wav (16 kHz mono) + rounds.csv
  → Admin page        upload rounds.csv
  → "Mark who's speaking"  teammates mark speaker turns per round → speaker_segments.csv
  → make_clips.py     cut 3–5 s single-speaker clips at pauses → clips/ + clips.csv
  → Admin page        upload clips.csv, assign → "Rate clips"
```

```bash
brew install yt-dlp ffmpeg
python ingest.py --sources sources.csv --debates debates.csv --data_dir ../annotation_tool/data
# ...teammates mark rounds; then download speaker_segments.csv from the Admin page...
python make_clips.py --segments speaker_segments.csv --data_dir ../annotation_tool/data --per_speaker_sec 120
```

How the scripts behave:
- `ingest.py` skips any source whose `license_permission` isn't `granted`, `official_download` or
  `public_license`. It keeps the original download in `raw/`, along with yt-dlp's `.info.json`
  for provenance.
- Round audio is never trimmed or normalized, so clip times are times in the original video.
- `rounds.csv` has no winner/outcome columns. Outcomes stay in `debates.csv`, and the team
  doing the analysis joins them on `debate_id`.
- Speaker IDs are per round (`D001-S1`). If the same debater appears in several rounds, record
  that (e.g. a `people.csv` mapping) before splitting for model training, so the
  train/test split can stay speaker-disjoint.
- `data/` is gitignored. Never commit audio.

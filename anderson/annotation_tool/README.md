# DebateLens annotation tool

Implements [Annotation_Tool_Spec.md](../Annotation_Tool_Spec.md). Teammates rate short debate
clips blind: a primary emotion, an optional secondary emotion and a 1–5 delivery strength, or
they mark the clip `uncertain` or `unusable`. The tool exports `annotations.csv` and
`labels.csv` for evaluating the CREMA-D model in [`tyler/`](../../tyler).

```
rounds (../pipeline/ingest.py) → Mark who's speaking → speaker_segments.csv → ../pipeline/make_clips.py
  → clips.csv → import → Rate clips (open to everyone, goal ≥2 raters/clip) → labels.csv → tyler/ model eval
```
See [../pipeline/](../pipeline/) for getting recordings in.

**Hosting:** the site is meant to run on the team droplet. See [DEPLOY.md](DEPLOY.md).
Teammates only need a browser and their access code.

Flow on the site:
1. **Add a recording:** upload an MP3. The server converts it.
2. **Mark who's speaking:** mark speaker turns on the full round, then press "I'm done". The
   server cuts 3–5 s clips at pauses.
3. **Check the clips:** the person who marked the round keeps or throws out each clip. Kept
   clips are open to everyone right away, the marker included.
4. **Rate clips:** blind ratings, clips with fewer than 2 answers come first, but
   anyone can rate any clip (also from **All clips**).
5. **Results:** grouped by debate and speaker. Anyone can enter the winner, change a result or
   remove a clip. Raters' original answers are kept; edits are stored separately.

Anyone can delete a recording on the **Add a recording** page. This hides it and its clips and
ratings everywhere (exports too). Nothing is erased, and anyone can restore it there. Deleting
doesn't free disk space.

## Layout
| Path | What |
|---|---|
| `annot/app.py` | FastAPI API, spec §7 endpoints; also serves `web/dist` once built |
| `annot/importer.py` | `clips.csv` validation and import, with a per-row report |
| `annot/assign.py` | Shuffled per-person queues over all kept clips |
| `annot/rounds.py` | Speaker-turn marking on full rounds (claim, speakers, sections, export) |
| `annot/aggregate.py` | Soft labels (primary 2/3, secondary 1/3), mean strength, flags, CSV export |
| `annot/results.py` | Results by debate/speaker, verdicts, team edits, `results.csv` |
| `annot/db.py` | SQLite schema; DB triggers make annotation rows immutable (revisions = new version) |
| `annot/auth.py` | Access codes, sessions, per-request identity and admin checks |
| `annot/recordings.py` | People admin, Add-a-recording jobs, auto clip cutting and review |
| `annot/media.py`, `annot/clipper.py` | Download/convert audio; cut clips at pauses (shared with `../pipeline/`) |
| `annot/cli.py` | Admin CLI (import / assign / export) without the UI |
| `web/` | React + Vite UI: annotate page and admin page |
| `scripts/make_fixture.py` | Synthetic test WAVs and `clips.csv` |
| `scripts/to_model_table.py` | `labels.csv` + `clips.csv` → tyler's `path,actor,intended,p_*` table |

## Run locally (development)
```bash
cd anderson/annotation_tool
pip install -r requirements.txt
python scripts/make_fixture.py --out data --n 20 --rounds 2   # fake data; skip once real data exists
export ANNOT_AUTH=0                # no access codes locally; the server defaults to codes ON
python -m annot.cli add-annotators A01 A02 A03 A04 A05
python -m annot.cli import data/clips.csv
python -m annot.cli assign
python -m annot.cli import-rounds data/rounds.csv   # or Admin page → Rounds
(cd web && npm install && npm run build)
uvicorn annot.app:app --host 0.0.0.0 --port 8000        # open http://<host>:8000
```
For frontend development, run `cd web && npm run dev`. It proxies `/api` to :8000.

Env vars:
- `ANNOT_DB`: default `annotations.db`
- `ANNOT_DATA_DIR`: default `data/`. Each `audio_path` is resolved relative to it.
- `ANNOT_AUTH`: default `1` (access codes required). Set `0` only for local development.
- `ANNOT_ADMIN_TOKEN`: set this for anything beyond your own machine. Admin and export calls
  then need the `X-Admin-Token` header.
- `ANNOT_RATERS_PER_CLIP`: goal per clip, not a limit. Default 2.
- `ANNOT_SHOW_SPEAKER=1`: shows the anonymous `speaker_id`. It is off by default, to reduce bias.

Export: `python -m annot.cli export exports/`, or use the buttons on the admin page.

## Rules the code enforces
- The rating screen shows only the clip ID and the audio (plus how many have answered), never debate, side, source,
  transcript, outcome, model output or other annotators' ratings.
- `valid` needs a primary emotion and a strength. The secondary emotion must differ from the
  primary. `unusable` needs a reason and blank labels.
- Edits create version n+1. Old rows can't be updated or deleted, and only the latest version
  is aggregated.
- Clips with no valid ratings get blank `p_*` and `mean_strength` fields, never 0.
- `agreement_flag=review` when primary emotions disagree, the strength spread is ≥2, the top
  emotion is tied, or there are fewer than 2 valid ratings.
- Every copy of a duplicate `clip_id` in a manifest is rejected. Re-importing the same row has
  no effect. Changing the metadata of an existing ID is rejected.

## Tests
```bash
python -m pytest -q
```

## Known gaps / next
- No adjudication UI yet. Flags are stored, and `adjudicated_emotion` and `adjudicator_id` still
  need to be added as separate fields.
- Annotator "auth" is a fixed list of IDs. Real auth is needed before hosting it publicly, and
  clips must not be served publicly without distribution rights.
- `data/` and `*.db` are gitignored. Don't commit real debate audio.

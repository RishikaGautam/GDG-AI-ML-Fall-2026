# DebateLens annotation tool

Implements [Annotation_Tool_Spec.md](../Annotation_Tool_Spec.md). Teammates rate short debate
clips blind: a primary emotion, an optional secondary emotion and a 1–5 delivery strength, or
they mark the clip `uncertain` or `unusable`. The tool exports `annotations.csv` and
`labels.csv` for evaluating the CREMA-D model in [`tyler/`](../../tyler).

```
rounds (../pipeline/ingest.py) → Mark who's speaking → speaker_segments.csv → ../pipeline/make_clips.py
  → clips.csv → import → assign (≥2 raters/clip) → Rate clips → labels.csv → tyler/ model eval
```
See [../pipeline/](../pipeline/) for getting recordings in.

## Layout
| Path | What |
|---|---|
| `annot/app.py` | FastAPI API, spec §7 endpoints; also serves `web/dist` once built |
| `annot/importer.py` | `clips.csv` validation and import, with a per-row report |
| `annot/assign.py` | Balanced assignment and shuffled per-annotator queues |
| `annot/rounds.py` | Speaker-turn marking on full rounds (claim, speakers, sections, export) |
| `annot/aggregate.py` | Soft labels (primary 2/3, secondary 1/3), mean strength, flags, CSV export |
| `annot/db.py` | SQLite schema; DB triggers make annotation rows immutable (revisions = new version) |
| `annot/cli.py` | Admin CLI (import / assign / export) without the UI |
| `web/` | React + Vite UI: annotate page and admin page |
| `scripts/make_fixture.py` | Synthetic test WAVs and `clips.csv` |
| `scripts/to_model_table.py` | `labels.csv` + `clips.csv` → tyler's `path,actor,intended,p_*` table |

## Run (localhost / LAN)
```bash
cd anderson/annotation_tool
pip install -r requirements.txt
python scripts/make_fixture.py --out data --n 20 --rounds 2   # fake data; skip once real data exists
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
- `ANNOT_ADMIN_TOKEN`: set this for anything beyond your own machine. Admin and export calls
  then need the `X-Admin-Token` header.
- `ANNOT_RATERS_PER_CLIP`: default 2.
- `ANNOT_SHOW_SPEAKER=1`: shows the anonymous `speaker_id`. It is off by default, to reduce bias.

Export: `python -m annot.cli export exports/`, or use the buttons on the admin page.

## Rules the code enforces
- Annotators see only the clip ID and the audio. They never see debate, side, source,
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

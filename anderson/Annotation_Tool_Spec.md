# DebateLens — Human Audio Annotation Tool Specification

**Status:** Implementation-ready MVP spec  
**Parent project:** [DebateLens — Custom Debate Audio Dataset Specification](./Dataset_Spec.md)  
**Owner:** Annotation-tool workstream  
**Purpose:** Let teammates independently label short debate speech clips using CREMA-D-compatible emotions **and perceived vocal delivery strength**, then export auditable data for model evaluation and subsequent debate-level analysis.

## 1. Goal and boundaries

Build a lightweight web app that accepts a **prepared clip manifest and short WAV files** and presents one clip at a time to a logged-in or pseudonymously identified team annotator.

- **Input target:** ~30 minutes of approved, single-speaker debate audio, segmented into ~3–5-second clips (roughly 450 clips if 4 seconds on average).
- **Emotion labels:** `ANG` (anger), `DIS` (disgust), `FEA` (fear), `HAP` (happiness), `NEU` (neutral), `SAD` (sadness).
- **Per clip:** One primary emotion, optional **different** secondary emotion, and perceived **vocal delivery strength from 1–5**; alternatively mark uncertain/unusable and provide a reason.
- **Per clip coverage:** At least 2 independent annotators; 3 where practical or for disagreements.
- **Outputs:** Immutable individual annotation records, consensus/aggregate exports, coverage and review reports.
- **Not this tool's job:** YouTube ingestion/downloading, recording rights, video-to-audio extraction, speaker diarization, transcript generation, model training, or winner adjudication. Those belong to upstream/downstream project workstreams.

> **Critical separation:** Emotion, vocal delivery strength, and debate outcome are **different variables**. The annotation UI must not infer a debate winner or show outcome/model predictions to annotators.

## 2. User experience / screens

### A. Annotation screen (primary MVP screen)

Present **one clip at a time**, with:

1. **Audio player:** Play, pause, replay; clearly show clip ID and optional anonymous `speaker_id` (never display candidate/team identity, verdict, or model output).
2. **Primary emotion (required for valid submissions):** Single-select radio group with all six CREMA-D codes and their human-friendly names.
3. **Secondary emotion (optional):** Single-select with the same six choices plus `None`; reject selection equal to primary.
4. **Vocal delivery strength (required for valid submissions):** 1–5 scale with fixed anchors below.
5. **Quality/status:** `valid` (default once all required fields are present), `uncertain` (emotional interpretation unclear), or `unusable` (overlapping speech, applause, noise, no intelligible speech, wrong speaker, etc.). Require a reason for `unusable`; allow a note for `uncertain`.
6. **Submit & next:** Validate, save, advance to next assigned clip; offer `Skip for now` and `Previous` to review own submitted responses.
7. **Progress indicator:** e.g. `38 / 180 assigned clips`; users can resume without losing completed work.

**Bias controls:** Hide all other annotators' ratings, the model's predictions, the debate winner, and speaker identity beyond anonymous IDs. Do not reveal majority labels when someone is still annotating the clip.

### B. Admin / data-management screen (MVP-light)

- Import `clips.csv` and validate that every audio path exists.
- Assign clips to annotators (automatically balanced or via CSV), targeting two different annotators per clip.
- View completion counts, rejected/uncertain clips, and unresolved low-agreement cases.
- Export `annotations.csv`, `labels.csv`, and optional `assignment_status.csv`.
- Reopen a clip or flag it for adjudication without overwriting original annotator responses.

## 3. Annotation rubric

### Emotion (voice, not meaning)

Rate the **emotion expressed in the voice**, not the speaker's political viewpoint, the argument's wording, or whether it is persuasive. `NEU` means no clearly expressed non-neutral emotion. Don't assume **loud = angry** or **clear = happy**. Where labels are genuinely ambiguous, mark `uncertain` rather than guessing.

**Secondary label policy:** Use only when a second emotion is clearly audible. `None` is preferred over inventing a blend. The secondary label receives **half the weight** of the primary in aggregation: primary-only `1.0`; primary+secondary normalized to `2/3` and `1/3`.

### Vocal delivery strength (separate from emotion)

Rate only *audible delivery*, emphasizing intelligibility, articulation, fluency, pacing, and controlled projection. **Do not score argument logic, ideological agreement, pitch, loudness alone, speaker accent, demographic identity, or perceived debate winner.** Rate intelligibility fairly across accents.

| Score | Operational anchor |
|---|---|
| **1** | Very difficult to understand; frequent severe delivery disruptions |
| **2** | Noticeably unclear, rushed, mumbled, or hesitant |
| **3** | Mostly understandable with adequate, uneven delivery |
| **4** | Clear, appropriately paced, controlled, and fluent |
| **5** | Exceptionally intelligible, well-articulated, and consistently controlled |

**Caveat:** This is a *subjective human rating*, not a measured acoustic feature or objectively proven speech quality. Track rater agreement. If a clip is too short/noisy to rate, mark `unusable` and leave strength blank.

## 4. Data contracts

All IDs are stable strings; all timestamps are seconds on the original source timeline; clip files are 16-kHz mono WAV. Preserve imported metadata, but expose only the minimal safe information in the annotation UI.

### Input: `clips.csv` (produced by segmentation workstream)

```csv
clip_id,debate_id,source_id,speech_id,speaker_id,side,start_sec,end_sec,audio_path,transcript,qc_status
C0001,D001,SRC001,SP001,S01,affirmative,32.1,36.2,clips/C0001.wav,,approved
```

**Validation:** `clip_id` unique, start < end, file exists and decodes, `qc_status=approved`; all clips reference legitimate IDs. The app may store transcript but must not show it by default during audio-only emotion/strength labeling.

### Output 1: `annotations.csv` (one row per annotator × clip)

```csv
annotation_id,clip_id,annotator_id,primary_emotion,secondary_emotion,strength,status,reason,notes,submitted_at,version
AN0001,C0001,A01,ANG,NEU,4,valid,,,2026-12-01T19:00:00Z,1
AN0002,C0001,A02,ANG,,3,valid,,,2026-12-01T19:03:00Z,1
```

**Validation/semantics:**
- `valid`: primary in six codes, secondary blank or a different code, `strength` integer 1–5.
- `uncertain`: optional provisional labels/strength; excluded from default consensus unless later adjudicated.
- `unusable`: labels and strength blank, nonempty `reason`.
- Unique `(clip_id, annotator_id, version)`; keep revisions/audit history rather than silently overwriting.
- UTC ISO 8601 timestamps; notes sanitized before display/export. Store no unnecessary personal information.

### Output 2: `labels.csv` (one row per clip, aggregated)

```csv
clip_id,n_assigned,n_valid_raters,n_uncertain,n_unusable,p_ANG,p_DIS,p_FEA,p_HAP,p_NEU,p_SAD,consensus_emotion,mean_strength,strength_n,agreement_flag
C0001,2,2,0,0,0.8333,0,0,0,0.1667,0,ANG,3.5,2,ok
```

**Aggregation:** Convert each **valid** annotator's emotion selection into a six-dimensional vector; average the vectors equally across valid raters; soft-label values sum to 1 when `n_valid_raters > 0`. Average valid strength scores into `mean_strength` (keep individual raw scores). If no valid raters, probability fields and `mean_strength` are blank, never fabricated zeroes. `agreement_flag` becomes `review` when primary labels disagree, few valid ratings exist, or score spread is large (proposed: max strength − min strength ≥ 2).

### Optional: `assignment_status.csv`

```csv
clip_id,annotator_id,assignment_status
C0001,A01,complete
C0001,A02,complete
```

**DB rule:** Treat `annotations.csv` as an export, not the only live database. Persistent SQLite tables: `clips`, `annotators`, `assignments`, `annotations`, `annotation_revisions` (or versioned annotations).

## 5. Workflow and behavior contract

```text
Approved clips + clips.csv
  → import & validate
  → generate balanced assignments (>=2 annotators per clip)
  → annotator opens assigned queue
  → play clip → primary/secondary emotion + strength or uncertain/unusable
  → validate & persist
  → repeat independently
  → admin reviews coverage/disagreement
  → export raw annotations + consensus labels
  → downstream CREMA-D model evaluation + speaker/debate aggregation
```

**Failure cases:** Reject malformed rows or unreadable audio with a per-row import report; block duplicate assignments; restore queue after refresh; persist on submit (not only on app exit); handle connection errors without claiming annotations were saved; provide a visible indicator for incomplete required inputs.

**Review policy:** Team members should label independently before resolving disagreements. Adjudication results, if used, get separate fields/rows (`adjudicated_emotion`, `adjudicator_id`) and never overwrite original ratings. Consider a 10-clip rubric calibration session before formal labeling.

## 6. Proposed implementation

- **Frontend:** React + Vite (single audio-rating page + simple admin page).
- **Backend:** FastAPI with validated request/response models (Pydantic).
- **Storage:** SQLite for MVP; store audio files in a read-only local dataset directory, not as database blobs.
- **Export:** Python/pandas or standard `csv` for deterministic, reproducible aggregates.
- **Run mode:** Localhost/shared LAN for a team pilot; authentication can be a controlled list of annotator IDs for MVP, with real auth required before public hosting.
- **Privacy and licensing:** Do not publicly serve clips if your team lacks distribution rights. Restrict access and honor source terms, especially for minors.

## 7. Parallelizable subagent / teammate contracts

Each task is independently implementable. Interfaces below are the integration boundary; no task should rename shared columns without agreement.

| Task | Scope | Required output / acceptance |
|---|---|---|
| **A — Data contract + import** | Define Pydantic schemas, manifest validator, SQLite schema, import endpoint, test fixtures | Valid and invalid `clips.csv` produce deterministic import results; stable IDs; never alter original timestamps |
| **B — Annotator frontend** | Audio player, emotion controls, strength rubric, status selection, queue/progress UX | A teammate can submit one valid response per clip, resume progress, and never see verdict/model/peer labels |
| **C — Annotation API + assignment engine** | Assign each clip to >=2 raters, persist submissions/revisions, fetch next clip, enforce rules | Duplicate/bad submissions rejected; assignments balanced; restart doesn't lose data |
| **D — Aggregation + CSV exports** | `annotations.csv`/`labels.csv`, primary/secondary weighting, mean strength, QA flags | Unit tests cover 1:0.5 weighting, disagreements, abstentions, nulls, and deterministic sorting |
| **E — Integration + QA** | End-to-end wiring, test audio, error states, instructions, local deployment | At least 2 annotators label 10+ clips; exports reimport cleanly; no verdict leakage; documented runbook |

### Handoff endpoints (proposed)

```text
POST /api/import-clips                 admin: manifest validation/import
GET  /api/assignments/next?annotator_id=A01
GET  /api/clips/{clip_id}/audio         streams approved WAV audio
POST /api/annotations                  create rating; validate fields
PUT  /api/annotations/{annotation_id}  versioned revision of own rating
GET  /api/progress?annotator_id=A01
GET  /api/admin/coverage
GET  /api/export/annotations.csv
GET  /api/export/labels.csv
```

**Integration order:** (A) publishes schemas/fixture → (C) and (B) build against contract in parallel → (D) uses the same schema independently → (E) tests complete flow. Each contract must come with unit tests or reproducible manual checks; do not merge code that invents its own incompatible fields.

## 8. Acceptance tests / definition of done

- [ ] Upload/import a valid clip manifest; errors identify broken paths and duplicate IDs.
- [ ] Play a ~3–5-second WAV clip and label six-category primary emotion, optional different secondary emotion, and strength 1–5.
- [ ] Annotators can mark `uncertain` / `unusable`, skip, resume, and correct their own response via versioned history.
- [ ] Every clip has at least two independent assignments; annotators cannot see peers' ratings or outcomes before submission.
- [ ] Saved annotations survive application restart.
- [ ] `annotations.csv` and `labels.csv` export with the documented headers and correct sample values.
- [ ] Strength aggregation is separate from emotion probabilities; winner labels are never generated by the tool.
- [ ] Missing/ambiguous audio is clearly flagged rather than assigned fabricated emotions.
- [ ] A 10–20-clip two-annotator pilot passes end-to-end, with disagreement and completion reports.

## 9. Dependencies / future extensions

**Upstream:** The source/segmentation workstream must provide approved, clearly single-speaker clips and the input manifest. The tool can be tested early using legally shareable synthetic/test recordings.

**Downstream:** The dataset workstream joins annotations back to `clips.csv` (via `clip_id`), then to speaker/side/debate outcomes (via IDs). Aggregate duration-weighted emotional distributions and average strength **at speaker/debate level**, not at individual clip level. Any correlation with winning is exploratory and requires independently verified outcomes across enough independent debates.

**Deferred features:** Automated model suggestions (do not show before independent labeling), separate perceptual subscales for clarity/confidence/pacing, multi-language labels, public accounts, video review, and real-time model inference.

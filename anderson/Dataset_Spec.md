# DebateLens — Custom Debate Audio Dataset Specification

**Status:** Proposed pilot · **Dataset target:** ~30 minutes of usable, single-speaker debate audio · **Core reference:** CREMA-D · **Primary goal:** Evaluate a CREMA-D-trained speech-emotion model on real debate speech and explore relationships between vocal expression and independently determined debate outcomes.

## Project modules and specification ownership

This document is the **parent specification** for building the pilot debate dataset. The human rating interface is a **separate, explicitly scoped module**:

- **[DebateLens — Human Audio Annotation Tool Specification](./Annotation_Tool_Spec.md)** — UI, annotation rules, 1–5 vocal delivery-strength ratings, assignments, API/storage, consensus exports, and parallel teammate/subagent contracts.
- **Upstream owner:** Source collection, usage rights, audio extraction, speaker isolation, transcript/timestamp alignment, `clips.csv` production, and clip QC. These are prerequisites for the annotation tool, not features it must implement.
- **Downstream owner:** CREMA-D model evaluation, emotion/strength analysis, and verified debate-outcome correlation. The annotation tool does not invent outcomes or train the model.

**Handoff:** Upstream exports approved WAV files and `clips.csv` → annotation app imports and produces `annotations.csv` + `labels.csv` → downstream joins on stable IDs to evaluate models and aggregate by speaker/debate.

## 1. Scope and deliverables

Create a small, diverse collection of short speech clips drawn from publicly viewable **high-school/college debate competitions** and **political debates**. Each clip should contain one identifiable speaker and be formatted for the same inference pipeline used on CREMA-D.

**Target quantities:**

- Approximately **30 minutes of usable speech** (1,800 seconds), **not** 30 minutes of source video including interruptions.
- Target **3–5-second clips**, nominally **4 seconds** (~450 clips at 4 seconds each). Permit natural sentence/phrase boundaries rather than cutting words mechanically.
- Aim for **multiple debates, speakers, speaking styles, and recording environments** rather than many clips from one speech.
- Six CREMA-D-compatible emotion categories: `ANG`, `DIS`, `FEA`, `HAP`, `NEU`, `SAD`.
- Each clip is independently rated by **at least two human annotators** (three where practical); each may select one primary and optional secondary emotion.
- Preserve source links, clip timestamps, speaker IDs, debate IDs, and any independently verified debate outcome.

**Deliverables:** Source registry (`sources.csv`), segmented WAV clips, clip manifest (`clips.csv`), individual annotation records (`annotations.csv`), aggregated labels (`labels.csv`), debate outcomes (`debates.csv`), processing scripts, and a short dataset card documenting provenance, limitations, and permissions.

## 2. Source selection

**Candidate sources:**

1. Recorded **high-school/college competitive debates** with published ballots, official round results, or judging sheets.
2. **Political debates** with accessible video; prefer independent post-debate audience polling explicitly asking who won rather than election results or subjective narratives.

**Selection criteria:**

- Clear, intelligible English speech from identifiable, separable speakers.
- A stable full-length source, timestampable recording, and enough uninterrupted speech for useful segmentation.
- Record source attribution and any applicable permissions/licensing. **Publicly watchable on YouTube does not automatically mean downloadable or redistributable.** Use permitted downloads, creator/organizer permission, or officially released media; don't bypass platform access controls.
- Seek diversity of speaker identity and speaking styles. Record **self-reported or verified demographic metadata only**, where appropriate and necessary; otherwise use `unknown`. Do **not infer race/ethnicity, gender identity, or age from appearance or voice**. Avoid publishing sensitive demographic data about minors; obtain any required permissions for high-school footage.
- Avoid selection based solely on unusually dramatic or emotional moments. Sample speech intervals systematically to reduce selection bias.

**Source-level target:** Prefer at least 6–10 independent debates where feasible, balanced across debate types. This is a sampling goal, not a statistical guarantee.

## 3. Automated ingest and segmentation pipeline

```text
Permitted source video/audio
  → save source metadata and provenance
  → extract audio (FFmpeg)
  → resample to mono 16 kHz WAV
  → identify speech (Silero VAD)
  → diarize speaker turns (pyannote or manual speaker tracking)
  → transcribe/time-align (Whisper / WhisperX, optional)
  → cut ~3–5 s single-speaker clips at phrase/pause boundaries
  → filter silence, applause, overlapping speakers, severe clipping/noise
  → human quality-control pass
  → deliver anonymized/ID-based clips for annotation
```

**Key technical decisions:**

- **Diarization identifies who is speaking; it does not remove noise.** Use voice activity detection plus manual quality checks. If applause/interruptions or overlapping voices dominate, discard the segment rather than assuming perfect source separation.
- Preserve **original audio** and timestamps. Do not aggressively denoise or normalize expressiveness away; use the **same resampling, padding/truncation, and amplitude-processing rules** for CREMA-D training and debate inference.
- Prefer approximately one phrase or sentence per clip; if too long, split at pauses. Do not cut midword. Reject samples too short to judge reliably.
- Clips must retain `debate_id`, `speaker_id`, `speech_id`, original start/end times, and source URL.
- A long debate is a continuous event even though the classifier receives short windows. Maintain chronological clip order so emotion trajectories and speech-level aggregates can be reconstructed.

## 4. Annotation application and workflow

**Implementation reference:** [Human Audio Annotation Tool Specification](./Annotation_Tool_Spec.md) is the authoritative build contract for this module. It specifies the React/FastAPI-style interface, six CREMA-D emotions, optional secondary emotion at half primary weight, **independent 1–5 vocal delivery strength rating**, `uncertain`/`unusable` statuses, unbiased annotation queues, aggregation, API endpoints, and parallelizable teammate tasks.

Every approved clip should receive at least two independent ratings. Annotators must not see debate outcomes, model predictions, or each other's ratings prior to submission. Keep strength distinct from emotion and from actual debate quality. Preserve original annotations and disagreement records.

## 5. CSV schemas

### `sources.csv` — source recordings

```csv
source_id,source_url,title,debate_type,recording_date,license_permission,access_notes
SRC001,https://www.youtube.com/watch?v=EXAMPLE,Example Debate,college,2025-01-01,permission_pending,replace with verified metadata
```

### `debates.csv` — event/outcome metadata

```csv
debate_id,source_id,side_a,side_b,outcome_type,winner_side,result_value,result_source_url,outcome_confidence
D001,SRC001,affirmative,negative,official_judge_decision,affirmative,,https://example.org/official-result,verified
```

Allowed `outcome_type` examples: `official_judge_decision`, `official_ballot_score`, `post_debate_audience_vote`, `post_debate_poll`, `unknown`. Never substitute presidential election results for who won a specific debate. If there is no defensible outcome, use `unknown` and a blank winner.

### `clips.csv` — one record per audio segment

```csv
clip_id,debate_id,source_id,speech_id,speaker_id,side,start_sec,end_sec,audio_path,transcript,qc_status
C0001,D001,SRC001,SP001,S01,affirmative,32.1,36.2,clips/C0001.wav,,approved
```

`start_sec`/`end_sec` reference the **original source** timeline. Save exported audio at 16 kHz, mono WAV. Avoid personally identifying details in filenames.

### `annotations.csv` — independent human ratings

```csv
annotation_id,clip_id,annotator_id,primary_emotion,secondary_emotion,strength,status,reason,notes,submitted_at,version
AN0001,C0001,A01,ANG,NEU,4,valid,,,2026-12-01T19:00:00Z,1
AN0002,C0001,A02,ANG,,3,valid,,,2026-12-01T19:03:00Z,1
```

### `labels.csv` — aggregated per-clip labels

```csv
clip_id,n_assigned,n_valid_raters,n_uncertain,n_unusable,p_ANG,p_DIS,p_FEA,p_HAP,p_NEU,p_SAD,consensus_emotion,mean_strength,strength_n,agreement_flag
C0001,2,2,0,0,0.8333,0,0,0,0.1667,0,ANG,3.5,2,ok
```

Probabilities are **human-label weights**, not model confidence scores. `mean_strength` is a separate average of valid 1–5 delivery ratings. The annotation tool spec defines the full validation, abstention, revision, and export rules. Example rows are illustrative, not actual recordings/results.

## 6. Debate outcome policy and aggregation

**Most reliable outcome:** An official winner or ranked judge ballot for a competitive debate, linked to an organizer's result. Store the **side/team-level result**; a single clip does not independently "win."

**For political debates:** A post-debate poll specifically measuring perceived debate winner can serve as an **audience perception metric**, but record the poll's question, sample, methodology, and source. Avoid assigning winners by subjective consensus or later election performance. For multi-candidate debates, either retain the multi-way result or exclude from a binary A/B winner experiment.

**Compute speaker/side emotion distributions** from all approved clips attributed to that speaker/side. Average per-clip soft labels **weighted by the amount of valid speech audio** (seconds), so longer sampled speech does not receive the same weight as an extremely short snippet. For fairer comparisons, sample roughly equal usable durations per side and report the sampled duration.

**Example research output:** `speaker_id`, `debate_id`, `n_clips`, `speech_seconds`, `mean_p_ANG`, ... `mean_p_SAD`, `side_won`, `outcome_type`.

**Important limitations:**

- **Emotion is not debate quality**, and an observed correlation does not imply causation.
- **~30 minutes is a pilot dataset**, not enough to make robust win-rate claims, especially if it covers only a handful of independent debates.
- Winner labels are at **debate/side level**; don't inflate sample size by treating hundreds of clips from one debate as independent wins.
- If training a future winner predictor, split by **whole debate and preferably speaker**, never by individual clip.
- Distinguish actor-trained emotion model **predictions** from independently collected **human ground truth**.

## 7. Milestones and task ownership

| Phase | Work | Acceptance criteria |
|---|---|---|
| A — Source registry | Collect candidate footage, permissions, official result links | Usable source list, verified or `unknown` outcomes |
| B — Automated processing | Audio extraction, VAD, diarization, transcription, segmentation | Reproducible scripts producing 16-kHz mono WAV + `clips.csv` |
| C — Clip QC and annotation app | Import approved clips; collect independent primary/secondary emotions **and 1–5 delivery strength** | ~30 minutes approved clips; ≥2 independent ratings each; working app per [tool spec](./Annotation_Tool_Spec.md) |
| D — Dataset consolidation | Aggregate weighted emotions and independent strength ratings; audit consistency | `annotations.csv` + `labels.csv` + data card |
| E — Model and analysis | Run CREMA-D classifier, compare to labels, aggregate by speaker/debate | Macro-F1/confusion matrix; exploratory descriptive outcome analysis |

**Suggested five-person ownership:** (1) source/outcome verification, (2) ingest/FFmpeg/VAD, (3) diarization/clips/QC, (4) annotation UI, assignments, and strength rubric, (5) CSV aggregation/model evaluation. All members contribute to blind labeling.

## 8. Definition of done

- [ ] ~30 minutes of approved, single-speaker debate speech from multiple independent debates.
- [ ] Audio clips exported as 16-kHz mono WAV and aligned to original source timestamps.
- [ ] Every clip assigned a stable clip, speaker, speech, debate, and source ID.
- [ ] At least two independent emotion **and vocal delivery strength** ratings per included clip, with uncertainty captured.
- [ ] Primary/secondary ratings converted into documented soft labels, with separate averaged strength ratings.
- [ ] Every outcome label supported by a source and labeled by outcome type; unknowns left unknown.
- [ ] Baseline CREMA-D model evaluated on the human-labeled debate clips.
- [ ] Speaker/debate emotion distributions reported with sample sizes and limitations.
- [ ] Original media usage, privacy, permissions, and redistribution limitations documented.

**Out of scope for this pilot:** A scientifically validated live win-probability predictor, definitive claims about ethnicity/gender effects, causal claims about emotion causing wins, and fully automated ground-truth emotion annotation.

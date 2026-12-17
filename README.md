# DebateLens

**Hearing the tone of a debate.** DebateLens is a speech-emotion model for competitive debate audio, plus the tools the
GDG Collab AI/ML Fall 2026 cohort built around it:
- a pipeline that turns debate recordings into short clips
- a web tool for rating those clips blind
- a training setup that adapts a model trained on acted emotion to real debates
- a live demo that shows a speaker's emotional mix as they talk

<p>
  <img alt="Python" src="https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white">
  <img alt="PyTorch" src="https://img.shields.io/badge/PyTorch-WavLM-EE4C2C?logo=pytorch&logoColor=white">
  <img alt="React" src="https://img.shields.io/badge/demo-React%20%2B%20FastAPI-61DAFB?logo=react&logoColor=white">
  <img alt="Model" src="https://img.shields.io/badge/model-release%20v1-6f42c1">
</p>

## Results

The model is WavLM base+ with a 6-emotion head (angry, disgust, fear, happy, neutral, sad). It was first trained
on the CREMA-D crowd votes, then fine-tuned on 122 debate clips rated by the team.

**Debate audio**, tested on 47 clips from two debates the model never saw:

| | Matches raters' top label | KL to rater distribution ↓ | Neutral clips called angry | Angry clips caught |
|---|---|---|---|---|
| Always answer "neutral" | 87% | – | 0 / 40 | 0 / 5 |
| CREMA-D model, no debate training | 79% | 0.32 | 9 / 40 | 5 / 5 |
| **Fine-tuned on debate clips** | **94%** | **0.14** | **0 / 40** | 3 / 5 |

**CREMA-D test set** (14 held-out actors): 72% agreement with the listeners' majority vote, and 41% with the
actor's intended emotion. That is about as well as human listeners do from audio alone.

Debates are mostly neutral, so "always neutral" is the bar to beat. Before fine-tuning, the model read intense
but calm delivery as anger. Fine-tuning fixed that and kept most of the genuinely heated moments. The test set
is small, so treat the exact percentages as rough. Details are in [`tyler/`](tyler).

## How it fits together

```mermaid
flowchart LR
    A[Debate recordings] -->|pipeline/ingest.py| B[16 kHz rounds]
    B -->|mark speakers + make_clips.py| C[3–5 s clips]
    C -->|annotation tool| D[Soft labels<br/>2–3 raters per clip]
    E[CREMA-D<br/>acted emotion] -->|train.py| F[Base model]
    D -->|prepare_debatelens.py + train.py| G[Debate-tuned model]
    F --> G
    G -->|demo server| H[Live demo]
```

| Folder | What it is | Start here |
|---|---|---|
| [`anderson/pipeline`](anderson/pipeline) | Downloads permitted recordings, then cuts single-speaker clips at pauses | [README](anderson/pipeline/README.md) |
| [`anderson/annotation_tool`](anderson/annotation_tool) | Hosted web app for marking speakers and rating clips blind, with results and exports | [README](anderson/annotation_tool/README.md) |
| [`tyler`](tyler) | The emotion model: CREMA-D training, debate fine-tuning, evaluation, diarization | [README](tyler/README.md) |
| [`anderson/demo`](https://github.com/RishikaGautam/GDG-AI-ML-Fall-2026/tree/demo/anderson/demo) *(demo branch)* | Live web demo: mic or file, emotion circles, end-of-debate comparison | [README](https://github.com/RishikaGautam/GDG-AI-ML-Fall-2026/blob/demo/anderson/demo/README.md) |
| [`audio-features`](https://github.com/RishikaGautam/GDG-AI-ML-Fall-2026/tree/audio-features) *(branch)* | Pitch, energy, pause and voice-quality features per speaker | [script](https://github.com/RishikaGautam/GDG-AI-ML-Fall-2026/blob/audio-features/audio-features/audio-features.py) |

## Quick start

**Get the trained model:** download `debatelens-tone-v1.pt` from the
[latest release](https://github.com/RishikaGautam/GDG-AI-ML-Fall-2026/releases/latest). It is 380 MB, too big to
keep in git.

**Score a debate recording:**
```bash
cd tyler
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python infer.py --ckpt debatelens-tone-v1.pt --audio debate.wav --out windows.csv --ema 0.3
```
Add `--segments segments.csv` to score speaker turns instead of sliding windows. You can get the turns from
[`diarize.py`](tyler/diarize.py) (pyannote, set up in its own environment).

**Run the live demo:** see the [demo README](https://github.com/RishikaGautam/GDG-AI-ML-Fall-2026/blob/demo/anderson/demo/README.md).
Put the checkpoint at `anderson/demo/models/best.pt`, then run `docker compose up --build -d`.

## Data

- **CREMA-D:** downloaded separately (see [`tyler/README.md`](tyler/README.md)).
- **Debate clips:** cut from public debate recordings. The pipeline only downloads sources marked as permitted (see
  [`pipeline/SUBMITTING.md`](anderson/pipeline/SUBMITTING.md)).
- **What's in git:** only the labels. The audio stays out, and so do the clips the team rated.

## Team

GDG Collab AI/ML, Fall 2026 cohort:
- **Rishika Gautam:** repository owner
- **Anderson Liu:** recording pipeline, annotation tool, live demo
- **Tyler Ly:** emotion model (training, debate fine-tuning, evaluation, diarization)
- **Krisha Singhal:** audio model research
- **Shorya Jain and Rishab Narayana:** audio feature extraction

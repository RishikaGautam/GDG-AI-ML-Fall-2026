# Debate emotion recognition

**Download the trained model:** `debatelens-tone-v1.pt` from the
[latest release](https://github.com/RishikaGautam/GDG-AI-ML-Fall-2026/releases/latest). It was trained on CREMA-D, then
fine-tuned on the team's rated debate clips.

## Results

Held-out debates D007 and D012 (47 clips, 4 speakers the model never trained on):

| Model | Matches raters | KL ↓ | Neutral called angry | Angry caught |
|---|---|---|---|---|
| Always "neutral" | 87% | – | 0 / 40 | 0 / 5 |
| CREMA-D only (`runs/wavlm_base`) | 79% | 0.32 | 9 / 40 | 5 / 5 |
| + debate fine-tune (`runs/debate_ft`) | **94%** | **0.14** | **0 / 40** | 3 / 5 |

On the CREMA-D test set (14 held-out actors) the base model gets 72% against the listeners' majority vote. Against
the actor's intended emotion it gets 41%, which is about what human listeners manage from audio alone.

The per-speaker correction (`speaker_relative.py`) helped the CREMA-D-only model, but it made the fine-tuned model
worse (KL 0.139 → 0.170), so the fine-tuned model's raw output is what gets used.

## How it works

A pretrained speech encoder (WavLM by default) with a learned layer mix, attention pooling and a
6-emotion head. It is trained on CREMA-D **voice-only** crowd votes as soft labels, using KL loss
and actor-disjoint splits, then calibrated with a fitted temperature.

## Setup
```bash
pip install -r requirements.txt
git lfs install && git clone https://github.com/CheyneyComputerScience/CREMA-D.git
```
Needs a GPU for reasonable training time (WavLM base+ fits in about 8 GB at batch size 16).

## 1. Build soft labels from voice-only votes
```bash
python crema_votes.py --responses CREMA-D/finishedResponses.csv \
    --audio_dir CREMA-D/AudioWAV --out crema_voice_votes.csv
```
Uses only `queryType == 1` (voice-only) responses, smooths the counts (`--alpha 0.5`) and drops
clips with fewer than 3 voice raters. It also prints how often the crowd majority matches the
actor's intended emotion.

## 2. Train
```bash
python train.py --votes crema_voice_votes.csv --out runs/wavlm_base \
    --noise_dir data/musan/noise --rir_dir data/RIRS_NOISES
```
- Phase 1 trains only the head with the encoder frozen. Phase 2 fine-tunes the top 4 encoder layers.
- Augmentation: room reverb plus background noise at 5–20 dB SNR. Point `--noise_dir` at crowd,
  applause and babble recordings (e.g. MUSAN) and `--rir_dir` at room impulse responses
  (e.g. OpenSLR 28). Without them it falls back to white noise and no reverb.
- Outputs `best.pt` (with the fitted temperature), `splits.csv` and `metrics.json`.

Metrics: `kl` (distance to the crowd distribution) is the one used to pick the best checkpoint.
`acc_vs_crowd` compares against the listeners' majority vote. `uar_vs_intended` and
`macro_f1_vs_intended` compare against the actor's intended emotion. Expect intended-label
scores to be modest: human listeners only reach about 41% audio-only.

## 3. Run on debate audio
Per segment, from your timestamped transcript or diarization (columns `start,end[,speaker,text]`):
```bash
python infer.py --ckpt runs/wavlm_base/best.pt --audio debate.wav \
    --segments debate_segments.csv --out segments_scored.csv
```
Or sliding windows over the whole file, with EMA smoothing:
```bash
python infer.py --ckpt runs/wavlm_base/best.pt --audio debate.wav --out windows.csv --ema 0.3
```

## 4. Debate data: build, measure, fine-tune
1. **Build the table.** From the DebateLens export (unzipped to `data/debatelens/`, clips already cut):
   ```bash
   python prepare_debatelens.py --export data/debatelens --out debate_votes.csv
   ```
   Or from the team's `results.csv` (one row per clip, soft labels already in it),
   with one recording per debate in `debates/` named by id (`D003.mp3`, `D007 - title.mp4`, ...):
   ```bash
   python build_from_results.py --results results.csv --audio_dir debates \
       --test_debates D007,D012 --out debate_votes.csv
   ```
   Or, from a CSV of individual ratings (one row per rating with `source,start,end,speaker,label`,
   or one row per clip with `--label_cols rater1,rater2,rater3`). It cuts 16 kHz clips, smooths the
   votes like `crema_votes.py`, prints rater agreement and holds out the speakers you name:
   ```bash
   python build_debate_table.py --ratings debate_ratings.csv --out debate_votes.csv \
       --clips_dir data/debate_clips --test_speakers "Alice,Bob"
   ```
2. **Baseline**: score the CREMA-D model on the held-out speakers before any debate training:
   ```bash
   python evaluate.py --ckpt runs/wavlm_base/best.pt --table debate_votes.csv --split test \
       --fit_temperature_on val --out runs/wavlm_base/debate_test_preds.csv
   ```
3. **Fine-tune** from the CREMA-D checkpoint (train.py uses the table's `split` column). This is the run behind
   the results above. Only the head is trained, which is the safer choice with about 120 training clips. It takes
   about 3 minutes on an M-series Mac.
   ```bash
   caffeinate -i .venv/bin/python train.py --votes debate_votes.csv --out runs/debate_ft \
       --init_ckpt runs/wavlm_base/best.pt --epochs_frozen 10 --epochs_finetune 0 --max_seconds 5
   ```
   Then run step 2 again with `--ckpt runs/debate_ft/best.pt` and compare.
4. **Speaker correction** (optional): checks whether removing each speaker's usual lean helps:
   ```bash
   python speaker_relative.py --preds runs/debate_ft/debate_test_preds.csv
   ```
   Add `--causal` to simulate live use, where only earlier segments are known.

`acc_vs_crowd` counts a clip as correct if the model picks any of the raters' tied top labels.

## 5. Who is speaking (diarization)
`diarize.py` finds speaker turns with pyannote (`speaker-diarization-community-1`). It writes `start,end,speaker`
segments that `infer.py --segments` reads. Keep it in a separate environment, because pyannote pins its own
PyTorch:
```bash
python3 -m venv .venv-diar && .venv-diar/bin/pip install pyannote.audio
.venv-diar/bin/hf auth login     # after accepting the model's terms on Hugging Face
.venv-diar/bin/python diarize.py --audio debate.mp3 --out debate_segments.csv --num_speakers 2
```
Pass `--num_speakers` when you know it. Without it, crowd noise can show up as extra "speakers" that talk for
under a minute.

## Next steps
1. **More ratings.** 44 of the 191 rated clips have only one rater, and three debates (D010, D011, D021) are
   unrated. Getting them to 2–3 raters is the cheapest improvement.
2. **Unfreeze the top encoder layers** once there are a few hundred debate clips. With about 120, the model only
   memorizes them.
3. **Naturalistic training data** (MSP-Podcast, IEMOCAP), converted to the same table format
   (`path, actor, intended, p_ANG..p_SAD`).
4. **Live speaker detection** in the demo: a continuous debate mode with a fixed number of speakers. Speakers
   would be labeled automatically in 5 s increments and re-checked with `diarize.py` when the debate stops.

# DebateLens demo: how it works and how to run it with our model

The demo is a local web app. Two people debate in turns. A speech-emotion model scores each turn in
3-second windows, the screen shows the speaker's emotion mix as circles that split and merge, and the
last screen compares Person A with Person B.

It currently runs on a **placeholder model** (emotion2vec+, pretrained, not trained by us). Section 4
explains how to switch to our trained checkpoint.

## 1. Screens

| Route | Screen | What happens |
|---|---|---|
| `#/` | Home | Title, research question, methodology. All text is in `web/src/content.js`. The footer shows which model is loaded, and a red FAKE SCORER badge if the fake scorer is running. |
| `#/new` | Setup | Names for side A and side B (defaults "Person A" and "Person B") and an optional motion. |
| `#/debate` | Turns | One turn at a time; A speaks first and the sides then alternate. For each turn, use the **live mic** or **upload an audio file**. After a turn: *Next speaker*, *Redo this turn*, or *End debate*. |
| `#/analysis` | Analysis | Person A vs Person B, with CSV/JSON download and *New debate*. |

The whole debate is saved in the browser's localStorage, so a page refresh doesn't lose it. *New debate*
clears it.

### The circles (`web/src/EmotionBubbles.jsx`)
- A turn starts as one grey **Neutral 100%** circle.
- Each circle's area is proportional to that emotion's share. Together the circles fill about 45% of the canvas.
- An emotion that reaches **3%** splits off the largest circle and grows. One that drops below **2%** shrinks back into the largest circle and disappears.
- Motion: a soft pull toward the centre, collision pushes between circles, a slight idle wobble.
- A toggle chooses what the circles show:
  - **This turn:** the average over every window so far, weighted by window length.
  - **Right now:** a moving average that weights recent windows most (each new window counts for half).
- The other speaker's running total is shown smaller, to the side.

### Analysis screen (`web/src/Analysis.jsx`, helpers in `web/src/analysis.js`)
- **Emotion mix:** each person's overall mix across all their turns (silent windows skipped), shown as circles and % bars.
- **Timeline:** a chart of the whole debate, with turns shaded by speaker.
- **A vs B table:**
  - speaking time
  - dominant emotion
  - % non-neutral (1 − Neutral)
  - variability: the average change in emotion mix from one window to the next
  - most emotional moment: the window with the highest non-neutral score
  - the % for each emotion, with the difference
- **Summary:** a short plain-English summary and a caption saying the result is exploratory. It does not pick a winner.

## 2. How audio flows

```
browser                                         server (FastAPI, :8100)
mic  -> AudioWorklet -> 16 kHz float32 ─┐
file -> decodeAudioData -> 16 kHz ──────┴─ POST /api/score ─> 3 s windows, 1 s hop ─> scorer ─> probs
```
- **Live mic:** every second the browser sends the last 3 s. A tick is skipped while a request is still running, so slow models drop updates instead of queueing them.
- **Upload:** the browser sends the whole file once, then plays it and reveals each window when playback passes it, so it looks live. *Skip to end* reveals everything.
- **Silence:** windows quieter than −45 dBFS (`DEMO_SILENCE_DB`) come back `silent` and are ignored, so pauses don't count as Neutral.
- **Decoding:** the browser decodes and resamples all audio, so the server needs no ffmpeg.

API:
- `GET /api/info` returns the model name, emotions, window settings and a `fake` flag.
- `POST /api/score?win=3&hop=1`: the body is raw little-endian float32 mono PCM at 16 kHz. It returns `{duration, windows: [{start, end, rms_db, silent, probs: {ANG..SAD}}]}`.

## 3. Run it
```bash
git fetch && git switch demo
cd anderson/demo
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m server.fetch_model        # placeholder model, ~373 MB, once
(cd web && npm install && npm run build)      # once, and after any frontend change
.venv/bin/python -m server                    # open http://localhost:8100 in Chrome
```
- Use Chrome.
- The mic works on `localhost` without HTTPS. On any other address the browser blocks it unless the page is served over HTTPS.
- Frontend work: keep the server running and use `cd web && npm run dev` (http://localhost:5173, hot reload). `node web/mock-server.mjs` is a stand-in API that needs no model.
- Tests: `.venv/bin/pip install pytest httpx && .venv/bin/python -m pytest -q tests`.

### Or run it in Docker (our model, CPU)
```bash
cd anderson/demo
mkdir -p models && cp /path/to/runs/debate_ft/best.pt models/best.pt   # models/ is gitignored
docker compose up --build -d      # first build ~5–10 min; then open http://localhost:8100
docker compose logs -f            # watch it start; `docker compose down` to stop
```
- The image builds the web app, installs CPU-only torch, and downloads WavLM's base weights at build time, so it runs offline.
- The checkpoint is mounted, not baked in: replace `models/best.pt` and run `docker compose restart`.
- It listens on `127.0.0.1:8100` only. The mic works because the browser sees `localhost`.
- `DEMO_TEMPERATURE` is set in `docker-compose.yml` (0.75, fitted on our held-out clips).
- CPU only: Docker on a Mac can't use the Apple GPU. Measured in the container: about 0.4 s per 3 s window.

**Public link for other people:** `docker compose --profile public up -d` also starts a Cloudflare quick tunnel.
Get the address with `docker compose logs tunnel | grep trycloudflare` (an `https://….trycloudflare.com` URL; the mic works because it's HTTPS).
- The scoring still runs on the computer running Docker: the link works only while it's on, and the address changes on each restart.
- Anyone with the link can use it. It serves only the demo and the model, never the team's rated clips.
- Round trip through the tunnel was ~0.8 s per window; live mode skips a tick when a request is still running, so remote mics may update less often. Uploads are unaffected.
- Stop the public link only: `docker compose stop tunnel`.

**Several people at once** (measured on an M-series Mac, in Docker): one model is loaded and shared, and each person's
debate lives in their own browser, so debates never mix. The model takes one 3 s window at a time, first come first served,
so a long upload and live mics take turns window by window. Up to 3 live mics: every update arrives (~0.7 s each).
5 live mics: each gets ~2 updates every 3 s. During someone's 2-minute upload, live mics still update (~0.7 s); the upload
takes longer (~40 s instead of ~30 s). Memory stays ~0.9 GB however many people connect.

## 4. Swap the placeholder for our model

Each model is a small "scorer" class in `server/scorers.py` with `logits(wav)` and `score(wav)`. The
environment variable `DEMO_SCORER` picks one:

| `DEMO_SCORER` | Model |
|---|---|
| `emotion2vec` (default) | Placeholder: emotion2vec+ base, ONNX export, about 0.2 s per window on CPU. |
| `tyler` | **Our checkpoint** from `tyler/train.py`, loaded with `tyler/infer.py`'s `load_model`. |
| `fake` | Loudness only, for UI work. |

Steps:
1. Install our model's dependencies into the demo's environment:
   ```bash
   .venv/bin/pip install -r ../../tyler/requirements.txt
   ```
2. Run the server with the checkpoint:
   ```bash
   DEMO_SCORER=tyler DEMO_CKPT=/path/to/runs/wavlm_base/best.pt .venv/bin/python -m server
   ```
3. Check that the home page footer, or `curl localhost:8100/api/info`, says `GDG's microsoft/wavlm-base-plus (CREMA-D + debate clips, T=…)` (`CREMA-D` alone for a checkpoint that wasn't fine-tuned).

What the checkpoint needs: it must be the file `train.py` saves, with `state_dict` and `meta` containing
`encoder`, `emotions` (the same 6 codes, any order; they are reordered automatically), `normalize`,
`use_attention_mask` and `temperature`.

| Setting | Default | Notes |
|---|---|---|
| `DEMO_DEVICE` | `cuda` if available, otherwise `cpu` | `mps` works on Apple Silicon (tested with a dummy model). Live mode needs one window scored per second; WavLM base+ on a GPU, or `mps`, has room to spare. |
| `DEMO_TEMPERATURE` | the `temperature` saved in the checkpoint | That value is fitted on CREMA-D. To fit it on our debate clips instead, see section 5. |

- **Offline:** `load_model` reads the encoder config from Hugging Face. It's cached after training, so add `HF_HUB_OFFLINE=1` to run without internet on demo day.
- **What I tested:** the `tyler` path end to end with a tiny random WavLM in place of a trained checkpoint: loading, emotion reordering, CPU and `mps`, `/api/score`, and calibrate. A real trained checkpoint hasn't been run through it yet.

To add a different model, write a class with `name`, `fake = False`, `logits(wav) -> np.ndarray` (in
`EMOTIONS` order) and `score(wav) -> {code: prob}`, then add a branch for it in `load_scorer()`.

## 5. Our rated clips and fitting the softening setting (temperature)

**Getting the clips:**
- On the annotation site, anyone signed in opens **Results → "Download rated clips + training table (.zip)"**.
- The zip contains:
  - `clips/`: every kept, rated clip as 16 kHz mono WAV (audio only)
  - `debate_table.csv`: in `tyler/data.py`'s format (`path, actor, intended, p_ANG..p_SAD`, plus `debate_id`, `n_valid_raters`, `edited`)
  - `labels.csv` and a README
- Team edits from the Results page are applied.
- For evaluation, use rows with `n_valid_raters >= 2`.
- Don't share the audio outside the team.

**Fitting the temperature to our data** (works with either model):
```bash
unzip debatelens_training_data.zip -d rated
DEMO_SCORER=tyler DEMO_CKPT=best.pt .venv/bin/python -m server.calibrate \
    --table rated/debate_table.csv --audio-dir rated
```
- It prints the model's agreement with our raters at T=1, the best-fitting T, and the result on each held-out debate.
- Start the server with `DEMO_TEMPERATURE=<T>`.
- A T that maximizes fit can make every emotion look alike. The placeholder's best fit was 12, but we use 8 so clips stay distinct (see the comment in `scorers.py`).
- Placeholder baseline, measured Dec 10 on 97 clips: its top emotion matches the raters' majority **53%** of the time, against **47%** for always saying Neutral. It rarely says Disgusted or Afraid. Our model should beat both numbers.

## 6. Demo-day checklist
- Use Chrome on the laptop running the server. Allow the mic and choose the right input device.
- Do a 20-second test turn with the mic and with an uploaded file before presenting.
- Untested so far: a real microphone (only Chrome's fake mic was tested), MP3/M4A uploads (only WAV was tested), and projector sizing.
- Quiet room: silent windows are skipped, but background noise still gets scored.
- Close other heavy apps if running the model on CPU.

## 7. Files
```
anderson/demo/
  server/app.py         API: /api/info, /api/score, serves web/dist
  server/scorers.py     emotion2vec (placeholder), tyler (our model), fake; temperature
  server/calibrate.py   fit temperature on human-rated clips
  server/fetch_model.py download placeholder model (checksum checked)
  Dockerfile, docker-compose.yml   our model in a CPU container (section 3)
  tests/                backend tests
  web/src/              React app: Home, Setup, Debate, Analysis, EmotionBubbles, analysis.js, audio.js, content.js
  web/mock-server.mjs   stand-in API for frontend work
```

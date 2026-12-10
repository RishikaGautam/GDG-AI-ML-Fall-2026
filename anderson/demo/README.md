# DebateLens live demo

Two people take turns speaking (live mic or an uploaded audio file). A speech-emotion model scores the
audio in 3 s windows (1 s hop); the current speaker's emotion mix is shown as splitting circles, and the
end screen compares Person A vs Person B.

Runs on a laptop: no GPU, no torch, about 0.2 s per window on an M-series CPU.

## Run
```bash
cd anderson/demo
uv venv .venv && uv pip install -p .venv/bin/python -r requirements.txt   # or python -m venv + pip
.venv/bin/python -m server.fetch_model        # ~373 MB, once
(cd web && npm install && npm run build)      # once, or after frontend changes
.venv/bin/python -m server                    # http://localhost:8100
```
Use Chrome. Mic access works on `localhost` without HTTPS.

Frontend development: run the server as above, then `cd web && npm run dev` (http://localhost:5173, `/api`
proxied to :8100). `node web/mock-server.mjs` is a no-model stand-in for the API.

## Model
`DEMO_SCORER` picks the scorer:

| Value | Model |
|---|---|
| `emotion2vec` (default) | [emotion2vec+ base](https://huggingface.co/emotion2vec/emotion2vec_plus_base), ONNX export. Pretrained; not trained on CREMA-D or our data. Its 9 labels are mapped to our 6 (`other`, `surprised`, `unknown` dropped, rest renormalized). |
| `tyler` + `DEMO_CKPT=path/best.pt` | Tyler's WavLM checkpoint from `tyler/train.py`. Needs `pip install torch transformers`. |
| `fake` | Loudness only, for UI work. The UI shows a FAKE badge. |

The raw emotion2vec+ is near 100% sure on most windows, so scores are softened with a temperature
(`DEFAULT_T = 8` in `server/scorers.py`, override with `DEMO_TEMPERATURE`). Refit it as more clips get
rated: download the training table from the annotation site, then
`python -m server.calibrate --table <table.csv> --audio-dir <unzipped folder>`.
On our 97 rated clips (Dec 10) its top emotion matched the raters' majority 53% of the time
(always answering Neutral: 47%); it under-calls Disgusted and Afraid.

Windows quieter than `DEMO_SILENCE_DB` (default −45 dBFS) are marked silent and don't count as Neutral.

## API
- `GET /api/info` → model name, emotions, window settings.
- `POST /api/score?win=3&hop=1`, body = raw little-endian float32 mono PCM at 16 kHz → `{duration, windows: [{start, end, rms_db, silent, probs}]}`.

The browser does all decoding/resampling (uploads via `decodeAudioData`, mic via an AudioWorklet), so the
server needs no ffmpeg.

## Tests
```bash
uv pip install -p .venv/bin/python pytest httpx && .venv/bin/python -m pytest -q tests
```

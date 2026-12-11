# DebateLens live demo

Two people take turns speaking (live mic or an uploaded file). A speech-emotion model scores each turn in
3 s windows, shown as splitting emotion circles, and the end screen compares Person A with Person B.

```bash
cd anderson/demo
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m server.fetch_model        # placeholder model, once
(cd web && npm install && npm run build)
.venv/bin/python -m server                    # http://localhost:8100 in Chrome
```

With our trained checkpoint: `DEMO_SCORER=tyler DEMO_CKPT=path/best.pt .venv/bin/python -m server`
(after `pip install -r ../../tyler/requirements.txt`).

In Docker: put the checkpoint at `models/best.pt`, then `docker compose up --build -d`.

**Full spec**: screens, audio flow, API, model swap, calibration, where to get the rated clips: [SPEC.md](SPEC.md).

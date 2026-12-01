# Deploying to the DigitalOcean droplet

The site runs as one website at one address. Teammates open it in a browser and sign in
with their code. They don't install, clone or download anything.

```
browser ──https──▶ Caddy (HTTPS certificate) ──▶ app container (FastAPI + website + audio)
                                                   └─ volume: database + all audio
```

## What you need
- A droplet running Ubuntu 22.04 or 24.04, with **2 GB RAM** (1 GB works if you add swap; see
  below) and **25 GB+ disk**. Audio takes about 115 MB per hour of debate, plus the original
  downloads.
- An address for the site. Either:
  - **A domain:** add a DNS **A record** (e.g. `debate.yourdomain.com`) pointing to the
    droplet's IP.
  - **No domain:** use `<droplet-ip>.sslip.io`, e.g. `203.0.113.10.sslip.io`. It works
    immediately and still gets HTTPS.

## First-time setup
SSH in (`ssh root@<droplet-ip>`), then:

```bash
# 1. Docker
curl -fsSL https://get.docker.com | sh

# 2. Firewall: SSH + web only
ufw allow OpenSSH && ufw allow 80 && ufw allow 443 && ufw --force enable

# 3. (1 GB droplets only, and only if `swapon --show` prints nothing) add swap so the build
#    doesn't run out of memory. The containers are capped at 450 MB + 100 MB of RAM and 30 MB
#    of logs each, so they can't crowd out other projects on the droplet.
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile \
  && echo '/swapfile none swap sw 0 0' >> /etc/fstab

# 4. Code (if the repo is private, run `gh auth login` first or use a deploy key)
git clone https://github.com/RishikaGautam/GDG-AI-ML-Fall-2026.git
cd GDG-AI-ML-Fall-2026 && git checkout annotation-tool
cd anderson/annotation_tool

# 5. Site address
cp deploy/env.example .env && nano .env      # set SITE_ADDRESS

# 6. Build and start (the first build takes a few minutes)
docker compose up -d --build

# 7. Create your admin account; it prints your sign-in code once
docker compose exec app python -m annot.cli add-person "Anderson" --admin
```

Open `https://<SITE_ADDRESS>/#/login?code=<your code>`. Then go to **Admin → People → Add
person** for each teammate, and send each person their sign-in link privately (DM, not a group
channel).

## Day to day
| Task | Command (in `anderson/annotation_tool` on the droplet) |
|---|---|
| Update to the latest code | `git pull && docker compose up -d --build` |
| See logs / errors | `docker compose logs -f app` |
| Restart | `docker compose restart app` |
| Someone lost their code | Admin page → People → New code (or `docker compose exec app python -m annot.cli reset-code A03`) |
| Back up the database | `docker compose exec app python -m annot.cli backup` (saved in the data volume under `/data/backups/`) |
| Disk space | `df -h` and `docker system df` |
| Exports | Admin page → Downloads (`labels.csv`, `annotations.csv`, `debates.csv`, …) |

**Backups:** turn on DigitalOcean's weekly droplet backups. Also add a daily database backup:
`crontab -e`, then add
`0 4 * * * cd /root/GDG-AI-ML-Fall-2026/anderson/annotation_tool && docker compose exec -T app python -m annot.cli backup`.
The ratings in the database are the part that can't be recreated.

**YouTube links:** YouTube sometimes blocks downloads from cloud servers ("Sign in to
confirm you're not a bot"). When that happens the recording shows **Failed**. Upload the
file instead, or rebuild to update the downloader (`docker compose build --no-cache app && docker compose up -d`).

## Notes
- The image hasn't been test-built yet. If `docker compose up --build` fails, send the error
  output.
- The database and audio live in the Docker volume `debatelens-data`. Rebuilding or updating
  keeps them. `docker compose down -v` **deletes them**; never use `-v`.
- Only Caddy is exposed to the internet. The app container isn't reachable directly.
- Every API call checks the signed-in person. Admin pages need an admin account. Raters never
  see debate results, other people's ratings or model output.
- Audio is only served to signed-in teammates. Don't make the site public: we don't have
  redistribution rights for most recordings.

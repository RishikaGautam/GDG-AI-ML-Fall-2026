#!/usr/bin/env bash
# Overnight CREMA-D pretraining, split into two stages so a crash never costs the whole run.
# Stage 1 (~1.7 h): encoder frozen, train layer mix + attention pool + head.
# Stage 2 (~3.7 h): loads stage 1's best.pt, fine-tunes the top 4 encoder layers.
# Offline: all weights are in the local HF cache, so a wifi drop cannot stall a worker.
set -euo pipefail
cd "$(dirname "$0")"

OUT=runs/wavlm_base
COMMON=(--votes crema_voice_votes.csv --out "$OUT" --noise_dir data/musan/noise --num_workers 4)
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONUNBUFFERED=1

mkdir -p "$OUT"
start=$(date "+%Y-%m-%d %H:%M:%S")
echo "[pretrain] started $start" | tee -a "$OUT/train.log"

echo "[pretrain] stage 1/2: frozen head, 8 epochs" | tee -a "$OUT/train.log"
.venv/bin/python train.py "${COMMON[@]}" --epochs_frozen 8 --epochs_finetune 0 2>&1 | tee -a "$OUT/train.log"

echo "[pretrain] stage 2/2: fine-tune top 4 layers, 12 epochs" | tee -a "$OUT/train.log"
.venv/bin/python train.py "${COMMON[@]}" --epochs_frozen 0 --epochs_finetune 12 2>&1 | tee -a "$OUT/train.log"

echo "[pretrain] done $(date "+%Y-%m-%d %H:%M:%S")" | tee -a "$OUT/train.log"

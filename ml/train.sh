#!/bin/sh
# Reproduces aiops-backend/anomaly_model.pkl and ml/report.json from ml/data, with the
# library versions the backend uses.
cd "$(dirname "$0")/.." || exit 1
export MSYS_NO_PATHCONV=1  # Git Bash on Windows would rewrite /repo.
docker compose build --quiet backend
docker run --rm -u 0 -v "$(pwd -W 2>/dev/null || pwd):/repo" -w /repo aiops-backend:dev \
    python ml/train.py ml/data aiops-backend/anomaly_model.pkl ml/report.json

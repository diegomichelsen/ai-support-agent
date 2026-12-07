#!/usr/bin/env bash
# Sobe a stack (API + n8n), espera ficar pronta e grava docs/demo.gif com o roteiro de scripts/gravar_gif.py.
#   bash scripts/gravar_gif.sh
# Requer: Docker, Python 3.10+, ffmpeg. Login do n8n: N8N_EMAIL / N8N_SENHA (veja scripts/gravar_gif.py).
set -euo pipefail
cd "$(dirname "$0")/.."

docker compose up -d --build
echo "Aguardando API e n8n..."
for _ in $(seq 1 60); do
  curl -sf http://localhost:8000/health >/dev/null && curl -sf http://localhost:5678/healthz >/dev/null && break
  sleep 2
done
sleep 5  # o n8n registra os webhooks dos workflows publicados logo após subir

python -m pip install -q playwright httpx pillow
python -m playwright install chromium
python scripts/gravar_gif.py "${1:-docs/demo.gif}"

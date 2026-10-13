#!/usr/bin/env bash
# Lance l'application sous macOS ou Linux : ./lancer.sh
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt
fi
if [ ! -f .env ]; then
  cp .env.example .env
  echo "Le fichier .env a été créé. Ajoutez-y vos clés puis relancez."
  exit 0
fi
echo "Ouvrez http://localhost:8000"
.venv/bin/uvicorn app.main:app --port 8000

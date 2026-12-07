#!/usr/bin/env bash
# WZDM LiveRecord — start API + built web app on http://localhost:8000
set -euo pipefail
cd "$(dirname "$0")/backend"

PY=./.venv/Scripts/python.exe
[ -x "$PY" ] || PY=./.venv/bin/python

if [ ! -x "$PY" ]; then
  echo "[setup] creating virtual environment"
  python3 -m venv .venv
  PY=./.venv/Scripts/python.exe
  [ -x "$PY" ] || PY=./.venv/bin/python
  "$PY" -m pip install --upgrade pip
  "$PY" -m pip install -r requirements.txt
fi

if [ ! -f ../frontend/dist/index.html ]; then
  echo "[setup] building the web app"
  (cd ../frontend && npm install && npm run build)
fi

echo "[db] applying schema and demo data"
"$PY" -m scripts.migrate
"$PY" -m scripts.seed
"$PY" -m scripts.seed_phase2

echo "[run] WZDM LiveRecord on http://localhost:8000"
echo "      sign in as rohit@wzdm.health / LiveRecord!2026"
exec "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8000

#!/bin/sh
# Start Loopwise on http://localhost:8765 (builds the front end the first time).
set -e
cd "$(dirname "$0")"

if [ ! -d backend/.venv ]; then
  python3 -m venv backend/.venv
  backend/.venv/bin/pip install -q -r backend/requirements.txt
fi
if [ ! -f backend/.env ]; then
  echo "Create backend/.env with your Muse key first:  MODEL_API_KEY=..." >&2
  exit 1
fi
if [ ! -d frontend/dist ] || [ "$1" = "--build" ]; then
  (cd frontend && npm install --silent && npm run build)
fi
cd backend
# 127.0.0.1 keeps it on this computer. To let students join from other devices:
#   LOOPWISE_TEACHER_KEY=pick-a-key HOST=0.0.0.0 ./run.sh
exec .venv/bin/uvicorn app.main:app --host "${HOST:-127.0.0.1}" --port "${PORT:-8765}"

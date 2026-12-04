#!/usr/bin/env bash
# Start the healthOS demo on Mac/Linux: ./start.sh
set -e
cd "$(dirname "$0")"
python3 -m pip install --quiet -r requirements.txt
[ -f data/synthetic/manifest.json ] || python3 -m pharmafax.synthetic --n 60 --seed 42
echo "Open http://127.0.0.1:8000 (Ctrl+C to stop)"
python3 -m uvicorn pharmafax.app:create_app --factory

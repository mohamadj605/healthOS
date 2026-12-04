#!/usr/bin/env bash
# Start the healthOS demo on Mac/Linux: ./start.sh
cd "$(dirname "$0")" || exit 1
exec python3 run.py

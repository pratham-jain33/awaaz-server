#!/usr/bin/env bash
# Start Awaaz. First run: python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
cd "$(dirname "$0")"
[ -d .venv ] && . .venv/bin/activate
exec python -m uvicorn server.main:app --host 0.0.0.0 --port "${PORT:-8000}"

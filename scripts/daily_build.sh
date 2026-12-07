#!/usr/bin/env bash
# Build today's three dossiers once, for every user. Run from cron at 05:30 IST:
#   30 5 * * * /opt/awaaz/scripts/daily_build.sh >> /var/log/awaaz-build.log 2>&1
cd "$(dirname "$0")/.." && .venv/bin/python -m server.pipeline

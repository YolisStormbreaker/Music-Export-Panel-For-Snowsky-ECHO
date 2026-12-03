#!/bin/sh
# Start the Music Export UI on http://127.0.0.1:8777/
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q flask
fi
export EXPORT_UI_PORT="${EXPORT_UI_PORT:-8777}"
exec .venv/bin/python app.py

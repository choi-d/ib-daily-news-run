#!/usr/bin/env bash
# macOS / Linux 실행 스크립트 (최초 1회 설치 포함)
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  . .venv/bin/activate
  pip install --upgrade pip
  pip install -r requirements.txt
  python -m playwright install chromium
  [ -f .env ] || cp .env.example .env
else
  . .venv/bin/activate
fi
exec python run.py "$@"

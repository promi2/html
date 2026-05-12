#!/usr/bin/env bash
# Quick-start script: install deps, load .env, run the bot.
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -d .venv ]; then
    python3 -m venv .venv
fi
source .venv/bin/activate
pip install -q -r requirements.txt

if [ ! -f .env ]; then
    echo "Создай .env (можно скопировать из .env.example) и подставь токены." >&2
    exit 1
fi
set -a
# shellcheck disable=SC1091
source .env
set +a

python bot.py

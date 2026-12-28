#!/usr/bin/env bash
# Validate the import project using its own uv environment.
# Runs from this script's directory so it works from any caller location.
set -euo pipefail

cd "$(dirname "$0")"

uv run ruff format .

uv run ruff check --fix .

uv run ty check --fix

uv run pytest --doctest-modules

# Skips with exit 0 when the web app is not running.
uv run python validate_webapp.py

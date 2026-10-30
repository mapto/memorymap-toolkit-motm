#!/usr/bin/env bash
set -e

uv run ruff format $@

uv run ruff check --fix $@

uv run ty check --fix $@

uv run pytest --doctest-modules $@

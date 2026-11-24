#!/usr/bin/env bash
set -euo pipefail
ci_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ci_root"
if [[ -e .data/runtime-env.json || -L .data || -L .venv || -L .tools || -L apps/web/node_modules ]]; then
  printf 'Use a clean checkout; CI never modifies a configured application or shared virtualenv.\n' >&2
  exit 2
fi
python3 -m venv .venv
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.lock
npm --prefix apps/web ci
mkdir -p .tools .data/ci/reports
if ! docker compose version >/dev/null 2>&1; then
  if [[ ! -x .tools/docker-compose ]]; then
    curl --fail --silent --show-error --location --retry 3 \
      https://github.com/docker/compose/releases/download/v5.7.1/docker-compose-linux-x86_64 \
      --output .tools/docker-compose
    chmod +x .tools/docker-compose
  fi
  printf 'af426722a8af5de812fcee30cc1c39f0639f5f723cbadefb25e5d4db054064cf  .tools/docker-compose\n' | sha256sum -c -
fi
# Mirror first, bounded upstream fallback, and the same archive/binary pins.
# Invalid caches fail without replacement; extraction stays in private staging.
.venv/bin/python tools/ci/ffmpeg.py
docker pull python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c
.venv/bin/python -m infra.sandbox.build

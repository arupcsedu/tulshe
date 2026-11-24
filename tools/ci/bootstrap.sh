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
# The sandbox and its tests need these exact bytes even when the runner already
# provides another ffmpeg on PATH. Never replace a mismatched cached binary.
if [[ ! -x .tools/ffmpeg-7.0.2-amd64-static/ffmpeg ]]; then
  ci_download="$(mktemp -d)"
  trap 'rm -rf "$ci_download"' EXIT
  curl --fail --silent --show-error --location --retry 3 \
    https://johnvansickle.com/ffmpeg/releases/ffmpeg-7.0.2-amd64-static.tar.xz \
    --output "$ci_download/ffmpeg.tar.xz"
  printf 'abda8d77ce8309141f83ab8edf0596834087c52467f6badf376a6a2a4c87cf67  %s\n' "$ci_download/ffmpeg.tar.xz" | sha256sum -c -
  tar -xJf "$ci_download/ffmpeg.tar.xz" -C .tools
fi
printf 'e7e7fb30477f717e6f55f9180a70386c62677ef8a4d4d1a5d948f4098aa3eb99  .tools/ffmpeg-7.0.2-amd64-static/ffmpeg\n4f231a1960d83e403d08f7971e271707bec278a9ae18e21b8b5b03186668450d  .tools/ffmpeg-7.0.2-amd64-static/ffprobe\n' | sha256sum -c -
docker pull python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c
.venv/bin/python -m infra.sandbox.build

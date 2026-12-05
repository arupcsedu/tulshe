#!/usr/bin/env bash
set -euo pipefail
project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
mkdir -p "$project_root/.tools"
local_node="$project_root/.tools/node-v22.23.5-linux-x64/bin/node"
if [[ -x "$local_node" ]] && [[ "$("$local_node" --version)" != v22.23.5 ]]; then
  printf 'Local Node version differs from the pinned v22.23.5; refusing to overwrite it.\n' >&2
  exit 1
fi
if [[ ! -x "$local_node" ]] && [[ "$(node --version 2>/dev/null || true)" != v22.23.5 ]]; then
  if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]]; then
    printf 'Automatic Node installation supports Linux x86_64; install Node v22.23.5 for this platform.\n' >&2
    exit 1
  fi
  task_tmp="$(mktemp -d)"
  trap 'rm -rf "$task_tmp"' EXIT
  curl -fsSL https://nodejs.org/dist/v22.23.5/SHASUMS256.txt -o "$task_tmp/SHASUMS256.txt"
  curl -fsSL https://nodejs.org/dist/v22.23.5/node-v22.23.5-linux-x64.tar.xz -o "$task_tmp/node-v22.23.5-linux-x64.tar.xz"
  (cd "$task_tmp" && rg ' node-v22.23.5-linux-x64.tar.xz$' SHASUMS256.txt | sha256sum -c -)
  tar -xJf "$task_tmp/node-v22.23.5-linux-x64.tar.xz" -C "$project_root/.tools"
fi
if ! docker compose version >/dev/null 2>&1 && [[ ! -x "$project_root/.tools/docker-compose" ]]; then
  curl -fsSL https://github.com/docker/compose/releases/download/v5.7.1/docker-compose-linux-x86_64 -o "$project_root/.tools/docker-compose"
  printf 'af426722a8af5de812fcee30cc1c39f0639f5f723cbadefb25e5d4db054064cf  %s\n' "$project_root/.tools/docker-compose" | sha256sum -c -
  chmod +x "$project_root/.tools/docker-compose"
fi
if ! command -v ffmpeg >/dev/null && [[ ! -x "$project_root/.tools/ffmpeg-7.0.2-amd64-static/ffmpeg" ]]; then
  task_tmp="$(mktemp -d)"
  trap 'rm -rf "$task_tmp"' EXIT
  curl -fsSL https://johnvansickle.com/ffmpeg/releases/ffmpeg-7.0.2-amd64-static.tar.xz -o "$task_tmp/ffmpeg.tar.xz"
  printf 'abda8d77ce8309141f83ab8edf0596834087c52467f6badf376a6a2a4c87cf67  %s\n' "$task_tmp/ffmpeg.tar.xz" | sha256sum -c -
  tar -xJf "$task_tmp/ffmpeg.tar.xz" -C "$project_root/.tools"
fi
printf 'Local tools ready; run make api, make worker, and make web in separate terminals.\n'

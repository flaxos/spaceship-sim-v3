#!/usr/bin/env bash
# Classic launcher for Spaceship Sim V3 — opens directly into the live 3D Main Menu & Mission Select.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GODOT_BIN="${GODOT:-godot}"
DRIVER="${RENDERING_DRIVER:-vulkan}"

if [[ "$(uname -s)" == "Linux" && "${XDG_SESSION_TYPE:-x11}" != "wayland" ]]; then
  export __GL_THREADED_OPTIMIZATIONS="${__GL_THREADED_OPTIMIZATIONS:-0}"
fi

exec "$GODOT_BIN" \
  --single-window \
  --rendering-driver "$DRIVER" \
  --path "$ROOT_DIR/cockpit" \
  -- --menu 1 "$@"

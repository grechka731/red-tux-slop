#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PENGVIN_BIN="${PENGVIN_BIN:-$SCRIPT_DIR/bin/versions/v4-unstable}"
CONFIG_FILE="${CONFIG_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/pengvin-4650g/config.toml}"
UNSTABLE_DEPS="${UNSTABLE_DEPS:-$HOME/.local/share/pengvin-unstable-deps}"
UNSTABLE_CACHE="${UNSTABLE_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/pengvin-unstable-cache}"
GAME_DIR="${GAME_DIR:-$HOME/Games/GTA6}"
DYNAMIC_TUNER="${DYNAMIC_TUNER:-$SCRIPT_DIR/dynamic_tuner.py}"
TUNER_PID=""

if [[ ! -x "$PENGVIN_BIN" ]]; then
  echo "Error: v4-unstable binary not found ($PENGVIN_BIN). Set PENGVIN_BIN." >&2
  exit 1
fi

if [[ ! -d "$GAME_DIR" ]]; then
  echo "Error: game directory not found ($GAME_DIR). Set GAME_DIR." >&2
  exit 1
fi

cleanup() {
  if [[ -n "$TUNER_PID" ]] && kill -0 "$TUNER_PID" 2>/dev/null; then
    kill -TERM "$TUNER_PID" 2>/dev/null || true
    wait "$TUNER_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

if [[ -x "$DYNAMIC_TUNER" ]]; then
  PENGVIN_BIN="$PENGVIN_BIN" "$DYNAMIC_TUNER" watch >/dev/null 2>&1 &
  TUNER_PID=$!
fi

mkdir -p "$UNSTABLE_CACHE/mesa"
export MESA_SHADER_CACHE_DIR="${MESA_SHADER_CACHE_DIR:-$UNSTABLE_CACHE/mesa}"
export MESA_SHADER_CACHE_MAX_SIZE="${MESA_SHADER_CACHE_MAX_SIZE:-10G}"
export RADV_PERFTEST="${RADV_PERFTEST:-sam}"

if [[ -f "${XDG_CONFIG_HOME:-$HOME/.config}/MangoHud/MangoHud.conf" ]]; then
  export MANGOHUD_CONFIGFILE="${MANGOHUD_CONFIGFILE:-${XDG_CONFIG_HOME:-$HOME/.config}/MangoHud/MangoHud.conf}"
fi

RUNNER=()
if command -v gamemoderun >/dev/null 2>&1; then
  RUNNER=(gamemoderun)
fi

"${RUNNER[@]}" "$PENGVIN_BIN" run \
  --config "$CONFIG_FILE" \
  --game "$GAME_DIR" \
  --set "paths.deps=$UNSTABLE_DEPS" \
  --set "paths.cache=$UNSTABLE_CACHE" \
  "$@"

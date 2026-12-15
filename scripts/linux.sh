#!/usr/bin/env bash
# Run inside Ubuntu / WSL. Keep Python and Node dependencies on Linux storage.
set -eu
cd "$(dirname "$0")/.."
export EM_RUNTIME_DIR="${EM_RUNTIME_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/emagent-dev}"
export EM_STATE_DIR="${EM_STATE_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/em-agent}"
export PATH="$EM_RUNTIME_DIR/node/bin:$HOME/.local/bin:$PATH"
export PYTHONUTF8=1
if command -v python3.12 >/dev/null 2>&1; then
    py=python3.12
elif command -v uv >/dev/null 2>&1; then
    py=$(uv python find 3.12 || { uv python install 3.12 >&2 && uv python find 3.12; })
else
    echo "请先安装 Python 3.12 或 uv" >&2
    exit 1
fi
exec "$py" scripts/competition.py "$@"

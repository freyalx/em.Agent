#!/usr/bin/env bash
# Run inside Ubuntu / WSL. Keep Python and Node dependencies on Linux storage.
set -eu
cd "$(dirname "$0")/.."
export EM_RUNTIME_DIR="${EM_RUNTIME_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/emagent-dev}"
export EM_STATE_DIR="${EM_STATE_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/em-agent}"
export PATH="$EM_RUNTIME_DIR/node/bin:$HOME/.local/bin:$PATH"
export PYTHONUTF8=1

is_py312() {
    "$1" -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 1)' >/dev/null 2>&1
}

find_python312() {
    if [ "${EM_PYTHON312+x}" = x ]; then
        if ! is_py312 "$EM_PYTHON312"; then
            echo "EM_PYTHON312 指定的解释器不可用或版本不是 Python 3.12，请检查路径。" >&2
            return 1
        fi
        printf '%s\n' "$EM_PYTHON312"
        return 0
    fi

    for candidate in \
        "$(command -v python3.12 || :)" \
        "$(command -v python3 || :)" \
        "$EM_RUNTIME_DIR/api/bin/python" \
        ${CONDA_PREFIX:+"$CONDA_PREFIX/bin/python"} \
        "$HOME"/miniconda3/envs/*/bin/python \
        "$HOME"/anaconda3/envs/*/bin/python \
        "$HOME"/mambaforge/envs/*/bin/python
    do
        if [ -x "$candidate" ] && is_py312 "$candidate"; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done

    if command -v uv >/dev/null 2>&1; then
        if candidate=$(uv python find 3.12 2>/dev/null || {
            uv python install 3.12 >&2 && uv python find 3.12
        }) && is_py312 "$candidate"; then
            printf '%s\n' "$candidate"
            return 0
        fi
    fi
    echo "未找到 Python 3.12。请安装 Python 3.12 或 uv，或设置 EM_PYTHON312=/path/to/python3.12。" >&2
    return 1
}

py=$(find_python312)
exec "$py" scripts/competition.py "$@"

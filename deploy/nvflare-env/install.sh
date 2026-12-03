#!/bin/sh
# Create Onion's nvflare environment (see pyproject.toml next to this script).
#
#   install.sh [VENV_DIR] [ONION_SRC]
#
# VENV_DIR   where to create it (default /opt/onion-nvf, the bridge's default
#            ONION_NVFLARE_PYTHON is $VENV_DIR/bin/python)
# ONION_SRC  Onion source directory or wheel (default: the repo this script is in)
# PYTHON     interpreter to base the venv on (default: python3)
#
# Uses uv when available, plain venv + pip otherwise.
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
VENV=${1:-/opt/onion-nvf}
ONION_SRC=${2:-$(cd "$HERE/../.." && pwd)}
PYTHON=${PYTHON:-python3}

if command -v uv >/dev/null 2>&1; then
    uv venv --python "$PYTHON" "$VENV"
    uv pip install --python "$VENV/bin/python" "$HERE"
    uv pip install --python "$VENV/bin/python" --no-deps "$ONION_SRC"
else
    "$PYTHON" -m venv "$VENV"
    "$VENV/bin/pip" install --no-cache-dir "$HERE"
    "$VENV/bin/pip" install --no-cache-dir --no-deps "$ONION_SRC"
fi

"$VENV/bin/python" -c "import nvflare, onion.flare.recipe; print('onion nvflare env ready:', nvflare.__version__)"

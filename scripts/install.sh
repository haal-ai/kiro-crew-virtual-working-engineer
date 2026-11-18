#!/bin/bash
# Run explicitly with bash. Does not install browsers, models, or other repos.
set -eu

APP_ROOT="$(cd -- "$(dirname -- "$0")/.." && pwd)"
CHECK="$APP_ROOT/scripts/check_runtime.py"
VWE_RUNTIME_ROOT="$APP_ROOT/data/.venv"
VWE_RUNTIME_PYTHON="${VWE_PYTHON:-python3}"

if [ -x "$VWE_RUNTIME_ROOT/bin/python3" ]; then
  VWE_RUNTIME_PYTHON="$VWE_RUNTIME_ROOT/bin/python3"
elif [ -x "$APP_ROOT/.venv/bin/python3" ]; then
  VWE_RUNTIME_PYTHON="$APP_ROOT/.venv/bin/python3"
fi

"$VWE_RUNTIME_PYTHON" "$CHECK" --python-only
if "$VWE_RUNTIME_PYTHON" "$CHECK"; then
  echo "Existing Python dependencies are available; no installation needed."
  exit 0
fi

if [ ! -x "$VWE_RUNTIME_ROOT/bin/python3" ]; then
  "${VWE_PYTHON:-python3}" -m venv "$VWE_RUNTIME_ROOT"
fi
"$VWE_RUNTIME_ROOT/bin/python3" -m pip install -r "$APP_ROOT/requirements.txt"
"$VWE_RUNTIME_ROOT/bin/python3" "$CHECK"
echo "App-local Python environment prepared in data/.venv. No browser or model was downloaded."

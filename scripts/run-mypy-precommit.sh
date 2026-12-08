#!/usr/bin/env bash
set -uo pipefail

export PYTHONUNBUFFERED=1

python -m mypy . "$@"
status=$?

if [[ "$status" -eq 137 ]]; then
  echo "mypy was killed (exit 137 / SIGKILL). This usually means the OS OOM-killed the hook." >&2
fi

exit "$status"

#!/usr/bin/env bash
#
# import_entscheidsuche.sh — run `manage.py import_entscheidsuche` from the
# repo root, in the app container (USE_CONTAINER=true) or locally.
#
# Called by `makim federal.import`, which passes every option even when it is
# empty: options with an empty value ("" or "None") are dropped, so the
# command's own defaults apply. Flags without a value (--all, --dry-run) are
# passed through.
#
# Usage:
#   scripts/import_entscheidsuche.sh --source bundesgericht,atf --language fr \
#       --query "429 CPP indemnité"
#   USE_CONTAINER=true scripts/import_entscheidsuche.sh --canton VD --dry-run
#
set -euo pipefail

VALUED_OPTIONS=" --source --canton --level --language --query --from-date \
--to-date --limit --index --max-failures --delay "
FLAGS=" --all --dry-run --recreate-index --migrate-concrete-index "

ARGS=()
while (($#)); do
  option="$1"
  shift
  if [[ "$FLAGS" == *" $option "* ]]; then
    ARGS+=("$option")
  elif [[ "$VALUED_OPTIONS" == *" $option "* ]]; then
    if (($# == 0)); then
      echo "[EE] $option needs a value." >&2
      exit 2
    fi
    value="$1"
    shift
    if [[ -n "$value" && "$value" != "None" ]]; then
      ARGS+=("$option" "$value")
    fi
  else
    echo "[EE] Unknown option: $option" >&2
    exit 2
  fi
done

CMD=(python manage.py import_entscheidsuche "${ARGS[@]}")

if [[ "${USE_CONTAINER:-}" == "true" ]]; then
  # POSIX single-quote every argument (queries may hold spaces and quotes).
  QUOTED="$(python3 -c 'import shlex, sys; print(shlex.join(sys.argv[1:]))' \
    "${CMD[@]}")"
  echo "[II] Executing in the literev container: $QUOTED"
  sugar compose run --service literev --cmd "$QUOTED" -- --rm
else
  cd ./src/backend/
  export POSTGRES_HOST=localhost
  echo "[II] Executing: ${CMD[*]}"
  "${CMD[@]}"
fi

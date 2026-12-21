#!/usr/bin/env bash
set -euo pipefail
# Do not evaluate expressions, expand globs or run commands from trial data.
args=(--min-pairs="${MIN_PAIRS:-1}" --min-passes="${MIN_PASSES:-1}"
  --max-errors="${MAX_ERRORS:-0}" --max-regressions="${MAX_REGRESSIONS:-0}")
if [[ -n "${MAX_EXTRA_CALLS:-}" ]]; then args+=(--max-extra-calls="$MAX_EXTRA_CALLS"); fi
if [[ -n "${MAX_EXTRA_TOKENS:-}" ]]; then args+=(--max-extra-tokens="$MAX_EXTRA_TOKENS"); fi
if [[ -n "${REQUIRE_TOOL:-}" ]]; then args+=(--require-tool="$REQUIRE_TOOL"); fi
case "${MASK:-true}" in
  true) args+=(--mask) ;;
  false) ;;
  *) echo 'Expected mask to be true or false.' >&2; exit 2 ;;
esac
# Use the pinned action source, excluding the calling repository from the module search path.
PYTHONPATH="${GITHUB_ACTION_PATH:?}" python3 -B -P -S -m tool_adoption compare \
  "${args[@]}" -- "${BASELINE:?}" "${CANDIDATE:?}" | tee -a "${GITHUB_STEP_SUMMARY:?}"

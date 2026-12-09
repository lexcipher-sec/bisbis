#!/usr/bin/env bash
# @bisbis bench: JCA operations with no agent (default), main's agent and the PR's agent,
# all under the strict test policy, interleaved rounds (bot/jbench.py).
. "$(dirname "$0")/lib.sh"
compile_bench || exit 1
args=(--variant "default=$OUT/default-variant.json")
if [ -n "${BASE:-}" ]; then
  if build "$BASE"; then args+=(--variant "main=$BASE/target/bisbis/variant.json")
  else echo "main did not build; comparing default and PR only" >&2; fi
fi
build "$PR" || { echo "FAIL  PR did not build" >&2; exit 1; }
args+=(--variant "pr=$PR/target/bisbis/variant.json")
python3 "$BOT/bot/jbench.py" --classes "$OUT/classes" "${args[@]}" --rounds "${ROUNDS:-3}" \
  --seconds "${SECONDS_PER:-1}" --out "$OUT/bench/java-jca.json"

#!/usr/bin/env bash
# @bisbis bench: JCA operations with no agent (default), main's agent and the PR's agent,
# all under the strict-dh3072 test policy, interleaved rounds (bot/jbench.py).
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
# Resource use (lower is better): JVM start with and without the agent (a small program, and
# one that loads 6000 classes the way a large application does), and a fixed amount of work
# (every operation 2000 times) in CPU time and peak memory.
python3 "$BOT/bot/footprint.py" "${args[@]}" --rounds "${ROUNDS:-3}" --runs 3 \
  --case "JVM start + one SHA-256={java} -cp $OUT/classes Bench noop" \
  --case "JVM start + 6000 classes={java} -cp $OUT/classes8 Load 6000" \
  --case "every JCA operation x 2000={java} -cp $OUT/classes Bench work 2000" \
  --name "JVM" --out "$OUT/bench/java-footprint.json"
# Start-up on every Java version the agent supports (actions/setup-java installs them; a
# version that is not installed is left out): time and memory, then where it goes, counted
# (classes loaded, methods JIT-compiled, the agent's install time).
cases=()
for v in ${JAVA_VERSIONS:-8 11 17 21 25}; do
  cases+=(--case "Java $v: start + one SHA-256={java@$v} -cp $OUT/classes8 Start"
          --case "Java $v: start + 6000 classes={java@$v} -cp $OUT/classes8 Load 6000")
done
python3 "$BOT/bot/footprint.py" "${args[@]}" --rounds "${ROUNDS:-3}" --runs 3 "${cases[@]}" \
  --name "JVM start-up by Java version" --out "$OUT/bench/java-versions.json"
python3 "$BOT/bot/jvmstart.py" "${args[@]}" --runs 3 "${cases[@]}" \
  --name "JVM start-up by Java version, counted" --out "$OUT/bench/java-startup.json"

#!/usr/bin/env bash
# @bisbis flame: async-profiler CPU profile of the JCA mix through the PR's agent (Java and
# native frames: the hooks, JNI and the Rust decision engine), as a flamegraph.
. "$(dirname "$0")/lib.sh"
AP_VERSION=4.0
compile_bench || exit 1
build "$PR" || { echo "FAIL  PR did not build"; exit 1; }
AP="$OUT/async-profiler"
if [ ! -f "$AP/lib/libasyncProfiler.so" ]; then
  mkdir -p "$AP"
  curl -sSfL "https://github.com/async-profiler/async-profiler/releases/download/v$AP_VERSION/async-profiler-$AP_VERSION-linux-x64.tar.gz" |
    tar xz -C "$AP" --strip-components=1 || { echo "FAIL  async-profiler download"; exit 1; }
fi
mkdir -p "$OUT/flame"
for v in pr default; do
  var="$PR/target/bisbis/variant.json"; [ $v = default ] && var="$OUT/default-variant.json"
  JAVA_EXTRA="-agentpath:$AP/lib/libasyncProfiler.so=start,event=cpu,interval=1ms,cstack=vm,file=$OUT/flame/java-$v.folded,collapsed" \
    jrun "$var" flame 15 >/dev/null || true
  [ -s "$OUT/flame/java-$v.folded" ] || { echo "FAIL  no profile for $v"; continue; }
  name="JCA mix, $([ $v = pr ] && echo 'PR agent' || echo 'no agent (default)')"
  python3 "$BOT/bot/flame.py" --name "$name" --folded "$OUT/flame/java-$v.folded" --out "$OUT/flame/java-$v"
  rm -f "$OUT/flame/java-$v.folded"
done
ls "$OUT/flame"/*.json >/dev/null 2>&1

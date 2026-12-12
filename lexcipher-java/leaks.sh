#!/usr/bin/env bash
# @bisbis leaks:
# 1. growth in a long-lived JVM: every JCA operation in a loop through the PR's agent, three
#    phases; RSS (Java heap + the Rust library's malloc) and heap after GC must not grow
#    from phase 2 to phase 3 by more than LEAK_MB (default 8);
# 2. valgrind memcheck over the native crate's test binaries: definite leaks, invalid reads
#    and writes in the Rust code reached through JNI.
. "$(dirname "$0")/lib.sh"
compile_bench || exit 1
build "$PR" || { echo "FAIL  PR did not build"; exit 1; }
rc=0
watch leaks "JVM growth: 3 x 20 s of every operation" 600 120 \
  bash -c ". '$BOT/lexcipher-java/lib.sh'; JAVA_EXTRA='-Xms256m -Xmx256m -XX:+AlwaysPreTouch -XX:CICompilerCount=2 -Dleak.mb=${LEAK_MB:-8}' jrun '$PR/target/bisbis/variant.json' leak 60" || rc=1
if command -v valgrind >/dev/null; then
  cd "$PR" || exit 1
  export LEXCIPHER_TRUST_ANCHORS="$PR/tests/keys/TEST-ONLY-anchors.hex"
  bins=$(cargo test -q --no-run --features dev -p lexcipher-jni --message-format=json 2>/dev/null |
    python3 -c 'import json,sys; [print(j["executable"]) for j in map(json.loads,sys.stdin) if j.get("executable") and j.get("profile",{}).get("test")]')
  cat > "$OUT/vg.sh" <<'EOS'
#!/usr/bin/env bash
fail=0
for b in "$@"; do
  vg_rc=0
  valgrind -q --error-exitcode=99 --leak-check=full --errors-for-leak-kinds=definite \
    --show-leak-kinds=definite --log-file=/tmp/vg.log "$b" --test-threads=1 >/dev/null 2>&1 || vg_rc=$?
  if [ "$vg_rc" -eq 0 ]; then
    echo "PASS  $(basename "$b")"
  else
    echo "FAIL  $(basename "$b") (exit $vg_rc)"
    grep -E "Invalid|uninitialised|definitely lost|Process terminating|at 0x|by 0x" /tmp/vg.log | head -12
    fail=1
  fi
done
exit "$fail"
EOS
  chmod +x "$OUT/vg.sh"
  # shellcheck disable=SC2086
  watch leaks "valgrind: native test binaries" 2400 600 "$OUT/vg.sh" $bins || rc=1
fi
exit $rc

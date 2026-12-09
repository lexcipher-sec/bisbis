#!/usr/bin/env bash
# @bisbis tests: the Rust tests and the agent suite of the PR (tests/java/run.sh) on the
# Java versions in JAVA_VERSIONS (default 8 17 21 25), each under the watchdog.
. "$(dirname "$0")/lib.sh"
cd "$PR" || exit 1
export LEXCIPHER_TRUST_ANCHORS="$PR/tests/keys/TEST-ONLY-anchors.hex"
rc=0
watch tests "cargo test" 1800 300 cargo test --workspace --all-features || rc=1
# run.sh needs lexcipherctl on PATH, the dev library and the agent jar.
build "$PR" || { echo "FAIL  PR did not build"; exit 1; }
export PATH="$PR/target/bisbis/ctl/bin:$PATH"
( cargo build -q --features dev -p lexcipher-jni ) || rc=1
for v in ${JAVA_VERSIONS:-8 17 21 25}; do
  watch tests "agent suite, Temurin $v" 1800 300 env ENGINE=docker tests/java/run.sh "$v" || rc=1
done
exit $rc

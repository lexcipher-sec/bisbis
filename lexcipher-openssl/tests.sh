#!/usr/bin/env bash
# @bisbis tests: unit tests and every integration script of the PR, each under the watchdog
# (a script silent for 3 minutes is stopped and its stacks are reported).
. "$(dirname "$0")/lib.sh"
cd "$PR" || exit 1
export LEXCIPHER_TRUST_ANCHORS="$PR/tests/keys/TEST-ONLY-anchors.hex"
rc=0
watch tests "cargo test" 1800 300 \
  cargo test --workspace --features lexcipher-provider/dev,lexcipher-guard/dev || rc=1
watch tests "core.sh" 1200 180 tests/integration/core.sh default || rc=1
for p in strict transitional; do
  watch tests "profile $p" 1200 180 tests/profiles/run.sh "examples/$p.yaml" || rc=1
done
for s in auditd guard x509 check-load; do
  [ -x "tests/integration/$s.sh" ] || continue
  watch tests "$s.sh" 1200 180 "tests/integration/$s.sh" || rc=1
done
exit $rc

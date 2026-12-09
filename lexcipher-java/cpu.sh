#!/usr/bin/env bash
# @bisbis cpu: every JCA operation on N threads at once through the PR's agent, under the
# watchdog: a deadlock in the hooks (idle, silent) or a spin (busy, silent) is stopped and
# its stacks reported. A JVM thread dump (jcmd Thread.print) is added on a hang.
. "$(dirname "$0")/lib.sh"
compile_bench || exit 1
build "$PR" || { echo "FAIL  PR did not build"; exit 1; }
N=$(nproc)
rc=0
watch cpu "Bench stress: $N threads x 30 s" 300 90 \
  bash -c ". '$BOT/lexcipher-java/lib.sh'; jrun '$PR/target/bisbis/variant.json' stress 30 $N" || rc=1
watch cpu "Bench stress: $((N * 4)) threads x 30 s (oversubscribed)" 300 90 \
  bash -c ". '$BOT/lexcipher-java/lib.sh'; jrun '$PR/target/bisbis/variant.json' stress 30 $((N * 4))" || rc=1
exit $rc

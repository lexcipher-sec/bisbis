#!/usr/bin/env bash
# @bisbis bench: `openssl speed` and TLS 1.3 handshakes under three configurations:
#   default  OpenSSL's default provider, no lexcipher
#   main     the provider built from main (BASE)
#   pr       the provider built from the pull request (PR)
# Release builds, the same dev.yaml profile on each side, interleaved rounds (bot/speed.py).
. "$(dirname "$0")/lib.sh"
ROUNDS=${ROUNDS:-3}
args=(--variant "default=$(default_env)")
if [ -n "${BASE:-}" ]; then
  if build "$BASE"; then args+=(--variant "main=$BASE/target/bisbis/env.json")
  else echo "main did not build; comparing default and PR only" >&2; fi
fi
build "$PR" || { echo "FAIL  PR did not build" >&2; exit 1; }
args+=(--variant "pr=$PR/target/bisbis/env.json")
mkdir -p "$OUT/bench"
# One honest note about the machine, so a reader can judge the noise.
echo "{\"kind\":\"note\",\"cpu\":\"$(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2 | xargs)\",\"nproc\":$(nproc),\"openssl\":\"$(openssl version)\"}" \
  > "$OUT/bench/machine.note"
python3 "$BOT/bot/speed.py" "${args[@]}" --rounds "$ROUNDS" --seconds "${SECONDS_PER:-1}" \
  --out "$OUT/bench/openssl-speed.json"
# Resource use (lower is better): what a process pays to start with the provider (load, policy
# verification, one hash), a key generation, and a TLS server over 300 handshakes.
F="$OUT/bench/fp-input"; head -c 4096 /dev/urandom > "$F"
python3 "$BOT/bot/footprint.py" "${args[@]}" --rounds "$ROUNDS" --runs 5 --tls-server \
  --case "process start + one SHA-256=openssl dgst -sha256 $F" \
  --case "EC P-256 key generation=openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256" \
  --name "openssl processes" --out "$OUT/bench/openssl-footprint.json"

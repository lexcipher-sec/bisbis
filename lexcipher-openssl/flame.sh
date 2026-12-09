#!/usr/bin/env bash
# @bisbis flame: perf CPU profiles of the PR's provider under two workloads, as flamegraphs.
#   small buffers  SHA-256 / HMAC / AES-GCM on 64-byte inputs: the per-call cost of the
#                  provider layer dominates, so its frames are easy to see
#   TLS 1.3        full handshakes: the provider's keymgmt, signature and KEX wrappers
# Needs perf (and kernel.perf_event_paranoid <= 1), inferno, rsvg-convert.
. "$(dirname "$0")/lib.sh"
command -v perf >/dev/null || { echo "FAIL  perf not installed"; exit 1; }
build "$PR" || { echo "FAIL  PR did not build"; exit 1; }
use_env "$PR/target/bisbis/env.json"
mkdir -p "$OUT/flame"
W=$(mktemp -d)
prof() { # prof <name> <file stem> cmd...
  local name=$1 stem=$2; shift 2
  perf record -q -F 997 -g --call-graph dwarf,16384 -o "$W/$stem.data" -- "$@" >/dev/null 2>&1
  perf script -i "$W/$stem.data" 2>/dev/null | inferno-collapse-perf > "$W/$stem.folded"
  python3 "$BOT/bot/flame.py" --name "$name" --folded "$W/$stem.folded" --out "$OUT/flame/$stem"
}
prof "small buffers: SHA-256, HMAC, AES-128-GCM (64 B)" small \
  sh -c 'openssl speed -seconds 2 -bytes 64 sha256; openssl speed -seconds 2 -bytes 64 -hmac sha256; openssl speed -seconds 2 -bytes 64 -evp aes-128-gcm'
OPENSSL_CONF=/dev/null openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes \
  -subj /CN=flame -days 1 -keyout "$W/k.pem" -out "$W/c.pem" 2>/dev/null
PORT=$((20000 + RANDOM % 20000))
openssl s_server -accept $PORT -key "$W/k.pem" -cert "$W/c.pem" -tls1_3 -www -quiet >/dev/null 2>&1 &
SRV=$!
for _ in $(seq 100); do (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null && break; sleep 0.1; done
prof "TLS 1.3 handshakes (client side)" tls openssl s_time -connect 127.0.0.1:$PORT -new -time 6 -www /
kill $SRV 2>/dev/null
rm -rf "$W"
ls "$OUT/flame"/*.json >/dev/null 2>&1

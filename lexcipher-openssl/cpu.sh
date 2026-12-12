#!/usr/bin/env bash
# @bisbis cpu: parallel stress of the PR's provider. Every job runs under the watchdog, so a
# livelock (busy, silent), a deadlock (idle, silent) or a runaway job is stopped and its
# stacks land in the report. CPU / wall per job is in the table: a single-threaded job far
# above 1.0, or a parallel one far below its thread count, is worth a look.
. "$(dirname "$0")/lib.sh"
build "$PR" || { echo "FAIL  PR did not build"; exit 1; }
use_env "$PR/target/bisbis/env.json"
N=$(nproc)
W=$(mktemp -d)
OPENSSL_CONF=/dev/null openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes \
  -subj /CN=stress -days 1 -keyout "$W/k.pem" -out "$W/c.pem" 2>/dev/null
rc=0

# 1. openssl speed with N processes hitting the provider at once.
watch cpu "speed -multi $N (digests, AEAD, ECDSA)" 600 90 \
  sh -c "openssl speed -multi $N -seconds 3 -bytes 64 sha256 && echo PASS sha256 &&
         openssl speed -multi $N -seconds 3 -bytes 64 -evp aes-128-gcm && echo PASS aes-128-gcm &&
         openssl speed -multi $N -seconds 3 ecdsap256 && echo PASS ecdsap256" || rc=1

# 2. TLS: one server, N clients doing full handshakes in parallel.
PORT=$((20000 + RANDOM % 20000))
openssl s_server -accept $PORT -key "$W/k.pem" -cert "$W/c.pem" -tls1_3 -www -quiet >/dev/null 2>&1 &
SRV=$!
for _ in $(seq 100); do (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null && break; sleep 0.1; done
watch cpu "TLS 1.3: $N clients x 10 s" 300 60 \
  sh -c "for i in \$(seq $N); do (openssl s_time -connect 127.0.0.1:$PORT -new -time 10 -www / | grep -E 'connections in' && echo PASS client \$i) & done; wait" || rc=1
kill $SRV 2>/dev/null

# 3. Policy reload under load: many short processes each verify the policy at init.
watch cpu "200 x provider init (parallel $N)" 300 60 \
  sh -c "if seq 200 | xargs -P $N -I{} sh -c 'echo hi | openssl dgst -sha256 >/dev/null || { echo FAIL init {}; exit 1; }'; then
           echo PASS init
         else
           echo FAIL init
           exit 1
         fi" || rc=1
rm -rf "$W"
exit $rc

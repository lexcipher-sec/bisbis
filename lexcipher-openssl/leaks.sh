#!/usr/bin/env bash
# @bisbis leaks:
# 1. the repository's valgrind memcheck (tests/integration/memcheck.sh): invalid reads and
#    writes, uninitialised memory, definite leaks, on the provider's main paths;
# 2. growth in a long-lived process: one s_server handles many handshakes through the
#    provider; its RSS after 2000 handshakes must not exceed the RSS after 200 by more than
#    LEAK_MB (default 4). This catches what valgrind calls "still reachable" (caches, lists
#    that only grow), which a single short command never shows.
. "$(dirname "$0")/lib.sh"
rc=0
if [ -x "$PR/tests/integration/memcheck.sh" ]; then
  watch leaks "valgrind memcheck" 2400 600 "$PR/tests/integration/memcheck.sh" || rc=1
fi
build "$PR" || { echo "FAIL  PR did not build"; exit 1; }
cat > "$OUT/growth.sh" <<'EOS'
#!/usr/bin/env bash
set -u
W=$(mktemp -d)
OPENSSL_CONF=/dev/null openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes \
  -subj /CN=leak -days 1 -keyout "$W/k.pem" -out "$W/c.pem" 2>/dev/null
PORT=$((20000 + RANDOM % 20000))
openssl s_server -accept $PORT -key "$W/k.pem" -cert "$W/c.pem" -tls1_3 -www -quiet >/dev/null 2>&1 &
S=$!
for _ in $(seq 100); do (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null && break; sleep 0.1; done
hs() { for _ in $(seq "$1"); do openssl s_client -connect 127.0.0.1:$PORT -tls1_3 -brief </dev/null >/dev/null 2>&1; done; }
rss() { awk '/VmRSS/{print $2}' /proc/$S/status; }
hs 200;  a=$(rss); echo "RSS after 200 handshakes: $a kB"
hs 1800; b=$(rss); echo "RSS after 2000 handshakes: $b kB"
kill $S; rm -rf "$W"
d=$(( (b - a) / 1024 ))
if [ $d -le "${LEAK_MB:-4}" ]; then echo "PASS  s_server RSS growth ${d} MB over 1800 handshakes"
else echo "FAIL  s_server RSS grew ${d} MB over 1800 handshakes (limit ${LEAK_MB:-4} MB)"; exit 1; fi
EOS
chmod +x "$OUT/growth.sh"
( use_env "$PR/target/bisbis/env.json"; watch leaks "RSS growth: s_server, 2000 handshakes" 900 120 "$OUT/growth.sh" ) || rc=1
exit $rc

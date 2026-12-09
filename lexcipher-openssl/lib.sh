# shellcheck shell=bash
# Shared by the lexcipher-openssl suites. Sourced, not run.
#
# Layout (set by the workflow, or by hand for a local run):
#   PR=<checkout of the pull request>   BASE=<checkout of main>   OUT=<results dir>
#   BOT=<this repository>
set -u
BOT=${BOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}
OUT=${OUT:-$PWD/results}
PR=${PR:?PR checkout}
export BOT OUT PR
mkdir -p "$OUT"
export CARGO_TERM_COLOR=never

watch() { # watch <suite> <name> <timeout> <idle> cmd...
  local suite=$1 name=$2 to=$3 idle=$4; shift 4
  mkdir -p "$OUT/$suite"
  python3 "$BOT/bot/watch.py" --suite "$suite" --name "$name" --timeout "$to" --idle "$idle" \
    --out "$OUT/$suite/$(echo "$name" | tr -c 'A-Za-z0-9._-' '_').json" -- "$@"
}

# build <checkout> [profile]: provider + lexcipherctl (dev features: TEST anchor, test
# policy path). Release with symbols, so benchmarks measure what ships and perf can name
# the frames.
build() {
  local d=$1 prof=${2:-release}
  ( cd "$d" &&
    LEXCIPHER_TRUST_ANCHORS="$d/tests/keys/TEST-ONLY-anchors.hex" \
    CARGO_PROFILE_RELEASE_DEBUG=line-tables-only \
    RUSTFLAGS="${RUSTFLAGS:-} -C force-frame-pointers=yes" \
      cargo build -q --profile "$prof" -p lexcipher-provider --features dev -p lexcipherctl ) || return 1
  local t="$d/target/$prof"; [ "$prof" = dev ] && t="$d/target/debug"
  mkdir -p "$d/target/bisbis"
  # dev.yaml allows the common algorithms; the same profile on both sides of a comparison.
  "$t/lexcipherctl" build "$d/examples/dev.yaml" --out "$d/target/bisbis/policy.bin" --unsigned \
    >/dev/null 2>&1 || return 1
  cat > "$d/target/bisbis/env.json" <<EOF
{"OPENSSL_CONF": "$d/tests/integration/openssl.cnf",
 "LEXCIPHER_MODULE": "$t/liblexcipher_provider.so",
 "LEXCIPHER_BACKEND": "default", "LEXCIPHER_GUARD": "null",
 "LEXCIPHER_PROPS": "?provider=lexcipher",
 "LEXCIPHER_TEST_POLICY_PATH": "$d/target/bisbis/policy.bin"}
EOF
}

# use_env <env.json>: export a variant's environment into this shell.
use_env() {
  eval "$(python3 -c 'import json,shlex,sys; [print(f"export {k}={shlex.quote(v)}") for k,v in json.load(open(sys.argv[1])).items()]' "$1")"
}

default_env() { echo '{"OPENSSL_CONF": "/dev/null"}' > "$OUT/default-env.json"; echo "$OUT/default-env.json"; }

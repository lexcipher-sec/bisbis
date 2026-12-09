# shellcheck shell=bash
# Shared by the lexcipher-java suites. Sourced, not run.
#   PR=<checkout of the pull request>  BASE=<checkout of main>  OUT=<results dir>  BOT=<bisbis>
# Runs on the CI host (ubuntu-24.04): Rust, a JDK (setup-java) and Maven.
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

# build <checkout>: lexcipherctl at the checkout's pinned lexcipher-openssl ref, the JNI
# library (release with symbols, dev features: TEST anchor and test policy path), the agent
# jar, and the strict test policy. Writes <checkout>/target/bisbis/java-opts.
build() {
  local d=$1 b="$1/target/bisbis"
  mkdir -p "$b"
  local kind ref
  kind=$(grep -oP 'lexcipher-openssl", \K(tag|rev)(?= = ")' "$d/native/Cargo.toml")
  ref=$(grep -oP 'lexcipher-openssl", (tag|rev) = "\K[^"]+' "$d/native/Cargo.toml")
  [ -x "$b/ctl/bin/lexcipherctl" ] ||
    cargo install -q --locked --root "$b/ctl" --git https://github.com/lexcipher-sec/lexcipher-openssl \
      "--$kind" "$ref" lexcipherctl || return 1
  ( cd "$d" &&
    LEXCIPHER_TRUST_ANCHORS="$d/tests/keys/TEST-ONLY-anchors.hex" \
    CARGO_PROFILE_RELEASE_DEBUG=line-tables-only \
      cargo build -q --release --features dev -p lexcipher-jni ) || return 1
  # Keep Maven's output: when it fails, the reason is in the last lines (often HTTP 429).
  ( cd "$d" && tools/mvn-package.sh > "$OUT/mvn-$(basename "$d").log" 2>&1 ) ||
    { echo "mvn failed in $d; last lines:"; tail -40 "$OUT/mvn-$(basename "$d").log"; return 1; }
  cp "$d/target/release/liblexcipher_jni.so" "$d/agent/target/lexcipher-agent.jar" "$b/"
  # strict-dh3072: the strict profile with finite-field DH allowed (and, from format v4, its
  # size rules), so the DH operations are measured rather than refused.
  local pol="$d/tests/policies/strict-dh3072.yaml"; [ -f "$pol" ] || pol="$d/tests/policies/strict.yaml"
  "$b/ctl/bin/lexcipherctl" build "$pol" --out "$b/strict.bin" \
    --sign-key "$d/tests/keys/TEST-ONLY-policy-signing.pem" >/dev/null || return 1
  cat > "$b/variant.json" <<EOF
{"java_opts": ["-Dlexcipher.native=$b/liblexcipher_jni.so", "-javaagent:$b/lexcipher-agent.jar"],
 "env": {"LEXCIPHER_TEST_POLICY_PATH": "$b/strict.bin"}}
EOF
}

# The workloads, compiled once for every variant.
compile_bench() {
  mkdir -p "$OUT/classes"
  javac -nowarn -d "$OUT/classes" "$BOT/lexcipher-java/Bench.java" || return 1
  # Start-up programs for every Java version (bench.sh): compiled for Java 8.
  mkdir -p "$OUT/classes8"
  javac -nowarn --release 8 -d "$OUT/classes8" "$BOT/lexcipher-java/Start.java" "$BOT/lexcipher-java/Load.java" 2>/dev/null || return 1
  echo '{"java_opts": [], "env": {}}' > "$OUT/default-variant.json"
}

# jrun <variant.json> args...: run Bench under a variant.
jrun() {
  local v=$1; shift
  python3 - "$v" "$OUT/classes" "$@" <<'EOF'
import json, os, sys
v = json.load(open(sys.argv[1]))
env = dict(os.environ, **v["env"])
os.execvpe("java", ["java", *v["java_opts"], *os.environ.get("JAVA_EXTRA", "").split(),
                    "-cp", sys.argv[2], "Bench", *sys.argv[3:]], env)
EOF
}

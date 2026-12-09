#!/usr/bin/env bash
# Prepare an AlmaLinux 10 container (OpenSSL 3.5) for the given suites.
#   setup.sh tests bench ...
set -eu
W=" $* "
pk="gcc openssl openssl-devel pkgconf-pkg-config git binutils procps-ng diffutils findutils
    python3 elfutils gdb which time"
case "$W" in *" tests "*) pk="$pk crypto-policies-scripts" ;; esac
case "$W" in *" leaks "*) pk="$pk valgrind" ;; esac
case "$W" in *" flame "*) pk="$pk perf librsvg2-tools" ;; esac
dnf -y -q install epel-release >/dev/null
# shellcheck disable=SC2086
dnf -y -q install $pk >/dev/null
command -v cargo >/dev/null || {
  curl -sSf https://sh.rustup.rs | sh -s -- -y -q --profile minimal >/dev/null
}
# shellcheck disable=SC1091
. "$HOME/.cargo/env"
case "$W" in *" flame "*)
  command -v inferno-flamegraph >/dev/null || cargo install -q --locked inferno@0.12.3 ;;
esac
echo "setup done: $*"

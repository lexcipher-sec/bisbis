#!/usr/bin/env bash
# Prepare the ubuntu-24.04 runner (Rust, JDK and Maven come from the workflow).
#   setup.sh tests bench ...
set -eu
W=" $* "
pk="elfutils gdb time"
case "$W" in *" leaks "*) pk="$pk valgrind" ;; esac
case "$W" in *" flame "*) pk="$pk librsvg2-bin" ;; esac
# shellcheck disable=SC2086
sudo apt-get -qq update && sudo apt-get -qq install -y $pk >/dev/null
case "$W" in *" flame "*)
  sudo sysctl -q kernel.perf_event_paranoid=1 kernel.kptr_restrict=0
  command -v inferno-flamegraph >/dev/null || cargo install -q --locked inferno@0.12.3 ;;
esac
echo "setup done: $*"

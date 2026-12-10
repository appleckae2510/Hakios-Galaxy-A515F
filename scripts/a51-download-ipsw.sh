#!/usr/bin/env bash
# Fetch the exact upstream restore archive into a local workspace.
set -euo pipefail
out="${1:-$HOME/a51-inputs/iPhone10,3,iPhone10,6_16.5_20F66_Restore.ipsw}"
url='https://updates.cdn-apple.com/2023SpringFCS/fullrestores/032-85130/6AB0D10A-8AF9-4F6C-8CF5-A1B315CABE88/iPhone10,3,iPhone10,6_16.5_20F66_Restore.ipsw'
hash=c1091c401f67e3aa7cdfeb2cc19e6c79be3c957aae4e097a019e9ccea07d52f2
verify() {
  test "$(stat -c %s "$1")" = 6165698198 &&
    printf '%s  %s\n' "$hash" "$1" | sha256sum --check
}
mkdir -p "$(dirname "$out")"
if [ -f "$out" ]; then verify "$out"; else
  curl --fail --location --retry 4 --continue-at - --output "$out.part" "$url"
  verify "$out.part"
  mv "$out.part" "$out"
fi
printf 'Verified IPSW: %s\n' "$out"

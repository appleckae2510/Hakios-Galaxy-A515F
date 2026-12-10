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
if [ -f "$out" ]; then
  verify "$out"
else
  expected=6165698198
  part="$out.part"
  # Separate curl processes resume from the actual current size on network errors.
  for attempt in $(seq 1 16); do
    size=0
    [ ! -f "$part" ] || size=$(stat -c %s "$part")
    if [ "$size" -eq "$expected" ]; then
      if verify "$part"; then mv "$part" "$out"; break; fi
      echo "Checksum failed; discarding corrupt partial archive." >&2
      rm -f "$part"
      size=0
    elif [ "$size" -gt "$expected" ]; then
      rm -f "$part"
      size=0
    fi
    printf 'Download attempt %s/16, resume at %s bytes\n' "$attempt" "$size"
    if curl --fail --location --connect-timeout 30 --speed-limit 32768 --speed-time 90 --limit-rate 80M --continue-at - --output "$part" "$url"; then
      if verify "$part"; then mv "$part" "$out"; break; fi
    else
      rc=$?
      echo "curl exit $rc; retaining partial download for resume." >&2
      # Servers that reject range requests require a clean restart.
      if [ "$rc" = 33 ]; then rm -f "$part"; fi
    fi
    sleep $((attempt < 5 ? attempt * 2 : 10))
  done
  test -f "$out" || { echo "IPSW download exhausted retries." >&2; exit 1; }
  verify "$out"
fi
printf 'Verified IPSW: %s\n' "$out"

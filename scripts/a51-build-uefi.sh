#!/usr/bin/env bash
# Build the exported experimental UEFI overlay, not the retained R1 firmware.
# Run on Ubuntu 24.04 / WSL2. No device access.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MU="$ROOT/platform/Mu-Silicium"
BASE=e51cd877e31c8fbb322032dc4cb6715e83d25ad3
test ! -e "$MU" || { echo "Use a fresh checkout: $MU already exists" >&2; exit 1; }
git init "$MU"
git -C "$MU" remote add origin https://github.com/Project-Silicium/Mu-Silicium.git
git -C "$MU" fetch --depth 1 origin "$BASE"
git -C "$MU" checkout --detach FETCH_HEAD
git -C "$MU" submodule update --init --recursive --depth 1
python3 - "$ROOT" "$MU" <<'PY'
import json,pathlib,subprocess,sys
root,mu=map(pathlib.Path,sys.argv[1:])
manifest=json.loads((root/'manifests/current-sources.json').read_text())
for item in manifest['dependencies']:
    name=item['path']
    if name=='Mu-Silicium' or name.startswith('Mu-Silicium/'):
        p=mu/name.removeprefix('Mu-Silicium').lstrip('/')
        got=subprocess.check_output(['git','-C',str(p),'rev-parse','HEAD'],text=True).strip()
        if got!=item['commit']:
            raise SystemExit(f'UEFI dependency mismatch: {name}: {got} != {item["commit"]}')
PY
# Preserve the exported overlay's paths, including the Mu_Basecore changes.
cp -a "$ROOT/port/current-uefi/Mu-Silicium/." "$MU/"
python3 -m venv "$MU/.build-venv"
source "$MU/.build-venv/bin/activate"
pip install -r "$MU/pip-requirements.txt"
export CLANGPDB_AARCH64_PREFIX=aarch64-linux-gnu-
cd "$MU"
dev=Platforms/Samsung/a51Pkg/DeviceBuild.py
python3 "$dev" --setup -t RELEASE
python3 "$dev" --update -t RELEASE
python3 "$dev" TARGET=RELEASE ENABLE_SECUREBOOT=0 FD_BASE=0xa0000000 FD_SIZE=0x200000 FD_BLOCKS=0x200 DEVICE_MODEL=0
fd=Build/a51Pkg/RELEASE_CLANGPDB/FV/SILICIUM_UEFI.fd
test "$(stat -c %s "$fd")" = 2097152
mkdir -p "$ROOT/uefi-receipt"
sha256sum "$fd" | tee "$ROOT/uefi-receipt/firmware.sha256"
printf '%s\n' 'Experimental exported overlay; not the historical R1 FD; no physical boot validation.' > "$ROOT/uefi-receipt/README.txt"

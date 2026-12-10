# A51 local completion (experimental)

Build 7 is the verified kernel source CI run: https://github.com/appleckae2510/Hakios-Galaxy-A515F/actions/runs/48632621257
Use its unmodified kernel artifact ZIP (https://github.com/appleckae2510/Hakios-Galaxy-A515F/actions/runs/48632621257/artifacts/16448887850).
The QEMU test boots raw hello, not SpringBoard.

## Build firmware and package locally (Ubuntu 24.04 / WSL2)

Use a fresh checkout on the Linux filesystem, not /mnt/c. Supply your own exact iPhone X iOS 16.5 20F66 IPSW, stock SM-A515F boot.img (uncompressed), appropriate licensed SDK and local A51 firmware. Keep these private. A freshly built overlay is NOT the original retained R1 firmware and has not been tested on hardware.

Install host dependencies as used by the CI workflows, plus 7zip 23+, Python fonttools/lzfse, userland build dependencies, and theos Linux toolchain and iPhoneOS16.5 SDK as described by platform/xnu-deps/setup.sh. The new UEFI script clones pinned dependencies and builds locally:

```bash
bash scripts/a51-build-uefi.sh
python3 scripts/a51-build-local.py --ipsw /path/iphone-x-16.5.ipsw --stock-boot /path/stock-boot.img --kernel-zip /path/A51-XNU-kernel-NOT-FLASHABLE.zip --output "$HOME/a51-candidate"
```

The optional --r1-inputs points to retained original root.apfs and flashboot.apfs files matching published R1 hashes. Otherwise this builds a NEW userland, without assuming the missing Iris binary. --software-rendering omits the GL build. The initial candidate deliberately disables audio, storage writes, persistence and does not request overclocking; this is a conservative bring-up choice, not full peripheral enablement. No Apple or vendor images are uploaded to Actions.

Outputs: boot candidate, raw three-container Darwin system region, real-identity loader, root/flashboot, kernel and SHA256 manifest. The documented A51 boot layout expects a separate darwin partition. The original port's GPT GUID and LBAs are specific to its author's phone; do not use them on another phone. Creating a partition can wipe userdata. No automatic repartitioning or flashing is included.

## Windows read-only preflight

After the local build, copy the candidate directory to Windows and run:

```powershell
powershell -NoProfile -File scripts/a51-windows-preflight.ps1 -Adb C:\platform-tools\adb.exe -Bundle C:\a51-candidate
```

The preflight is intentionally not a flashing installer: hardware validation and device-specific GPT/system-install procedures remain necessary. Original stock firmware and a complete backup are required. No image is claimed flash-ready.

## Guarded Windows installer (experimental)

The Python 3.11+ installer works with Windows adb.exe. It starts read-only, checks the local bundle and the actual phone's GPT and partition geometry, and refuses a missing or ambiguous darwin partition.

```powershell
python scripts/a51-install.py --adb C:\platform-tools\adb.exe --bundle C:\a51-candidate
```

Only after reviewing the preflight, backing up Android and accepting the untested boot risk, use the explicit --install flag and a new --backup-dir. If the existing darwin system region does not already match, a separate explicit --write-system option is required. The installer asks for typed confirmation, backs up the old boot and the system region if it will be changed, verifies all writes and leaves the device in TWRP. There is no automatic repartition, formatting, reboot, recovery/DTBO modification or claimed hardware compatibility. If anything fails, stop and retain the backups. Do not copy the original author's GPT or write to a disk node.

This installer is source code, not a tested executable/APK. The CI checks are offline only; ADB streaming and actual hardware installation remain unverified.

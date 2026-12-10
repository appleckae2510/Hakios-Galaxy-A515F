# A51 local completion — build #7

The verified public kernel build succeeded with the placeholder loader in QEMU (Cortex-A53/GICv2, PID 1/UID 0). That is not iOS or a hardware test. Kernel archive: https://github.com/appleckae2510/Hakios-Galaxy-A515F/actions/runs/48632621257/artifacts/16448887850 ; archive SHA-256 f34eca295a4604a0b4e2db3961b5602054afd98a6996e1eea2ed9bfd73aaa323 ; kernel SHA-256 b7154b83c185eeac093944bea92bc1ac675fa48021943b57cbef0e95ced9cbec.

## Private local inputs (do not commit or upload)

- Your iPhone X 16.5 (20F66) IPSW, exactly 6165698198 bytes.
- Your locally supplied iPhoneOS16.5 SDK and compatible Theos Linux cctools (see platform/xnu-deps/setup.sh).
- A51-specific UEFI firmware and DTB from a trusted matching build/device; vendor resources, not included in the repository. The public UEFI overlays are older experiments, not the retained R1 firmware.
- A matching Darwin UFS system region (root filesystem plus OS and App cryptexes). Historical recipe uses 2042368 blocks of 4096 bytes; the actual device layout must be independently validated. The boot image alone does not provide this.
- Original R1 also uses a retained v3 APFS root and Iris app/diagnostics; these are not reproduced by a fresh generic userland build.

## WSL Ubuntu 24.04

Clone to a Linux filesystem, not /mnt/c. Supply your SDK/toolchain and install the host dependencies as documented in the successful workflow. From a fresh checkout:
```sh
cd platform
bash xnu-deps/setup.sh --stage1
cd ..
python3 scripts/a51-local-completion.py build-userland --ipsw /absolute/path/to/iPhone10,3,iPhone10,6_16.5_20F66_Restore.ipsw
```
The helper checks the IPSW and generates a real identity loader plus the root and flashboot APFS using the public recipe. This path is not yet run end-to-end on these private inputs. It does not rebuild the UFS system region and is not equivalent to historical R1.

For UEFI source preparation, in a separate fresh checkout:
```sh
python3 scripts/a51-local-completion.py prepare-uefi
```
This fetches the pinned Mu-Silicium revision and its submodules, checks manifest pins and overlays the A51 device sources. Use the upstream Building.md and device porting notes to supply the original vendor inputs. Missing or divergent source pins fail closed. The optional --experimental-overlay applies the historical exported overlays; do not assume they are R1 or tested. Follow the upstream build command python3 build_uefi.py -d a51 only after the actual A51 resources and HakiOS integration are available. The retained FD is not public.

## Experimental boot candidate packaging

Use a fresh packaging checkout and your locally built A51 UEFI parts directory containing BootShim.bin, SILICIUM_UEFI.fd, device-tree.dtb, ramdisk and mkbootimg.py. The kernel archive must be the exact verified ZIP above; do not repack it. The loader must have the IPSW identity, not the open QEMU placeholder. Supply the actual verified BOOT partition capacity in bytes, not a copied value from another phone. Run scripts/a51-local-completion.py package --help for the arguments. The helper validates the archive, payload size, APFS magic, Android v2 layout and boot size, and generates a candidate and SHA-256 receipt; it does not certify the firmware/DTB, full APFS contents or hardware. Conservative experimental boot args leave audio off and do not enable UFS writes, overclocking or persistence. This is intentionally not an automatic flasher.

Do not use the original darwin-write.py constants or old flash scripts on a new phone without checking actual partition GUIDs, sizes, model, recovery and backups. No partition creation, erase or flash is performed by this helper. A Windows installer is blocked until a real device-specific system-region image, known-good rollback and hardware-qualified candidate exist.

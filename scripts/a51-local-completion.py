#!/usr/bin/env python3
"""A51 local completion helpers. No device writes, no proprietary uploads."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
P = ROOT / "platform"
KERNEL_ZIP_SHA = "f34eca295a4604a0b4e2db3961b5602054afd98a6996e1eea2ed9bfd73aaa323"
KERNEL_COMMIT = "8a7a49c1bd52ec723e8855956422ae4f2f04e520"
MU_COMMIT = "e51cd877e31c8fbb322032dc4cb6715e83d25ad3"
IPSW_BYTES = 6165698198

def require(condition, msg):
    if not condition:
        raise SystemExit(msg)

def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def run(*args, cwd=P, env=None):
    print("+", *map(str, args), flush=True)
    subprocess.run(list(map(str, args)), cwd=cwd, env=env, check=True)

def file(path):
    p = Path(path).expanduser().resolve()
    require(p.is_file() and p.stat().st_size > 0, "Missing input: " + str(p))
    return p

def prepare_uefi(a):
    mu = P / "Mu-Silicium"
    require(not mu.exists(), "Use a fresh checkout; existing Mu-Silicium left untouched.")
    run("git", "init", mu)
    run("git", "remote", "add", "origin", "https://github.com/Project-Silicium/Mu-Silicium.git", cwd=mu)
    run("git", "fetch", "--depth", "1", "origin", MU_COMMIT, cwd=mu)
    run("git", "checkout", "--detach", "FETCH_HEAD", cwd=mu)
    run("git", "submodule", "update", "--init", "--recursive", cwd=mu)
    manifest = json.loads((ROOT / "manifests/current-sources.json").read_text())
    for dep in manifest["dependencies"]:
        rel = dep["path"]
        if rel == "Mu-Silicium" or rel.startswith("Mu-Silicium/"):
            folder = P / rel
            require(folder.exists(), "Missing dependency: " + rel)
            actual = subprocess.check_output(["git","-C",str(folder),"rev-parse","HEAD"],text=True).strip()
            require(actual == dep["commit"], "Dependency pin mismatch: " + rel)
    # Reconstruct the HakiOS boot manager and XNUP-aware BootShim, not plain Silicium.
    with tempfile.TemporaryDirectory() as tmp:
        uefi = Path(tmp)/"hakios-uefi"
        run("git","init",uefi)
        run("git","fetch","--depth","1","https://github.com/speedyg2200/hakios-uefi.git","26fe9a2844e0c2c852dca79cb173091744ba8aae",cwd=uefi)
        run("git","checkout","--detach","FETCH_HEAD",cwd=uefi)
        require((uefi/"BASE").read_text().strip()==MU_COMMIT,"HakiOS UEFI base mismatch")
        run("git","apply","--check",uefi/"hakios.patch",cwd=mu)
        run("git","apply","--whitespace=nowarn",uefi/"hakios.patch",cwd=mu)
        shutil.copytree(uefi/"files",mu,dirs_exist_ok=True)
        run(sys.executable,uefi/"branding/banner.py",mu/"Silicon/Silicium/SiliciumPkg/Include/Resources")
    shutil.copytree(P / "devices/a51/uefi/files", mu, dirs_exist_ok=True)
    if a.experimental_overlay:
        shutil.copytree(ROOT / "port/current-uefi/Mu-Silicium", mu, dirs_exist_ok=True)
    print("UEFI sources staged; supply original A51 DTB, vendor resources and firmware locally.")
    print("Historical overlays are experimental and not the retained R1 firmware.")
    print("Follow Mu-Silicium/Building.md; then python3 build_uefi.py -d a51 in that tree.")

def build_userland(a):
    ipsw = file(a.ipsw)
    require(ipsw.stat().st_size == IPSW_BYTES, "Wrong IPSW size: expected iPhone X 16.5 (20F66).")
    with zipfile.ZipFile(ipsw) as z:
        names = set(z.namelist())
        require({"BuildManifest.plist","Firmware/all_flash/DeviceTree.d22ap.im4p",
                 "096-04088-077.dmg","096-04666-078.dmg","096-03536-083.dmg"} <= names, "Wrong IPSW members")
    env = dict(os.environ, QUIET="1", GL="1", CRYPTEXES="flash", FLASHBOOT="1", REST="1", CHECK="1")
    env.pop("PREBUILT",None)
    require(not (P/"xnuloader/identity.h").exists(), "Use a fresh checkout: identity.h already exists")
    require((P/"xnu-deps/host/bin/ld64").exists(), "Set up local licensed SDK and toolchain with xnu-deps/setup.sh first.")
    run("bash","sysimage/unpack.sh",ipsw)
    run("bash","xnuloader/mkidentity.sh",ipsw)
    run("make","loader")
    run("bash","userland/build.sh",env=env)
    for rel in ("xnuloader/loader.efi","userland/root.apfs","userland/flashboot.apfs"):
        print(rel, sha(file(P/rel)))
    print("Local userland recipe output, not byte-identical R1. Separate Darwin UFS system region still required.")

def package(a):
    archive = file(a.kernel_zip)
    require(sha(archive)==KERNEL_ZIP_SHA, "Kernel archive is not the verified build #7 artifact.")
    parts = Path(a.uefi_parts).expanduser().resolve()
    for name in ("BootShim.bin","SILICIUM_UEFI.fd","device-tree.dtb","ramdisk","mkbootimg.py"):
        file(parts/name)
    require((parts/"SILICIUM_UEFI.fd").stat().st_size==0x200000,"UEFI FD must be 2 MiB.")
    # Packaging uses only explicit local UEFI inputs, not an old auto-detected tree.
    require(not (P/"Mu-Silicium/Build/a51Pkg/RELEASE_CLANGPDB/FV/SILICIUM_UEFI.fd").exists(),
            "Use a fresh packaging checkout without a competing UEFI build.")
    dest=P/"devices/a51/prebuilt"
    require(not dest.exists(), "Use a fresh packaging checkout; existing prebuilt left untouched.")
    out=Path(a.output).expanduser().resolve()
    require(not out.exists(), "Output directory already exists.")
    loader,root,boot=map(file,(a.loader,a.root,a.flashboot))
    require(loader.read_bytes()[:2]==b"MZ","Loader must be a PE EFI executable.")
    for apfs in (root,boot):
        with apfs.open("rb") as f:
            f.seek(32)
            require(f.read(4)==b"NXSB","Not an APFS container: "+str(apfs))
    require(a.confirm_identity, "Confirm a real locally built IPSW-identity loader (not loader-open).")
    require(a.confirm_uefi, "Confirm locally sourced A51 UEFI/DTB match this exact phone variant.")
    require(a.confirm_system, "Confirm matching Darwin system region exists or will be provisioned separately.")
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        kernel=Path(tmp)/"hakios-kernel"
        with zipfile.ZipFile(archive) as z:
            kernel.write_bytes(z.read("hakios-kernel"))
            declared=z.read("SHA256SUMS").decode().split()[0]
        require(sha(kernel)==declared,"Kernel file hash mismatch.")
        cmdline="loader_return_after=0 root_apfs=ufs_darwin ufs=2 bootcpu=4 cpus=7 touchscreen=1 a51gpu=8 a51audio=0"
        payload=out/"payload.bin"
        run(sys.executable,"xnuloader/mkpayload.py","-o",payload,
            "loader.efi="+str(loader),"kernel="+str(kernel),"ramdisk="+str(root),
            "resident="+str(boot),"--cmdline",cmdline,"--no-version")
        require(payload.stat().st_size<=0x04000000-0x1000,"Payload exceeds A51 reserved window.")
        shutil.copytree(parts,dest)
        image=out/"A51-HakiOS-experimental-boot.img"
        try:
            run(sys.executable,"mkxnuimg.py","--device","a51","-p",payload,"-o",image)
        finally:
            shutil.rmtree(dest)
        sys.path.insert(0,str(ROOT/"scripts"))
        from boot_formats import parse_boot
        parsed=parse_boot(image.read_bytes())
        require(parsed["page_size"]==2048 and parsed["header_version"]==2,"Unexpected A51 boot header.")
        require(parsed["kernel_addr"]==0x10008000 and parsed["ramdisk_addr"]==0x11000000,"Unexpected A51 addresses.")
        require(image.stat().st_size<=a.boot_partition_bytes,"Image exceeds user-verified BOOT size.")
        receipt={"kernel_commit":KERNEL_COMMIT,"kernel_sha256":declared,
                 "inputs":{str(x):sha(x) for x in [loader,root,boot]+[parts/n for n in ("BootShim.bin","SILICIUM_UEFI.fd","device-tree.dtb","ramdisk","mkbootimg.py")]},
                 "image_sha256":sha(image),"boot_header":parsed,"cmdline":cmdline,
                 "device_verified":False,"flash_performed":False,"system_region_included":False}
        (out/"receipt.json").write_text(json.dumps(receipt,indent=2)+"\n")
        print("Experimental candidate only; NO hardware qualification, NO installer, NO device writes.")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    u=sub.add_parser("prepare-uefi");u.add_argument("--experimental-overlay",action="store_true");u.set_defaults(fn=prepare_uefi)
    b=sub.add_parser("build-userland");b.add_argument("--ipsw",required=True);b.set_defaults(fn=build_userland)
    p=sub.add_parser("package")
    for arg in ("kernel-zip","uefi-parts","loader","root","flashboot","output"):
        p.add_argument("--"+arg,required=True)
    p.add_argument("--boot-partition-bytes",type=int,required=True)
    for arg in ("confirm-identity","confirm-uefi","confirm-system"):
        p.add_argument("--"+arg,action="store_true")
    p.set_defaults(fn=package)
    a=parser.parse_args();a.fn(a)
if __name__=="__main__":
    main()

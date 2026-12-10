#!/usr/bin/env python3
"""Build a NEW experimental A51 image locally. Never writes to a phone."""
import argparse, hashlib, json, os, pathlib, shutil, struct, subprocess, sys, zipfile
from boot_formats import parse_boot, parse_dt_table
ROOT=pathlib.Path(__file__).resolve().parents[1]
P=ROOT/'platform'
KZIP='f34eca295a4604a0b4e2db3961b5602054afd98a6996e1eea2ed9bfd73aaa323'
KERNEL='b7154b83c185eeac093944bea92bc1ac675fa48021943b57cbef0e95ced9cbec'
VERSION='2.3.4-hakios-darwin22.5-exynos9611-g8a7a49c1'
SYSTEM_SIZE=2042368*4096
def require(ok,msg):
    if not ok: raise SystemExit(msg)
def sha(p):
    with open(p,'rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def pin(p): return {'bytes':p.stat().st_size,'sha256':sha(p)}
def run(*args,env=None):
    print('+',*args,flush=True)
    subprocess.run([str(x) for x in args],cwd=P,env=env,check=True)
def apfs(p):
    with p.open('rb') as f:
        f.seek(32); require(f.read(4)==b'NXSB',f'Not a raw APFS container: {p}')
    require(p.stat().st_size%4096==0,f'Unaligned APFS: {p}')
def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ('ipsw','stock-boot','kernel-zip','output'):
        a.add_argument('--'+n,type=pathlib.Path,required=True)
    a.add_argument('--software-rendering',action='store_true')
    a.add_argument('--r1-inputs',type=pathlib.Path,help='Optional directory with original, hash-pinned root.apfs and flashboot.apfs')
    args=a.parse_args()
    require(sys.platform.startswith('linux'),'Run on Linux or WSL2, not native Windows.')
    ipsw,stock,kzip,out=(getattr(args,n).resolve() for n in ('ipsw','stock_boot','kernel_zip','output'))
    require(ipsw.stat().st_size==6165698198,'Expected iPhone X iOS 16.5 (20F66) IPSW, exact size.')
    require(sha(kzip)==KZIP,'Use unmodified Build #7 kernel artifact ZIP.')
    require(not out.exists(),'Output must not exist; preserve previous builds.')
    require(shutil.disk_usage(P).free>=35*1024**3,'At least 35 GiB free in the Linux workspace required.')
    require(shutil.disk_usage(out.parent).free>=10*1024**3,'At least 10 GiB free for output required.')
    mu=P/'Mu-Silicium'
    fd=mu/'Build/a51Pkg/RELEASE_CLANGPDB/FV/SILICIUM_UEFI.fd'
    require(fd.is_file() and fd.stat().st_size==2097152,'Build the A51 UEFI locally first (scripts/a51-build-uefi.sh).')
    require((mu/'Resources/ramdisk').is_file(),'Missing UEFI build ramdisk resource.')
    boot=stock.read_bytes(); hdr=parse_boot(boot)
    require(hdr['page_size']==2048 and hdr['kernel_addr']==0x10008000,'Stock boot header does not match the documented A51 layout.')
    sec=hdr['sections']['dtb']; dtb=boot[sec['offset']:sec['offset']+sec['size']]
    parse_dt_table(dtb)
    # The supplied A515F TWRP backup identifies the SoC family as exynos9610.
    require(hashlib.sha256(dtb).hexdigest()=='3e301b3d7666fc9b2796f3abbfef902e1019c98597cf860a717a36befa60084d' or b'exynos9611' in dtb or b'a51' in dtb,'Stock DTB is not the verified A51 tree; do not assume any Exynos9610 device is compatible.')
    for tool in ('clang','lld-link','7z','cc','git','make'):
        require(shutil.which(tool),f'Missing host tool {tool}')
    out.mkdir()
    with zipfile.ZipFile(kzip) as z:
        kernel=out/'hakios-kernel'; kernel.write_bytes(z.read('hakios-kernel'))
    require(sha(kernel)==KERNEL,'Kernel hash mismatch')
    dest=mu/'Resources/DTBs/a51.dtb'
    dest.parent.mkdir(parents=True,exist_ok=True)
    if dest.exists(): require(dest.read_bytes()==dtb,'Existing DTB differs from supplied stock boot image.')
    else: dest.write_bytes(dtb)
    env=dict(os.environ,IPSW=str(ipsw),KEEP='1')
    # Build identity from the locally provided IPSW, never use placeholder.
    identity=P/'xnuloader/identity.h'
    require(not identity.exists(),'Use a clean checkout: identity.h already exists.')
    run('bash','xnuloader/mkidentity.sh',ipsw,env=env)
    run('bash','xnuloader/build.sh',env=env)
    loader=out/'loader.efi'; shutil.copy2(P/'xnuloader/loader.efi',loader)
    if args.r1_inputs:
        old=args.r1_inputs.resolve()
        pins=json.loads((ROOT/'validation/touch-audio-r1/manifest.json').read_text())['entries']
        for name,entry in [('root.apfs','ramdisk'),('flashboot.apfs','resident')]:
            src=old/name
            require(src.stat().st_size==pins[entry]['size'] and sha(src)==pins[entry]['sha256'],f'Original R1 pin mismatch: {name}')
            shutil.copy2(src,out/name)
    else:
        # New build, not a byte-for-byte reconstruction of R1's retained userland.
        run('bash','xnu-deps/setup.sh','--stage1',env=env)
        require((P/'xnu-deps/host/bin/ld64').exists(),'Missing cross linker; cannot build userland.')
        run('bash','sysimage/unpack.sh',ipsw,env=env)
        jobs=P/'userland/rc.jobs.a51-local-candidate'
        require(not jobs.exists(),'Unexpected existing local job file')
        jobs.write_text('/redwood/bin/hello_dyn started by launchd\n')
        cleanenv={k:v for k,v in env.items() if k not in ('PREBUILT','GL','JB','ADSP','MODEM','SYSTEM','EXTRA','EXTRA_SHARE','INJECT','JOBS')}
        cleanenv.update(FLASHBOOT='1',CRYPTEXES='flash',REST='1',CHECK='1',RC_JOBS=jobs.name,QUIET='1')
        if not args.software_rendering: cleanenv['GL']='1'
        run('bash','userland/build.sh',env=cleanenv)
        for name in ('root.apfs','flashboot.apfs'):
            shutil.copy2(P/'userland'/name,out/name)
    for n in ('root.apfs','flashboot.apfs'): apfs(out/n)
    # Construct the documented three-container system region directly from local IPSW.
    parts=[]
    for name in ('096-04088-077.dmg','096-04666-078.dmg','096-03536-083.dmg'):
        src=P/'sysimage'/name
        run(sys.executable,'sysimage/ipsw-member.py',ipsw,name,src)
        raw=out/(name+'.apfs')
        with src.open('rb') as stream:
            stream.seek(32); already_raw=stream.read(4)==b'NXSB'
        if already_raw: shutil.copy2(src,raw)
        else: run(sys.executable,'tools/apfs/dmg.py','extract',src,raw)
        apfs(raw); parts.append(raw)
    require(parts[0].stat().st_size==5628755968,'Unexpected root filesystem size.')
    require(sum(p.stat().st_size for p in parts)==SYSTEM_SIZE,'Unexpected total system-region size; do not install.')
    system=out/'darwin-system.img'
    with system.open('wb') as dst:
        for p in parts:
            with p.open('rb') as src: shutil.copyfileobj(src,dst,4*1024**2)
    require(system.stat().st_size==SYSTEM_SIZE,'System image size mismatch.')
    for p in parts: p.unlink()
    # Conservative bring-up: no overclock or UFS writes, no persistent var store.
    cmdline='-v root_apfs=ufs_darwin ufs=2 ufs_write=0 var_store=0 bootcpu=4 cpus=7 small_cores_after=0 touchscreen=1 a51audio=0'
    payload=out/'payload.bin'
    run(sys.executable,'xnuloader/mkpayload.py','-o',payload,'loader.efi='+str(loader),'kernel='+str(kernel),
        'ramdisk='+str(out/'root.apfs'),'resident='+str(out/'flashboot.apfs'),'--cmdline',cmdline,'--kernel-version',VERSION)
    require(payload.stat().st_size<=0x04000000-0x1000,'Payload exceeds documented memory window.')
    image=out/'A51-experimental-boot.img'
    run(sys.executable,'mkxnuimg.py','--device','a51','-p',payload,'-o',image)
    h=parse_boot(image.read_bytes())
    require(h['page_size']==2048 and h['kernel_addr']==0x10008000 and h['sections']['dtb']['sha256']==hashlib.sha256(dtb).hexdigest(),'Boot image geometry/DTB mismatch.')
    require(image.stat().st_size<61865984,'Image exceeds historical A51 boot partition bound.')
    files={p.name:pin(p) for p in (image,system,kernel,loader,out/'root.apfs',out/'flashboot.apfs',payload)}
    receipt=dict(model='SM-A515F',kernel_version=VERSION,scope='experimental local candidate; not historical R1',hardware_verified=False,device_writes=False,
                 stock_boot=pin(stock),uefi=pin(fd),cmdline=cmdline,files=files)
    (out/'manifest.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print('Local candidate assembled. Hardware boot is NOT verified. Do not flash without a device-specific installation plan.')
if __name__=='__main__': main()

#!/usr/bin/env python3
"""Windows-compatible A51 installer. Read-only unless --install is supplied.
Never creates, shrinks, deletes, or formats a partition. Requires existing darwin.
An experimental candidate can fail to boot even with correct write verification.
"""
import argparse,binascii,hashlib,json,pathlib,re,shutil,struct,subprocess,sys,uuid
from boot_formats import parse_boot
SYSTEM_BYTES=2042368*4096
KERNEL_SHA='b7154b83c185eeac093944bea92bc1ac675fa48021943b57cbef0e95ced9cbec'
def need(ok,msg):
    if not ok: raise RuntimeError(msg)
def sha(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def crc(b): return binascii.crc32(b)&0xffffffff
def gpt_header(b,ss,diskbytes):
    need(len(b)==ss and b[:8]==b'EFI PART','GPT primary header missing')
    n=struct.unpack_from('<I',b,12)[0]
    need(92<=n<=ss,'GPT header size invalid')
    h=bytearray(b[:n]); want=struct.unpack_from('<I',h,16)[0]; h[16:20]=b'\0'*4
    need(crc(h)==want,'GPT header CRC mismatch')
    cur,back,first,last=struct.unpack_from('<4Q',b,24)
    table,nent,entsize,tcrc=struct.unpack_from('<QIII',b,72)
    need(cur==1 and back==diskbytes//ss-1 and 2<=table<first<=last<back,'GPT primary geometry invalid')
    need(0<nent<=4096 and 128<=entsize<=1024 and entsize%8==0,'GPT entry geometry invalid')
    need(table+(nent*entsize+ss-1)//ss<=first,'GPT entries overlap usable area')
    return table,nent,entsize,tcrc,first,last
def gpt_entries(raw,meta):
    table,n,sz,want,first,last=meta
    data=raw[:n*sz]; need(len(data)==n*sz and crc(data)==want,'GPT table CRC mismatch')
    entries=[]
    for i in range(n):
        e=data[i*sz:(i+1)*sz]
        if e[:16]==b'\0'*16: continue
        a,b=struct.unpack_from('<QQ',e,32)
        name=e[56:128].decode('utf-16-le').split('\0',1)[0].casefold()
        need(first<=a<=b<=last,'GPT partition out of usable range')
        entries.append((name,a,b,str(uuid.UUID(bytes_le=bytes(e[:16]))),i+1))
    order=sorted(entries,key=lambda x:x[1])
    need(all(a[2]<b[1] for a,b in zip(order,order[1:])),'Overlapping GPT partitions')
    return entries
class ADB:
    def __init__(self,exe,serial):
        self.base=[exe,'-s',serial]
    def shell(self,cmd):
        return subprocess.check_output(self.base+['shell',cmd],text=True,encoding='utf-8',errors='strict').strip()
    def raw(self,cmd,out=None):
        if out is None: return subprocess.check_output(self.base+['exec-out',cmd])
        with out.open('xb') as f: subprocess.run(self.base+['exec-out',cmd],stdout=f,check=True)
    def read_blocks(self,node,ss,skip,count):
        return self.raw(f'dd if={node} bs={ss} skip={skip} count={count} 2>/dev/null')
    def part(self,name):
        node=self.shell(f'readlink -f /dev/block/by-name/{name}')
        need(re.fullmatch(r'/dev/block/[A-Za-z0-9._/-]+',node),'Missing partition '+name)
        leaf=node.rsplit('/',1)[1]
        need(re.fullmatch(r'[A-Za-z0-9_]+',leaf),'Invalid partition basename')
        sys='/sys/class/block/'+leaf
        path=self.shell('readlink -f '+sys)
        disk=path.rsplit('/',2)[-2]
        need(re.fullmatch(r'sd[a-z]+|mmcblk[0-9]+',disk),'Unrecognized parent disk')
        parent='/dev/block/'+disk
        ss=int(self.shell('blockdev --getss '+parent))
        capacity=int(self.shell('blockdev --getsize64 '+parent))
        need(ss in (512,4096) and capacity%ss==0,'Unexpected logical sector geometry')
        meta=gpt_header(self.read_blocks(parent,ss,1,1),ss,capacity)
        table,n,sz,*_=meta
        entries=gpt_entries(self.read_blocks(parent,ss,table,(n*sz+ss-1)//ss),meta)
        matches=[e for e in entries if e[0]==name]
        need(len(matches)==1,'Missing or ambiguous GPT name '+name)
        _,a,b,typ,idx=matches[0]
        if name=='darwin': need(typ=='7c3457ef-0000-11aa-aa11-00306543ecac','darwin GPT type is not APFS')
        start=int(self.shell('cat '+sys+'/start'))*512
        size=int(self.shell('blockdev --getsize64 '+node))
        need(start==a*ss and size==(b-a+1)*ss and int(self.shell('cat '+sys+'/size'))*512==size,'GPT/sysfs geometry mismatch')
        need(int(self.shell('cat '+sys+'/partition'))==idx,'GPT index mismatch')
        dev=self.shell('cat '+sys+'/dev')
        need(not any(len(line.split())>2 and line.split()[2]==dev for line in self.shell('cat /proc/self/mountinfo').splitlines()),name+' is mounted')
        need(self.shell('blockdev --getro '+node)=='0',name+' is read-only')
        return dict(node=node,size=size,dev=dev,start=start,sector=ss)
    def verify_part(self,name,expected):
        need(self.part(name)==expected,'Partition identity changed: '+name)
    def remote_sha(self,node,length):
        need(length%2048==0,'Hash extent not aligned')
        result=self.shell(f'dd if={node} bs=2048 count={length//2048} 2>/dev/null | sha256sum')
        digest=result.split()[0]
        need(re.fullmatch(r'[a-fA-F0-9]{64}',digest),'Invalid device hash')
        return digest.lower()
    def backup(self,name,part,length,out):
        self.verify_part(name,part)
        partial=out.with_suffix(out.suffix+'.part')
        self.raw(f'dd if={part["node"]} bs=2048 count={length//2048} 2>/dev/null',partial)
        need(partial.stat().st_size==length and sha(partial)==self.remote_sha(part['node'],length),'Backup readback mismatch: '+name)
        partial.rename(out)
    def write(self,name,part,source):
        self.verify_part(name,part)
        node=part['node']; length=source.stat().st_size
        need(length<=part['size'] and length%2048==0,'Write extent invalid')
        # shell -T is binary stdin without PTY; no automatic reboot on failure.
        cmd=f'set -e; test "$(readlink -f /dev/block/by-name/{name})" = "{node}"; test "$(blockdev --getsize64 {node})" = "{part["size"]}"; dd of={node} bs=1048576; sync'
        with source.open('rb') as f: subprocess.run(self.base+['shell','-T',cmd],stdin=f,check=True)
        self.verify_part(name,part)
        need(self.remote_sha(node,length)==sha(source),'Write readback failed: '+name)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bundle',required=True,type=pathlib.Path); p.add_argument('--adb',default='adb')
    p.add_argument('--serial'); p.add_argument('--install',action='store_true')
    p.add_argument('--write-system',action='store_true',help='Explicitly replace existing darwin system region; backup first.')
    p.add_argument('--backup-dir',type=pathlib.Path)
    args=p.parse_args()
    need(not args.write_system or args.install,'--write-system requires --install')
    folder=args.bundle.resolve()
    m=json.loads((folder/'manifest.json').read_text())
    need(m['model']=='SM-A515F' and m['hardware_verified'] is False,'Expected experimental SM-A515F manifest')
    for n in ('A51-experimental-boot.img','darwin-system.img','hakios-kernel','payload.bin','loader.efi','root.apfs','flashboot.apfs'):
        f=folder/n; e=m['files'][n]
        need(f.stat().st_size==e['bytes'] and sha(f)==e['sha256'],'Bundle hash/size mismatch: '+n)
    need(sha(folder/'hakios-kernel')==KERNEL_SHA,'Incorrect tested kernel')
    boot=folder/'A51-experimental-boot.img'; system=folder/'darwin-system.img'
    need(system.stat().st_size==SYSTEM_BYTES,'Darwin system extent mismatch')
    payload=(folder/'payload.bin').read_bytes(); data=boot.read_bytes(); hdr=parse_boot(data)
    k=hdr['sections']['kernel']; body=data[k['offset']:k['offset']+k['size']]
    need(payload[:4]==b'XNUP' and payload in body,'Boot image does not contain its payload')
    need((folder/'hakios-kernel').read_bytes() in payload,'Payload does not contain tested kernel')
    rows=subprocess.check_output([args.adb,'devices'],text=True).splitlines()
    serials=[x.split()[0] for x in rows if re.fullmatch(r'\S+\s+(device|recovery)\s*',x)]
    if args.serial: need(args.serial in serials,'Requested serial not connected'); serial=args.serial
    else: need(len(serials)==1,'Connect one device or specify --serial'); serial=serials[0]
    adb=ADB(args.adb,serial)
    models=[adb.shell('getprop '+x) for x in ('ro.product.model','ro.product.vendor.model')]
    need('SM-A515F' in models,'SM-A515F model not confirmed')
    need(adb.shell('id -u')=='0' and bool(adb.shell('getprop ro.twrp.version')),'Rooted TWRP required')
    bp,dp=adb.part('boot'),adb.part('darwin')
    need(bp['node']!=dp['node'] and boot.stat().st_size<=bp['size'] and dp['size']>=SYSTEM_BYTES,'Partition extent mismatch')
    print('Verified bundle and GPT:',json.dumps({'serial':serial,'boot':bp,'darwin':dp},indent=2))
    if not args.install:
        print('READ-ONLY: no device writes. An existing correctly provisioned darwin partition is mandatory.')
        return
    need(args.backup_dir is not None,'--backup-dir required')
    backup=args.backup_dir.resolve(); need(not backup.exists(),'Use a new backup directory')
    battery=int(adb.shell('cat /sys/class/power_supply/battery/capacity'))
    need(battery>=50,'Charge battery to at least 50%')
    same=adb.remote_sha(dp['node'],SYSTEM_BYTES)==sha(system)
    need(same or args.write_system,'Darwin system differs; explicit --write-system required')
    need(shutil.disk_usage(backup.parent).free>=bp['size']+(0 if same else SYSTEM_BYTES)+1024**3,'Not enough backup space')
    print('EXPERIMENTAL: may fail to boot. Keep a complete Android backup and original firmware; never disconnect during writes.')
    need(input('Type INSTALL '+serial+' to authorize writes: ').strip()=='INSTALL '+serial,'Installation cancelled')
    backup.mkdir()
    adb.backup('boot',bp,bp['size'],backup/'boot-before.img')
    if not same: adb.backup('darwin',dp,SYSTEM_BYTES,backup/'darwin-system-before.img')
    (backup/'SHA256SUMS').write_text(''.join(f'{sha(f)}  {f.name}\n' for f in backup.glob('*.img')))
    if not same: adb.write('darwin',dp,system)
    adb.write('boot',bp,boot)
    print('Writes verified. Device remains in TWRP. No reboot initiated. Keep backups; actual iOS boot is unverified.')
if __name__=='__main__':
    try: main()
    except (RuntimeError,OSError,ValueError,KeyError,subprocess.CalledProcessError) as e:
        print('REFUSED/STOPPED:',e,file=sys.stderr); sys.exit(1)

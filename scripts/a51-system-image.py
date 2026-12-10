#!/usr/bin/env python3
"""Build the A51's three-container Darwin system region from a local verified IPSW."""
import argparse,hashlib,json,pathlib,shutil,sys,tempfile,zipfile
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'platform/tools/apfs'))
from dmg import Dmg,read_gpt,APFS_PART_TYPE
EXPECTED='c1091c401f67e3aa7cdfeb2cc19e6c79be3c957aae4e097a019e9ccea07d52f2'
MEMBERS=('096-04088-077.dmg','096-04666-078.dmg','096-03536-083.dmg')
def sha(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def need(x,msg):
    if not x: raise SystemExit(msg)
def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--ipsw',required=True,type=pathlib.Path)
    a.add_argument('--output',required=True,type=pathlib.Path)
    a.add_argument('--receipt',required=True,type=pathlib.Path)
    v=a.parse_args()
    need(v.ipsw.stat().st_size==6165698198 and sha(v.ipsw)==EXPECTED,'IPSW pin mismatch')
    need(not v.output.exists() and not v.receipt.exists(),'Output already exists')
    info=[]
    partial=v.output.with_suffix(v.output.suffix+'.part')
    need(not partial.exists(),'Partial output already exists')
    with tempfile.TemporaryDirectory(dir=v.output.parent) as tmp, zipfile.ZipFile(v.ipsw) as z, partial.open('xb') as dst:
        for name in MEMBERS:
            d=pathlib.Path(tmp)/name
            with z.open(name) as src,d.open('wb') as out: shutil.copyfileobj(src,out,4*1024**2)
            with d.open('rb') as f:
                f.seek(32); raw=f.read(4)==b'NXSB'
            if raw:
                length=d.stat().st_size
                with d.open('rb') as f: shutil.copyfileobj(f,dst,4*1024**2)
            else:
                reader=Dmg(str(d))
                start,length=0,reader.size
                if reader.read(32,4)!=b'NXSB':
                    parts=[p for p in read_gpt(reader) if p.type_guid==APFS_PART_TYPE]
                    need(len(parts)==1,'Cannot identify unique APFS partition in '+name)
                    start,length=parts[0].offset,parts[0].length
                need(reader.read(start+32,4)==b'NXSB','Not an APFS container: '+name)
                rawfile=pathlib.Path(tmp)/'raw.apfs'
                reader.extract(str(rawfile),start,length)
                with rawfile.open('rb') as f: shutil.copyfileobj(f,dst,4*1024**2)
                reader.f.close();rawfile.unlink()
            need(length%4096==0,'Unaligned APFS '+name)
            info.append({'member':name,'bytes':length})
            d.unlink()
            print(name,length,flush=True)
    need(info[0]['bytes']==5628755968,'Root region size mismatch')
    need(partial.stat().st_size==2042368*4096,'Complete system region size mismatch')
    digest=sha(partial)
    partial.rename(v.output)
    v.receipt.write_text(json.dumps({'build':'20F66','containers':info,'bytes':v.output.stat().st_size,'sha256':digest,'hardware_verified':False},indent=2)+'\n')
    print('System region verified:',digest)
if __name__=='__main__':main()

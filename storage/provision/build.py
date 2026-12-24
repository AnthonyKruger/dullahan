"""Build the standalone RH3 USB staging kit. No phone access."""
import io
import json
from pathlib import Path
import shutil
import sys
import tarfile

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from build_image import BUSYBOX, digest, recovery_entries

out=ROOT/'output/provision'
out.mkdir(parents=True,exist_ok=True)
sources=Path(__file__).resolve().parent
def artifact(version, name):
    expected=json.loads((ROOT/f'docs/releases/{version}.json').read_text())['artifacts'][name]
    path=ROOT/'output'/version/name
    if digest(path)!=expected['sha256'] or path.stat().st_size!=expected['bytes']:
        raise ValueError(name)
    return path

def build(admin=None,system=None,out=out):
    out.mkdir(exist_ok=True,parents=True)
    system=system or artifact('v0.4','system.img')
    boots=[artifact('v0.4.1','dullahan-v0.4.1-rh3-recovery.img'),artifact('v0.2.1','dullahan-v0.2.1-rh3-boot.img')]
    files={'etc/hash':digest(system).encode()+b'\n',
           'etc/boots':''.join(f'boot_{slot} {image.stat().st_size} {digest(image)}\n' for slot,image in zip('ab',boots)).encode(),
           'system.img':system.read_bytes(),'entry':(sources/'entry').read_bytes(),
           'bin/check':(sources/'check').read_bytes()}
    if admin:
        files['entry']=(ROOT/'storage/admin/entry').read_bytes()
        if 'bin/heads' in admin:
            files['entry']=files['entry'].replace(b'v0.4.2',b'v0.5')
        if 'lib/authority' in admin:
            files['entry']=files['entry'].replace(b'v0.4.2',b'v0.6')
            files['lib/authority']=admin['lib/authority']
        else:
            files['bin/account']=admin['bin/account']
        files['lib/libpthread.so.0']=admin['lib/libpthread.so.0']
    files.update({e.name:e.data for e in recovery_entries([]) if e.name in ('etc/rh3-layout','bin/layout')})
    for name,path,sha in [('bin/busybox',BUSYBOX,'61781806ad3650b0b9d2b3fc6971e2bffdca967af1a95375abd0578bafff14fb'),
                          ('bin/control',ROOT/'build/v0.4.1/control','d42e1b86e3428ddfc8a3f046160b1c86fb02e3b24d1201589e95b8ee67e8a164')]:
        if digest(path)!=sha:
            raise ValueError(name)
        files[name]=path.read_bytes()
    # Reuse the verified storage tools from the physical-trial generation.
    import gzip,hashlib
    raw=gzip.decompress((ROOT/'build/storage/ram-tools.tgz').read_bytes())
    if hashlib.sha256(raw).hexdigest()!='432cbbf09e57de50c8457f45a4b68f8462c29b7a6a68f4116a3882b69641a06c':
        raise ValueError('Unexpected storage tool set')
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        for item in archive:
            if not item.isfile() or '..' in Path(item.name).parts or item.name.startswith('/') or item.name in files:
                raise ValueError(item.name)
            files[item.name]=archive.extractfile(item).read()
    bundle=out/'bundle.tgz'
    with bundle.open('wb') as target,gzip.GzipFile(filename='',mode='wb',fileobj=target,mtime=0,compresslevel=3) as zipped,tarfile.open(fileobj=zipped,mode='w|',format=tarfile.USTAR_FORMAT) as tar:
        for name,data in sorted(files.items()):
            info=tarfile.TarInfo(name)
            info.size=len(data)
            info.mode=0o700 if name.startswith(('bin/','lib/')) else 0o600
            tar.addfile(info,io.BytesIO(data))
    shutil.copyfile(sources/'launch',out/'launch')
    (out/'SHA256SUMS').write_text(''.join(f'{digest(out/n)}  {n}\n' for n in ['bundle.tgz','launch']))
    print(bundle,bundle.stat().st_size)

if __name__=='__main__':
    build()

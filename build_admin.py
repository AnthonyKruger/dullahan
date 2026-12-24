"""Build the v0.4.2, v0.5 or v0.6 installer and paired RH3 boot images without device access."""
import argparse
import gzip
import hashlib
from pathlib import Path
import subprocess
import tarfile
import build_v04 as base
from storage.provision import build as kit

def build(stock,zig,version="v0.4.2"):
    root=base.ROOT
    base.work=root/'build'/version
    base.out=root/'output'/version
    base.system=base.out/'system.img'
    for d in [base.work,base.out]:
        d.mkdir(exist_ok=True,parents=True)
    archive=root/'build/storage/ram-tools.tgz'
    if hashlib.sha256(gzip.decompress(archive.read_bytes())).hexdigest()!='432cbbf09e57de50c8457f45a4b68f8462c29b7a6a68f4116a3882b69641a06c':
        raise ValueError('Unexpected storage tools')
    names=['ld-linux-aarch64.so.1','libargon2.so.1','libc.so.6','libgcc_s.so.1']
    with tarfile.open(archive) as tar:
        files={'lib/'+n:tar.extractfile('lib/'+n).read() for n in names}
    lib=base.work/'libargon2.so.1'
    lib.write_bytes(files['lib/libargon2.so.1'])
    files['lib/libpthread.so.0']=(root/'build/storage/packages/libc6/lib/aarch64-linux-gnu/libpthread.so.0').read_bytes()
    if hashlib.sha256(files['lib/libpthread.so.0']).hexdigest()!='434dcd27f22fc8bf236c0c00541a1e503d302aa796c333729a2cd15a4cfe4814':
        raise ValueError('Unexpected pthread compatibility library')
    exe=base.work/'account'
    subprocess.run([zig,'cc','-target','aarch64-linux-gnu.2.36','-Wall','-Werror','-Oz','-s',
                    *(['-DHEAD_GATE'] if version=='v0.6' else []),
                    root/'storage/admin/account.c',lib,'-o',exe],check=True)
    files['bin/account']=exe.read_bytes()
    if version in ("v0.5","v0.6"):
        control=base.work/'server-control'
        subprocess.run([zig,'cc','-target','aarch64-linux-musl','-static','-Oz','-s',
                        '-Wall','-Werror','-DSERVER_SLOT',root/'recovery/control.c','-o',control],check=True)
        files['bin/control']=control.read_bytes()
        files['bin/slot']=(root/'storage/admin/slot').read_bytes()
        for entry in base.entries('recovery-dev'):
            if entry.name in {'bin/check','bin/layout','etc/rh3-layout'}:
                files[entry.name]=entry.data
        if version=='v0.6':
            authorize=base.work/'authorize'
            subprocess.run([zig,'cc','-target','aarch64-linux-musl','-static','-Oz','-s',
                            '-Wall','-Werror',root/'ssh/authorize.c','-o',authorize],check=True)
            files['bin/authorize']=authorize.read_bytes()
            nonce=base.work/'nonce'
            subprocess.run([zig,'cc','-target','aarch64-linux-musl','-static','-Oz','-s',
                            '-Wall','-Werror',root/'storage/head/nonce.c','-o',nonce],check=True)
            files['bin/nonce']=nonce.read_bytes()
            with tarfile.open(archive) as tar:
                for item in tar:
                    if item.name.startswith('lib/') or item.name=='bin/cryptsetup':
                        files[item.name]=tar.extractfile(item).read()
            for name,source in [('init','init'),('bin/usb-shell','gate'),('lib/authority','authority')]:
                files[name]=(root/'storage/head'/source).read_bytes()
            files['etc/role']=b'server\n'
            files['etc/issue']=b''
        else:
            files['bin/heads']=(root/'ssh/heads').read_bytes()
        files['run/ssh-access']=(root/'ssh/access').read_bytes()
    base.build(stock,files)
    kit.build(files,base.system,base.out/'installer')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('stock',type=Path)
    parser.add_argument('--zig',default='zig')
    parser.add_argument('--version',choices=['v0.4.2','v0.5','v0.6'],default='v0.4.2')
    args=parser.parse_args()
    build(args.stock.resolve(),args.zig,args.version)

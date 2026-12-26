#!/usr/bin/env python3
"""Pack the RH3 boot pair and the separate encrypted-volume system payload."""
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
from build_image import ROOT, Entry, digest, run_aosp, write_ramdisk, EXPECTED_STOCK

# The original v0.5 lab installation stays paired with its existing recovery A.
RH3_V05_ORIGINAL = '771a683a2ea318413e2c601dda3f5215efb068b984a8d1cbff6da987828cc9e9'
src = ROOT/'storage/v04'
work = ROOT/'build/v0.4'
out = ROOT/'output/v0.4'
system = out/'system.img'
for d in (work,out):
    d.mkdir(parents=True,exist_ok=True)


def entries(version):
    manifest = json.loads((ROOT/f'docs/releases/{version}.json').read_text())
    archive = ROOT/f'output/{version}/headless-initramfs.cpio.gz'
    if digest(archive) != manifest['artifacts'][archive.name]['sha256']:
        raise ValueError(version)
    yield from unpack_entries(archive)


def unpack_entries(archive):
    raw = gzip.decompress(archive.read_bytes())
    pos = 0
    while raw[pos:pos+6] == b'070701':
        fields = [int(raw[j:j+8],16) for j in range(pos+6,pos+110,8)]
        pos += 110
        name = raw[pos:pos+fields[11]-1].decode()
        if name == 'TRAILER!!!':
            return
        pos = (pos+fields[11]+3)&~3
        yield Entry(name,fields[1],raw[pos:pos+fields[6]],fields[9],fields[10])
        pos = (pos+fields[6]+3)&~3
    raise ValueError('Incomplete cpio')


def file(name, data, mode=0o700):
    return Entry(name,stat.S_IFREG|mode,data)


def make_system(admin=None):
    files = {e.name:e for e in entries('v0.3')}
    files['init'] = file('init',(src/'system-init').read_bytes())
    files['etc/dullahan-version'] = file('etc/dullahan-version',b'v0.4\n',0o644)
    if admin:
        files.pop('bin/usb-shell')
        files['init']=file('init',(ROOT/'storage/admin/system-init').read_bytes())
        files['etc/dullahan-version']=file('etc/dullahan-version',(out.name+'\n').encode(),0o644)
        for name,data in admin.items():
            files[name]=file(name,data,0o755 if name=='bin/authorize' else 0o700)
    for d in ['srv','.probe']:
        files[d] = Entry(d,stat.S_IFDIR|0o700)
    files['.probe/old'] = file('.probe/old',b'lower\n')
    with tarfile.open(work/'root.tar','w',format=tarfile.USTAR_FORMAT) as archive:
        for e in files.values():
            if e.name == '.':
                continue
            t = tarfile.TarInfo(e.name)
            t.mode = stat.S_IMODE(e.mode)
            if stat.S_ISDIR(e.mode):
                t.type = tarfile.DIRTYPE
            elif stat.S_ISLNK(e.mode):
                t.type,t.linkname = tarfile.SYMTYPE,e.data.decode()
            elif stat.S_ISCHR(e.mode):
                t.type,t.devmajor,t.devminor = tarfile.CHRTYPE,e.major,e.minor
            elif stat.S_ISREG(e.mode):
                t.size = len(e.data)
            else:
                raise ValueError(e.name)
            archive.addfile(t,io.BytesIO(e.data))
    # Use an inode feature set compatible with the V3.05 4.14 kernel.
    with (work/'root.tar').open('rb') as stream:
        subprocess.run(['mke2fs','-q','-F','-t','ext4','-b','4096','-m','0',
                        '-O','none,extent,filetype,sparse_super,large_file,dir_index,ext_attr',
                        '-U','e5a2707f-fcad-485f-a0b8-cf9736db0c51','-E',
                        'hash_seed=e5a2707f-fcad-485f-a0b8-cf9736db0c51,lazy_itable_init=0',
                        '-d','-',system,'64M'],stdin=stream,check=True,
                       env={**os.environ,'E2FSPROGS_FAKE_TIME':'1735689600'})
    subprocess.run(['e2fsck','-fn',system],check=True)


def storage_tools():
    # Hash the same uncompressed tar stream used by all installer versions.
    data = gzip.decompress((ROOT/'build/storage/ram-tools.tgz').read_bytes())
    if hashlib.sha256(data).hexdigest() != '432cbbf09e57de50c8457f45a4b68f8462c29b7a6a68f4116a3882b69641a06c':
        raise ValueError('Unexpected storage tools')
    return tarfile.open(fileobj=io.BytesIO(data), mode='r:')


def early(role):
    files = {e.name:e for e in entries('recovery-dev')}
    with storage_tools() as tools:
        for member in tools:
            if not member.isfile() or not member.name.startswith(('bin/','etc/','lib/')) or '..' in Path(member.name).parts:
                raise ValueError(member.name)
            if role == 'recovery' and member.name == 'bin/mke2fs':
                continue
            files[member.name] = file(member.name,tools.extractfile(member).read())
    for d in ['data','scratch','overlay','lower','newroot']:
        files[d] = Entry(d,stat.S_IFDIR|0o700)
    for name,minor in [('random',8),('urandom',9)]:
        files['dev/'+name] = Entry('dev/'+name,stat.S_IFCHR|0o600,major=1,minor=minor)
    for name,source in [('bin/usb-shell','console'),('bin/volume','volume')]:
        files[name]=file(name,(src/source).read_bytes())
    files['etc/role']=file('etc/role',(role+'\n').encode())
    files['etc/disk']=file('etc/disk',b'sdc\n')
    files['etc/system.sha256']=file('etc/system.sha256',f'{digest(system)}  /data/system.img\n'.encode())
    if role == 'boot':
        files['bin/upper']=file('bin/upper',(src/'upper').read_bytes())
        files['lib/handoff']=file('lib/handoff',(src/'handoff').read_bytes())
        init=files['init'].data.decode()
        init=init.replace('    . /lib/start-hardware', '''    busybox setsid /bin/sh -c 'notice() { :; }; . /lib/start-hardware; wait' &
    watchers=$!''')
        init=init.replace('vt100\n','vt100\n    if [ -e /run/handoff ]; then . /lib/handoff; fi\n')
        files['init']=file('init',init.encode())
    return list(files.values())


def build(stock,admin=None):
    for name,sha in EXPECTED_STOCK.items():
        if digest(stock/name)!=sha:
            raise ValueError(name)
    original=stock/'boot_a.img'
    ref=work/'reference'
    ref.mkdir(exist_ok=True)
    args=shlex.split(run_aosp('unpack_bootimg.py','--boot_img',original,'--out',ref,
                              '--format','mkbootimg',text=True,capture_output=True).stdout)
    make_system(admin)
    outputs=[system]
    targets=['boot','recovery']
    if out.name == 'v0.5':
        targets.append('boot-original')
    for target in targets:
        role='boot' if target=='boot-original' else target
        ramdisk=work/(target+'.gz')
        files={f.name:f for f in early(role)}
        if admin:
            volume=(ROOT/'storage/admin/volume').read_bytes()
            if out.name in ('v0.5','v0.6'):
                volume=volume.replace(b'v0.4.2',out.name.encode())
            files['bin/volume']=file('bin/volume',volume)
            if role=='recovery':
                from build_recovery import install_menu
                control = (ROOT/'build/v0.4.1/control').read_bytes()
                if hashlib.sha256(control).hexdigest() != 'd42e1b86e3428ddfc8a3f046160b1c86fb02e3b24d1201589e95b8ee67e8a164':
                    raise ValueError('Unexpected recovery control')
                install_menu(files, control)
            else:
                # The normal root needs traversal by the unprivileged admin.
                upper=files['bin/upper'].data.replace(b'mkdir /overlay/upper /overlay/work',
                        b'mkdir /overlay/upper /overlay/work\nbusybox chmod 755 /overlay/upper')
                files['bin/upper']=file('bin/upper',upper)
            if role=='boot' and out.name!='v0.6':
                marker=b'notice "USB shell waiting on $tty_name"'
                init=files['init'].data
                if init.count(marker)!=1:
                    raise ValueError('auto hook')
                files['init']=file('init',init.replace(marker,
                    b'if /bin/volume auto; then . /lib/handoff; fi\n'+marker))
        if out.name == 'v0.5':
            if role=='boot':
                files['bin/control']=file('bin/control',admin['bin/control'])
            console=files['bin/usb-shell'].data
            console=console.replace(b'v0.4.1',b'v0.5').replace(b'v0.4',b'v0.5')
            files['bin/usb-shell']=file('bin/usb-shell',console)
        if out.name=='v0.6':
            # Keep the early ramdisk small. ssh-keygen and cryptsetup
            # use the same loader and shared objects. Never pack sshd here.
            ssh={e.name:e.data for e in entries('v0.3') if e.name.startswith('run/ssh-lab/')}
            for dep in ['ld-linux-aarch64.so.1','libc.so.6','libcrypto.so.3','libselinux.so.1','libpcre2-8.so.0']:
                if files['lib/'+dep].data!=ssh['run/ssh-lab/'+dep]:
                    raise ValueError('early ssh-keygen dependency mismatch: '+dep)
            files['lib/ssh-keygen']=file('lib/ssh-keygen',ssh['run/ssh-lab/ssh-keygen'])
            gate=admin['bin/usb-shell'].replace(b'lab=/run/ssh-lab',b'lab=/lib')
            files['bin/usb-shell']=file('bin/usb-shell',gate)
            for name in ['bin/nonce','lib/authority','etc/issue']:
                files[name]=file(name,admin[name])
            if role=='boot':
                files['bin/control']=file('bin/control',admin['bin/control'])
        if target=='boot-original':
            # Patch only the RAM upper after verifying the old immutable lower.
            files['etc/system.sha256']=file('etc/system.sha256',
                f'{RH3_V05_ORIGINAL}  /data/system.img\n'.encode())
            files['bin/account-update']=file('bin/account-update',admin['bin/account'])
            upper=files['bin/upper'].data + b"""
busybox cp /bin/account-update /newroot/bin/account.new
busybox chmod 700 /newroot/bin/account.new
busybox mv /newroot/bin/account.new /newroot/bin/account
busybox cmp /bin/account-update /newroot/bin/account
"""
            files['bin/upper']=file('bin/upper',upper)
        write_ramdisk(list(files.values()),ramdisk)
        args[args.index('--ramdisk')+1]=str(ramdisk)
        image=out/f'dullahan-{out.name}-rh3-{target}.img'
        run_aosp('mkbootimg.py',*args,'-o',image)
        check=work/target
        check.mkdir(exist_ok=True)
        run_aosp('unpack_bootimg.py','--boot_img',image,'--out',check,capture_output=True)
        for n in ['kernel','dtb','ramdisk']:
            if digest(check/n)!=digest(ramdisk if n=='ramdisk' else ref/n):
                raise ValueError(n)
        a,b=original.read_bytes()[:1660],image.read_bytes()[:1660]
        if len(b)!=1660 or any(a[i]!=b[i] for i in range(1660) if not (16<=i<20 or 576<=i<608)):
            raise ValueError('boot header')
        # RH3 fastboot writes a prefix. The existing factory AVB footer
        # points to metadata at 19,050,496 (A) or 19,046,400 (B).
        # Crossing either offset leaves a dangling footer and crashes LK.
        if image.stat().st_size>19046400:
            raise ValueError('RH3 boot payload overlaps factory metadata')
        outputs.append(image)
        print(target,image.stat().st_size)
    manifest=out/'build-info.json'
    manifest.write_text(json.dumps({'device':'Armor 8 Pro RH3 V3.05','status':('Head authentication candidate' if out.name=='v0.6' else
        'software identity candidate' if out.name=='v0.5' else
        'named admin candidate' if admin else 'prototype, no provisioning'),
        'stock':EXPECTED_STOCK,'system_source':'v0.3','capacity':33554432,
        'artifacts':{p.name:{'bytes':p.stat().st_size,'sha256':digest(p)} for p in outputs}},indent=2)+'\n')
    shutil.copyfile(ROOT/'output/v0.3/COPYRIGHT.busybox',out/'COPYRIGHT.busybox')
    (out/'SHA256SUMS').write_text(''.join(f'{digest(p)}  {p.name}\n' for p in outputs+[manifest,out/'COPYRIGHT.busybox']))


if __name__=='__main__':
    build(Path(sys.argv[1]).resolve())

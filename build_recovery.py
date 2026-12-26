"""Build the recovery-only v0.4.1 update. Preserve the v0.4 system digest."""
import argparse
import json
import shlex
import shutil
import subprocess
from build_v04 import ROOT, early, file, system, EXPECTED_STOCK
from build_image import digest, write_ramdisk, run_aosp, validate_static_arm64

def install_menu(files,control):
    src=ROOT/'recovery'
    files['bin/control'] = file('bin/control', control)
    for name,path in [('bin/confirm',src/'confirm'),('bin/usb-shell',src/'menu')]:
        files[name]=file(name,path.read_bytes())
    init=files['init'].data.decode()
    marker='notice "USB shell waiting on $tty_name"'
    if init.count(marker)!=1:
        raise ValueError('init hook')
    init=init.replace(marker,'''if /bin/check >/dev/null && [ "$(cat /sys/block/sdc/sdc3/dev)" = 8:35 ] &&
    mknod -m 600 /dev/rh3-para b 8 35; then
    /bin/confirm &
else
    echo 'confirmation disabled: layout' >/run/confirmation
fi
'''+marker)
    files['init']=file('init',init.encode())

def build(stock,zig):
    work=ROOT/'build/v0.4.1'
    out=ROOT/'output/v0.4.1'
    for d in (work/'stock', work/'recovery',out):
        d.mkdir(exist_ok=True,parents=True)
    for name,sha in EXPECTED_STOCK.items():
        if digest(stock/name)!=sha:
            raise ValueError(name)
    prev=json.loads((ROOT/'docs/releases/v0.4.json').read_text())
    if digest(system)!=prev['artifacts']['system.img']['sha256']:
        raise ValueError('wrong system')
    src=ROOT/'recovery'
    subprocess.run([zig,'cc','-target','aarch64-linux-musl','-static','-Oz','-s',
                    '-Wall','-Werror',src/'control.c','-o',work/'control'],check=True)
    files={item.name:item for item in early('recovery')}
    # Confirm that the base, including every storage tool, matches the tested image.
    write_ramdisk(list(files.values()),work/'base.gz')
    if digest(work/'base.gz')!=digest(ROOT/'build/v0.4/recovery/ramdisk'):
        raise ValueError('Recovery base drift')
    validate_static_arm64((work/'control').read_bytes())
    install_menu(files,(work/'control').read_bytes())
    archive=work/'recovery.gz'
    write_ramdisk(list(files.values()),archive)
    original=stock/'boot_a.img'
    args=shlex.split(run_aosp('unpack_bootimg.py','--boot_img',original,'--out',work/'stock',
                              '--format','mkbootimg',text=True,capture_output=True).stdout)
    args[args.index('--ramdisk')+1]=str(archive)
    image=out/'dullahan-v0.4.1-rh3-recovery.img'
    run_aosp('mkbootimg.py',*args,'-o',image)
    run_aosp('unpack_bootimg.py','--boot_img',image,'--out',work/'recovery',capture_output=True)
    for n in ['kernel','dtb','ramdisk']:
        if digest(work/'recovery'/n)!=digest(archive if n=='ramdisk' else work/'stock'/n):
            raise ValueError(n)
    a,b=original.read_bytes()[:1660],image.read_bytes()[:1660]
    if len(b)!=1660 or any(a[i]!=b[i] for i in range(1660) if not (16<=i<20 or 576<=i<608)):
        raise ValueError('boot header')
    if image.stat().st_size>33554432:
        raise ValueError('oversize')
    manifest=out/'build-info.json'
    manifest.write_text(json.dumps({'device':prev['device'],'target':'boot_a',
        'system_sha256':digest(system),'stock':EXPECTED_STOCK,
        'artifacts':{image.name:{'bytes':image.stat().st_size,'sha256':digest(image)}}},indent=2)+'\n')
    shutil.copyfile(ROOT/'output/v0.4/COPYRIGHT.busybox',out/'COPYRIGHT.busybox')
    (out/'SHA256SUMS').write_text(''.join(f'{digest(p)}  {p.name}\n' for p in [image,manifest,out/'COPYRIGHT.busybox']))
    print(image.name,image.stat().st_size,digest(image))

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('stock',type=type(ROOT))
    parser.add_argument('--zig',default='zig')
    opt=parser.parse_args()
    build(opt.stock.resolve(),opt.zig)

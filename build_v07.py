"""Upgrade only RH3 boot B. Use the released v0.6 encrypted system and recovery A."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess as sp

from build_v04 import ROOT, digest, file, run_aosp, unpack_entries, write_ramdisk

WORK = ROOT / 'build/v0.7'
OUT = ROOT / 'output/v0.7'
SOURCE = ROOT / 'storage/head'
LIB = ROOT / 'build/storage/packages/libssl3/usr/lib/aarch64-linux-gnu'


def replace(data, old, new):
    if data.count(old) != 1:
        raise ValueError('Unexpected base image at ' + repr(old))
    return data.replace(old, new)


def build(zig):
    WORK.mkdir(exist_ok=True, parents=True)
    OUT.mkdir(exist_ok=True, parents=True)
    manifest = json.loads((ROOT/'docs/releases/v0.6.json').read_text())
    original = ROOT/'output/v0.6/dullahan-v0.6-rh3-boot.img'
    if digest(original) != manifest['artifacts'][original.name]['sha256']:
        raise ValueError('Unrecognized v0.6 boot image')
    ref = WORK/'reference'
    ref.mkdir(exist_ok=True)
    args = shlex.split(run_aosp('unpack_bootimg.py', '--boot_img', original, '--out', ref,
                                '--format', 'mkbootimg', text=True, capture_output=True).stdout)
    files = {e.name: e for e in unpack_entries(ref/'ramdisk')}
    ssl = LIB/'libssl.so.3'
    crypto = LIB/'libcrypto.so.3'
    if (digest(ssl) != '9e171264a6651d714938e83d81277d16524c150a36eaa59ce56e79b9cdbea7ce'
            or crypto.read_bytes() != files['lib/libcrypto.so.3'].data):
        raise ValueError('Unexpected OpenSSL libraries')
    include = WORK/'include'
    include.mkdir(exist_ok=True)
    if not (include/'openssl').exists():
        (include/'openssl').symlink_to('/usr/include/openssl')
    exe = WORK/'autotls'
    sp.run([zig, 'cc', '-target', 'aarch64-linux-gnu.2.36', '-Wall', '-Werror', '-Oz', '-s',
            '-I', include, SOURCE/'autotls.c', ssl, crypto, '-o', exe], check=True)

    def put(name, data):
        files[name] = file(name, data)

    pthread = ROOT/'build/storage/packages/libc6/lib/aarch64-linux-gnu/libpthread.so.0'
    if digest(pthread) != '434dcd27f22fc8bf236c0c00541a1e503d302aa796c333729a2cd15a4cfe4814':
        raise ValueError('Unexpected pthread compatibility library')
    put('lib/libpthread.so.0', pthread.read_bytes())
    put('lib/libssl.so.3', ssl.read_bytes())
    put('bin/autotls', exe.read_bytes())
    put('lib/auto', (SOURCE/'auto').read_bytes())
    # bcdDevice filters hotplug events only. It is never an identity.
    put('lib/headless-usb.sh', replace(files['lib/headless-usb.sh'].data, b'0x0100', b'0x0107'))
    gate = replace(files['bin/usb-shell'].data, b'echo "D6 $nonce"', b'echo "D6 $nonce D7"')
    gate = replace(gate, b'case "$action" in\n    recover)', b'''. /lib/auto
case "$action" in
    auto) automatic ;;
    recover)''')
    gate = replace(gate, b'    status) echo', b'    pin) enroll ;;\n    status) echo')
    put('bin/usb-shell', gate)
    # USB remains bound across switch_root. Let the watcher close a probe
    # on the already running server without consuming a failed attempt.
    put('bin/upper', files['bin/upper'].data + b"""
busybox sed '/^read -r -t 120 action /a [ "$action" != cancel ] || exit 0' /lower/bin/usb-shell >/newroot/bin/gate.new
busybox grep -q '!= cancel' /newroot/bin/gate.new
busybox chmod 700 /newroot/bin/gate.new
busybox mv /newroot/bin/gate.new /newroot/bin/usb-shell
""")
    pack(WORK, OUT, original, manifest, ref, args, files, 'v0.7 automatic USB boot candidate')


def pack(work, out, original, manifest, ref, args, files, status):
    version = out.name
    ramdisk = work/'boot.gz'
    write_ramdisk(list(files.values()), ramdisk)
    args[args.index('--ramdisk')+1] = str(ramdisk)
    image = out/f'dullahan-{version}-rh3-boot.img'
    run_aosp('mkbootimg.py', *args, '-o', image)
    if image.stat().st_size > 19046400:
        raise ValueError('RH3 boot payload overlaps factory metadata')
    check = work/'boot'
    check.mkdir(exist_ok=True)
    run_aosp('unpack_bootimg.py', '--boot_img', image, '--out', check, capture_output=True)
    for name in ('kernel', 'dtb', 'ramdisk'):
        if digest(check/name) != digest(ramdisk if name == 'ramdisk' else ref/name):
            raise ValueError(name)
    a, b = original.read_bytes()[:1660], image.read_bytes()[:1660]
    if len(b) != 1660 or any(a[i] != b[i] for i in range(1660) if not (16 <= i < 20 or 576 <= i < 608)):
        raise ValueError('boot header')
    manifest['status'] = status
    manifest['system_source'] = 'v0.6'
    del manifest['artifacts'][original.name]
    manifest['artifacts'][image.name] = {'bytes': image.stat().st_size, 'sha256': digest(image)}
    (out/'build-info.json').write_text(json.dumps(manifest, indent=2)+'\n')
    print(image, image.stat().st_size, digest(image))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--zig', default='zig')
    build(parser.parse_args().zig)

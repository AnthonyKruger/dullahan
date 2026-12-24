"""Layer authenticated LAN discovery onto the verified v0.8 boot B."""
import argparse
import json
import shlex
import subprocess as sp

from build_v07 import ROOT, digest, file, pack, replace, run_aosp, unpack_entries

WORK = ROOT/'build/v0.9'
OUT = ROOT/'output/v0.9'


def network(data):
    # Patch the verified v0.8 policy, keeping its lock, profile validation,
    # ownership handling and radio lifecycle. Fail on an unexpected base.
    for old, new in (
        ('action=$1', 'action=$1\n. /lib/roaming'),
        ('    if [ "$client" = off ]; then', '    read_policy\n    if [ "$client" = off ]; then'),
        ('"$client" "$pin" >"$tmp"', '"$client" "${roam}$pin" >"$tmp"'),
        ('stop_ssh() {', 'stop_ssh() {\n    discovery_down'),
        ('    if ! address; then', '    if ! address; then\n        discovery_down'),
        ('    busybox rm -f "$d/lost"\n    if', '''    busybox rm -f "$d/lost"
    if [ ! -f "$d/ssh-paused" ]; then discovery_up; fi
    if'''),
        ('    echo "profile=', '''    if [ "$roam" = d9- ] && discovery_alive; then echo discovery=on
    else echo discovery=off; fi
    echo "profile='''),
        ('if [ "$action" = tick ]; then', '''if [ "$action" = relocate ]; then
    mkdir "$d/policy.lock" 2>/dev/null || exit 1
elif [ "$action" = tick ]; then'''),
        ('    tick) tick ;;', '    relocate) relocate "$arg" "$3" "$4" ;;\n    tick) tick ;;'),
        ('        if [ "$client" != off ]; then serve; fi', '        if [ "$client" != off ]; then discovery_up; serve; fi'),
        ('        pin=$body\n', '        pin=$body\n        discovery_down\n'),
        ('            client=off pin=-', '            client=off pin=- roam='),
        ('            pin=${arg#*,}', '            pin=${arg#*,}\n            read_policy'),
        ('            serve\n            persist_profile', '''            discovery_up
            serve
            persist_profile
            if [ "$roam" = d9- ]; then echo discovery=on; fi'''),
    ):
        data = replace(data, old.encode(), new.encode())
    return data


def build(zig):
    WORK.mkdir(exist_ok=True, parents=True)
    OUT.mkdir(exist_ok=True, parents=True)
    manifest = json.loads((ROOT/'docs/releases/v0.8.json').read_text())
    original = ROOT/'output/v0.8/dullahan-v0.8-rh3-boot.img'
    if digest(original) != manifest['artifacts'][original.name]['sha256']:
        raise ValueError('Unexpected v0.8 boot image')
    ref = WORK/'reference'
    ref.mkdir(exist_ok=True)
    args = shlex.split(run_aosp('unpack_bootimg.py', '--boot_img', original, '--out', ref,
                                '--format', 'mkbootimg', text=True, capture_output=True).stdout)
    files = {e.name: e for e in unpack_entries(ref/'ramdisk')}
    exe = WORK/'discovery'
    sp.run([zig, 'cc', '-target', 'aarch64-linux-musl', '-static', '-Os', '-s', '-Wall',
            '-Wextra', '-Werror', ROOT/'wifi/discovery.c', '-o', exe], check=True)
    path = 'lib/v08-bin-network'
    policy = network(files[path].data)
    sp.run(['sh', '-n'], input=policy, check=True)
    files[path] = file(path, policy)
    upper = files['bin/upper'].data
    for path, data in [('lib/roaming', (ROOT/'wifi/roaming').read_bytes()), ('bin/discovery', exe.read_bytes())]:
        name = 'lib/v09-' + path.replace('/', '-')
        files[name] = file(name, data)
        upper += f'''
busybox cp /{name} /newroot/{path}.new
busybox chmod 700 /newroot/{path}.new
busybox mv /newroot/{path}.new /newroot/{path}
busybox cmp /{name} /newroot/{path}
'''.encode()
    files['bin/upper'] = file('bin/upper', upper)
    pack(WORK, OUT, original, manifest, ref, args, files, 'v0.9 authenticated LAN discovery candidate')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--zig', default='zig')
    build(parser.parse_args().zig)

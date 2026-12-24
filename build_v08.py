"""Add post-unlock networking to the verified RH3 v0.7 boot B image."""
import json
import shlex

from build_v07 import ROOT, SOURCE, digest, file, pack, replace, run_aosp, unpack_entries

WORK = ROOT/'build/v0.8'
OUT = ROOT/'output/v0.8'


def server_files():
    gate = (SOURCE/'gate').read_bytes()
    gate = replace(gate, b'read -r -t 120 action arg digest signature extra',
                   b'read -r -t 120 action arg digest signature extra\n[ "$action" != cancel ] || exit 0')
    gate = replace(gate, b'case "$action" in\n    boot|inspect|recover)',
                   b'. /lib/network-gate\ncase "$action" in\n    boot|inspect|recover)')
    gate = replace(gate, b'            /run/ssh-access stop\n            /bin/account reboot',
                   b'            /bin/network shutdown\n            /bin/account reboot')
    gate = replace(gate, b'            rotate\n', b'''            rotate
            printf '%s\\n' "$public" >/run/paired-head
''')
    # Network actions are all handled by the signed post-unlock dispatcher.
    gate = replace(gate, b'identity|start)', b'identity)')
    gate = gate[:gate.index(b'                if [ "$action" = start ]')] + b'                ;;\n' + gate[gate.index(b'            run)'):]
    authority = replace((SOURCE/'authority').read_bytes(), b'|| /run/ssh-access stop', b'|| /bin/network revoke')
    init = replace((SOURCE/'init').read_bytes(), b'. /lib/start-hardware',
                   b'. /lib/start-hardware\nsupervise /bin/network watch </dev/null >/dev/null 2>&1 &')
    wifi = ROOT/'wifi'
    return {
        'init': init, 'bin/usb-shell': gate, 'lib/authority': authority,
        'lib/network-gate': (SOURCE/'network-gate').read_bytes(),
        'bin/network': (wifi/'network').read_bytes(), 'bin/wifi': (wifi/'activate').read_bytes(),
        'run/wifi/wifi': (wifi/'wifi').read_bytes(), 'run/wifi/lease': (wifi/'lease').read_bytes(),
    }


def build():
    WORK.mkdir(exist_ok=True, parents=True)
    OUT.mkdir(exist_ok=True, parents=True)
    manifest = json.loads((ROOT/'docs/releases/v0.7.json').read_text())
    original = ROOT/'output/v0.7/dullahan-v0.7-rh3-boot.img'
    if digest(original) != manifest['artifacts'][original.name]['sha256']:
        raise ValueError('Unrecognized v0.7 boot image')
    ref = WORK/'reference'
    ref.mkdir(exist_ok=True)
    args = shlex.split(run_aosp('unpack_bootimg.py', '--boot_img', original, '--out', ref,
                                '--format', 'mkbootimg', text=True, capture_output=True).stdout)
    files = {e.name: e for e in unpack_entries(ref/'ramdisk')}
    # Only the public authority crosses the verified system handoff.
    for name in ('bin/usb-shell', 'lib/auto'):
        files[name] = file(name, replace(files[name].data, b'echo ready >/run/handoff',
            b'''printf '%s\\n' "$public" >/newroot/run/paired-head
            echo ready >/run/handoff'''))
    # Replace v0.7's cancellation patch with the complete server gate.
    upper, marker, _ = files['bin/upper'].data.partition(b'\nbusybox sed ')
    if not marker:
        raise ValueError('Missing v0.7 overlay')
    for path, data in server_files().items():
        name = 'lib/v08-' + path.replace('/', '-')
        files[name] = file(name, data)
        upper += f'''
busybox cp /{name} /newroot/{path}.new
busybox chmod 700 /newroot/{path}.new
busybox mv /newroot/{path}.new /newroot/{path}
busybox cmp /{name} /newroot/{path}
'''.encode()
    files['bin/upper'] = file('bin/upper', upper)
    pack(WORK, OUT, original, manifest, ref, args, files, 'v0.8 persistent networking candidate')


if __name__ == '__main__':
    build()

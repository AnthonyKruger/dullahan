"""Pack the opt-in server installer into boot B, leaving both recovery and system.img alone."""

import json
import shlex
import subprocess as sp

from build_v07 import ROOT, digest, file, pack, replace, run_aosp, unpack_entries


def build():
    work = ROOT / "build/v0.10"
    out = ROOT / "output/v0.10"
    for path in (work, out):
        path.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((ROOT / "docs/releases/v0.9.json").read_text())
    original = ROOT / "output/v0.9/dullahan-v0.9-rh3-boot.img"
    if digest(original) != manifest["artifacts"][original.name]["sha256"]:
        raise ValueError("Unexpected v0.9 boot image")
    ref = work / "reference"
    ref.mkdir(exist_ok=True)
    args = shlex.split(
        run_aosp(
            "unpack_bootimg.py",
            "--boot_img",
            original,
            "--out",
            ref,
            "--format",
            "mkbootimg",
            text=True,
            capture_output=True,
        ).stdout
    )
    files = {e.name: e for e in unpack_entries(ref / "ramdisk")}

    def change(name, old, new):
        data = replace(files[name].data, old, new)
        sp.run(["sh", "-n"], input=data, check=True)
        files[name] = file(name, data)

    # Only the paired Head may supply UTC. Keep the original boot proof
    # and storage checks independent of this optional clock sample.
    change(
        "lib/auto",
        b'    /bin/volume boot "$bank" "$work/owner"',
        rb'''    if [ -n "$arg" ]; then
        case "$arg" in *[!0-9]*) exit 1;; esac
        [ "${#arg}" = 10 ] && [ "$digest" = - ] || exit 1
        printf '%s' "$signature" | busybox base64 -d >"$work/time.sig"
        printf 'D6 %s auto %s -\n' "$nonce" "$arg" |
            keygen -Y verify -f "$work/allowed" -I head -n dullahan-v06 -s "$work/time.sig" >/dev/null
        busybox date -u -s "@$arg" >/dev/null
    fi
    /bin/volume boot "$bank" "$work/owner"''',
    )
    change(
        "lib/v08-bin-usb-shell",
        b". /lib/network-gate",
        b". /lib/server-gate\n. /lib/network-gate",
    )
    policy = "lib/v08-bin-network"
    change(policy, b"pause() {", b"pause() {\n    /bin/server-control pause")
    change(
        policy,
        b"if ! address; then",
        b"if ! address; then\n        /bin/server-control pause",
    )
    change(
        policy,
        b'    busybox rm -f "$d/lost"\n',
        b'    busybox rm -f "$d/lost"\n    /bin/server-control tick || :\n',
    )
    change(
        policy,
        b"    forget|revoke)\n        pause",
        b"    forget|revoke)\n        /bin/server-control server-off\n        pause",
    )
    upper = files["bin/upper"].data
    for source, target in [
        ("usb-gate", "lib/server-gate"),
        ("control", "bin/server-control"),
        ("launch", "bin/server-launch"),
        ("install", "bin/server-install"),
    ]:
        folder = ROOT / "server"
        if source != "install":
            folder /= "v010"
        payload = (folder / source).read_bytes()
        sp.run(["sh", "-n"], input=payload, check=True)
        files["lib/v010-" + source] = file("lib/v010-" + source, payload)
        upper += f"busybox cp /lib/v010-{source} /newroot/{target}\nbusybox chmod 700 /newroot/{target}\n".encode()
    files["bin/upper"] = file("bin/upper", upper)
    pack(
        work,
        out,
        original,
        manifest,
        ref,
        args,
        files,
        "v0.10 development server, see docs/v0.10.md for the RH3 trial",
    )


if __name__ == "__main__":
    build()

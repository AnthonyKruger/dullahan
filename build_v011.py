"""Harden v0.10 boot B. No kernel, recovery or system change."""

import argparse
import json
import shlex
import subprocess as sp

from build_v07 import (
    LIB,
    ROOT,
    SOURCE,
    digest,
    file,
    pack,
    replace,
    run_aosp,
    unpack_entries,
)

WORK = ROOT / "build/v0.11"
OUT = ROOT / "output/v0.11"

# End every process of one UID. Detached owner jobs keep files on /srv open
# and otherwise outlive both a restart request and the Head that began them.
END_JOBS = b"""end_jobs() {
    for entry in $(busybox ls /proc); do
        case "$entry" in *[!0-9]*) continue;; esac
        if busybox grep -Eq "^Uid:[[:space:]]+$1[[:space:]]" "/proc/$entry/status" 2>/dev/null; then
            kill -KILL "$entry" 2>/dev/null || :
        fi
    done
}
"""

PATCHES = {
    # Announce the in-session clock before the challenge. Older Heads skip
    # the line. A request that still carries a signed sample is refused
    # before it can use up an attempt.
    "bin/usb-shell": [
        (b'echo "D6 $nonce D7"', b'echo D11\necho "D6 $nonce D7"'),
    ],
    "lib/auto": [
        (
            b"automatic() {\n    reserve auth\n",
            b'automatic() {\n    [ -z "$arg" ] || exit 1\n    reserve auth\n',
        ),
        (
            b"""    if [ -n "$arg" ]; then
        case "$arg" in *[!0-9]*) exit 1;; esac
        [ "${#arg}" = 10 ] && [ "$digest" = - ] || exit 1
        printf '%s' "$signature" | busybox base64 -d >"$work/time.sig"
        printf 'D6 %s auto %s -\\n' "$nonce" "$arg" |
            keygen -Y verify -f "$work/allowed" -I head -n dullahan-v06 -s "$work/time.sig" >/dev/null
        busybox date -u -s "@$arg" >/dev/null
    fi
""",
            # autotls accepted this sample under the Head's boot signature.
            b"""    when=$(cat "$work/time")
    case "$when" in *[!0-9]*) exit 1;; esac
    [ "${#when}" = 10 ] || exit 1
    busybox date -u -s "@$when" >/dev/null
""",
        ),
    ],
    # The discovery responder limits a policy change with alarm(12). An
    # untrapped SIGALRM ends the shell without its EXIT handler and leaves
    # policy.lock in place until the next power cycle.
    "lib/v08-bin-network": [
        (b"trap 'exit 1' HUP INT TERM\n", b"trap 'exit 1' HUP INT TERM ALRM\n"),
    ],
    "lib/v010-control": [
        (
            b"""        trap 'busybox rmdir "$runtime/lock"' EXIT\n""",
            b"""        trap 'busybox rmdir "$runtime/lock"' EXIT
        trap 'exit 1' HUP INT TERM ALRM\n""",
        ),
        # A workload that ignores TERM must not block restart or recovery.
        # Its namespace ends with its first process.
        (
            b"        if alive; then echo 'Server still running'; exit 1; fi\n",
            b"""        if alive; then
            for proc in /proc/[0-9]*; do
                [ -f "$proc/status" ] || continue
                parent=$(busybox awk '/^PPid:/{print $2}' "$proc/status" 2>/dev/null) || continue
                if [ "$parent" = "$runner" ]; then
                    kill -KILL "${proc##*/}" 2>/dev/null || :
                fi
            done
            for n in 1 2 3; do
                alive || break
                sleep 1
            done
        fi
        if alive; then echo 'Server still running'; exit 1; fi\n""",
        ),
    ],
    "lib/v08-lib-authority": [
        (b"rotate() {\n", END_JOBS + b"rotate() {\n"),
        # A replaced Head must not keep running as the owner.
        (
            b'    [ "$role" != server ] || /bin/network revoke\n',
            b"""    if [ "$role" = server ]; then
        /bin/network revoke
        end_jobs 1001
    fi\n""",
        ),
    ],
    "lib/v08-bin-usb-shell": [
        # Teardown is best effort. A stuck lock, radio or owner job must not
        # leave the power button as the only way to restart.
        (
            b"            /bin/network shutdown\n            /bin/account reboot",
            b"""            /bin/network shutdown || /run/ssh-access stop || :
            end_jobs 1001
            end_jobs 21001
            sleep 1
            /bin/account reboot""",
        ),
        # The Head stops listening after 90 seconds. End the command first,
        # or one that never exits shuts out every later signed request.
        (
            b'                /bin/account run "$command" </dev/null ;;',
            b'                busybox timeout -s KILL 80 /bin/account run "$command" </dev/null ;;',
        ),
    ],
}


def build(zig):
    for path in (WORK, OUT):
        path.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((ROOT / "docs/releases/v0.10.json").read_text())
    original = ROOT / "output/v0.10/dullahan-v0.10-rh3-boot.img"
    if digest(original) != manifest["artifacts"][original.name]["sha256"]:
        raise ValueError("Unexpected v0.10 boot image")
    ref = WORK / "reference"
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
    ssl, crypto = LIB / "libssl.so.3", LIB / "libcrypto.so.3"
    if (
        ssl.read_bytes() != files["lib/libssl.so.3"].data
        or crypto.read_bytes() != files["lib/libcrypto.so.3"].data
    ):
        raise ValueError("Unexpected OpenSSL libraries")
    exe = WORK / "autotls"
    sp.run(
        [
            zig,
            "cc",
            "-target",
            "aarch64-linux-gnu.2.36",
            "-Wall",
            "-Werror",
            "-Oz",
            "-s",
        ]
        + [
            "-DD11",
            "-I",
            ROOT / "build/v0.7/include",
            SOURCE / "autotls.c",
            ssl,
            crypto,
            "-o",
            exe,
        ],
        check=True,
    )
    files["bin/autotls"] = file("bin/autotls", exe.read_bytes())
    for name, changes in PATCHES.items():
        data = files[name].data
        for old, new in changes:
            data = replace(data, old, new)
        sp.run(["sh", "-n"], input=data, check=True)
        files[name] = file(name, data)
    pack(
        WORK,
        OUT,
        original,
        manifest,
        ref,
        args,
        files,
        "v0.11 hardening candidate, VM checked, not yet trialled on RH3",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zig", default="zig", help="Path to Zig 0.13.0")
    build(parser.parse_args().zig)

#!/usr/bin/env python3
"""Inspect the actual RH3 kernel in the current boot image without booting it."""

import argparse
import hashlib
import re
import zlib
from pathlib import Path

OPTIONS = [
    "NAMESPACES",
    "PID_NS",
    "USER_NS",
    "NET_NS",
    "UTS_NS",
    "IPC_NS",
    "CGROUPS",
    "CGROUP_SCHED",
    "CFS_BANDWIDTH",
    "CPUSETS",
    "MEMCG",
    "CGROUP_PIDS",
    "CGROUP_DEVICE",
    "CGROUP_CPUACCT",
    "SECCOMP",
    "SECCOMP_FILTER",
    "SWAP",
    "ZRAM",
    "NET_SCHED",
    "NET_SCH_HTB",
    "NET_CLS_U32",
    "IP_NF_FILTER",
    "IP6_NF_FILTER",
    "NETFILTER_XT_MATCH_CONNTRACK",
    "EXT4_FS",
    "QUOTA",
    "OVERLAY_FS",
    "SECURITY_SELINUX",
]


def inspect(kernel):
    image = zlib.decompress(kernel, 31)
    if image.count(b"IKCFG_ST") != 1:
        raise ValueError("Expected a single embedded Linux configuration")
    config = zlib.decompress(image.split(b"IKCFG_ST")[1], 31).decode("ascii")
    values = dict(re.findall(r"^CONFIG_(\w+)=(y|m)$", config, re.MULTILINE))
    return {
        key: {"m": "module", "y": "built in"}.get(values.get(key), "absent")
        for key in OPTIONS
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "kernel", type=Path, nargs="?", default=Path("build/v0.9/boot/kernel")
    )
    raw = parser.parse_args().kernel.read_bytes()
    print("Kernel SHA-256", hashlib.sha256(raw).hexdigest())
    for key, value in inspect(raw).items():
        print(f"{key:34} {value}")

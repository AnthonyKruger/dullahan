#!/usr/bin/env python3
"""Paired desktop client for the Debian service environment."""

import argparse
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import discovery
import head_identity
import management
import saved_wifi

HOME = (
    Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    / "dullahan/servers"
)


def provision(profile, kit, address, ssh=2223, owner=None):
    """Create a new pair in private, empty directories during trusted setup."""
    ip = ipaddress.IPv4Address(address)
    if not ip.is_private or ip.is_unspecified or ip.is_link_local:
        raise ValueError("Direct LAN address required")
    for directory in (profile, kit):
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)

    def run(*args):
        subprocess.run(args, check=True, stdout=subprocess.DEVNULL)

    if owner:
        (profile / "head").symlink_to(owner / "client")
        (profile / "head.pub").write_bytes((owner / "client.pub").read_bytes())
    for path in [kit / "host"] if owner else [kit / "host", profile / "head"]:
        run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", path)
    (kit / "admin.pub").write_bytes(management.admin_public(profile))
    (kit / "head.pub").write_bytes((profile / "head.pub").read_bytes())
    (profile / "known_hosts").write_bytes(
        b"dullahan-server " + (kit / "host.pub").read_bytes()
    )
    (profile / "endpoint.json").write_text(json.dumps({"address": str(ip), "ssh": ssh}))


class Client:
    def __init__(self, profile):
        self.discovery_lock = threading.Lock()
        self.next_discovery = 0
        self.source = None
        self.profile = Path(profile).absolute()
        info = self.profile.lstat()
        if (
            not self.profile.is_dir()
            or self.profile.is_symlink()
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            raise ValueError("Unsafe server profile")
        endpoint = self.profile / "endpoint.json"
        self.check_record(endpoint)
        self.endpoint = json.loads(endpoint.read_text())
        if not isinstance(self.endpoint, dict):
            raise ValueError("Invalid endpoint")
        port = self.endpoint.get("ssh")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Invalid SSH port")
        ip = ipaddress.IPv4Address(self.endpoint["address"])
        if not (ip.is_loopback or any(ip in net for net in saved_wifi.PRIVATE)):
            raise ValueError("Expected a private Body address")
        self.address = str(ip)
        if self.endpoint.get("source"):
            source = str(ipaddress.IPv4Address(self.endpoint["source"]))
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                try:
                    sock.bind((source, 0))
                except OSError:
                    pass
                else:
                    self.source = source

    @staticmethod
    def check_record(path):
        info = path.lstat()
        if (
            path.is_symlink()
            or not path.is_file()
            or info.st_uid != os.getuid()
            or info.st_nlink != 1
            or info.st_mode & 0o022
        ):
            raise ValueError("Unsafe Body connection record")

    def request(self, action, name="", timeout=None):
        payload = {"action": action, "name": name}
        limit = timeout or (10 if action == "dashboard" else 1300)
        try:
            return management.request(self, payload, limit)
        except (ConnectionError, TimeoutError):
            # Never replay a command that may already have changed the Body.
            if (
                action not in ("dashboard", "web-status", "update-status")
                or not (self.profile / "head").is_symlink()
            ):
                raise
            with self.discovery_lock:
                owner = (self.profile / "head").resolve(strict=True).parent
                if time.monotonic() < self.next_discovery or not discovery.enabled(
                    owner
                ):
                    raise
                self.next_discovery = time.monotonic() + 30
                try:
                    address, source = discovery.locate(True, owner)
                except discovery.SigningError as exc:
                    raise ConnectionError(str(exc)) from exc
                except (ValueError, OSError, subprocess.SubprocessError) as exc:
                    raise ConnectionError(
                        "No signed discovery reply. Check the LAN or use paired USB."
                    ) from exc
                result = management.request(self, payload, limit, address, source)
                self.address, self.source = address, source
                self.endpoint.update(address=address, source=source)
                management.publish(
                    self.profile, "endpoint.json", json.dumps(self.endpoint).encode()
                )
                return result

    def shell(self, sftp=False):
        return self.ssh_args("steward", sftp)

    def admin_terminal(self):
        return self.ssh_args("debian")

    def ssh_args(self, role, sftp=False, address=None, source=None):
        if role not in {"steward", "admin", "debian"}:
            raise ValueError("Unknown SSH role")
        self.check_record(self.profile / "known_hosts")
        args = [
            "sftp" if sftp else "ssh",
            "-F",
            "/dev/null",
            "-P" if sftp else "-p",
            str(self.endpoint["ssh"]),
            "-i",
            str(self.profile / ("admin" if role in ("admin", "debian") else "head")),
            "-o",
            "IdentitiesOnly=yes",
            "-o",
            "HostKeyAlias=dullahan-server",
            "-o",
            "GlobalKnownHostsFile=/dev/null",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "UserKnownHostsFile=" + str(self.profile / "known_hosts"),
        ]
        args += [
            "-o",
            head_identity.paired_agent() if role == "steward" else "IdentityAgent=none",
            "-o",
            "BatchMode=yes",
            "-o",
            "PreferredAuthentications=publickey",
            "-o",
            "UpdateHostKeys=no",
            "-o",
            "ServerAliveInterval=15",
            "-o",
            "ServerAliveCountMax=3",
            "-o",
            "ConnectTimeout=5",
            "-o",
            "ForwardAgent=no",
            "-o",
            "ClearAllForwardings=yes",
        ]
        if source or self.source:
            args += ["-o", "BindAddress=" + (source or self.source)]
        if role == "admin":
            args += ["-T", "-s"]
        elif role == "debian":
            args += ["-tt"]
        return [*args, role + "@" + (address or self.address)]


def dashboard_command(client, action, name=""):
    if action == "ip":
        # Do not send the user to an address taken over by a different lease.
        try:
            if "api" in client.endpoint and not (client.profile / "admin").exists():
                # Keep address lookup usable until the signed upgrade. This
                # checks the pinned SFTP server without issuing admin commands.
                check = subprocess.run(
                    client.shell(True),
                    input=b"pwd\nbye\n",
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                if check.returncode:
                    raise ConnectionError("Legacy SSH check failed")
            else:
                client.request("dashboard", timeout=5)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            raise ValueError(
                f"Could not verify the Body at its last address ({client.address}). Check the network with dullahan usb network."
            ) from exc
        print(client.address)
        return
    if action == "web-enable":
        status = client.request("web-status")
        if status.get("error"):
            raise ValueError(status["error"])
        if status["output"] == "http-active":
            print(f"http://{client.address}/")
            return
        if status["output"] != "disabled":
            raise ValueError("Update to the v0.17 manager before enabling HTTP.")
        print("Anyone on this LAN can read the dashboard over unencrypted HTTP.")
        while True:
            default = client.endpoint.get("name", "")
            if not name:
                name = input(f"Server name [{default}]: ").strip() or default
            name = name.lower()
            if re.fullmatch(r"[a-z]([a-z0-9-]{0,30}[a-z0-9])?", name):
                break
            print(
                "Use 1 to 32 letters, digits or internal hyphens. Start with a letter."
            )
            name = ""
    result = client.request("web-status" if action == "web-open" else action, name)
    if result.get("error"):
        raise ValueError(result["error"])
    if action in ("web-open", "web-status"):
        if result["output"] != "http-active":
            if action == "web-open":
                raise ValueError(
                    "Dashboard unavailable. Check the manager version and web-status."
                )
            print(result["output"])
            return
        if action == "web-open":
            subprocess.Popen(
                ["xdg-open", f"http://{client.address}/"], start_new_session=True
            )
        print(f"http://{client.address}/")
        return
    if action == "web-enable":
        if client.request("web-status").get("output") != "http-active":
            raise ValueError("Dashboard activation unconfirmed. Check web-status.")
        client.endpoint["name"] = name
        print(f"http://{client.address}/")
    else:
        print(result["output"])
    client.endpoint.pop("renewable", None)
    management.publish(
        client.profile, "endpoint.json", json.dumps(client.endpoint).encode()
    )


DASHBOARD_COMMANDS = ("ip", "web-enable", "web-disable", "web-status", "web-open")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument(
        "action",
        help="Manager operation, ip, web-enable, web-disable, web-status, web-open, shell, sftp, or apt VERB [PACKAGE]",
    )
    parser.add_argument("name", nargs="?", default="")
    parser.add_argument("package", nargs="?")
    args = parser.parse_args()
    if args.action == "apt":
        if args.name not in {
            "install",
            "remove",
            "update",
            "upgrade",
            "search",
            "show",
            "clean",
            "hold",
            "unhold",
            "installed",
            "updates",
            "repair",
            "configure",
            "plan-install",
            "plan-remove",
        }:
            parser.error("Unknown APT operation")
        args.action, args.name = args.name, args.package or ""
    elif args.package is not None:
        parser.error("Unexpected extra argument")
    c = Client(args.profile)
    if args.action in DASHBOARD_COMMANDS:
        dashboard_command(c, args.action, args.name)
        return 0
    if args.action in ("shell", "sftp"):
        return subprocess.call(c.shell(args.action == "sftp"))
    result = c.request(args.action, args.name)
    print(result.get("output", ""))
    if args.action == "services":
        print(json.dumps(result.get("services", []), indent=2))
    if result.get("error"):
        print(result["error"], file=sys.stderr)
        return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError) as error:
        sys.exit(f"Dullahan: {error}")

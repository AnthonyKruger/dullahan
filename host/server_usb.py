"""Signed server USB commands. Only usable after a normal paired storage unlock."""

import hashlib
import io
import json
import os
import re
import select
import stat
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import head_identity as head
import management
import manager_package
import ownership
import saved_wifi
import serverctl

DISABLED_DASHBOARD = b'{"Pending":true}'


ROOTFS_PIN = Path(__file__).resolve().parents[1] / "docs/releases/debian-arm64.sha256"


def rootfs_digest():
    # Only the installed Head supplies the pin. The artifact directory is untrusted.
    match = re.fullmatch(rb"([a-f0-9]{64})  debian[.]tar\n", ROOTFS_PIN.read_bytes())
    if not match:
        raise ValueError("Invalid Head Debian rootfs pin")
    return match[1].decode("ascii")


def add_bytes(archive, name, data):
    member = tarfile.TarInfo(name)
    member.mode, member.size = 0o600, len(data)
    archive.addfile(member, io.BytesIO(data))


def add_debian(archive, work):
    expected = rootfs_digest()
    fd = os.open(work / "debian.tar", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as src:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 8192 * 65536:
            raise ValueError(
                "Expected a regular Debian archive within the USB size limit"
            )
        # Hash the exact stream consumed by tar, including during concurrent writes.
        digest = hashlib.sha256()

        class Reader:
            def read(self, count):
                data = src.read(count)
                digest.update(data)
                return data

        member = tarfile.TarInfo("debian.tar")
        member.mode, member.size = 0o600, info.st_size
        archive.addfile(member, Reader())
        if digest.hexdigest() != expected:
            raise ValueError(
                "Debian archive does not match the trusted Head rootfs pin"
            )
    add_bytes(archive, "digest", expected.encode("ascii"))


def add_kit(archive, kit, action):
    # The Body reads only this fixed USTAR layout. Never recurse into a local tree.
    names = {"admin.pub", "enter", "manager"}
    if action in ("install", "adopt"):
        names.update(("host", "host.pub", "head.pub"))
    if action == "install":
        names.add("console.initial")
    if {p.name for p in kit.iterdir()} != names:
        raise ValueError("Unexpected manager kit contents")
    directory = tarfile.TarInfo("kit")
    directory.type, directory.mode = tarfile.DIRTYPE, 0o700
    archive.addfile(directory)
    for name in sorted(names):
        path = kit / name
        limit = {"manager": 12 << 20, "enter": 1 << 20}.get(name, 16384)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
                raise ValueError("Invalid manager kit member")
            data = stream.read(limit + 1)
            if len(data) != info.st_size:
                raise ValueError("Manager kit member changed size")
            add_bytes(archive, "kit/" + name, data)


def bundle(
    project,
    profile,
    address,
    temp,
    action="install",
    *,
    package=None,
    release_keyring=None,
    release_fingerprint=None,
):
    kit = temp / "kit"
    work = project / "build/server"
    if package is None:
        package = work / manager_package.FILENAME
        if not os.path.lexists(package):
            legacy = work / (manager_package.LEGACY_NAME + ".deb")
            if legacy.is_file():
                package = legacy
    if not package.is_file():
        raise ValueError(f"Manager package missing: {package}. Run server/build first.")
    version, files, package_digest = manager_package.read(
        package,
        release_keyring=release_keyring,
        release_fingerprint=release_fingerprint,
    )
    print(
        f"Body manager {version} from {package} (SHA-256 {package_digest})",
        file=sys.stderr,
    )
    path = temp / "server.tar"
    with tarfile.open(path, "w", format=tarfile.USTAR_FORMAT) as archive:
        if action == "install":
            add_debian(archive, work)
        if action == "update":
            kit.mkdir(mode=0o700)
            (kit / "admin.pub").write_bytes(management.admin_public(profile))
        elif action in ("install", "adopt"):
            serverctl.provision(profile, kit, address, owner=head.PROFILE)
        else:
            raise ValueError("Unexpected server kit type")
        if action == "install":
            (kit / "console.initial").write_bytes(DISABLED_DASHBOARD)
        for name, data in files.items():
            (kit / name).write_bytes(data)
        add_kit(archive, kit, action)
    with path.open("ab") as out:
        out.write(bytes(-out.tell() % 65536))
    size = path.stat().st_size // 65536
    if not 0 < size <= (8192 if action == "install" else 512):
        raise ValueError("The USB kit exceeds the transfer limit")
    with path.open("rb") as stream:
        return path, f"{size},{hashlib.file_digest(stream, 'sha256').hexdigest()}"


def transmit(fd, send, wait, path, arg, action="install"):
    nonce = ownership.challenge(fd, send, wait, server=True)
    send(fd, ownership.sign(nonce, "server-" + action, arg, "") + b"\r")
    if not wait(fd, rb"UPLOAD\r?\n|" + ownership.END, 30).endswith(b"UPLOAD\n"):
        raise ValueError("Server operation refused before transfer")
    deadline = time.monotonic() + 590
    os.set_blocking(fd, False)
    try:
        with path.open("rb") as src:
            while chunk := src.read(65536):
                while chunk:
                    if (
                        time.monotonic() > deadline
                        or not select.select([], [fd], [], 15)[1]
                    ):
                        raise TimeoutError("USB transfer stalled")
                    try:
                        chunk = chunk[os.write(fd, chunk) :]
                    except BlockingIOError:
                        continue
    finally:
        os.set_blocking(fd, True)
    if not wait(fd, ownership.END, 600).endswith(b"DONE\n"):
        raise ValueError(
            "Transfer not confirmed. Keep the profile and check server status."
        )


def identity_id(profile, legacy=False):
    return hashlib.sha256(
        (profile / ("head.crt" if legacy else "admin.pub")).read_bytes()
    ).hexdigest()


def body_version(status):
    versions = [line for line in status if line.startswith(b"body=")]
    if len(versions) != 1:
        raise ValueError("Expected exactly one Body version in server status")
    return versions[0]


def check_pair(profile, public, status):
    head.check(profile, True)
    if (profile / "head.pub").read_bytes().strip() != public:
        raise ValueError("Management identity mismatch")
    version = body_version(status)
    owners = [line for line in status if line.startswith(b"owner=")]
    clients = [line for line in status if line.startswith(b"client_sha256=")]
    transports = [line for line in status if line.startswith(b"transport=")]
    if transports not in ([], [b"transport=ssh"]):
        raise ValueError("Ambiguous or missing Body status")
    if version in (b"body=v0.10", b"body=v0.11"):
        # Only an original certificate profile can use the pre-binding protocol.
        if (
            owners
            or clients
            or transports
            or (profile / "admin.pub").exists()
            or not (profile / "head.crt").is_file()
        ):
            raise ValueError("Legacy Body status conflicts with server credentials")
        return
    if (
        owners != [b"owner=paired"]
        or len(clients) != 1
        or (
            clients[0]
            != b"client_sha256=" + identity_id(profile, not transports).encode()
        )
    ):
        raise ValueError("Wrong server credentials. Check server status and adoption.")


def finish_adoption(profile, status):
    if os.path.lexists(profile):
        raise ValueError("A server profile already exists. Refusing to replace it.")
    (cert,) = re.findall(
        rb"^client_sha256=([a-f0-9]{64})$", b"\n".join(status), re.MULTILINE
    )
    staged = profile.parent / ".pending" / cert.decode()
    check_pair(staged, head.public(), status)
    staged.rename(profile)
    print("Server adopted with new keys. Server remains off.")


def command(
    project,
    action,
    open_port,
    send,
    wait,
    *,
    package=None,
    release_keyring=None,
    release_fingerprint=None,
):
    ownership.private_terminal()
    public = ownership.select()
    profile = serverctl.HOME / head.PROFILE.name
    if action == "terminal":
        client = serverctl.Client(profile)
        client.request("dashboard", timeout=5)
        args = client.admin_terminal()
        os.execvp(args[0], args)
    if action in serverctl.DASHBOARD_COMMANDS:
        return serverctl.dashboard_command(serverctl.Client(profile), action)
    if action == "web-untrust":
        import web_trust

        web_trust.remove(serverctl.Client(profile))
        return
    if action not in (
        "install",
        "update",
        "adopt",
        "rollback",
        "on",
        "off",
        "status",
    ):
        raise ValueError(
            "Use dullahan server terminal|install|update|rollback|adopt|on|off|status|ip|web-enable|web-status|web-untrust|web-open|web-disable"
        )
    fd = open_port()
    try:

        def ask(name, arg="-"):
            return ownership.request(fd, send, wait, name, arg)

        if action in ("off", "status"):
            reply = ask("server-" + action)
            if action == "status":
                state, stopped, log = reply.partition(b"running=no\n")
                if stopped and log.strip():
                    reply = state + stopped + b"Last launch log\n" + log
            ownership.display(reply)
            return
        if b"BODY " + head.pin().split()[1] not in ask("identity").splitlines():
            raise ValueError("Body pin mismatch")
        status = (
            ask("server-status")
            .split(b"running=yes")[0]
            .split(b"running=no")[0]
            .splitlines()
        )
        if body_version(status) not in (
            b"body=v0.19",
            b"body=v0.21",
            b"body=v0.22",
            b"body=v0.29",
            b"body=v0.30",
        ) and action not in ("on", "rollback"):
            raise ValueError(
                "Install a systemd-capable boot image (v0.19, v0.21, v0.22, v0.29 or v0.30) before transferring the manager."
            )
        if action in ("adopt", "update", "rollback"):
            if b"installed=yes" not in status:
                raise ValueError("Requires an installed server")
            if b"enabled=no" not in status:
                raise ValueError("Stop the server with dullahan server off first")
            if action == "adopt":
                if b"owner=paired" in status:
                    finish_adoption(profile, status)
                    return
                if b"owner=previous" not in status or os.path.lexists(profile):
                    raise ValueError(
                        "Adoption requires a new Head without a server profile"
                    )
            else:
                check_pair(profile, public, status)
                if action == "rollback":
                    if b"rollback=yes" not in status:
                        raise ValueError("No previous manager for this Head")
                    ownership.display(ask("server-rollback"))
                    if b"transport=ssh" not in ask("server-status").splitlines():
                        print(
                            "Legacy manager selected. Use the corresponding earlier Head for administration."
                        )
                    return
                with tempfile.TemporaryDirectory() as tmp:
                    path, arg = bundle(
                        project,
                        profile,
                        None,
                        Path(tmp),
                        action,
                        package=package,
                        release_keyring=release_keyring,
                        release_fingerprint=release_fingerprint,
                    )
                    transmit(fd, send, wait, path, arg, "update")
                print("Manager updated. Server remains off.")
                return
        network = ask("network")
        local = saved_wifi.route_to_body(network)
        (ip,) = re.findall(rb"^ip_address=([0-9.]+)$", network, re.MULTILINE)
        address = saved_wifi.ipv4(ip.decode())
        if action == "on":
            check_pair(profile, public, status)
            ask("server-on", local)
            client = serverctl.Client(profile)
            client.endpoint["source"] = local
            client.endpoint["address"] = address
            client.address = address
            management.publish(
                profile, "endpoint.json", json.dumps(client.endpoint).encode()
            )
            print(
                f"Startup requested on {address}. Check server web-status for dashboard access."
            )
            return
        if action == "adopt":
            print("Replace the previous Head's service keys over trusted USB.")
            print(
                "Existing packages, services and files will remain. Only adopt a trusted installation."
            )
            if input("Adopt this server? [y/N] ").lower() != "y":
                raise ValueError("Cancelled")
            # Persist the client key before sending anything. A lost final
            # acknowledgement can be reconciled by running adopt again.
            pending = profile.parent / ".pending"
            pending.mkdir(mode=0o700, parents=True, exist_ok=True)
            head.check(pending, True)
            with tempfile.TemporaryDirectory(dir=pending) as tmp:
                staged = Path(tmp) / "profile"
                path, arg = bundle(
                    project,
                    staged,
                    address,
                    Path(tmp),
                    action,
                    package=package,
                    release_keyring=release_keyring,
                    release_fingerprint=release_fingerprint,
                )
                staged.rename(pending / identity_id(staged))
                transmit(fd, send, wait, path, arg, action)
            finish_adoption(profile, ask("server-status").splitlines())
            return
        if b"installed=no" not in status:
            raise ValueError("A server is already installed")
        print(
            "The Head will verify debian.tar against its pinned Debian build.\n"
            "The trusted USB cable will carry private service keys."
        )
        if input("Install Debian on this unlocked Body? [y/N] ").lower() != "y":
            raise ValueError("Cancelled")
        with tempfile.TemporaryDirectory() as tmp:
            path, arg = bundle(
                project,
                profile,
                address,
                Path(tmp),
                package=package,
                release_keyring=release_keyring,
                release_fingerprint=release_fingerprint,
            )
            transmit(fd, send, wait, path, arg)
        print("Server installed with networking off. Profile", profile)
        print(
            "After server on, use dullahan server web-enable to share the read-only dashboard on the LAN."
        )
    finally:
        os.close(fd)

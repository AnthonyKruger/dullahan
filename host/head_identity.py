"""Single pinned Body profile for v0.5, separate from the disposable USB lab."""
import ipaddress
import os
from pathlib import Path
import re
import stat
import subprocess as sp
import tempfile

PROFILE = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "dullahan" / "v0.5"
ALIAS = "dullahan-body"


def check(path, directory=False):
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (not kind(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
            or (not directory and info.st_nlink != 1)):
        raise ValueError("Unsafe Head profile permissions or file type")


def save(name, data):
    with tempfile.NamedTemporaryFile(dir=PROFILE, delete=False) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, PROFILE / name)


PUBLIC_KEY = re.compile(rb"ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43}")


def fingerprint(key):
    if not PUBLIC_KEY.fullmatch(key):
        raise ValueError("Expected one Ed25519 public key")
    result = sp.run(["ssh-keygen", "-lf", "-", "-E", "sha256"], input=key + b"\n",
                    capture_output=True, check=True)
    return result.stdout.split()[1].decode("ascii")


def public():
    check(PROFILE, True)
    check(PROFILE / 'client')
    check(PROFILE / 'client.pub')
    key = (PROFILE / 'client.pub').read_bytes().strip()
    fingerprint(key)
    return key


def read_pin(profile):
    check(profile / "known_hosts")
    record = (profile / "known_hosts").read_bytes()
    prefix = ALIAS.encode() + b" "
    key = record[len(prefix):-1]
    if not record.startswith(prefix) or not record.endswith(b"\n") or not PUBLIC_KEY.fullmatch(key):
        raise ValueError("Invalid Body record")
    return key


def pin():
    key = read_pin(PROFILE)
    fingerprint(key)
    return key


def prepare():
    PROFILE.mkdir(mode=0o700, parents=True, exist_ok=True)
    check(PROFILE, True)
    client = PROFILE / 'client'
    if not os.path.lexists(client):
        if any(PROFILE.iterdir()):
            raise ValueError("Incomplete profile. No replacement key generated.")
        print("Choose a passphrase for the Head private key. Keep it separate from storage unlock.")
        sp.run(["ssh-keygen", "-q", "-t", "ed25519", "-C", "", "-f", client], check=True)
        (PROFILE / 'client.pub').chmod(0o600)
    key = public()
    if os.path.lexists(PROFILE / 'known_hosts'):
        pin()
    elif os.path.lexists(PROFILE / 'address'):
        raise ValueError("Stored endpoint has lost its Body pin. Enrollment refused.")
    # Prove that the local private key matches the enrollment request.
    derived = sp.check_output(["ssh-keygen", "-y", "-f", client]).strip()
    if derived != key:
        raise ValueError("Head private and public keys disagree")
    return key


def display():
    print("Local v0.5 records only. Body connection unchecked. Boot integrity unknown.")
    print("Head client key  ", fingerprint(public()))
    print("Body pinned key  ", fingerprint(pin()))
    print("Software SSH identity. Storage unlock is separate.")


def exchange(label, key, command, create, confirm=input):
    if not re.fullmatch('[a-z0-9_-]{1,32}', label):
        raise ValueError("Invalid Head name")
    known = os.path.lexists(PROFILE / 'known_hosts')
    previous = pin() if known else None
    if known and create:
        raise ValueError("Existing Body pin. Refusing to create a new identity.")
    reply = command("create" if create else "list")
    keys = re.findall(rb"^BODY (\S+)$", reply, re.M)
    if len(keys) != 1 or b'REFUSED' in reply:
        raise ValueError("Body identity unavailable. Use --create only on a new installation.")
    body = b'ssh-ed25519 ' + keys[0]
    if previous is not None and body != previous:
        raise ValueError("Body key changed. Enrollment refused. Check the device.")
    if body == key:
        raise ValueError("Head and Body must have different keys")
    print("Body", fingerprint(body))
    print("Head", fingerprint(key))
    if confirm("Trust this USB Body and authorize this Head? [y/N] ").lower() != "y":
        return False
    reply = command("add " + label + " " + key.split()[1].decode())
    if (re.findall(rb"^BODY (\S+)$", reply, re.M) != keys or b'REFUSED' in reply
            or b'ENROLLED ' + label.encode() not in reply.splitlines()):
        raise ValueError("Enrollment unconfirmed. Inspect the Body list before retrying.")
    if not known:
        save("known_hosts", ALIAS.encode() + b" " + body + b"\n")
    print("Head enrolled. Use the local heads menu to select the active Head.")
    return True


def connect(ip=None, status=False, source=None):
    public()
    pin()
    if ip is None:
        if not (PROFILE / 'address').exists():
            raise ValueError("Start SSH from the heads menu, then run dullahan connect BODY_IP")
        check(PROFILE / 'address')
        ip = (PROFILE / 'address').read_text()
    args = operator_args(PROFILE, ip, source)
    result = sp.call(args + (["/bin/status"] if status else []))
    if result:
        return result
    save("address", str(ipaddress.IPv4Address(ip)).encode())
    return 0


def paired_agent():
    """Only the enrolled operator/steward identity may use an opted-in agent."""
    if os.environ.get("DULLAHAN_USE_SSH_AGENT") == "1" and os.environ.get("SSH_AUTH_SOCK"):
        return "IdentityAgent=SSH_AUTH_SOCK"
    return "IdentityAgent=none"


def operator_args(profile, ip, source=None):
    """Build the pinned SSH command without changing the active CLI profile."""
    address = ipaddress.IPv4Address(ip)
    if not any(address in ipaddress.ip_network(net) for net in
               ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')):
        raise ValueError("Use the Body's private Wi-Fi IPv4 address")
    args = ["ssh", "-F", "/dev/null", "-p", "2222", "-i", str(profile / 'client')]
    for setting in ("HostKeyAlias=" + ALIAS, "StrictHostKeyChecking=yes", "UpdateHostKeys=no",
                    "GlobalKnownHostsFile=/dev/null", "UserKnownHostsFile=" + str(profile / 'known_hosts'),
                    "HostKeyAlgorithms=ssh-ed25519", "IdentitiesOnly=yes", paired_agent(),
                    "PreferredAuthentications=publickey", "PasswordAuthentication=no",
                    "KbdInteractiveAuthentication=no", "ClearAllForwardings=yes", "ForwardAgent=no",
                    "ForwardX11=no", "ConnectTimeout=5", "ServerAliveInterval=15", "ServerAliveCountMax=2"):
        args.extend(["-o", setting])
    if source:
        # Leave from the address discovery just had authorized.
        args.extend(["-b", str(ipaddress.IPv4Address(source))])
    args.append("operator@" + str(address))
    return args

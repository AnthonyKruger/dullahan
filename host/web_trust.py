"""Optional local cleanup of v0.15 browser trust. Never installs certificates."""

import hashlib
import os
import re
import ssl
import subprocess
from pathlib import Path

import head_identity


def system_store():
    for directory, command in (
        ("/etc/ca-certificates/trust-source/anchors", "/usr/bin/update-ca-trust"),
        ("/etc/pki/ca-trust/source/anchors", "/usr/bin/update-ca-trust"),
        ("/usr/local/share/ca-certificates", "/usr/sbin/update-ca-certificates"),
    ):
        if Path(directory).is_dir() and Path(command).is_file():
            return Path(directory), command
    raise ValueError("Unsupported Head CA store. Remove the old console CA manually.")


def public_ca(ca):
    # Never pass a mutable user-supplied path or a bundle to a privileged tool.
    head_identity.check(ca)
    pem = ca.read_bytes()
    der = ssl.PEM_cert_to_DER_cert(pem.decode("ascii"))
    digest = hashlib.sha256(der).hexdigest()
    if (
        ca.name != f"console-{digest[:16]}.crt"
        or ssl.DER_cert_to_PEM_cert(der).encode("ascii") != pem
    ):
        raise ValueError("Invalid Head console CA or fingerprint")
    return pem, der, "dullahan-" + digest


def trusted(der):
    return der in ssl.create_default_context().get_ca_certs(binary_form=True)


def remove_system(pem, der, label):
    directory, refresh = system_store()
    dest = directory / (label + ".crt")
    exists = os.path.lexists(dest)
    if exists and (dest.is_symlink() or not dest.is_file() or dest.read_bytes() != pem):
        raise ValueError("Refusing to change a different system trust anchor")
    if not exists and not trusted(der):
        return
    print(
        "Updating the Head system CA store. Use your local PC password if sudo asks.",
        flush=True,
    )
    if exists:
        subprocess.run(["sudo", "/usr/bin/unlink", dest], check=True)
    subprocess.run(["sudo", refresh], check=True)
    if trusted(der):
        raise ValueError(
            "The system still trusts this issuer. Check other trust anchors."
        )


def nss_paths():
    home = Path.home()
    legacy = home / ".pki/nssdb"
    modern = home / ".local/share/pki/nssdb"
    return [p for p in (legacy, modern) if (p / "cert9.db").is_file()]


def remove_nss(db, label, der):
    if not (db / "cert9.db").is_file():
        return
    args = ["-d", "sql:" + str(db)]
    result = subprocess.run(
        ["certutil", "-L", *args, "-n", label, "-r"], check=False, capture_output=True
    )
    if result.returncode:
        if (
            b"SEC_ERROR_UNKNOWN_CERT" in result.stderr
            or b"Could not find cert" in result.stderr
        ):
            return
        raise ValueError(f"Cannot check legacy trust in {db}")
    if result.stdout != der:
        raise ValueError("Different NSS certificate under the Dullahan nickname")
    subprocess.run(["certutil", "-D", *args, "-n", label], check=True)


def remove(client):
    filename = client.endpoint.get("console_ca", "")
    if not re.fullmatch("console-[0-9a-f]{16}[.]crt", filename):
        return
    ca = client.profile / filename
    pem, der, label = public_ca(ca)
    try:
        remove_system(pem, der, label)
    finally:
        for db in nss_paths():
            remove_nss(db, label, der)
        remove_nss(client.profile / ("firefox-" + ca.stem), ca.stem, der)
    print("Legacy dashboard trust removed. Restart open browsers.")

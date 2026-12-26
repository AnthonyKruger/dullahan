# Security boundaries

Keep the Body on a trusted LAN. The optional HTTP dashboard is readable
by other machines on the subnet and reveals service names, resource use
and uptime. Do not forward it to the internet or enter credentials there.

The paired administrator has root access in Debian. Protect the Head and
its pairing records. Stop on an unexpected SSH identity change. The
vendor kernel is shared with workloads. The development boot chain and
legacy USB setup shell require trusted physical access.

A manager update requires an independently trusted release certificate,
a signature from the pinned manager signing subkey and the paired
administrator. The Head checks health before sending confirmation and
reports unexpected early activation. A privileged trial has access to
the selection state. Rollback helps recover from crashes and cannot
contain a malicious manager. Install only trusted builds.

USB recovery requires a replacement Head key and the saved recovery
code. A replacement key alone does not prove ownership. Anyone with
physical access can still submit well-formed wrong codes and cause a
temporary recovery delay of up to 24 hours. This delay does not prevent
paired boot. Keep the cable and device under your control.

## Known issue under investigation

### LUKS and automatic USB unlock

The Body stores its preboot identity in the readable LUKS header.
The paired Head holds the volume unlock credential separately. Someone
with physical access could copy the identity or change the boot software.
An impersonating device could then receive the credential if the Head
authorizes unlock. The pinned connection alone cannot prove the integrity
of the running boot image.

We are investigating how to verify boot integrity while preserving
owner recovery. This issue remains open in v0.30. For now, keep the
device and cable under your control. To disable the optional watcher,
run `systemctl --user disable --now dullahan-auto.service`. If tampering
is possible, withhold both manual and automatic unlock and do not enter
a recovery code until you have restored a trusted boot environment.

## Reporting

Email [support@dullahanlinux.com](mailto:support@dullahanlinux.com)
with the subject **Dullahan security report**. Alternatively, use
**Security → Report a vulnerability** on GitHub when available.

Include the affected revision, device model, impact and minimal steps
to reproduce. Never send passwords, keys, backups, device identifiers
or unredacted logs. Keep sensitive details out of public issues.
For sensitive attachments, arrange a secure transfer first.

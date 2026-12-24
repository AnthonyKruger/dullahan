# Security boundaries

Keep the Body on a trusted LAN. The optional HTTP dashboard is readable
by other machines on the subnet and reveals service names, resource use
and uptime. Do not forward it to the internet or enter credentials there.

The paired administrator has root access in Debian. Protect the Head and
its pairing records. Stop on an unexpected SSH identity change. The
vendor kernel is shared with workloads. The development boot chain and
legacy USB setup shell require trusted physical access.

A manager update requires an independently trusted release certificate,
an exact package signature and the paired administrator. The running
manager must pass a health check before confirmation. Do not bypass
verification to install an unofficial build.

## Reporting

Email [support@dullahanlinux.com](mailto:support@dullahanlinux.com)
with the subject **Dullahan security report**. Alternatively, use
**Security → Report a vulnerability** on GitHub when available.

Include the affected revision, device model, impact and minimal steps
to reproduce. Never send passwords, keys, backups, device identifiers
or unredacted logs. Keep sensitive details out of public issues.
For sensitive attachments, arrange a secure transfer first.

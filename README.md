# DULLΛHΛN Linux

DULLΛHΛN turns a retired phone into a battery-backed Debian server. The
**Head** is a Linux desktop console. The **Body** runs on the phone.
The [supported phones list](docs/supported-phones.md) covers the tested
Ulefone Armor 8 Pro RH3 variant and its limits.

## Try the desktop demo

On Linux with Python 3 and PySide6 installed, run this from the checkout.

```sh
python3 host/console.py --demo
```

The demo uses simulated data. It needs no handset or signing material.

## Install the Head on Linux

[Download v0.28-1 and verify its signature](https://docs.dullahanlinux.com/).
We tested the x86-64 packages on Arch Linux, Debian 13 and Fedora 45.
Your distribution supplies Python, Qt and PySide6. Installation adds a
signed package repository. Arch grants system-wide trust to the signing
key. Verify the certificate against [the pinned SHA-256](packaging/check-keyring)
before installing. If a signature fails, stop and check your downloads.

Run `dullahan-console --demo` to explore the console without a phone.
The ARM64 update is for an existing paired Body. This release does not
include a phone installer, firmware or a recovery image. Do not flash
the manager package to a phone.

## Review the source

- [Build and test](docs/build.md) covers the ARM64 manager and Linux packages.
- [Stock backups](docs/stock-backups.md) explains per-Body verification.
- [Security boundaries](SECURITY.md) describes pairing, networking and update trust.
- [Head](host/) contains the console, pairing and maintenance tools.
- [Body](server/) contains the manager, dashboard and service launcher.

See the [build instructions](docs/build.md) to build from source.
Use the source tag that matches your package version.

## License

Copyright 2026 DULLΛHΛN contributors. DULLΛHΛN's original source is licensed
under the [GNU General Public License, version 3 only](LICENSE)
(`GPL-3.0-only`). It comes without warranty. The bundled Zen Kaku Gothic
New fonts retain their [SIL Open Font License](server/web/OFL.txt).
Third-party dependencies and vendor firmware retain their own terms.

## Feedback

Use GitHub issues for reproducible bugs and device requests. This project
is maintainer-led and does not accept pull requests. For a vulnerability,
follow the [private reporting instructions](SECURITY.md#reporting).

# Dullahan Linux

Dullahan turns a retired phone into a battery-backed Debian server. The
**Head** is a Linux desktop console. The **Body** runs on the phone.
The [supported phones list](docs/supported-phones.md) covers the tested
Ulefone Armor 8 Pro RH3 variant and its limits.

## Try the desktop demo

On Linux with Python 3 and PySide6 installed, run this from the checkout.

```sh
python3 host/console.py --demo
```

The demo uses simulated data. It needs no handset or signing material.

## Review the source

- [Build and test](docs/build.md) covers the ARM64 manager and Linux packages.
- [Stock backups](docs/stock-backups.md) explains per-Body verification.
- [Security boundaries](SECURITY.md) describes pairing, networking and update trust.
- [Head](host/) contains the console, pairing and maintenance tools.
- [Body](server/) contains the manager, dashboard and service launcher.

This is a development snapshot, not an installer release. Do not flash
hardware or enable package repositories from this checkout. Firmware,
device backups and signing material are excluded. Binary distribution is pending a separate review.

## License

Copyright 2026 Dullahan contributors. Dullahan's original source is licensed
under the [GNU General Public License, version 3 only](LICENSE)
(`GPL-3.0-only`). It comes without warranty. The bundled Zen Kaku Gothic
New fonts retain their [SIL Open Font License](server/web/OFL.txt).
Third-party dependencies and vendor firmware retain their own terms.

## Feedback

Use GitHub issues for reproducible bugs and device requests. This project
is maintainer-led and does not accept pull requests. For a vulnerability,
follow the [private reporting instructions](SECURITY.md#reporting).

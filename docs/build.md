# Build and test

Use a Linux development machine with Python 3.11+, Go matching server/go.mod,
GNU binutils, OpenSSH, GnuPG and PySide6. Run from the repository root.

```sh
PYTHONPATH=.:host:tests python3 -B -m unittest discover -s tests
(cd server && go test -race ./...)
server/build 0.28-1 build/body
sha256sum build/body/dullahan-body.deb
```

USB wizard tests use local installer fixtures under output for v0.4.2,
v0.5 and v0.6. The SSH cooldown test needs the ARM64 authorization helper
and QEMU. Tests report skips when those fixtures are absent.

## Packaging the Head

Build on x86-64 Arch Linux with makepkg as an unprivileged user. The
runtime inputs are pinned in packaging/linux/artifacts. The Head embeds
a public verification certificate. An operator must supply the reviewed
binary public certificate at packaging/repositories/release.gpg locally.
Never provide secret keys. The certificate is intentionally untracked.
The package scripts reject a missing or mismatched digest.

```sh
packaging/check-keyring
packaging/linux/build-head build/packages 1
```

This produces local Arch, Debian and Fedora package candidates. Installation
can change system package trust. Use isolated test guests only. No production
signing or upload is part of these steps.

The historical RH3 boot recipes require separately obtained device inputs
and earlier images. Reference checksums are included for integrity checks.
They do not authorize redistribution or prove hardware compatibility.

## Historical development records

The versioned JSON files describe earlier development images and their
integrity checks. They are not downloadable releases. The historical
`host/server-lab` launcher depends on a separate VM harness and a local
Debian root filesystem. Neither is included in this source preview.
Use the tests above for a standalone checkout.

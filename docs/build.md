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

Build on x86-64 Arch Linux with makepkg, fakeroot, bsdtar and curl as an
unprivileged user. The nFPM build tool is pinned in packaging/linux/artifacts.
The Head embeds
a public verification certificate. An operator must supply the reviewed
binary public certificate at packaging/repositories/release.gpg locally.
For v0.28-1, download the [public certificate](https://packages.dullahanlinux.com/releases/v0.28-1/dullahan-release.gpg)
and save it under that filename. Run `packaging/check-keyring` before building.
Never provide secret keys. The certificate is intentionally untracked.
The package scripts reject a missing or mismatched digest.

```sh
packaging/check-keyring
packaging/linux/build-head build/packages 1
```

This produces local Arch, Debian and Fedora package candidates. Installation
can change system package trust. Use isolated test guests only. No production
signing or upload is part of these steps.

Build release candidates in a clean, disposable environment. The Arch
builder checks the package identity and temporary build paths. A local
makepkg build still lists the host's installed packages in .BUILDINFO.
Do not distribute local builds. Check the final metadata before signing.

## Runtime and license inventory

The Head uses system Python 3.11+ and Qt for Python 6.8+ from the
distribution. The package manager resolves those dependencies. No Python
interpreter, wheel, Qt library or nFPM executable ships inside the Head.
The three package recipes install the project license under
`/usr/share/licenses/dullahan-head/LICENSE`. Test on a fresh guest with
the target repositories enabled. Dependency availability varies by release.

The ARM64 manager embeds [license notices](../server/web/licenses.txt)
for the project, Go and linked modules, and the Zen Kaku Gothic New fonts.
Open **Licenses** on the Body dashboard to read them. The build compares
the embedded text with the actual toolchain and module licenses. Review
changes to linked dependencies, toolchain and font notices before updating
the file. From `server/`, run `python3 notices.py > web/licenses.new`,
review the diff against `web/licenses.txt`, then replace the file after
review. Publish the matching source and build instructions alongside
each binary release. The Head's public certificate must also be available
as a verified build input for that release.

The historical RH3 boot recipes require separately obtained device inputs
and earlier images. Reference checksums are included for integrity checks.
They do not authorize redistribution or prove hardware compatibility.

## Historical development records

The versioned JSON files describe earlier development images and their
integrity checks. They are not downloadable releases. The historical
`host/server-lab` launcher depends on a separate VM harness and a local
Debian root filesystem. Neither is included in this release.
Use the tests above for a standalone checkout.

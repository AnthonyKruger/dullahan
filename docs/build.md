# Build and test

Use a Linux development machine with Python 3.11+, Go matching server/go.mod,
GNU binutils, OpenSSH, GnuPG and PySide6. Run from the repository root.

```sh
PYTHONPATH=.:host:tests python3 -B -m unittest discover -s tests
(cd server && go test -race ./...)
server/build 0.30-1 build/body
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
Use the existing v0.28-1 [public certificate](https://packages.dullahanlinux.com/releases/v0.28-1/dullahan-release.gpg)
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

## USB server installation

A fresh install requires the exact Debian ARM64 archive identified by
`docs/releases/debian-arm64.sha256`. The Head hashes the bytes as it
packs them. A checksum beside the archive cannot override the installed
pin. A fresh bootstrap may produce different bytes. Verify provenance
independently before reviewing a pin change and rebuild both the Head
and the boot image together.

The v0.29 development boot image also checks the pin before unpacking
Debian. It accepts only the updated Head's fixed USB bundle layout for
install, update and adoption. Upgrade the Head first. Older boot images
lack these Body checks. Manager updates alone cannot add them.

To build this candidate, supply the v0.22 boot image under
`output/v0.22/`, the Android boot image tools used by `build_image.py`
and Zig with the ARM64 Linux musl target. Run `python3 build_v029.py`.
The USB decoder tests also require a native C compiler (`cc`).

For passphrase-protected operator or steward keys, load the key into a
local SSH agent and set `DULLAHAN_USE_SSH_AGENT=1` when running the Head.
Administration uses its separate key.

## Checking changes

After installing the prerequisites and populating the Go module cache,
run `tests/check-source`. This runs Python discovery, two offscreen Qt
checks, Go race tests and vet. It needs a native C compiler, ssh-agent
and ssh-add. It disables Go downloads and uses disposable SSH identities.
Review any skips against the available ARM64 and installer fixtures.

For a manager signing key rotation, review the public certificate digest
in `packaging/check-keyring` and the primary and exact signing subkey in
`host/manager_package.py` together. Run the keyring check and test the new
Head with a signed manager before switching signing keys. Supply the new
Head first. Existing Heads will reject signatures by the new subkey.

## USB retry accounting

Build the v0.30 development candidate with `python3 build_v030.py` using
the pinned v0.29 image under `output/v0.29/`. Both builders check the
Android 14 r1 boot tools under `tools/aosp/` against the three hashes in
`build_image.py`. The v0.29 reference build used Zig 0.13.0.

On boot B, a malformed request, failed signature or incomplete payload
does not consume a credential attempt. An early retry reports the time
remaining. Wait with the Body powered on. Ordinary and recovery attempts
are independent. A valid status request works during a cooldown. The
candidate preserves the v0.6 recovery A image and its older retry policy.

Background discovery cannot prompt for a passphrase. For a protected
key, load the paired key and make the opt-in and SSH_AUTH_SOCK available
in the process running the Head. Do not put a passphrase in a service file.

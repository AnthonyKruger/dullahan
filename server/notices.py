"""Generate the notices embedded in the Linux/ARM64 manager. Run in server/."""

import os
import subprocess
from pathlib import Path


def go(*args):
    return subprocess.check_output(
        ["go", *args], text=True,
        env={**os.environ, "GOOS": "linux", "GOARCH": "arm64", "CGO_ENABLED": "0"},
    ).strip()


def notices():
    root = Path(go("env", "GOROOT"))
    if go("env", "GOEXPERIMENT"):
        raise ValueError("Review experimental Go components before packaging")
    modules = {}
    vendors = set()
    for line in go("list", "-deps", "-f",
                   "{{if .Module}}{{if not .Module.Main}}{{.Module.Path}} {{.Module.Version}} {{.Module.Dir}}{{end}}{{else}}{{.ImportPath}}{{end}}",
                   ".").splitlines():
        if line.startswith("vendor/"):
            vendors.add("/".join(line.split("/")[1:4]))
        elif " " in line:
            name, version, directory = line.split(" ", 2)
            modules[name] = version, Path(directory)
    if modules.keys() != {"github.com/creack/pty", "golang.org/x/crypto", "golang.org/x/net"}:
        raise ValueError("Review new Go module set before packaging")
    license_text = (root / "LICENSE").read_text()
    parts = ["Dullahan Body manager • GPL-3.0-only", "Copyright 2026 Dullahan contributors",
             "Source and build instructions in the matching Dullahan source release.",
             Path("../LICENSE").read_text(), go("env", "GOVERSION")]
    for name in sorted(vendors):
        if name not in {"golang.org/x/crypto", "golang.org/x/net", "golang.org/x/text"}:
            raise ValueError("Review new toolchain dependency")
        if (root / "src/vendor" / name / "LICENSE").read_text() != license_text:
            raise ValueError("Review toolchain licenses")
        parts.append(name + " (Go toolchain)")
    for name, (version, directory) in sorted(modules.items()):
        if name.startswith("golang.org/"):
            if (directory / "LICENSE").read_text() != license_text:
                raise ValueError("Review Go module licenses")
            parts.append(name + " " + version)
    parts.extend([license_text, (root / "PATENTS").read_text()])
    version, directory = modules["github.com/creack/pty"]
    parts.extend(["github.com/creack/pty " + version, (directory / "LICENSE").read_text(),
                  "Zen Kaku Gothic New", Path("web/OFL.txt").read_text()])
    return "\n\n".join(s.strip() for s in parts) + "\n"


if __name__ == "__main__":
    print(notices(), end="")

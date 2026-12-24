"""Read pinned archives locally without installing packages or executing wheel code."""

import argparse
import hashlib
import json
import tarfile
import zipfile
from email.parser import BytesParser
from pathlib import Path


def inventory(cache):
    for line in Path(__file__).with_name("artifacts").read_text().splitlines():
        checksum, source = line.split()
        path = cache / source.rsplit("/", 1)[-1]
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != checksum:
                raise ValueError(f"Digest mismatch for {path.name}")
        info = {"source": source, "sha256": checksum, "component": path.name}
        if path.suffix == ".whl":
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
                (metadata,) = [n for n in names if n.endswith(".dist-info/METADATA")]
                msg = BytesParser().parsebytes(archive.read(metadata))
                info.update(
                    component=msg["Name"],
                    version=msg["Version"],
                    expression=msg["License-Expression"],
                    role="runtime",
                    libraries=sorted(n for n in names if ".so" in Path(n).suffixes),
                )
        else:
            with tarfile.open(path) as archive:
                names = archive.getnames()
            info.update(
                role="build tool" if path.name.startswith("nfpm_") else "runtime"
            )
        info["notice_candidates"] = sorted(
            n
            for n in names
            if Path(n)
            .name.lower()
            .startswith(("license", "copying", "copyright", "notice"))
        )
        yield info


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    print(json.dumps(list(inventory(parser.parse_args().cache)), indent=2))

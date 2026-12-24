"""Run the read-only gauge fixtures on the exact, known RH3 boot DTB."""

import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
table = Path(sys.argv[1]).read_bytes()
stock = json.loads((ROOT / "docs/releases/v0.3.json").read_text())
if hashlib.sha256(table).hexdigest() != stock["stock_dtb_table_sha256"]:
    raise ValueError("Expected the verified V3.05 RH3 stock DTB table")

# Only this pinned table is supported. Its single flattened device tree
# begins after the Android DT table header and one entry.
tree = table[64:]
pos, strings = struct.unpack_from(">II", tree, 8)
fields = {}
while pos < len(tree):
    token, = struct.unpack_from(">I", tree, pos)
    pos += 4
    if token == 1:  # FDT_BEGIN_NODE
        pos = (tree.index(b"\0", pos) + 4) & ~3
    elif token == 3:  # FDT_PROP
        length, offset = struct.unpack_from(">II", tree, pos)
        pos += 8
        start = strings + offset
        name = tree[start:tree.index(b"\0", start)].decode("ascii")
        if re.fullmatch(r"TEMPERATURE_T[0-4]|battery0_profile_t[0-4](_num)?", name):
            if name in fields:
                raise ValueError("Duplicate gauge field")
            fields[name] = tree[pos:pos+length]
        pos = (pos + length + 3) & ~3
    elif token == 9:  # FDT_END
        break
    elif token not in (2, 4):
        raise ValueError("Unexpected DTB token")

if len(fields) != 15:
    raise ValueError("Incomplete RH3 profiles")
with tempfile.TemporaryDirectory() as folder:
    for name, data in fields.items():
        (Path(folder) / name).write_bytes(data)
    subprocess.run([sys.executable, ROOT / "hwd/gauge-test.py", folder], check=True)
    for index in range(5):
        data = fields[f"battery0_profile_t{index}"]
        last, = struct.unpack_from(">I", data, len(data)-12)
        print(f"T{index} discharge endpoint {last/10:g} mAh")

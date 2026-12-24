"""Pack only verified Bookworm userspace tools for a private RAM test."""
from pathlib import Path
import tarfile
import subprocess
import re
import hashlib

root = Path(__file__).resolve().parents[1]
work = root/'build/storage'
pack = work/'packages'
files = {'etc/mke2fs.conf':pack/'e2fsprogs/etc/mke2fs.conf'}
queue = [pack/f'{p}/sbin/{b}' for p,b in [('cryptsetup-bin','cryptsetup'),('e2fsprogs','mke2fs'),('e2fsprogs','e2fsck')]]
libs = {f.name:f for f in pack.glob('*/**/aarch64-linux-gnu/*.so.*') if f.is_file()}
queue.append(libs['libgcc_s.so.1'])
queue.append(libs['ld-linux-aarch64.so.1'])
while queue:
    f=queue.pop()
    dest=('bin/' if f.parent.name=='sbin' else 'lib/')+f.name
    if dest in files:
        continue
    if not f.resolve().is_relative_to(pack):
        raise ValueError(f)
    files[dest]=f
    deps=subprocess.check_output(['readelf','-d',f],text=True)
    queue.extend(libs[n] for n in re.findall(r'Shared library: \[(.*?)\]',deps))
out=work/'ram-tools.tgz'
with tarfile.open(out,'w:gz',dereference=True,format=tarfile.USTAR_FORMAT) as tar:
    for name,f in sorted(files.items()):
        tar.add(f,arcname=name)
print(len(files),out.stat().st_size,hashlib.sha256(out.read_bytes()).hexdigest())

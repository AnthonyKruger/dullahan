"""Fetch pinned Debian ARM64 utilities for the offline migration lab."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import lzma
from pathlib import Path
import subprocess

root = Path(__file__).resolve().parents[1]
index = (root / 'tools/debian/Packages.xz').read_bytes()
if hashlib.sha256(index).hexdigest() != '2ddb1737692e8c45c53e8d57c0ce4cd21c78c5703b830c3226b1423566a06c00':
    raise SystemExit('Expected pinned Bookworm ARM64 index')
names = set('libgcc-s1 cryptsetup-bin libcryptsetup12 libargon2-1 libssl3 libjson-c5 libdevmapper1.02.1 libudev1 libselinux1 libpcre2-8-0 libpopt0 libblkid1 libuuid1 libc6 e2fsprogs libext2fs2 libcom-err2 libss2 libmount1'.split())
packages = {}
for block in lzma.decompress(index).decode().split('\n\n'):
    if block.partition('\n')[0][9:] in names:
        data = dict(line.split(': ', 1) for line in block.splitlines() if not line.startswith(' ') and ': ' in line)
        packages[data['Package']] = data
if names != packages.keys():
    raise SystemExit(str(names - packages.keys()))
work = root / 'build/storage/packages'
work.mkdir(parents=True, exist_ok=True)

def fetch(item):
    name, data = item
    path = work / (name + '.deb')
    if not path.is_file():
        subprocess.run(['curl','-fsSL','--max-time','60','--retry','2','-o',path,'https://deb.debian.org/debian/'+data['Filename']],check=True)
    if hashlib.sha256(path.read_bytes()).hexdigest() != data['SHA256']:
        raise ValueError(name)
    target = work / name
    target.mkdir(exist_ok=True)
    archive = subprocess.check_output(['bsdtar','-tf',path]).decode().splitlines()
    member, = [x for x in archive if x.startswith('data.tar.')]
    payload = subprocess.check_output(['bsdtar','-xOf',path,member])
    subprocess.run(['bsdtar','-xf','-', '-C', target],input=payload,check=True)
    print('verified',name,flush=True)

with ThreadPoolExecutor(6) as pool:
    list(pool.map(fetch, packages.items()))

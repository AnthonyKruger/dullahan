"""Offline RH3 dependency check. No serial connection or hardware passthrough."""
import hashlib
from pathlib import Path
import re
import resource
import subprocess as sp
import tempfile

repo = Path(__file__).resolve().parents[1]
runtime = repo / 'build/km-check/root'
qemu = repo / 'tools/host/usr/bin/qemu-aarch64-static'


def extract(path, digest):
    data = sp.check_output(['debugfs', '-R', 'cat ' + path, repo / 'build/storage/vendor.img'])
    if hashlib.sha256(data).hexdigest() != digest:
        raise RuntimeError('Unexpected V3.05 input ' + path)
    return data


def limits():
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1024*1024, 1024*1024))


def trace(binary, args, placeholder=False):
    cmd = ['timeout', '-k', '1', '1', 'bwrap', '--unshare-all', '--die-with-parent',
           '--ro-bind', runtime/'system', '/system', '--ro-bind', runtime/'apex', '/apex',
           '--dev', '/dev', '--proc', '/proc', '--ro-bind', qemu, '/qemu',
           '--ro-bind', binary, '/daemon', '--clearenv']
    if placeholder:
        cmd.extend(['--file', '0', '/dev/tz_vfs'])
    cmd.extend(['/qemu', '-strace', '-E',
                'LD_LIBRARY_PATH=/system/lib64:/apex/com.android.runtime/lib64/bionic',
                '/daemon', *args])
    with tempfile.TemporaryFile() as log:
        sp.run(cmd, stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=log,
               timeout=4, preexec_fn=limits)
        log.seek(0)
        return log.read()


def main():
    daemon = extract('/bin/teei_daemon',
                     'fcb97f78ad8e4ce16dee745bbdab56de8d7f81f681b09fc336bc07ddf38cb21e')
    rc = extract('/etc/init/microtrust.rc',
                 'c17d21b65ed591e96f545c53e08cb1a4b4cd08d2e5823be9aaf44862b5e5dd18')
    pairs = re.findall(r'^ +(-[rt]) ([0-9a-f]{32})', rc.decode(), re.M)
    args = [item for pair in pairs for item in pair]
    if len(pairs) != 21:
        raise RuntimeError('Unexpected service arguments')
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / 'daemon'
        binary.write_bytes(daemon)
        binary.chmod(0o500)
        if b'[-h|-r|-t <UUID>]' not in trace(binary, ['-h']):
            raise RuntimeError('Check bwrap, QEMU and Android runtime dependencies')
        print('Stock help lists only help and UUID options')
        missing = trace(binary, args)
        if missing.count(b'"/dev/tz_vfs",O_RDWR') < 2 or b'"/dev/teei_config"' in missing:
            raise RuntimeError('Unexpected missing VFS trace')
        print('Without tz_vfs the daemon retries the read/write open')
        fixture = trace(binary, args, placeholder=True)
        if b'"/dev/teei_config",O_RDWR' not in fixture:
            raise RuntimeError('Configuration dependency unconfirmed')
        print('With an empty VFS file the daemon requests read/write teei_config')
        print('No TEE device supplied. Secure world behavior remains unknown.')


if __name__ == '__main__':
    main()

"""Head enrollment over a simulated USB console, without real devices."""
import os
import pty
from pathlib import Path
import runpy
import select
import socket
import subprocess
import sys
import tempfile
import time

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root/'host'))
import head_identity as head

with tempfile.TemporaryDirectory() as directory:
    profile = Path(directory)
    head.PROFILE = profile
    for name in ['client', 'body']:
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', '', '-f', profile/name],
                       check=True)
        (profile/(name+'.pub')).chmod(0o600)
    token = (profile/'body.pub').read_bytes().split()[1]
    channel, remote = socket.socketpair()
    pid, console = pty.fork()
    if not pid:
        remote.close()
        launcher = runpy.run_path(str(root/'host/dullahan'))
        fn = launcher['enroll']
        fn.__globals__.update(find_phone=lambda: None, connect=lambda _: channel.detach())
        os._exit(fn(head, 'desk', True))

    channel.close()
    def expect(fd, marker):
        data = bytearray()
        end = time.monotonic() + 5
        while marker not in data:
            assert select.select([fd], [], [], max(0, end-time.monotonic()))[0], data
            block = os.read(fd, 1024)
            assert block, data
            data.extend(block)
        return bytes(data)

    try:
        fd = remote.fileno()
        expect(fd, b'\r')
        remote.sendall(b'admin> ')
        expect(console, b'admin> ')
        os.write(console, b'heads\r')
        expect(fd, b'heads\r')
        remote.sendall(b'heads\r\ncreate | list | exit\r\nheads> ')
        expect(fd, b'create\r')
        remote.sendall(b'create\r\nBODY '+token+b'\r\nheads> ')
        expect(console, b'[y/N]')
        os.write(console, b'y\r')
        assert expect(fd, b'\r') == b'add desk '+head.public().split()[1]+b'\r'
        remote.sendall(b'BODY '+token+b'\r\nENROLLED desk\r\nheads> ')
        expect(fd, b'exit\r')
        assert os.waitpid(pid, 0)[1] == 0
        assert head.pin() == b'ssh-ed25519 '+token
        print('PASS interactive USB enrollment and pin save over simulated serial')
    finally:
        remote.close()
        os.close(console)

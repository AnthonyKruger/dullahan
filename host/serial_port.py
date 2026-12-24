"""Read and configure the RH3 USB console."""

import os
import re
import select
import termios
import time
from pathlib import Path

EXPECTED_USB = ("0525", "a4a7", "Armor 8 Pro headless shell")


def locate_port(usb_route):
    for tty in sorted(Path("/sys/class/tty").glob("ttyACM*")):
        for parent in tty.resolve().parents:
            if parent.name != usb_route or not (parent / "idVendor").is_file():
                continue
            description = tuple((parent / name).read_text().strip() for name in ("idVendor", "idProduct", "product"))
            if description == EXPECTED_USB:
                return Path("/dev") / tty.name
    return None


def configure_port(fd):
    attrs = termios.tcgetattr(fd)
    attrs[0] = 0
    attrs[1] = 0
    attrs[2] = termios.CLOCAL | termios.CREAD | termios.CS8
    attrs[3] = 0
    attrs[4] = attrs[5] = termios.B115200
    attrs[6][termios.VMIN] = 1
    attrs[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, attrs)


def capture_until(fd, data, pattern, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if re.search(pattern, data):
            return True
        readable, _, _ = select.select([fd], [], [], min(0.25, max(deadline-time.monotonic(), 0)))
        if readable:
            try:
                block = os.read(fd, 4096)
            except BlockingIOError:
                continue
            if block:
                data.extend(block)
            else:
                time.sleep(0.05)
    return bool(re.search(pattern, data))

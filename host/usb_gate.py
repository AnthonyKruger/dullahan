"""Timing for the signed, one-command USB console. The caller holds the port lock."""

import os
import re
import select
import tempfile
import time
from pathlib import Path


class Gate:
    # getty sleeps one second after the previous gate exits. Keep another
    # margin for cleanup and opening the port, including between CLI calls.
    SETTLE = 1.7
    WAKE_TIMEOUT = 4.0

    def __init__(self, runtime):
        self.stamp = Path(runtime) / "dullahan-usb-ready"
        self.ready = 0.0

    def completed(self):
        self.ready = time.monotonic() + self.SETTLE
        # Timing hint only. Without a desktop runtime, still pace this process.
        try:
            with tempfile.TemporaryDirectory(dir=self.stamp.parent) as tmp:
                path = Path(tmp) / "ready"
                path.write_text(str(self.ready))
                path.replace(self.stamp)
        except OSError:
            pass

    def settle(self):
        try:
            ready = max(self.ready, float(self.stamp.read_bytes()))
        except (OSError, ValueError):
            ready = self.ready
        delay = ready - time.monotonic()
        if 0 < delay <= self.SETTLE:
            time.sleep(delay)

    def __call__(self, fd, marker, timeout, wake=None):
        if wake is not None:
            self.settle()
            wake(fd, b"\r")
        deadline = time.monotonic() + timeout
        data = bytearray()
        retry = wake is not None
        while (remaining := deadline - time.monotonic()) > 0:
            # Retry only the blank getty wake. Any input, even a partial
            # greeting, disables retries before signing or sending a payload.
            delay = min(remaining, self.WAKE_TIMEOUT) if retry else remaining
            if not select.select([fd], [], [], delay)[0]:
                if retry and time.monotonic() < deadline:
                    wake(fd, b"\r")
                    retry = False
                    continue
                break
            retry = False
            block = os.read(fd, 4096)
            if not block:
                raise ConnectionError(
                    "USB disconnected. Check status after reconnecting."
                )
            data.extend(block)
            if len(data) > 1024 * 1024:
                raise ValueError("USB reply exceeds the size limit.")
            if re.search(marker, data):
                reply = bytes(data).replace(b"\r", b"")
                if reply.endswith((b"\nDONE\n", b"\nDENIED\n")) or reply in (
                    b"DONE\n",
                    b"DENIED\n",
                ):
                    self.completed()
                return reply
        if wake is not None:
            raise TimeoutError("USB challenge timed out. No signed command sent.")
        raise TimeoutError(
            "USB response timed out. Outcome unknown. Check status before retrying."
        )

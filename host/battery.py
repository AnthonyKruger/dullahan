"""Read the paired Body's public operator snapshot separately from Debian."""

import re

from PySide6.QtCore import QObject, QProcess, QTimer, Signal, Slot

import head_identity as head
import serverctl

# One pinned SSH connection. Each blank input line requests one bounded
# snapshot, so a closed Head leaves no sampler running on the Body.
COMMAND = """while read -r request; do
    busybox head -c 2048 /run/operator-status || exit 1
    read -r up rest </proc/uptime || exit 1
    echo "uptime=${up%.*}"
    echo .
done"""


def operator(client):
    """Only hardware server profiles created by the paired USB installer."""
    profile = client.profile
    if profile.parent != serverctl.HOME or not re.fullmatch(r"head-[a-f0-9]{24}", profile.name):
        return None
    owner = serverctl.HOME.parent / "v0.6" / profile.name
    head.check(owner, True)
    for name in ("client", "client.pub"):
        head.check(owner / name)
    head.read_pin(owner)
    if (profile / "head").readlink() != owner / "client":
        raise ValueError("Unlinked operator profile")
    head.check(profile / "head.pub")
    if (profile / "head.pub").read_bytes() != (owner / "client.pub").read_bytes():
        raise ValueError("Different operator identity")
    args = head.operator_args(owner, client.address)
    return [args[0], "-T", "-o", "BatchMode=yes", *args[1:], COMMAND]


def parse(text):
    """Use the Body's uptime for freshness. Never show a stale charge or ETA."""
    lines = text.splitlines()

    def fields(prefix):
        row = next((line for line in lines if line.startswith(prefix)), "")
        return dict(item.split("=", 1) for item in row.split() if "=" in item)

    uptime = fields("uptime=")["uptime"]
    if not uptime.isdigit():
        raise ValueError("Missing Body uptime")
    now = int(uptime)

    def fresh(row, key):
        stamp = row.get(key, "")
        return stamp.isdigit() and 0 <= now - int(stamp) <= 12

    power = fields("now=")
    gauge = fields("t=")
    estimate = fields("estimated_percent=")
    usb = power.get("usb") if fresh(power, "now") else None
    state = "Power unknown"
    if usb == "0":
        state = "On battery"
    elif usb == "1":
        state = {"1": "USB · Charging paused", "0": "USB · Charging enabled"}.get(
            power.get("disabled"), "USB connected"
        )
    result = {"state": state, "time": now}
    if fresh(fields("uptime_s="), "uptime_s"):
        temp = fields("mtktsbattery ").get("mC", "")
        if re.fullmatch(r"-?\d{1,5}", temp) and -40000 <= int(temp) <= 90000:
            result["temp"] = f"{int(temp) / 1000:.1f} °C"
    if not fresh(gauge, "t"):
        return result
    percent = gauge.get("estimated_percent", "")
    if re.fullmatch(r"\d{1,3}\.\d{1,2}", percent) and float(percent) <= 100:
        result.update(charge=float(percent), time=int(gauge["t"]))
        mins = estimate.get("runtime_min", "")
        if (usb == "0" and estimate.get("estimated_percent") == percent
                and re.fullmatch(r"\d{1,6}", mins)):
            hours, minutes = divmod(int(mins), 60)
            result["runtime"] = f"{hours}h {minutes:02d}m"
    return result


class Monitor(QObject):
    """One asynchronous connection for the selected Body, never on the API queue."""

    updated = Signal("QVariantMap")

    def __init__(self, parent, clients):
        super().__init__(parent)
        self.clients = clients
        self.client = self.process = None
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self.poll)
        self.watchdog = QTimer(self, singleShot=True, interval=12000)
        self.watchdog.timeout.connect(self.failed)

    @Slot()
    def close(self):
        self.timer.stop()
        self.watchdog.stop()
        proc, self.process = self.process, None
        if proc:
            if proc.state() == QProcess.NotRunning:
                proc.deleteLater()
            else:
                proc.finished.connect(proc.deleteLater)
                proc.kill()

    @Slot(int)
    def select(self, index):
        self.close()
        self.client = self.clients[index] if 0 <= index < len(self.clients) else None
        if self.client:
            self.poll()

    def poll(self):
        if hasattr(self.client, "demo_battery"):
            self.updated.emit(self.client.demo_battery())
            self.timer.start(5000)
            return
        if self.process is None:
            try:
                args = operator(self.client)
            except (ValueError, OSError):
                self.failed()
                return
            if not args:
                return
            self.updated.emit({"state": "Connecting…"})
            self.buffer = b""
            proc = self.process = QProcess(self)
            proc.setStandardErrorFile(QProcess.nullDevice())
            proc.readyReadStandardOutput.connect(self.receive)
            proc.finished.connect(self.disconnected)
            proc.errorOccurred.connect(self.disconnected)
            proc.start(args[0], args[1:])
        if self.process:
            if not self.watchdog.isActive():
                self.watchdog.start()
            self.process.write(b"\n")

    def receive(self):
        if self.sender() != self.process:
            return
        self.buffer += bytes(self.process.readAllStandardOutput())
        if len(self.buffer) > 2304:
            self.failed()
            return
        if not self.buffer.endswith(b"\n.\n"):
            return
        try:
            data = parse(self.buffer.decode("ascii"))
        except (ValueError, KeyError):
            self.failed()
            return
        self.buffer = b""
        self.watchdog.start()
        self.updated.emit(data)
        self.timer.start(5000)

    def disconnected(self):
        if self.sender() == self.process:
            self.failed()

    def failed(self):
        self.close()
        self.updated.emit({"state": "Telemetry unavailable"})
        self.timer.start(30000)

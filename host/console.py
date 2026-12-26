#!/usr/bin/env python3
"""Dullahan Linux Head. Each connection owns its immutable profile."""

import argparse
import errno
import http.client
import os
import queue
import shlex
import shutil
import subprocess
import sys
import threading
import time
import tarfile
from pathlib import Path

import battery
import maintenance
import parse
from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from serverctl import HOME, Client

# The manager answers these without its administrative lock.
READS = frozenset(
    [
        "dashboard",
        "processes",
        "storage",
        "network",
        "sockets",
        "firewall",
        "users",
        "groups",
        "logs",
        "services",
    ]
)
# Flag that separates the terminal's own options from the command to run.
TERMINALS = (
    ("konsole", "-e"),
    ("gnome-terminal", "--"),
    ("kgx", "--"),
    ("ptyxis", "--"),
    ("kitty", ""),
    ("alacritty", "-e"),
    ("foot", ""),
    ("wezterm", "start --"),
    ("ghostty", "-e"),
    ("xfce4-terminal", "-x"),
    ("x-terminal-emulator", "-e"),
    ("xterm", "-e"),
)


def explain(error, address, changing):
    """Say what went wrong in terms the owner can act on."""
    if isinstance(error, TimeoutError):
        if changing:
            return (
                f"No answer from {address}. The change may still be running. "
                "Check Activity before trying again."
            )
        return f"No answer from {address}."
    if isinstance(error, ConnectionRefusedError):
        return f"{address} refused the connection. The server may be switched off."
    if isinstance(error, OSError) and error.errno in (
        errno.EHOSTUNREACH,
        errno.ENETUNREACH,
    ):
        return f"{address} is not reachable from this network."
    return str(error) or type(error).__name__


def brief(error, output):
    """Prefer the tool's own complaint to a bare exit status."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    for line in reversed(lines):
        if line.startswith(("E: ", "dpkg: error", "useradd: ", "groupadd: ")):
            return line.removeprefix("E: ")
    if error.startswith("exit status") and lines:
        return lines[-1]
    return error[:1].upper() + error[1:]


def title(path, endpoint):
    name = endpoint.get("name")
    if isinstance(name, str) and name.strip():
        return name.strip()[:40]
    folder = path.parent.name if path.name == "profile" else path.name
    if folder.startswith("vm-"):
        return folder[3:].capitalize()
    if folder.startswith("head-"):
        return "Body " + folder[5:11]
    return folder


class Lane:
    """One request at a time, in order, without holding up the window."""

    def __init__(self):
        self.tasks = queue.SimpleQueue()
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            task = self.tasks.get()
            try:
                task()
            except Exception as error:
                # Keep the queue alive without logging reply data or credentials.
                print(f"Console worker failed ({type(error).__name__})", file=sys.stderr)


class Head(QObject):
    # host, tag, action, payload
    reply = Signal(int, str, str, "QVariantMap")

    def __init__(self, clients):
        super().__init__()
        self.clients = clients
        self.samples = {}
        self.lanes = {}
        self.waiting = set()
        self.lock = threading.Lock()

    def lane(self, host, kind):
        # Constructing a Lane starts its worker. setdefault would start a
        # worker even on a cache hit, leaving it waiting forever.
        key = (host, kind)
        with self.lock:
            if key not in self.lanes:
                self.lanes[key] = Lane()
            return self.lanes[key]

    def submit(self, host, action, name, tag):
        if not 0 <= host < len(self.clients):
            return
        client = self.clients[host]
        read = action in READS
        key = (host, action, name, tag)
        with self.lock:
            if read and key in self.waiting:
                return
            self.waiting.add(key)

        def work():
            payload = {
                "ok": False,
                "offline": False,
                "error": "",
                "text": "",
                "rows": None,
                "stats": None,
                "services": None,
                "name": name,
            }
            try:
                if client is None:
                    raise ValueError("This profile could not be opened.")
                limit = 10 if action == "dashboard" else 20 if read else 90
                if action in parse.LONG:
                    limit = 1300
                result = client.request(action, name, timeout=limit)
                text = result.get("output", "")
                payload["text"] = text
                if action == "firewall":
                    payload["canRemember"] = result.get("can_remember", False)
                    payload["rememberedPorts"] = result.get("remembered_ports", [])
                    payload["portWarning"] = result.get("port_warning", "")
                if action in ("dashboard", "services"):
                    payload["services"] = result.get(
                        "services",
                        []
                        if action == "services" and not result.get("error")
                        else None,
                    )
                if result.get("error"):
                    payload["error"] = brief(result["error"], text)
                else:
                    if action == "dashboard":
                        payload["stats"], self.samples[host] = parse.dashboard(
                            text, self.samples.get(host), time.monotonic()
                        )
                        payload["stats"]["address"] = client.address
                        if result.get("dashboard_active") is True:
                            payload["stats"]["dashboardUrl"] = (
                                f"http://{client.address}/"
                            )
                    else:
                        payload["rows"] = parse.rows(action, text)
                    payload["ok"] = True
            except (OSError, http.client.HTTPException) as error:
                payload["offline"] = True
                payload["error"] = explain(
                    error, getattr(client, "address", ""), not read
                )
                self.samples.pop(host, None)
            except (ValueError, KeyError, IndexError, TypeError, ArithmeticError, AttributeError) as error:
                payload["error"] = str(error) or "Unreadable reply from the server."
            finally:
                with self.lock:
                    self.waiting.discard(key)
            self.reply.emit(host, tag, action, payload)

        self.lane(host, "read" if read else "change").tasks.put(work)

    @Slot(int, str, str)
    def maintain(self, host, action, value):
        if not 0 <= host < len(self.clients):
            return
        client = self.clients[host]

        def work():
            try:
                if client is None:
                    raise ValueError("This pairing is unavailable.")
                result = maintenance.execute(client, action, value)
            except (
                ValueError,
                KeyError,
                TypeError,
                OSError,
                EOFError,
                tarfile.TarError,
                subprocess.SubprocessError,
                http.client.HTTPException,
            ) as exc:
                self.maintenanceDone.emit(host, action, False, str(exc))
            else:
                self.maintenanceDone.emit(host, action, True, result)

        self.lane(host, "change").tasks.put(work)

    maintenanceDone = Signal(int, str, bool, str)

    @Slot(int, str, str, str)
    def ask(self, host, action, name, tag):
        self.submit(host, action, name, tag)

    @Slot(int, bool, result=str)
    def command(self, host, sftp):
        client = self.clients[host] if 0 <= host < len(self.clients) else None
        return shlex.join(client.shell(sftp)) if client else ""

    @Slot(int, result=str)
    def adminTerminal(self, host):
        return self.terminal(host, False, admin=True)

    @Slot(int, bool, result=str)
    def terminal(self, host, sftp, admin=False):
        """Open a terminal window. Return a message when none could start."""
        client = self.clients[host] if 0 <= host < len(self.clients) else None
        if client is None:
            return "This profile could not be opened."
        command = client.admin_terminal() if admin else client.shell(sftp)
        choices = TERMINALS
        if os.environ.get("TERMINAL"):
            choices = ((os.environ["TERMINAL"], "-e"), *TERMINALS)
        for program, flag in choices:
            path = shutil.which(program)
            if path:
                try:
                    subprocess.Popen(
                        [path, *flag.split(), *command],
                        stdin=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                except OSError as error:
                    return str(error)
                return ""
        return "No terminal emulator found. Copy the command and run it yourself."

    @Slot(str)
    def copy(self, text):
        QGuiApplication.clipboard().setText(text)


def load(paths):
    clients, profiles = [], []
    for path in paths:
        try:
            client = Client(path)
            profiles.append(
                {
                    "name": title(client.profile, client.endpoint),
                    "id": client.profile.name,
                    "address": client.address,
                    "error": "",
                }
            )
        except (OSError, ValueError, KeyError, TypeError) as error:
            client = None
            profiles.append(
                {"name": Path(path).name, "address": "", "error": str(error)}
            )
        clients.append(client)
    return clients, profiles


def start(clients, profiles):
    """Create the window. The caller keeps the returned objects alive."""
    QQuickStyle.setStyle("Basic")
    head = Head(clients)
    head.battery = battery.Monitor(head, clients)
    QGuiApplication.instance().aboutToQuit.connect(head.battery.close)
    engine = QQmlApplicationEngine()
    context = engine.rootContext()
    context.setContextProperty("head", head)
    context.setContextProperty("batteryMonitor", head.battery)
    context.setContextProperty("profiles", profiles)
    context.setContextProperty(
        "monoFamily", QFontDatabase.systemFont(QFontDatabase.FixedFont).family()
    )
    engine.load(str(Path(__file__).resolve().with_name("Console.qml")))
    return head, engine


def main():
    parser = argparse.ArgumentParser(description="Dullahan Head console")
    parser.add_argument(
        "profile",
        nargs="*",
        type=Path,
        help=f"paired profile directory (default: every profile under {HOME})",
    )
    parser.add_argument(
        "--demo", action="store_true", help="explore the console with sample data"
    )
    args = parser.parse_args()
    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("Dullahan Head")
    app.setDesktopFileName("dullahan-head")
    if args.demo:
        import demo

        clients, profiles = demo.clients()
    else:
        clients, profiles = load(
            args.profile or sorted(p.parent for p in HOME.glob("*/endpoint.json"))
        )
    # keep the bridge and the engine alive for as long as the window
    session = start(clients, profiles)
    if not session[1].rootObjects():
        return 1
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

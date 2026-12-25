"""Offscreen check of the Head console.

With a profile directory it needs that Body running. Without one it uses the
built-in sample server, so it runs anywhere PySide6 is installed. Set
DULLAHAN_CHECK_BATTERY=1 for an unplugged handset with a runtime estimate.
"""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickWindow

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))
import console
import demo

PAGES = [
    "maintenance",
    "services",
    "packages",
    "processes",
    "storage",
    "network",
    "firewall",
    "users",
    "activity",
    "access",
    "overview",
]

app = QGuiApplication([])
if len(sys.argv) > 1:
    clients, profiles = console.load([Path(sys.argv[1])])
else:
    clients, profiles = demo.clients()
    demo_request = clients[0].request

    def with_dashboard(*args, **kwargs):
        return {**demo_request(*args, **kwargs), "dashboard_active": True}

    clients[0].request = with_dashboard
head, engine = console.start(clients, profiles)
faults = []
engine.warnings.connect(lambda items: faults.extend(w.toString() for w in items))
assert engine.rootObjects(), "Console.qml failed to load"
window = engine.rootObjects()[0]
assert isinstance(window, QQuickWindow)
pending = list(PAGES)


def check_battery():
    sample = window.property("power") or {}
    if hasattr(sample, "toVariant"):
        sample = sample.toVariant()
    history = window.property("chargeHistory")
    if hasattr(history, "toVariant"):
        history = history.toVariant()
    if len(history) < 2 or history[-1]["time"] <= history[0]["time"]:
        raise AssertionError(f"No charge history for {sample}")
    expected = {
        "batteryCharge": f"{sample['charge']:.2f}%",
        "batteryRuntime": sample["runtime"],
        "batteryTemp": sample["temp"],
        "powerState": "On battery",
    }
    for name, value in expected.items():
        label = window.findChild(QObject, name)
        if label is None or not label.property("visible") or label.property("text") != value:
            raise AssertionError(f"{name} did not display {value}")
    print("PASS battery,", ", ".join(expected.values()), len(history), "samples")


def finish():
    if faults:
        print("\n".join(faults))
        app.exit(1)
        return
    if not window.property("online") or not window.property("stats"):
        print("FAIL the Body did not answer:", window.property("problem"))
        app.exit(1)
        return
    if len(sys.argv) == 1 or os.getenv("DULLAHAN_CHECK_BATTERY") == "1":
        try:
            check_battery()
        except (AssertionError, KeyError, TypeError) as error:
            print("FAIL battery", error)
            app.exit(1)
            return
    if len(sys.argv) == 1:
        link = window.findChild(QObject, "dashboardLink")
        if link is None or not link.property("visible") or link.property("text") != f"http://{clients[0].address}/":
            print("FAIL active dashboard link")
            app.exit(1)
            return
        print("PASS authenticated dashboard link")
    target = ROOT / "build/server"
    if target.is_dir():
        assert window.grabWindow().save(str(target / "console.png"))
    print("PASS live Head console,", len(PAGES), "pages")
    app.exit(0)


def step():
    if not pending:
        finish()
        return
    window.go(pending.pop(0))
    QTimer.singleShot(1500 if len(sys.argv) > 1 else 500, step)


QTimer.singleShot(6500, step)
QTimer.singleShot(60000, lambda: app.exit(1))
sys.exit(app.exec())

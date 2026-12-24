"""Exercise small windows, multiple demo profiles and the maintenance bridge."""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QGuiApplication
from PySide6.QtCore import QTimer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))
import console
import demo

app = QGuiApplication([])
clients, profiles = [], []
for i in range(4):
    values, descriptions = demo.clients()
    clients.extend(values)
    profiles.append(descriptions[0] | {"name": f"Demo Body {i + 1}"})
head, engine = console.start(clients, profiles)
faults = []
engine.warnings.connect(lambda items: faults.extend(w.toString() for w in items))
window = engine.rootObjects()[0]
window.resize(980, 640)
replies = []
head.maintenanceDone.connect(lambda *args: replies.append(args))


def second():
    window.setProperty("host", 3)
    window.go("maintenance")
    head.maintain(3, "manager-info", "{}")
    head.maintain(3, "signed-update", "{}")
    QTimer.singleShot(900, finish)


def finish():
    assert window.property("host") == 3
    assert len(replies) == 2 and replies[0][:3] == (3, "manager-info", True)
    assert replies[1][:3] == (3, "signed-update", False)
    assert not faults, faults
    if len(sys.argv) > 1:
        assert window.grabWindow().save(sys.argv[1])
    print("PASS small maintenance page, profile routing and demo write refusal")
    app.exit(0)


QTimer.singleShot(450, second)
QTimer.singleShot(7000, lambda: app.exit(1))
sys.exit(app.exec())

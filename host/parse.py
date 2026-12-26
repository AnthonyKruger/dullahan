"""Turn the manager's plain-text replies into rows for the Head.

The Body stays small: it returns the output of standard tools. Every parser
here is pure and returns None for text it does not recognise, so the console
can fall back to showing the reply as written.
"""

import re

TCP, UDP = "6", "17"
LONG = frozenset({"install", "remove", "upgrade", "update", "repair", "configure"})


def size(count, unit="B"):
    """Format a byte count with binary units."""
    count = float(count)
    for prefix in ("", "Ki", "Mi", "Gi", "Ti"):
        if abs(count) < 1024 or prefix == "Ti":
            break
        count /= 1024
    digits = 0 if prefix == "" or count >= 100 else 1
    return f"{count:.{digits}f} {prefix}{unit}"


def duration(seconds):
    seconds = int(seconds)
    days, hours, minutes = seconds // 86400, seconds // 3600 % 24, seconds // 60 % 60
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def dashboard(text, previous=None, now=0.0):
    """Return (stats, sample). Pass the sample back in to get rates."""
    sections = dict(re.findall(r"^\[([^\]]+)\]\n([^\[]*)", text, re.MULTILINE))
    memory = {
        key: int(value) * 1024
        for key, value in re.findall(
            r"^(\w+):\s+(\d+)", sections["meminfo"], re.MULTILINE
        )
    }
    total = memory["MemTotal"]
    used = total - memory["MemAvailable"]
    disk, free = map(int, sections["disk"].split())
    if total <= 0 or not 0 <= used <= total or disk <= 0 or not 0 <= free <= disk:
        raise ValueError("Invalid memory or disk totals in dashboard reply.")
    ticks = [int(n) for n in sections["stat"].split()[1:9]]
    busy, idle = sum(ticks), sum(ticks[3:5])
    received = sent = 0
    for line in sections["net/dev"].splitlines():
        device, _, record = line.partition(":")
        if record and device.strip() != "lo":
            values = record.split()
            received += int(values[0])
            sent += int(values[8])
    cpu = None
    down = up = 0.0
    if previous:
        then, busy0, idle0, received0, sent0 = previous
        interval = max(0.01, now - then)
        if busy > busy0:
            cpu = max(0.0, min(100.0, 100 * (1 - (idle - idle0) / (busy - busy0))))
        down = max(0, received - received0) / interval
        up = max(0, sent - sent0) / interval
    uptime = float(sections["uptime"].split()[0])
    version = sections["version"].split()
    stats = {
        "cpu": cpu,
        "cpuText": "—" if cpu is None else f"{cpu:.0f}%",
        "load": " ".join(sections["loadavg"].split()[:3]),
        "memory": 100 * used / total,
        "memoryText": f"{100 * used / total:.0f}%",
        "memoryDetail": f"{size(used)} of {size(total)}",
        "disk": 100 * (disk - free) / disk,
        "diskText": f"{100 * (disk - free) / disk:.0f}%",
        "diskDetail": f"{size(free)} free of {size(disk)}",
        "uptime": duration(uptime),
        "kernel": version[2] if len(version) > 2 else "",
        "down": size(down) + "/s",
        "up": size(up) + "/s",
        "received": size(received),
        "sent": size(sent),
    }
    return stats, (now, busy, idle, received, sent)


def _table(text, columns, head):
    lines = text.strip("\n").splitlines()
    if not lines or lines[0].split()[: len(head)] != head:
        return None
    rows = [line.split(None, columns - 1) for line in lines[1:] if line.strip()]
    return [row for row in rows if len(row) >= columns - 1]


def elapsed(text):
    """Seconds from the `ps` form [[DD-]HH:]MM:SS."""
    days, _, clock = text.rpartition("-")
    seconds = 0
    for part in clock.split(":"):
        seconds = seconds * 60 + int(part)
    return int(days or 0) * 86400 + seconds


def processes(text):
    rows = _table(text, 6, ["PID", "USER", "%CPU", "RSS"])
    if rows is None:
        return None
    out = []
    for row in rows:
        if len(row) < 6:
            continue
        pid, user, cpu, rss, age, name = row
        age = elapsed(age)
        out.append(
            {
                "pid": int(pid),
                "user": user,
                "cpu": float(cpu),
                "cpuText": cpu + "%",
                "memory": int(rss),
                "memoryText": size(int(rss) * 1024),
                "elapsed": age,
                "elapsedText": duration(age) if age >= 60 else f"{age}s",
                "command": name,
            }
        )
    return out


VIRTUAL = frozenset({"tmpfs", "devtmpfs", "proc", "sysfs", "devpts", "overlay"})


def storage(text):
    rows = _table(text, 7, ["Filesystem", "Type", "Size", "Used"])
    if rows is None:
        return None
    out = []
    for row in rows:
        if len(row) < 7:
            continue
        device, kind, total, used, free, percent, mount = row
        total, used, free = (
            f"{v[:-1]} {v[-1]}iB" if v[-1:] in "KMGT" and v[:-1] else v + " B"
            for v in (total, used, free)
        )
        out.append(
            {
                "device": device,
                "type": kind,
                "size": total,
                "used": used,
                "free": free,
                "percent": int(percent.rstrip("%")) if percent[:1].isdigit() else 0,
                "mount": mount,
                "virtual": kind in VIRTUAL,
            }
        )
    return out


def interfaces(text):
    out = []
    counter = None
    for line in text.splitlines():
        start = re.match(r"\d+: ([^:@]+)(?:@\S+)?: <([^>]*)>.*?(?: state (\S+))?", line)
        if start:
            flags = start[2].split(",")
            state = re.search(r" state (\S+)", line)
            out.append(
                {
                    "name": start[1],
                    "up": "UP" in flags and "LOWER_UP" in flags,
                    "state": (state[1] if state else "UNKNOWN").lower(),
                    "mac": "",
                    "addresses": [],
                    "received": "",
                    "sent": "",
                    "loopback": "LOOPBACK" in flags,
                }
            )
            counter = None
            continue
        if not out:
            continue
        words = line.split()
        if not words:
            continue
        if words[0] == "link/ether" and len(words) > 1:
            out[-1]["mac"] = words[1]
        elif words[0] in ("inet", "inet6") and len(words) > 1:
            out[-1]["addresses"].append(words[1])
        elif words[0] in ("RX:", "TX:"):
            counter = "received" if words[0] == "RX:" else "sent"
        elif counter and words[0].isdigit():
            out[-1][counter] = size(int(words[0]))
            counter = None
    return out or None


def sockets(text):
    lines = text.strip("\n").splitlines()
    if not lines or not lines[0].startswith("Netid"):
        return None
    out = []
    for line in lines[1:]:
        row = line.split(None, 6)
        if len(row) < 6:
            continue
        owner = re.search(r'\(\("([^"]+)",pid=(\d+)', row[6]) if len(row) > 6 else None
        address, _, port = row[4].rpartition(":")
        out.append(
            {
                "protocol": row[0],
                "state": row[1].lower(),
                "address": address,
                "port": port,
                "peer": row[5],
                "process": owner[1] if owner else "",
                "pid": owner[2] if owner else "",
                "listening": row[1] in ("LISTEN", "UNCONN"),
            }
        )
    return out


def firewall(text):
    lines = text.strip("\n").splitlines()
    if len(lines) < 2 or not lines[0].startswith("Chain "):
        return None
    out = []
    for line in lines[2:]:
        row = line.split(None, 9)
        if len(row) < 9:
            continue
        port = re.search(r"dpts?:(\S+)", row[9]) if len(row) > 9 else None
        out.append(
            {
                "packets": row[0],
                "bytes": row[1],
                "target": row[2],
                "protocol": {TCP: "tcp", UDP: "udp", "0": "all"}.get(row[3], row[3]),
                "interface": row[5],
                "source": row[7],
                "port": port[1] if port else "any",
            }
        )
    return out


def users(text):
    out = []
    for line in text.splitlines():
        row = line.split(":")
        if len(row) != 7 or not row[2].isdigit():
            continue
        uid = int(row[2])
        out.append(
            {
                "name": row[0],
                "id": uid,
                "home": row[5],
                "shell": row[6].rsplit("/", 1)[-1],
                "login": not row[6].endswith(("nologin", "false")),
                "system": not 1000 <= uid < 21000,
            }
        )
    return out or None


def groups(text):
    out = []
    for line in text.splitlines():
        row = line.split(":")
        if len(row) != 4 or not row[2].isdigit():
            continue
        gid = int(row[2])
        out.append(
            {
                "name": row[0],
                "id": gid,
                "members": row[3].replace(",", ", "),
                "system": not 1000 <= gid < 21000,
            }
        )
    return out or None


QUOTED = r'"((?:[^"\\]|\\.)*)"'
AUDIT = re.compile(
    r"(\d{4})/(\d\d)/(\d\d) (\d\d:\d\d:\d\d) "
    rf"action={QUOTED} name={QUOTED} error={QUOTED}$"
)


def activity(text):
    """Newest first. Lines the manager wrote outside a request keep their text."""
    out = []
    for line in text.splitlines():
        if not line.strip():
            continue
        entry = AUDIT.match(line)
        if entry:
            out.append(
                {
                    "time": f"{entry[1]}-{entry[2]}-{entry[3]} {entry[4]}",
                    "action": entry[5],
                    "target": entry[6],
                    "result": entry[7] or "ok",
                    "ok": not entry[7],
                }
            )
            continue
        stamp = re.match(r"(\d{4})/(\d\d)/(\d\d) (\d\d:\d\d:\d\d) (.*)", line)
        out.append(
            {
                "time": f"{stamp[1]}-{stamp[2]}-{stamp[3]} {stamp[4]}" if stamp else "",
                "action": "manager",
                "target": "",
                "result": stamp[5] if stamp else line,
                "ok": True,
            }
        )
    out.reverse()
    return out


def installed(text):
    out = []
    for line in text.splitlines():
        row = line.split("\t")
        if len(row) == 3 and row[2] == "installed":
            out.append({"name": row[0], "version": row[1], "summary": ""})
    return out


def search(text):
    out = []
    for line in text.splitlines():
        name, found, summary = line.partition(" - ")
        if found and " " not in name:
            out.append({"name": name, "version": "", "summary": summary})
    return out


def details(text):
    """First record of `apt-cache show`."""
    fields = {}
    key = None
    for line in text.split("\n\n")[0].splitlines():
        if line[:1] in " \t" and key:
            fields[key] += "\n" + ("" if line.strip() == "." else line.strip())
        elif ":" in line:
            key, _, value = line.partition(":")
            fields[key] = value.strip()
    if "Package" not in fields:
        return None
    summary, _, body = fields.get("Description", "").partition("\n")
    kib = fields.get("Installed-Size", "")
    return {
        "name": fields["Package"],
        "version": fields.get("Version", ""),
        "summary": summary,
        "description": body.strip(),
        "section": fields.get("Section", ""),
        "homepage": fields.get("Homepage", ""),
        "depends": fields.get("Depends", ""),
        "installedSize": size(int(kib) * 1024) if kib.isdigit() else "",
        "download": size(int(fields["Size"]))
        if fields.get("Size", "").isdigit()
        else "",
    }


def plan(text):
    """Summarise an APT simulation (`apt-get -s`)."""
    install, upgrade, remove = [], [], []
    for line in text.splitlines():
        step = re.match(r"(Inst|Remv) (\S+)(?: \[([^\]]+)\])?(?: \((\S+))?", line)
        if not step:
            continue
        item = {"name": step[2], "from": step[3] or "", "version": step[4] or ""}
        if step[1] == "Remv":
            item["version"], item["from"] = item["from"], ""
            remove.append(item)
        elif step[3]:
            upgrade.append(item)
        else:
            install.append(item)
    return {
        "install": install,
        "upgrade": upgrade,
        "remove": remove,
        "essential": "essential packages will be removed" in text,
    }


def updates(text):
    found = plan(text)
    return [
        {"name": p["name"], "version": p["version"], "summary": p["from"]}
        for p in found["upgrade"] + found["install"]
    ]


def holds(text):
    return [line.strip() for line in text.splitlines() if line.strip()]


ROWS = {
    "processes": processes,
    "storage": storage,
    "network": interfaces,
    "sockets": sockets,
    "firewall": firewall,
    "users": users,
    "groups": groups,
    "logs": activity,
    "installed": installed,
    "search": search,
    "show": details,
    "updates": updates,
    "plan-install": plan,
    "plan-remove": plan,
    "holds": holds,
}


def rows(action, text):
    parser = ROWS.get(action)
    if not parser:
        return None
    try:
        return parser(text)
    except (ValueError, IndexError, KeyError):
        return None

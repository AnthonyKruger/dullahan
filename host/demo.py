"""Sample Body for `console.py --demo`. Nothing leaves this process.

It answers in the manager's own text formats so the demo exercises the same
parsers as a real connection.
"""

import random
import time

CATALOGUE = {
    "busybox-static": (
        "1:1.37.0-6+b9",
        "Standalone rescue shell with tons of builtin utilities",
    ),
    "caddy": ("2.6.2-12", "Fast, lightweight web server with automatic HTTPS"),
    "git": (
        "1:2.47.3-0+deb13u1",
        "fast, scalable, distributed revision control system",
    ),
    "mosquitto": ("2.0.21-1", "MQTT version 5.0/3.1.1/3.1 compatible message broker"),
    "nginx": ("1.26.3-3+deb13u12", "small, powerful, scalable web/proxy server"),
    "nginx-common": (
        "1.26.3-3+deb13u12",
        "small, powerful, scalable web/proxy server - common files",
    ),
    "python3": ("3.13.5-1", "interactive high-level object-oriented language"),
    "rsync": ("3.4.1+ds1-5", "fast, versatile, remote (and local) file-copying tool"),
    "syncthing": ("1.29.5~ds1-1", "decentralized file synchronization"),
    "transmission-daemon": (
        "4.1.0~beta2+dfsg-2",
        "lightweight BitTorrent client (daemon)",
    ),
}
BASE = {
    "apt": "3.0.4",
    "bash": "5.2.37-2+b10",
    "ca-certificates": "20250419",
    "coreutils": "9.7-3",
    "dpkg": "1.22.22",
    "iproute2": "6.15.0-1",
    "iptables": "1.8.11-2",
    "libc6": "2.41-12+deb13u3",
    "openssh-sftp-server": "1:10.0p1-7+deb13u4",
    "openssl": "3.5.5-1~deb13u2",
    "util-linux": "2.41-5",
}
PENDING = {"openssl": "3.5.6-1~deb13u1", "libc6": "2.41-12+deb13u4"}
DEPENDS = {"nginx": ["nginx-common"]}


class Failure(ValueError):
    """A tool that ran and exited with an error, as the manager reports it."""

    def __init__(self, status, output):
        super().__init__(status)
        self.output = output


class DemoClient:
    address = "192.168.0.8"

    def __init__(self):
        self.started = time.time()
        self.born = self.started - 3 * 86400 - 4200
        self.cpu = [5000, 40000]
        self.traffic = [48_500_000, 9_200_000]
        self.installed = dict(
            BASE,
            **{
                "busybox-static": CATALOGUE["busybox-static"][0],
                "mosquitto": CATALOGUE["mosquitto"][0],
            },
        )
        self.held = set()
        self.pending = dict(PENDING)
        self.accounts = {"steward": 1000, "webtest": 1001, "mqtt": 1002, "backup": 1003}
        self.groups = dict(self.accounts)
        self.audit = []
        self.services = [
            {
                "name": "nginx.service",
                "description": "A web server",
                "state": "running",
                "port": 8080,
                "protocol": "tcp",
                "pid": 157,
            },
            {
                "name": "cron.service",
                "description": "Regular background program processing daemon",
                "state": "running",
                "pid": 203,
            },
        ]
        self.saved_ports = set()
        self.ports = {("tcp", 8080)}

    def admin_terminal(self):
        return self.shell()

    def shell(self, sftp=False):
        return ["sh", "-c", "echo Demo mode has no server to open; read _"]

    def request(self, action, name="", timeout=None):
        time.sleep(
            1.6 if action in ("install", "remove", "upgrade", "update") else 0.12
        )
        output, error = "", ""
        try:
            output = self.answer(action, name) or ""
        except Failure as problem:
            output, error = problem.output, str(problem)
        except ValueError as problem:
            error = str(problem)
        if action != "dashboard":
            self.audit.append(
                time.strftime("%Y/%m/%d %H:%M:%S ", time.gmtime())
                + f'action="{action}" name="{name}" error="{error}"'
            )
        return {
            "output": output,
            "error": error,
            "can_remember": True,
            "remembered_ports": [
                f"{protocol}/{port}" for protocol, port in sorted(self.saved_ports)
            ],
            "services": sorted(self.services, key=lambda s: s["name"]),
        }

    def answer(self, action, name):
        if action == "dashboard":
            return self.dashboard()
        if action == "processes":
            rows = [(1, "root", 0.4, 11488, "3-01:10:02", "manager")]
            rows += [
                (
                    s["pid"],
                    "root",
                    round(random.uniform(0, 3), 1),
                    2400 + 900 * n,
                    "1-02:11:40",
                    s["name"].removesuffix(".service"),
                )
                for n, s in enumerate(self.services)
                if s.get("pid")
            ]
            rows.append((412, "steward", 0.0, 3620, "00:14:09", "bash"))
            rows.sort(key=lambda r: -r[3])
            return "    PID USER     %CPU   RSS     ELAPSED COMMAND\n" + "".join(
                f"{p:7} {u:<8} {c:4} {r:5} {e:>11} {n}\n" for p, u, c, r, e, n in rows
            )
        if action == "storage":
            return (
                "Filesystem         Type   Size  Used Avail Use% Mounted on\n"
                "/dev/mapper/server ext4   112G  6.3G  100G   6% /\n"
                "tmpfs              tmpfs  4.0M     0  4.0M   0% /dev\n"
                "tmpfs              tmpfs   32M     0   32M   0% /dev/shm\n"
                "tmpfs              tmpfs   32M  7.2M   25M  23% /run\n"
            )
        if action == "network":
            return (
                "1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536 qdisc noqueue state UNKNOWN group default qlen 1000\n"
                "    link/loopback 00:00:00:00:00:00 brd 00:00:00:00:00:00\n"
                "    inet 127.0.0.1/8 scope host lo\n"
                "    RX:  bytes packets errors dropped  missed   mcast\n"
                "         18240     212      0       0       0       0\n"
                "    TX:  bytes packets errors dropped carrier collsns\n"
                "         18240     212      0       0       0       0\n"
                "2: wlan0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP group default qlen 1000\n"
                "    link/ether 02:00:5e:10:20:30 brd ff:ff:ff:ff:ff:ff\n"
                "    inet 192.168.0.8/24 scope global wlan0\n"
                "    inet6 fe80::5eff:fe10:2030/64 scope link\n"
                "    RX:  bytes packets errors dropped  missed   mcast\n"
                f"    {self.traffic[0]}   48211      0       0       0       0\n"
                "    TX:  bytes packets errors dropped carrier collsns\n"
                f"    {self.traffic[1]}   30122      0       0       0       0\n"
            )
        if action == "sockets":
            text = (
                "Netid State  Recv-Q Send-Q Local Address:Port Peer Address:Port Process\n"
                'tcp   LISTEN 0      0        192.168.0.8:80      0.0.0.0:*     users:(("manager",pid=1,fd=3))\n'
                'tcp   LISTEN 0      0        192.168.0.8:2223      0.0.0.0:*     users:(("manager",pid=1,fd=6))\n'
            )
            for s in self.services:
                if s.get("pid") and s.get("port"):
                    text += f'{s["protocol"]}   LISTEN 0      0            0.0.0.0:{s["port"]}      0.0.0.0:*     users:(("{s["name"].removesuffix(".service")}",pid={s["pid"]},fd=3))\n'
            return (
                text
                + 'tcp   ESTAB  0      0        192.168.0.8:80  192.168.0.20:47322 users:(("manager",pid=1,fd=7))\n'
            )
        if action == "firewall":
            text = (
                "Chain DULL_SERVICES (1 references)\n"
                " pkts bytes target     prot opt in     out     source               destination\n"
                " 9412 1802K ACCEPT     tcp  --  wlan0  *       192.168.0.0/24       0.0.0.0/0            tcp dpt:80\n"
                "   38  4120 ACCEPT     tcp  --  wlan0  *       192.168.0.20         0.0.0.0/0            tcp dpt:2223\n"
            )
            for protocol, port in sorted(self.ports):
                text += f"  120 14400 ACCEPT     {protocol}  --  wlan0  *       192.168.0.0/24       0.0.0.0/0            {protocol} dpt:{port}\n"
            return text
        if action in ("firewall-open", "firewall-close", "firewall-remember"):
            protocol, port = name.split("/")
            rule = (protocol, int(port))
            if action != "firewall-close":
                self.ports.add(rule)
                if action == "firewall-remember":
                    self.saved_ports.add(rule)
            else:
                self.ports.discard(rule)
                self.saved_ports.discard(rule)
            return ""
        if action == "users":
            system = "root:x:0:0:root:/root:/bin/bash\ndaemon:x:1:1:daemon:/usr/sbin:/usr/sbin/nologin\n_apt:x:42:65534::/nonexistent:/usr/sbin/nologin\nnobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin\n"
            return system + "".join(
                f"{n}:x:{i}:{i}::/home/{n}:/bin/bash\n"
                for n, i in self.accounts.items()
            )
        if action == "groups":
            return "root:x:0:\nadm:x:4:\ntty:x:5:\nnogroup:x:65534:\n" + "".join(
                f"{n}:x:{i}:\n" for n, i in self.groups.items()
            )
        if action == "logs":
            return "\n".join(self.audit[-250:])
        if action == "services":
            return ""
        if action in ("create-user", "create-group"):
            table = self.accounts if action == "create-user" else self.groups
            if not name or not name.islower():
                raise ValueError("invalid account name")
            if name in table:
                return self.fail(
                    f"{'useradd' if action == 'create-user' else 'groupadd'}: '{name}' already exists",
                    9,
                )
            table[name] = max(self.groups.values()) + 1
            if action == "create-user":
                self.groups[name] = table[name]
            return ""
        return self.packages(action, name)

    def fail(self, text, code=100):
        raise Failure(f"exit status {code}", text)

    def packages(self, action, name):
        head = "Reading package lists...\nBuilding dependency tree...\nReading state information...\n"
        if action == "installed":
            return "".join(
                f"{n}\t{v}\tinstalled\n" for n, v in sorted(self.installed.items())
            )
        if action == "holds":
            return "".join(n + "\n" for n in sorted(self.held))
        if action == "search":
            return "".join(
                f"{n} - {d}\n" for n, (_, d) in sorted(CATALOGUE.items()) if name in n
            )
        if action == "updates":
            lines = "".join(
                f"Inst {n} [{self.installed[n]}] ({v} Debian-Security:13/stable-security [arm64])\n"
                for n, v in self.pending.items()
                if n not in self.held
            )
            return head + "Calculating upgrade...\n" + lines
        if action == "upgrade":
            for n, v in list(self.pending.items()):
                if n not in self.held:
                    self.installed[n] = v
                    del self.pending[n]
            return head + "Calculating upgrade...\nSetting up packages ...\n"
        if action == "update":
            return (
                "Hit:1 http://deb.debian.org/debian trixie InRelease\nHit:2 http://deb.debian.org/debian-security trixie-security InRelease\n"
                + head
            )
        if action in ("clean", "repair", "configure"):
            return head if action == "repair" else ""
        if action == "repositories":
            return "Package files:\n 500 http://deb.debian.org/debian-security trixie-security/main arm64 Packages\n     release v=13,o=Debian,a=stable-security,n=trixie-security,l=Debian-Security,c=main,b=arm64\n 500 http://deb.debian.org/debian trixie/main arm64 Packages\n     release v=13.8,o=Debian,a=stable,n=trixie,l=Debian,c=main,b=arm64\nPinned packages:\n"
        if action == "history":
            return "\nStart-Date: 2026-12-21  11:38:54\nCommandline: apt-get -q -y install busybox-static\nInstall: busybox-static:arm64 (1:1.37.0-6+b9)\nEnd-Date: 2026-12-21  11:38:55\n"
        known = {**{n: v for n, (v, _) in CATALOGUE.items()}, **self.installed}
        if name not in known:
            if action in (
                "hold",
                "unhold",
                "show",
                "install",
                "remove",
                "plan-install",
                "plan-remove",
            ):
                self.fail(head + f"E: Unable to locate package {name}")
            raise ValueError("unknown action or invalid package name")
        if action == "show":
            summary = CATALOGUE.get(name, ("", "Debian base system package"))[1]
            return f"Package: {name}\nVersion: {known[name]}\nInstalled-Size: 2066\nSection: utils\nHomepage: https://packages.debian.org/{name}\nDescription: {summary}\n This is sample text for the demo. A real server shows the package's\n full Debian description here.\nSize: 848000\n"
        if action in ("hold", "unhold"):
            (self.held.add if action == "hold" else self.held.discard)(name)
            return (
                f"{name} set on hold.\n"
                if action == "hold"
                else f"Canceled hold on {name}.\n"
            )
        if action in ("plan-install", "install"):
            wanted = [
                n for n in DEPENDS.get(name, []) + [name] if n not in self.installed
            ]
            if action == "install":
                for n in wanted:
                    self.installed[n] = known[n]
                return head + "".join(
                    f"Setting up {n} ({known[n]}) ...\n" for n in wanted
                )
            return head + "".join(
                f"Inst {n} ({known[n]} Debian:13.8/stable [arm64])\n" for n in wanted
            )
        if action in ("plan-remove", "remove"):
            if name not in self.installed:
                self.fail(
                    head + f"E: Package '{name}' is not installed, so not removed"
                )
            if action == "remove":
                del self.installed[name]
                return head + f"Removing {name} ({known[name]}) ...\n"
            warning = (
                "WARNING: The following essential packages will be removed.\n"
                if name in ("bash", "coreutils", "dpkg", "libc6", "util-linux")
                else ""
            )
            return head + warning + f"Remv {name} [{known[name]}]\n"
        raise ValueError("unknown action or invalid package name")

    def demo_battery(self):
        elapsed = max(0, int(time.time() - self.started))
        return {
            "time": elapsed,
            "state": "On battery",
            "charge": round(max(0, 78.6 - elapsed / 720), 2),
            "temp": "31.0 °C",
            "runtime": "15h 42m",
        }

    def dashboard(self):
        busy = random.randint(20, 260)
        self.cpu[0] += busy
        self.cpu[1] += 2000 - busy
        self.traffic[0] += random.randint(2_000, 900_000)
        self.traffic[1] += random.randint(1_000, 200_000)
        return (
            f"\n[uptime]\n{time.time() - self.born:.2f} 0\n\n[loadavg]\n0.42 0.31 0.24 2/87 58\n"
            f"\n[stat]\ncpu  {self.cpu[0]} 0 0 {self.cpu[1]} 0 0 0 0 0 0\n"
            "\n[meminfo]\nMemTotal:        5873420 kB\nMemFree:         4662344 kB\nMemAvailable:    5190524 kB\n"
            f"\n[net/dev]\n    lo:   18240     212    0    0    0     0          0         0    18240     212    0    0    0     0       0          0\n"
            f" wlan0: {self.traffic[0]}   48211    0    0    0     0          0         0 {self.traffic[1]}   30122    0    0    0     0       0          0\n"
            "\n[version]\nLinux version 4.14.186 (builder@host) (clang) #1 SMP PREEMPT\n"
            "\n[disk]\n119990386688 113212084224\n"
        )


def clients():
    return [DemoClient()], [
        {"name": "Demo Body", "demo": True, "address": DemoClient.address, "error": ""}
    ]

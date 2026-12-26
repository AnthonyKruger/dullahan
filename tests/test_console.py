"""Head console parsers and helpers. Samples are replies from the v0.10 lab VM."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
import demo
import parse

try:
    import console
except ImportError:  # PySide6 is optional for the rest of the suite
    console = None

DASHBOARD = """
[uptime]
98.42 347.50

[loadavg]
0.25 0.14 0.05 2/87 58

[stat]
cpu  {busy} 0 0 {idle} 16 0 82 0 0 0

[meminfo]
MemTotal:        2029188 kB
MemFree:         1662344 kB
MemAvailable:    1873524 kB
SwapTotal:             0 kB

[net/dev]
Inter-|   Receive                                                |  Transmit
 face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets
    lo:       0       0    0    0    0     0          0         0        0       0
 wlan0:    {rx}      12    0    0    0     0          0         0     3471      16

[version]
Linux version 6.1.0-50-arm64 (debian-kernel@lists.debian.org) #1 SMP

[disk]
2040373248 1744437248
"""
PS = """  PID USER     %CPU   RSS     ELAPSED COMMAND
    1 root      0.7 11488  1-02:03:04 manager
   60 webtest   100  2976       00:09 busybox
"""
DF = """Filesystem      Type   Size  Used Avail Use% Mounted on
/dev/mapper/lab ext4   2.0G  249M  1.7G  13% /
tmpfs           tmpfs  4.0M     0  4.0M   0% /dev
"""
IP = """1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536 qdisc noqueue state UNKNOWN group default
    link/loopback 00:00:00:00:00:00 brd 00:00:00:00:00:00
    inet 127.0.0.1/8 scope host lo
    RX:  bytes packets errors dropped  missed   mcast
             0       0      0       0       0       0
    TX:  bytes packets errors dropped carrier collsns
             0       0      0       0       0       0
2: wlan0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP group
    link/ether 52:54:00:12:34:56 brd ff:ff:ff:ff:ff:ff
    inet 10.0.2.15/24 scope global wlan0
       valid_lft forever preferred_lft forever
    RX:  bytes packets errors dropped  missed   mcast
          2048      12      0       0       0       0
    TX:  bytes packets errors dropped carrier collsns
          4096      16      0       0       0       0
"""
SS = """Netid State  Recv-Q Send-Q Local Address:Port Peer Address:Port Process
tcp   LISTEN 0      0          10.0.2.15:8443      0.0.0.0:*     users:(("manager",pid=1,fd=3))
tcp   ESTAB  0      0          10.0.2.15:8443     10.0.2.2:47322 users:(("manager",pid=1,fd=7))
udp   UNCONN 0      0               [::]:5353         [::]:*
"""
IPTABLES = """Chain DULL_SERVICES (1 references)
 pkts bytes target     prot opt in     out     source               destination
   82 16659 ACCEPT     tcp  --  wlan0  *       10.0.2.2             0.0.0.0/0            tcp dpt:8443
    0     0 ACCEPT     17   --  wlan0  *       10.0.2.0/24          0.0.0.0/0            udp dpt:5353
"""
AUDIT = """2026/12/21 11:38:08 action="processes" name="" error=""
2026/12/21 11:38:56 action="install" name="busybox-static" error=""
2026/12/21 11:39:02 port cleanup example: exit status 1
2026/12/21 11:39:10 action="start" name="ghost" error="unknown \\"service\\""
"""
PLAN = """Reading package lists...
The following NEW packages will be installed:
  nginx nginx-common
0 upgraded, 2 newly installed, 0 to remove and 0 not upgraded.
Inst nginx-common (1.26.3-3+deb13u12 Debian-Security:13/stable-security [all])
Inst openssl [3.5.5-1~deb13u2] (3.5.6-1~deb13u1 Debian-Security:13/stable-security [arm64])
Inst nginx (1.26.3-3+deb13u12 Debian-Security:13/stable-security [arm64])
Conf nginx-common (1.26.3-3+deb13u12 Debian-Security:13/stable-security [all])
"""
REMOVAL = """WARNING: The following essential packages will be removed.
This should NOT be done unless you know exactly what you are doing!
  bash
0 upgraded, 0 newly installed, 1 to remove and 0 not upgraded.
Remv bash [5.2.37-2+b10]
"""
SHOW = """Package: tree
Version: 2.2.1-1
Installed-Size: 169
Description: displays an indented directory tree, in color
 Tree is a recursive directory listing command.
 .
 Second paragraph.
Homepage: http://oldmanprogrammer.net/
Section: utils
Size: 57900

Package: tree
Version: 2.1.0-1
"""


class Parsers(unittest.TestCase):
    def test_dashboard_rates_need_two_samples(self):
        first, sample = parse.dashboard(
            DASHBOARD.format(busy=1000, idle=9000, rx=2991), None, 10.0
        )
        self.assertIsNone(first["cpu"])
        self.assertEqual(first["cpuText"], "—")
        self.assertEqual(first["kernel"], "6.1.0-50-arm64")
        self.assertEqual(first["memoryDetail"], "152 MiB of 1.9 GiB")
        self.assertEqual(first["uptime"], "1m")
        second, _ = parse.dashboard(
            DASHBOARD.format(busy=1100, idle=9300, rx=2991 + 4096), sample, 12.0
        )
        # 400 ticks passed, 300 of them idle
        self.assertAlmostEqual(second["cpu"], 25.0)
        self.assertEqual(second["down"], "2.0 KiB/s")

    def test_invalid_dashboard_totals(self):
        good = DASHBOARD.format(busy=1, idle=2, rx=3)
        for bad in (good.replace("2029188", "0"), good.replace("2040373248", "0"),
                    good.replace("1744437248", "-1")):
            with self.assertRaises(ValueError):
                parse.dashboard(bad)

    def test_dashboard_rejects_a_short_reply(self):
        with self.assertRaises(KeyError):
            parse.dashboard("[uptime]\n1 1\n")

    def test_processes(self):
        rows = parse.rows("processes", PS)
        self.assertEqual([r["command"] for r in rows], ["manager", "busybox"])
        self.assertEqual(rows[0]["elapsed"], 93784)
        self.assertEqual(rows[0]["elapsedText"], "1d 2h")
        self.assertEqual(rows[1]["elapsedText"], "9s")
        self.assertEqual(rows[0]["memoryText"], "11.2 MiB")

    def test_storage_marks_temporary_filesystems(self):
        root, dev = parse.rows("storage", DF)
        self.assertEqual(
            (root["mount"], root["percent"], root["virtual"]), ("/", 13, False)
        )
        self.assertEqual((root["size"], dev["used"]), ("2.0 GiB", "0 B"))
        self.assertTrue(dev["virtual"])

    def test_interfaces(self):
        lo, wlan = parse.rows("network", IP)
        self.assertTrue(lo["loopback"])
        self.assertEqual(wlan["addresses"], ["10.0.2.15/24"])
        self.assertEqual((wlan["received"], wlan["sent"]), ("2.0 KiB", "4.0 KiB"))
        self.assertEqual(wlan["mac"], "52:54:00:12:34:56")
        self.assertTrue(wlan["up"])

    def test_sockets(self):
        listen, peer, bare = parse.rows("sockets", SS)
        self.assertEqual((listen["port"], listen["process"]), ("8443", "manager"))
        self.assertTrue(listen["listening"])
        self.assertFalse(peer["listening"])
        self.assertEqual(
            (bare["address"], bare["port"], bare["process"]), ("[::]", "5353", "")
        )

    def test_firewall_names_numeric_protocols(self):
        head, lan = parse.rows("firewall", IPTABLES)
        self.assertEqual(
            (head["port"], head["source"], head["protocol"]),
            ("8443", "10.0.2.2", "tcp"),
        )
        self.assertEqual((lan["port"], lan["protocol"]), ("5353", "udp"))

    def test_accounts(self):
        users = parse.rows(
            "users",
            "root:x:0:0:root:/root:/bin/bash\nweb:x:1001:1001::/home/web:/bin/bash\n",
        )
        self.assertEqual(
            [(u["name"], u["system"]) for u in users], [("root", True), ("web", False)]
        )
        groups = parse.rows("groups", "adm:x:4:a,b\nweb:x:1001:\n")
        self.assertEqual(groups[0]["members"], "a, b")

    def test_activity_is_newest_first_and_keeps_notes(self):
        failed, note, install, _ = parse.rows("logs", AUDIT)
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["target"], "ghost")
        self.assertEqual(
            (note["action"], note["result"]),
            ("manager", "port cleanup example: exit status 1"),
        )
        self.assertEqual(
            (install["time"], install["target"]),
            ("2026-12-21 11:38:56", "busybox-static"),
        )

    def test_plan_separates_new_upgraded_and_removed(self):
        plan = parse.rows("plan-install", PLAN)
        self.assertEqual(
            [p["name"] for p in plan["install"]], ["nginx-common", "nginx"]
        )
        self.assertEqual(
            plan["upgrade"],
            [
                {
                    "name": "openssl",
                    "from": "3.5.5-1~deb13u2",
                    "version": "3.5.6-1~deb13u1",
                }
            ],
        )
        self.assertFalse(plan["essential"])
        removal = parse.rows("plan-remove", REMOVAL)
        self.assertEqual(
            removal["remove"], [{"name": "bash", "from": "", "version": "5.2.37-2+b10"}]
        )
        self.assertTrue(removal["essential"])

    def test_package_lists(self):
        self.assertEqual(
            parse.rows("installed", "apt\t3.0.4\tinstalled\nold\t1\tconfig-files\n"),
            [{"name": "apt", "version": "3.0.4", "summary": ""}],
        )
        self.assertEqual(
            parse.rows("search", "tree - shows a tree\n")[0]["summary"], "shows a tree"
        )
        self.assertEqual(parse.rows("updates", PLAN)[0]["name"], "openssl")
        self.assertEqual(parse.rows("holds", "a\n\nb\n"), ["a", "b"])

    def test_details_reads_the_first_record(self):
        item = parse.rows("show", SHOW)
        self.assertEqual(
            (item["version"], item["installedSize"], item["download"]),
            ("2.2.1-1", "169 KiB", "56.5 KiB"),
        )
        self.assertEqual(
            item["description"],
            "Tree is a recursive directory listing command.\n\nSecond paragraph.",
        )

    def test_unreadable_text_falls_back_to_raw(self):
        for action in (
            "processes",
            "storage",
            "sockets",
            "firewall",
            "network",
            "users",
            "show",
        ):
            self.assertIsNone(parse.rows(action, "something unexpected\n"), action)
        self.assertIsNone(parse.rows("repositories", "anything"))


class Demo(unittest.TestCase):
    def test_every_page_reads_the_sample_server(self):
        body = demo.DemoClient()
        body.request("create-user", "blog")
        body.request("hold", "mosquitto")
        for action in (
            "processes",
            "storage",
            "network",
            "sockets",
            "firewall",
            "users",
            "groups",
            "logs",
            "installed",
            "updates",
            "holds",
        ):
            self.assertTrue(parse.rows(action, body.request(action)["output"]), action)
        stats, _ = parse.dashboard(body.request("dashboard")["output"])
        self.assertEqual(stats["kernel"], "4.14.186")
        missing = body.request("plan-install", "nope")
        self.assertEqual(missing["error"], "exit status 100")
        self.assertIn("Unable to locate package nope", missing["output"])

    def test_manual_port_rules_are_independent_of_services(self):
        body = demo.DemoClient()
        self.assertIn(
            "nginx.service",
            {unit["name"] for unit in body.request("services")["services"]},
        )
        self.assertFalse(body.request("firewall-close", "tcp/8080")["error"])
        self.assertNotIn("dpt:8080", body.request("firewall")["output"])
        self.assertFalse(body.request("firewall-open", "tcp/8080")["error"])
        self.assertIn("dpt:8080", body.request("firewall")["output"])


@unittest.skipUnless(console, "PySide6 is not installed")
class Helpers(unittest.TestCase):
    def test_bad_poll_then_good_poll(self):
        from unittest.mock import Mock

        good = DASHBOARD.format(busy=1, idle=2, rx=3)
        client = Mock(address="192.168.1.10")
        client.request.side_effect = [
            {"output": good.replace("2040373248", "0")},
            {"output": good.replace("98.42", "inf")},
            {"output": good},
        ]
        head = console.Head([client])
        replies = []
        head.reply.connect(lambda host, tag, action, data: replies.append(data))
        with patch.object(console.threading.Thread, "start"):
            lane = head.lane(0, "read")
            for _ in range(3):
                head.submit(0, "dashboard", "", "poll")
                lane.tasks.get_nowait()()
        self.assertEqual([r["ok"] for r in replies], [False, False, True])
        for reply in replies[:2]:
            self.assertIsNone(reply["stats"])
            self.assertTrue(reply["error"])
        self.assertEqual(replies[-1]["stats"]["address"], client.address)

    def test_polling_reuses_workers_per_body_and_queue(self):
        head = console.Head([])
        with patch.object(console.threading.Thread, "start") as start:
            for _ in range(30):
                head.lane(0, "read")
            self.assertEqual(start.call_count, 1)
            head.lane(0, "change")
            head.lane(1, "read")
            self.assertEqual(start.call_count, 3)

    def test_brief_prefers_the_tool_message(self):
        self.assertEqual(
            console.brief(
                "exit status 100", "Reading...\nE: Unable to locate package x\n"
            ),
            "Unable to locate package x",
        )
        self.assertEqual(
            console.brief("exit status 9", "useradd: user 'a' already exists\n"),
            "useradd: user 'a' already exists",
        )
        self.assertEqual(console.brief("unknown service", ""), "Unknown service")
        self.assertEqual(console.brief("exit status 1", ""), "Exit status 1")

    def test_explain(self):
        self.assertIn(
            "refused", console.explain(ConnectionRefusedError(), "10.0.0.2", False)
        )
        self.assertIn(
            "may still be running", console.explain(TimeoutError(), "10.0.0.2", True)
        )
        self.assertNotIn(
            "may still", console.explain(TimeoutError(), "10.0.0.2", False)
        )
        self.assertIn(
            "SSH",
            console.explain(ConnectionError("SSH unavailable"), "10.0.0.2", False),
        )

    def test_title(self):
        self.assertEqual(
            console.title(Path("/x/servers/head-624f9cff030b"), {}), "Body 624f9c"
        )
        self.assertEqual(console.title(Path("/x/vm-atlas/profile"), {}), "Atlas")
        self.assertEqual(
            console.title(Path("/x/vm-atlas/profile"), {"name": " Garage "}), "Garage"
        )

    def test_a_bad_profile_is_listed_not_fatal(self):
        clients, profiles = console.load([Path("/nonexistent/profile")])
        self.assertEqual(clients, [None])
        self.assertTrue(profiles[0]["error"])


if __name__ == "__main__":
    unittest.main()

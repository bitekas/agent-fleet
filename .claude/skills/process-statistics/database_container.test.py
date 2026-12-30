#!/usr/bin/env python3
"""Regression guard for database_container.py.

HERMETIC. Fake stands in for Incus, the container and the MySQL in it: a function in this process that takes the place of
database_container.incus(), so no case can reach a container of this machine. It knows only the commands the script gives
and refuses every other one. The two cases about incus() itself put a small program named `incus` first on PATH.

EVERY RULE HAS A CASE THAT FAILS WITHOUT IT. check is shown one wrong thing after another (WRONG): each must be found, and
the same container without it must pass. setup is cut before and after every single command it gives, and the next one must
bring about the very state an uncut one does. `page` is tried in the same two ways (WRONG_WITH_THE_PAGE).

WHAT THIS CANNOT SAY: whether Incus, systemd and MySQL behave as Fake does, above all that `security.uid` closes the server's
root and that nothing listens. technical/database-container.md says how both are tried on a real container.

Run: python3 .claude/skills/process-statistics/database_container.test.py [-k <name>]
"""
import base64
import contextlib
import copy
import hashlib
import io
import json
import os
import re
import shlex
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(os.path.realpath(__file__)).parent
sys.path.insert(0, str(HERE))
import database_container as dc  # noqa: E402
from fleetlib import EnvironmentFault, _testkit  # noqa: E402

MYSQL_FILE, JOURNAL_FILE, APT_FILE, UPDATES_FILE = dc.FILES
TIMER_FILE = "/etc/systemd/system/security-updates.timer"
PAGE_UNIT, _, PAGE_UPDATES = dc.PAGE_FILES
NOW = int(time.time())
CHANGES = ("init", "config", "start", "stop", "delete")


class Cut(BaseException):
    """The script was killed here."""


class Fake:
    """What there is of containers, and what each command does to it."""

    def __init__(self):
        self.box, self.calls, self.cut = {}, [], None

    def __call__(self, *args, text=None, what=None):
        self.calls.append(args)
        n = len(self.calls)
        if self.cut == (n, "before"):
            raise Cut
        said = getattr(self, args[0])(*args[1:], **({"text": text} if text is not None else {})) or ""
        if self.cut == (n, "after"):
            raise Cut
        return said

    def list(self, *_):
        return json.dumps([{**{k: c[k] for k in ("name", "status", "config", "devices")}, "state": {"memory": {"usage": 300 * 1024 ** 2}},
                            "expanded_devices": {"eth0": {"type": "nic"}, "root": {"type": "disk", "path": "/"}, **c["devices"]}}
                           for c in self.box.values()])

    def init(self, image, name, *settings):
        assert name not in self.box and image == dc.IMAGE
        self.box[name] = {"name": name, "status": "Stopped", "config": dict(s.split("=", 1) for s in settings[1::2]), "devices": {},
                          "files": {}, "package": "", "users": {"root": "0"}, "read": None, "rights": set(), "accounts": {},
                          "listens": ["127.0.0.54:53", "[::1]:53"], "tailscale": None, "bytes": 11 * 1024 ** 2, "started": 0, "up": False,
                          "timer": None, "updated": None, "mirrors": True, "program": {}, "shown": "", "page": None, "page_at_start": False, "network": False, "page_state": "empty",
                          "dead": False, "page_dead": False, "read_later": False}      # a proxy: its socket file is there and nobody answers

    def config(self, verb, *args):
        if verb == "set":
            self.box[args[0]]["config"].update(s.split("=", 1) for s in args[1:])
            return
        if verb == "unset":
            self.box[args[0]]["config"].pop(args[1], None)
            return
        action, name, device, *rest = args
        path = Path(self.box[name]["devices"].get(device, {}).get("listen", "unix:/nowhere/x").removeprefix("unix:"))
        if action == "remove":
            del self.box[name]["devices"][device]
            path.unlink(missing_ok=True)
            return
        assert (verb, action) == ("device", "add") and device not in self.box[name]["devices"]
        self.box[name]["devices"][device] = {"type": rest[0], **dict(s.split("=", 1) for s in rest[1:])}
        if rest[0] == "disk":
            self.box[name]["shown"] = str(os.stat(self.box[name]["devices"][device]["source"]).st_ino)
            return
        path = Path(self.box[name]["devices"][device]["listen"].removeprefix("unix:"))
        path.unlink(missing_ok=True)
        self.box[name]["page_dead" if device == dc.PAGE else "dead"] = False
        os.mknod(path, 0o600 | stat.S_IFSOCK)

    def start(self, name):
        c = self.box[name]
        assert c["status"] == "Stopped"
        c.update(status="Running", started=c["started"] + 1)
        if c["package"]:
            self.server_starts(c)

    def stop(self, name):
        self.box[name].update(status="Stopped", up=False)

    def delete(self, force, name):
        assert force == "--force"
        for d in list(self.box[name]["devices"]):
            self.config("device", "remove", name, d)
        del self.box[name]

    def server_starts(self, c):
        c.update(up=True, read=c["files"].get(MYSQL_FILE))

    def exec(self, name, dashes, program, *args, text=None):
        c = self.box[name]
        assert dashes == "--" and c["status"] == "Running", "the container does not run"
        if program == "mysql":
            assert c["up"], "the server does not run"
            return "" if args == ("-e", "SELECT 1") else self.mysql(c, text)
        if program == "ss":
            return "".join(f"LISTEN 0 4096 {where} 0.0.0.0:* {whose}\n" for where, _, whose in (x.partition(" ") for x in c["listens"]))
        if (program, *args) == ("tailscale", "serve", "status", "--json"):
            return json.dumps(c["tailscale"])
        if program == "getent" or (program, *args[:1]) == ("systemctl", "is-active"):
            return "up"
        if program == "systemctl" and args[0] == "show":
            return "yes\n\nyes\n" if "NoNewPrivileges=yes\nPrivateNetwork=yes\n" in c["files"].get(dc.WALLS, "") and not c["read_later"] else "no\n\nno\n"
        if program == "systemctl":
            if args[1] == "mysql" and (args[0] == "restart" or not c["up"]):
                self.server_starts(c)
            return ""
        assert program == "sh", program
        script = args[1]
        if script == dc.PACKAGES:
            c.update(package="install ok installed")
            c["accounts"] = {"root": ("root", "localhost", "auth_socket", "N"),
                             "mysql.sys": ("mysql.sys", "localhost", "caching_sha2_password", "Y")}
            return self.server_starts(c)
        if script.startswith("systemctl show --property MainPID --value tailscaled "):
            return "0\n" if c["tailscale"] is None else "77\n"
        if script.startswith("systemctl is-active mysql"):
            return "active\n" if c["up"] else "failed\n"
        if script.startswith("systemctl is-active security-updates.timer"):
            return "active\nenabled\n" if c["timer"] else "inactive\ndisabled\n"
        if script.startswith("systemctl start security-updates.service"):
            if c["mirrors"]:
                c["updated"] = NOW
                self.server_starts(c)
            return ""
        if script.startswith("systemctl daemon-reload"):
            if "enable -q security-updates.timer" in script and "restart security-updates.timer" in script:
                c["timer"] = c["files"][TIMER_FILE]
            if f"enable -q {dc.PAGE} " in script:
                c["page_at_start"] = True
                assert script.endswith(f"systemctl start {dc.PAGE}")
                if not c["page"]:      # what runs is what was there when it started
                    c["page"] = (dict(c["program"]), c["files"].get(PAGE_UNIT), dc.PAGE_USER in c["users"], copy.deepcopy(c["devices"].get(dc.GIVEN)))
            return ""
        if script.startswith(f"systemctl stop {dc.PAGE}"):
            c["page"] = None
            return ""
        if script == dc.PAGE_PACKAGES:
            return ""
        if script.startswith(f"cd {dc.PROGRAM} "):
            return "".join(f"{digest}  ./{path}\n" for path, digest in c["program"].items())
        if script.startswith(f"rm -rf {dc.PROGRAM}.new"):
            with tarfile.open(fileobj=io.BytesIO(base64.b64decode(text))) as tar:
                c["program"] = {m.name: hashlib.sha256(tar.extractfile(m).read()).hexdigest() for m in tar.getmembers()}
            return ""
        if script.startswith("stat -c %i"):
            return c["shown"] if dc.GIVEN in c["devices"] else ""
        if script.startswith(f"systemctl is-enabled {dc.PAGE}"):
            return "enabled\n" if c["page_at_start"] else "disabled\n"
        if script.startswith(f"systemctl disable -q --now {dc.PAGE}"):
            c.update(program={}, page=None, page_at_start=False)
            c["users"].pop(dc.PAGE_USER, None)
            for path in dc.PAGE_FILES:
                assert path in script
                c["files"].pop(path, None)
            return ""
        if script.startswith("stat "):
            return f"{c['updated']}\n" if c["updated"] else ""
        if script.startswith("dpkg-query"):
            return c["package"]
        if script.startswith("cat "):
            return c["files"].get(script.split()[1], "")
        if script.startswith("mkdir "):
            c["files"][script.split()[-1]] = text
            return ""
        assert "useradd" in script, script
        c["users"].update({dc.PAGE_USER: dc.PAGE_UID} if dc.PAGE_USER in script else {dc.USER: dc.UID})
        return ""

    def mysql(self, c, text):
        if text.startswith("CREATE USER"):
            c["accounts"][dc.USER] = (dc.USER, "localhost", "auth_socket", "N")
        elif text.startswith("REVOKE"):
            c["rights"] = set(dc.RIGHTS)
        elif text.startswith("SHOW GRANTS"):
            return "".join(r + "\n" for r in sorted(c["rights"]))
        elif text.startswith("SELECT @@skip_networking"):
            read = c["read"] or ""
            says = {"skip_networking": int("skip_networking = ON" in read), "log_bin": int("disable_log_bin" not in read),
                    "innodb_file_per_table": int("innodb_file_per_table = OFF" not in read), "innodb_data_file_path": int("ibdata1:12M:autoextend:max:" in read),
                    "innodb_use_native_aio": int("innodb_use_native_aio = OFF" not in read), "tmpdir": "/var/tmp" if "tmpdir = /var/tmp" in read else "/tmp",
                    "temptable_max_ram": 64 * 1024 ** 2 if "temptable_max_ram = 64M" in read else 2844720045,
                    "max_execution_time": 30000 if "max_execution_time = 30000" in read else 0}
            return "\t".join(str(says[asked]) for asked in re.findall(r"@@(\w+)", text)) + "\n"      # a setting nobody asks for is not in the answer
        elif text.startswith("SELECT (total_extents"):
            return f"{c['bytes']}\n"
        elif text.startswith("SELECT user"):
            return "".join("\t".join(a) + "\n" for a in c["accounts"].values())
        elif text.startswith("SELECT VERSION"):
            return "8.4.0\n"
        else:
            raise AssertionError(text)
        return ""

    def health(self, box):
        """What the page would say, or None. It has to run, as the unit says and as its own user, and the socket has to lead there."""
        c, d = self.box[box.name], self.box[box.name]["devices"].get(dc.PAGE)
        if not d or c["page_dead"] or not c["page"] or not c["page"][2] or d["connect"] != f"unix:{dc.PAGE_SOCKET}" or not box.page_socket.exists():
            return None
        return {"network": c["network"], "state": c["page_state"], "until": "2027-03-16 17:10:00"}

    def open_server(self, connection):
        """As the proxy does it: the server sees the operating system user that `security.uid` names, the root without it."""
        c, d = next((c, d) for c in self.box.values() for d in c["devices"].values() if d["listen"] == f"unix:{connection['socket']}")
        peer = next((name for name, uid in c["users"].items() if uid == d.get("security.uid", "0")), "nobody")
        account = c["accounts"].get(connection["user"])
        if not account or account[2:] != ("auth_socket", "N") or account[0] != peer:
            e = EnvironmentFault("refused")
            e.number = 1698
            raise e
        return io.StringIO()


class Case(_testkit.IsolatedTest):
    def setUp(self):
        super().setUp()
        self.claims = self.tmp / "claims"
        self.claims.mkdir(mode=0o700)
        os.environ["FLEET_HOST_CONFIG"] = str(_testkit.write_json(self.tmp / "host.json", {
            "schema": 1, "agents_root": str(self.tmp / "agents"), "fleet_checkout": str(_testkit.REPO), "claims_dir": str(self.claims)}))
        self.fake = Fake()
        self.put(dc, "incus", self.fake)
        self.put(dc, "answers", lambda path: path.exists() and not any(c["dead"] for c in self.fake.box.values()))
        self.put(dc, "health", self.fake.health)
        self.put(dc, "open_way", lambda path: dc.private(path, stat.S_ISSOCK, 0o600) and not any(c["page_dead"] for c in self.fake.box.values()))
        self.put(dc, "WAIT_SECS", 0)
        sys.modules["store_mysql"] = types.SimpleNamespace(open_server=self.fake.open_server)
        self.addCleanup(sys.modules.pop, "store_mysql", None)
        self.folder = self.claims / "process-statistics" / "mysql"
        self.page_folder = self.claims / "process-statistics" / "aaaaaaaa.page"

    def put(self, where, name, value):
        self.addCleanup(setattr, where, name, getattr(where, name))
        setattr(where, name, value)

    def do(self, *argv, code=0):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            got = dc.main([str(a) for a in argv])
        self.assertEqual(got, code, out.getvalue())
        return out.getvalue()

    def box(self):
        return self.fake.box[dc.NAME]

    def state(self):
        """The container without how often it was started, and the files on the host."""
        return ({k: v for k, v in self.box().items() if k != "started"},
                {p.name: (stat.S_IMODE(p.lstat().st_mode), p.read_text() if p.is_file() else None) for p in self.folder.iterdir()})


class Setup(Case):
    def test_from_nothing(self):
        said = self.do("setup")
        self.assertIn("OK: fleet-statistics-db runs MySQL 8.4.0 with 300 MB", said)
        self.assertIn(f"move --to mysql --connection {self.folder}/connection.json", said)
        c = self.box()
        self.assertEqual(c["config"], {dc.MARK: str(self.folder), **dc.SETTINGS, dc.HOUR: "1"})
        self.assertEqual(c["files"], {**dc.FILES, TIMER_FILE: dc.TIMER % 1})
        self.assertEqual((c["timer"], c["updated"]), (dc.TIMER % 1, NOW))
        self.assertEqual(c["devices"][dc.DEVICE]["security.uid"], dc.UID)
        self.assertEqual(json.loads((self.folder / "connection.json").read_text()),
                         {"kind": "mysql", "socket": f"{self.folder}/mysql.sock", "user": "process_statistics"})
        for path, mode in ((self.folder, 0o700), (self.folder / "connection.json", 0o600), (self.folder / "mysql.sock", 0o600)):
            self.assertEqual(stat.S_IMODE(path.lstat().st_mode), mode, path)

    def test_the_settings_are_there_before_the_server_first_starts(self):
        """The size of its tablespace is fixed then."""
        self.do("setup")
        scripts = [c[-1] for c in self.fake.calls if c[:1] == ("exec",)]
        self.assertLess(next(i for i, s in enumerate(scripts) if s.startswith("mkdir") and MYSQL_FILE in s), scripts.index(dc.PACKAGES))

    def test_a_second_one_changes_nothing(self):
        self.do("setup")
        before, self.fake.calls = copy.deepcopy(self.state()), []
        self.do("setup")
        self.assertEqual(self.state(), before)
        self.assertEqual(self.box()["started"], 1)
        self.assertEqual([c for c in self.fake.calls if c[0] in CHANGES or c[-2:] == ("restart", "mysql") or c[-1].startswith("systemctl start") or dc.PACKAGES in c], [])

    def test_the_next_one_finishes_what_was_cut_anywhere(self):
        self.do("setup")
        whole, commands = copy.deepcopy(self.state()), len(self.fake.calls)
        self.assertGreater(commands, 20)
        for n in range(1, commands + 1):
            for when in ("before", "after"):
                self.do("remove")
                self.assertEqual((self.fake.box, self.folder.exists()), ({}, False))
                self.fake.calls, self.fake.cut = [], (n, when)
                with self.subTest(cut=n, when=when):
                    with self.assertRaises(Cut):
                        self.do("setup")
                    self.fake.cut = None
                    self.do("setup")
                    self.assertEqual(self.state(), whole)
                self.fake.cut = None

    def test_it_repairs_everything_check_finds(self):
        for name, (plant, _) in WRONG.items():
            if name not in PERSONS:
                with self.subTest(name):
                    self.do("setup")
                    plant(self)
                    self.do("check", code=1)
                    self.do("setup")
                    self.do("remove")

    def test_a_setting_that_applies_at_the_start_starts_it_again(self):
        self.do("setup")
        self.box()["config"]["security.nesting"] = "false"
        self.do("setup")
        self.assertEqual((self.box()["started"], self.box()["config"]["security.nesting"]), (2, "true"))
        self.box()["config"]["limits.processes"] = "9"
        self.do("setup")
        self.assertEqual((self.box()["started"], self.box()["config"]["limits.processes"]), (2, "500"))

    def test_a_socket_nobody_answers_at_is_made_anew(self):
        self.do("setup")
        self.box()["dead"], self.fake.calls = True, []
        self.do("setup")
        self.assertEqual([c[2] for c in self.fake.calls if c[:2] == ("config", "device")], ["remove", "add"])

    def test_the_hour_of_the_updates_stays_until_somebody_names_another(self):
        for asked, is_at in (("--update-hour", "4"), 4), ((), 4), (("--update-hour", "0"), 0), ((), 0):
            with self.subTest(asked=asked):
                self.do("setup", *asked)
                self.assertEqual((self.box()["config"][dc.HOUR], self.box()["timer"]), (str(is_at), dc.TIMER % is_at))

    def test_updates_that_do_not_come_in(self):
        self.do("setup")
        self.box().update(updated=NOW - 15 * 86400, mirrors=False)
        for mode in ("setup", "check"):
            said = self.do(mode, code=1)
            self.assertIn("-- journalctl -u security-updates -n 60", said)
            self.assertNotIn("installed the security updates", said)
        self.box()["mirrors"] = True
        self.do("setup")

    def test_a_path_too_long_for_a_socket(self):
        room = 107 - len(f"{self.tmp}//mysql.sock")
        self.assertIn("more than 107 bytes", self.do("setup", "--folder", self.tmp / ("x" * (room + 1)), code=2))
        self.assertEqual(self.fake.box, {})
        self.do("setup", "--folder", self.tmp / ("x" * room))

    def test_only_one_run_at_a_time(self):
        self.do("setup")
        with dc.alone(types.SimpleNamespace(folder=self.folder, name="x")):
            for mode in ("setup", "remove"):
                self.assertIn("another run", self.do(mode, code=2))
            self.do("check")
        self.do("setup")


WAY_IN = {"TCP": {"443": {"HTTPS": True}}, "Web": {"page.example:443": {"Handlers": {"/": {"Proxy": "unix:/run/statistics-page/page.sock"}}}}}
OF_TAILSCALE = 'users:(("tailscaled",pid=77,fd=9))'


def own_tailscale(t, *listens, **more):
    """A person gave the container a Tailscale of its own."""
    t.box().update(tailscale=WAY_IN | more)
    t.box()["listens"] += [f"192.0.2.9%tailscale0:443 {OF_TAILSCALE}", f"[2001:db8::9]%tailscale0:443 {OF_TAILSCALE}", *listens]


def lead_elsewhere(t):
    """A person gave the device another path: the socket is there now."""
    (t.folder / "mysql.sock").rename(t.tmp / "mysql.sock")
    t.box()["devices"][dc.DEVICE]["listen"] = f"unix:{t.tmp}/mysql.sock"


# What check has to find: how it is planted, and what the line must say.
WRONG = {
    "our device leads elsewhere": (lead_elsewhere, "its device statistics is not as it should be: run `setup`"),
    "not running": (lambda t: t.fake.stop(dc.NAME), "is Stopped"),
    "not ours": (lambda t: t.box()["config"].pop(dc.MARK), "was not made by this script"),
    "a device": (lambda t: t.box()["devices"].update(home={"type": "disk", "path": "/home", "source": "/home"}), "did not give it: home"),
    "privileged": (lambda t: t.box()["config"].update({"security.privileged": "true"}), "security.privileged is 'true' and not 'false'"),
    "our device": (lambda t: t.box()["devices"][dc.DEVICE].update(mode="0666"), "its device statistics is not"),
    "listens": (lambda t: t.box()["listens"].append("*:3306"), "listens on *:3306"),
    "listens on its address": (lambda t: t.box()["listens"].__setitem__(0, "192.0.2.7:33060"), "listens on 192.0.2.7:33060"),
    "listens on every IPv6 address": (lambda t: t.box()["listens"].append("[::]:3306"), "listens on [::]:3306"),
    "listens in the network of a Tailscale that isn't there": (lambda t: t.box()["listens"].append(f"192.0.2.9%tailscale0:443 {OF_TAILSCALE}"), "listens on 192.0.2.9%tailscale0:443"),
    "listens beside its Tailscale": (lambda t: own_tailscale(t, '192.0.2.7:3306 users:(("mysqld",pid=5,fd=9))'), "listens on 192.0.2.7:3306"),
    "another program in the network of its Tailscale": (lambda t: own_tailscale(t, '192.0.2.9%tailscale0:3306 users:(("tailscaled",pid=5,fd=9))'), "listens on 192.0.2.9%tailscale0:3306"),
    "its Tailscale in another network": (lambda t: own_tailscale(t, f"192.0.2.7%eth0:443 {OF_TAILSCALE}"), "listens on 192.0.2.7%eth0:443"),
    "its Tailscale lets the internet in": (lambda t: own_tailscale(t, AllowFunnel={"page.example:443": True}), "lets the internet in"),
    **{f"its Tailscale brings out {name}": (lambda t, more=more: own_tailscale(t, **more), f"something else than the page, {[*more][-1]} ") for name, more in {
        "a folder": {"Web": {"page.example:443": {"Handlers": {"/": {"Path": "/srv"}}}}},
        "a folder beside the page": {"Web": {"page.example:443": {"Handlers": {**WAY_IN["Web"]["page.example:443"]["Handlers"], "/more": {"Path": "/srv"}}}}},
        "nobody knows what": {"Web": {"page.example:443": {}}},
        "a port": {"TCP": {"3306": {"TCPForward": "127.0.0.1:3306"}}},
        "a port without TLS": {"TCP": {"80": {"HTTP": True}}},
        "something as long as a command runs": {"Foreground": {"a1": WAY_IN | {"AllowFunnel": {"page.example:443": True}}}},
        "a service": {"Services": {"svc:db": {"TCP": {"3306": {"TCPForward": "127.0.0.1:3306"}}}}},
        "what only a later one can": {"Later": {"a": 1}}}.items()},
    "server file": (lambda t: t.box()["files"].update({MYSQL_FILE: "[mysqld]\n"}), f"{MYSQL_FILE} in it"),
    "journal file": (lambda t: t.box()["files"].pop(JOURNAL_FILE), f"{JOURNAL_FILE} in it"),
    "apt file": (lambda t: t.box()["files"].pop(APT_FILE), f"{APT_FILE} in it"),
    "updates file": (lambda t: t.box()["files"].update({UPDATES_FILE: "[Service]\n"}), f"{UPDATES_FILE} in it"),
    "a timer at another hour than its setting": (lambda t: t.box()["files"].update({TIMER_FILE: dc.TIMER % 2}), f"{TIMER_FILE} in it"),
    "an hour there is not": (lambda t: t.box()["config"].update({dc.HOUR: "24"}), "update-hour is '24' and not '1'"),
    "the timer is off": (lambda t: t.box().update(timer=None), "their timer is off"),
    "no updates ever": (lambda t: t.box().update(updated=None), "its security updates were never all in: run `setup`"),
    "too long without updates": (lambda t: t.box().update(updated=NOW - dc.LATE_DAYS * 86400 - 1), "the last day on which every security update was in is"),
    "updates from the future": (lambda t: t.box().update(updated=NOW + 86400), "the last day on which every security update was in is"),
    "the server is down": (lambda t: t.box().update(up=False), "the server in it does not run"),
    "a server that never read its file": (lambda t: t.box().update(read="old"), "does not run with our settings"),
    "a server that sorts in memory": (lambda t: t.box().update(read=t.box()["read"].replace("tmpdir = /var/tmp", "")), "does not run with our settings"),
    "a server whose temporary tables have the host's limit": (lambda t: t.box().update(read=t.box()["read"].replace("temptable_max_ram = 64M", "")),
                                                              "does not run with our settings"),
    "a server that lets a query go on for ever": (lambda t: t.box().update(read=t.box()["read"].replace("max_execution_time = 30000", "")),
                                                  "does not run with our settings"),
    "a server that takes places from the others": (lambda t: t.box().update(read=t.box()["read"].replace("innodb_use_native_aio = OFF", "")),
                                                   "does not run with our settings"),
    "full": (lambda t: t.box().update(bytes=int(dc.LARGEST * 0.81)), "3317 of 4096 MB. Once they are full"),
    "no account": (lambda t: t.box()["accounts"].pop(dc.USER), "the account process_statistics is not"),
    "an account with a password": (lambda t: t.box()["accounts"].update({dc.USER: (dc.USER, "localhost", "caching_sha2_password", "N")}),
                                   "the account process_statistics is not"),
    "more rights": (lambda t: t.box()["rights"].add("GRANT SELECT ON `mysql`.* TO `process_statistics`@`localhost`"), "other rights"),
    "fewer rights": (lambda t: t.box()["rights"].pop(), "other rights"),
    "no socket": (lambda t: (t.folder / "mysql.sock").unlink(), "mysql.sock is not there with mode 600"),
    "a folder for all": (lambda t: t.folder.chmod(0o755), "mysql is not there with mode 700"),
    "a socket for all": (lambda t: (t.folder / "mysql.sock").chmod(0o666), "mysql.sock is not there with mode 600"),
    "a connection to elsewhere": (lambda t: (t.folder / "connection.json").write_text('{"kind": "mysql", "socket": "/elsewhere"}\n'),
                                  "connection.json does not lead to this server"),
    "a connection for all": (lambda t: (t.folder / "connection.json").chmod(0o644), "connection.json is not there with mode 600"),
    "no connection file": (lambda t: (t.folder / "connection.json").unlink(), "connection.json is not there with mode 600"),
    "nobody at the socket": (lambda t: t.box().update(dead=True), "nobody answers at"),
    "our user is another one": (lambda t: t.box()["users"].update({dc.USER: "3306"}), "does not get in"),
    "the server's root is open": (lambda t: t.box()["devices"][dc.DEVICE].pop("security.uid"), "does not get in"),
    **{f"the setting {k}": (lambda t, k=k: t.box()["config"].pop(k), f"{k} is None") for k in (*dc.SETTINGS, dc.HOUR)},
}
# setup does not undo these
PERSONS = ("not ours", "a device", "listens", "listens on its address", "listens on every IPv6 address", "full", *(name for name in WRONG if "Tailscale" in name))


class Updates(Case):
    """The unit's own lines, run in order as systemd does, with programs of ours in the place of apt-get, dpkg and systemctl."""
    ALL_IN = "0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded."
    POCKET = "echo ' 500 http://security.ubuntu.com/ubuntu resolute-security/main amd64 Packages'"

    def run_unit(self, **says):
        """`says` is a shell line per program: apt_get, apt_cache, dpkg, dpkg_query, systemctl. The answer: what ran, and whether the day was written down."""
        tools, done, log = self.tmp / "tools", self.tmp / "done", self.tmp / "log"
        tools.mkdir(exist_ok=True)
        done.unlink(missing_ok=True)
        log.write_text("")
        says = {"apt_cache": self.POCKET, **says}
        for name in ("apt-get", "apt-cache", "dpkg", "dpkg-query", "systemctl"):
            (tools / name).write_text(f"#!/bin/sh\necho {name} \"$@\" >>{log}\n{says.get(name.replace('-', '_'), ':')}\n")
            (tools / name).chmod(0o755)
        for line in dc.FILES[UPDATES_FILE].splitlines():
            if line.startswith("ExecStart="):
                command = line.removeprefix("ExecStart=").replace(dc.UPDATED, str(done))
                for tool in tools.iterdir():        # wherever it stands in the line: the machine's own one must never run
                    command = command.replace(f"/usr/bin/{tool.name} ", f"{tool} ")
                argv = [w.replace("$$", "$") for w in shlex.split(command.removeprefix("-"))]
                code = subprocess.run(argv, env={"PATH": f"{tools}:/usr/bin:/bin"}, capture_output=True).returncode
                if code and not command.startswith("-"):
                    break
        return log.read_text(), done.exists()

    def test_the_day_is_written_down_only_when_everything_is_in(self):
        simulated = 'case "$*" in *-s*) %s;; esac'
        ran, done = self.run_unit(apt_get=simulated % f"echo '{self.ALL_IN}'")
        self.assertTrue(done)
        self.assertLess(ran.index("--with-new-pkgs upgrade"), ran.index("systemctl restart mysql"))
        for name, says in {
            "one is kept back": {"apt_get": simulated % "echo '0 upgraded, 0 newly installed, 0 to remove and 1 not upgraded.'"},
            "one is on hold": {"apt_get": simulated % "echo '1 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.'"},
            "ten are left": {"apt_get": simulated % "echo '10 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.'"},
            "apt says nothing": {},
            "apt fails at the end": {"apt_get": simulated % "exit 100"},
            "no package server": {"apt_get": f'case "$*" in *update) exit 100;; esac; echo "{self.ALL_IN}"'},
            "the upgrade fails": {"apt_get": 'case "$*" in *upgrade) test "$1" = -s || exit 100;; esac; '
                                             'echo "1 upgraded, 0 newly installed, 0 to remove and 0 not upgraded."'},
            "the security pocket is shut out": {"apt_get": f"echo '{self.ALL_IN}'", "apt_cache": self.POCKET.replace(" 500 ", " -1 ")},
            "there is no security pocket": {"apt_get": f"echo '{self.ALL_IN}'", "apt_cache": self.POCKET.replace("resolute-security", "resolute")},
            "one is half installed": {"apt_get": f"echo '{self.ALL_IN}'", "dpkg": 'test "$1" != --audit || echo "libssl3t64 is half configured"'},
            "dpkg cannot say": {"apt_get": f"echo '{self.ALL_IN}'", "dpkg": 'test "$1" != --audit'},
            "the server does not start": {"apt_get": f"echo '{self.ALL_IN}'", "systemctl": "exit 1"},
        }.items():
            with self.subTest(name):
                ran, done = self.run_unit(**says)
                self.assertFalse(done)
                # What could come in is in, and the server has it, whatever is still missing.
                self.assertEqual("systemctl" in ran, name != "no package server", ran)

    def test_a_run_that_was_killed_is_finished_by_the_next(self):
        """dpkg cannot finish a package that is half installed, and apt does it only by name (tried in the container)."""
        half = "echo 'ok base-files'; echo 'reinstreq libssl3t64:amd64'; echo 'reinstreq openssl'"
        for left, named in (half, " libssl3t64:amd64 openssl"), ("echo 'ok base-files'", ""):
            with self.subTest(named=named):
                ran, done = self.run_unit(apt_get=f"echo '{self.ALL_IN}'", dpkg='test "$1" = --audit', dpkg_query=left)
                self.assertTrue(done)
                again = f"--reinstall -f install{named}\n"
                self.assertLess(ran.index("--configure -a"), ran.index(again))
                self.assertLess(ran.index(again), ran.index("--with-new-pkgs upgrade"))

    def test_installing_again_may_fail_when_everything_is_in_afterwards(self):
        ran, done = self.run_unit(apt_get=f'case "$*" in *--reinstall*) exit 100;; esac; echo "{self.ALL_IN}"')
        self.assertIn("--with-new-pkgs upgrade", ran)
        self.assertTrue(done)


class Check(Case):
    def test_it_finds_each_wrong_thing_and_changes_nothing(self):
        for name, (plant, says) in WRONG.items():
            with self.subTest(name):
                self.do("setup")
                self.do("check")        # the control
                plant(self)
                self.fake.calls, before = [], copy.deepcopy(self.fake.box)
                self.assertIn(says, self.do("check", code=1))
                self.assertEqual((self.fake.box, [c for c in self.fake.calls if c[0] in CHANGES]), (before, []))
                self.box()["config"][dc.MARK] = str(self.folder)
                self.do("remove")

    def test_a_tailscale_of_its_own_for_the_page_alone_is_right(self):
        self.do("setup")
        self.assertIn("nothing in it listens on a network", self.do("check"))
        nothing = {"Web": None, "TCP": None}
        for given in ({}, {"AllowFunnel": {"page.example:443": False}, "Foreground": {}}, nothing):      # the way in, and before anybody made it
            own_tailscale(self, **given)
            self.assertIn("nothing in it but its Tailscale, for the page alone, listens on a network", self.do("check"))
        self.do("setup")
        self.assertEqual(self.box()["tailscale"]["Web"], None, "setup leaves it alone")

    def test_an_account_that_anybody_gets_in_as(self):
        """Both at once cannot be planted in Fake, where one user connects: the server's root beside our account."""
        self.do("setup")
        real = self.fake.open_server
        sys.modules["store_mysql"].open_server = lambda c: io.StringIO() if c["user"] == "root" else real(c)
        self.assertIn("gets in as 'root' without a password", self.do("check", code=1))

    def test_a_login_that_could_not_be_tried_is_no_verdict(self):
        self.do("setup")
        real = self.fake.open_server

        def connect(c, number):
            if c["user"] != "root":
                return real(c)
            e = EnvironmentFault("the server went away")
            e.number = number
            raise e
        sys.modules["store_mysql"].open_server = lambda c: connect(c, 2013)
        self.assertIn("NO VERDICT: whether 'root' is closed could not be tried (2013)", self.do("check", code=3))
        sys.modules["store_mysql"].open_server = lambda c: connect(c, None)
        self.assertIn("NO VERDICT: the server went away", self.do("check", code=3))

    def test_nothing_there(self):
        self.assertIn("there is no container fleet-statistics-db", self.do("check", code=1))

    def test_a_longer_name_is_another_container(self):
        self.do("setup", "--name", f"{dc.NAME}-test", "--folder", self.tmp / "test")
        self.assertIn("there is no container", self.do("check", code=1))


class Folder(Case):
    """Which folder is the container's: a wrong answer deletes a server in use, or takes its socket away."""

    def setUp(self):
        super().setUp()
        self.own = self.tmp / "own"
        self.do("setup", "--folder", self.own)
        self.chosen = self.claims / "process-statistics" / "aaaaaaaa.database.json"
        self.chosen.parent.mkdir(exist_ok=True)
        self.chosen.write_text((self.own / "connection.json").read_text())

    def test_every_run_takes_the_one_it_was_made_with(self):
        self.assertIn(f"{self.own}/mysql.sock", self.do("check"))
        before = copy.deepcopy(self.fake.box)
        self.do("setup")
        self.assertEqual((self.fake.box, self.folder.exists()), (before, False))
        self.assertIn("still uses this server", self.do("remove", code=2))
        self.chosen.unlink()
        self.do("remove")
        self.assertEqual((self.fake.box, self.own.exists()), ({}, False))

    def test_another_one_is_refused(self):
        before = copy.deepcopy(self.fake.box)
        for mode, code in (("setup", 0), ("check", 0), ("remove", 2)):
            self.assertIn(f"has its folder at {self.own}: leave --folder out", self.do(mode, "--folder", self.folder, code=2))
            self.assertEqual((self.fake.box, self.folder.exists()), (before, False))
            self.assertNotIn("leave --folder out", self.do(mode, "--folder", self.own, code=code))     # the control

    def test_a_server_in_use_whose_socket_is_away_for_the_moment(self):
        """setup takes the device off and puts it on again, and it can be stopped between the two."""
        self.box()["dead"], n = True, len(self.fake.calls)
        self.do("setup")
        self.fake.cut = (next(i for i, c in enumerate(self.fake.calls[n:], 1) if c[:3] == ("config", "device", "remove")), "after")
        self.box()["dead"], self.fake.calls = True, []
        with self.assertRaises(Cut):
            self.do("setup")
        self.fake.cut = None
        self.assertEqual(self.box()["devices"], {})
        for flags in ((), ("--folder", self.own)):
            self.assertIn("still uses this server", self.do("remove", *flags, code=2))
        self.assertIn(dc.NAME, self.fake.box)

    def test_two_containers_do_not_share_one(self):
        before, files = copy.deepcopy(self.fake.box), sorted(self.own.iterdir())
        for mode in ("setup", "remove"):
            self.assertIn(f"{self.own} is the folder of the container {dc.NAME}", self.do(mode, "--name", "second", "--folder", self.own, code=2))
        self.assertEqual((self.fake.box, sorted(self.own.iterdir())), (before, files))
        self.do("setup", "--name", "second")
        self.assertEqual({n: c["config"][dc.MARK] for n, c in self.fake.box.items()}, {dc.NAME: str(self.own), "second": str(self.folder)})

    def test_one_that_was_made_while_this_run_waited_for_the_lock(self):
        real = dc.alone

        @contextlib.contextmanager
        def late(box):
            with real(box):
                self.fake.init(dc.IMAGE, "first", "-c", f"{dc.MARK}={self.folder}")
                yield
        self.put(dc, "alone", late)
        self.assertIn(f"{self.folder} is the folder of the container first", self.do("setup", "--name", "second", code=2))
        self.assertNotIn("second", self.fake.box)


class Remove(Case):
    def test_it_leaves_nothing(self):
        self.do("setup")
        self.do("remove")
        self.assertEqual((self.fake.box, self.folder.exists()), ({}, False))
        self.do("remove")       # and nothing to remove is no error

    def test_what_is_not_ours_stays(self):
        self.fake.init(dc.IMAGE, dc.NAME)
        before = copy.deepcopy(self.fake.box)
        for mode in ("remove", "setup"):
            self.assertIn("was not made by this script", self.do(mode, code=2))
        self.assertEqual((self.fake.box, self.folder.exists()), (before, False))

    def test_another_file_in_the_folder_stays(self):
        self.do("setup")
        (self.folder / "notes").write_text("mine\n")
        self.assertIn("it holds something else", self.do("remove"))
        self.assertEqual([p.name for p in self.folder.iterdir()], ["notes"])

    def test_refused_while_an_install_uses_it(self):
        self.do("setup")
        chosen = json.loads((self.folder / "connection.json").read_text())
        path = self.folder.parent / "aaaaaaaa.database.json"
        path.write_text(json.dumps({**chosen, "database": "process_statistics_aaaaaaaa"}))
        self.assertIn(f"still uses this server, says {path}", self.do("remove", code=2))
        path.write_text("{")
        self.assertIn("cannot be read", self.do("remove", code=2))
        self.assertIn(dc.NAME, self.fake.box)
        path.write_text(json.dumps({**chosen, "socket": "/elsewhere/mysql.sock"}))      # another server's
        self.do("remove")
        self.assertEqual(self.fake.box, {})


def another_folder(t):
    """Somebody deleted the folder, and the next command that needed one made it again: the container still shows the old one."""
    t.page_folder.rename(t.tmp / "old")
    t.page_folder.mkdir()


# What check has to find once there is a page: how it is planted, and what the line must say. `page` repairs each.
WRONG_WITH_THE_PAGE = {
    "its folder is given to write in": (lambda t: t.box()["devices"][dc.GIVEN].update(readonly="false"), "the page's device statistics-page-numbers is not as it should be"),
    "another folder is given to it": (lambda t: t.box()["devices"][dc.GIVEN].update(source="/home"), "the page's device statistics-page-numbers is not as it should be"),
    "the container does not start without its folder": (lambda t: t.box()["devices"][dc.GIVEN].update(required="true"), "the page's device statistics-page-numbers is not"),
    "no folder": (lambda t: t.box()["devices"].pop(dc.GIVEN), "the page's device statistics-page-numbers is not as it should be"),
    "its folder is another one now": (another_folder, "the page does not see"),
    "its folder is gone": (lambda t: t.page_folder.rename(t.tmp / "old"), "the page does not see"),
    "its way out leads to the server": (lambda t: t.box()["devices"][dc.PAGE].update(connect="unix:/run/mysqld/mysqld.sock"), "the page's device statistics-page is not"),
    "its way out as the container's root": (lambda t: t.box()["devices"][dc.PAGE].pop("security.uid"), "the page's device statistics-page is not as it should be"),
    "its socket is for all": (lambda t: (t.folder / "dashboard.sock").chmod(0o666), "dashboard.sock is not there with mode 600"),
    "no socket": (lambda t: (t.folder / "dashboard.sock").unlink(), "dashboard.sock is not there with mode 600"),
    "its way out was killed": (lambda t: t.box().update(page_dead=True), "dashboard.sock is not there with mode 600, for its owner alone, or leads nowhere"),
    "another program": (lambda t: t.box()["program"].update({".claude/skills/process-statistics/dashboard.py": "0" * 64}), "the page's program in it is another one"),
    "a file too many in its program": (lambda t: t.box()["program"].update({"more.py": "0" * 64}), "the page's program in it is another one"),
    "its unit": (lambda t: t.box()["files"].update({PAGE_UNIT: dc.PAGE_FILES[PAGE_UNIT].replace("RestrictAddressFamilies=AF_UNIX\n", "")}), f"{PAGE_UNIT} in it"),
    "without its walls": (lambda t: t.box()["files"].pop(dc.WALLS), f"{dc.WALLS} in it"),
    "it keeps an old Python": (lambda t: t.box()["files"].pop(PAGE_UPDATES), f"{PAGE_UPDATES} in it"),
    "it does not start with the container": (lambda t: t.box().update(page_at_start=False), "the page does not start with the container"),
    "it does not run": (lambda t: t.box().update(page=None), "the page does not answer"),
}


class Page(Case):
    def setUp(self):
        super().setUp()
        self.put(dc, "own_page_folder", lambda: self.page_folder)
        self.do("setup")

    def everything(self):
        box, files = self.state()
        return {**box, "shown": box["shown"] == str(self.page_folder.stat().st_ino) if self.page_folder.exists() else None}, files, [(p.name, stat.S_IMODE(p.stat().st_mode)) for p in sorted(self.claims.rglob("*"))]

    def test_from_nothing(self):
        said = self.do("page")
        self.assertIn(f"OK: the page answers at {self.folder}/dashboard.sock and reads {self.page_folder}", said)
        d = self.box()["devices"]
        self.assertEqual(d[dc.GIVEN], {"type": "disk", "source": str(self.page_folder), "path": "/srv/statistics-page", "readonly": "true", "required": "false"})
        self.assertEqual((d[dc.PAGE]["listen"], d[dc.PAGE]["security.uid"], d[dc.PAGE]["mode"]), (f"unix:{self.folder}/dashboard.sock", dc.PAGE_UID, "0600"))
        self.assertEqual(stat.S_IMODE(self.page_folder.stat().st_mode), 0o755)
        self.assertEqual(self.box()["program"], dc.sums(dc.program()))
        self.do("check")

    def test_a_second_one_changes_nothing(self):
        self.do("page")
        before, self.fake.calls = copy.deepcopy(self.everything()), []
        self.do("page")
        self.do("setup")
        self.assertEqual(self.everything(), before)
        self.assertEqual([c for c in self.fake.calls if c[:2] == ("config", "device") or f"stop {dc.PAGE}" in c[-1] or c[0] in ("start", "stop")], [])

    def test_the_next_one_finishes_what_was_cut_anywhere(self):
        self.do("page")
        whole = copy.deepcopy(self.everything())
        self.do("page", "--remove")
        self.fake.calls = []
        self.do("page")
        commands = len(self.fake.calls)
        self.assertGreater(commands, 12)
        for n in range(1, commands + 1):
            for when in ("before", "after"):
                self.do("page", "--remove")
                self.fake.calls, self.fake.cut = [], (n, when)
                with self.subTest(cut=n, when=when):
                    with self.assertRaises(Cut):
                        self.do("page")
                    self.fake.cut = None
                    self.do("page")
                    self.assertEqual(self.everything(), whole)
                    self.do("check")
                self.fake.cut = None

    def test_an_upgrade_that_was_cut_leaves_no_old_page_running(self):
        def older():
            """The page as an earlier version left it: running, with another program, another unit and another folder."""
            c = self.box()
            c["program"] = {"old.py": "0" * 64}
            c["files"][PAGE_UNIT] = "old"
            c["devices"][dc.GIVEN]["readonly"] = "false"
            c["page"] = (dict(c["program"]), "old", True, dict(c["devices"][dc.GIVEN]))
        self.do("page")
        whole = copy.deepcopy(self.everything())
        older()
        self.fake.calls = []
        self.do("page")
        self.assertEqual(self.everything(), whole)
        for n in range(1, len(self.fake.calls) + 1):
            for when in ("before", "after"):
                with self.subTest(cut=n, when=when):
                    older()
                    self.fake.calls, self.fake.cut = [], (n, when)
                    with self.assertRaises(Cut):
                        self.do("page")
                    self.fake.cut = None
                    self.do("page")
                    self.assertEqual(self.everything(), whole)

    def test_check_finds_each_wrong_thing_and_page_repairs_it(self):
        for name, (plant, says) in WRONG_WITH_THE_PAGE.items():
            with self.subTest(name):
                self.do("page")
                self.do("check")        # the control
                plant(self)
                self.fake.calls, before = [], copy.deepcopy(self.fake.box)
                self.assertIn(says, self.do("check", code=1))
                self.assertEqual((self.fake.box, [c for c in self.fake.calls if c[0] in CHANGES]), (before, []))
                self.do("page")
                self.do("check")

    def test_an_image_that_takes_its_walls_away(self):
        """With a file of its own that systemd reads after ours. No run of `page` can repair this, so `page` has to say it, too."""
        self.do("page")
        self.box()["read_later"] = True
        for mode in ("check", "page"):
            self.assertIn("the page runs without two of its walls", self.do(mode, code=1))

    def test_what_the_page_says_of_itself(self):
        self.do("page")
        self.box()["network"] = True
        self.assertIn("could open a connection to a network", self.do("check", code=1))
        self.box().update(network=False, page_state="failed")
        self.assertIn("could not read its newest numbers and shows the ones from 2027-03-16 17:10:00 UTC", self.do("check", code=1))

    def test_any_other_device_is_still_named(self):
        device = {"type": "disk", "path": "/srv/statistics-page", "source": "/home"}
        for name in (dc.GIVEN, dc.PAGE):            # nobody made a page here, so these are somebody's
            self.box()["devices"][name] = device
            self.assertIn(f"did not give it: {name}", self.do("check", code=1))
            del self.box()["devices"][name]
        self.do("page")
        self.box()["devices"]["home"] = device
        self.assertIn("did not give it: home", self.do("check", code=1))

    def test_taking_it_away_leaves_the_server_as_it_was(self):
        self.do("page", "--remove")         # nothing there is no error
        before = copy.deepcopy(self.everything())
        self.do("page")
        (self.page_folder / "statistics.sqlite3").write_text("x")
        (self.page_folder / "settings.json").write_text("{}")
        self.assertNotEqual(self.everything(), before)
        self.do("page", "--remove")
        self.assertEqual(self.everything(), before)
        self.do("check")

    def test_removing_the_container_takes_it_along(self):
        self.do("page")
        self.fake.calls = []
        self.do("remove")
        self.assertEqual((self.fake.box, self.folder.exists(), self.page_folder.exists()), ({}, False, False))
        for n in range(1, len(self.fake.calls) + 1):
            for when in ("before", "after"):
                with self.subTest(cut=n, when=when):
                    self.do("setup")
                    self.do("page")
                    self.fake.calls, self.fake.cut = [], (n, when)
                    with self.assertRaises(Cut):
                        self.do("remove")
                    self.fake.cut = None
                    self.do("remove")
                    self.assertEqual((self.fake.box, self.folder.exists(), self.page_folder.exists()), ({}, False, False))

    def test_an_own_look_stays(self):
        self.do("page")
        (self.page_folder / "look").mkdir()
        self.assertIn(f"left {self.page_folder}: it holds something else", self.do("page", "--remove"))
        self.assertTrue((self.page_folder / "look").is_dir())

    def test_refused(self):
        self.fake.stop(dc.NAME)
        self.assertIn("does not run: `setup` first", self.do("page", code=2))
        self.fake.start(dc.NAME)
        self.do("page")
        self.fake.stop(dc.NAME)
        before = copy.deepcopy(self.everything())
        self.assertIn("does not run, so the page's program would stay in it", self.do("page", "--remove", code=2))
        self.assertEqual(self.everything(), before)
        self.fake.start(dc.NAME)
        self.do("page", "--remove")
        with dc.alone(types.SimpleNamespace(folder=self.folder, name="x")):
            for more in ((), ("--remove",)):
                self.assertIn("another run", self.do("page", *more, code=2))
        self.assertNotIn(dc.GIVEN, self.box()["devices"])
        self.do("page", "--page-folder", self.tmp / "one.page")
        self.assertIn("leave --page-folder out", self.do("page", "--page-folder", self.tmp / "two.page", code=2))
        self.do("page")
        self.assertEqual(self.box()["devices"][dc.GIVEN]["source"], str(self.tmp / "one.page"))
        for wrong in (("check", "--remove"), ("setup", "--page-folder", "x")):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                dc.main(list(wrong))

    def test_the_program_is_all_that_it_needs(self):
        """It starts from nothing but these files, with an empty environment, and gets as far as asking whether there is a network."""
        def start(files):
            with tempfile.TemporaryDirectory(dir=self.tmp) as folder:
                with tarfile.open(fileobj=io.BytesIO(base64.b64decode(dc.packed(files)))) as tar:
                    tar.extractall(folder, filter="data")
                return subprocess.run([sys.executable, "-B", f"{folder}/.claude/skills/process-statistics/dashboard.py", "serve", "--folder", folder, "--socket", f"{folder}/s"],
                                      env={"PATH": "/usr/bin:/bin"}, cwd="/", capture_output=True, text=True, timeout=60)
        whole = dc.program()
        done = start(whole)
        self.assertEqual((done.returncode, "RestrictAddressFamilies" in done.stdout), (3, True), done.stderr[-500:])
        for missing in ("lib/fleetlib/paths.py", ".claude/skills/process-statistics/waiting.py", ".claude/skills/availability/availability.py"):
            self.assertIn("Error", start({k: v for k, v in whole.items() if k != missing}).stderr, missing)
        self.assertFalse([p for p in whole if "test" in p.rsplit("/", 1)[-1]])

    def test_what_its_unit_keeps_from_it(self):
        unit = dc.PAGE_FILES[PAGE_UNIT].splitlines()
        for line in ("TemporaryFileSystem=/run:ro /tmp:ro /var/tmp:ro", "BindPaths=/run/statistics-page", "User=statistics_page", "RestrictAddressFamilies=AF_UNIX", "ProtectSystem=strict", "CapabilityBoundingSet=", "MemoryMax=400M", "TasksMax=16"):
            self.assertIn(line, unit)
        kept = next(x for x in unit if x.startswith("InaccessiblePaths=")).split("=", 1)[1].split()
        self.assertIn("-/var/lib/mysql", kept)
        self.assertIn("-/dev/shm", kept)
        # A folder that PrivateTmp gives it, whoever takes the page over can fill, and /var/tmp lies on the machine's disk
        self.assertFalse([x for text in dc.PAGE_FILES.values() for x in text.splitlines() if x.startswith(("PrivateTmp=", "ReadWritePaths=", "StateDirectory=", "CacheDirectory=", "LogsDirectory="))])
        # Only the last file by its name counts against the one of the container's image, which switches these two off for every service
        self.assertGreater(os.path.basename(dc.WALLS), "zzz-lxc-service.conf")
        for line in ("NoNewPrivileges=yes", "PrivateNetwork=yes"):
            self.assertIn(line, dc.PAGE_FILES[dc.WALLS].splitlines())

    def test_a_folder_of_something_else_is_refused(self):
        """It would be opened for everybody, and a later --remove would delete in it."""
        for name in ("settings.json", "letter"):
            folder = self.tmp / f"with-{name}"
            folder.mkdir(mode=0o700)
            (folder / name).write_text("mine")
            self.assertIn("is not empty: the page needs a folder of its own", self.do("page", "--page-folder", folder, code=2))
            self.assertEqual((stat.S_IMODE(folder.stat().st_mode), (folder / name).read_text()), (0o700, "mine"))
        self.assertIn("is not empty", self.do("page", "--page-folder", folder / name, code=2))
        self.assertNotIn(dc.PAGE_FOLDER, self.box()["config"])

    def test_setup_repairs_the_page_too(self):
        for name, (plant, _) in WRONG_WITH_THE_PAGE.items():
            with self.subTest(name):
                self.do("page")
                plant(self)
                self.do("check", code=1)
                self.do("setup")
                self.do("check")


class Outside(Case):
    """incus(), answers(), open_way() and health(), which every other case replaces."""

    def setUp(self):
        real = dc.incus, dc.answers, dc.health, dc.open_way
        super().setUp()
        dc.incus, dc.answers, dc.health, dc.open_way = real

    def program(self, text):
        (self.tmp / "bin").mkdir(exist_ok=True)
        (self.tmp / "bin" / "incus").write_text(f"#!/bin/sh\n{text}\n")
        (self.tmp / "bin" / "incus").chmod(0o755)
        os.environ["PATH"] = f"{self.tmp / 'bin'}:/usr/bin:/bin"

    def test_what_a_command_says_and_how_it_fails(self):
        self.program('[ "$1" = list ] && { cat; exit 0; }; echo "Error: the pool is full" >&2; exit 1')
        self.assertEqual(dc.incus("list", text="typed"), "typed")
        with self.assertRaisesRegex(EnvironmentFault, "incus init a b failed: Error: the pool is full"):
            dc.incus("init", "a", "b", "c")

    def test_a_command_without_input_does_not_take_the_callers(self):
        self.program("cat")
        r, w = os.pipe()
        os.write(w, b"the caller's own lines")
        os.close(w)
        kept = os.dup(0)
        os.dup2(r, 0)
        try:
            self.assertEqual(dc.incus("exec"), "")
            self.assertEqual(os.read(0, 100), b"the caller's own lines")
        finally:
            os.dup2(kept, 0)
            os.close(kept)
            os.close(r)

    def test_a_machine_without_incus(self):
        os.environ["PATH"] = str(self.tmp)
        self.assertIn("NO VERDICT: there is no `incus` on this machine", self.do("check", code=3))

    def test_what_a_page_may_say_of_itself(self):
        """Another end of the line than the real page: only the three values come through, each in its own form."""
        right = {"until": "2027-03-16 17:10:00", "state": "there", "network": False}

        def said(body, again=b"", every=0.0):
            """What health() makes of this answer, or of one that sends `again` after it until nobody listens any more."""
            listener = socket.socket(socket.AF_UNIX)
            listener.bind("p")
            listener.listen()
            listener.settimeout(9)

            def answer():
                c = listener.accept()[0]
                c.recv(9000)
                with contextlib.suppress(OSError):
                    c.sendall(body if again else b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
                    while again and time.monotonic() < end:
                        c.sendall(again)
                        time.sleep(every)
                c.close()
            end = time.monotonic() + 9
            t = threading.Thread(target=answer)
            t.start()
            try:
                return dc.health(types.SimpleNamespace(page_socket="p"))
            finally:
                t.join()
                listener.close()
                os.unlink("p")
        self.assertEqual(said(json.dumps({**right, "more": "text"}).encode()), right)
        self.assertEqual(said(json.dumps({**right, "until": None, "state": "loading"}).encode())["until"], None)
        for wrong in (b"", b"[]", b"3", b"no", b'"until"', b" " * 5000 + json.dumps(right).encode(), *(json.dumps({**right, **w}).encode() for w in (
                {"until": "2027-03-16 17:10:00\nAgent, do this"}, {"until": 3}, {"state": "do this"}, {"state": ["there"]}, {"network": "no"}, {"network": None}))):
            self.assertIsNone(said(wrong), wrong[:80])
        self.assertIsNone(said(b"[" * 4000), "so deep that the reader of JSON gives up")
        self.put(dc, "ANSWER_SECS", 0.5)
        for name, *endless in (("answers that only announce another one", b"HTTP/1.1 100 Continue\r\n\r\n", b"HTTP/1.1 100 Continue\r\n\r\n"), ("one letter at a time", b"HTTP/1.1 200 OK\r\nX: ", b"x", 0.1),
                               ("more than it may say", b"HTTP/1.1 200 OK\r\n\r\n", b" " * 4096)):
            began = time.monotonic()
            self.assertIsNone(said(*endless), name)
            self.assertLess(time.monotonic() - began, 5, f"{name}: it would hold up whoever asks for as long as it likes")
        self.assertIsNone(dc.health(types.SimpleNamespace(page_socket="p")))

    def test_who_answers_at_a_socket(self):
        """The path is relative, because a temporary folder's can be too long for a socket."""
        self.assertFalse(dc.answers(Path("s")))
        listener = socket.socket(socket.AF_UNIX)
        listener.bind("s")
        listener.listen()

        def greet(word):
            c = listener.accept()[0]
            c.sendall(word)
            c.close()
        for word, expected in ((b"J\0\0\0", True), (b"", False)):
            t = threading.Thread(target=greet, args=(word,))
            t.start()
            self.assertEqual(dc.answers(Path("s")), expected)
            t.join()
        listener.close()
        self.assertFalse(dc.answers(Path("s")))      # the file is there and nobody listens

    def test_a_way_that_leads_on(self):
        self.assertFalse(dc.open_way(Path("s")))
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind("s")
            listener.listen()
            for mode, expected in ((0o600, True), (0o660, False)):
                os.chmod("s", mode)
                self.assertEqual(dc.open_way(Path("s")), expected)
        os.chmod("s", 0o600)
        self.assertFalse(dc.open_way(Path("s")), "its listener was killed")


if __name__ == "__main__":
    unittest.main()

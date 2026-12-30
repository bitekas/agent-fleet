#!/usr/bin/env python3
"""A MySQL server for the process statistics, in an Incus container of its own. Linux; Python 3 standard library plus fleetlib.

    database_container.py setup [--update-hour H]
    database_container.py check
    database_container.py page [--remove] [--page-folder FOLDER]
    database_container.py remove

Each takes --name (the container) and --folder (what the host keeps of it). Only an install that chose MySQL needs any of
this. technical/database-container.md says when to run what. This header holds what the code must keep true.

  * NOTHING LISTENS. The server opens no TCP port, so the container's network interface leads to nobody. Incus carries the
    server's Unix socket into the folder, and who may open that file may use the numbers, as with a SQLite file. The one exception is
    Tailscale, where a person gave the container one of its own (technical/dashboard.md, section 2): it may listen in its own network, and
    there bring out the page and nothing else. This script never sets it up and only looks at it.
  * THE SOCKET MAKES NOBODY THE SERVER'S ROOT. Left alone, Incus connects as the container's root, and Ubuntu's root account
    asks that user for no password. So the device connects as an operating system user of our own (security.uid), which only
    our account trusts. check tries every other account each time.
  * ONLY A CONTAINER WITH OUR MARK IS CHANGED OR DELETED. A name alone could be somebody else's.
  * THE MARK IS THE CONTAINER'S FOLDER, written by the command that makes it. Every later run takes the folder from there: one
    that went by its own --folder, or by the default, would look at another socket, find no install that uses it, and delete a
    server in use. For the same reason a folder belongs to one container only.
  * SETUP IS THE REPAIR. Each step looks at what is there and brings it to what it should be, so the next run finishes one that
    was cut anywhere.
  * IT KEEPS ITSELF UP TO DATE, because nobody else would: every night it installs Ubuntu's security updates, those alone, and
    starts the server again, never itself (that would move the host's other containers to other CPUs). The date it writes down
    is the last line of that run, so it says one thing: on this day every security update was in, and the server ran with it.
    What is kept back, on hold or half installed gives no date, and check is red after LATE_DAYS without one.
  * THE PAGE HAS NO WAY TO THE SERVER. `page` puts dashboard.py beside it, as a user of its own that can write nowhere, open no
    connection and not reach the server's socket or files. It is given one folder of the host, which it can only read, and a second
    socket brings its answers out. Both devices may miss their file: the server's container starts without the page.
  * THE DATA IS NOT THIS SCRIPT'S. process_statistics.py makes, copies and moves the databases, and remove is refused while an
    install still points here.

Exit codes: 0 done; 1 a finding, which the line names; 2 refused, nothing changed; 3 no verdict or an environment fault.
"""

import argparse
import base64
import contextlib
import fcntl
import hashlib
import io
import json
import os
import re
import socket
import stat
import subprocess
import sys
import tarfile
import time
from pathlib import Path

HERE = Path(os.path.realpath(__file__)).parent
sys.dont_write_bytecode = True      # the fleet checkout stays as it was checked out
sys.path.insert(0, str(HERE.parents[2] / "lib"))
from fleetlib import EnvironmentFault, FleetError, Refused, hostrecord  # noqa: E402

SKILL = "process-statistics"
NAME = "fleet-statistics-db"
IMAGE = "images:ubuntu/26.04"
MARK = "user.agent-fleet.process-statistics"
# These apply when the container starts. Without nesting, systemd 259 hangs in this image: its services make user namespaces.
# Privileged is said although it is the default, because a profile of the host could say otherwise: such a root is the host's.
AT_START = {"security.privileged": "false", "security.nesting": "true", "security.idmap.isolated": "true"}
# One CPU as a share of time: a second one, beside CI containers that leave the host two, is too many for `ci-ceilings`.
SETTINGS = {**AT_START, "security.guestapi": "false", "boot.autostart": "true", "limits.memory": "1GiB",
            "limits.memory.swap": "false", "limits.cpu.allowance": "100ms/100ms", "limits.processes": "500"}
HOURS = [str(h) for h in range(24)]
HOUR = "user.agent-fleet.update-hour"       # kept there like the mark, so that a later setup without --update-hour leaves it alone
DEVICE = "statistics"
USER, UID = "process_statistics", "800"     # the account, and the operating system user of the same name in the container
ACCOUNT = f"'{USER}'@'localhost'"
RIGHTS = {f"GRANT USAGE ON *.* TO `{USER}`@`localhost`",
          rf"GRANT ALL PRIVILEGES ON `process\_statistics%`.* TO `{USER}`@`localhost`"}
LARGEST = 4 * 1024 ** 3
FULL = 0.8
UPDATES = "security-updates"        # the unit and its timer
UPDATED = "/var/lib/security-updates.done"
LATE_DAYS = 14
TUNNEL = "tailscale0"               # the network interface of Tailscale
# Error-Mode=any: without it an update that reached no server counts as done. The last two: never a question about a settings file.
APT = ("/usr/bin/apt-get -q -y -o DPkg::Lock::Timeout=300 -o APT::Update::Error-Mode=any "
       "-o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold")
# One tablespace with an end, because Incus could limit the disk only by turning on quotas for a whole btrfs pool.
FILES = {
    "/etc/mysql/mysql.conf.d/zz-process-statistics.cnf": f"""[mysqld]
skip_networking = ON
mysqlx = OFF
performance_schema = OFF
disable_log_bin
default_time_zone = '+00:00'
innodb_buffer_pool_size = 128M
innodb_redo_log_capacity = 64M
innodb_file_per_table = OFF
innodb_data_file_path = ibdata1:12M:autoextend:max:{LARGEST // 1024 ** 3}G
innodb_temp_data_file_path = ibtmp1:12M:autoextend:max:512M
# All containers of a host share the kernel's places for it, and a server that finds none left does not start.
innodb_use_native_aio = OFF
# /tmp is memory here, and MySQL would take a share of the host's: one sort without an index filled the container, and the kernel stopped the server.
tmpdir = /var/tmp
temptable_max_ram = 64M
# A query goes on when its client is gone, and nothing else ends what it writes on the host's disk. Who needs longer lifts it for the session.
max_execution_time = 30000
""",
    "/etc/systemd/journald.conf.d/process-statistics.conf": "[Journal]\nSystemMaxUse=64M\n",
    # Security updates alone. What Ubuntu released once and never changes stays open: an update can need a package from it.
    "/etc/apt/preferences.d/process-statistics": "Package: *\nPin: release a=*-updates\nPin-Priority: -1\n",
    f"/etc/systemd/system/{UPDATES}.service": f"""[Unit]
Description=Install every security update, start MySQL again, and write down the day

[Service]
Type=oneshot
Nice=19
# Such a unit has no time limit of its own, and one that hangs would never be started again.
TimeoutStartSec=1h
Environment=DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8
# A line with a minus may fail, and any other one ends the run. What installs may: whether everything is in is asked further
# down, and MySQL has to run with whatever did come in. A package that a killed run left half installed is not dpkg's to finish,
# and apt installs it again only by its name: without that, no update would ever come in again.
ExecStart=-/usr/bin/dpkg --force-confdef --force-confold --configure -a
ExecStart={APT} update
ExecStart=-/bin/sh -c "exec {APT} --reinstall -f install $$(dpkg-query -W -f '$${{db:Status-Eflag}} $${{binary:Package}}\\\\n' | sed -n 's/^reinstreq //p')"
ExecStart=-{APT} --with-new-pkgs upgrade
ExecStart=/usr/bin/systemctl restart mysql
# Security updates can come in at all: with that pocket shut out, or missing from the sources, apt says that nothing is left, too.
ExecStart=/bin/sh -c "apt-cache policy | grep -q '^ *500 .*-security/main ' || {{ echo 'No security update can come in: their pocket is missing from the sources, or a pin shuts it out.'; exit 1; }}"
# Nothing is left: not kept back, not on hold, not half installed. apt has to say so, because a failure is silent too.
ExecStart=/bin/sh -c 'said=$$(apt-get -s --ignore-hold dist-upgrade); echo "$$said"; echo "$$said" | grep -q "^0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded"'
ExecStart=/bin/sh -c 'half=$$(dpkg --audit) && echo "$$half" && test -z "$$half"'
ExecStart=-/usr/bin/apt-get clean
ExecStart=/usr/bin/touch {UPDATED}
""",
}
# At half past, because the hourly backup runs on the hour. Never at another hour: a night that was missed is not made up for by day.
TIMER = """[Unit]
Description=Install the security updates once a day, at a quiet hour

[Timer]
OnCalendar=*-*-* %02d:30:00 UTC

[Install]
WantedBy=timers.target
"""
PACKAGES = f"""set -e
export DEBIAN_FRONTEND=noninteractive
dpkg --configure -a
nice -n 19 {APT} update
nice -n 19 {APT} --no-install-recommends install mysql-server
nice -n 19 {APT} clean
"""
PAGE = "statistics-page"            # the unit, the folder of the program, and the way out of the container
PAGE_FOLDER = "user.agent-fleet.page-folder"    # kept there like the mark: which folder of the host the page is given
GIVEN = "statistics-page-numbers"               # the device that shows it
PAGE_USER, PAGE_UID = "statistics_page", "801"
PROGRAM, SHOWN, PAGE_SOCKET = f"/opt/{PAGE}", f"/srv/{PAGE}", f"/run/{PAGE}/page.sock"
WALLS = f"/etc/systemd/system/{PAGE}.service.d/zzzz-{PAGE}.conf"
PAGE_FILES = {
    f"/etc/systemd/system/{PAGE}.service": f"""[Unit]
Description=The page of the statistics, which only reads
StartLimitIntervalSec=0

[Service]
User={PAGE_USER}
ExecStart=/usr/bin/python3 -B {PROGRAM}/.claude/skills/{SKILL}/dashboard.py serve --folder {SHOWN} --socket {PAGE_SOCKET}
RuntimeDirectory={PAGE}
RuntimeDirectoryMode=0700
Restart=always
RestartSec=5
# Off every network, twice: no socket for one can be made, and there is none to reach (PrivateNetwork, in a file of its own).
# The program tries at its start whether it could open a connection, and does not serve when it can.
RestrictAddressFamilies=AF_UNIX
# With no way to the server, whoever took the page over could ask it nothing, not even a query that fills the disk. All of /run is
# hidden, because hiding /run/mysqld alone ends with the server's next start, which makes that folder anew.
# It may write into no folder but the one of its own socket, which is in memory and counts as its own. PrivateTmp would give it a
# /var/tmp on the disk of the machine, which nothing limits for one container.
TemporaryFileSystem=/run:ro /tmp:ro /var/tmp:ro
BindPaths=/run/{PAGE}
InaccessiblePaths=-/var/lib/mysql -/var/lib/mysql-files -/etc/mysql -/dev/shm -/dev/mqueue
ProtectSystem=strict
ProtectHome=yes
CapabilityBoundingSet=
RestrictSUIDSGID=yes
RestrictNamespaces=yes
LockPersonality=yes
SystemCallFilter=@system-service
SystemCallErrorNumber=EPERM
# Of the container's 1 GiB, 500 tasks and one CPU, so much that the server beside it keeps enough.
MemoryMax=400M
MemorySwapMax=0
TasksMax=16
CPUWeight=20

[Install]
WantedBy=multi-user.target
""",
    # The container's image switches these off for every service in it, without a word (service.d/zzz-lxc-service.conf). Of all such files
    # the last one by its name counts, whatever folder it is in. So these stand in one of their own, and `check` asks for what holds.
    WALLS: """[Service]
NoNewPrivileges=yes
PrivateNetwork=yes
ProtectProc=invisible
ProcSubset=pid
ProtectControlGroups=yes
ProtectKernelTunables=yes
""",
    # After the nightly updates it runs with the new Python, also when one of the unit's checks found something missing.
    f"/etc/systemd/system/{UPDATES}.service.d/{PAGE}.conf": f"[Service]\nExecStopPost=-/usr/bin/systemctl try-restart {PAGE}\n",
}
PAGE_PACKAGES = f"""set -e
export DEBIAN_FRONTEND=noninteractive
dpkg-query -W -f '${{Status}}\n' python3 tzdata 2>/dev/null | grep -c '^install ok installed$' | grep -q 2 && exit 0
nice -n 19 {APT} update
nice -n 19 {APT} --no-install-recommends install python3 tzdata
nice -n 19 {APT} clean
"""
REFUSED = (1045, 1698, 3118)    # MySQL's numbers for a login it does not let in; the last one is a locked account
WAIT_SECS = 90
ANSWER_SECS = 20        # for the page's whole answer about itself


def incus(*args, text=None, what=None):
    """The output of one incus command. `what` stands for the command in an error text."""
    what = what or "incus " + " ".join(args[:3])
    try:
        done = subprocess.run(["incus", *args], input=text, stdin=subprocess.DEVNULL if text is None else None,
                              capture_output=True, text=True, timeout=1200)
    except FileNotFoundError:
        raise EnvironmentFault("there is no `incus` on this machine (technical/database-container.md, section 1)") from None
    except subprocess.TimeoutExpired:
        raise EnvironmentFault(f"{what} did not end within 20 minutes") from None
    if done.returncode:
        raise EnvironmentFault(f"{what} failed: "
                               + (" ".join((done.stderr or done.stdout).split())[-300:] or f"exit {done.returncode}"))
    return done.stdout


def claims():
    """This skill's folder in the claims directory, where its databases lie."""
    claim = hostrecord.claim_module()
    try:
        return Path(os.path.realpath(claim.require_dir(claim.configured_dir()))) / SKILL
    except claim.Fault as e:
        raise EnvironmentFault(str(e)) from None


def containers():
    """Every container of this host, ours or not."""
    return json.loads(incus("list", "--format", "json"))


class Box:
    """The container, and the folder on the host with its socket and connection.json."""

    def __init__(self, args):
        self.name = args.name
        self.claims = claims()
        asked = os.path.realpath(os.path.expanduser(args.folder)) if args.folder else None
        config = (self.look() or {"config": {}})["config"]
        own = config.get(MARK)
        if own and asked not in (None, own):
            raise Refused(f"the container {self.name} has its folder at {own}: leave --folder out")
        self.folder = Path(own or asked or self.claims / "mysql")
        self.socket, self.connection, self.page_socket = self.folder / "mysql.sock", self.folder / "connection.json", self.folder / "dashboard.sock"
        self.page_folder, self.page_asked = config.get(PAGE_FOLDER), args.page_folder
        kept = config.get(HOUR)
        hour = args.update_hour or (kept if kept in HOURS else "1")
        self.settings = {**SETTINGS, HOUR: hour}
        self.files = {**FILES, f"/etc/systemd/system/{UPDATES}.timer": TIMER % int(hour)}

    def look(self):
        """What Incus knows of it, or None."""
        return next((c for c in containers() if c["name"] == self.name), None)

    def ours(self):
        """The same, and refused when it, or the folder, is not ours to change."""
        for c in containers():
            if c["name"] != self.name and c["config"].get(MARK) == str(self.folder):
                raise Refused(f"{self.folder} is the folder of the container {c['name']}: give that --name, or another --folder")
        found = self.look()
        if found and not self.made(found):
            raise Refused(f"the container {self.name} was not made by this script: choose another --name")
        return found

    def made(self, found):
        return found["config"].get(MARK) == str(self.folder)

    def do(self, *command, text=None, what=None):
        return incus("exec", self.name, "--", *command, text=text, what=what)

    def sql(self, text):
        """The rows of the answer. As the server's root, inside the container."""
        said = self.do("mysql", "--batch", "--raw", "--skip-column-names", text=text, what=f"asking MySQL in {self.name}")
        return [line.split("\t") for line in said.splitlines()]

    def wait_for(self, what, *command):
        end = time.monotonic() + WAIT_SECS
        while True:
            try:
                return self.do(*command)
            except EnvironmentFault as e:
                if time.monotonic() > end:
                    raise EnvironmentFault(f"{what} within {WAIT_SECS} s: {e}") from None
                time.sleep(0.5)

    def device(self):
        return {"type": "proxy", "bind": "host", "listen": f"unix:{self.socket}", "connect": "unix:/run/mysqld/mysqld.sock",
                "uid": str(os.getuid()), "gid": str(os.getgid()), "mode": "0600", "security.uid": UID, "security.gid": "65534"}

    def page_devices(self):
        """What the page is given, and its way out. The folder needs no `shift`: what is in it can be read by everybody, as it stands."""
        return {GIVEN: {"type": "disk", "source": self.page_folder, "path": SHOWN, "readonly": "true", "required": "false"},
                PAGE: {**self.device(), "listen": f"unix:{self.page_socket}", "connect": f"unix:{PAGE_SOCKET}", "security.uid": PAGE_UID}}

    def how_to_connect(self):
        """What connection.json holds: the values `process_statistics.py move --to mysql` takes."""
        return (json.dumps({"kind": "mysql", "socket": str(self.socket), "user": USER}) + "\n").encode()

    def tables(self):
        """The bytes that all tables take."""
        return int(self.sql("SELECT (total_extents - free_extents) * extent_size FROM information_schema.files "
                            "WHERE file_name = './ibdata1';")[0][0])

    def read(self, path):
        return self.do("sh", "-c", f"cat {path} 2>/dev/null || :")

    def configured(self):
        """Whether the running server has read our file."""
        return self.sql("SELECT @@skip_networking, @@log_bin, @@innodb_file_per_table, @@innodb_data_file_path LIKE '%:max:%', "
                        "@@innodb_use_native_aio, @@tmpdir, @@temptable_max_ram, @@max_execution_time;") == [
                            ["1", "0", "0", "1", "0", "/var/tmp", str(64 * 1024 ** 2), "30000"]]

    def timed(self):
        """Whether its updates come by themselves, also after its next start."""
        return self.do("sh", "-c", f"systemctl is-active {UPDATES}.timer; systemctl is-enabled {UPDATES}.timer; :").split() == ["active", "enabled"]

    def updated(self):
        """When every security update was in, or None."""
        said = self.do("sh", "-c", f"stat -c %Y {UPDATED} 2>/dev/null || :").strip()
        return int(said) if said else None

    def tailscale(self):
        """The process of a Tailscale of its own, or None: most containers have none."""
        said = self.do("sh", "-c", "systemctl show --property MainPID --value tailscaled 2>/dev/null || :").strip()
        return said if said not in ("", "0") else None

    def rights(self):
        return {r[0] for r in self.sql(f"SHOW GRANTS FOR {ACCOUNT};")}


def answers(path):
    """Whether a server speaks at this socket: MySQL's greeting comes before any word of the client."""
    with socket.socket(socket.AF_UNIX) as s:
        try:
            s.settimeout(10)
            s.connect(str(path))
            return bool(s.recv(1))
        except OSError:
            return False


def open_way(path):
    """Whether this is a socket of its owner's alone that leads on. A proxy that was killed leaves its file, and nobody is behind it."""
    if not private(path, stat.S_ISSOCK, 0o600):
        return False
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(10)
        return s.connect_ex(str(path)) == 0


def private(path, kind, mode):
    """Whether this is there, of this kind, and for its owner alone. The owner is who runs this."""
    try:
        s = os.lstat(path)
    except OSError:
        return False
    return bool(kind(s.st_mode)) and stat.S_IMODE(s.st_mode) == mode and s.st_uid == os.getuid()


@contextlib.contextmanager
def alone(box):
    """Only one run at a time changes a container. A run that is killed lets go of the lock."""
    with open(box.folder / ".lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused(f"another run of this script is at work on {box.name}") from None
        yield


# ------------------------------------------------------------------ setup

def setup(box):
    if len(os.fsencode(box.socket)) > 107:
        raise Refused(f"the path {box.socket} has more than 107 bytes, and Linux opens no socket with a longer one: "
                      "choose another --folder")
    box.ours()
    for d in (box.folder.parent, box.folder):
        d.mkdir(mode=0o700, parents=True, exist_ok=True)
    box.folder.chmod(0o700)
    with alone(box):
        container(box, box.ours())      # asked again: another run may have made one while this one was not yet alone
        server(box)
        account(box)
        carry(box)
        if not (private(box.connection, stat.S_ISREG, 0o600) and box.connection.read_bytes() == box.how_to_connect()):
            write(box.connection, box.how_to_connect())
        updates(box)
        if box.page_folder:
            bring_page(box)
    code = check(box)
    if code == 0:
        print(f"To use it: process_statistics.py move --to mysql --connection {box.connection}")
    return code


def container(box, found):
    """There, with our settings, and running."""
    if not found:
        incus("init", IMAGE, box.name, *(x for k, v in {MARK: box.folder, **box.settings}.items() for x in ("-c", f"{k}={v}")))
        print(f"made the container {box.name}")
        found = box.look()
    wrong = {k: v for k, v in box.settings.items() if found["config"].get(k) != v}
    if wrong:
        incus("config", "set", box.name, *(f"{k}={v}" for k, v in wrong.items()))
    if found["status"] == "Running" and wrong.keys() & AT_START.keys():
        incus("stop", box.name)
        found["status"] = "Stopped"
    if found["status"] != "Running":
        incus("start", box.name)
    box.wait_for("the system in the container did not start", "systemctl", "is-active", "multi-user.target")


def server(box):
    """Our settings, then the server: the size of its tablespace is fixed when it starts for the first time."""
    changed = [path for path, text in box.files.items() if box.read(path) != text]
    for path in changed:
        box.do("sh", "-c", f"mkdir -p {os.path.dirname(path)} && cat > {path}.tmp && mv {path}.tmp {path}", text=box.files[path])
    if box.do("sh", "-c", "dpkg-query -W -f '${Status}' mysql-server 2>/dev/null || :") != "install ok installed":
        box.wait_for(f"{box.name} did not find the package servers", "getent", "hosts", "archive.ubuntu.com")
        box.do("sh", "-c", PACKAGES, what="installing MySQL")
        print("installed MySQL")
    box.do("systemctl", "restart", "systemd-journald")
    box.do("systemctl", "start", "mysql")
    box.wait_for("the server did not answer", "mysql", "-e", "SELECT 1")
    if changed or not box.configured():     # a run that was cut left the new file and a server that never read it
        box.do("systemctl", "restart", "mysql")
        box.wait_for("the server did not answer", "mysql", "-e", "SELECT 1")


def late(updated):
    """A date in the future, written while the clock was wrong, would hide until then that nothing comes in any more."""
    return updated is None or not 0 <= time.time() - updated <= LATE_DAYS * 86400


def updates(box):
    """The timer as its file says, and the updates at once when they were never all in, or not for long."""
    box.do("sh", "-c", f"systemctl daemon-reload && systemctl enable -q {UPDATES}.timer && systemctl restart {UPDATES}.timer")
    if late(box.updated()):
        box.do("sh", "-c", f"systemctl start {UPDATES}.service || :", what="installing the security updates")
        print("tried to install the security updates" if late(box.updated()) else "installed the security updates")     # check says why


def account(box):
    box.do("sh", "-c", f"""[ "$(id -u {USER} 2>/dev/null)" = {UID} ] || usermod --uid {UID} {USER} 2>/dev/null ||
                           useradd --system --no-create-home --shell /usr/sbin/nologin --uid {UID} {USER}""")
    box.sql(f"CREATE USER IF NOT EXISTS {ACCOUNT} IDENTIFIED WITH auth_socket;\n"
            f"ALTER USER {ACCOUNT} IDENTIFIED WITH auth_socket ACCOUNT UNLOCK;\n")
    if box.rights() != RIGHTS:
        box.sql(f"REVOKE ALL PRIVILEGES, GRANT OPTION FROM {ACCOUNT};\n"
                rf"GRANT ALL PRIVILEGES ON `process\_statistics%`.* TO {ACCOUNT};" "\n")


def carry(box):
    """The server's socket in the folder. The device is made anew when it or its file is wrong, or nobody answers there."""
    have = box.look()["devices"].get(DEVICE)
    if have == box.device() and private(box.socket, stat.S_ISSOCK, 0o600) and answers(box.socket):
        return
    if have:
        incus("config", "device", "remove", box.name, DEVICE)
    incus("config", "device", "add", box.name, DEVICE, "proxy", *(f"{k}={v}" for k, v in box.device().items() if k != "type"))


def write(path, content):
    """For its owner only; a reader sees the old file or the new one."""
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.unlink(missing_ok=True)
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(content)
    os.replace(tmp, path)


# ------------------------------------------------------------------ the page

def program():
    """{its path below the top of this repository: its content}, all that dashboard.py needs to run."""
    top, skills = HERE.parents[2], HERE.parent
    parts = [*HERE.glob("*.py"), *(HERE / "dashboard").iterdir(), skills / "availability" / "availability.py", skills / "task-tracker" / "task_tracker.py",
             *(top / "lib" / "fleetlib").glob("*.py")]
    return {str(p.relative_to(top)): p.read_bytes() for p in sorted(parts) if p.is_file() and not re.search(r"\.test\.py$|_testkit\.py$|^statistics_example|^database_container", p.name)}


def packed(files):
    """The same as a tar archive in base64, because what goes into a command here is text."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for path, content in files.items():
            one = tarfile.TarInfo(path)
            one.size, one.mode = len(content), 0o644
            tar.addfile(one, io.BytesIO(content))
    return base64.b64encode(out.getvalue()).decode()


def program_there(box):
    """{path: sha256} of what lies in the container."""
    said = box.do("sh", "-c", f"cd {PROGRAM} 2>/dev/null && find . -type f -exec sha256sum {{}} + || :")
    return {line[66:].removeprefix("./"): line[:64] for line in said.splitlines()}


def sums(files):
    return {path: hashlib.sha256(content).hexdigest() for path, content in files.items()}


def page(box):
    """The page beside the server, brought to what it should be. The next run finishes one that was cut."""
    found = box.ours()
    if not found or found["status"] != "Running":
        raise Refused(f"the container {box.name} does not run: `setup` first")
    if len(os.fsencode(box.page_socket)) > 107:
        raise Refused(f"the path {box.page_socket} has more than 107 bytes, and Linux opens no socket with a longer one")
    with alone(box):
        asked = os.path.realpath(os.path.expanduser(box.page_asked)) if box.page_asked else None
        if box.page_folder and asked not in (None, box.page_folder):
            raise Refused(f"the page reads {box.page_folder}: leave --page-folder out, or `page --remove` first")
        # Everybody may read in it, and `page --remove` deletes two names in it. So it must not be a folder of something else.
        if asked and not box.page_folder and os.path.lexists(asked) and (not os.path.isdir(asked) or os.listdir(asked)):
            raise Refused(f"{asked} is not empty: the page needs a folder of its own")
        box.page_folder = box.page_folder or asked or os.path.realpath(own_page_folder())
        bring_page(box)
    findings = findings_of_page(box)
    for f in findings:
        print(f"FINDING: {f}")
    if findings:
        return 1
    print(f"OK: the page answers at {box.page_socket} and reads {box.page_folder}. technical/dashboard.md says how it gets its numbers, and how people reach it")
    return 0


def bring_page(box):
    """Whatever changes it stops it first. So a run that was cut leaves no page behind that still runs as it was before."""
    def stop():
        box.do("sh", "-c", f"systemctl stop {PAGE} 2>/dev/null || :")
    incus("config", "set", box.name, f"{PAGE_FOLDER}={box.page_folder}")
    Path(box.page_folder).mkdir(parents=True, exist_ok=True)
    Path(box.page_folder).chmod(0o755)
    box.do("sh", "-c", PAGE_PACKAGES, what="installing Python")
    box.do("sh", "-c", f"""[ "$(id -u {PAGE_USER} 2>/dev/null)" = {PAGE_UID} ] || useradd --system --no-create-home --shell /usr/sbin/nologin --uid {PAGE_UID} {PAGE_USER}""")
    files = program()
    if program_there(box) != sums(files):
        stop()
        box.do("sh", "-c", f"rm -rf {PROGRAM}.new && mkdir -p {PROGRAM}.new && base64 -d | tar -x --no-same-owner -C {PROGRAM}.new && rm -rf {PROGRAM} && mv {PROGRAM}.new {PROGRAM}",
               text=packed(files), what="bringing the page's program in")
    for path, text in PAGE_FILES.items():
        if box.read(path) != text:
            stop()
            box.do("sh", "-c", f"mkdir -p {os.path.dirname(path)} && cat > {path}.tmp && mv {path}.tmp {path}", text=text)
    have = box.look()["devices"]
    for name, device in box.page_devices().items():
        if have.get(name) != device or name == GIVEN and not shown(box) or name == PAGE and not open_way(box.page_socket):
            stop()
            if name in have:
                incus("config", "device", "remove", box.name, name)
            incus("config", "device", "add", box.name, name, device["type"], *(f"{k}={v}" for k, v in device.items() if k != "type"))
    box.do("sh", "-c", f"systemctl daemon-reload && systemctl enable -q {PAGE} && systemctl start {PAGE}")
    end = time.monotonic() + WAIT_SECS
    while not health(box) and time.monotonic() < end:
        time.sleep(0.5)


def own_page_folder():
    """The folder that the hourly backup of this install fills. Asked only when nobody named one: it needs the whole configuration."""
    import process_statistics
    return process_statistics.folder_of_the_page()


def shown(box):
    """Whether the container sees the very folder that is on the host. One that was deleted and made again is another, and the old one stays in sight."""
    try:
        return box.do("sh", "-c", f"stat -c %i {SHOWN} 2>/dev/null || :").strip() == str(os.stat(box.page_folder).st_ino)
    except OSError:
        return False


def health(box):
    """What the page says of itself, or None. It says so only on the host's socket, never to somebody who came through a network.
    What is not in the form it has to have counts as no answer: whoever took the page over could write here what an agent then reads.
    For the same reason one time counts for the whole answer, and not one for each piece of it: he could send pieces for ever."""
    end, got = time.monotonic() + ANSWER_SECS, b""
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(ANSWER_SECS)
            s.connect(str(box.page_socket))
            s.sendall(b"GET /health HTTP/1.0\r\n\r\n")
            while piece := s.recv(4096):
                got += piece
                if len(got) > 4096 or time.monotonic() > end:
                    return None
                s.settimeout(max(0.01, end - time.monotonic()))
        said = json.loads(got.partition(b"\r\n\r\n")[2])
        until, state, network = said["until"], said["state"], said["network"]
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return None
    right = (until is None or isinstance(until, str) and re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", until, re.ASCII)) and state in ("loading", "empty", "failed", "there")
    return {"until": until, "state": state, "network": network} if right and isinstance(network, bool) else None


def findings_of_page(box):
    """Only of a page that was made. Whether its numbers are new is process_statistics.py's to say, which brings them."""
    if not box.page_folder:
        return []
    out, have = [], box.look()["devices"]
    out += [f"the page's device {name} is not as it should be: run `page`" for name, device in box.page_devices().items() if have.get(name) != device]
    if not shown(box):
        out.append(f"the page does not see {box.page_folder}: run `page`")
    if program_there(box) != sums(program()):
        out.append("the page's program in it is another one than this script brings: run `page`")
    out += [f"{path} in it is not as it should be: run `page`" for path, text in PAGE_FILES.items() if box.read(path) != text]
    if box.do("sh", "-c", f"systemctl is-enabled {PAGE} || :").strip() != "enabled":
        out.append("the page does not start with the container: run `page`")
    if box.do("systemctl", "show", "--value", "-p", "NoNewPrivileges", "-p", "PrivateNetwork", PAGE).split() != ["yes", "yes"]:
        out.append(f"the page runs without two of its walls, and something in the container is read after {WALLS}: run `page`")
    if not open_way(box.page_socket):
        out.append(f"{box.page_socket} is not there with mode 600, for its owner alone, or leads nowhere: run `page`")
    said = health(box)
    if not said:
        return [*out, f"the page does not answer: run `page`. Why says `incus exec {box.name} -- journalctl -u {PAGE} -n 40 </dev/null`"]
    if said["network"]:
        out.append("the page could open a connection to a network: run `page`")
    if said["state"] == "failed":
        out.append(f"the page could not read its newest numbers and shows the ones from {said['until']} UTC: `incus exec {box.name} -- journalctl -u {PAGE} -n 40 </dev/null` says why")
    return out


def remove_page(box):
    """All that page() made, and the copy of the numbers. The numbers themselves are somewhere else."""
    found = box.ours()
    with alone(box) if box.folder.is_dir() else contextlib.nullcontext():
        if found and box.page_folder and found["status"] != "Running":
            raise Refused(f"the container {box.name} does not run, so the page's program would stay in it: `setup` first")
        if found:
            for name in (PAGE, GIVEN):
                if name in found["devices"]:
                    incus("config", "device", "remove", box.name, name)
            if found["status"] == "Running":
                box.do("sh", "-c", f"systemctl disable -q --now {PAGE} 2>/dev/null; rm -rf {PROGRAM} {PROGRAM}.new {' '.join(PAGE_FILES)}; "
                                   f"rmdir --ignore-fail-on-non-empty /etc/systemd/system/{UPDATES}.service.d {os.path.dirname(WALLS)} 2>/dev/null; systemctl daemon-reload; userdel {PAGE_USER} 2>/dev/null; :")
        page_files_away(box)
        box.page_socket.unlink(missing_ok=True)
        if found and box.page_folder:       # last, because it says where the rest is
            incus("config", "unset", box.name, PAGE_FOLDER)
            print("took the page away")
    return 0


def page_files_away(box):
    if not box.page_folder:
        return
    folder = Path(box.page_folder)
    for name in ("statistics.sqlite3", "settings.json"):
        (folder / name).unlink(missing_ok=True)
    if folder.is_dir():
        if any(folder.iterdir()):
            print(f"left {folder}: it holds something else. As long as it is there, each backup puts a copy into it")
        else:
            folder.rmdir()


# ------------------------------------------------------------------ check

def check(box):
    findings = findings_of(box)
    for f in findings:
        print(f"FINDING: {f}")
    if findings:
        return 1
    memory = box.look()["state"]["memory"]["usage"]
    print(f"OK: {box.name} runs MySQL {box.sql('SELECT VERSION();')[0][0]} with {memory // 1024 ** 2} MB of memory, file cache included; its tables take "
          f"{box.tables() // 1024 ** 2} of {LARGEST // 1024 ** 2} MB; nothing in it{' but its Tailscale, for the page alone,' if box.tailscale() else ''} listens on a network, and through {box.socket} only "
          f"{USER} gets in. Every security update was in on {day(box.updated())}"
          + (f". The page answers at {box.page_socket} and reads {box.page_folder}" if box.page_folder else ""))
    return 0


def day(moment):
    return time.strftime("%Y-%m-%d", time.gmtime(moment))


def findings_of(box):
    found = box.look()
    if not found:
        return [f"there is no container {box.name}: `setup` makes it"]
    if not box.made(found):
        return [f"the container {box.name} was not made by this script"]
    if found["status"] != "Running":
        return [f"the container {box.name} is {found['status']}: `setup` starts it"]
    out = [f"{k} is {found['config'].get(k)!r} and not {v!r}: run `setup`" for k, v in box.settings.items() if found["config"].get(k) != v]
    out += [f"it has a device this script did not give it: {name}" for name, d in found["expanded_devices"].items()
            if name not in (DEVICE, *(box.page_devices() if box.page_folder else ())) and d["type"] != "nic" and d.get("path") != "/"]
    if found["devices"].get(DEVICE) != box.device():
        out.append(f"its device {DEVICE} is not as it should be: run `setup`")
    tailscale = box.tailscale()
    for line in box.do("ss", "-H", "-ltnp").splitlines():
        where = line.split()[3]
        if not re.match(r"127\.|\[::1\]", where) and not (tailscale and f"%{TUNNEL}:" in where and f",pid={tailscale}," in line):
            out.append(f"something in it listens on {where}")
    if tailscale:
        out += findings_of_tailscale(box)
    out += [f"{path} in it is not as it should be: run `setup`" for path, text in box.files.items() if box.read(path) != text]
    if not box.timed():
        out.append("its security updates do not come by themselves, because their timer is off: run `setup`")
    updated = box.updated()
    if late(updated):
        out.append((f"the last day on which every security update was in is {day(updated)}" if updated else "its security updates were never all in")
                   + f": run `setup`. What stands in the way says `incus exec {box.name} -- journalctl -u {UPDATES} -n 60 </dev/null`")
    if box.do("sh", "-c", "systemctl is-active mysql || :").strip() != "active":
        return [*out, "the server in it does not run: run `setup`"]
    if not box.configured():
        out.append("the server does not run with our settings: run `setup`")
    if box.tables() > FULL * LARGEST:
        out.append(f"the tables take {box.tables() // 1024 ** 2} of {LARGEST // 1024 ** 2} MB. Once they are full, what is recorded "
                   "waits in files and comes in when there is room again")
    accounts = {tuple(r) for r in box.sql("SELECT user, host, plugin, account_locked FROM mysql.user;")}
    if (USER, "localhost", "auth_socket", "N") not in accounts:
        out.append(f"the account {USER} is not as it should be: run `setup`")
    elif box.rights() != RIGHTS:
        out.append(f"the account {USER} has other rights than all on its own databases: run `setup`")
    return out + from_the_host(box, sorted({a[0] for a in accounts} - {USER})) + findings_of_page(box)


def findings_of_tailscale(box):
    """What it brings out has to be the page alone, and to its own network alone. So the page's way in is taken away from what it says, and
    whatever is left is a finding, also a field that only a later Tailscale has. The commands stand in technical/dashboard.md."""
    said = json.loads(box.do("tailscale", "serve", "status", "--json") or "{}")
    page = {"Handlers": {"/": {"Proxy": f"unix:{PAGE_SOCKET}"}}}
    rest = {**said, "Web": {k: v for k, v in (said.get("Web") or {}).items() if v != page},
            "TCP": {k: v for k, v in (said.get("TCP") or {}).items() if v != {"HTTPS": True}},
            "AllowFunnel": any((said.get("AllowFunnel") or {}).values())}
    undo = f": `incus exec {box.name} -- tailscale serve reset </dev/null` closes all of it, then make the page's way in once more"
    out = ["Tailscale in it lets the internet in" + undo] if rest.pop("AllowFunnel") else []
    return out + [f"Tailscale in it brings out something else than the page, {name} {json.dumps(what)}{undo}" for name, what in rest.items() if what]


def from_the_host(box, others):
    """What a client on the host meets: files for their owner only, our account open, every other one closed."""
    files = (box.folder, stat.S_ISDIR, 0o700), (box.connection, stat.S_ISREG, 0o600), (box.socket, stat.S_ISSOCK, 0o600)
    out = [f"{path} is not there with mode {mode:o}, for its owner alone: run `setup`"
           for path, kind, mode in files if not private(path, kind, mode)]
    if box.connection.is_file() and box.connection.read_bytes() != box.how_to_connect():
        out.append(f"{box.connection} does not lead to this server: run `setup`")
    if not answers(box.socket):
        return [*out, f"nobody answers at {box.socket}: run `setup`"]
    said = log_in(box, USER)
    if said is not True:
        return [*out, f"{USER} does not get in through {box.socket} ({said}): run `setup`"]
    for user in others:
        said = log_in(box, user)
        if said is True:
            out.append(f"whoever opens {box.socket} gets in as {user!r} without a password: "
                       "`setup` did not make that account, a person did")
        elif said not in REFUSED:
            raise EnvironmentFault(f"whether {user!r} is closed could not be tried ({said})")
    return out


def log_in(box, user):
    """True, or MySQL's number of why not. With the function the clients use, so that a check that passes says something about them."""
    import store_mysql
    try:
        store_mysql.open_server({"kind": "mysql", "socket": str(box.socket), "user": user}).close()
    except FleetError as e:
        if getattr(e, "number", None) is None:
            raise
        return e.number
    return True


# ------------------------------------------------------------------ remove

def users_of(box):
    """The files by which an install chose this server (`<id>.database.json` beside the data)."""
    for place in sorted({box.folder.parent, box.claims}):
        for path in sorted(place.glob("*.database.json")):
            try:
                chosen = json.loads(path.read_text(encoding="utf-8")).get("socket")
            except (OSError, ValueError, AttributeError):
                raise Refused(f"{path} cannot be read, and it may name this server") from None
            if chosen and os.path.realpath(os.path.expanduser(chosen)) == str(box.socket):
                yield path


def remove(box):
    box.ours()
    users = list(users_of(box))
    if users:
        raise Refused(f"an install still uses this server, says {users[0]}: move its data away first")
    with alone(box) if box.folder.is_dir() else contextlib.nullcontext():
        if box.ours():
            page_files_away(box)        # first, because the container alone says where they are
            incus("delete", "--force", box.name)
            print(f"deleted the container {box.name}")
    for path in (box.connection, box.socket, box.page_socket, box.folder / ".lock"):
        path.unlink(missing_ok=True)
    if box.folder.is_dir():
        if any(box.folder.iterdir()):
            print(f"left {box.folder}: it holds something else")
        else:
            box.folder.rmdir()
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="A MySQL server for the process statistics, in an Incus container of its own.")
    ap.add_argument("mode", choices=("setup", "check", "page", "remove"))
    ap.add_argument("--name", default=NAME, help=f"the container (default: {NAME})")
    ap.add_argument("--folder", help="what the host keeps of it (default: process-statistics/mysql in the claims directory)")
    ap.add_argument("--update-hour", choices=HOURS, metavar="0..23",
                    help="with setup: at half past which hour it installs its security updates and starts the server again, in UTC (default: as it is, and 1 for a new one)")
    ap.add_argument("--remove", action="store_true", help="with page: take the page away again, and nothing else")
    ap.add_argument("--page-folder", help="with page: the folder with the page's numbers and settings (default: the one that this install's hourly backup fills)")
    args = ap.parse_args(argv)
    if args.update_hour and args.mode != "setup":
        ap.error("--update-hour goes with setup")
    if (args.remove or args.page_folder) and args.mode != "page":
        ap.error("--remove and --page-folder go with page")
    try:
        return {"setup": setup, "check": check, "page": remove_page if args.remove else page, "remove": remove}[args.mode](Box(args))
    except FleetError as e:
        print({1: "FINDING", 2: "REFUSED"}.get(e.exit_code, "NO VERDICT") + f": {e}", file=sys.stderr)
        return e.exit_code


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""A MySQL server for the process statistics, in an Incus container of its own. Linux; Python 3 standard library plus fleetlib.

    database_container.py setup [--update-hour H]
    database_container.py check
    database_container.py remove

Each takes --name (the container) and --folder (what the host keeps of it). Only an install that chose MySQL needs any of
this. technical/database-container.md says when to run what. This header holds what the code must keep true.

  * NOTHING LISTENS. The server opens no TCP port, so the container's network interface leads to nobody. Incus carries the
    server's Unix socket into the folder, and who may open that file may use the numbers, as with a SQLite file.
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
  * THE DATA IS NOT THIS SCRIPT'S. process_statistics.py makes, copies and moves the databases, and remove is refused while an
    install still points here.

Exit codes: 0 done; 1 a finding, which the line names; 2 refused, nothing changed; 3 no verdict or an environment fault.
"""

import argparse
import contextlib
import fcntl
import json
import os
import re
import socket
import stat
import subprocess
import sys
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
REFUSED = (1045, 1698, 3118)    # MySQL's numbers for a login it does not let in; the last one is a locked account
WAIT_SECS = 90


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
        self.socket, self.connection = self.folder / "mysql.sock", self.folder / "connection.json"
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


# ------------------------------------------------------------------ check

def check(box):
    findings = findings_of(box)
    for f in findings:
        print(f"FINDING: {f}")
    if findings:
        return 1
    memory = box.look()["state"]["memory"]["usage"]
    print(f"OK: {box.name} runs MySQL {box.sql('SELECT VERSION();')[0][0]} with {memory // 1024 ** 2} MB of memory, file cache included; its tables take "
          f"{box.tables() // 1024 ** 2} of {LARGEST // 1024 ** 2} MB; nothing in it listens on a network, and through {box.socket} only "
          f"{USER} gets in. Every security update was in on {day(box.updated())}")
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
            if name != DEVICE and d["type"] != "nic" and d.get("path") != "/"]
    if found["devices"].get(DEVICE) != box.device():
        out.append(f"its device {DEVICE} is not as it should be: run `setup`")
    for line in box.do("ss", "-H", "-ltn").splitlines():
        where = line.split()[3]
        if not re.match(r"127\.|\[::1\]", where):
            out.append(f"something in it listens on {where}")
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
    return out + from_the_host(box, sorted({a[0] for a in accounts} - {USER}))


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
            incus("delete", "--force", box.name)
            print(f"deleted the container {box.name}")
    for path in (box.connection, box.socket, box.folder / ".lock"):
        path.unlink(missing_ok=True)
    if box.folder.is_dir():
        if any(box.folder.iterdir()):
            print(f"left {box.folder}: it holds something else")
        else:
            box.folder.rmdir()
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="A MySQL server for the process statistics, in an Incus container of its own.")
    ap.add_argument("mode", choices=("setup", "check", "remove"))
    ap.add_argument("--name", default=NAME, help=f"the container (default: {NAME})")
    ap.add_argument("--folder", help="what the host keeps of it (default: process-statistics/mysql in the claims directory)")
    ap.add_argument("--update-hour", choices=HOURS, metavar="0..23",
                    help="with setup: at half past which hour it installs its security updates and starts the server again, in UTC (default: as it is, and 1 for a new one)")
    args = ap.parse_args(argv)
    if args.update_hour and args.mode != "setup":
        ap.error("--update-hour goes with setup")
    try:
        return {"setup": setup, "check": check, "remove": remove}[args.mode](Box(args))
    except FleetError as e:
        print({1: "FINDING", 2: "REFUSED"}.get(e.exit_code, "NO VERDICT") + f": {e}", file=sys.stderr)
        return e.exit_code


if __name__ == "__main__":
    sys.exit(main())

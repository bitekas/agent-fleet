#!/usr/bin/env python3
"""A MySQL server for the process statistics, in an Incus container of its own. Linux; Python 3 standard library plus fleetlib.

    database_container.py setup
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
DEVICE = "statistics"
USER, UID = "process_statistics", "800"     # the account, and the operating system user of the same name in the container
ACCOUNT = f"'{USER}'@'localhost'"
RIGHTS = {f"GRANT USAGE ON *.* TO `{USER}`@`localhost`",
          rf"GRANT ALL PRIVILEGES ON `process\_statistics%`.* TO `{USER}`@`localhost`"}
LARGEST = 4 * 1024 ** 3
FULL = 0.8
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
""",
    "/etc/systemd/journald.conf.d/process-statistics.conf": "[Journal]\nSystemMaxUse=64M\n",
}
# Error-Mode=any: without it an update that reached no server counts as done.
PACKAGES = """set -e
export DEBIAN_FRONTEND=noninteractive
apt="nice -n 19 apt-get -qq -o DPkg::Lock::Timeout=300"
dpkg --configure -a
$apt -o APT::Update::Error-Mode=any update
$apt -y install --no-install-recommends mysql-server
$apt clean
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
        own = (self.look() or {"config": {}})["config"].get(MARK)
        if own and asked not in (None, own):
            raise Refused(f"the container {self.name} has its folder at {own}: leave --folder out")
        self.folder = Path(own or asked or self.claims / "mysql")
        self.socket, self.connection = self.folder / "mysql.sock", self.folder / "connection.json"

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
        return self.sql("SELECT @@skip_networking, @@log_bin, @@innodb_file_per_table, @@innodb_data_file_path LIKE '%:max:%';") \
            == [["1", "0", "0", "1"]]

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
    code = check(box)
    if code == 0:
        print(f"To use it: process_statistics.py move --to mysql --connection {box.connection}")
    return code


def container(box, found):
    """There, with our settings, and running."""
    if not found:
        incus("init", IMAGE, box.name, *(x for k, v in {MARK: box.folder, **SETTINGS}.items() for x in ("-c", f"{k}={v}")))
        print(f"made the container {box.name}")
        found = box.look()
    wrong = {k: v for k, v in SETTINGS.items() if found["config"].get(k) != v}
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
    changed = [path for path, text in FILES.items() if box.read(path) != text]
    for path in changed:
        box.do("sh", "-c", f"mkdir -p {os.path.dirname(path)} && cat > {path}.tmp && mv {path}.tmp {path}", text=FILES[path])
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
          f"{USER} gets in")
    return 0


def findings_of(box):
    found = box.look()
    if not found:
        return [f"there is no container {box.name}: `setup` makes it"]
    if not box.made(found):
        return [f"the container {box.name} was not made by this script"]
    if found["status"] != "Running":
        return [f"the container {box.name} is {found['status']}: `setup` starts it"]
    out = [f"{k} is {found['config'].get(k)!r} and not {v!r}: run `setup`" for k, v in SETTINGS.items() if found["config"].get(k) != v]
    out += [f"it has a device this script did not give it: {name}" for name, d in found["expanded_devices"].items()
            if name != DEVICE and d["type"] != "nic" and d.get("path") != "/"]
    if found["devices"].get(DEVICE) != box.device():
        out.append(f"its device {DEVICE} is not as it should be: run `setup`")
    for line in box.do("ss", "-H", "-ltn").splitlines():
        where = line.split()[3]
        if not re.match(r"127\.|\[::1\]", where):
            out.append(f"something in it listens on {where}")
    out += [f"{path} in it is not as it should be: run `setup`" for path, text in FILES.items() if box.read(path) != text]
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
    args = ap.parse_args(argv)
    try:
        return {"setup": setup, "check": check, "remove": remove}[args.mode](Box(args))
    except FleetError as e:
        print({1: "FINDING", 2: "REFUSED"}.get(e.exit_code, "NO VERDICT") + f": {e}", file=sys.stderr)
        return e.exit_code


if __name__ == "__main__":
    sys.exit(main())

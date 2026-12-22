#!/usr/bin/env python3
"""Update every machine of the stack in one go: the CI workers finish their jobs and
take no more, each machine is updated, restarted or powered off, and proven, and the
workers get jobs again. The procedure is SKILL.md's; this header is what the code
must keep.

    update.py check
    update.py start --requester <chat id> --post-to <address> --end restart|off
                    [--drain-minutes N]
    update.py status [--wait SECS]
    update.py answer --by <chat id> --machine <name> --say wait|cancel-job|leave-out
    update.py run [--wait SECS] [--anyway-by <chat id>]
    update.py finish [--dry-run] [--wait SECS] [--anyway-by <chat id>]
    update.py verify [--wait SECS]
    update.py cancel --by <chat id>

EXIT CODES. An answer always has its result line first on stdout.

    0  done, or the update is where its result line says and nothing is wrong
    1  the answer is no: NOT-READY, ALREADY-OPEN, NONE (status, cancel), DIED, FAILED,
       NOT-PROVEN, HELD-BY
    2  refusing: <why>, on stderr; nothing was changed
    3  NO VERDICT: <why>, on stderr: the environment is wrong, or a crash
    4  time is up: ASK (a CI job outlasts the limit), NOT-DRAINED, NOT-ALL-OUT
    5  PERSON: no agent can do this here; the line holds the command a person runs

EXIT 1 WITH NO RESULT LINE IS A CRASH. main() maps every exception to 3; do not
narrow it, or a crash reads as an answer.

THE RECORD is <claims_dir>/update-stack/open.json, one for the host
(fleetlib.hostrecord), and <id>/<machine>.log beside it is what each machine said.
What holds this one up:

  * THE LOCK IS HELD FOR AS LONG AS SOMEBODY IS AT WORK: the job for the whole
    update, `verify` for the whole proof. Whoever holds it is the only writer, so a
    held lock IS a live job (held), it goes when the process dies however it dies,
    and a second job cannot start. Everybody else reads the record without it.
  * THE RECORD STAYS OPEN ACROSS A RESTART, unlike the fleet shutdown's: it alone
    says which runners are drained and what their labels were. Only a proof, a
    cancel, or everything left out closes it.
  * A RUNNER'S LABELS ARE SAVED ONCE, BEFORE THE FIRST CHANGE. Read again later they
    are the drained label, and the runner would never get a job again; for the same
    reason `check` refuses a runner that already carries it.
  * NOTHING IS STOPPED WHILE A JOB RUNS, and at the limit a person decides.
  * EACH WAY TO DRAIN IS ONE CLASS (Label, Slot), and nothing else knows how it
    works: both rest on behaviour of GitHub and systemd that real runners must show.
  * NO RUNNER GETS WORK BEFORE ITS MACHINE IS PROVEN (settle), and a proof that did
    not answer in time is no proof.
  * A STEP THAT IS DONE IS NOT REPEATED (Machine.step): `before` is a snapshot, and
    taken again on a resumed update it would replace the good state by the broken one.
  * THE AGENT HOST GOES LAST: it carries the agent that notices when another machine
    does not come back.
  * A MACHINE IS RESTARTED ONCE, told by its boot id, which the record has from before.
  * A PASSWORD GOES THROUGH STANDARD INPUT ONLY: never an argument, never a log line.
"""

import argparse
import contextlib
import fcntl
import fnmatch
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

FLEET_ROOT = Path(os.path.realpath(__file__)).parents[3]
sys.path.insert(0, str(FLEET_ROOT / "lib"))

from fleetlib import EnvironmentFault, FleetError, Refused, hostrecord, paths, services  # noqa: E402
from fleetlib.hostrecord import admin, boot, caller, close, iso, locked, now, save  # noqa: E402

SKILL = "update-stack"
SHUTDOWN = "fleet-shutdown"
SHUTDOWN_PY = FLEET_ROOT / ".claude/skills/fleet-shutdown/shutdown.py"
DRAINED_LABEL = "update-stack-drained"

TAKING, DRAINING, DRAINED, RETURNED = "taking", "draining", "drained", "returned"
WAITING, UPDATING, PERSON, FAILED, UPDATED, OFF, PROVEN, LEFT_OUT = (
    "waiting", "updating", "person", "failed", "updated", "off", "proven", "left-out")

POLL_SECS = float(os.environ.get("UPDATE_STACK_POLL_SECS", 10))  # the test's seam
IDLE_SECS = 60       # a runner is idle when two looks this far apart both say so
QUICK_SECS = 120     # a command that only asks, a proof command among them
LONG_SECS = 7200     # one package or system-update command
STOP_SECS = 300      # what a unit may take to stop, and a machine to power off
CANCEL_MINUTES = 15  # what a cancelled job gets to end before the question comes back
QUEUED_HOURS = 20    # GitHub gives up on a job queued for 24

# In the shell of each machine; the two variables are the test's seam.
BOOT_ID = {"linux": 'cat "${FLEET_PROC:-/proc}/sys/kernel/random/boot_id"', "macos": "sysctl -n kern.bootsessionuuid"}
AUDIT = 'a=$(dpkg --audit 2>&1) && [ -z "$a" ] || { echo "dpkg --audit: ${a:-failed}"; exit 1; }; '
NEWEST = 'k=$(ls "${FLEET_BOOT:-/boot}"/vmlinuz-* 2>/dev/null | sort -V | tail -n 1); v=${k##*/vmlinuz-}; '
BOOTABLE = (AUDIT + NEWEST + '[ -z "$k" ] || { [ -s "$k" ] && [ -s "${k%/*}/initrd.img-$v" ]; } || '
            '{ echo "the newest kernel, $v, is not whole or has no initrd"; exit 1; }')
BOOTED = (AUDIT + NEWEST + '[ -z "$k" ] || [ "$(uname -r)" = "$v" ] || '
          '{ echo "runs kernel $(uname -r), not the newest, $v"; exit 1; }')
# What apt says is read in English, by apt(), pending() and survey().
APT_ENV = "env LC_ALL=C DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l"
UPGRADE = ("apt-get -y -q -o DPkg::Lock::Timeout=600 -o Dpkg::Options::=--force-confdef "
           "-o Dpkg::Options::=--force-confold --with-new-pkgs upgrade")


class Failed(FleetError):
    """A step on one machine did not work; the other machines go on."""


class NeedsPerson(FleetError):
    """The command only a person may run there."""


class GitHub(EnvironmentFault):
    """GitHub refused, with the HTTP status it gave, or None."""

    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------ commands

def execute(argv, secs=QUICK_SECS, log=None, text=None):
    """(exit code, output); the code is None when the time was up. With a log, both of
    the command's streams go there, and are the output. Without one it is a question:
    the output is what it printed, and its warnings (ssh has some) only when it failed.
    Files, not pipes, so nothing the command leaves behind can hold this up."""
    with (open(log, "a+b") if log else tempfile.TemporaryFile()) as out, tempfile.TemporaryFile() as err:
        if log:
            out.write(f"\n== {iso(now())} {shlex.join(argv)}\n".encode())
            out.flush()
        start = out.seek(0, os.SEEK_END)
        try:
            p = subprocess.Popen(argv, stdin=subprocess.DEVNULL if text is None else subprocess.PIPE,
                                 stdout=out, stderr=subprocess.STDOUT if log else err, start_new_session=True)
        except OSError as e:
            return 127, f"{argv[0]}: {e.strerror}"
        code, said = None, f"no end within {secs} s\n"
        try:
            p.communicate(None if text is None else text.encode(), timeout=secs)
            code, said = p.returncode, ""
        except subprocess.TimeoutExpired:
            # What runs as root may not be killed from here, and is left running.
            with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                os.killpg(p.pid, signal.SIGKILL)
                p.wait(timeout=10)
        out.seek(start)
        err.seek(0)
        return code, (said + (out.read() + (err.read() if code else b"")).decode(errors="replace")).strip()


def tail(text):
    return " | ".join(text.strip().splitlines()[-3:])[-400:]


def failure(code, said):
    return tail(said) if code is None else f"exit {code}: {tail(said)}"


def gh(*args):
    """GitHub's parsed answer, or None when it is empty."""
    try:
        p = subprocess.run(["gh", "api", *args], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=QUICK_SECS)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GitHub(f"gh api: {type(e).__name__}: {e}", None) from None
    if p.returncode:
        status = re.search(r"\(HTTP (\d+)\)", p.stderr)
        raise GitHub(f"gh api {' '.join(args)}: {failure(p.returncode, p.stderr)}", status and int(status[1]))
    return json.loads(p.stdout) if p.stdout.strip() else None


def listing(path, key):
    out, page = [], 1
    while True:
        r = gh(f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")
        out += r[key]
        if not r[key] or len(out) >= r["total_count"]:
            return out
        page += 1


# ------------------------------------------------------------------ config

MACHINE = {"brew": "brew", "hold": [], "guest": False, "before": [], "owner": "", "owner_password_file": "",
           "back_minutes": 15, "proof": [], "console": ""}


def config():
    """(drain_minutes, {name: machine}, runner rows) of the install's config.json."""
    path = paths.skill_context(SKILL) / "config.json"
    try:
        c = json.loads(path.read_text(encoding="utf-8"))
        machines = {m["name"]: {**MACHINE, **m} for m in c["machines"]}
        for m in machines.values():
            m["reach"], m["root"]
            if set(m["update"]) - {"linux": {"apt"}, "macos": {"brew", "macos"}}[m["os"]]:
                raise ValueError(f"{m['name']}: update {m['update']} on {m['os']}")
            if "macos" in m["update"] and not m["reach"]:
                raise ValueError("a macOS update restarts the machine, and the agent host's would end its own job")
        if len([m for m in machines.values() if not m["reach"]]) != 1:
            raise ValueError("exactly one machine, the agent host, has an empty reach")
        for r in c["runners"]:
            r["repo"], r["name"], machines[r["machine"]], WAYS[r["drain"]], r["drain"] == "label" or r["unit"]
        return int(c["drain_minutes"]), machines, c["runners"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise EnvironmentFault(f"{path} cannot be used ({type(e).__name__}: {e})") from None


def host_of(machines):
    return next(name for name, m in machines.items() if not m["reach"])


# ------------------------------------------------------------------ the record

def shape(rec):
    rec["id"], rec["boot"], rec["requester"], rec["post_to"], rec["end"], rec["job"], rec["cancelled_by"], rec["host"]
    for r in rec["runners"]:
        r["repo"], r["name"], r["machine"], r["idle_since"], WAYS[r["drain"]]
        if r["state"] not in (TAKING, DRAINING, DRAINED, RETURNED):
            raise ValueError("a runner in no known state")
    for m in rec["machines"].values():
        m["done"], m["boot_before"], datetime.fromisoformat(m["deadline"])
        if m["state"] not in (WAITING, UPDATING, PERSON, FAILED, UPDATED, OFF, PROVEN, LEFT_OUT):
            raise ValueError("a machine in no known state")


def load(d):
    return hostrecord.load(d, shape)


def open_record(d):
    rec = load(d)
    if rec is None:
        raise Refused("no update of the stack is open")
    return rec


def held(d):
    """Whether somebody is at work: the job, a drain, a proof. A shared lock, so two
    that ask at once do not see each other."""
    with open(d / hostrecord.claim_module().LOCK_NAME, "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True


def standing(d):
    """(record, whether somebody is at work), which fit together: a job writes its end
    before it lets go of the lock, so one that ended between two looks is not DIED."""
    while True:
        at_work, rec = held(d), load(d)
        if held(d) == at_work:
            return rec, at_work


def trying(d):
    """locked() for one that does something else when the lock is taken (`.acquired`)."""
    return hostrecord.claim_module()._DirLock(str(d), blocking=False)


def undrained(rec):
    """The runners still to drain: not those of a machine left out, whatever their state."""
    return [r for r in rec["runners"] if r["state"] in (TAKING, DRAINING)
            and rec["machines"][r["machine"]]["state"] != LEFT_OUT]


def late(rec):
    """The machines past their limit with a runner still at work."""
    return [m for m in sorted({r["machine"] for r in undrained(rec)})
            if now() > datetime.fromisoformat(rec["machines"][m]["deadline"])]


def host_stays(rec):
    return rec["machines"][rec["host"]]["state"] == LEFT_OUT


def settling(rec):
    """Whether only the proof is left: after the agent host's restart, or a cancel."""
    return bool(rec["cancelled_by"]) or rec["boot"] != boot()


def provable(rec):
    """settling(), or the job is through and the agent host, left out, does not restart."""
    return settling(rec) or bool(host_stays(rec) and rec["job"] and rec["job"]["ended_at"])


def fleet_shutdown():
    """The open fleet shutdown whose last step is this skill's, or None."""
    rec = hostrecord.load(hostrecord.state_dir(SHUTDOWN), lambda r: (r["boot"], r["machine"], r["agents"], r["down_at"]))
    return rec if rec and rec["boot"] == boot() and not rec["down_at"] and rec.get("first") == SKILL else None


# ------------------------------------------------------------------ draining, one class per way
# UNVERIFIED on real runners, both. What each rests on is its docstring's first paragraph.

class Label:
    """A runner that stays registered: a systemd unit, a LaunchAgent, a LaunchDaemon.

    Rests on: a runner whose custom labels were replaced gets no new job, also one
    already waiting, and gets jobs again once they are back. A workflow that asks for
    `self-hosted` alone would still reach it: GitHub does not let that label go."""

    @staticmethod
    def path(r):
        return f"repos/{r['repo']}/actions/runners/{r['id']}"

    @staticmethod
    def put(r, labels):
        gh("-X", "PUT", f"{Label.path(r)}/labels", *(x for name in labels for x in ("-f", f"labels[]={name}")))

    @staticmethod
    def take(r, m):
        Label.put(r, [DRAINED_LABEL])

    @staticmethod
    def idle(r, m):
        return not gh(Label.path(r))["busy"]

    @staticmethod
    def stop(r, m):
        """Nothing: it is idle, and it comes back with its machine."""

    @staticmethod
    def give_back(r, m):
        Label.put(r, r["labels"])

    @staticmethod
    def online(r, m):
        return gh(Label.path(r))["status"] == "online"


class Slot:
    """A supervisor that registers a new one-job runner each time: `unit` on the machine.

    Rests on: a SIGSTOP to the unit's main process stops it from registering another
    runner while the job's container goes on; GitHub refuses with 422 to delete a
    runner at work; and a stopped or frozen supervisor starts again as below."""

    @staticmethod
    def must(r, m, script):
        code, said = execute(argv_on(m, script), STOP_SECS)
        if code != 0:
            raise EnvironmentFault(f"{r['unit']} on {m['name']}: {tail(said)}")

    @staticmethod
    def systemctl(m):
        return f"{m['root']} systemctl".strip()

    @staticmethod
    def take(r, m):
        c = Slot.systemctl(m)
        Slot.must(r, m, f"{c} disable {r['unit']} && {c} kill --kill-whom=main -s SIGSTOP {r['unit']}")

    @staticmethod
    def registered(r):
        return [x for x in listing(f"repos/{r['repo']}/actions/runners", "runners")
                if fnmatch.fnmatchcase(x["name"], r["name"])]

    @staticmethod
    def idle(r, m):
        """Deletes the registrations no job uses, so that none can arrive."""
        for x in Slot.registered(r):
            if x["busy"]:
                return False
            try:
                gh("-X", "DELETE", f"repos/{r['repo']}/actions/runners/{x['id']}")
            except GitHub as e:
                if e.status == 422:
                    return False
                if e.status != 404:
                    raise
        return True

    @staticmethod
    def stop(r, m):
        Slot.must(r, m, f"{Slot.systemctl(m)} stop {r['unit']}")

    @staticmethod
    def give_back(r, m):
        """The SIGCONT comes first: a slot given back before it was stopped is still
        frozen, and starting an active unit does nothing."""
        c, u = Slot.systemctl(m), r["unit"]
        Slot.must(r, m, f"if systemctl is-active --quiet {u}; then {c} kill --kill-whom=main -s SIGCONT {u}; fi && "
                        f"{c} enable --now {u} && systemctl is-active {u}")

    @staticmethod
    def online(r, m):
        return any(x["status"] == "online" for x in Slot.registered(r))


WAYS = {"label": Label, "slot": Slot}


def drain(d, rec, machines):
    """Take every runner that was not taken yet, and see which have finished. One that
    raises stays as it is and the others go on: a note for each such runner."""
    notes = []
    for r in undrained(rec):
        way, m = WAYS[r["drain"]], machines[r["machine"]]
        try:
            if r["state"] == TAKING:
                way.take(r, m)
                r["state"] = DRAINING
            elif not way.idle(r, m):
                r["idle_since"] = None
            elif r["idle_since"] is None:
                r["idle_since"] = iso(now())
            elif now() - datetime.fromisoformat(r["idle_since"]) >= timedelta(seconds=IDLE_SECS):
                way.stop(r, m)
                r["state"] = DRAINED
        except FleetError as e:
            notes.append(f"note: the runner {r['name']} on {r['machine']} stays {r['state']}, and status tries again: {e}")
        save(d, rec)
    return notes


def give_back(d, rec, name, m):
    for r in rec["runners"]:
        if r["machine"] == name and r["state"] != RETURNED:
            WAYS[r["drain"]].give_back(r, m)
            r["state"] = RETURNED
            save(d, rec)


def release(d, rec, name, m):
    """give_back() for a machine that is left out: why its workers have no work yet, or
    None. It never raises, so the next machine gets its turn."""
    try:
        give_back(d, rec, name, m)
    except FleetError as e:
        return f"its CI workers did not get their work back: {e}"


def jobs_on(runners):
    """[(repo, job)] GitHub has running on these runners. A run is `queued` to GitHub
    while one of its jobs waits, also when another one runs."""
    return [(repo, j) for repo in sorted({r["repo"] for r in runners}) for status in ("in_progress", "queued")
            for run in listing(f"repos/{repo}/actions/runs?status={status}", "workflow_runs")
            for j in listing(f"repos/{repo}/actions/runs/{run['id']}/jobs", "jobs")
            if j["status"] == "in_progress" and any(
                r["repo"] == repo and fnmatch.fnmatchcase(j["runner_name"] or "", r["name"]) for r in runners)]


# ------------------------------------------------------------------ one machine

def argv_on(m, script):
    """The argv that runs a shell script on the machine. ssh hands the far shell one
    string, so there it is quoted once more; every other way in passes the words on."""
    reach, sh = shlex.split(m["reach"]), ["sh", "-c", script]
    if reach and os.path.basename(reach[0]) == "ssh":
        return [*reach, shlex.join(sh)]
    return [*reach, *sh]


class Machine:
    def __init__(self, d, rec, m):
        self.d, self.rec, self.m, self.name = d, rec, m, m["name"]
        self.s = rec["machines"][self.name]
        self.log = d / rec["id"] / f"{self.name}.log"
        self.log.parent.mkdir(mode=0o700, exist_ok=True)

    def sh(self, script, secs=QUICK_SECS, text=None, log=True):
        return execute(argv_on(self.m, script), secs, self.log if log else None, text)

    def must(self, script, secs=QUICK_SECS, log=True):
        code, said = self.sh(script, secs, log=log)
        if code != 0:
            raise Failed(f"{script.split(' -o ')[0][:120]}: {failure(code, said)}")
        return said

    def as_root(self, command):
        if self.m["root"] == PERSON:
            raise NeedsPerson(f"sudo {command}")
        return f"{self.m['root']} {command}".strip()

    def boot_id(self):
        """Its boot id, or None when it does not answer."""
        code, said = self.sh(BOOT_ID[self.m["os"]], log=False)
        return said or None if code == 0 else None

    def note(self, text):
        self.s["notes"] = [*(n for n in self.s["notes"] if n != text), text]

    def step(self, what, act):
        if what in self.s["done"]:
            return
        self.s["step"] = what
        save(self.d, self.rec)
        act()
        self.s["done"].append(what)
        self.s["todo"] = None
        save(self.d, self.rec)

    # ------------------------------------------------------------ the update

    def update(self):
        self.s.update(state=UPDATING, error=None)
        try:
            self.still_idle()
            self.step("before", self.before)
            for item in self.m["update"]:
                try:
                    self.step(item, getattr(self, item))
                except Failed as e:
                    if item == "apt":  # half-installed packages may not boot
                        raise
                    self.note(f"{item} not done: {e}")  # and the proof decides
            self.s["step"] = "check before the restart"
            why = self.unbootable()
            if why:
                raise Failed(why)
            if self.name == self.rec["host"] or self.m["guest"]:
                self.remember_boot()
                self.s["state"] = UPDATED
            elif self.rec["end"] == "off":
                self.step("power off", self.power_off)
                self.s["state"] = OFF
            else:
                self.step("restart", self.restart)
                self.step("proof", self.proof)
        except NeedsPerson as e:
            self.s.update(state=PERSON, todo=str(e))
        except FleetError as e:
            self.s.update(state=FAILED, error=f"{self.s['step']}: {e}")
        save(self.d, self.rec)

    def unbootable(self):
        """Why it must not be restarted as it is, or None."""
        code, said = self.sh(BOOTABLE) if self.m["os"] == "linux" else (0, "")
        return None if code == 0 else failure(code, said)

    def still_idle(self):
        """A drained runner at work means draining did not hold; restarting its machine
        would kill the job."""
        self.s["step"] = "idle"
        for r in self.rec["runners"]:
            if r["machine"] == self.name and r["state"] == DRAINED and not WAYS[r["drain"]].idle(r, self.m):
                raise Failed(f"the runner {r['name']} was drained and has a job again; nothing was touched")

    def before(self):
        for line in self.m["before"]:
            code, said = execute(shlex.split(line), LONG_SECS, self.log)
            if code != 0:
                raise Failed(f"{line}: {failure(code, said)}")

    def apt(self):
        if self.m["root"] == PERSON:
            done = self.s["todo"] and re.search(r"^0 upgraded, 0 newly installed", self.pending("apt"), re.M)
            return None if done else self.as_root("apt-get update && sudo apt-get --with-new-pkgs upgrade")
        self.must(self.as_root(f"{APT_ENV} dpkg --configure -a"), LONG_SECS)
        self.must(self.as_root(f"{APT_ENV} apt-get -q update --error-on=any"), LONG_SECS)
        try:
            said = self.must(self.as_root(f"{APT_ENV} {UPGRADE}"), LONG_SECS)
        except Failed:
            self.sh(self.as_root(f"{APT_ENV} apt-get -y -q --no-remove -f install"), LONG_SECS)
            raise
        kept = re.search(r"kept back:\n((?:  .*\n?)+)", said)
        if kept:
            self.note(f"kept back: {' '.join(kept[1].split())}")

    def brew(self):
        b, hold = self.m["brew"], self.m["hold"]
        self.must(f"{b} update", LONG_SECS)
        for name in hold:
            self.must(f"{b} pin {shlex.quote(name)}")
        names = [n for n in self.pending("brew").split() if n.rsplit("/", 1)[-1] not in hold]
        if names:  # with none named, it would upgrade everything
            self.must(f"{b} upgrade --formula --no-ask {shlex.join(names)}", LONG_SECS)

    def macos(self):
        """The one update offered for the installed major version. It restarts the machine."""
        found = self.macos_offer()
        if not found:
            return
        label, version = found
        command = f"softwareupdate --install {shlex.quote(label)} --restart"
        if not self.m["owner_password_file"] or self.m["root"] == PERSON:
            raise Failed(f"macOS {version} waits for a person, on {self.name}: sudo {command}")
        path = paths.resolve_config_path(self.m["owner_password_file"], paths.skill_context(SKILL) / "config.json")
        try:
            password = Path(path).read_text(encoding="utf-8").rstrip("\n")
        except OSError as e:
            raise Failed(f"owner_password_file: {e.strerror}") from None
        self.remember_boot()
        self.tell(f"{command} --user {shlex.quote(self.m['owner'])} --stdinpass", LONG_SECS, password + "\n")
        self.back()
        have = self.must("sw_vers -productVersion", log=False)
        if have != version:
            raise Failed(f"macOS is still {have}, not {version}")

    def macos_offer(self):
        """(label, version) `softwareupdate` offers for the installed major, or None."""
        said = self.must("sw_vers -productVersion; softwareupdate --list 2>&1", 600, log=False)
        major = re.escape(said.split(".", 1)[0])
        found = re.search(rf"^\* Label: (.+)\n\s*Title: macOS[^,\n]*, Version: ({major}(?:\.\d+)*),", said, re.M)
        return found and found.groups()

    def pending(self, item):
        """What would be updated, as text."""
        if item == "macos":
            found = self.macos_offer()
            return f"macOS {found[1]}" if found else ""
        return self.must("LC_ALL=C apt-get -s --with-new-pkgs upgrade" if item == "apt"
                         else f"{self.m['brew']} outdated --formula --quiet", log=False)

    # ------------------------------------------------------------ the restart, and the proof

    def remember_boot(self):
        if self.s["boot_before"] is None:
            self.s["boot_before"] = self.boot_id()
            if self.s["boot_before"] is None:
                raise Failed(self.gone())
            save(self.d, self.rec)

    def gone(self, after=""):
        return f"it does not answer{after}" + (f"; its console: {self.m['console']}" if self.m["console"] else "")

    def tell(self, command, secs=QUICK_SECS, text=None):
        """Run what takes the machine down, and maybe its own answer with it."""
        code, said = self.sh(self.as_root(command), secs, text)
        if code not in (0, 255, None):
            raise Failed(f"{command}: {failure(code, said)}")

    def restart(self):
        self.remember_boot()
        if self.boot_id() == self.s["boot_before"]:
            self.tell("shutdown -r now")
        self.back()

    def back(self):
        until, seen = time.monotonic() + 60 * self.m["back_minutes"], None
        while True:
            seen = self.boot_id()
            if seen not in (None, self.s["boot_before"]):
                return
            if time.monotonic() >= until:
                raise Failed("it did not restart" if seen else self.gone(f" {self.m['back_minutes']} minutes after "
                                                                         "its restart"))
            time.sleep(POLL_SECS)

    def power_off(self):
        self.remember_boot()
        if self.boot_id() is not None:
            self.tell("shutdown -h now")
        until, misses = time.monotonic() + STOP_SECS, 0
        while misses < 2:  # one unanswered look can be the network's
            misses = 0 if self.boot_id() else misses + 1
            if time.monotonic() >= until:
                raise Failed("it was told to power off and still answers")
            time.sleep(POLL_SECS)

    def proof(self):
        until = time.monotonic() + 60 * self.m["back_minutes"]
        while True:
            why = self.settle()
            if why is None:
                return
            if time.monotonic() >= until:
                raise Failed(why)
            time.sleep(POLL_SECS)

    def settle(self):
        """why_not(), and a look that failed is one more reason to look again: right after
        a boot the network, GitHub or the service manager may not answer yet."""
        try:
            return self.why_not()
        except FleetError as e:
            return str(e)

    def why_not(self):
        """Prove the machine, then give its runners work: why not yet, or None. GitHub
        shows a runner offline for a while after its machine is back, so the caller
        asks again until its time is up."""
        why = self.unproven()
        if why:
            return why
        give_back(self.d, self.rec, self.name, self.m)
        for r in self.rec["runners"]:
            if r["machine"] == self.name and r["drain"] == "slot" and not Slot.online(r, self.m):
                return f"no runner {r['name']} is online"
        self.s["state"] = PROVEN
        save(self.d, self.rec)
        return None

    def unproven(self):
        seen, after_boot = self.boot_id(), not self.rec["cancelled_by"]
        if seen is None:
            return self.gone()
        if after_boot and seen == self.s["boot_before"]:
            return "it has not restarted"
        if self.m["os"] == "linux":
            code, said = self.sh(BOOTED if after_boot else AUDIT)
            if code != 0:
                return failure(code, said)
        for line in self.m["proof"]:
            code, said = execute(shlex.split(line), QUICK_SECS, self.log)
            if code != 0:
                return f"{line}: {failure(code, said)}"
        for r in self.rec["runners"]:
            if r["machine"] == self.name and r["drain"] == "label" and not Label.online(r, self.m):
                return f"the runner {r['name']} is not online"
        if self.name == self.rec["host"]:
            down = [a for a in self.rec["agents"] if not agent_up(a)]
            if down:
                return f"not up: {', '.join(down)}"
        return None


def agent_up(agent):
    unit = services.unit("session", agent)
    return any(services.status(unit, scope)["active"] == "active" for scope in ("system", "user"))


# ------------------------------------------------------------------ what the record says

def told(rec, name):
    s = rec["machines"][name]
    items = [x for x in ("apt", "brew", "macos") if x in s["done"]]
    changed = f"updated ({', '.join(items)})" if items else "not updated"
    text = {WAITING: changed, UPDATING: f"{changed}, at the step {s['step']}", UPDATED: f"{changed}, not restarted yet",
            OFF: f"{changed} and powered off", PROVEN: f"{changed} and proven", LEFT_OUT: "left out",
            FAILED: f"{changed}, FAILED", PERSON: f"{changed}, a person runs there: {s['todo']}"}[s["state"]]
    earlier = "earlier: " if s["state"] == PROVEN else ""
    return f"{name}: " + "; ".join([text, *([earlier + s["error"]] if s["error"] else []), *s["notes"]])


def result(rec):
    return ". ".join(told(rec, name) for name in rec["machines"])


def question(rec, machine):
    runners = [r for r in undrained(rec) if r["machine"] == machine]
    jobs = "; ".join(f"{j['name']}, since {j['started_at']}: {j['html_url']}" for _, j in jobs_on(runners))
    why = f"still has CI work: {jobs}" if jobs else f"is not drained yet: {', '.join(r['name'] for r in runners)}"
    others = ", ".join(x for x in left_out_with(rec, machine) if x != machine)
    if others:
        others = f", and with it {others}, which restarts together with it"
    return (f"{machine} {why}. Nothing is stopped until you answer. Say \"wait\" for another {rec['drain_minutes']} minutes, "
            "\"cancel the job\" (GitHub cancels its whole workflow run, every other job in it too; the run can be started "
            f"again), or \"leave {machine} out\" of this update{others}.")


def left_out_with(rec, machine):
    """A guest restarts with its host, so neither is updated without the other."""
    together = [rec["host"], *(x for x, s in rec["machines"].items() if s["guest"])]
    return together if machine in together else [machine]


def stop_the_fleet(rec):
    return (f"shutdown.py start --machine {rec['end']} --first {SKILL} --requester {rec['requester']} "
            f"--post-to {rec['post_to']}, then /fleet-shutdown section 3")


def report(d, rec, at_work=False):
    """(exit code, the result line, the lines after it) for where the update stands."""
    post = f"post to: {rec['post_to']}"
    lines = [told(rec, name) for name in rec["machines"]] + [f"runner {r['name']}: {r['state']}" for r in rec["runners"]]
    states = {name: s["state"] for name, s in rec["machines"].items()}

    def answer(code, first, step, *more):
        return code, first, [*lines, *more, f"next: {step}"]

    if settling(rec):
        return answer(0, f"PROVING {rec['id']}", "update.py verify --wait 540")
    asking = late(rec)
    if asking:
        return answer(4, f"ASK {', '.join(asking)}", "post the message once, then update.py status --wait 540; "
                      "a fleet admin's answer goes to update.py answer",
                      f"{post}, addressed to {rec['requester']}", *(f"message: {question(rec, m)}" for m in asking))
    if undrained(rec):
        return answer(0, f"DRAINING {rec['id']}", "go on with your work; update.py status --wait 540 returns when "
                      "every runner is drained")
    if rec["job"] is None:
        if host_stays(rec):
            step = "update.py run"
        elif fleet_shutdown():
            step = "/fleet-shutdown section 3; its last agent runs update.py run"
        else:
            step = stop_the_fleet(rec)
        return answer(0, f"DRAINED {rec['id']}", step)
    at = next((x for x, state in states.items() if state == UPDATING), None)
    at = f"{at} {rec['machines'][at]['step']}" if at else rec["id"]
    if rec["job"]["ended_at"] is None:
        if at_work:
            return answer(0, f"UPDATING {at}", "update.py status --wait 540")
        return answer(1, f"DIED {at}", f"read {d / rec['id']}/job.log, then update.py run, which goes on at that step")
    bad = {state: [x for x, s in states.items() if s == state] for state in (FAILED, PERSON)}
    go_on = {UPDATED: "update.py finish --dry-run, post its message, then update.py finish" if fleet_shutdown()
             else stop_the_fleet(rec),  # it was cancelled by itself, and the agents work again
             LEFT_OUT: "update.py verify --wait 540"}.get(
                 states[rec["host"]], "a fleet admin's cancel, update.py cancel --by <chat id>")
    if bad[FAILED]:
        return answer(1, f"FAILED {', '.join(bad[FAILED])}", f"post the message; repair it (logs: {d / rec['id']}), then "
                      f"update.py run. Or go on without: {go_on}", post, f"message: {result(rec)}")
    if bad[PERSON]:
        return answer(5, f"PERSON {', '.join(bad[PERSON])}", "post the message; when the person has run it, update.py run. "
                      f"Or go on without: {go_on}", post, f"message: {result(rec)}")
    return answer(0, f"UPDATED {rec['id']}", go_on)


# ------------------------------------------------------------------ modes

def survey(machines, rows):
    """(what stands in the way, what to tell, the record's runners); changes nothing."""
    bad, lines, runners = [], [], []
    with tempfile.TemporaryDirectory(prefix="update-stack-check-") as tmp:
        for name, m in machines.items():
            x = Machine(Path(tmp), {"id": "check", "host": host_of(machines), "machines": {name: fresh(m, 0)}, "runners": []}, m)
            if x.boot_id() is None:
                bad.append(f"{name}: {x.gone()}")
                continue
            try:
                if m["root"] == PERSON:
                    lines.append(f"{name}: a person runs what needs root there, the restart included")
                else:
                    x.must(x.as_root("true"))
                for item in m["update"]:
                    said = x.pending(item)
                    if item == "apt":
                        said = next((ln for ln in said.splitlines() if " upgraded, " in ln), "")
                    lines.append(f"{name}: {item}: {' '.join(said.split()) or 'nothing to update'}")
                if "macos" in m["update"] and not m["owner_password_file"]:
                    lines.append(f"{name}: no owner_password_file, so a person installs a macOS update")
            except Failed as e:
                bad.append(f"{name}: {e}")
    registered = {}
    for repo in dict.fromkeys(row["repo"] for row in rows):
        if not (gh(f"repos/{repo}").get("permissions") or {}).get("admin"):
            bad.append(f"{repo}: gh's account is no admin there, so its runners cannot be drained")
        else:
            registered[repo] = listing(f"repos/{repo}/actions/runners", "runners")
    for row in rows:
        if row["repo"] not in registered or any(b.startswith(f"{row['machine']}: ") for b in bad):
            continue
        found = [x for x in registered[row["repo"]] if fnmatch.fnmatchcase(x["name"], row["name"])]
        base = {"repo": row["repo"], "machine": row["machine"], "drain": row["drain"], "state": TAKING, "idle_since": None}
        if row["drain"] == "slot":
            code, said = execute(argv_on(machines[row["machine"]], f"systemctl is-active {row['unit']}"))
            if code != 0:
                bad.append(f"{row['machine']}: {row['unit']} is not active: {failure(code, said)}")
            runners.append({**base, "name": row["name"], "unit": row["unit"]})
        elif not found:
            bad.append(f"{row['repo']}: no runner is named {row['name']}")
        for x in found:
            if row["drain"] == "label":
                labels = [ln["name"] for ln in x["labels"] if ln["type"] == "custom"]
                if x["status"] != "online":
                    bad.append(f"{x['name']}: it is {x['status']}, so it could not be proven afterwards")
                elif not labels:
                    bad.append(f"{x['name']}: it has no custom label, so it cannot be drained")
                elif DRAINED_LABEL in labels:
                    bad.append(f"{x['name']}: it carries {DRAINED_LABEL} from an update whose record is gone; "
                               "give it its own labels back on GitHub first")
                runners.append({**base, "name": x["name"], "id": x["id"], "labels": labels})
            lines.append(f"runner {x['name']} on {row['machine']}: {x['status']}{', at work' if x['busy'] else ''}")
    lines += [f"running: {j['name']} on {j['runner_name']}, since {j['started_at']}: {j['html_url']}"
              for _, j in (jobs_on(runners) if any(x["busy"] for rs in registered.values() for x in rs) else [])]
    return bad, lines, runners


def fresh(m, minutes):
    return {"state": WAITING, "step": None, "done": [], "boot_before": None, "error": None, "todo": None, "notes": [],
            "guest": m["guest"], "asked_at": None, "deadline": iso(now() + timedelta(minutes=minutes))}


def cmd_check(a):
    _, machines, rows = config()
    bad, lines, _ = survey(machines, rows)
    if bad:
        return 1, [f"NOT-READY: {len(bad)} in the way", *bad, *lines]
    return 0, ["READY", *lines]


def cmd_start(a):
    who = admin("--requester", a.requester)
    d, me = hostrecord.state_dir(SKILL), caller()
    minutes, machines, rows = config()
    minutes = minutes if a.drain_minutes is None else a.drain_minutes
    if not re.fullmatch(r"[^\s:]+(:[^\s:]+){1,3}", a.post_to):
        raise Refused(f"--post-to {a.post_to!r} is not a chat address")
    if not 1 <= minutes <= 1440:
        raise Refused("the drain limit is 1 to 1440 minutes")
    rec = load(d)
    if rec is None:
        bad, lines, runners = survey(machines, rows)
        if bad:
            return 1, [f"NOT-READY: {len(bad)} in the way; nothing was changed", *bad, *lines]
        with locked(d):
            rec = load(d)
            if rec is None:
                t = now()
                new = {"id": f"{t:%Y%m%dT%H%MZ}", "boot": boot(), "opened_at": iso(t), "opened_by": me, "end": a.end,
                       "requester": a.requester, "post_to": a.post_to, "drain_minutes": minutes, "host": host_of(machines),
                       "machines": {name: fresh(m, minutes) for name, m in machines.items()}, "runners": runners,
                       "answers": [], "job": None, "agents": [], "verifier": None, "cancelled_by": None}
                save(d, new)
                out = [f"OPENED {new['id']}, for {who}, ends with {a.end}"]
                return 0, [*out, *drain(d, new, machines), *report(d, new)[2]]
    return 1, [f"ALREADY-OPEN {rec['id']}, opened by {rec['opened_by']} for {rec['requester']}, ends with {rec['end']}",
               "next: update.py status"]


def cmd_status(a):
    d = hostrecord.state_dir(SKILL)
    until, notes = time.monotonic() + a.wait, []
    while True:
        rec, at_work = standing(d)
        if rec is None:
            return 1, ["NONE: no update of the stack is open"]
        if undrained(rec) and not settling(rec):
            with trying(d) as mine:
                if mine.acquired:
                    rec = open_record(d)
                    notes = drain(d, rec, config()[1])
        waiting = undrained(rec) or (rec["job"] and rec["job"]["ended_at"] is None and at_work)
        new = [m for m in late(rec) if not rec["machines"][m]["asked_at"]]
        if settling(rec) or not waiting or new or time.monotonic() >= until:
            break
        time.sleep(POLL_SECS)
    code, first, lines = report(d, rec, at_work)
    if new and code == 4:
        with locked(d):
            rec = open_record(d)
            for m in new:
                rec["machines"][m]["asked_at"] = iso(now())
            save(d, rec)
    return code, [first, *notes, *lines]


def cmd_answer(a):
    admin("--by", a.by)
    d = hostrecord.state_dir(SKILL)
    with locked(d):
        rec, machines = open_record(d), config()[1]
        if settling(rec) or a.machine not in late(rec):
            raise Refused(f"nobody is being asked about {a.machine} (past the limit: {', '.join(late(rec)) or 'none'})")
        rec["answers"].append({"by": a.by, "machine": a.machine, "say": a.say, "at": iso(now())})
        save(d, rec)
        notes = []
        if a.say == "leave-out":
            together = left_out_with(rec, a.machine)
            for name in together:
                rec["machines"][name]["state"] = LEFT_OUT
            save(d, rec)
            notes = [f"note: {name}: {why}; verify tries again" for name in together
                     for why in [release(d, rec, name, machines[name])] if why]
            if all(s["state"] == LEFT_OUT for s in rec["machines"].values()):
                if all(r["state"] == RETURNED for r in rec["runners"]):
                    close(d, rec, f"left out by {a.by}")
                    return 0, [f"CLOSED {rec['id']}: every machine was left out, and every runner has its work back"]
                rec["cancelled_by"] = a.by  # nothing is left but verify's next try
                save(d, rec)
        else:
            minutes = rec["drain_minutes"]
            if a.say == "cancel-job":
                minutes = CANCEL_MINUTES
                for repo, j in jobs_on([r for r in undrained(rec) if r["machine"] == a.machine]):
                    gh("-X", "POST", f"repos/{repo}/actions/runs/{j['run_id']}/cancel")
            rec["machines"][a.machine].update(deadline=iso(now() + timedelta(minutes=minutes)), asked_at=None)
            save(d, rec)
        code, first, lines = report(d, rec)
        return 0, [f"RECORDED {a.say} for {a.machine}", *notes, first, *lines]


def shutdown(a, *more):
    """The fleet shutdown's last step, for this skill. It remembers no answer from a
    dry run, so whoever said "anyway" is passed on each time."""
    p = subprocess.run([sys.executable, str(SHUTDOWN_PY), "power-off", "--after", SKILL, "--wait", str(a.wait), *more,
                        *(["--anyway-by", a.anyway_by] if a.anyway_by else [])],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if p.returncode in (0, 4, 5) and p.stdout:
        return p.returncode, p.stdout.splitlines()
    raise (Refused if p.returncode == 2 else EnvironmentFault)(f"shutdown.py: {failure(p.returncode, p.stderr)}")


def not_through(d, rec):
    """Refuse a step of the last agent that is not due."""
    if settling(rec):
        raise Refused("the update is at its proof: update.py verify --wait 540")
    if host_stays(rec):
        return
    shut = fleet_shutdown()
    if shut is None:
        raise Refused(f"no fleet shutdown opened with --first {SKILL} is open: update.py status says what is next")
    if shut["machine"] != rec["end"]:
        raise Refused(f"the fleet shutdown ends with {shut['machine']} and this update with {rec['end']}: "
                      "a fleet admin cancels one of them")


def cmd_run(a):
    d = hostrecord.state_dir(SKILL)
    if a.job:
        return job(d)
    rec = open_record(d)

    def running():
        return 0, [f"RUNNING {rec['id']}: somebody is at work already", "next: update.py status --wait 540, unless "
                   "shutdown.py status says another agent is last now: then do what its next: says"]
    if held(d):
        return running()
    if undrained(rec) and not settling(rec):
        return 4, [f"NOT-DRAINED {rec['id']}", *report(d, rec)[2]]
    not_through(d, rec)
    if not host_stays(rec):
        code, lines = shutdown(a, "--dry-run")
        if code == 4:
            return code, lines
    if held(d):
        return running()
    why = detach(rec)
    for _ in range(100):
        if load(d)["job"] != rec["job"]:
            return 0, [f"STARTED {rec['id']}", "next: update.py status --wait 540"]
        if why:
            break
        time.sleep(0.3)
    raise EnvironmentFault(f"the job did not start ({why or 'it wrote nothing to the record'}): {d / rec['id']}/job.log")


def detach(rec):
    """Start the job outside this session, so it outlives it; why that failed, or None."""
    argv = [sys.executable, os.path.realpath(__file__), "run", "--job"]
    if services.backend() == "launchd":
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return None
    os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    # By name: systemd-run takes the value from here, and none stands on a command line.
    keep = [f"--setenv={k}" for k in sorted(os.environ) if re.fullmatch(
        r"PATH|CLAUDE_CONFIG_DIR|SSH_AUTH_SOCK|XDG_CONFIG_HOME|GITHUB_TOKEN|TMPDIR|(GH|FLEET|UPDATE_STACK)_\w+", k)]
    return hostrecord.run(["systemd-run", "--user", "--collect", "--same-dir", f"--unit=fleet-{SKILL}-{rec['id']}",
                           *keep, *argv])


def job(d):
    with locked(d):
        rec, machines = open_record(d), config()[1]
        (d / rec["id"]).mkdir(mode=0o700, exist_ok=True)
        log = os.open(d / rec["id"] / "job.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        os.dup2(log, 1)
        os.dup2(log, 2)
        rec["job"] = {"pid": os.getpid(), "started_at": iso(now()), "ended_at": None}
        save(d, rec)
        for name in sorted(rec["machines"], key=lambda x: (x == rec["host"], not rec["machines"][x]["guest"])):
            if name in machines and rec["machines"][name]["state"] in (WAITING, UPDATING, FAILED, PERSON):
                Machine(d, rec, machines[name]).update()
        rec["job"]["ended_at"] = iso(now())
        save(d, rec)
    return 0, [f"ENDED {rec['id']}: {result(rec)}"]


def cmd_finish(a):
    d = hostrecord.state_dir(SKILL)
    if held(d):
        raise Refused("the update is still at work: update.py status --wait 540")
    with locked(d):
        rec, machines = open_record(d), config()[1]
        not_through(d, rec)
        host = rec["host"]
        if host_stays(rec) or rec["machines"][host]["state"] != UPDATED:
            raise Refused(f"{told(rec, host)}. {report(d, rec)[2][-1]}")
        why = Machine(d, rec, machines[host]).unbootable()
        if why:
            return 1, [f"NOT-READY {host}: {why}", "next: repair it, then the same command again"]
        rec["agents"] = [x for x in sorted(fleet_shutdown()["agents"]) if any(
            u in services.enabled(u, scope) for u in [services.unit("session", x)] for scope in ("system", "user"))]
        save(d, rec)
    console = machines[host]["console"] or "a person opens its console"
    extra = f" The update: {result(rec)}. " + (
        f"Expect us back by {now() + timedelta(minutes=machines[host]['back_minutes']):%H:%M} UTC. If nobody has posted by "
        f"then, {host} did not come back: {console}." if rec["end"] == "restart" else
        "Once every machine is switched on again, the first agent back proves them and gives CI its workers.")
    code, lines = shutdown(a, *(["--dry-run"] if a.dry_run else []))
    return code, [line + extra if line.startswith("message: ") else line for line in lines]


def cmd_verify(a):
    d, me = hostrecord.state_dir(SKILL), caller()
    rec = load(d)
    if rec is None:
        return 0, ["NONE: no update of the stack is open"]
    if not provable(rec):
        return 0, [f"OPEN {rec['id']}: an update of the stack, opened by {rec['opened_by']}, is under way, and nothing "
                   "is to be proven yet", *report(d, rec, held(d))[2]]
    until = time.monotonic() + a.wait
    with trying(d) as mine:
        if not mine.acquired:
            return 1, [f"HELD-BY {rec['verifier'] or 'another agent'}: it proves the machines; go on with your start"]
        rec, machines = load(d), config()[1]
        if rec is None:
            return 0, ["NONE: another agent has just closed it"]
        rec["verifier"] = me
        save(d, rec)
        while True:
            left = settle_all(d, rec, machines)
            if not left or time.monotonic() >= until:
                break
            time.sleep(POLL_SECS)
        return closed(d, rec, left)


def settle_all(d, rec, machines):
    """{machine: why it is not proven} after one look at each that was not. One left out
    needs no proof, only its workers' work back. One that config.json no longer lists is
    not coming back: the update closes without it."""
    left = {}
    for name, s in rec["machines"].items():
        if s["state"] == PROVEN:
            continue
        if name not in machines:
            s["state"] = LEFT_OUT
            lost = [f"it is no longer in config.json, and its runner {r['name']} stays drained; its own labels: "
                    f"{', '.join(r.get('labels', [])) or 'none'}" for r in rec["runners"]
                    if r["machine"] == name and r["state"] != RETURNED]
            s["notes"] += [n for n in lost if n not in s["notes"]]
            continue
        why = (release(d, rec, name, machines[name]) if s["state"] == LEFT_OUT else
               Machine(d, rec, machines[name]).settle())
        if why:
            left[name] = why
    return left


def closed(d, rec, left):
    post = f"post to: {rec['post_to']}"
    if left:
        what = "; ".join(f"{name}: {why}" for name, why in left.items())
        return 1, [*(f"NOT-PROVEN {name}: {why}" for name, why in left.items()), post,
                   f"message: The update is not proven. {what}. Their CI workers get no jobs until they are.",
                   "next: update.py verify --wait 540 again, for a machine that is still starting; past its "
                   "back_minutes post the message, repair, and verify again"]
    waited = [run["html_url"] for repo in sorted({r["repo"] for r in rec["runners"]})
              for run in listing(f"repos/{repo}/actions/runs?status=queued", "workflow_runs")
              if now() - datetime.fromisoformat(run["created_at"]) > timedelta(hours=QUEUED_HOURS)]
    by = rec["cancelled_by"]
    close(d, rec, f"cancelled by {by}" if by else "proven")
    return 0, [f"{'CANCELLED' if by else 'PROVEN'} {rec['id']}: closed, and every CI worker takes jobs again", post,
               f"message: The update {'was cancelled' if by else 'is done'}. {result(rec)}. CI takes jobs again."
               + (f" Queued for over {QUEUED_HOURS} hours, look at them: {' '.join(waited)}" if waited else "")]


def cmd_cancel(a):
    admin("--by", a.by)
    d = hostrecord.state_dir(SKILL)
    if load(d) is None:
        return 1, ["NONE: no update of the stack is open"]
    if held(d):
        raise Refused("a step is at work, and a machine is not left half-way: update.py status --wait 540, then cancel")
    with locked(d):
        rec, machines = open_record(d), config()[1]
        rec["cancelled_by"] = a.by
        for s in rec["machines"].values():
            if s["state"] == WAITING:  # nothing touched it, so it needs no proof
                s["state"] = LEFT_OUT
        save(d, rec)
        code, lines = closed(d, rec, settle_all(d, rec, machines))
    if fleet_shutdown():
        lines.append(f"next: shutdown.py cancel --by {a.by}, which brings the other agents back")
    return code, lines


# ------------------------------------------------------------------ CLI

def parser():
    p = argparse.ArgumentParser(prog="update.py", description="Update the stack's machines (see the header).")
    sub = p.add_subparsers(dest="mode", required=True)

    def mode(name, fn):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        return s

    def last_agent(s):
        s.add_argument("--wait", type=int, default=300, metavar="SECS", help="how long the other sessions may take to end")
        s.add_argument("--anyway-by", metavar="CHAT-ID", help="who said to go on without an agent that is not saved")
    mode("check", cmd_check)
    s = mode("start", cmd_start)
    s.add_argument("--requester", required=True, help="the chat id of the person who asked")
    s.add_argument("--post-to", required=True, help="the address the update is reported to")
    s.add_argument("--end", required=True, choices=("restart", "off"), help="restart the machines, or power them off")
    s.add_argument("--drain-minutes", type=int, help="how long the CI jobs may take to end")
    mode("status", cmd_status).add_argument("--wait", type=int, default=0, metavar="SECS",
                                            help="return when there is something for you to do, or after SECS")
    s = mode("answer", cmd_answer)
    s.add_argument("--by", required=True, metavar="CHAT-ID", help="who answered")
    s.add_argument("--machine", required=True)
    s.add_argument("--say", required=True, choices=("wait", "cancel-job", "leave-out"))
    s = mode("run", cmd_run)
    last_agent(s)
    s.add_argument("--job", action="store_true", help="the detached job itself; `run` starts it")
    s = mode("finish", cmd_finish)
    last_agent(s)
    s.add_argument("--dry-run", action="store_true")
    mode("verify", cmd_verify).add_argument("--wait", type=int, default=0, metavar="SECS",
                                            help="how long the machines may take to be proven")
    mode("cancel", cmd_cancel).add_argument("--by", required=True, metavar="CHAT-ID", help="who said to cancel")
    return p


def main(argv=None):
    a = parser().parse_args(argv)
    try:
        code, lines = a.fn(a)
    except FleetError as e:
        print(f"{'refusing' if e.exit_code == 2 else 'NO VERDICT'}: {e}", file=sys.stderr)
        return e.exit_code
    except Exception as e:  # noqa: BLE001 - see the header: a crash is never an answer
        print(f"NO VERDICT: {type(e).__name__}: {e}", file=sys.stderr)
        return 3
    try:
        print("\n".join(lines), flush=True)
    except OSError as e:
        # The interpreter flushes stdout again at exit, which would turn this 3 into 120.
        with contextlib.suppress(OSError):
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        print(f"NO VERDICT: the answer could not be written ({e}); it was: {lines[0]}", file=sys.stderr)
        return 3
    return code


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Tests for shutdown.py, through its real command line, with can.py and claim.py
real and everything that could stop or power off anything replaced.

NOTHING HERE CAN TOUCH THE HOST. Each World is a temporary directory with its own
host settings, agent homes, claims directory, install, boot id (FLEET_PROC) and
service manager. The manager and the commands of both config.json files (fleet-shutdown's
and restart's) are stubs named by ABSOLUTE path, so no PATH lookup can find a real one, and stubs of every
command that could stop a unit or the machine also come first on PATH.
World.__init__ refuses to run when one of those names resolves to anything else.
Do not relax that: a miss here powers off the machine running the tests.

EVERY CASE HAS ITS CONTROL. A case is a function of a World. test_<case> runs it
on shutdown.py; test_control_<n>_<case> runs it on a copy of the fleet tree with
one property removed from shutdown.py or lib/fleetlib/hostrecord.py (MUTANTS), and
that run must fail with the marker that names the property.
A mutant that passes, or fails for another reason, is NO VERDICT: the case could
not have seen the property go. A case without a row in MUTANTS does not run.

Run: python3 .claude/skills/fleet-shutdown/shutdown.test.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(os.path.realpath(__file__)).parent
REPO = HERE.parents[2]
SCRIPT = HERE / "shutdown.py"
SOURCES = (SCRIPT, REPO / "lib/fleetlib/hostrecord.py")
PLIST_PREFIX = "com.agent-fleet-test"
DANGEROUS = ("sudo", "systemctl", "launchctl", "loginctl", "poweroff", "reboot", "halt", "shutdown", "init")
ADDRESS = "slack:channel:CEXAMPLE1:1767000000.000100"
PERSON, OTHER = "slack:UEXAMPLE99", "slack:UEXAMPLE98"

SYSTEMCTL = """#!/bin/sh
echo "systemctl $*" >> "%W%/calls"
scope=system
if [ "$1" = --user ]; then scope=user; shift; fi
verb=$1; shift
if [ -e "%W%/manager-down" ]; then echo "Failed to connect to bus" >&2; exit 1; fi
case $verb in
  show) if [ -e "%W%/slow" ]; then sleep 0.05; fi
        if [ -f "%W%/units/$scope/$1" ]; then echo LoadState=loaded; echo "ActiveState=$(cat "%W%/units/$scope/$1")"
        else echo LoadState=not-found; echo ActiveState=inactive; fi ;;
  stop) [ "$1" = --no-block ] || exit 64
        echo inactive > "%W%/units/$scope/$2" ;;
  *) exit 64 ;;
esac
"""
SUDO = """#!/bin/sh
echo "sudo $*" >> "%W%/calls"
[ "$1" = -n ] && shift
if [ -e "%W%/no-sudo" ]; then echo "sudo: a password is required" >&2; exit 1; fi
exec "$@"
"""
POWER = """#!/bin/sh
echo "power-off" >> "%W%/calls"
echo off > "%W%/power"
"""
RESTART = """#!/bin/sh
echo "restart" >> "%W%/calls"
echo restarted > "%W%/restarted"
"""
NEVER = """#!/bin/sh
echo "NEVER $0 $*" >> "%W%/calls"
exit 64
"""
# Runs the script with os.write cut short by a SIGKILL half-way through: an agent
# killed in the middle of writing the record.
KILLED_WRITING = """
import os, runpy, signal, sys
real = os.write
def half(fd, data):
    real(fd, bytes(data)[:len(data) // 2])
    os.kill(os.getpid(), signal.SIGKILL)
os.write = half
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


class World:
    def __init__(self, script=SCRIPT, agents=("ada", "grace", "linus"), scope="system", machine="off"):
        self.script, self.scope, self.machine = script, scope, machine
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="fleet-shutdown-test-")))
        self.agents, self.record = self.tmp / "agents", self.tmp / "claims/fleet-shutdown/open.json"
        for d in ("bin", "units/system", "units/user", "home", "proc/sys/kernel/random", "xdg/systemd/user"):
            (self.tmp / d).mkdir(parents=True)
        (self.tmp / "claims").mkdir(mode=0o700)
        for name in agents:
            self.home(name)
            self.unit(name, "active")
        (self.agents / "knowledge").mkdir()  # not an agent
        for name, text in {**dict.fromkeys(DANGEROUS, NEVER), "systemctl": SYSTEMCTL, "sudo": SUDO,
                           "power-off": POWER, "restart-machine": RESTART}.items():
            (self.tmp / "bin" / name).write_text(text.replace("%W%", str(self.tmp)))
            (self.tmp / "bin" / name).chmod(0o755)
        self.json("host.json", {"schema": 1, "agents_root": str(self.agents), "launchd_prefix": PLIST_PREFIX,
                                "fleet_checkout": str(self.tmp / "fleet"), "claims_dir": str(self.tmp / "claims")})
        self.admins({"name": "Ada Example", "id": PERSON})
        b = self.tmp / "bin"
        self.config(f"{b}/sudo -n {b}/systemctl stop --no-block <unit>", f"{b}/sudo -n {b}/power-off")
        self.json("install/.claude/skills/restart/config.json",
                  {"service": {"reboot_command": f"{b}/sudo -n {b}/restart-machine"}})
        self.json("install/.claude/skills/next-step/SKILL.md", "a skill of the install's own")
        self.boot("boot-one")
        self.env = {"PATH": f"{b}:{os.environ['PATH']}", "HOME": str(self.tmp / "home"), "PYTHONDONTWRITEBYTECODE": "1",
                    "FLEET_HOST_CONFIG": str(self.tmp / "host.json"), "FLEET_CONTEXT_ROOT": str(self.tmp / "install"),
                    "FLEET_PROC": str(self.tmp / "proc"), "FLEET_SERVICE_BACKEND": "systemd",
                    "FLEET_SYSTEMCTL": str(b / "systemctl"), "FLEET_LAUNCHCTL": str(b / "launchctl"),
                    "XDG_CONFIG_HOME": str(self.tmp / "xdg"), "TMPDIR": os.environ.get("TMPDIR", "/tmp")}
        for name in DANGEROUS:
            if shutil.which(name, path=self.env["PATH"]) != str(b / name):
                raise RuntimeError(f"{name} does not resolve to its stub: refusing to run")

    # ---------------------------------------------------------------- building
    def json(self, rel, data):
        path = self.tmp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def admins(self, *people):
        self.json("install/.claude/fleet.json", {
            "schema": 1, "fleet": {"repo": "https://example.com/fleet.git", "min_tag": "v1.0.0"},
            "skills": ["chat-transport", "slack-communication"], "fleet_admins": list(people),
            "transports": {"enabled": ["slack"], "default": "slack"}})

    def config(self, stop, off):
        self.json("install/.claude/skills/fleet-shutdown/config.json",
                  {"service": {"stop_command": stop, "power_off_command": off}})

    def home(self, name):
        (self.agents / name / ".claude").mkdir(parents=True)

    def unit(self, name, state=None):
        path = self.tmp / "units" / self.scope / f"claude-agent-{name}.service"
        if state is not None:
            path.write_text(state + "\n")
        return path.read_text().strip()

    def boot(self, boot_id, btime=1_700_000_000):
        (self.tmp / "proc/sys/kernel/random/boot_id").write_text(boot_id + "\n")
        (self.tmp / "proc/stat").write_text(f"btime {btime}\n")

    def edit(self, **values):
        self.record.write_text(json.dumps({**json.loads(self.record.read_text()), **values}))

    # ----------------------------------------------------------------- running
    def argv(self, agent, *args, script=None):
        return ([sys.executable, "-B", str(script or self.script), *map(str, args)],
                {**self.env, "CLAUDE_CONFIG_DIR": str(self.agents / agent / ".claude")})

    def run(self, agent, *args, script=None):
        argv, env = self.argv(agent, *args, script=script)
        r = subprocess.run(argv, env=env, cwd=self.tmp, capture_output=True, text=True, timeout=120)
        r.said = f"{args[0]} by {agent}: exit {r.returncode}\n{r.stdout}{r.stderr}"
        return r

    def open(self, agent="ada", requester=PERSON, *more):
        return self.run(agent, "start", "--machine", self.machine, "--requester", requester, "--post-to", ADDRESS, *more)

    def start(self, agent="ada", *more):
        r = self.open(agent, PERSON, *more)
        expect(r.returncode == 0 and r.stdout.startswith("OPENED "), "start opens a shutdown", r)
        return r

    def can(self, agent, slug="fleet-shutdown", level="agent", fill=True):
        r = self.run(agent, "new", slug, "--level", level, script=REPO / ".claude/skills/canning/can.py")
        d = Path(r.stdout.splitlines()[0].removeprefix("CAN "))
        if fill:
            text = re.sub(r"<fill[^>]*>", "none", (d / "can.md").read_text())
            (d / "can.md").write_text(text)
        return d

    def leave(self, agent):
        return self.run(agent, "leave", "--can", self.can(agent))

    def leaves(self, *agents):
        """Each leaves in turn, and every one but the last to finish stops."""
        for a in agents:
            r = self.leave(a)
            expect(r.returncode == 0, f"{a} leaves", r)
        for a in agents[:-1]:
            r = self.run(a, "stop")
            expect(r.returncode == 0, f"{a} stops", r)

    def past_deadline(self):
        self.edit(deadline="2000-01-01T00:00:00Z")

    def rec(self):
        return json.loads(self.record.read_text())

    def state(self, agent):
        return self.rec()["agents"][agent]["state"]

    def calls(self):
        f = self.tmp / "calls"
        return [c for c in f.read_text().splitlines() if " show " not in c] if f.exists() else []

    def powered_off(self):
        return (self.tmp / "power").exists()

    def restarted(self):
        return (self.tmp / "restarted").exists()

    def closed(self):
        return json.loads((self.record.parent / "closed.jsonl").read_text().splitlines()[-1])


def expect(ok, what, r=None):
    if not ok:
        raise AssertionError(f"{what}{': ' + r.said if r is not None else ''}")


# --------------------------------------------------------------------- the cases

def one_last(w):
    w.start()
    cans = {a: w.can(a) for a in sorted(os.listdir(w.agents)) if a != "knowledge"}
    (w.tmp / "slow").touch()  # widens the time between a leave's read and its write
    procs = []
    for a, can in cans.items():
        argv, env = w.argv(a, "leave", "--can", can)
        procs.append(subprocess.Popen(argv, env=env, cwd=w.tmp, stdout=subprocess.PIPE, text=True))
    said = [p.communicate(timeout=120)[0].splitlines()[0] for p in procs]
    expect(said.count("LAST") == 1, f"exactly one LAST of {said}")
    left = sorted(int(s.split()[1].rstrip(":")) for s in said if s != "LAST")
    expect(left == list(range(1, len(cans))), f"each LEFT counts one fewer: {said}")


def unverified_refused(w):
    w.start()
    can = w.can("grace", fill=False)
    r = w.run("grace", "leave", "--can", can)
    expect(r.returncode == 1 and r.stdout.startswith("NOT-VERIFIED ") and "<fill" in r.stdout,
           "an unverified can is refused", r)
    expect(w.state("grace") == "on", "the refused agent is still on")


def wrong_can_refused(w):
    w.start()
    w.edit(id="20000101T0000Z")
    for can in (w.can("grace", slug="soft-restart"), w.can("grace", level="task")):
        r = w.run("grace", "leave", "--can", can)
        expect(r.returncode == 2 and "not an agent-level can" in r.stderr, f"{can.name} is refused", r)
    expect(w.state("grace") == "on", "the refused agent is still on")


def old_can_refused(w):
    can = w.can("grace")
    w.start()
    w.edit(id="29990101T0000Z")
    r = w.run("grace", "leave", "--can", can)
    expect(r.returncode == 2 and "older than this shutdown" in r.stderr, "a can older than the shutdown is refused", r)


def stale_after_boot(w):
    w.start()
    w.leaves("grace", "linus", "ada")
    w.boot("boot-two")
    r = w.run("ada", "power-off", "--wait", 0)
    expect(r.returncode == 2 and not w.powered_off(), "a record from before the boot powers nothing off", r)
    w.unit("grace", "active")
    w.unit("linus", "active")
    expect(w.run("grace", "stop").returncode == 2 and w.unit("grace") == "active", "nor stops anything")
    expect(w.run("grace", "status").stdout.startswith("NONE"), "nor is it open")
    r = w.run("grace", "back")
    expect(r.returncode == 0 and r.stdout.startswith("CLOSED ") and "\nRESTORE " in r.stdout,
           "the first agent back closes it", r)
    expect(not w.record.exists(), "and it is gone")
    r = w.run("linus", "back")
    expect(r.returncode == 0 and r.stdout.startswith("NONE") and "\nRESTORE " in r.stdout,
           "the next agent still learns to restore", r)


def start_over_stale(w):
    w.start()
    w.boot("boot-two")
    r = w.open("grace")
    expect(r.returncode == 0, "a record from before the boot does not block a new shutdown", r)


def clock_step(w):
    w.start()
    w.boot("boot-one", btime=1_700_000_090)
    r = w.run("grace", "status")
    expect(r.returncode == 0 and r.stdout.startswith("OPEN "), "a clock step does not end an open shutdown", r)


def killed_writing(w):
    w.start()
    can = w.can("grace")
    argv, env = w.argv("grace", "leave", "--can", can)
    p = subprocess.run([argv[0], "-B", "-c", KILLED_WRITING, *argv[2:]], env=env, cwd=w.tmp,
                       capture_output=True, text=True, timeout=120)
    expect(p.returncode == -9, f"the writer was killed half-way: exit {p.returncode} {p.stderr}")
    r = w.run("grace", "status")
    expect(r.returncode == 0 and w.state("grace") == "on", "the record is whole after a killed write", r)
    r = w.run("grace", "leave", "--can", can)
    expect(r.stdout.startswith("LEFT 2"), "asking again gives the answer", r)
    r = w.run("grace", "leave", "--can", can)
    expect(r.stdout.startswith("LEFT 2"), "and the same one a second time", r)


def crash_is_no_answer(w):
    w.start()
    w.record.write_text("[")
    r = w.run("grace", "status")
    expect(r.returncode == 3 and not r.stdout and "NO VERDICT" in r.stderr, "a broken record is no verdict", r)
    w.record.unlink()
    w.start()
    argv, env = w.argv("grace", "status")
    read, write = os.pipe()
    os.close(read)
    p = subprocess.run(argv, env=env, cwd=w.tmp, stdout=write, stderr=subprocess.PIPE, text=True, timeout=120)
    os.close(write)
    expect(p.returncode == 3 and "it was: OPEN" in p.stderr, f"an answer nobody could read is exit 3: {p.returncode}")
    shutil.rmtree(w.agents)  # nothing the script raises itself
    w.record.unlink()
    r = w.open()
    expect(r.returncode == 3 and not r.stdout, "a crash is exit 3, never 1", r)


def last_to_finish_stays(w):
    """An agent that finished cannot stop until another has finished after it, so
    somebody saved is up to notice a hung agent."""
    w.start()
    w.leaves("grace")
    r = w.run("grace", "stop", "--wait", 0)
    expect(r.returncode == 2 and w.unit("grace") == "active", "the last to finish cannot stop", r)
    w.leaves("ada")
    r = w.run("grace", "status", "--wait", 60)
    expect("next: shutdown.py stop" in r.stdout, "the one before it is released at once", r)
    expect(w.run("grace", "stop").returncode == 0 and w.unit("grace") == "inactive", "and stops")
    r = w.run("ada", "stop", "--wait", 0)
    expect(r.returncode == 2 and w.unit("ada") == "active", "the new last to finish cannot stop", r)
    if w.machine == "off":
        w.leaves("linus")
        expect(w.run("ada", "stop").returncode == 0, "ada stops")
        r = w.run("linus", "stop", "--wait", 0)
        expect(r.returncode == 2 and w.unit("linus") == "active", "the last to finish cannot stop with nobody missing", r)


def deadline(w):
    """linus hangs: nothing powers off, one agent asks, and only once."""
    w.start()
    w.leaves("grace", "ada")
    r = w.run("ada", "ask")
    expect(r.returncode == 2 and "nothing to ask" in r.stderr, "nobody asks before the deadline", r)
    r = w.run("ada", "status")
    expect(r.returncode == 0 and "not saved: linus" in r.stdout, "before the deadline: open", r)
    w.past_deadline()
    r = w.run("ada", "status", "--wait", 60)
    expect(r.returncode == 4 and r.stdout.startswith("DEADLINE ") and "not saved: linus\n" in r.stdout
           and "next: shutdown.py ask" in r.stdout, "past the deadline: exit 4, who is missing, and ask", r)
    r = w.run("ada", "power-off", "--wait", 0)
    expect(r.returncode == 4 and not w.powered_off(), "nothing powers off past the deadline by itself", r)
    w.unit("linus", "inactive")
    r = w.run("ada", "power-off", "--wait", 0)
    expect(r.returncode == 4 and not w.powered_off(), "nor when the unsaved agent's session has died", r)
    w.unit("linus", "active")
    for other in ("grace", "linus"):
        r = w.run(other, "ask")
        expect(r.returncode == 2 and not r.stdout, "only the last to finish asks", r)
    r = w.run("ada", "ask")
    expect(r.returncode == 0 and f"addressed to {PERSON}" in r.stdout
           and "message: Not saved by the deadline: Linus. The machine stays on until you answer." in r.stdout
           and "power off anyway" in r.stdout and "cancel" in r.stdout, "it asks the person", r)
    r = w.run("ada", "status", "--wait", 0)
    expect("next: shutdown.py status --wait" in r.stdout, "and does not ask the same question again", r)
    expect(w.run("ada", "power-off", "--wait", 0).returncode == 4 and not w.powered_off(),
           "an unanswered question powers nothing off")


def late_finish_resumes(w):
    w.start()
    w.leaves("grace", "ada")
    w.past_deadline()
    expect(w.run("ada", "ask").returncode == 0, "ada asks")
    r = w.leave("linus")
    expect(r.stdout.startswith("LAST"), "the missing agent finishing late is the last", r)
    r = w.run("ada", "status", "--wait", 60)
    expect(r.returncode == 0 and "next: shutdown.py stop" in r.stdout, "the one that asked is released", r)
    r = w.run("ada", "power-off", "--anyway-by", PERSON, "--wait", 0)
    expect(r.returncode == 2 and not w.powered_off(), "a late answer to it powers nothing off", r)
    expect(w.run("ada", "stop").returncode == 0, "it stops")
    r = w.run("linus", "power-off", "--dry-run", "--wait", 0)
    expect("Everyone is saved" in r.stdout, "and the message says so", r)
    expect(w.run("linus", "power-off", "--wait", 0).returncode == 0 and w.powered_off(), "the normal path resumes")
    expect(w.rec()["override"] is None, "with nothing overridden")


def anyway(w):
    w.start()
    w.leaves("grace", "ada")
    r = w.run("ada", "power-off", "--anyway-by", PERSON, "--wait", 0)
    expect(r.returncode == 2 and not w.powered_off(), "no answer counts before the question", r)
    w.past_deadline()
    r = w.run("ada", "power-off", "--anyway-by", PERSON, "--wait", 0)
    expect(r.returncode == 2 and not w.powered_off(), "nor past the deadline while nobody asked", r)
    expect(w.run("ada", "ask").returncode == 0, "ada asks")
    r = w.run("ada", "power-off", "--anyway-by", OTHER, "--wait", 0)
    expect(r.returncode == 2 and "is not a fleet admin" in r.stderr and not w.powered_off(),
           "only a fleet admin says power off anyway", r)
    before = w.record.read_text()
    r = w.run("ada", "power-off", "--anyway-by", PERSON, "--dry-run", "--wait", 0)
    expect(r.returncode == 0 and "message: I'm the last agent. Not saved: Linus, and I go on without as Ada "
           "Example said; everyone else is saved." in r.stdout, "the message names who is not saved", r)
    expect(w.record.read_text() == before and not w.powered_off(), "a dry run records nothing")
    r = w.run("ada", "power-off", "--anyway-by", PERSON, "--wait", 0)
    expect(r.returncode == 0 and w.powered_off() and w.unit("linus") == "active", "power off anyway does it", r)
    o = w.rec()["override"]
    expect((o["said_by"], o["without"], o["recorded_by"]) == (PERSON, ["linus"], "ada"), f"and is on record: {o}")


def anyway_covers_the_named(w):
    w.start()
    w.leaves("grace", "ada")
    w.past_deadline()
    expect(w.run("ada", "ask").returncode == 0, "ada asks about linus")
    w.home("margaret")
    w.unit("margaret", "active")
    r = w.run("ada", "power-off" if w.machine == "off" else "stop", "--anyway-by", PERSON, "--wait", 0)
    expect(not w.powered_off() and [w.unit(a) for a in ("ada", "linus", "margaret")] == ["active"] * 3,
           "an answer about linus does not cover margaret", r)
    expect(r.returncode == 2 and "margaret" in r.stderr, "and it names margaret", r)
    expect("next: shutdown.py ask" in w.run("ada", "status").stdout, "so ada asks again")


def anyway_waits_for_the_saved(w):
    w.start()
    for a in ("grace", "ada"):
        w.leave(a)
    w.past_deadline()
    w.run("ada", "ask")
    r = w.run("ada", "power-off", "--anyway-by", PERSON, "--wait", 0)
    expect(r.returncode == 4 and "still running: grace\n" in r.stdout and not w.powered_off(),
           "a saved agent still posting its line is waited for", r)
    expect(f"without linus: said by {PERSON}" in w.run("ada", "status").stdout, "and the answer stays on record")
    w.home("margaret")
    w.unit("margaret", "active")
    expect("ASK margaret\n" in w.run("ada", "ask").stdout, "the next question names only who is new")
    expect(w.run("grace", "stop").returncode == 0, "grace stops")
    r = w.run("ada", "power-off", "--anyway-by", PERSON, "--wait", 0)
    expect(r.returncode == 0 and w.powered_off(), "a second answer adds to the first", r)


def only_admins(w):
    def start(who):
        return w.open(requester=who)
    for who in (OTHER, "Ada Example", PERSON.lower()):
        r = start(who)
        expect(r.returncode == 2 and "is not a fleet admin" in r.stderr and not w.record.exists(),
               "only a fleet admin opens a shutdown", r)
    w.admins()
    r = start(PERSON)
    expect(r.returncode == 2 and "`fleet_admins` in the install's .claude/fleet.json is empty" in r.stderr and not w.record.exists(),
           "an empty list refuses, naming the key", r)
    w.admins({"name": "Ada Example", "id": PERSON})
    expect(start(PERSON).returncode == 0, "a fleet admin opens it")
    r = w.run("ada", "cancel", "--by", OTHER)
    expect(r.returncode == 2 and w.record.exists(), "only a fleet admin cancels it", r)


def machine_is_said(w):
    """Which of the two shutdowns this is: never a default, on record, and binding."""
    r = w.run("ada", "start", "--requester", PERSON, "--post-to", ADDRESS)
    expect(r.returncode == 2 and not w.record.exists(), "start without --machine opens nothing", r)
    r = w.start()
    expect(r.stdout.count("the machine stays on") == 2, "start and its announcement say which", r)
    expect("the machine stays on\n" in w.run("grace", "status").stdout, "and so does status")
    w.leaves("grace", "linus", "ada")
    r = w.run("ada", "power-off", "--wait", 0)
    expect(r.returncode == 2 and "next" not in r.stdout and "shutdown.py stop" in r.stderr and not w.powered_off(),
           "power-off refuses when the machine stays on", r)


STARTS = "sudo systemctl start " + " ".join(f"claude-agent-{a}.service" for a in ("ada", "grace", "linus"))


def fleet_only(w):
    w.start()
    for a in ("grace", "linus", "ada"):
        w.leave(a)
    expect(w.run("grace", "stop").returncode == 0, "grace stops")
    r = w.run("ada", "stop", "--wait", 0)
    expect(w.unit("ada") == "active", "the last does not stop while another session runs", r)
    expect(r.returncode == 4 and "still running: linus\n" in r.stdout, "and it names the session", r)
    expect(w.run("linus", "stop").returncode == 0, "linus stops")
    before = w.record.read_text(), w.calls()
    r = w.run("ada", "stop", "--dry-run", "--wait", 0)
    expect(r.returncode == 0 and "message: I'm the last agent. Everyone is saved. The fleet is down and the machine "
           f"stays on; I'm stopping now too. To start every agent again, run: {STARTS}\n" in r.stdout,
           "the last says the fleet is down and how to start it", r)
    expect((w.record.read_text(), w.calls()) == before and w.unit("ada") == "active", "a dry run changes nothing")
    r = w.run("ada", "stop", "--wait", 0)
    expect(r.returncode == 0 and w.unit("ada") == "inactive", "then it stops too", r)
    expect(not w.powered_off(), "and nothing powers off")
    r = w.run("ada", "status")
    expect(r.returncode == 1 and r.stdout.startswith("DOWN ") and f"start them: {STARTS}\n" in r.stdout,
           "status says the fleet is down", r)


def fleet_down(w):
    w.start()
    w.leaves("grace", "linus", "ada")
    expect(w.run("ada", "stop", "--wait", 0).returncode == 0, "the last stops")


def started_again(w):
    """The same boot: each agent restores, and one still down is not mistaken for a dead one."""
    fleet_down(w)
    w.unit("grace", "active")
    r = w.run("grace", "back")
    expect(r.returncode == 0 and r.stdout.count("\nRESTORE ") == 1,
           "an agent started again restores its can in the same boot", r)
    r = w.run("grace", "status")
    expect("linus: saved, its session is inactive" in r.stdout and "grace" not in r.stdout,
           "the agents still down read as down on purpose", r)
    expect(w.run("grace", "stop").returncode == 2 and w.unit("grace") == "active", "nothing stops it again")
    w.unit("linus", "active")
    expect("\nRESTORE " in w.run("linus", "back").stdout, "the next restores too")
    w.unit("ada", "active")
    r = w.run("ada", "back")
    expect(r.stdout.startswith("CLOSED ") and "\nRESTORE " in r.stdout and not w.record.exists(),
           "the last one back closes the record", r)


def start_over_down(w):
    fleet_down(w)
    w.unit("grace", "active")
    r = w.open("grace")
    expect(r.returncode == 0, "a finished shutdown does not block a new one", r)


def reboot_after_down(w):
    fleet_down(w)
    w.boot("boot-two")
    for a in ("grace", "linus"):
        r = w.run(a, "back")
        expect(r.returncode == 0 and "\nRESTORE " in r.stdout and not w.record.exists(),
               "a reboot after the fleet went down ends it", r)


def interrupted_stop(w):
    """The last agent, killed after it wrote that the fleet is down and before its stop."""
    fleet_down(w)
    w.unit("ada", "active")
    r = w.run("ada", "stop")
    expect(r.returncode == 0 and w.unit("ada") == "inactive", "an interrupted last stop is finished by asking again", r)


def stop_anyway(w):
    w.start()
    w.leaves("grace", "ada")
    r = w.run("ada", "stop", "--anyway-by", PERSON, "--wait", 0)
    expect(r.returncode == 2 and w.unit("linus") == "active", "no answer counts before the question", r)
    w.past_deadline()
    r = w.run("ada", "ask")
    expect(r.returncode == 0 and "the machine stays on either way" in r.stdout and "stop anyway" in r.stdout
           and "power off" not in r.stdout, "the question is about stopping, not the power", r)
    r = w.run("ada", "stop", "--wait", 0)
    expect(r.returncode == 2 and w.unit("ada") == "active", "the last does not stop while one is missing", r)
    before = w.record.read_text()
    r = w.run("ada", "stop", "--anyway-by", PERSON, "--dry-run", "--wait", 0)
    expect("message: I'm the last agent. Not saved: Linus, and I stop that session anyway as Ada Example said; "
           "everyone else is saved. The fleet is down" in r.stdout, "the message names who is not saved", r)
    expect(w.record.read_text() == before and w.unit("linus") == "active", "a dry run stops nobody")
    r = w.run("ada", "stop", "--anyway-by", PERSON, "--wait", 30)
    expect(w.unit("linus") == "inactive", "stop anyway stops the agent the question named", r)
    expect(r.returncode == 0 and w.unit("ada") == "inactive" and not w.powered_off(), "then the last stops", r)
    o = w.rec()["override"]
    expect((o["said_by"], o["without"]) == (PERSON, ["linus"]), f"and the answer is on record: {o}")
    expect("linus: given up, its session is inactive" in w.run("ada", "status").stdout, "as status shows")
    w.unit("linus", "active")
    r = w.run("linus", "back")
    expect(r.returncode == 0 and r.stdout.startswith("DOWN ") and "RESTORE" not in r.stdout,
           "linus comes back with no can to restore", r)


def late_finish_fleet_only(w):
    w.start()
    w.leaves("grace", "ada")
    w.past_deadline()
    expect(w.run("ada", "ask").returncode == 0, "ada asks")
    expect(w.leave("linus").stdout.startswith("LAST"), "the missing agent finishing late is the last")
    r = w.run("ada", "stop", "--anyway-by", PERSON, "--wait", 0)
    expect(r.returncode == 0 and w.unit("ada") == "inactive" and w.unit("linus") == "active",
           "a late answer to the one that asked stops only itself", r)
    r = w.run("linus", "stop", "--dry-run", "--wait", 0)
    expect("Everyone is saved" in r.stdout, "the normal path resumes", r)


def given_up_cannot_leave(w):
    """linus wakes while its session is being stopped: were it now the last, nobody would be left to finish."""
    w.start()
    w.leaves("grace", "ada")
    can = w.can("linus")
    w.edit(override={"said_by": PERSON, "name": "Ada Example", "without": ["linus"]})
    r = w.run("linus", "leave", "--can", can)
    expect(r.returncode == 2 and w.rec()["last_saved"] == "ada", "an agent given up does not become the last", r)
    w.unit("linus", "inactive")
    r = w.run("ada", "cancel", "--by", PERSON)
    expect("linus is inactive; start it:" in r.stdout, "a cancel says how to start it", r)


def fleet_only_no_command(w):
    w.config("", "")
    r = w.start()
    expect("note: agents cannot stop" in r.stdout and "power this machine off" not in r.stdout,
           "start says what a person has to do, and nothing about the power", r)
    r = w.leave("grace")
    expect("stays up, idle, until a person stops it" in r.stdout, "the message does not claim a stop", r)
    w.leave("linus")
    expect(w.run("grace", "stop").returncode == 5, "a stop names the command a person runs")
    w.leave("ada")
    r = w.run("ada", "stop", "--dry-run", "--wait", 0)
    expect(r.returncode == 5 and f"To stop them, run: {STARTS.replace(' start ', ' stop ')} - and" in r.stdout
           and f"run: {STARTS}\n" in r.stdout, "the last says what a person runs to stop and to start them", r)
    r = w.run("ada", "stop", "--wait", 0)
    expect(r.returncode == 5 and "message:" not in r.stdout and w.calls() == [], "and says it once", r)
    r = w.run("grace", "back")
    expect(r.returncode == 0 and "\nRESTORE " in r.stdout, "each restores once a person has started it again", r)


def last_stop_fails(w):
    w.start()
    w.leaves("grace", "linus", "ada")
    (w.tmp / "no-sudo").touch()
    r = w.run("ada", "stop", "--wait", 0)
    expect(r.returncode == 5 and "a password is required" in r.stdout and "message: I could not stop my own session. "
           "Please run: sudo systemctl stop claude-agent-ada.service\n" in r.stdout,
           "a last stop that fails names the command a person runs", r)


def others_down_first(w):
    w.start()
    w.leave("grace")
    w.leave("linus")
    expect(w.run("grace", "stop").returncode == 0, "grace stops")
    expect(w.leave("ada").stdout.startswith("LAST"), "ada is last")
    r = w.run("ada", "power-off", "--wait", 0)
    expect(not w.powered_off(), "no power-off while another session runs", r)
    expect(r.returncode == 4 and "still running: linus" in r.stdout, "and it names the session", r)
    w.unit("linus", "deactivating")
    expect(w.run("ada", "power-off", "--wait", 0).returncode == 4, "a session still stopping counts as running")
    w.unit("linus", "inactive")
    r = w.run("ada", "power-off", "--wait", 0)
    expect(r.returncode == 0 and r.stdout.startswith("POWERING-OFF") and w.powered_off(), "all down: power off", r)
    expect(w.unit("ada") == "active", "the last agent's own session is left to the machine")


def late_agent_counts(w):
    w.start()
    w.leaves("grace", "linus")
    w.home("margaret")
    w.unit("margaret", "activating")
    r = w.leave("ada")
    expect(r.stdout.startswith("LEFT 1: margaret"), "an agent started since then counts as on", r)
    expect(w.run("linus", "stop").returncode == 0, "linus stops")
    w.edit(agents={a: e for a, e in w.rec()["agents"].items() if a != "margaret"})
    r = w.run("ada", "power-off", "--wait", 0)
    expect(r.returncode == 4 and "not saved: margaret" in r.stdout and not w.powered_off(), "and holds the power", r)


def only_the_last_powers_off(w):
    w.start()
    w.leaves("grace", "linus", "ada")
    r = w.run("grace", "power-off", "--wait", 0)
    expect(r.returncode == 2 and not w.powered_off(), "only the last agent powers off", r)


def stop_needs_leave(w):
    w.start()
    r = w.run("grace", "stop")
    expect(r.returncode == 2 and w.unit("grace") == "active", "an agent that has not left cannot stop", r)


def no_command(w):
    b = w.tmp / "bin"
    w.config("", "")
    expect("note: agents cannot stop" in w.start().stdout, "start says a person is needed")
    r = w.leave("grace")
    expect("stays up, idle" in r.stdout, "the message does not claim a stop", r)
    w.leave("linus")
    r = w.run("grace", "stop")
    expect(r.returncode == 5 and "A person runs: sudo systemctl stop claude-agent-grace.service" in r.stdout,
           "stop names the command a person runs", r)
    w.leave("ada")
    r = w.run("ada", "power-off", "--wait", 0)
    expect(r.returncode == 5 and "A person runs: sudo systemctl poweroff" in r.stdout,
           "power-off names the command a person runs", r)
    (w.tmp / "install/.claude/skills/fleet-shutdown/config.json").unlink()
    expect(w.run("grace", "stop").returncode == 5, "no config.json reads the same")
    w.config(f"{b}/sudo -n {b}/systemctl stop --no-block <unit>", f"{b}/sudo -n {b}/power-off")
    (w.tmp / "no-sudo").touch()
    r = w.run("grace", "stop")
    expect(r.returncode == 5 and "a password is required" in r.stdout and "A person runs: " in r.stdout,
           "a refused sudo names it too", r)
    for a in ("grace", "linus"):
        w.unit(a, "inactive")
    r = w.run("ada", "power-off", "--wait", 0)
    expect(r.returncode == 5 and "A person runs: sudo systemctl poweroff" in r.stdout, "for the power as well", r)
    expect(not w.rec()["powering_off_at"], "and the record does not say it ran")
    expect(not w.powered_off(), "nothing powered off")


def dry_run(w):
    w.start()
    w.leave("grace")
    w.leave("linus")
    r = w.run("grace", "stop", "--dry-run")
    expect(r.returncode == 0 and r.stdout.startswith("WOULD-RUN ") and w.unit("grace") == "active",
           "a dry stop stops nothing", r)
    w.leave("ada")
    for a in ("grace", "linus"):
        expect(w.run(a, "stop").returncode == 0, f"{a} stops")
    before = w.record.read_text(), w.calls()
    r = w.run("ada", "power-off", "--dry-run", "--wait", 0)
    expect(r.returncode == 0 and "message: I'm the last agent. Everyone is saved." in r.stdout,
           "a dry power-off prints the message", r)
    expect((w.record.read_text(), w.calls()) == before and not w.powered_off(), "and changes nothing", r)


def cancel(w):
    w.start()
    w.leaves("grace", "linus")
    w.past_deadline()
    w.run("linus", "ask")
    r = w.run("ada", "cancel", "--by", PERSON)
    expect(r.returncode == 0 and "grace is inactive; start it: sudo systemctl start claude-agent-grace.service"
           in r.stdout and "linus is active" in r.stdout, "cancel says how to start each agent that left", r)
    r = w.run("linus", "power-off", "--anyway-by", PERSON, "--wait", 0)
    expect(r.returncode == 2 and not w.powered_off(), "nothing powers off after a cancel", r)
    expect(w.run("ada", "cancel", "--by", PERSON).returncode == 1, "a second cancel has nothing to end")
    expect(w.run("linus", "back").stdout.count("\nRESTORE ") == 1, "and the can is restored")


def back_in_the_same_boot(w):
    w.start()
    w.leaves("grace", "linus")
    w.home("margaret")
    for a, says in (("grace", "next: shutdown.py stop\n"), ("linus", "next: shutdown.py status --wait"),
                    ("margaret", "section 3")):
        r = w.run(a, "back")
        expect(r.returncode == 1 and r.stdout.startswith("OPEN ") and says in r.stdout
               and "RESTORE" not in r.stdout, f"{a}, started while a shutdown is open, is told so", r)


def roster(w):
    w.home("margaret")
    w.unit("margaret", "inactive")
    r = w.start()
    expect("other agents: grace, linus\n" in r.stdout, "the roster is the running sessions", r)
    r = w.open("grace")
    expect(r.returncode == 1 and r.stdout.startswith("ALREADY-OPEN "), "one shutdown at a time", r)


def silent_manager(w):
    (w.tmp / "manager-down").touch()
    r = w.open()
    expect(r.returncode == 3 and not w.record.exists(), "a manager that cannot answer is no verdict", r)


def user_form(w):
    """User units, whose user stops them with no command configured."""
    w.config("", "")
    wants = w.tmp / "xdg/systemd/user/default.target.wants"
    wants.mkdir()
    (wants / "claude-agent-ada.service").symlink_to("/dev/null")
    r = w.start()
    expect("session unit of grace, linus is not enabled" in r.stdout, "a unit no boot starts is named", r)
    w.leaves("grace", "linus")
    expect(w.calls() == ["systemctl --user stop --no-block claude-agent-grace.service"]
           and w.unit("grace") == "inactive", "a user unit is stopped by its own user")


def restart_machine(w):
    r = w.start()
    expect(r.stdout.count("the machine restarts at the end") == 2, "start and its announcement say it restarts", r)
    w.leaves("grace", "linus", "ada")
    expect(w.run("ada", "stop", "--wait", 0).returncode == 2 and w.unit("ada") == "active", "the last does not stop")
    before = w.record.read_text(), w.calls()
    r = w.run("ada", "power-off", "--dry-run", "--wait", 0)
    expect(r.returncode == 0 and r.stdout.startswith("WOULD-RUN ") and "message: I'm the last agent. Everyone is saved. "
           "I'm restarting the machine now." in r.stdout, "the last says that it restarts the machine", r)
    expect((w.record.read_text(), w.calls()) == before, "a dry run changes nothing")
    r = w.run("ada", "power-off", "--wait", 0)
    expect(w.restarted() and not w.powered_off(), "the machine is restarted, not powered off", r)
    expect(r.returncode == 0 and r.stdout.startswith("RESTARTING"), "and it says so", r)
    expect("the restart command ran at" in w.run("ada", "status").stdout, "as does status")
    w.boot("boot-two")
    r = w.run("grace", "back")
    expect(r.returncode == 0 and "\nRESTORE " in r.stdout and not w.record.exists(), "each restores after the boot", r)
    expect(w.closed()["outcome"] == "ended by a reboot", "and the log says how it ended")


def restart_by_a_person(w):
    """No reboot command, and a session its own user can stop: before another skill's
    step even a PERSON answer waits until the others are down."""
    (w.tmp / "install/.claude/skills/restart/config.json").unlink()
    r = w.start("ada", "--first", "next-step")
    expect("note: agents cannot restart this machine; " in r.stdout, "start says a person restarts it", r)
    for a in ("grace", "linus", "ada"):
        w.leave(a)
    last = "power-off", "--after", "next-step", "--dry-run", "--wait", 0
    r = w.run("ada", *last)
    expect(r.returncode == 4 and "still running: grace, linus\n" in r.stdout,
           "a person is not told to restart while others still run", r)
    for a in ("grace", "linus"):
        expect(w.run(a, "stop").returncode == 0, f"{a} stops")
    r = w.run("ada", *last)
    expect(r.returncode == 5 and "A person runs: sudo systemctl reboot\n" in r.stdout and not w.restarted(),
           "then it names the command a person runs", r)


def restart_anyway(w):
    w.start()
    w.leaves("grace", "ada")
    w.past_deadline()
    r = w.run("ada", "ask")
    expect(r.returncode == 0 and 'Say "restart anyway"' in r.stdout and "power off" not in r.stdout,
           "the question is about a restart, not the power", r)
    r = w.run("ada", "power-off", "--anyway-by", PERSON, "--wait", 0)
    expect(r.returncode == 0 and w.restarted() and w.unit("linus") == "active", "restart anyway does it", r)


def another_skill_first(w):
    """The last step is another skill's: the last agent is sent there, and cannot end the shutdown before it."""
    last = "stop" if w.machine == "on" else "power-off"

    def ended():
        return w.powered_off() or w.restarted() or w.unit("ada") == "inactive"
    r = w.open("ada", PERSON, "--first", "no-such-skill")
    expect(r.returncode == 2 and not w.record.exists(), "a skill this install does not have is refused", r)
    w.start("ada", "--first", "next-step")
    for a in ("grace", "linus", "ada"):
        r = w.leave(a)
    says = f"next: load /next-step and do its step for the last agent; it ends this shutdown with shutdown.py {last} " \
           "--after next-step\n"
    expect(r.stdout.startswith("LAST") and says in r.stdout, "next: sends the last agent to that skill", r)
    expect("next: shutdown.py stop\n" in w.run("grace", "status").stdout, "and only the last")
    for a in ("grace", "linus"):
        expect(w.run(a, "stop").returncode == 0, f"{a} stops")
    for wrong in ((), ("--after", "canning"), ("--dry-run",)):
        r = w.run("ada", last, *wrong, "--wait", 0)
        expect(r.returncode == 2 and "/next-step" in r.stderr and not ended(), "the last step waits for that skill", r)
    r = w.run("ada", last, "--after", "next-step", "--dry-run", "--wait", 0)
    expect(r.returncode == 0 and r.stdout.startswith("WOULD-RUN ") and not ended(), "that skill can ask who is out", r)
    r = w.run("ada", last, "--after", "next-step", "--wait", 0)
    expect(r.returncode == 0 and ended(), "and ends the shutdown when it is done", r)


def nobody_first(w):
    w.start()
    w.leaves("grace", "linus", "ada")
    r = w.run("ada", "power-off", "--after", "next-step", "--wait", 0)
    expect(r.returncode == 2 and not w.powered_off(), "a skill the shutdown does not name cannot end it", r)
    rec = w.rec()
    del rec["first"]
    w.record.write_text(json.dumps(rec))
    r = w.run("ada", "power-off", "--wait", 0)
    expect(r.returncode == 0 and w.powered_off(), "a record of a release without --first is read", r)


def called_off_before_the_restart(w):
    """The other skill's step failed: a fleet admin's cancel brings the fleet back in the same boot."""
    w.start("ada", "--first", "next-step")
    w.leaves("grace", "linus", "ada")
    r = w.run("ada", "cancel", "--by", PERSON)
    expect(r.returncode == 0 and all(f"start it: sudo systemctl start claude-agent-{a}.service" in r.stdout
                                     for a in ("grace", "linus")), "cancel says how to start each agent", r)
    r = w.run("ada", "power-off", "--after", "next-step", "--wait", 0)
    expect(r.returncode == 2 and not w.restarted(), "nothing restarts after it", r)
    for a in ("grace", "linus", "ada"):
        w.unit(a, "active")
        r = w.run(a, "back")
        expect(r.returncode == 0 and "\nRESTORE " in r.stdout, "every agent restores without a restart", r)
    c = w.closed()
    expect((c["outcome"], c["machine"], c["first"], c["powering_off_at"])
           == (f"cancelled by {PERSON}", "restart", "next-step", None), f"the log claims no restart: {c}")


# --------------------------------------------------------- what each case must see

LOCK = "    return claim_module()._DirLock(str(d))\n"
UP = "            if not unsaved and not (up and wait_for_others):\n"
ON = {"machine": "on"}
AGAIN = {"machine": "restart"}
MUTANTS = [
    # case, World arguments, the text removed, what replaces it, the marker
    (one_last, {"agents": ("ada", "grace", "linus", "margaret", "edsger", "barbara")},
     LOCK, "    import contextlib\n    return contextlib.nullcontext()\n", "exactly one LAST"),
    (unverified_refused, {}, "    if code:\n        return 1, [f\"NOT-VERIFIED", "    if False:\n        return 1, [f\"NOT-VERIFIED",
     "an unverified can is refused"),
    (wrong_can_refused, {}, "    if can not in map(os.path.realpath, shutdown_cans()):\n", "    if False:\n", "is refused"),
    (old_can_refused, {}, ".group(1) < rec[\"id\"]:\n", ".group(1) < \"\":\n", "older than the shutdown is refused"),
    (stale_after_boot, {}, "rec[\"boot\"] == boot()", "True", "powers nothing off"),
    (start_over_stale, {}, "rec[\"boot\"] == boot()", "True", "does not block a new shutdown"),
    (clock_step, {}, "services.boot_id()", "str(services.boot_time())", "a clock step does not end"),
    (killed_writing, {}, "    tmp = claim_module()._write_tmp(str(d), RECORD, caller(), json.dumps(rec, indent=1).encode())\n"
     "    os.replace(tmp, d / RECORD)\n",
     "    fd = os.open(d / RECORD, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)\n"
     "    os.write(fd, json.dumps(rec, indent=1).encode())\n", "the record is whole"),
    (crash_is_no_answer, {}, "    except Exception as e:  # noqa: BLE001", "    except KeyError as e:  # noqa: BLE001",
     "never 1"),
    (last_to_finish_stays, {}, "    if rec[\"last_saved\"] == me and not rec[\"down_at\"]:\n", "    if False:\n",
     "the last to finish cannot stop"),
    (deadline, {}, "            unsaved = missing(rec)\n            up", "            unsaved = [] if late(rec) else missing(rec)\n            up",
     "nor when the unsaved agent's session has died"),
    (deadline, {}, "now() > datetime.fromisoformat(rec[\"deadline\"])", "False", "past the deadline: exit 4"),
    (deadline, {}, "        if rec[\"last_saved\"] != me:\n            raise Refused(f\"only", "        if False:\n            raise Refused(f\"only",
     "only the last to finish asks"),
    (deadline, {}, "    return bool(q) and (q", "    return False and (q", "does not ask the same question again"),
    (late_finish_resumes, {}, "            entry[\"state\"], rec[\"last_saved\"] = SAVED, me\n",
     "            entry[\"state\"], rec[\"last_saved\"] = SAVED, rec[\"question\"] and rec[\"last_saved\"] or me\n", "finishing late is the last"),
    (anyway, {}, "                if not late(rec) or not set(missing(rec)) <= set(named):\n", "                if False:\n",
     "before the question"),
    (anyway, {}, "    who = a.anyway_by and admin(\"--anyway-by\", a.anyway_by)\n", "    who = \"Ada Example\"\n",
     "only a fleet admin says"),
    (anyway, {}, "                if not a.dry_run:\n", "                if True:\n", "a dry run records nothing"),
    (anyway_covers_the_named, {}, "not set(missing(rec)) <= set(named)", "not named", "does not cover margaret"),
    (anyway_waits_for_the_saved, {}, "x != me and x not in given_up(rec)]", "x != me and not rec[\"override\"]]",
     "still posting its line"),
    (anyway_waits_for_the_saved, {}, "sorted(given_up(rec) + missing(rec))", "missing(rec)",
     "a second answer adds to the first"),
    (only_admins, {}, "        if x[\"id\"] == value:\n", "        if True:\n", "only a fleet admin opens"),
    (only_admins, {}, "    if not admins:\n", "    if not admins and False:\n", "naming the key"),
    (only_admins, {}, "    admin(\"--by\", a.by)\n", "", "only a fleet admin cancels"),
    (others_down_first, {}, UP, "            if not unsaved:\n", "no power-off while another session runs"),
    (late_agent_counts, {}, "        rec[\"agents\"].setdefault(agent, {\"state\": ON})\n", "        pass\n",
     "an agent started since then counts"),
    (only_the_last_powers_off, {}, "            if rec[\"last_saved\"] != me:\n", "            if False:\n",
     "only the last agent powers off"),
    (stop_needs_leave, {}, "    if rec[\"agents\"].get(me, {}).get(\"state\") != SAVED:\n        raise", "    if False:\n        raise",
     "has not left cannot stop"),
    (no_command, {}, "        return run(argv) if argv else \"no service.stop_command\"\n", "        return run(argv) if argv else None\n",
     "stop names the command"),
    (dry_run, {}, "        if a.dry_run:\n            return 0, [f\"WOULD-RUN {shlex.join(argv)}",
     "        if False:\n            return 0, [f\"WOULD-RUN {shlex.join(argv)}", "a dry power-off prints"),
    (machine_is_said, ON, "required=True, choices=list(END)", "default=\"off\", choices=list(END)",
     "without --machine opens nothing"),
    (machine_is_said, ON, "            if rec[\"machine\"] != machine:\n", "            if False:\n",
     "power-off refuses when the machine stays on"),
    (last_to_finish_stays, ON, "    if rec[\"last_saved\"] == me and not rec[\"down_at\"]:\n", "    if False:\n",
     "the last to finish cannot stop"),
    (last_to_finish_stays, ON, "        if missing(rec) and not a.anyway_by:\n", "        if False:\n",
     "the last to finish cannot stop"),
    (last_to_finish_stays, {}, "            if rec[\"machine\"] != machine:\n", "            if False:\n",
     "the last to finish cannot stop with nobody missing"),
    (back_in_the_same_boot, ON, "    if rec:\n        return 1, [f\"OPEN", "    if False:\n        return 1, [f\"OPEN",
     "is told so"),
    (fleet_only, ON, UP, "            if not unsaved:\n", "does not stop while another session runs"),
    (fleet_only, ON, "        start = by_hand(\"start\", units_of(rec[\"agents\"]))\n", "        start = \"\"\n",
     "how to start it"),
    (fleet_only, ON, "        if a.dry_run and able:\n", "        if False:\n", "how to start it"),
    (started_again, ON, "        rec[\"down_at\"] = iso(now())\n", "", "restores its can in the same boot"),
    (started_again, ON, "    return this_boot(rec) and bool(rec[\"down_at\"])\n", "    return False\n",
     "read as down on purpose"),
    (started_again, ON, "            if left:\n", "            if False:\n", "read as down on purpose"),
    (start_over_down, ON, "    return this_boot(rec) and not rec[\"down_at\"]\n", "    return this_boot(rec)\n",
     "does not block a new one"),
    (reboot_after_down, ON, "rec[\"boot\"] == boot()", "True", "ends it"),
    (interrupted_stop, ON, "    if not (is_down(rec) and rec[\"last_saved\"] == me):\n", "    if True:\n",
     "finished by asking again"),
    (stop_anyway, ON, "        if able and lost and not a.dry_run:\n", "        if False:\n",
     "stops the agent the question named"),
    (stop_anyway, ON, "    if rec[\"machine\"] == \"off\":\n        question", "    if True:\n        question",
     "about stopping, not the power"),
    (anyway_covers_the_named, ON, "not set(missing(rec)) <= set(named)", "not named", "does not cover margaret"),
    (late_finish_fleet_only, ON, "            entry[\"state\"], rec[\"last_saved\"] = SAVED, me\n",
     "            entry[\"state\"], rec[\"last_saved\"] = SAVED, rec[\"question\"] and rec[\"last_saved\"] or me\n",
     "finishing late is the last"),
    (given_up_cannot_leave, ON, "        if rec[\"machine\"] == \"on\" and me in given_up(rec):\n            raise",
     "        if False:\n            raise", "does not become the last"),
    (given_up_cannot_leave, ON, "label(rec, x) in (SAVED, \"given up\")", "label(rec, x) == SAVED",
     "a cancel says how to start it"),
    (fleet_only_no_command, ON, "    return finish(a, \"on\", able, act)\n", "    return finish(a, \"on\", True, act)\n",
     "what a person runs to stop and to start"),
    (last_stop_fails, ON, "        why = stop_session(unit, scope)\n        if why is None:\n",
     "        why = stop_session(unit, scope)\n        if True:\n", "a last stop that fails"),
    (cancel, {}, "        close(d, rec, f\"cancelled by {a.by}\")\n", "        pass\n", "nothing powers off after a cancel"),
    (back_in_the_same_boot, {}, "    if rec:\n        return 1, [f\"OPEN", "    if False:\n        return 1, [f\"OPEN",
     "is told so"),
    (roster, {}, "            if active not in (\"inactive\", \"failed\"):\n                out[", "            if True:\n                out[",
     "the roster is the running sessions"),
    (silent_manager, {}, "        if st[\"active\"] in (\"\", \"unknown\"):\n", "        if False:\n", "is no verdict"),
    (restart_machine, AGAIN, "\"skill\": \"restart\", \"key\": \"reboot_command\"",
     "\"skill\": SKILL, \"key\": \"power_off_command\"", "restarted, not powered off"),
    (restart_by_a_person, {**AGAIN, "scope": "user"}, "    wait = argv is not None or (", "    wait = argv is not None and (",
     "while others still run"),
    (restart_anyway, AGAIN, "    elif rec[\"machine\"] == \"restart\":\n        question",
     "    elif False:\n        question", "about a restart"),
    (another_skill_first, AGAIN, "        if rec[\"first\"]:\n            return", "        if False:\n            return",
     "next: sends the last agent"),
    (another_skill_first, {}, "            if a.after != rec[\"first\"]:\n", "            if False:\n",
     "the last step waits for that skill"),
    (another_skill_first, ON, "            if a.after != rec[\"first\"]:\n", "            if False:\n",
     "the last step waits for that skill"),
    (another_skill_first, {}, "    if a.first is not None and not has_skill(a.first):\n", "    if False:\n",
     "does not have is refused"),
    (nobody_first, {}, "            if a.after != rec[\"first\"]:\n",
     "            if rec[\"first\"] and a.after != rec[\"first\"]:\n", "does not name cannot end it"),
    (nobody_first, {}, "    rec.setdefault(\"first\", None)", "    rec[\"first\"]", "a release without --first"),
    (called_off_before_the_restart, AGAIN, "        close(d, rec, f\"cancelled by {a.by}\")\n",
     "        close(d, rec, \"finished\")\n", "the log claims no restart"),
    (user_form, {"scope": "user"}, "    if scope == \"system\":\n        argv", "    if True:\n        argv", "grace stops"),
]


class ShutdownTest(unittest.TestCase):
    def world(self, **kw):
        w = World(**kw)
        self.addCleanup(shutil.rmtree, w.tmp, ignore_errors=True)
        return w

    def mutant(self, old, new):
        """A fleet tree whose shutdown.py or hostrecord.py lacks one property, lib
        copied and the rest linked."""
        root = Path(os.path.realpath(tempfile.mkdtemp(prefix="fleet-shutdown-mutant-")))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        skills = root / ".claude/skills"
        (skills / "fleet-shutdown").mkdir(parents=True)
        shutil.copytree(REPO / "lib", root / "lib", ignore=shutil.ignore_patterns("__pycache__", "*.test.py"))
        for skill in (REPO / ".claude/skills").iterdir():
            if skill.name != "fleet-shutdown":
                (skills / skill.name).symlink_to(skill)
        self.assertEqual(sum(s.read_text().count(old) for s in SOURCES), 1,
                         f"NO VERDICT: the text a control removes occurs once: {old!r}")
        for source in SOURCES:
            (root / source.relative_to(REPO)).write_text(source.read_text().replace(old, new))
        return root / SCRIPT.relative_to(REPO)

    def test_no_example_is_a_command_that_runs(self):
        for skill, keys in (("fleet-shutdown", ("stop_command", "power_off_command")), ("restart", ("reboot_command",))):
            service = json.loads((HERE.parent / skill / "config.example.json").read_text())["service"]
            for key in keys:
                self.assertIsNone(shutil.which(service[key].split()[0]), key)

    def launchd(self, machine):
        w = self.world(scope="user", machine=machine)
        state, calls = w.tmp / "launchd.json", w.tmp / "launchd-calls"
        domain, label = f"gui/{os.getuid()}", f"{PLIST_PREFIX}.session."
        job = {"path": "/x", "state": "running", "pid": 7, "argv": ["/x"], "runs": 1}
        state.write_text(json.dumps({"loaded": {domain: {label + a: dict(job) for a in ("ada", "grace")}}}))
        w.env.update(FLEET_SERVICE_BACKEND="launchd", FAKE_LAUNCHD_STATE=str(state), FAKE_LAUNCHD_CALLS=str(calls),
                     FLEET_LAUNCHCTL=str(REPO / "tests/fixtures/launchd/fake-launchctl"))
        w.start()
        return w, calls, f"{domain}/{label}"

    def test_launchd(self):
        """A LaunchAgent is stopped by SIGTERM, and stays loaded for its start command."""
        w, calls, label = self.launchd("off")
        w.leaves("grace", "ada")
        self.assertIn(f"kill TERM {label}grace", calls.read_text().splitlines())
        self.assertIn(f"grace is inactive; start it: launchctl kickstart {label}grace",
                      w.run("ada", "cancel", "--by", PERSON).stdout)

    def test_launchd_fleet_only(self):
        w, calls, label = self.launchd("on")
        w.leaves("grace", "ada")
        self.assertIn(f"run: launchctl kickstart {label}ada; launchctl kickstart {label}grace\n",
                      w.run("ada", "stop", "--dry-run", "--wait", 0).stdout)
        r = w.run("ada", "stop", "--wait", 0)
        self.assertEqual(r.returncode, 0, r.said)
        self.assertIn(f"kill TERM {label}ada", calls.read_text().splitlines())
        self.assertTrue(w.run("ada", "status").stdout.startswith("DOWN "))


def add(n, case, kw, old, new, marker):
    def test(self):
        case(self.world(**kw))

    def control(self):
        try:
            case(self.world(script=self.mutant(old, new), **kw))
        except AssertionError as e:
            self.assertIn(marker, str(e), f"NO VERDICT: the control of {case.__name__} failed for another reason")
        else:
            self.fail(f"NO VERDICT: {case.__name__} passes without the property it is about")
    machine = f"_machine_{kw['machine']}" if "machine" in kw else ""
    setattr(ShutdownTest, f"test_{case.__name__}{machine}", test)
    setattr(ShutdownTest, f"test_control_{n:02}_{case.__name__}", control)


for number, row in enumerate(MUTANTS):
    add(number, *row)

if __name__ == "__main__":
    unittest.main()

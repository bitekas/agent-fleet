#!/usr/bin/env python3
"""Tests for update.py, through its real command line, with shutdown.py, can.py and
claim.py real and every machine, GitHub and the service managers replaced.

NOTHING HERE CAN TOUCH THE HOST, ANOTHER MACHINE OR GITHUB. Each World is a temporary
directory: its own host settings, HOME, agent homes, claims directory and install, and
one directory per machine (m/<name>) that says whether it is up, its boot id, kernel,
packages and units. Every command that could reach or change anything (STUBS) is a stub
that comes first on PATH and knows only that directory; World.__init__ refuses to run
when one of the names resolves to anything else, and the stub refuses a command it was
not told about. Do not relax either: a miss here updates, restarts or powers off the
machine running the tests, or drains real CI runners.

EVERY CASE HAS ITS CONTROL. A case is a function of a World. test_<case> runs it on
update.py; test_control_<n>_<case> runs it on a copy of the fleet tree with one
property removed from update.py (MUTANTS), and that run must fail with the marker that
names the property. A mutant that passes, or fails for another reason, is NO VERDICT:
the case could not have seen the property go. A case without a row does not run.

WHAT THIS CANNOT SAY: whether GitHub, systemd, apt, Homebrew and softwareupdate behave
as the stub does. SKILL.md section 9 lists what only real machines can show.

Run: python3 .claude/skills/update-stack/update.test.py
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(os.path.realpath(__file__)).parent
REPO = HERE.parents[2]
SCRIPT = HERE / "update.py"
SHUTDOWN = REPO / ".claude/skills/fleet-shutdown/shutdown.py"
STUBS = ("sudo", "ssh", "incus", "gh", "systemctl", "systemd-run", "launchctl", "loginctl", "dpkg", "apt-get", "brew",
         "softwareupdate", "sw_vers", "sysctl", "uname", "shutdown", "reboot", "poweroff", "halt", "init",
         "toolcheck", "pgrep", "power-off", "restart-machine")
ADDRESS = "slack:channel:CEXAMPLE1:1767000000.000100"
PERSON, OTHER = "slack:UEXAMPLE99", "slack:UEXAMPLE98"
REPOSITORY, UNIT = "example/app", "ci-runner@1"
SECRET = "correct-horse-battery"
OFFER = ("Software Update Tool\n\nFinding available software\nSoftware Update found the following new or updated software:\n"
         "* Label: Command Line Tools for Xcode 27.3-27.3\n\tTitle: Command Line Tools for Xcode 27.3, Version: 27.3, "
         "Size: 900000KiB, Recommended: YES, \n"
         "* Label: macOS Tahoe 27.3.1-26D9001\n\tTitle: macOS Tahoe 27.3.1, Version: 27.3.1, Size: 3000000KiB, "
         "Recommended: YES, Action: restart, \n"
         "* Label: macOS Next 28.0-27A1\n\tTitle: macOS Next 28.0, Version: 28.0, Size: 9000000KiB, Recommended: YES, "
         "Action: restart, \n")

STUB = r'''
import fcntl, json, os, re, subprocess, sys, time
from pathlib import Path
W, name, args = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
on = os.environ.get("W_ON", "box")
M = W / "m" / on
if (name, args[:1]) not in (("systemctl", ["show"]), ("gh", ["api"])) or "-X" in args:
    with open(W / "calls", "a") as f:
        f.write(json.dumps([on, name, *args]) + "\n")

def read(rel, default="", m=None):
    p = (m or M) / rel
    return p.read_text() if p.exists() else default

def say(text, code=0):
    print(text)
    sys.exit(code)

def told_to_fail(key):
    if (M / "fail" / key).exists():
        code, text = (M / "fail" / key).read_text().split("\n", 1)
        say(text, int(code))

def rest(argv, **env):
    sys.exit(subprocess.run(argv, env={**os.environ, **env}).returncode)

def boot(m):
    m = W / "m" / m
    p = m / "proc/sys/kernel/random/boot_id"
    p.write_text(p.read_text().strip() + "+\n")
    kernels = sorted(k.name for k in (m / "boot").glob("vmlinuz-*"))
    if kernels:
        (m / "kernel").write_text(kernels[-1].removeprefix("vmlinuz-"))
    if (m / "stays-down").exists():
        (m / "down").touch()

def there(m, argv):
    if (W / "m" / m / "down").exists():
        say("no answer from " + m, 255 if name == "ssh" else 1)
    rest(argv, W_ON=m, FLEET_PROC=str(W / "m" / m / "proc"), FLEET_BOOT=str(W / "m" / m / "boot"))

if name == "sudo":
    if args[0] != "-n":
        say("sudo without -n", 64)
    if (M / "no-sudo").exists():
        say("sudo: a password is required", 1)
    rest(args[1:])
elif name == "ssh":
    while args[0] == "-o":
        args = args[2:]
    print("** WARNING: from ssh, %d" % time.time_ns(), file=sys.stderr, flush=True)
    there(args[0].split("@")[1], ["sh", "-c", " ".join(args[1:])])
elif name == "incus":
    if args[0] == "exec" and args[2] == "--":
        there(args[1], args[3:])
    if args[:2] == ["snapshot", "create"]:
        sys.exit(0)
elif name == "systemctl":
    user, args = "--user" in args, [a for a in args if a != "--user"]
    verb, words = args[0], [a for a in args[1:] if not a.startswith("-") and not a.startswith("SIG")]
    unit = M / "units" / words[0]
    if verb == "show":
        if unit.exists() and not user:
            say("LoadState=loaded\nActiveState=" + unit.read_text().strip())
        say("LoadState=not-found\nActiveState=inactive")
    if verb == "is-active":
        if "--quiet" in args:
            sys.exit(0 if read(unit) == "active" else 3)
        say(read(unit, "inactive"), 0 if read(unit) == "active" else 3)
    if verb == "kill" and "--kill-whom=main" in args:
        (M / "frozen" / words[0]).touch() if "SIGSTOP" in args else (M / "frozen" / words[0]).unlink(missing_ok=True)
        sys.exit(0)
    if verb == "stop":
        unit.write_text("inactive")
        (M / "frozen" / words[0]).unlink(missing_ok=True)
        sys.exit(0)
    if verb == "disable":
        sys.exit(0)
    if verb == "enable" and "--now" in args:
        unit.write_text("active")
        sys.exit(0)
elif name == "systemd-run":
    n = next(i for i, a in enumerate(args) if not a.startswith("-"))
    keep = [a.removeprefix("--setenv=") for a in args[:n] if a.startswith("--setenv=")]
    if any("=" in k for k in keep) or "--user" not in args[:n]:
        say("a value on the command line, or not the user's manager", 64)
    if (W / "no-manager").exists():
        say("Failed to connect to user scope bus", 1)
    env = {"HOME": str(W / "home"), "PATH": os.environ["PATH"], **{k: os.environ[k] for k in keep}}
    p = subprocess.Popen(args[n:], env=env, cwd=os.getcwd() if "--same-dir" in args else "/", start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (W / "job.pid").write_text(str(p.pid))
    sys.exit(0)
elif name == "dpkg":
    say(read("audit")) if args == ["--audit"] else sys.exit(0 if args == ["--configure", "-a"] else 64)
elif name == "apt-get":
    if "update" in args:
        # A mirror that is down is exit 0 with a warning, unless --error-on=any.
        say(read("mirror"), 100 if read("mirror") and "--error-on=any" in args else 0)
    if "install" in args and "-f" in args:
        sys.exit(0 if "--no-remove" in args else 64)
    if "upgrade" in args and "--with-new-pkgs" in args:
        # Like the real one, it speaks the machine's language unless told otherwise.
        english = os.environ.get("LC_ALL") == "C"
        if "-s" in args:
            text = read("pending", "0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.")
            say(text if english else text.replace("upgraded", "aktualisiert"))
        while (M / "slow").exists():
            time.sleep(0.05)
        told_to_fail("upgrade")
        time.sleep(float(read("takes", "0")))
        say("Reading package lists...\n" + ("The following packages have been kept back:" if english else
            "Die folgenden Pakete sind nicht dabei:") + "\n  libexample tool-example\n"
            "Setting up linux-image...")
elif name == "brew":
    if args == ["update"] or args[0] == "pin":
        told_to_fail(args[0])
        sys.exit(0)
    if args == ["outdated", "--formula", "--quiet"]:
        print("Warning: something about a tap", file=sys.stderr)
        say(read("outdated"))
    if args[:3] == ["upgrade", "--formula", "--no-ask"]:
        told_to_fail("upgrade")
        sys.exit(0)
elif name == "softwareupdate":
    if args == ["--list"]:
        say(read("offer", "No new software available."))
    if args[0] == "--install" and args[-1] == "--stdinpass":
        (W / "stdin").write_text(sys.stdin.read())
        told_to_fail("macos")
        (M / "version").write_text(re.search(r"(\d+(\.\d+)+)-", args[1])[1])
        boot(on)
        sys.exit(0)
elif name == "sw_vers":
    say(read("version"))
elif name == "sysctl" and args == ["-n", "kern.bootsessionuuid"]:
    say(read("proc/sys/kernel/random/boot_id").strip())
elif name == "uname":
    say(read("kernel"))
elif name == "shutdown" and on != "box":
    if args == ["-r", "now"]:
        boot(on)
        sys.exit(0)
    if args == ["-h", "now"]:
        (M / "down").touch()
        sys.exit(0)
elif name == "pgrep" and args == ["-a", "-u", "your-ci-user", "-x", "Runner.Listener"]:
    say(read("listeners"))
elif name == "toolcheck":
    time.sleep(float(read("tool-hangs", "0")))
    told_to_fail("tool")
    say("fine")
elif name in ("power-off", "restart-machine"):
    (W / name).touch()
    sys.exit(0)
elif name == "gh" and args[0] == "api":
    args, method, fields = args[1:], "GET", []
    while args[0].startswith("-") or len(args) > 1:
        i = next(i for i, a in enumerate(args) if a.startswith("-"))
        if args[i] == "-X":
            method = args[i + 1]
        elif args[i] == "-f":
            fields.append(args[i + 1])
        del args[i:i + 2]
    path = args[0]
    down = W / "gh-down"
    if down.exists() and re.search(down.read_text(), method + " " + path):
        print("gh: Server Error (HTTP 500)", file=sys.stderr)
        sys.exit(1)
    lock = open(W / "gh.lock", "a")
    fcntl.flock(lock, fcntl.LOCK_EX)
    s = json.loads((W / "gh.json").read_text())

    def end(answer=None, code=0):
        (W / "gh.json").write_text(json.dumps(s))
        if code:
            print("gh: it cannot be done (HTTP %d)" % code, file=sys.stderr)
            sys.exit(1)
        say("" if answer is None else json.dumps(answer))
    bare, _, query = path.partition("?")
    parts = bare.split("/")
    # An unfrozen active supervisor registers a runner when it has none.
    ci = W / "m/ci"
    if (read("units/ci-runner@1", m=ci) == "active" and not (ci / "frozen/ci-runner@1").exists()
            and not (ci / "down").exists() and not any(r["name"].startswith("ci-1-") for r in s["runners"])):
        s["next"] += 1
        s["runners"].append({"id": s["next"], "name": "ci-1-%08x" % s["next"], "status": "online", "busy": False,
                             "labels": [{"name": "linux-ci", "type": "read-only"}]})
    if method == "GET" and len(parts) == 3:
        end({"permissions": {"admin": s["admin"]}})
    if parts[3:5] == ["actions", "runners"]:
        if len(parts) == 5 and method == "GET":
            page = int(re.search(r"\bpage=(\d+)", query.replace("per_page", "size"))[1])
            end({"total_count": len(s["runners"]), "runners": s["runners"] if page == 1 else []})
        r = next((r for r in s["runners"] if r["id"] == int(parts[5])), None)
        if r is None:
            end(code=404)
        if method == "GET":
            end(r)
        if method == "PUT" and parts[6] == "labels":
            r["labels"] = [x for x in r["labels"] if x["type"] != "custom"] + [
                {"name": f.removeprefix("labels[]="), "type": "custom"} for f in fields]
            end({"labels": r["labels"]})
        if method == "DELETE":
            if r["busy"] or r.get("just-assigned"):
                end(code=422)
            s["runners"].remove(r)
            end()
    if parts[3:5] == ["actions", "runs"]:
        if len(parts) == 5:
            runs = [x for x in s["runs"] if "status=" + x["status"] in query]
            end({"total_count": len(runs), "workflow_runs": runs})
        run = next(x for x in s["runs"] if x["id"] == int(parts[5]))
        if parts[6] == "jobs":
            end({"total_count": 1, "jobs": [run["job"]]})
        if parts[6] == "cancel" and method == "POST":
            s["runs"].remove(run)
            end({})
print("NEVER", on, name, sys.argv[3:], file=sys.stderr)
sys.exit(64)
'''


class World:
    def __init__(self, script=SCRIPT, agents=("ada", "grace"), backend="systemd", **conf):
        self.script = script
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="update-stack-test-")))
        self.agents, self.dir = self.tmp / "agents", self.tmp / "claims/update-stack"
        self.record = self.dir / "open.json"
        for d in ("bin", "home", "claims"):
            (self.tmp / d).mkdir(mode=0o700)
        (self.tmp / "stub.py").write_text(STUB)
        for name in STUBS:
            path = self.tmp / "bin" / name
            path.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I -S -B "{self.tmp}/stub.py" "{self.tmp}" {name} "$@"\n')
            path.chmod(0o755)
        for m, kernel in (("box", "7.0.0-9"), ("ci", ""), ("mac", "")):
            for d in ("proc/sys/kernel/random", "boot", "units", "frozen", "fail"):
                (self.tmp / "m" / m / d).mkdir(parents=True)
            self.put(m, "proc/sys/kernel/random/boot_id", f"{m}-boot\n")
            self.put(m, "proc/stat", "btime 1700000000\n")
            if kernel:
                self.kernel(m, kernel)
                self.put(m, "kernel", kernel)
        self.put("mac", "version", "27.2")
        self.put("mac", "outdated", "node@22\nexample/tap/wget\njq")
        self.put("ci", f"units/{UNIT}", "active")
        for a in agents:
            (self.agents / a / ".claude").mkdir(parents=True)
            self.put("box", f"units/claude-agent-{a}.service", "active")
            wants = self.tmp / "xdg/systemd/user/default.target.wants"
            wants.mkdir(parents=True, exist_ok=True)
            (wants / f"claude-agent-{a}.service").symlink_to("/dev/null")
        self.github(admin=True, next=100, runs=[], runners=[
            {"id": 7, "name": "mac-1", "status": "online", "busy": False,
             "labels": [{"name": "self-hosted", "type": "read-only"}, {"name": "mac-builds", "type": "custom"},
                        {"name": "ios", "type": "custom"}]}])
        b = self.tmp / "bin"
        self.json("host.json", {"schema": 1, "agents_root": str(self.agents), "fleet_checkout": str(self.tmp / "fleet"),
                                "claims_dir": str(self.tmp / "claims"), "launchd_prefix": "com.agent-fleet-test"})
        self.json("install/.claude/fleet.json", {
            "schema": 1, "fleet": {"repo": "https://example.com/fleet.git", "min_tag": "v1.0.0"},
            "skills": ["chat-transport", "slack-communication", "fleet-shutdown", "update-stack", "canning"],
            "fleet_admins": [{"name": "Ada Example", "id": PERSON}],
            "transports": {"enabled": ["slack"], "default": "slack"}})
        self.json("install/.claude/skills/fleet-shutdown/config.json", {"service": {
            "stop_command": f"{b}/sudo -n {b}/systemctl stop --no-block <unit>",
            "power_off_command": f"{b}/sudo -n {b}/power-off"}})
        self.json("install/.claude/skills/restart/config.json",
                  {"service": {"reboot_command": f"{b}/sudo -n {b}/restart-machine"}})
        self.conf = {"drain_minutes": 90, "machines": [
            {"name": "ci", "guest": True, "reach": "incus exec ci --", "os": "linux", "root": "", "update": ["apt"],
             "before": ["incus snapshot create ci before-update --reuse"], "proof": ["incus exec ci -- toolcheck"]},
            {"name": "box", "reach": "", "os": "linux", "root": "sudo -n", "update": ["apt"], "back_minutes": 0,
             "proof": ["toolcheck"], "console": "open the console of box"},
            {"name": "mac", "reach": "ssh -o BatchMode=yes admin@mac", "os": "macos", "root": "sudo -n",
             "update": ["brew"], "hold": ["node@22"], "back_minutes": 0, "owner": "admin", "owner_password_file": "",
             "proof": ["ssh -o BatchMode=yes runner@mac 'toolcheck && true'"], "console": "open the console of mac"}],
            "runners": [{"repo": REPOSITORY, "name": "mac-*", "machine": "mac", "drain": "label"},
                        {"repo": REPOSITORY, "name": "ci-1-*", "machine": "ci", "drain": "slot", "unit": UNIT}]}
        self.config(**conf)
        self.env = {"PATH": f"{b}:{os.environ['PATH']}", "HOME": str(self.tmp / "home"), "PYTHONDONTWRITEBYTECODE": "1",
                    "FLEET_HOST_CONFIG": str(self.tmp / "host.json"), "FLEET_CONTEXT_ROOT": str(self.tmp / "install"),
                    "FLEET_PROC": str(self.tmp / "m/box/proc"), "FLEET_BOOT": str(self.tmp / "m/box/boot"),
                    "FLEET_SERVICE_BACKEND": backend, "FLEET_SYSTEMCTL": str(b / "systemctl"),
                    "FLEET_LAUNCHCTL": str(b / "launchctl"), "XDG_CONFIG_HOME": str(self.tmp / "xdg"),
                    "GH_TOKEN": "not-a-real-token", "UPDATE_STACK_POLL_SECS": "0.1",
                    "TMPDIR": os.environ.get("TMPDIR", "/tmp")}
        for name in STUBS:
            if shutil.which(name, path=self.env["PATH"]) != str(b / name):
                raise RuntimeError(f"{name} does not resolve to its stub: refusing to run")

    def end(self):
        """Nothing of the world outlives it: not a job a case left running either."""
        pid = self.tmp / "job.pid"
        if pid.exists():
            try:
                os.killpg(int(pid.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---------------------------------------------------------------- building
    def json(self, rel, data):
        path = self.tmp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def config(self, machines=None, **more):
        """machines: {name: {key: value}} laid over the default ones; None drops one."""
        for name, change in (machines or {}).items():
            self.conf["machines"] = [m for m in ({**m, **(change or {})} if m["name"] == name else m
                                                 for m in self.conf["machines"]) if m["name"] != name or change is not None]
        self.conf.update(more)
        self.json("install/.claude/skills/update-stack/config.json", self.conf)

    def put(self, machine, rel, text=""):
        (self.tmp / "m" / machine / rel).write_text(text)

    def drop(self, machine, rel):
        (self.tmp / "m" / machine / rel).unlink()

    def fails(self, machine, what, code, text):
        self.put(machine, f"fail/{what}", f"{code}\n{text}")

    def kernel(self, machine, version, initrd="x"):
        self.put(machine, f"boot/vmlinuz-{version}", "x")
        self.put(machine, f"boot/initrd.img-{version}", initrd)

    def github(self, **change):
        path = self.tmp / "gh.json"
        self.json("gh.json", {**(json.loads(path.read_text()) if path.exists() else {}), **change})

    def runner(self, name, **change):
        s = json.loads((self.tmp / "gh.json").read_text())
        found = next((r for r in s["runners"] if r["name"].startswith(name)), None)
        if change:
            found.update(change)
            self.github(**s)
        return found

    def busy(self, name, run=1):
        """Give the runner a job, and GitHub the run it belongs to, whose other jobs wait."""
        r = self.runner(name, busy=True)
        s = json.loads((self.tmp / "gh.json").read_text())
        self.github(runs=[*s["runs"], {
            "id": run, "status": "queued", "created_at": "2099-01-01T00:00:00Z", "html_url": f"https://example.com/run/{run}",
            "job": {"name": f"build {run}", "status": "in_progress", "runner_name": r["name"], "run_id": run,
                    "started_at": "2099-01-01T00:00:00Z", "html_url": f"https://example.com/run/{run}/job"}}])

    def labels(self, name="mac-1"):
        return [x["name"] for x in self.runner(name)["labels"] if x["type"] == "custom"]

    def slot(self):
        """active, frozen or inactive"""
        state = (self.tmp / "m/ci/units" / UNIT).read_text()
        return "frozen" if (self.tmp / "m/ci/frozen" / UNIT).exists() else state

    # ----------------------------------------------------------------- running
    def argv(self, agent, *args, script=None):
        return ([sys.executable, "-B", str(script or self.script), *map(str, args)],
                {**self.env, "CLAUDE_CONFIG_DIR": str(self.agents / agent / ".claude")})

    def run(self, *args, agent="ada", script=None):
        argv, env = self.argv(agent, *args, script=script)
        r = subprocess.run(argv, env=env, cwd=self.tmp, capture_output=True, text=True, timeout=170)
        r.said = f"{args[0]} by {agent}: exit {r.returncode}\n{r.stdout}{r.stderr}"
        return r

    def rec(self):
        return json.loads(self.record.read_text())

    def edit(self, change):
        rec = self.rec()
        change(rec)
        self.record.write_text(json.dumps(rec))

    def state(self, machine):
        return self.rec()["machines"][machine]["state"]

    def closed(self):
        return json.loads((self.dir / "closed.jsonl").read_text().splitlines()[-1])

    def upgrades(self):
        """The machines whose packages were upgraded, in order; a look at them is none."""
        return [c.split()[0] for c in self.calls("apt-get") if c.endswith(" upgrade") and " -s " not in c]

    def calls(self, *names):
        """["<machine> <command line>"] of these commands, in order."""
        f = self.tmp / "calls"
        got = [json.loads(ln) for ln in f.read_text().splitlines()] if f.exists() else []
        return [" ".join(c) for c in got if c[1] in names]

    # ------------------------------------------------------------------- steps
    def open(self, end="restart", by=PERSON, *more):
        return self.run("start", "--requester", by, "--post-to", ADDRESS, "--end", end, *more)

    def start(self, end="restart"):
        r = self.open(end)
        expect(r.returncode == 0 and r.stdout.startswith("OPENED "), "start opens an update", r)
        return r

    def past_limit(self):
        def change(rec):
            for m in rec["machines"].values():
                m["deadline"] = "2000-01-01T00:00:00Z"
        self.edit(change)

    def a_minute_later(self, looked=False):
        """Since the last look, which `looked` says there was one of."""
        def change(rec):
            for r in rec["runners"]:
                r["idle_since"] = "2000-01-01T00:00:00Z" if looked or r["idle_since"] else None
        self.edit(change)

    def drained(self, end="restart"):
        self.start(end)
        self.a_minute_later(True)
        r = self.run("status")
        expect(r.returncode == 0 and r.stdout.startswith("DRAINED "), "idle runners are drained", r)
        return r

    def can(self, agent):
        r = self.run("new", "fleet-shutdown", "--level", "agent", agent=agent, script=REPO / ".claude/skills/canning/can.py")
        d = Path(r.stdout.splitlines()[0].removeprefix("CAN "))
        (d / "can.md").write_text(re.sub(r"<fill[^>]*>", "none", (d / "can.md").read_text()))
        return d

    def leave(self, agent):
        r = self.run("leave", "--can", self.can(agent), agent=agent, script=SHUTDOWN)
        expect(r.returncode == 0, f"{agent} leaves", r)
        return r

    def shut(self, end="restart", last="ada"):
        """What really_shut() leaves behind, written at once."""
        names = [a.name for a in self.agents.iterdir()]
        self.json("claims/fleet-shutdown/open.json", {
            "id": "20990101T0000Z", "boot": (self.tmp / "m/box/proc/sys/kernel/random/boot_id").read_text().strip(),
            "opened_at": "2099-01-01T00:00:00Z", "opened_by": last, "machine": end, "first": "update-stack",
            "requester": PERSON, "post_to": ADDRESS, "deadline": "2099-01-01T00:15:00Z",
            "agents": {a: {"state": "saved"} for a in names}, "last_saved": last, "question": None, "override": None,
            "powering_off_at": None, "down_at": None})
        for a in names:
            if a != last:
                self.put("box", f"units/claude-agent-{a}.service", "inactive")

    def really_shut(self, end="restart", last="ada"):
        """The fleet shutdown the DRAINED line asks for, up to its last agent."""
        r = self.run("start", "--machine", end, "--requester", PERSON, "--post-to", ADDRESS, "--first", "update-stack",
                     script=SHUTDOWN)
        expect(r.returncode == 0, "the fleet shutdown opens", r)
        others = [a.name for a in sorted(self.agents.iterdir()) if a.name != last]
        for a in [*others, last]:
            self.leave(a)
        for a in others:
            r = self.run("stop", agent=a, script=SHUTDOWN)
            expect(r.returncode == 0, f"{a} stops", r)

    def through(self, agent="ada", *more):
        """Run the job to its end."""
        r = self.run("run", *more, agent=agent)
        expect(r.returncode == 0 and r.stdout.startswith("STARTED "), "the job starts", r)
        return self.run("status", "--wait", 120, agent=agent)

    def updated(self, end="restart"):
        self.drained(end)
        self.shut(end)
        r = self.through()
        expect(r.returncode == 0 and r.stdout.startswith("UPDATED "), "every machine is updated", r)
        return r

    def boot(self, *also):
        """The agent host comes back with its guest, and with every agent."""
        for m in ("box", "ci", *also):
            (self.tmp / "m" / m / "down").unlink(missing_ok=True)
            p = self.tmp / "m" / m / "proc/sys/kernel/random/boot_id"
            p.write_text(p.read_text().strip() + "+\n")
        self.put("box", "kernel", max(k.name for k in (self.tmp / "m/box/boot").glob("vmlinuz-*")).removeprefix("vmlinuz-"))
        for a in self.agents.iterdir():
            self.put("box", f"units/claude-agent-{a.name}.service", "active")

    def restarted(self, end="restart"):
        self.updated(end)
        r = self.run("finish", "--wait", 0)
        expect(r.returncode == 0 and (self.tmp / ("restart-machine" if end == "restart" else "power-off")).exists(),
               "the last agent ends it", r)
        self.boot(*(["mac"] if end == "off" else []))


def expect(ok, what, r=None):
    if not ok:
        raise AssertionError(f"{what}{': ' + r.said if r is not None else ''}")


# --------------------------------------------------------------------- the cases

def whole(w):
    """The flow of SKILL.md section 3 from the ask to the last message."""
    r = w.run("check")
    expect(r.returncode == 0 and r.stdout.startswith("READY") and "runner mac-1 on mac: online" in r.stdout,
           "check says ready", r)
    expect(not w.calls("shutdown", "power-off") and w.labels() == ["mac-builds", "ios"] and w.slot() == "active",
           "and changes nothing")
    r = w.start()
    expect(w.labels() == ["update-stack-drained"] and w.slot() == "frozen", "every runner is taken at once", r)
    r = w.run("verify")
    expect(r.returncode == 0 and r.stdout.startswith("OPEN "), "a session that starts meanwhile goes on", r)
    w.run("status")
    w.a_minute_later()
    r = w.run("status")
    expect("next: shutdown.py start --machine restart --first update-stack --requester slack:UEXAMPLE99" in r.stdout,
           "then the fleet is shut down", r)
    w.really_shut()
    r = w.through()
    expect(r.stdout.startswith("UPDATED ") and "mac: updated (brew) and proven" in r.stdout
           and "next: update.py finish --dry-run" in r.stdout, "the job updates everything", r)
    expect(w.labels() == ["mac-builds", "ios"], "the proven mac's runner has its work back")
    expect(w.slot() == "inactive", "and the guest's not yet, because it restarts with its host")
    r = w.run("finish", "--dry-run", "--wait", 0)
    expect(r.returncode == 0 and "Expect us back by " in r.stdout and "open the console of box" in r.stdout
           and "kept back: libexample tool-example" in r.stdout, "the message says when to worry, and what to do", r)
    expect(not (w.tmp / "restart-machine").exists(), "a dry run restarts nothing")
    r = w.run("finish", "--wait", 0)
    expect(r.returncode == 0 and r.stdout.startswith("RESTARTING"), "the last agent restarts the machine", r)
    w.boot()
    r = w.run("verify")
    expect(r.returncode == 0 and r.stdout.startswith("PROVEN ") and "CI takes jobs again" in r.stdout, "and it is proven", r)
    expect(w.slot() == "active" and not w.record.exists() and w.closed()["outcome"] == "proven", "and closed")
    expect(w.run("verify").stdout.startswith("NONE"), "the next agent finds nothing to do")


def labels_saved_once(w):
    """GitHub took the change, and the answer never came: the second try must not save
    what it finds, which is the drained label."""
    w.put("ci", "down")
    w.config(runners=w.conf["runners"][:1])
    w.drop("ci", "down")
    (w.tmp / "gh-down").write_text("^PUT")
    r = w.start()
    expect("status tries again" in r.stdout and w.rec()["runners"][0]["state"] == "taking", "a refused change is said", r)
    w.runner("mac-1", labels=[{"name": "update-stack-drained", "type": "custom"}])
    (w.tmp / "gh-down").unlink()
    w.run("status")
    expect(w.rec()["runners"][0]["state"] == "draining", "status takes it")
    r = w.run("cancel", "--by", PERSON)
    expect(w.labels() == ["mac-builds", "ios"], "the runner has the labels it had before the first change", r)


def drained_label_is_refused(w):
    for change, why in (({"labels": [{"name": "update-stack-drained", "type": "custom"}]}, "whose record is gone"),
                        ({"labels": [{"name": "self-hosted", "type": "read-only"}]}, "no custom label"),
                        ({"status": "offline"}, "it is offline")):
        before = w.runner("mac-1")
        w.runner("mac-1", **change)
        r = w.open()
        expect(r.returncode == 1 and r.stdout.startswith("NOT-READY") and why in r.stdout and not w.record.exists(),
               f"a runner is refused: {why}", r)
        w.runner("mac-1", labels=before["labels"], status=before["status"])
    expect(w.slot() == "active", "and nothing was taken")


def frozen_slot_comes_back(w):
    w.start()
    expect(w.slot() == "frozen", "the slot is frozen")
    r = w.run("cancel", "--by", PERSON)
    expect(r.returncode == 0 and w.slot() == "active", "a slot given back before it was stopped runs again", r)
    expect(w.closed()["outcome"] == f"cancelled by {PERSON}", "and the log says why it ended")


def upgrading(w, seconds=60):
    """Wait for the started job to reach the guest's upgrade: `run` answers as soon as the
    job is in the record, which is before that."""
    until = time.monotonic() + seconds
    while not w.upgrades():
        expect(time.monotonic() < until, "the guest's upgrade begins")
        time.sleep(0.1)


def snapshot_once(w):
    """The job dies in the middle of the guest's upgrade."""
    w.drained()
    w.shut()
    w.put("ci", "slow")
    expect(w.run("run").returncode == 0, "the job starts")
    upgrading(w)
    os.killpg(int((w.tmp / "job.pid").read_text()), signal.SIGKILL)
    r = w.run("status")
    expect(r.returncode == 1 and r.stdout.startswith("DIED ci apt"), "a dead job is told, with its step", r)
    w.drop("ci", "slow")
    r = w.through()
    expect(r.stdout.startswith("UPDATED "), "a second run goes on from there", r)
    expect(w.calls("incus").count("box incus snapshot create ci before-update --reuse") == 1,
           "the snapshot of the good state is not replaced")


def busy_at_the_limit(w):
    """A job outlasts the limit: nothing is stopped, and a person is asked, once."""
    w.run("check")
    w.busy("ci-1-")
    w.start()
    w.a_minute_later(True)
    w.run("status")
    w.past_limit()
    r = w.run("status", "--wait", 60)
    expect(r.returncode == 4 and r.stdout.startswith("ASK ci") and "https://example.com/run/1/job" in r.stdout
           and "with it box" in r.stdout, "the question names the job and what it would leave out", r)
    expect("cancels its whole workflow run, every other job in it too" in r.stdout, "and what a cancel would take with it", r)
    began = time.monotonic()
    r = w.run("status", "--wait", 2)
    expect(time.monotonic() - began > 2 and r.returncode == 4, "a question that was asked is waited on", r)
    expect(w.slot() == "frozen" and w.runner("ci-1-")["busy"], "the job at work is not stopped")
    r = w.run("answer", "--by", OTHER, "--machine", "ci", "--say", "cancel-job")
    expect(r.returncode == 2 and "is not a fleet admin" in r.stderr and not w.rec()["answers"], "only a fleet admin answers", r)
    r = w.run("answer", "--by", PERSON, "--machine", "mac", "--say", "wait")
    expect(r.returncode == 2 and "nobody is being asked about mac" in r.stderr, "and only what was asked", r)
    r = w.run("answer", "--by", PERSON, "--machine", "ci", "--say", "wait")
    expect(r.returncode == 0 and w.run("status").stdout.startswith("DRAINING"), "wait goes on", r)
    w.past_limit()
    r = w.run("answer", "--by", PERSON, "--machine", "ci", "--say", "cancel-job")
    expect(r.returncode == 0 and f"box gh api -X POST repos/{REPOSITORY}/actions/runs/1/cancel" in w.calls("gh"),
           "cancel-job cancels that job's run", r)
    expect([x["by"] for x in w.rec()["answers"]] == [PERSON, PERSON], "who answered is on record")


def idle_twice(w):
    """A look between two jobs is not the end of the work."""
    w.start()
    w.run("status")
    w.run("status")
    expect(w.rec()["runners"][0]["state"] == "draining", "two idle looks in a row drain nothing")
    w.runner("mac-1", busy=True)
    w.a_minute_later()
    w.run("status")
    w.runner("mac-1", busy=False)
    w.run("status")
    expect(w.rec()["runners"][0]["state"] == "draining", "a job in between starts the count again")
    w.a_minute_later()
    w.run("status")
    expect(w.rec()["runners"][0]["state"] == "drained", "then it is drained")


def assigned_meanwhile(w):
    """GitHub lists the slot's runner as idle, and refuses to delete it: a job is coming."""
    w.run("check")
    w.runner("ci-1-", **{"just-assigned": True})
    w.start()
    w.run("status")
    w.a_minute_later()
    r = w.run("status")
    expect(r.returncode == 0 and w.slot() == "frozen", "a runner GitHub will not delete has a job", r)


def works_again_though_drained(w):
    w.drained()
    w.shut()
    w.runner("mac-1", busy=True)
    r = w.through()
    expect(r.returncode == 1 and r.stdout.startswith("FAILED mac") and "has a job again" in r.stdout,
           "a machine whose runner works again is not touched", r)
    expect("mac brew update" not in w.calls("brew") and not w.calls("shutdown"), "and it is neither updated nor restarted")
    expect(w.state("box") == "updated", "the others go on")


def no_work_before_the_proof(w):
    """The developer tools do not answer after the restart (exit 72)."""
    w.updated()
    expect(w.run("finish", "--wait", 0).returncode == 0, "it restarts")
    w.boot()
    w.fails("ci", "tool", 72, "xcrun: error: invalid active developer path")
    r = w.run("verify", "--wait", 1)
    expect(r.returncode == 1 and "NOT-PROVEN ci: incus exec ci -- toolcheck: exit 72" in r.stdout,
           "a proof command that failed is no proof", r)
    expect(w.slot() == "inactive",
           "a runner gets no work before its machine is proven")
    expect(w.record.exists() and "message: The update is not proven. ci: " in r.stdout, "and the person is told", r)
    w.drop("ci", "fail/tool")
    r = w.run("verify", agent="grace")
    expect(r.returncode == 0 and w.slot() == "active", "repaired, any agent proves it", r)


def every_runner_is_back(w):
    """The example's own command, quoting included, with GitHub saying `online` all along."""
    example = json.loads((HERE / "config.example.json").read_text())
    line = next(p for m in example["machines"] for p in m["proof"] if "Runner.Listener" in p)
    w.config(machines={"mac": {"proof": [line.replace("your-ci-user@your-ci-mac", "runner@mac")]}})
    w.put("mac", "listeners", "101")
    w.drained()
    w.shut()
    r = w.through()
    expect(r.stdout.startswith("FAILED mac") and "Runner.Listener" in r.stdout and w.labels() == ["update-stack-drained"],
           "one of two runners back is no proof", r)
    w.put("mac", "listeners", "101\n102")
    r = w.through()
    expect(r.stdout.startswith("UPDATED ") and w.labels() == ["mac-builds", "ios"], "both are", r)


def slow_proof_is_no_proof(w):
    """Like a tool that waits for somebody to click a question on the screen."""
    w.updated()
    expect(w.run("finish", "--wait", 0).returncode == 0, "it restarts")
    w.boot()
    w.put("ci", "tool-hangs", "60")
    r = w.run("verify")
    expect(r.returncode == 1 and "NOT-PROVEN ci: incus exec ci -- toolcheck: no end within" in r.stdout
           and w.slot() == "inactive", "a proof command that never answers is no proof", r)


def github_is_behind(w):
    """The runner is up and GitHub still shows it offline: wait for it."""
    w.restarted("off")
    w.runner("mac-1", status="offline")
    (w.tmp / "gh-down").write_text("^GET")
    argv, env = w.argv("ada", "verify", "--wait", 60)
    p = subprocess.Popen(argv, env=env, cwd=w.tmp, stdout=subprocess.PIPE, text=True)
    try:
        time.sleep(3)
        expect(p.poll() is None, "verify goes on while GitHub does not answer")
        (w.tmp / "gh-down").unlink()
        time.sleep(1)
        expect(p.poll() is None, "verify waits for a runner GitHub still shows offline")
        expect(w.labels() == ["update-stack-drained"], "and gives it no work yet")
        r = w.run("verify", agent="grace")
        expect(r.returncode == 1 and r.stdout.startswith("HELD-BY ada"), "one agent proves, the others go on", r)
        w.runner("mac-1", status="online")
        said = p.communicate(timeout=60)[0]
    finally:
        p.kill()
        p.communicate()
    expect(p.returncode == 0 and said.startswith("PROVEN "), f"then it is proven: {said}")


def broken_packages(w):
    w.updated()
    w.put("box", "audit", "The following packages are only half configured: libexample")
    r = w.run("finish", "--wait", 0)
    expect(r.returncode == 1 and r.stdout.startswith("NOT-READY box: exit 1: dpkg --audit: The following")
           and not (w.tmp / "restart-machine").exists(), "a machine with broken packages is not restarted", r)
    w.put("box", "audit")
    w.kernel("box", "7.1.0-1", initrd="")
    r = w.run("finish", "--wait", 0)
    expect(r.returncode == 1 and "7.1.0-1, is not whole" in r.stdout and not (w.tmp / "restart-machine").exists(),
           "nor one whose newest kernel cannot boot", r)
    w.kernel("box", "7.1.0-1")
    expect(w.run("finish", "--wait", 0).returncode == 0, "repaired, it restarts")
    w.boot()
    w.put("box", "kernel", "7.0.0-9")
    r = w.run("verify")
    expect(r.returncode == 1 and "NOT-PROVEN box: exit 1: runs kernel 7.0.0-9, not the newest, 7.1.0-1" in r.stdout,
           "a machine that came back with the old kernel is not proven", r)


def agent_host_last(w):
    w.updated()
    did = w.calls("apt-get", "brew", "shutdown")
    host = did.index("box apt-get -q update --error-on=any")
    expect(w.upgrades() == ["ci", "box"] and host > did.index("mac shutdown -r now"), f"the agent host is updated after every other machine: {did}")


def one_job(w):
    w.drained()
    w.shut()
    w.put("ci", "slow")
    expect(w.run("run").returncode == 0, "the job starts")
    upgrading(w)
    r = w.run("run", agent="grace")
    expect(r.returncode == 0 and r.stdout.startswith("RUNNING ") and len(w.calls("systemd-run")) == 1,
           "a second agent starts no second job", r)
    expect("shutdown.py status" in r.stdout, "and is told how to find out who is last", r)
    argv, env = w.argv("grace", "run", "--job")
    job = subprocess.Popen(argv, env=env, cwd=w.tmp)
    r = w.run("finish", "--wait", 0)
    expect(r.returncode == 2 and "still at work" in r.stderr, "nothing ends the machine meanwhile", r)
    r = w.run("cancel", "--by", PERSON)
    expect(r.returncode == 2 and "not left half-way" in r.stderr and w.rec()["cancelled_by"] is None,
           "a cancel in the middle of a step is refused", r)
    expect(w.upgrades() == ["ci"],
           f"even a second job does nothing while the first one lives: {w.upgrades()}")
    job.kill()
    job.wait()
    w.drop("ci", "slow")
    expect(w.run("status", "--wait", 120).stdout.startswith("UPDATED "), "and the first one ends")


def password_on_stdin_only(w):
    w.json("secret", None)
    (w.tmp / "secret").write_text(SECRET + "\n")
    w.config(machines={"mac": {"update": ["brew", "macos"], "owner_password_file": str(w.tmp / "secret")}})
    w.put("mac", "offer", OFFER)
    w.updated()
    expect((w.tmp / "stdin").read_text() == SECRET + "\n", "the password reaches softwareupdate on its standard input")
    said = "".join(p.read_text(errors="replace") for p in [w.tmp / "calls", *w.dir.rglob("*")] if p.is_file())
    expect("softwareupdate" in said and SECRET not in said, "the password is in no argument, log or record")
    expect("mac softwareupdate --install macOS Tahoe 27.3.1-26D9001 --restart --user admin --stdinpass"
           in w.calls("softwareupdate"), f"only the installed major is taken: {w.calls('softwareupdate')}")
    argument = [json.loads(ln) for ln in (w.tmp / "calls").read_text().splitlines()]
    expect(["mac", "softwareupdate", "--install", "macOS Tahoe 27.3.1-26D9001"] in [c[:4] for c in argument],
           "the label arrives as one argument")
    expect("mac shutdown -r now" not in w.calls("shutdown"), "a machine the update restarted is not restarted again")


def macos_by_a_person(w):
    w.config(machines={"mac": {"update": ["macos"]}})
    w.put("mac", "offer", OFFER)
    w.drained()
    w.shut()
    r = w.through()
    expect("macOS 27.3.1 waits for a person, on mac: sudo softwareupdate --install 'macOS Tahoe 27.3.1-26D9001' --restart"
           in r.stdout and w.state("mac") == "proven", "without a password a person installs macOS, and the rest goes on", r)


def held_formula(w):
    w.updated()
    did = w.calls("brew")
    expect("mac brew pin node@22" in did, f"a held formula is pinned: {did}")
    expect("mac brew upgrade --formula --no-ask example/tap/wget jq" in did, f"a held formula is not upgraded: {did}")


def brew_failure_is_told(w):
    w.fails("mac", "upgrade", 1, "Error: jq: no bottle")
    r = w.updated()
    expect("mac: not updated and proven; brew not done: brew upgrade --formula --no-ask example/tap/wget jq: exit 1: " in r.stdout
           and "Error: jq: no bottle" in r.stdout and w.state("mac") == "proven", "what brew could not do is told, and the proof decides", r)


def mirror_down(w):
    w.put("box", "mirror", "W: Failed to fetch https://example.com/dists")
    w.drained()
    w.shut()
    r = w.through()
    expect(r.returncode == 1 and r.stdout.startswith("FAILED box") and "Failed to fetch" in r.stdout,
           "package lists that did not load are a failure", r)
    r = w.run("finish", "--wait", 0)
    expect(r.returncode == 2 and not (w.tmp / "restart-machine").exists(), "and the machine is not restarted", r)
    w.put("box", "mirror")
    r = w.through()
    expect(r.stdout.startswith("UPDATED "), "run again goes on once it is repaired", r)
    expect(len(w.calls("shutdown")) == 1, "without a second restart of the others")


def long_step(w):
    """A package step may take far longer than a question."""
    w.put("ci", "takes", "3")
    w.updated()
    expect("Setting up linux-image" in next(w.dir.glob("*/ci.log")).read_text(), "what it printed is in the machine's log")


def anyway_each_time(w):
    """linus hangs, and a person said to go on without him."""
    w.drained()
    r = w.run("start", "--machine", "restart", "--requester", PERSON, "--post-to", ADDRESS, "--first", "update-stack",
              script=SHUTDOWN)
    w.leave("grace")
    w.leave("ada")
    expect(w.run("stop", agent="grace", script=SHUTDOWN).returncode == 0, "grace stops")
    r = w.run("run", "--wait", 0)
    expect(r.returncode == 4 and r.stdout.startswith("NOT-ALL-OUT") and not w.calls("systemd-run"),
           "nothing is updated while an agent has not saved", r)
    path = w.tmp / "claims/fleet-shutdown/open.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "deadline": "2000-01-01T00:00:00Z"}))
    expect(w.run("ask", script=SHUTDOWN).returncode == 0, "ada asks")
    r = w.through("ada", "--wait", 0, "--anyway-by", PERSON)
    expect(r.stdout.startswith("UPDATED "), "the answer lets the update begin", r)
    r = w.run("finish", "--wait", 0)
    expect(r.returncode == 4, "the dry run before it left no answer behind", r)
    r = w.run("finish", "--wait", 0, "--anyway-by", PERSON)
    expect(r.returncode == 0 and (w.tmp / "restart-machine").exists(), "said again, it ends the machine", r)
    w.boot()
    w.put("box", "units/claude-agent-linus.service", "inactive")
    r = w.run("verify")
    expect(r.returncode == 1 and "NOT-PROVEN box: not up: linus" in r.stdout, "the proof counts every agent", r)


def last_agent_changes(w):
    """linus, given up, saves after all while the job runs: he is the last one now."""
    w.drained()
    w.run("start", "--machine", "restart", "--requester", PERSON, "--post-to", ADDRESS, "--first", "update-stack", script=SHUTDOWN)
    w.leave("ada")
    path = w.tmp / "claims/fleet-shutdown/open.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "deadline": "2000-01-01T00:00:00Z"}))
    w.run("ask", script=SHUTDOWN)
    r = w.through("ada", "--wait", 0, "--anyway-by", PERSON)
    expect(r.stdout.startswith("UPDATED "), "ada runs the update", r)
    w.leave("linus")
    r = w.run("finish", "--wait", 0)
    expect(r.returncode == 2 and "not the agent that finished last" in r.stderr, "ada no longer ends the machine", r)
    w.run("stop", script=SHUTDOWN)
    r = w.run("status", agent="linus")
    expect("next: update.py finish --dry-run" in r.stdout, "linus reads where the update is", r)
    r = w.run("finish", "--wait", 0, agent="linus")
    expect(r.returncode == 0 and (w.tmp / "restart-machine").exists(), "and ends it", r)


def one_runner_fails(w):
    """GitHub refuses what concerns the mac's runner, which comes first."""
    (w.tmp / "gh-down").write_text("runners/7")
    r = w.open()
    expect(r.returncode == 0 and "note: the runner mac-1 on mac stays taking" in r.stdout and w.slot() == "frozen",
           "a runner that cannot be taken keeps no other from it", r)
    w.a_minute_later(True)
    r = w.run("status")
    expect(r.returncode == 0 and r.stdout.startswith("DRAINING ") and "\nnote: the runner mac-1 on mac" in r.stdout
           and w.slot() == "inactive", "and the other is drained meanwhile", r)
    w.past_limit()
    r = w.run("status")
    expect(r.returncode == 4 and r.stdout.startswith("ASK mac\nnote: ") and "mac is not drained yet: mac-1" in r.stdout,
           "at the limit a person is asked about it", r)
    r = w.run("answer", "--by", PERSON, "--machine", "mac", "--say", "leave-out")
    expect(r.returncode == 0 and "note: mac: its CI workers did not get their work back" in r.stdout
           and "\nDRAINED " in r.stdout, "left out, it holds up nothing", r)
    w.shut()
    r = w.through()
    expect(r.stdout.startswith("UPDATED ") and "mac brew update" not in w.calls("brew") and not w.calls("shutdown"),
           "the rest is updated without it", r)
    expect(w.run("finish", "--wait", 0).returncode == 0, "and restarted")
    w.boot()
    r = w.run("verify")
    expect(r.returncode == 1 and "NOT-PROVEN mac: its CI workers did not get" in r.stdout and w.record.exists(),
           "nothing is closed over a worker without its work", r)
    (w.tmp / "gh-down").unlink()
    r = w.run("verify")
    expect(r.returncode == 0 and r.stdout.startswith("PROVEN ") and w.labels() == ["mac-builds", "ios"], "then it has it back", r)


def left_out_together(w):
    """The agent host's own runner does not get its work back, and its guest comes after it."""
    s = json.loads((w.tmp / "gh.json").read_text())
    w.github(runners=[*s["runners"], {"id": 8, "name": "box-1", "status": "online", "busy": False,
                                      "labels": [{"name": "box-jobs", "type": "custom"}]}])
    w.config(runners=[*w.conf["runners"], {"repo": REPOSITORY, "name": "box-*", "machine": "box", "drain": "label"}])
    w.run("check")
    w.busy("ci-1-")
    w.busy("mac-1", run=2)
    w.start()
    w.a_minute_later(True)
    w.run("status")
    w.past_limit()
    r = w.run("answer", "--by", PERSON, "--machine", "mac", "--say", "leave-out")
    expect(r.returncode == 0 and w.labels() == ["mac-builds", "ios"], "the mac is left out", r)
    (w.tmp / "gh-down").write_text("runners/8")
    r = w.run("answer", "--by", PERSON, "--machine", "ci", "--say", "leave-out")
    expect(r.returncode == 0 and w.slot() == "active", "one that fails does not cost the other its workers", r)
    expect(w.record.exists() and "next: update.py verify" in r.stdout and "note: box: its CI workers did not get" in r.stdout,
           "the update stays open for the one that failed", r)
    expect({w.state("box"), w.state("ci")} == {"left-out"}, "and both count as left out")
    (w.tmp / "gh-down").unlink()
    r = w.run("verify")
    expect(r.returncode == 0 and w.labels("box-1") == ["box-jobs"] and not w.record.exists(), "and then it is closed", r)


def cancel_goes_on(w):
    """The guest, which is the first machine of the record, is down."""
    w.drained()
    w.put("ci", "down")
    r = w.run("cancel", "--by", PERSON)
    expect(r.returncode == 1 and "NOT-PROVEN ci: its CI workers did not get" in r.stdout and w.labels() == ["mac-builds", "ios"],
           "a machine that is down does not keep the others from their workers", r)
    w.drop("ci", "down")
    r = w.run("verify")
    expect(r.returncode == 0 and r.stdout.startswith("CANCELLED ") and w.slot() == "active", "and it gets them later", r)


def cancel_settles(w):
    """A guest whose upgrade broke keeps its runners drained after a cancel too."""
    w.fails("ci", "upgrade", 100, "E: dpkg was interrupted")
    w.drained()
    w.shut()
    r = w.through()
    expect(r.stdout.startswith("FAILED ci") and w.state("box") == "updated", "the others go on without the guest", r)
    expect([c for c in w.calls("apt-get") if "-f install" in c and "--no-remove" in c], "a repair removes no package")
    w.put("ci", "audit", "half configured: libexample")
    r = w.run("cancel", "--by", OTHER)
    expect(r.returncode == 2 and w.rec()["cancelled_by"] is None, "only a fleet admin cancels", r)
    r = w.run("cancel", "--by", PERSON)
    expect(r.returncode == 1 and "NOT-PROVEN ci: exit 1: dpkg --audit: half configured" in r.stdout and w.slot() == "inactive",
           "a cancel gives no work to a machine left broken", r)
    expect(f"next: shutdown.py cancel --by {PERSON}" in r.stdout, "and says how the agents come back", r)
    expect(w.state("box") == "proven", "a machine that was not restarted is proven as it is")
    expect(w.run("run").returncode == 2, "a cancelled update starts nothing")
    w.put("ci", "audit")
    r = w.run("verify")
    expect(r.returncode == 0 and r.stdout.startswith("CANCELLED ") and w.slot() == "active", "repaired, it is closed", r)


def cancel_without_a_machine(w):
    """It died while it was drained and was taken out of the config: the way out must work."""
    w.drained()
    w.config(machines={"mac": None}, runners=w.conf["runners"][1:])
    r = w.run("cancel", "--by", PERSON)
    expect(r.returncode == 0 and r.stdout.startswith("CANCELLED ") and w.slot() == "active"
           and "its own labels: mac-builds, ios" in r.stdout, "a cancel leaves out a machine the config lost", r)


def open_across_the_boot(w):
    w.restarted()
    r = w.run("status")
    expect(r.returncode == 0 and r.stdout.startswith("PROVING ") and "next: update.py verify" in r.stdout,
           "the record outlives the restart", r)
    r = w.open()
    expect(r.returncode == 1 and r.stdout.startswith("ALREADY-OPEN"), "and no second update begins before the proof", r)
    expect(w.run("run").returncode == 2, "nor does the job run again")


def shutdown_called_off(w):
    """Somebody cancelled the fleet shutdown alone: the update must find its way on."""
    w.updated()
    (w.tmp / "claims/fleet-shutdown/open.json").unlink()
    expect(w.run("finish", "--wait", 0).returncode == 2, "without the shutdown nothing ends the machine")
    r = w.run("status")
    expect(r.returncode == 0 and "next: shutdown.py start --machine restart --first update-stack" in r.stdout,
           "status names the way on", r)
    w.shut()
    expect("next: update.py finish" in w.run("status").stdout, "and then it ends as usual")


def ends_must_agree(w):
    w.drained()
    w.shut("off")
    r = w.run("run", "--wait", 0)
    expect(r.returncode == 2 and "the fleet shutdown ends with off and this update with restart" in r.stderr
           and not w.calls("systemd-run"), "a shutdown that would end otherwise is refused", r)


def run_needs_its_shutdown(w):
    w.start()
    r = w.run("run", "--wait", 0)
    expect(r.returncode == 4 and r.stdout.startswith("NOT-DRAINED"), "nothing is updated while a runner may still work", r)
    w.run("status")
    w.a_minute_later()
    w.run("status")
    r = w.run("run", "--wait", 0)
    expect(r.returncode == 2 and "no fleet shutdown" in r.stderr and not w.calls("systemd-run"),
           "nor while the agents still work", r)


def mac_stays_down(w):
    w.put("mac", "stays-down")
    w.drained()
    w.shut()
    r = w.through()
    expect(r.returncode == 1 and r.stdout.startswith("FAILED mac") and "it does not answer 0 minutes after its restart; its "
           "console: open the console of mac" in r.stdout and w.state("box") == "updated",
           "a machine that does not come back is told, and the others go on", r)
    expect(w.labels() == ["update-stack-drained"], "its runner gets no work")
    expect(w.run("finish", "--wait", 0).returncode == 0, "the agent host may restart without it")
    w.boot()
    r = w.run("verify")
    expect(r.returncode == 1 and "NOT-PROVEN mac: it does not answer" in r.stdout and w.slot() == "active",
           "each machine is proven by itself", r)
    w.drop("mac", "stays-down")
    w.drop("mac", "down")
    r = w.run("verify")
    expect(r.returncode == 0 and w.labels() == ["mac-builds", "ios"], "switched on again, it is proven", r)


def root_by_a_person(w):
    """No administrator's rights: the command is told, and the result is looked at."""
    w.config(machines={"box": {"root": "person"}, "mac": {"root": "person"}})
    w.put("box", "pending", "3 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.")
    r = w.run("check")
    expect(r.returncode == 0 and "box: a person runs what needs root there" in r.stdout, "check says it first", r)
    expect("box: apt: 3 upgraded, 0 newly" in r.stdout, "and what apt would do, in whatever language the machine speaks", r)
    w.drained()
    w.shut()
    r = w.through()
    expect(r.returncode == 5 and r.stdout.startswith("PERSON box, mac") or r.stdout.startswith("PERSON mac, box"),
           "what only a person can do is told", r)
    expect("sudo apt-get update && sudo apt-get --with-new-pkgs upgrade" in r.stdout and "sudo shutdown -r now" in r.stdout
           and w.state("ci") == "updated", "with the commands, and the rest goes on", r)
    expect(not [c for c in w.calls("shutdown", "sudo") if c.startswith("mac")] and w.labels() == ["update-stack-drained"],
           "nothing is tried as root")
    r = w.through()
    expect(r.returncode == 5, "asked again before anybody ran it, the answer is the same", r)
    w.put("box", "pending", "0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.")
    p = w.tmp / "m/mac/proc/sys/kernel/random/boot_id"
    p.write_text("mac-boot-by-hand\n")
    r = w.through()
    expect(r.returncode == 0 and r.stdout.startswith("UPDATED ") and w.labels() == ["mac-builds", "ios"], "then it goes on", r)


def leave_out_takes_the_host(w):
    """A guest left out keeps its host as it is, so no agent has to stop."""
    w.run("check")
    w.busy("ci-1-")
    w.start()
    w.a_minute_later(True)
    w.run("status")
    w.past_limit()
    w.run("status")
    r = w.run("answer", "--by", PERSON, "--machine", "ci", "--say", "leave-out")
    expect(r.returncode == 0 and w.state("box") == "left-out" and w.slot() == "active" and w.runner("ci-1-")["busy"],
           "a guest is left out with its host, and its job goes on", r)
    expect("next: update.py run" in r.stdout, "no fleet shutdown is asked for", r)
    r = w.through()
    expect(r.stdout.startswith("UPDATED ") and "next: update.py verify" in r.stdout 
           and (w.tmp / "m/box/units/claude-agent-grace.service").read_text() == "active",
           "the others are updated while the agents work", r)
    expect(not w.upgrades(), "and nothing else")
    r = w.run("verify")
    expect(r.returncode == 0 and r.stdout.startswith("PROVEN ") and "ci: left out" in r.stdout, "then it is closed", r)


def power_off(w):
    w.updated("off")
    expect(w.calls("shutdown") == ["mac shutdown -h now"] and w.state("mac") == "off" and w.labels() == ["update-stack-drained"],
           "the mac is off, and its runner drained")
    r = w.run("finish", "--dry-run", "--wait", 0)
    expect("Once every machine is switched on again" in r.stdout and "Expect us back" not in r.stdout, "the message fits", r)
    r = w.run("finish", "--wait", 0)
    expect(r.returncode == 0 and (w.tmp / "power-off").exists() and not (w.tmp / "restart-machine").exists(),
           "the agent host is powered off", r)
    w.boot()
    r = w.run("verify")
    expect(r.returncode == 1 and "NOT-PROVEN mac: it does not answer" in r.stdout, "until the mac is on too", r)
    w.drop("mac", "down")
    r = w.run("verify")
    expect(r.returncode == 1 and "NOT-PROVEN mac: it has not restarted" in r.stdout,
           "a machine with its old boot id was not switched off", r)
    w.put("mac", "proc/sys/kernel/random/boot_id", "mac-boot-two\n")
    expect(w.run("verify").returncode == 0, "then all of it is proven")


def not_ready(w):
    for change, undo, why in (
            (lambda: w.put("mac", "down"), lambda: w.drop("mac", "down"), "mac: it does not answer"),
            (lambda: w.put("mac", "no-sudo"), lambda: w.drop("mac", "no-sudo"), "a password is required"),
            (lambda: w.put("ci", f"units/{UNIT}", "inactive"), lambda: w.put("ci", f"units/{UNIT}", "active"),
             f"ci: {UNIT} is not active"),
            (lambda: w.github(admin=False), lambda: w.github(admin=True), "gh's account is no admin there")):
        change()
        r = w.open()
        expect(r.returncode == 1 and r.stdout.startswith("NOT-READY") and why in r.stdout and not w.record.exists()
               and w.labels() == ["mac-builds", "ios"], f"nothing begins: {why}", r)
        undo()
    r = w.open(by=OTHER)
    expect(r.returncode == 2 and "is not a fleet admin" in r.stderr and not w.record.exists(), "only a fleet admin asks", r)


def crash_is_no_answer(w):
    r = w.run("verify")
    expect(r.returncode == 0 and r.stdout.startswith("NONE"), "with no update open, a start goes on", r)
    (w.tmp / "install/.claude/skills/update-stack/config.json").unlink()
    expect(w.run("verify").returncode == 0, "also where the skill was never configured")
    expect(w.run("check").returncode == 3, "which nothing else accepts")
    w.config()
    w.start()
    w.record.write_text('{"id": "x"}')
    r = w.run("verify")
    expect(r.returncode == 3 and not r.stdout and "NO VERDICT" in r.stderr, "a broken record is no verdict", r)
    shutil.rmtree(w.dir)
    w.dir.write_text("")
    r = w.run("status")
    expect(r.returncode == 3 and not r.stdout, "a crash is exit 3, never 1", r)


def bad_config(w):
    for change, why in (({"box": {"reach": "ssh admin@box"}}, "exactly one machine, the agent host"),
                        ({"box": {"os": "macos", "reach": "", "update": ["macos"]}}, "would end its own job"),
                        ({"box": {"os": "linux", "update": ["brew"]}}, "update ['brew'] on linux")):
        w.config(machines=change)
        r = w.run("check")
        expect(r.returncode == 3 and why in r.stderr, f"a config is refused: {why}", r)


def never_comes_back(w):
    w.put("mac", "stays-down")
    w.drained()
    w.shut()
    w.through()
    expect(w.run("finish", "--wait", 0).returncode == 0, "the agent host restarts")
    w.boot()
    expect(w.run("verify").returncode == 1, "the update stays open for a machine that is down")
    w.config(machines={"mac": None}, runners=w.conf["runners"][1:])
    r = w.run("verify")
    expect(r.returncode == 0 and not w.record.exists()
           and "mac: left out" in r.stdout and "its own labels: mac-builds, ios" in r.stdout,
           "taken out of the config, it no longer holds the update open", r)


def job_did_not_start(w):
    w.drained()
    w.shut()
    (w.tmp / "no-manager").touch()
    r = w.run("run")
    expect(r.returncode == 3 and "Failed to connect to user scope bus" in r.stderr, "a job that did not start is told", r)


def without_systemd(w):
    """On a macOS agent host the job is a process of its own session."""
    w.run("check")
    w.busy("ci-1-")
    w.start()
    w.a_minute_later(True)
    w.run("status")
    w.past_limit()
    w.run("answer", "--by", PERSON, "--machine", "ci", "--say", "leave-out")
    r = w.through()
    expect(r.stdout.startswith("UPDATED ") and not w.calls("systemd-run"), "the job runs without systemd", r)


LIMIT = ("QUICK_SECS = 120 ", "QUICK_SECS = 4 ")
THREE = {"agents": ("ada", "grace", "linus")}
MUTANTS = [
    # case, World arguments, the text removed, what replaces it, the marker
    (whole, {}, "        why = self.settle()\n", "        why = None\n", "the job updates everything"),
    (whole, {}, "[line + extra if line.startswith(\"message: \") else line for line in lines]", "lines",
     "when to worry"),
    (labels_saved_once, {}, "        Label.put(r, [DRAINED_LABEL])\n",
     "        r[\"labels\"] = [x[\"name\"] for x in gh(Label.path(r))[\"labels\"] if x[\"type\"] == \"custom\"]\n"
     "        Label.put(r, [DRAINED_LABEL])\n", "the labels it had before the first change"),
    (drained_label_is_refused, {}, "                elif DRAINED_LABEL in labels:\n", "                elif False:\n", "whose record is gone"),
    (frozen_slot_comes_back, {}, "if systemctl is-active --quiet {u}; then", "if false; then", "runs again"),
    (snapshot_once, {}, "        if what in self.s[\"done\"]:\n", "        if False:\n", "the good state is not replaced"),
    (snapshot_once, {}, "        if at_work:\n            return answer(0, f\"UPDATING", "        if True:\n            return answer(0, f\"UPDATING",
     "a dead job is told"),
    (busy_at_the_limit, {}, "            elif not way.idle(r, m):\n", "            elif late(rec):\n                way.stop(r, m)\n            elif not way.idle(r, m):\n",
     "is not stopped"),
    (busy_at_the_limit, {}, "    admin(\"--by\", a.by)\n    d = hostrecord.state_dir(SKILL)\n    with locked(d):\n",
     "    d = hostrecord.state_dir(SKILL)\n    with locked(d):\n", "only a fleet admin answers"),
    (busy_at_the_limit, {}, "if not rec[\"machines\"][m][\"asked_at\"]]", "]", "is waited on"),
    (idle_twice, {}, ">= timedelta(seconds=IDLE_SECS)", ">= timedelta(0)", "two idle looks in a row drain nothing"),
    (idle_twice, {}, "            r[\"idle_since\"] = None\n", "            pass\n", "starts the count again"),
    (assigned_meanwhile, {}, "                if e.status == 422:\n                    return False\n",
     "                if e.status == 422:\n                    continue\n", "will not delete has a job"),
    (works_again_though_drained, {}, "            self.still_idle()\n", "", "works again is not touched"),
    (no_work_before_the_proof, {}, "        why = self.unproven()\n        if why:\n            return why\n",
     "        give_back(self.d, self.rec, self.name, self.m)\n        why = self.unproven()\n        if why:\n            return why\n", "no work before its machine is proven"),
    (every_runner_is_back, {}, "        for line in self.m[\"proof\"]:\n", "        for line in []:\n", "one of two runners back"),
    (no_work_before_the_proof, {}, "            code, said = execute(shlex.split(line), QUICK_SECS, self.log)\n            if code != 0:\n",
     "            code, said = execute(shlex.split(line), QUICK_SECS, self.log)\n            if code == 127:\n",
     "a proof command that failed is no proof"),
    (slow_proof_is_no_proof, {"tweak": LIMIT}, "        code, said = None, f\"no end", "        code, said = 0, f\"no end", "never answers is no proof"),
    (github_is_behind, {}, "            if not left or time.monotonic() >= until:\n", "            if True:\n", "while GitHub does not answer"),
    (github_is_behind, {}, "        if not mine.acquired:\n            return 1", "        if False:\n            return 1",
     "one agent proves, the others go on"),
    (broken_packages, {}, "        why = Machine(d, rec, machines[host]).unbootable()\n", "        why = None\n", "broken packages is not restarted"),
    (broken_packages, {}, "[ \"$(uname -r)\" = \"$v\" ]", "true", "with the old kernel is not proven"),
    (broken_packages, {}, " && [ -s \"${k%/*}/initrd.img-$v\" ]", "", "newest kernel cannot boot"),
    (agent_host_last, {}, "key=lambda x: (x == rec[\"host\"], not rec[\"machines\"][x][\"guest\"])", "key=lambda x: x", "after every other machine"),
    (one_job, {}, "    if held(d):\n        return running()\n    if undrained", "    if undrained", "starts no second job"),
    (one_job, {}, "def job(d):\n    with locked(d):\n", "def job(d):\n    if True:\n", "a second agent starts no second job"),
    (one_job, {}, "    if held(d):\n        raise Refused(\"a step is at work", "    if False:\n        raise Refused(\"a step is at work",
     "a cancel in the middle"),
    (password_on_stdin_only, {}, "        self.tell(f\"{command} --user",
     "        self.tell(f\"true {password}; {command} --user", "in no argument, log or record"),
    (password_on_stdin_only, {}, "        return [*reach, shlex.join(sh)]\n", "        return [*reach, \" \".join(sh[2:]).replace(\"'\", \"\")]\n",
     "arrives as one argument"),
    (password_on_stdin_only, {}, "        if self.boot_id() == self.s[\"boot_before\"]:\n", "        if True:\n", "is not restarted again"),
    (macos_by_a_person, {}, "        if not self.m[\"owner_password_file\"] or", "        if False or", "a person installs macOS"),
    (held_formula, {}, " if n.rsplit(\"/\", 1)[-1] not in hold]", "]", "a held formula is not upgraded"),
    (brew_failure_is_told, {}, "                    self.note(f\"{item} not done: {e}\")", "                    pass", "what brew could not do is told"),
    (mirror_down, {}, " --error-on=any", "", "did not load are a failure"),
    (long_step, {}, "LONG_SECS = 7200 ", "LONG_SECS = 2 ", "every machine is updated"),
    (anyway_each_time, THREE, "                        *([\"--anyway-by\", a.anyway_by] if a.anyway_by else [])],\n", "                        ],\n",
     "the job starts"),
    (anyway_each_time, THREE, "        if code == 4:\n            return code, lines\n", "", "while an agent has not saved"),
    (last_agent_changes, {"agents": ("ada", "linus")}, "LEFT_OUT: \"update.py verify --wait 540\"}.get(", "LEFT_OUT: \"\", UPDATED: \"\"}.get(",
     "linus reads where the update is"),
    (one_runner_fails, {}, "        except FleetError as e:\n            notes.append(", "        except KeyError as e:\n            notes.append(",
     "keeps no other from it"),
    (one_runner_fails, {}, "    return code, [first, *notes, *lines]", "    return code, [first, *lines]", "the other is drained meanwhile"),
    (one_runner_fails, {}, "\n            and rec[\"machines\"][r[\"machine\"]][\"state\"] != LEFT_OUT]", "]", "it holds up nothing"),
    (one_runner_fails, {}, "        if s[\"state\"] == PROVEN:\n            continue\n", "        if s[\"state\"] in (PROVEN, LEFT_OUT):\n            continue\n",
     "nothing is closed over"),
    (left_out_together, {}, "    except FleetError as e:\n        return f\"its CI", "    except KeyError as e:\n        return f\"its CI",
     "does not cost the other its workers"),
    (left_out_together, {}, "                if all(r[\"state\"] == RETURNED for r in rec[\"runners\"]):", "                if True:", "stays open for the one"),
    (cancel_goes_on, {}, "    except FleetError as e:\n        return f\"its CI", "    except KeyError as e:\n        return f\"its CI",
     "does not keep the others"),
    (root_by_a_person, {}, "\"LC_ALL=C apt-get -s", "\"apt-get -s", "what apt would do"),
    (whole, {}, "\"env LC_ALL=C ", "\"env ", "when to worry"),
    (cancel_settles, {}, "            if s[\"state\"] == WAITING:  # nothing", "            if True:  # nothing", "left broken"),
    (cancel_settles, {}, " --no-remove -f install", " -f install", "a repair removes no package"),
    (cancel_without_a_machine, {}, "        if name not in machines:\n", "        if False:\n", "a machine the config lost"),
    (cancel_settles, {}, "        if after_boot and seen == ", "        if seen == ", "not restarted is proven as it is"),
    (cancel_settles, {}, "    admin(\"--by\", a.by)\n    d = hostrecord.state_dir(SKILL)\n    if load(d) is None:\n",
     "    d = hostrecord.state_dir(SKILL)\n    if load(d) is None:\n", "only a fleet admin cancels"),
    (open_across_the_boot, {}, "    return hostrecord.load(d, shape)\n",
     "    rec = hostrecord.load(d, shape)\n    return rec if rec and rec[\"boot\"] == boot() else None\n", "the record outlives the restart"),
    (shutdown_called_off, {}, "if fleet_shutdown()\n             else stop_the_fleet(rec),", "if True\n             else \"\",", "names the way on"),
    (github_is_behind, {}, "        except FleetError as e:\n            return str(e)\n", "        except KeyError as e:\n            return str(e)\n",
     "while GitHub does not answer"),
    (ends_must_agree, {}, "    if shut[\"machine\"] != rec[\"end\"]:\n", "    if False:\n", "that would end otherwise is refused"),
    (run_needs_its_shutdown, {}, "    if undrained(rec) and not settling(rec):\n        return 4", "    if False:\n        return 4",
     "while a runner may still work"),
    (mac_stays_down, {}, "        except FleetError as e:\n            self.s.update(state=FAILED", "        except NeedsPerson as e:\n            self.s.update(state=FAILED",
     "a machine that does not come back is told"),
    (root_by_a_person, {}, "            done = self.s[\"todo\"] and re.search(", "            done = not self.s[\"todo\"] or re.search(", "what only a person can do is told"),
    (leave_out_takes_the_host, {}, "    return together if machine in together else [machine]\n", "    return [machine]\n", "left out with its host"),
    (power_off, {}, "            elif self.rec[\"end\"] == \"off\":\n", "            elif False:\n", "the mac is off"),
    (power_off, {}, "        if after_boot and seen == self.s[\"boot_before\"]:\n", "        if False:\n", "was not switched off"),
    (not_ready, {}, "                bad.append(f\"{name}: {x.gone()}\")\n", "                pass\n", "mac: it does not answer"),
    (not_ready, {}, "    who = admin(\"--requester\", a.requester)\n", "    who = \"Ada Example\"\n", "only a fleet admin asks"),
    (crash_is_no_answer, {}, "    except Exception as e:  # noqa: BLE001", "    except KeyError as e:  # noqa: BLE001", "never 1"),
    (bad_config, {}, "            if \"macos\" in m[\"update\"] and not m[\"reach\"]:\n", "            if False:\n", "would end its own job"),
    (never_comes_back, {}, "            s[\"state\"] = LEFT_OUT\n            lost =", "            lost =",
     "no longer holds the update open"),
    (busy_at_the_limit, {}, "in (\"in_progress\", \"queued\")", "in (\"in_progress\",)", "names the job"),
    (held_formula, {}, "stderr=subprocess.STDOUT if log else err", "stderr=subprocess.STDOUT", "a held formula is not upgraded"),
    (job_did_not_start, {}, "        if why:\n            break\n", "        if why:\n            return 0, [f\"STARTED {rec['id']}\"]\n",
     "did not start is told"),
    (without_systemd, {"backend": "launchd"}, "    if services.backend() == \"launchd\":\n", "    if False:\n", "runs without systemd"),
]


class UpdateTest(unittest.TestCase):
    def world(self, tweak=None, script=SCRIPT, **kw):
        w = World(script=script if script != SCRIPT or not tweak else self.tree(tweak), **kw)
        self.addCleanup(w.end)
        return w

    def tree(self, *changes):
        """A fleet tree whose update.py has these texts replaced, the rest linked."""
        root = Path(os.path.realpath(tempfile.mkdtemp(prefix="update-stack-mutant-")))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        (root / ".claude/skills/update-stack").mkdir(parents=True)
        (root / "lib").symlink_to(REPO / "lib")
        for skill in (REPO / ".claude/skills").iterdir():
            if skill.name != "update-stack":
                (root / ".claude/skills" / skill.name).symlink_to(skill)
        text = SCRIPT.read_text()
        for old, new in changes:
            self.assertEqual(text.count(old), 1, f"NO VERDICT: the text a control removes occurs once: {old!r}")
            text = text.replace(old, new)
        path = root / SCRIPT.relative_to(REPO)
        path.write_text(text)
        return path

    def test_the_example_is_a_config(self):
        w = self.world()
        (w.tmp / "install/.claude/skills/update-stack/config.json").write_text((HERE / "config.example.json").read_text())
        r = w.run("check")
        self.assertTrue(r.returncode == 1 and r.stdout.startswith("NOT-READY"), r.said)

    def test_every_case_has_a_control(self):
        names = {row[0].__name__ for row in MUTANTS}
        here = {n for n, f in globals().items() if callable(f) and getattr(f, "__code__", None)
                and f.__code__.co_varnames[:1] == ("w",) and f.__code__.co_argcount == 1}
        self.assertEqual(here, names)


def add(n, case, kw, old, new, marker):
    def test(self):
        case(self.world(**kw))

    def control(self):
        change = [kw["tweak"]] if "tweak" in kw else []
        try:
            case(self.world(script=self.tree(*change, (old, new)), **kw))
        except AssertionError as e:
            self.assertIn(marker, str(e), f"NO VERDICT: the control of {case.__name__} failed for another reason")
        else:
            self.fail(f"NO VERDICT: {case.__name__} passes without the property it is about")
    setattr(UpdateTest, f"test_{case.__name__}", test)
    setattr(UpdateTest, f"test_control_{n:02}_{case.__name__}", control)


for number, row in enumerate(MUTANTS):
    add(number, *row)


class AtOnce(unittest.TestSuite):
    """Runs several cases at once, in threads: each waits for the processes of a World of
    its own, and one after the other they take minutes."""

    def cases(self):
        for x in self:
            yield from x.cases() if isinstance(x, AtOnce) else [x]

    def run(self, result, debug=False):
        def one(case):
            mine = unittest.TestResult()
            case.run(mine)
            return case, mine.errors + mine.failures
        with ThreadPoolExecutor(4) as pool:
            for case, bad in pool.map(one, list(self.cases())):
                result.startTest(case)
                result.failures += bad
        return result


if __name__ == "__main__":
    unittest.defaultTestLoader.suiteClass = AtOnce
    unittest.main()

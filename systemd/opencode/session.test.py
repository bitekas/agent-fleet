#!/usr/bin/env python3
"""session.test.py - the opencode session supervisor end to end: the real
`agent-daemons.py opencode`, the real pinned opencode, and fakemodel.py.

Run:  python3 systemd/opencode/session.test.py      (Linux only: tests/platforms.json)

What runs. `systemd/agent-daemons.py opencode <agent> --name <Name> --follow
sched` as a subprocess (`python3 -I`), the way the opencode unit's ExecStart
runs it, once per start of each temporary agent home. Each home has:

  - a git checkout `project/` with `.claude/fleet.json` (the install manifest
    the supervisor finds the project by), `.claude/agents/<agent>.md` and a
    `CLAUDE.md`;
  - a linked skill, `<home>/.claude/skills/t9probe`, whose SKILL.md uses
    `${CLAUDE_SKILL_DIR}`;
  - a credential file `secrets/personal/claude-auth.env` with a fake key
    (`sk-FAKE-...`), mode 600, whose variable is also in the supervisor's
    environment, as the unit's EnvironmentFile= puts it there;
  - the opencode unit's Environment= (design 3.1, 3.6): FLEET_OPENCODE_MODEL
    fake/m1, an empty FLEET_OPENCODE_VARIANT, FLEET_OPENCODE_SPEND_LIMITS as the
    scenario sets it, and FLEET_OPENCODE_CONFIG_OVERLAY naming a JSON file that
    holds fakemodel.py's header block (provider, model, small_model) with the
    fake's real port, `"enabled_providers": ["fake"]`, and m1 priced at
    $10,000 per million tokens of every kind, so one request at the fake's
    default 100 prompt and 5 completion tokens costs $1.05.

The agents root and host settings are temporary (FLEET_HOST_CONFIG, as
tests/run-all.sh sets it), and systemctl is a fake (AGENT_DAEMONS_SYSTEMCTL)
that answers `show` from a JSON file: the session unit is loaded and active
with the home's Environment= (so `opencode-facts` reads it), and the sched
unit is active (so the follower's unit check has a quiet answer). Every fake
model's port comes from bind(0), and every key is a fake: no request leaves
loopback.

SOURCES. A check reads the fake model's request log unless it names another
source: `opencode-facts`, the supervisor's output, or the server's API. The log
keeps each message's role and its first 200 characters (fakemodel.py), so a
text longer than that (the `env` output, BOOT, FLEET-COMPACTED) is read whole
from the server's API and proved to have reached the model by the log holding
a message equal to its first 200 characters. Spend is read from
`opencode-facts` and the sessions' `cost` from the API, never by summing the
log: opencode may make requests nobody asked for.

CHECKS (plan T9's numbers):
  1   BOOT reaches the model.
  2   a line appended to state/daemons/sched.log reaches the model as a user
      message within 5 s.
  3   `CALL shell {"command":"env"}`: the shell's environment holds the
      passwd HOME, FLEET_AGENT_HARNESS=opencode, CLAUDE_CONFIG_DIR and
      OPENCODE_SESSION_ID, and no OPENCODE_PASSWORD and no FAKE_API_KEY (names
      and values).
  4   the `skill` tool's result holds the substituted path, not the variable.
  5   a compaction forced once BOOT's turn has ended gives exactly one
      FLEET-COMPACTED.
  6   SIGTERM: the supervisor exits 0, and no process of the home remains.
  7   the restart posts BOOT again; the cut tool call's part (server API) reads
      executed false and status error, with one of the two texts of design §5
      M9 (recorded as a FACT); BOOT quotes neither text and says "cancelled or
      interrupted".
  8   `opencode-facts` answers true.
  9   no request in any fake model's log offers `execute` or `question`.
  10  BOOT and FLEET-COMPACTED name <checkout>/.claude/agents/<agent>.md and
      never say "re-read your charter".
  11  `opencode-facts` model.default, model.agent and model.session are fake/m1
      (the session's opencode variant "default" prints as no variant: design R8).
  12  after BOOT's turn the root session's cost is above 0, and within 10 s
      estimated_cost_dollars equals the sum of every session's cost (±$0.01);
      after the compaction neither falls; after the restart the estimate is at
      least what it was before.
  13  total=3 in a home of its own: lines one at a time until the estimate
      reaches 3; within 10 s spend.held.limits is ["total"], the supervisor
      printed one OPENCODE-SPEND-HOLD total line, and exactly one request's last
      user text starts FLEET-SPEND-LIMIT; then a further line does not reach the
      model in 15 s, and the estimate does not move.
  14  restart that home with total=100: OPENCODE-SPEND-RESUMED: no limit
      reached at start, and the held line and BOOT reach the model within 10 s
      of the OPENCODE-SPEND limits start line.
  15  in the home of 1-11: delete the database and session-id, restart; once
      BOOT's turn has ended (`busy` false), the estimate is at least `before`
      (and equals `before` plus the new database's costs).
  16  FLEET_OPENCODE_VARIANT=high in a home of its own, the fake m1 declaring
      `"variants": {"high": {}}`: the session's and the agent's variants are
      recorded (FACT); the session reads `high`, not `default`; the start logs
      no OPENCODE-MODEL line; and opencode-facts' readings are fake/m1 with
      #high where opencode reports a variant.
  17  the `subagent` tool's `model` parameter (plan T4b, the T15 finding, R10),
      in a home of its own pinned to fake/m1#high, with an OpenAI key in the
      credential file and the openai provider enabled and declaring the
      models.json entry, every OpenAI baseURL the fake's: the shape in which
      the bundled catalog let a child run on any of its OpenAI models.
      (a) a call naming openai/gpt-6.2-sol-healthcare: its tool part reads
      status error, `Model "openai/gpt-6.2-sol-healthcare" is not available`,
      and GET /api/session lists no child of the root. The listing is what
      separates the fixed tree from the unfixed one, which lists a child on
      that model; the fake's log cannot, because a child on an OpenAI model
      posts to /v1/responses, whose body the fake does not read as messages.
      (b) a call naming fake/m1 without its variant: the child runs with none,
      and within 15 s opencode-facts' problem names `subagent <child> fake/m1`.

NEGATIVE CONTROLS (each must FAIL its check):
  3   the same home layout with `"shell": null` added to the overlay: the
      environment check finds the server's variables.
  6a  the overlay's model fake/m2 (m2 added to the fake provider): the
      supervisor exits 2 with OPENCODE-MODEL refused at step 6a's deadline and
      no request reaches the fake model.
  7   the cut-call predicate against the `env` call, which completed: opencode
      2.5.1 sets `executed: false` on a completed call too, so `status` is what
      separates them, and this control proves the predicate needs it.
  13  the same lines with FLEET_OPENCODE_SPEND_LIMITS empty: no FLEET-SPEND-LIMIT
      request, and the further line reaches the model within 5 s.
  17b the same call with no `model` key, made BEFORE (b) in the same home
      (a child of (b) would stay off the pin and be named in every later
      reading): its child runs on fake/m1#high, and in (b)'s own 15 s window
      problem names it never and stays null.
  15  a second home run through the same reset that also deletes bridge.json:
      there the estimate falls below `before` and equals the new database's
      costs.
  sweep  the /proc sweep that proves no process is left must see the live
      server and the cut call's `sleep` before the stop, or its "nothing left"
      means nothing.

Exit codes: 0 every check passed and every control failed its check; 1 a check
failed; 3 NO VERDICT: no check failed but the instrument is unproven (a control
passed its check or never reached its subject, the pinned binary is not
installed, or this tree has no `opencode` mode yet). tests/run-all.sh counts 3
as a failure.

PROCESSES. Every supervisor (and the server it starts in its own process
group) and every fake model stays in this test's process group, so the group
kill tests/runner.py sends on a timeout reaches them all. The `finally` stops
each by its pid: SIGTERM to all of them at once, SIGKILL to what is left after
8 s, inside the runner's 10 s grace. A tool call's processes run in sessions
opencode makes (its PTY helper calls setsid), so no group kill reaches them;
they die with their server (design 3.3, "A cut tool call's processes"). The
last check reads /proc for any process whose environment names this run's
temporary root, kills such a process by its pid, and fails the run when it
found one. The run is bounded by SIGALRM, well inside the runner's timeout.
"""

import json
import os
import pwd
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True     # importing fleetlib must leave nothing in the tree

HERE = Path(os.path.realpath(__file__)).parent
FLEET = HERE.parents[1]
SCRIPT = FLEET / "systemd" / "agent-daemons.py"
FAKEMODEL = HERE / "fakemodel.py"
sys.path.insert(0, str(FLEET / "lib"))

from fleetlib import EnvironmentFault  # noqa: E402
from fleetlib import opencode  # noqa: E402

SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"
MODEL = "fake/m1"
# US dollars per million tokens (the config schema's ProviderConfig.models.*.cost):
# one request at fakemodel.py's default 100 prompt and 5 completion tokens costs $1.05.
PRICE = {"input": 10000, "output": 10000, "cache_read": 10000, "cache_write": 10000}
CENT = 0.01
# The two (type, message) pairs a tool call cut by SIGTERM reads on 2.5.1 (design §5 M9).
CUT_CALLS = {("aborted", "Tool execution interrupted"), ("unknown", "Command cancelled")}
RE_READ = re.compile(r"re-?read your charter|read your charter", re.I)
SKILL = "t9probe"
DEADLINE_S = 780          # inside tests/runner.py's 15-minute timeout

_failures, _no_verdict, FACTS = [], [], {}


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        _failures.append(name)
    return ok


def control(name, reached, check_passes, detail=""):
    """A negative control: `check_passes` is whether the check passed against the
    mutant, which it must not; `reached` is evidence the mutant ran at all."""
    if not reached:
        print(f"[NO VERDICT] CONTROL {name}: the control never reached its subject - {detail}", flush=True)
        _no_verdict.append(name)
    elif check_passes:
        print(f"[NO VERDICT] CONTROL {name}: the check PASSED against a subject that breaks it - {detail}",
              flush=True)
        _no_verdict.append(name)
    else:
        print(f"[PASS] CONTROL {name}: the check fails against the mutant", flush=True)


def fact(key, value):
    FACTS[key] = value
    print(f"[FACT] {key}: {json.dumps(value)}", flush=True)


class Deadline(Exception):
    pass


class Setup(Exception):
    """A step the checks depend on did not happen: the run cannot go on."""


def _deadline(signum, frame):
    raise Deadline(f"signal {signum}: the run exceeded its bound or was told to stop")


def wait_for(fn, timeout, step=0.1):
    end = time.time() + timeout
    while True:
        v = fn()
        if v:
            return v
        if time.time() >= end:
            return None
        time.sleep(step)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ------------------------------------------------------------- reading the model

def users(req):
    return [t.get("text", "") for t in req.get("tail", []) if t.get("role") == "user"]


def last_user(req):
    return (users(req) or [""])[-1]


def delivered(fake, text, role="user", since=0.0):
    """The first request (at or after `since`) holding a `role` message whose text
    is `text` as fakemodel.py records it (its first 200 characters)."""
    head = text[:200]
    return next((r for r in fake.requests() if r.get("t", 0) >= since
                 and any(t.get("role") == role and t.get("text") == head for t in r.get("tail", []))), None)


def carrying(fake, marker, since=0.0):
    """Requests (at or after `since`) with a user message containing `marker`."""
    return [r for r in fake.requests() if r.get("t", 0) >= since and any(marker in t for t in users(r))]


# ------------------------------------------------------------- reading the server

def msg_text(m):
    """A message's or an inbox item's text, as the API stores it: a message's
    `text` (or its text parts), an inbox item's `payload.text`."""
    if isinstance(m.get("text"), str):
        return m["text"]
    payload = m.get("payload")
    if isinstance(payload, dict) and isinstance(payload.get("text"), str):
        return payload["text"]
    return "".join(p.get("text", "") for p in m.get("content") or []
                   if isinstance(p, dict) and isinstance(p.get("text"), str))


def tool_parts(msgs):
    for m in msgs:
        for p in m.get("content") or []:
            if isinstance(p, dict) and p.get("type") == "tool":
                yield p


def part_output(p):
    st = p.get("state") or {}
    return "".join(x.get("text", "") for x in st.get("content") or [] if isinstance(x, dict))


def is_cut(part):
    """Plan T9 #7's predicate: the part opencode keeps for a call the stop cut."""
    return part.get("executed") is False and (part.get("state") or {}).get("status") == "error"


def cut_text(text):
    """(type, message) of a cut call's error as the model reads it, or None."""
    try:
        err = json.loads(text).get("error")
    except (ValueError, AttributeError):
        return None
    return (err.get("type"), err.get("message")) if isinstance(err, dict) else None


# ------------------------------------------------------------- the run

FAKE_SYSTEMCTL = '''#!{python} -I
# session.test.py's systemctl: answers `show` from {state}, records every call.
import json, sys
args = sys.argv[1:]
with open({calls!r}, "a") as f:
    f.write(" ".join(args) + "\\n")
if args[:1] == ["--user"]:
    args = args[1:]
try:
    with open({state!r}) as f:
        units = json.load(f)
except (OSError, ValueError):
    units = {{}}
if args[:1] != ["show"] or len(args) < 2:
    print("session.test.py's fake systemctl answers show only", file=sys.stderr)
    sys.exit(1)
gone = {{"LoadState": "not-found", "ActiveState": "inactive", "SubState": "dead", "Result": "success",
        "NRestarts": "0", "MainPID": "0"}}
u = units.get(args[1], gone)
for i, a in enumerate(args):
    if a == "-p" and i + 1 < len(args):
        print(args[i + 1] + "=" + str(u.get(args[i + 1], "")))
'''


class Run:
    """The temporary root, the host settings, the fake systemctl, and every
    process the test starts."""

    def __init__(self, root):
        self.root = root
        self.children = []
        self.agents = root / "agents"
        self.agents.mkdir()
        (root / "claims").mkdir()
        (root / "overlays").mkdir()
        self.userhome = root / "userhome"     # the supervisor's HOME: not the passwd home, on purpose
        self.userhome.mkdir()
        (root / "tmp").mkdir()
        self.host = root / "host.json"
        self.host.write_text(json.dumps({"schema": 1, "agents_root": str(self.agents),
                                         "fleet_checkout": str(FLEET), "claims_dir": str(root / "claims")}))
        self.units_file = root / "units.json"
        self.units = {}
        self.calls = root / "systemctl-calls.log"
        self.systemctl = root / "bin" / "systemctl"
        self.systemctl.parent.mkdir()
        self.systemctl.write_text(FAKE_SYSTEMCTL.format(python=sys.executable, state=str(self.units_file),
                                                        calls=str(self.calls)))
        os.chmod(self.systemctl, 0o755)
        self.base_env = {"PATH": SYSTEM_PATH, "LANG": "C.UTF-8", "HOME": str(self.userhome),
                         "TMPDIR": str(root / "tmp"), "FLEET_HOST_CONFIG": str(self.host),
                         "AGENT_DAEMONS_SYSTEMCTL": str(self.systemctl), "FLEET_SERVICE_BACKEND": "systemd"}
        # The linked skill's source: `fleet link` puts a link to it in <home>/.claude/skills.
        src = root / "skillsrc" / SKILL
        src.mkdir(parents=True)
        (src / "SKILL.md").write_text(f"---\nname: {SKILL}\ndescription: The session test's probe skill.\n---\n"
                                      "T9-SKILL-BODY: run ${CLAUDE_SKILL_DIR}/helper.sh exactly as written.\n")
        (src / "helper.sh").write_text("#!/bin/sh\necho T9-SKILL-HELPER\n")
        self.skill_src = src

    def set_unit(self, name, props):
        self.units[name] = props
        tmp = self.units_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.units))
        os.replace(tmp, self.units_file)

    def spawn(self, argv, **kw):
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, **kw)
        self.children.append(p)
        return p

    def sweep(self, marker=None):
        """(pid, command) of every process whose environment holds `marker`
        (default: any variable naming a path under this run's root), from /proc."""
        needle = (marker or f"={self.root}/").encode()
        found = []
        for d in os.listdir("/proc"):
            if not d.isdigit() or int(d) == os.getpid():
                continue
            try:
                with open(f"/proc/{d}/environ", "rb") as f:
                    env = f.read()
                with open(f"/proc/{d}/cmdline", "rb") as f:
                    cmd = f.read().replace(b"\0", b" ")[:120].decode(errors="replace")
            except OSError:
                continue
            if needle in env:
                found.append((int(d), cmd))
        return found

    @staticmethod
    def stop(procs, wait=8.0):
        """SIGTERM to each of `procs` by its pid, all at once; SIGKILL to what is
        left after `wait` seconds."""
        live = [p for p in procs if p.poll() is None]
        for p in live:
            p.send_signal(signal.SIGTERM)
        end = time.time() + wait
        for p in live:
            try:
                p.wait(max(0.0, end - time.time()))
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(5)

    def teardown(self):
        self.stop(self.children)
        wait_for(lambda: not self.sweep(), 5, 0.2)
        left = self.sweep()
        for pid, _ in left:      # each is this run's: its environment names this run's root
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        return left


class Fake:
    def __init__(self, run, name):
        self.dir = run.root / f"fake-{name}"
        self.dir.mkdir()
        self.port = free_port()
        self.log = self.dir / "requests.jsonl"
        self.proc = run.spawn([sys.executable, "-I", str(FAKEMODEL), str(self.port), str(self.log)],
                              env={"PATH": SYSTEM_PATH, "TMPDIR": str(self.dir)},
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def up():
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/v1/models", timeout=2):
                    return True
            except OSError:
                return False
        if not wait_for(up, 20, 0.1):
            raise Setup(f"fakemodel.py on port {self.port} did not answer in 20 s")

    def provider(self, models=("m1",)):
        """fakemodel.py's header block, each model priced at PRICE."""
        return {"fake": {"npm": "@ai-sdk/openai-compatible", "name": "Fake", "env": ["FAKE_API_KEY"],
                         "options": {"baseURL": f"http://127.0.0.1:{self.port}/v1"},
                         "models": {m: {"name": f"Fake {m}", "tool_call": True, "cost": dict(PRICE),
                                        "limit": {"context": 20000, "output": 2000}} for m in models}}}

    def requests(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines() if line.strip()]


class Home:
    """One agent home under the run's agents root, its fake model, its unit, and
    the supervisor started on demand."""

    def __init__(self, run, agent, display, limits="", overlay_edit=None, variant="", keys=None):
        self.run, self.agent, self.display, self.limits = run, agent, display, limits
        self.variant = variant
        # fake keys beside FAKE_API_KEY: in the credential file and, as the
        # unit's EnvironmentFile= would put them, in the supervisor's environment
        self.keys = dict(keys or {})
        self.home = run.agents / agent
        self.p = opencode.paths(self.home)
        self.checkout = self.home / "project"
        self.charter = self.checkout / ".claude" / "agents" / f"{agent}.md"
        self.fake = Fake(run, agent)
        self.port = free_port()
        self.key = f"sk-FAKE-session-test-{agent}"
        self.sup = None
        self.out = None
        self.starts = 0
        self.t_start = 0.0
        overlay = {"provider": self.fake.provider(), "model": MODEL, "small_model": MODEL,
                   "enabled_providers": ["fake"]}
        if overlay_edit:
            overlay_edit(overlay, self.fake)
        self.overlay = run.root / "overlays" / f"{agent}.json"
        self.overlay.write_text(json.dumps(overlay, indent=1))
        # the checkout
        (self.checkout / ".claude" / "agents").mkdir(parents=True)
        (self.checkout / ".claude" / "fleet.json").write_text(json.dumps(
            {"schema": 1, "fleet": {"repo": "https://example.com/example/agent-fleet.git", "min_tag": "v1.0.0"},
             "skills": []}, indent=1) + "\n")
        self.charter.write_text(f"---\nname: {agent}\ndescription: The session test's agent {agent}.\n---\n"
                                f"CHARTER {agent}: answer every line.\n")
        (self.checkout / "CLAUDE.md").write_text("T9-CLAUDE-MD project notes.\n")
        genv = {"PATH": SYSTEM_PATH, "HOME": str(run.userhome), "GIT_CONFIG_NOSYSTEM": "1"}
        git = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=Test",
               "-c", "user.email=test@example.com", "-C", str(self.checkout)]
        subprocess.run(["git", "init", "-q", str(self.checkout)], env=genv, check=True)
        subprocess.run(git + ["add", "-A"], env=genv, check=True)
        subprocess.run(git + ["commit", "-qm", "fixture"], env=genv, check=True)
        # the linked skill, the credential file, the daemon log
        (self.home / ".claude" / "skills").mkdir(parents=True)
        os.symlink(run.skill_src, self.home / ".claude" / "skills" / SKILL)
        self.p.credential_file.parent.mkdir(parents=True, mode=0o700)
        fd = os.open(self.p.credential_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(f"# session.test.py: a fake key, never a real one\nFAKE_API_KEY={self.key}\n"
                    + "".join(f"{k}={v}\n" for k, v in self.keys.items()))
        self.sched = self.home / "state" / "daemons" / "sched.log"
        self.sched.parent.mkdir(parents=True)
        self.sched.write_text("")
        self.n_line = 0

    # -- the unit and the supervisor ------------------------------------------

    def unit_env(self):
        return {"CLAUDE_CONFIG_DIR": str(self.home / ".claude"), "FLEET_AGENT_HARNESS": "opencode",
                "FLEET_AGENT_AUTH": "api-key", "FLEET_OPENCODE_PORT": str(self.port),
                "FLEET_OPENCODE_MODEL": MODEL, "FLEET_OPENCODE_VARIANT": self.variant,
                "FLEET_OPENCODE_SPEND_LIMITS": self.limits, "FLEET_OPENCODE_CONFIG_OVERLAY": str(self.overlay),
                "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1"}

    def argv(self):
        return [sys.executable, "-I", str(SCRIPT), "opencode", self.agent, "--name", self.display,
                "--follow", "sched"]

    def register(self, active=True):
        env = self.unit_env()
        self.run.set_unit(f"claude-agent-{self.agent}.service", {
            "LoadState": "loaded", "ActiveState": "active" if active else "inactive",
            "SubState": "running" if active else "dead", "Result": "success", "NRestarts": "0",
            "MainPID": str(self.sup.pid if self.sup and active else 0),
            "Environment": " ".join(shlex.quote(f"{k}={v}") for k, v in env.items()),
            "ExecStart": "{ path=" + sys.executable + " ; argv[]=" + shlex.join(self.argv())
                         + " ; ignore_errors=no ; start_time=[n/a] ; stop_time=[n/a] ; pid=0 ; code=(null) ; "
                         "status=0/0 }",
            "WorkingDirectory": str(self.checkout), "FragmentPath": "/etc/systemd/system/claude-agent-x.service"})
        self.run.set_unit(f"agent-sched@{self.agent}.service", {
            "LoadState": "loaded", "ActiveState": "active", "SubState": "running", "Result": "success",
            "NRestarts": "0", "MainPID": "0"})

    def start(self):
        self.starts += 1
        self.out = self.run.root / f"supervisor-{self.agent}-{self.starts}.log"
        env = {**self.run.base_env, **self.unit_env(), "FAKE_API_KEY": self.key, **self.keys}
        with open(self.out, "wb") as out:
            self.t_start = time.time()
            self.sup = self.run.spawn(self.argv(), cwd=str(self.checkout), env=env, stdout=out,
                                      stderr=subprocess.STDOUT)
        self.register()
        return self.sup

    def output(self):
        return self.out.read_text(errors="replace").splitlines() if self.out and self.out.exists() else []

    def stop(self, wait=40):
        """SIGTERM to the supervisor alone (it stops its server): its exit code."""
        self.sup.send_signal(signal.SIGTERM)
        try:
            rc = self.sup.wait(wait)
        except subprocess.TimeoutExpired:
            Run.stop([self.sup])
            rc = f"no exit in {wait} s"
        self.register(active=False)
        return rc

    def alive(self):
        if self.sup.poll() is not None:
            tail = " | ".join(self.output()[-6:])
            raise Setup(f"{self.agent}: the supervisor exited {self.sup.returncode}: {tail}")

    # -- reading -----------------------------------------------------------------

    def client(self):
        return opencode.Client(f"http://127.0.0.1:{self.port}", opencode.read_password(self.home), timeout=10)

    def sid(self):
        return self.p.session_file.read_text().strip()

    def stamp(self):
        return self.sid().rsplit("_", 1)[1]

    def messages(self, n=200):
        return self.client().messages(self.sid(), n) or []

    def facts(self):
        r = subprocess.run([sys.executable, "-I", str(SCRIPT), "opencode-facts", self.agent], env=self.run.base_env,
                           capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        try:
            return r.returncode, json.loads(r.stdout)
        except ValueError:
            return r.returncode, {"_stdout": r.stdout[-300:], "_stderr": r.stderr[-300:]}

    def costs(self):
        """{session id: cost} of every session the server lists, the root read by id too."""
        c = self.client()
        out = {s["id"]: s.get("cost") or 0 for s in c.sessions() or [] if isinstance(s, dict) and "id" in s}
        out[self.sid()] = c.get_session(self.sid()).get("cost") or 0
        return out

    def quiet(self):
        """The root session runs nothing and holds nothing in its inbox."""
        try:
            c = self.client()
            sid = self.sid()
            return sid not in c.active() and not (c.inbox(sid) or [])
        except (opencode.Unreachable, opencode.ApiError, OSError):
            return False

    def boot_prefix(self):
        return f"You are {self.display}, started by your service on the opencode harness."

    # -- waits ---------------------------------------------------------------------

    def wait_ready(self, timeout=90):
        """Until opencode-facts answers with `problem` null (R2: the location loads
        lazily): the facts object."""
        last = {}

        def ok():
            nonlocal last
            self.alive()
            code, last = self.facts()
            return last if code == 0 and last.get("answers") is True and last.get("problem") is None else None
        got = wait_for(ok, timeout, 0.3)
        if not got:
            raise Setup(f"{self.agent}: opencode-facts did not settle with problem null in {timeout} s: "
                        f"{json.dumps(last)[:600]}")
        return got

    def wait_boot(self, timeout=60):
        """Until BOOT of the current start has reached the model and its turn has
        ended: the request."""
        def boot():
            self.alive()
            return next((r for r in self.fake.requests() if r.get("t", 0) >= self.t_start
                         and any(t.startswith(self.boot_prefix()) for t in users(r))), None)
        req = wait_for(boot, timeout, 0.1)
        if not req:
            raise Setup(f"{self.agent}: BOOT did not reach the model within {timeout} s of start {self.starts}: "
                        + " | ".join(self.output()[-8:]))
        if not wait_for(self.quiet, 60, 0.2):
            raise Setup(f"{self.agent}: BOOT's turn did not end within 60 s")
        return req

    def append(self, text):
        with open(self.sched, "a") as f:
            f.write(text + "\n")
        return time.time()

    def line(self, text, timeout=30):
        """Append `text` to sched.log; wait until it reaches the model and the turn
        has ended. (seconds from the append to the request, the request)."""
        t0 = self.append(text)
        req = wait_for(lambda: (self.alive(), next(iter(carrying(self.fake, text, t0 - 1)), None))[1], timeout, 0.05)
        if not req:
            raise Setup(f"{self.agent}: the line {text[:60]!r} did not reach the model in {timeout} s")
        if not wait_for(self.quiet, 60, 0.2):
            raise Setup(f"{self.agent}: the turn of {text[:40]!r} did not end in 60 s")
        return req["t"] - t0, req

    def counted(self, timeout=10, expect=None):
        """Until opencode-facts' estimate equals `expect(costs)` (default: the sum of
        every session's cost) within a cent: (estimate, costs, seconds waited), or
        (last estimate, costs, None) at the deadline."""
        expect = expect or (lambda cs: sum(cs.values()))
        t0 = time.time()
        last = [None, {}]

        def same():
            _, f = self.facts()
            cs = self.costs()
            last[:] = [f.get("estimated_cost_dollars"), cs]
            return last[0] is not None and abs(last[0] - expect(cs)) <= CENT
        ok = wait_for(same, timeout, 0.3)
        return last[0], last[1], (round(time.time() - t0, 2) if ok else None)

    def tool_part(self, pred, status=None, timeout=30):
        """The newest tool part `pred` accepts (with `status`, when given)."""
        def find():
            for p in tool_parts(self.messages(50)):
                if pred(p) and (status is None or (p.get("state") or {}).get("status") == status):
                    return p
            return None
        return wait_for(find, timeout, 0.2)


# --------------------------------------------------------------------- scenarios

def env_problems(text, h, sid, password):
    """What is wrong with `env` output against plan T9 #3: [] when it is right."""
    env = dict(line.partition("=")[::2] for line in text.splitlines() if "=" in line)
    want = {"HOME": pwd.getpwuid(os.getuid()).pw_dir, "FLEET_AGENT_HARNESS": "opencode",
            "CLAUDE_CONFIG_DIR": str(h.home / ".claude"), "OPENCODE_SESSION_ID": sid}
    bad = [f"{k}={env.get(k)!r}, not {v!r}" for k, v in want.items() if env.get(k) != v]
    bad += [f"{k} is set" for k in ("OPENCODE_PASSWORD", "FAKE_API_KEY") if k in env]
    bad += [f"the value of {what} is in it" for what, v in (("the key", h.key), ("the password", password))
            if v and v in text]
    return bad


def env_call(h):
    """Plan T9 #3's call through sched.log: (output from the API, the part)."""
    h.line('T9-ENV CALL shell {"command":"env"}')
    part = h.tool_part(lambda p: (p.get("state") or {}).get("input", {}).get("command") == "env", "completed")
    if not part:
        raise Setup(f"{h.agent}: the env call has no completed tool part")
    return part_output(part), part


def main_scenario(run, homes):
    h = Home(run, "t9main", "T9 Main")
    homes.append(h)
    h.start()
    boot_req = h.wait_boot()
    facts = h.wait_ready()
    sid, stamp = h.sid(), h.stamp()
    c = h.client()
    msgs = h.messages()

    # 1, 10, 7 (BOOT's words): BOOT read whole from the API, proved delivered by the log
    boots = [m for m in msgs if str(m.get("id", "")).startswith(f"msg_fleet_{stamp}_boot_")]
    boot = msg_text(boots[0]) if boots else ""
    fact("BOOT, as posted (API)", boot)
    check("#1 BOOT reaches the model", boot_req is not None and bool(boot)
          and delivered(h.fake, boot, since=h.t_start) is not None, boot[:120])
    check("#10 BOOT names the charter's source path <checkout>/.claude/agents/<agent>.md",
          f"its source file is {h.charter}," in boot, boot[:300])
    check("#10 BOOT carries no instruction to re-read the charter", bool(boot) and not RE_READ.search(boot))
    check("#7 BOOT says 'cancelled or interrupted' and quotes neither cut-call text",
          "cancelled or interrupted" in boot and not any(m in boot for _, m in CUT_CALLS))
    check("BOOT names the --follow jobs as the command line gives them", "lines (sched) reach you" in boot)
    # 9's positive half: the log records the tools offered
    fact("tools offered with BOOT", sorted(boot_req.get("tools") or []))

    # 8, 11
    check("#8 opencode-facts reports answers true", facts.get("answers") is True, facts)
    check("#11 opencode-facts model.default, model.agent and model.session are fake/m1",
          {k: facts.get("model", {}).get(k) for k in ("default", "agent", "session")}
          == dict.fromkeys(("default", "agent", "session"), MODEL), facts.get("model"))

    # 12: the figure, and the ledger catching up with it
    root_cost = c.get_session(sid).get("cost") or 0
    fact("#12 the root session's cost after BOOT's turn", root_cost)
    if not check("#12 after BOOT's turn the root session's cost is above 0", root_cost > 0, root_cost):
        print("[STOP] cost stays 0 with the overlay's prices: the ledger counts nothing on this binary "
              "(plan T9 #12): report to the architect", flush=True)
    est, costs, waited = h.counted(10)
    fact("#12 estimate vs every session's cost after BOOT", {"estimate": est, "costs": costs, "seconds": waited})
    check("#12 within 10 s estimated_cost_dollars equals the sum of every session's cost (±$0.01)",
          waited is not None, f"estimate {est}, costs {costs}")

    # 2
    latency, _ = h.line("T9-SCHED-LINE-1 a line the scheduler wrote")
    fact("#2 seconds from the append to the model", round(latency, 2))
    check("#2 a line appended to sched.log reaches the model as a user message within 5 s", latency <= 5, latency)

    # 3
    out, _ = env_call(h)
    password = opencode.read_password(h.home)
    fact("#3 env names the shell sees", sorted(line.split("=", 1)[0] for line in out.splitlines() if "=" in line))
    problems = env_problems(out, h, sid, password)
    check("#3 the shell's env holds the passwd HOME, FLEET_AGENT_HARNESS=opencode, CLAUDE_CONFIG_DIR and "
          "OPENCODE_SESSION_ID, and no OPENCODE_PASSWORD or FAKE_API_KEY", not problems, problems)
    check("#3 that env output is what reached the model (the log's first 200 characters of the tool message)",
          delivered(h.fake, out, role="tool") is not None)
    check("#3 no request to the model carries the password or the key",
          not any(password in json.dumps(r) or h.key in json.dumps(r) for r in h.fake.requests()))

    # 4
    h.line(f'T9-SKILL CALL skill {{"id": "{SKILL}"}}')      # 2.5.1's skill tool takes `id`
    part = h.tool_part(lambda p: p.get("name") == "skill", "completed")
    sk = part_output(part) if part else ""
    fact("#4 the skill tool's result (API)", sk[:400])
    linked = f"{h.home}/.claude/skills/{SKILL}"
    check("#4 the source SKILL.md uses ${CLAUDE_SKILL_DIR} (the fixture is what the check needs)",
          "${CLAUDE_SKILL_DIR}" in (run.skill_src / "SKILL.md").read_text())
    check("#4 the skill tool's result shows the substituted path, and not the variable",
          "T9-SKILL-BODY" in sk and f"{linked}/helper.sh" in sk and "${CLAUDE_SKILL_DIR}" not in sk, sk[:300])
    check("#4 that result reached the model", bool(sk) and delivered(h.fake, sk, role="tool") is not None)

    # 5, 10, 12: a compaction forced once BOOT's turn (and every turn since) has ended
    est_before_compaction, _, _ = h.counted(10)
    root_before_compaction = c.get_session(sid).get("cost") or 0
    try:
        seen_key = "seen_compactions" in json.loads(h.p.bridge_state.read_text())
    except (OSError, ValueError):
        seen_key = None
    fact("#5 bridge.json carries seen_compactions when the compaction is forced", seen_key)
    cid = f"msg_fleet_{stamp}_compact_{int(time.time())}"
    t_compact = time.time()
    c.compact(sid, cid, delivery="queue")
    rec = wait_for(lambda: next((m for m in h.messages(50) if m.get("id") == cid
                                 and m.get("status") in ("completed", "failed")), None), 60, 0.3)
    fact("#5 the compaction record", {k: (rec or {}).get(k) for k in ("id", "type", "status", "reason")})
    notice_id = f"msg_fleet_{stamp}_compaction_{cid.removeprefix('msg_')}"
    first = wait_for(lambda: [r for r in h.fake.requests() if r.get("t", 0) >= t_compact
                              and last_user(r).startswith("FLEET-COMPACTED")], 20, 0.2)
    wait_for(h.quiet, 60, 0.2)
    # Two more of the bridge's 5 s passes: a second notice would come in one of them.
    more = wait_for(lambda: len([r for r in h.fake.requests() if last_user(r).startswith("FLEET-COMPACTED")]) > 1,
                    11, 0.5)
    notices_api = [m for m in h.messages(50) if msg_text(m).startswith("FLEET-COMPACTED")]
    n_req = len([r for r in h.fake.requests() if last_user(r).startswith("FLEET-COMPACTED")])
    check("#5 the forced compaction completed (the record the notice is about)",
          (rec or {}).get("status") == "completed", rec)
    check("#5 a forced compaction gives exactly one FLEET-COMPACTED (one post, one request)",
          bool(first) and not more and n_req == 1 and len(notices_api) == 1
          and notices_api[0].get("id") == notice_id,
          {"requests": n_req, "posts": [m.get("id") for m in notices_api], "want id": notice_id})
    compacted = msg_text(notices_api[0]) if notices_api else ""
    fact("FLEET-COMPACTED, as posted (API)", compacted)
    check("#10 FLEET-COMPACTED names the charter's source path", f"(its source file is {h.charter})" in compacted,
          compacted[:300])
    check("#10 FLEET-COMPACTED carries no instruction to re-read the charter",
          bool(compacted) and not RE_READ.search(compacted))
    check("#5 that FLEET-COMPACTED reached the model", bool(compacted)
          and delivered(h.fake, compacted, since=t_compact) is not None)
    est_after_compaction, _, waited = h.counted(10)
    root_after_compaction = c.get_session(sid).get("cost") or 0
    fact("#12 around the compaction", {"root": [root_before_compaction, root_after_compaction],
                                       "estimate": [est_before_compaction, est_after_compaction]})
    check("#12 after the compaction neither the root's cost nor the estimate falls",
          root_after_compaction >= root_before_compaction and waited is not None
          and est_after_compaction >= est_before_compaction)

    # 6, 7: a tool call cut by the stop, then the restart
    t_cut = h.append('T9-CUT CALL shell {"command": "sleep 60; echo T9-CUT-DONE", "description": "cut"}')
    running = h.tool_part(lambda p: "T9-CUT-DONE" in json.dumps((p.get("state") or {}).get("input")), "running")
    marker = f"={h.home}/"
    live = wait_for(lambda: [cmd for _, cmd in run.sweep(marker) if cmd.startswith("sleep 60")], 10, 0.1)
    procs = run.sweep(marker)
    fact("#6 processes of the home mid-call", [cmd[:60] for _, cmd in procs])
    _, f_before = h.facts()
    est_before_restart = f_before.get("estimated_cost_dollars")
    if not running:
        raise Setup(f"the cut call never ran (appended at {t_cut:.0f})")
    rc = h.stop()
    t_stop = time.time()
    check("#6 on SIGTERM the supervisor exits 0", rc == 0, rc)
    gone = wait_for(lambda: not run.sweep(marker), 10, 0.1)
    fact("#6 seconds from the supervisor's exit until no process of the home is left", round(time.time() - t_stop, 2))
    control("sweep: it sees the home's server and the cut call's sleep while they live", bool(procs),
            not live or not any("opencode" in cmd for _, cmd in procs), procs)
    check("#6 no opencode process (server, or the cut call's) remains", bool(gone), run.sweep(marker))
    try:
        c.info()
        listening = True
    except opencode.Unreachable:
        listening = False
    check("#6 nothing listens on the agent's port after the stop", not listening)

    h.start()
    boot2_req = h.wait_boot()
    h.wait_ready()
    msgs = h.messages()
    boots = [m for m in msgs if str(m.get("id", "")).startswith(f"msg_fleet_{stamp}_boot_")]
    check("#7 the restart posts BOOT again (a second BOOT id in the same session, and its request)",
          len({m.get("id") for m in boots}) == 2 and boot2_req is not None and h.sid() == sid,
          [m.get("id") for m in boots])
    cut = next((p for p in tool_parts(msgs) if "T9-CUT-DONE" in json.dumps((p.get("state") or {}).get("input"))),
               {})
    fact("#7 the cut call's tool part (API)", {"executed": cut.get("executed"), "state": {
        k: v for k, v in (cut.get("state") or {}).items() if k not in ("input",)}})
    model_side = [t.get("text", "") for t in boot2_req.get("tail", []) if t.get("role") == "tool"]
    form = cut_text(model_side[-1]) if model_side else None
    api_form = cut_text(json.dumps({"error": (cut.get("state") or {}).get("error")}))
    fact("#7 the cut call's text: the model's request, the API", [form, api_form])
    check("#7 the cut call's part reads executed false and status error (API)", is_cut(cut), cut.get("state"))
    check("#7 the cut call reaches the model as one of design §5 M9's two errors, in BOOT's request",
          form in CUT_CALLS, model_side)
    env_part = h.tool_part(lambda p: (p.get("state") or {}).get("input", {}).get("command") == "env", "completed")
    control("#7: the cut-call predicate against the env call, which completed", bool(env_part),
            is_cut(env_part or {}), (env_part or {}).get("executed"))
    est_after_restart, _, waited = h.counted(10)
    check("#12 after the restart the estimate is at least its value before it",
          waited is not None and est_before_restart is not None and est_after_restart >= est_before_restart,
          [est_before_restart, est_after_restart])
    return h


def ledger_reset(h, delete_bridge):
    """Plan T9 #15's steps: (before, after, after's new-database costs, new sid, old sid)."""
    before, _, _ = h.counted(10)
    for _ in range(6):
        if before is not None and before >= 3.0:
            break
        h.n_line += 1
        h.line(f"T9-LEDGER-LINE-{h.n_line}")
        before, _, _ = h.counted(10)
    else:
        raise Setup(f"{h.agent}: six lines did not take the estimate to $3.00 before the reset ({before})")
    old_sid = h.sid()
    rc = h.stop()
    if rc != 0:
        raise Setup(f"{h.agent}: the supervisor exited {rc} on SIGTERM before the reset")
    shutil.rmtree(h.p.xdg_data / "opencode")
    h.p.session_file.unlink()
    if delete_bridge:
        h.p.bridge_state.unlink()
    h.start()
    h.wait_boot()
    busy = wait_for(lambda: (lambda f: f if f.get("busy") is False else None)(h.facts()[1]), 30, 0.3)
    if not busy:
        raise Setup(f"{h.agent}: opencode-facts never showed busy false after the reset")
    after = busy.get("estimated_cost_dollars")
    if delete_bridge:
        settled, costs, waited = h.counted(10)
    else:
        settled, costs, waited = h.counted(10, expect=lambda cs: before + sum(cs.values()))
    return before, after, settled, costs, waited, h.sid(), old_sid


def spend_scenario(run, homes, limits, tag):
    """Plan T9 #13's lines in a home of its own: one at a time, each after the last
    turn ended, until opencode-facts' estimate reaches $3. (the home, that
    estimate, the time it was first seen)."""
    h = Home(run, f"t9{tag}", f"T9 {tag.capitalize()}", limits=limits)
    homes.append(h)
    h.start()
    h.wait_boot()
    h.wait_ready()

    def counted_or_three():
        e = h.facts()[1].get("estimated_cost_dollars")
        if e is not None and e >= 3.0:
            return "three", e
        if e is not None and abs(e - sum(h.costs().values())) <= CENT:
            return "counted", e
        return None
    while True:
        got = wait_for(counted_or_three, 10, 0.3)
        if not got:
            raise Setup(f"{h.agent}: the ledger did not count the last turn within 10 s")
        if got[0] == "three":
            return h, got[1], time.time()
        h.n_line += 1
        if h.n_line > 6:
            raise Setup(f"{h.agent}: six lines did not take the estimate to 3 ({got[1]})")
        h.line(f"T9-SPEND-LINE-{h.n_line}")


def spend_hold(run, homes):
    h, est, t3 = spend_scenario(run, homes, "total=3", "spend")
    fact("#13 the estimate when it reached 3", est)

    def held():
        f = h.facts()[1]
        req = [r for r in h.fake.requests() if last_user(r).startswith("FLEET-SPEND-LIMIT")]
        return f if (f.get("spend") or {}).get("held") and req else None
    f = wait_for(held, 10, 0.3)
    hold_lines = [ln for ln in h.output() if "OPENCODE-SPEND-HOLD total" in ln]
    fact("#13 the supervisor's spend lines", [ln for ln in h.output() if "OPENCODE-SPEND" in ln])
    check("#13 within 10 s spend.held.limits is [\"total\"]",
          bool(f) and f["spend"]["held"].get("limits") == ["total"], (f or {}).get("spend"))
    check("#13 the supervisor's output holds one OPENCODE-SPEND-HOLD total line", len(hold_lines) == 1, hold_lines)
    if not wait_for(h.quiet, 60, 0.2):
        raise Setup("the announcing turn did not end")
    est_held, _, _ = h.counted(10)
    t_line = h.append("T9-HELD-LINE a line that must wait")
    samples = []

    def moved():
        samples.append(h.facts()[1].get("estimated_cost_dollars"))
        return bool(carrying(h.fake, "T9-HELD-LINE", t_line - 1)) or samples[-1] != est_held
    leaked = wait_for(moved, 15, 0.5)
    inbox = [msg_text(x) for x in h.client().inbox(h.sid()) or []]
    n_limit = len([r for r in h.fake.requests() if last_user(r).startswith("FLEET-SPEND-LIMIT")])
    check("#13 exactly one request's last user text starts FLEET-SPEND-LIMIT (counted after the 15 s)",
          n_limit == 1, n_limit)
    check("#13 the further line was posted (it waits in the inbox), so its absence below is the hold's",
          any("T9-HELD-LINE" in t for t in inbox), inbox)
    check("#13 the further line does not reach the model within 15 s, and the estimate does not move",
          not leaked and len(samples) >= 5 and set(samples) == {est_held}, {"estimate": est_held, "samples": samples})
    fact("#13 estimate samples over the 15 s", samples)

    # 14
    rc = h.stop()
    check("#14 the held supervisor exits 0 on SIGTERM", rc == 0, rc)
    h.limits = "total=100"
    h.start()
    line = wait_for(lambda: (h.alive(), next((ln for ln in h.output() if ln.startswith("OPENCODE-SPEND limits")),
                                             None))[1], 60, 0.05)
    t_line = time.time()
    if not line:
        raise Setup("the restart printed no OPENCODE-SPEND limits line")
    fact("#14 the start line", line)

    def both():
        held_req = carrying(h.fake, "T9-HELD-LINE", h.t_start)
        boot_req = [r for r in h.fake.requests() if r.get("t", 0) >= h.t_start
                    and any(t.startswith(h.boot_prefix()) for t in users(r))]
        return (held_req, boot_req) if held_req and boot_req else None
    got = wait_for(both, 30, 0.05)
    latest = max(got[0][0]["t"], got[1][0]["t"]) - t_line if got else None
    fact("#14 seconds from the start line to the held line and BOOT at the model",
         round(latest, 2) if latest is not None else None)
    check("#14 OPENCODE-SPEND-RESUMED: no limit reached at start is logged",
          "OPENCODE-SPEND-RESUMED: no limit reached at start" in h.output(), h.output()[-10:])
    check("#14 the held line and BOOT reach the model within 10 s of the OPENCODE-SPEND limits line",
          latest is not None and latest <= 10, latest)
    wait_for(h.quiet, 60, 0.2)
    f = h.wait_ready()
    check("#14 after the restart nothing is held and the limit is total 100",
          f["spend"]["held"] is None and f["spend"]["limit_dollars"].get("total") == 100, f.get("spend"))
    return h


def control_home(run, homes):
    """Plan T9 #13's negative control, then #15's, in one home with no limit."""
    h, est, t3 = spend_scenario(run, homes, "", "ctl")
    limit_req = wait_for(lambda: [r for r in h.fake.requests() if last_user(r).startswith("FLEET-SPEND-LIMIT")],
                         10, 0.3)
    wait_for(h.quiet, 60, 0.2)
    t_line = h.append("T9-CTL-FURTHER a line that must reach the model")
    # the check's own 15 s window: a control with a shorter one cannot see a slow
    # bridge deliver, and would leave the check unvouched for a reason not the hold
    req = wait_for(lambda: carrying(h.fake, "T9-CTL-FURTHER", t_line - 1), 15, 0.05)
    fact("#13 control: seconds from the further line's append to the model",
         round(req[0]["t"] - t_line, 2) if req else None)
    control("#13: the same lines with FLEET_OPENCODE_SPEND_LIMITS empty", est is not None and est >= 3,
            bool(limit_req) or not req, f"FLEET-SPEND-LIMIT requests {len(limit_req or [])}, further line "
                                        f"{'reached' if req else 'did not reach'} the model in 15 s")
    if not wait_for(h.quiet, 60, 0.2):
        raise Setup("the control's further line's turn did not end")
    before, after, settled, costs, waited, sid, old = ledger_reset(h, delete_bridge=True)
    fact("#15 control (bridge.json deleted too)", {"before": before, "after at busy false": after,
                                                   "settled": settled, "new costs": costs})
    control("#15: the same reset that also deletes bridge.json", sid != old and sum(costs.values()) > 0,
            settled is not None and settled >= before, f"before {before}, after {settled}")
    check("#15 control: there the estimate equals the new database's session costs (±$0.01)",
          waited is not None, f"estimate {settled}, costs {costs}")
    rc = h.stop()
    check("#15 control: the supervisor exits 0", rc == 0, rc)


def shell_null_control(run, homes):
    h = Home(run, "t9nosh", "T9 Nosh", overlay_edit=lambda o, fake: o.update({"shell": None}))
    homes.append(h)
    h.start()
    h.wait_boot()
    h.wait_ready()
    out, _ = env_call(h)
    problems = env_problems(out, h, h.sid(), opencode.read_password(h.home))
    fact("#3 control: what the check finds with shell null", problems)
    control('#3: the same scenario with "shell": null in the overlay',
            "OPENCODE_SESSION_ID=" in out, not problems, "the env call ran; its check must fail")
    rc = h.stop()
    check("#3 control: the supervisor exits 0", rc == 0, rc)


def pinned_variant(run, homes):
    """Plan T9 #16: FLEET_OPENCODE_VARIANT=high, the fake m1 declaring that variant."""
    def edit(o, fake):
        o["provider"]["fake"]["models"]["m1"]["variants"] = {"high": {}}
    h = Home(run, "t9var", "T9 Var", overlay_edit=edit, variant="high")
    homes.append(h)
    h.start()
    h.wait_boot()
    facts = h.wait_ready()
    c = h.client()
    session = c.get_session(h.sid()).get("model") or {}
    agent = c.agent_info(h.agent, directory=str(h.checkout)).get("model") or {}
    default = c.default_model(directory=str(h.checkout)) or {}
    raw = {"default": default.get("variant"), "agent": agent.get("variant"), "session": session.get("variant")}
    fact("#16 the variants opencode reports with high pinned (API)", raw)
    fact("#16 opencode-facts model", facts.get("model"))
    model_lines = [ln for ln in h.output() if "OPENCODE-MODEL" in ln]
    check("#16 the pin is fake/m1#high (the case this assertion is named for)",
          facts.get("model", {}).get("pinned") == f"{MODEL}#high", facts.get("model"))
    if not check("#16 with high pinned the session reads its variant back as high, not default",
                 raw["session"] == "high", raw):
        print("[STOP] the session reads its variant other than high with high pinned: step 7 would refuse "
              "every start that pins a variant (plan T9 #16): report both readings to the architect", flush=True)
    check("#16 the start logs no OPENCODE-MODEL line", not model_lines, model_lines)
    want = {k: MODEL + (f"#{v}" if v not in (None, "", "default") else "") for k, v in raw.items()}
    check("#16 opencode-facts' readings are fake/m1, with #high where opencode reports a variant",
          {k: facts.get("model", {}).get(k) for k in want} == want and raw["agent"] == "high",
          {"facts": facts.get("model"), "want": want})
    rc = h.stop()
    check("#16 the supervisor exits 0", rc == 0, rc)


SUBAGENT_OFF = "openai/gpt-6.2-sol-healthcare"   # in opencode's bundled catalog, in no config here


def subagent_call(prompt, model=None):
    args = {"agent": "general", "description": "t17", "prompt": prompt}
    if model is not None:
        args["model"] = model
    return "CALL subagent " + json.dumps(args, separators=(",", ":"))


def off_pin_items(problem):
    """The `<reading> <model>` items of opencode-facts' model problem, each whole."""
    head = "model readings differ from the pin "
    for part in (problem or "").split("; "):
        if part.startswith(head) and ": " in part:
            return part.split(": ", 1)[1].split(", ")
    return []


def subagent_model(run, homes):
    """#17, the T15 finding in production's shape (design 3.4, 3.9, R10): the
    `subagent` tool's `model` parameter must not run a child off the pin. The
    home pins fake/m1#high and carries an OpenAI key, with the openai provider
    enabled and declaring the models.json entry, so on the bundled catalog any
    of its 73 OpenAI models would resolve (T15). Every OpenAI baseURL, the
    provider's and the entry's, is the fake model's: nothing leaves loopback."""
    entry = json.loads((HERE / "models.json").read_text(encoding="utf-8"))["openai/gpt-6.3-astra"]

    def edit(o, fake):
        url = f"http://127.0.0.1:{fake.port}/v1"
        o["provider"]["fake"]["models"]["m1"]["variants"] = {"high": {}}
        o["enabled_providers"] = ["fake", "openai"]
        o["providers"] = {"openai": {"env": ["OPENAI_API_KEY"], "settings": {"baseURL": url},
                                     "models": {"gpt-6.3-astra": dict(entry, settings=dict(entry["settings"],
                                                                                          baseURL=url))}}}
    h = Home(run, "t9sub", "T9 Sub", overlay_edit=edit, variant="high",
             keys={"OPENAI_API_KEY": "sk-FAKE-session-test-t9sub-openai"})
    homes.append(h)
    h.start()
    h.wait_boot()
    h.wait_ready()
    c, sid = h.client(), h.sid()

    def children():
        return {s["id"]: s for s in c.sessions() or [] if isinstance(s, dict) and s.get("parentID") == sid}

    def call(prompt, model=None):
        """Post the call through sched.log and wait for its subagent part to
        settle: (the part, the children that appeared)."""
        before = set(children())
        h.line(f"T17 {subagent_call(prompt, model)}")
        part = h.tool_part(lambda p: p.get("name") == "subagent"
                           and ((p.get("state") or {}).get("input") or {}).get("prompt") == prompt
                           and (p.get("state") or {}).get("status") in ("completed", "error"))
        wait_for(h.quiet, 60, 0.2)
        return part, {k: v for k, v in children().items() if k not in before}

    def problem_names(child, timeout):
        """opencode-facts' problem lists `subagent <child> fake/m1` within `timeout` s: (it does, last facts)."""
        last = {}

        def named():
            nonlocal last
            _, last = h.facts()
            return f"subagent {child} {MODEL}" in off_pin_items(last.get("problem"))
        return bool(wait_for(named, timeout, 0.5)), last

    # (a) a model the config does not declare: refused before any child exists
    part, new = call("CHILD17a", SUBAGENT_OFF)
    st = (part or {}).get("state") or {}
    err = st.get("error") if isinstance(st.get("error"), dict) else {}
    fact("#17a the subagent part's status and error (API)", {"status": st.get("status"), "error": err})
    fact("#17a children of the root after the call (id: model)", {k: v.get("model") for k, v in new.items()})
    # A child on an OpenAI model posts a /v1/responses body (no `messages`):
    # counted here, it shows where such a request went - to the fake, on loopback.
    fact("#17a requests the fake model received with no `messages`",
         sum(1 for r in h.fake.requests() if r.get("n_msgs") == 0))
    check('#17a a subagent call naming openai/gpt-6.2-sol-healthcare fails "Model ... is not available"',
          st.get("status") == "error" and f'Model "{SUBAGENT_OFF}" is not available' in str(err.get("message")),
          {"status": st.get("status"), "error": err})
    check("#17a ...and GET /api/session lists no child of the root (the listing separates RED from GREEN)",
          part is not None and not new, {k: v.get("model") for k, v in new.items()})

    # control for (b), before (b): a child on the pin is not named
    part, new = call("CHILD17c")
    child = next(iter(new), None)
    on_pin = child is not None and new[child].get("model") == {"providerID": "fake", "id": "m1", "variant": "high"}
    named, last = problem_names(child, 15) if child else (False, {})
    fact("#17 control: the child with no model key (id: model), and the problem", [
        {k: v.get("model") for k, v in new.items()}, last.get("problem")])
    control("#17b: the same call with no `model` key (a child on fake/m1#high)", on_pin,
            named or last.get("problem") is not None, f"problem {last.get('problem')!r}")

    # (b) the pinned model without its variant: the one way off the pin left, reported
    part, new = call("CHILD17b", MODEL)
    child = next(iter(new), None)
    fact("#17b the child (id: model)", {k: v.get("model") for k, v in new.items()})
    named, last = problem_names(child, 15) if child else (False, {})
    fact("#17b opencode-facts problem", last.get("problem"))
    check("#17b a child on fake/m1 without its variant: within 15 s opencode-facts problem names "
          "`subagent <child id> fake/m1`", child is not None and named, last.get("problem"))
    rc = h.stop()
    check("#17 the supervisor exits 0", rc == 0, rc)


def m2_start(run, homes):
    def edit(o, fake):
        o["provider"] = fake.provider(("m1", "m2"))
        o["model"] = "fake/m2"
    h = Home(run, "t9m2", "T9 Mtwo", overlay_edit=edit)
    homes.append(h)
    h.start()
    return h


def m2_finish(h):
    try:
        rc = h.sup.wait(120)
    except subprocess.TimeoutExpired:
        rc = "no exit in 120 s"
    took = time.time() - h.t_start
    refused = [ln for ln in h.output() if "OPENCODE-MODEL refused" in ln]
    fact("#6a control: the refusal", {"exit": rc, "seconds": round(took, 1), "line": refused})
    check("control 6a: overlay model fake/m2 makes the supervisor exit 2", rc == 2, rc)
    check("control 6a: it logs OPENCODE-MODEL refused, with the default it read (fake/m2)",
          any("default fake/m2" in ln for ln in refused), refused)
    check("control 6a: it refuses at step 6a's 30 s deadline, not before", took >= 30, took)
    check("control 6a: no request reaches the fake model", h.fake.requests() == [], len(h.fake.requests()))


def main():
    signal.signal(signal.SIGALRM, _deadline)
    signal.signal(signal.SIGTERM, _deadline)
    signal.alarm(DEADLINE_S)
    try:
        opencode.binary(FLEET)
    except EnvironmentFault as e:
        print(f"[NO VERDICT] the pinned opencode is not usable here: {e}")
        print("== NO VERDICT: nothing was checked (npm ci --prefix systemd/opencode installs it)")
        return 3
    probe = subprocess.run([sys.executable, "-I", str(SCRIPT), "opencode", "--help"], capture_output=True,
                           text=True, timeout=60, stdin=subprocess.DEVNULL)
    if probe.returncode != 0 or "--follow" not in probe.stdout:
        print(f"[NO VERDICT] {SCRIPT.relative_to(FLEET)} has no `opencode` mode (plan T5): "
              f"{(probe.stderr or probe.stdout).strip().splitlines()[-1:]}")
        print("== NO VERDICT: nothing was checked")
        return 3
    base = tempfile.gettempdir()
    # a unix-socket path must fit 108 bytes; the PTY sockets live under each home
    root = Path(tempfile.mkdtemp(prefix="ocst-", dir=base if len(base) <= 20 else "/tmp"))
    run = Run(root)
    homes = []
    t0 = time.time()
    try:
        m2 = m2_start(run, homes)                 # waits out its 30 s while the main home runs
        main_home = main_scenario(run, homes)
        m2_finish(m2)
        spend_hold(run, homes)
        control_home(run, homes)
        shell_null_control(run, homes)
        pinned_variant(run, homes)
        subagent_model(run, homes)
        before, after, settled, costs, waited, sid, old = ledger_reset(main_home, delete_bridge=False)
        fact("#15 the home of 1-11", {"before": before, "after at busy false": after, "settled": settled,
                                      "new costs": costs, "sessions": [old, sid]})
        check("#15 the reset took: a new session in a new database", sid != old and sum(costs.values()) > 0,
              [old, sid, costs])
        check("#15 after the database reset the estimate is at least before",
              after is not None and after >= before, [before, after])
        check("#15 ...and the ledger counts the new database on top of before (±$0.01)", waited is not None,
              f"estimate {settled}, before {before}, new costs {costs}")
        rc = main_home.stop()
        check("the home of 1-11's last supervisor exits 0", rc == 0, rc)
        calls = run.calls.read_text().splitlines() if run.calls.exists() else []
        fact("systemctl calls (fake), by verb", sorted({c.removeprefix("--user ").split(" ", 1)[0] for c in calls}))
    except Deadline as e:
        check(f"the run finishes within {DEADLINE_S} s", False, str(e))
    except Setup as e:
        check("the run reaches every check", False, str(e))
    except Exception as e:  # a crash is a failure, never a pass
        check("the run completes", False, f"{type(e).__name__}: {e}")
    finally:
        signal.alarm(0)
        # 9, over every request any fake model logged, however far the run got
        logs = [h.fake.requests() for h in homes]
        offered = [r for reqs in logs for r in reqs]
        if offered:
            check("#9 the logs record the tools offered (each home's first request offers shell and skill)",
                  all({"shell", "skill"} <= set(r.get("tools") or []) for reqs in logs for r in reqs[:1]))
            check("#9 no request in any fake model's log offers execute or question",
                  not any({"execute", "question"} & set(r.get("tools") or []) for r in offered),
                  sorted({t for r in offered for t in r.get("tools") or [] if t in ("execute", "question")}))
        for h in homes:
            for ln in h.output()[-4:] if _failures else ():
                print(f"   {h.agent} supervisor: {ln[:300]}")
        left = run.teardown()
        check("no process of this run is left (each found was killed by its pid)", not left, left)
        shutil.rmtree(root, ignore_errors=True)
    fact("runtime seconds", round(time.time() - t0))
    if _failures:
        print(f"== FAIL: {len(_failures)} check(s) failed: {_failures}")
        return 1
    if _no_verdict:
        print(f"== NO VERDICT: {len(_no_verdict)} control(s) did not prove their check: {_no_verdict}")
        return 3
    print("== PASS: every check passed and every control failed its check")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""contract.test.py - the opencode behaviours the opencode harness is built on,
re-proved on the PINNED binary against fakemodel.py.

Run:  python3 systemd/opencode/contract.test.py      (Linux only: tests/platforms.json)

What runs. The binary fleetlib.opencode.binary() names (the npm pin in
package.json, installed by `npm ci --prefix systemd/opencode`), always as
`serve --hostname 127.0.0.1 --port <port from bind(0)>`, in temporary agent
homes laid out by fleetlib.opencode.paths(), with the session supervisor's
server environment: the XDG set, TMPDIR and the PTY directory inside the home,
the five OPENCODE_DISABLE_* switches, a password generated in this process and
fake keys (`sk-FAKE-...`), all handed over through Popen(env=...) and never on
an argv. Each server talks to its own fakemodel.py on loopback. Every API call
goes through fleetlib.opencode.Client. No request leaves loopback, no real key
exists anywhere in the run, and the binary never starts without --hostname and
--port (a bare client auto-starts a machine-wide service).

Why it exists. An opencode upgrade is the version strings in package.json plus
a regenerated lockfile, and it lands only with this test green on the new
binary: every check below is a fact the supervisor, the bridge, the watchdog
backend or self-compact is coded against. A red here is a changed fact. Read
it as "the harness's premise moved", never as a flaky test to re-run.

Exit codes: 0 every check passed and every negative control failed as it must;
1 a check failed (a failure is a finding whatever the controls say); 3 NO
VERDICT: no check failed but the instrument is unproven - a negative control
PASSED (its check cannot see the defect it is there for), a control never
reached its subject, or the pinned binary is not installed. tests/run-all.sh
counts 3 as a failure, so a run that judged nothing never reads green. Deleting
a control() call turns its check back into one that cannot fail for its
reason; the list below says what each control is for.

The run is bounded at 280 s (SIGALRM) and leaves no process behind, pass or
fail: every child is stopped by its own pid, then /proc is swept for any
process whose environment names this run's temporary root (the servers'
TMPDIR, inherited by every tool process they start), and the last check is
that the sweep finds nothing. The sweep is itself controlled: it must find the
live servers before teardown, or its "nothing left" means nothing.

CHECKS (the facts measured on opencode 2.5.1 that each pins):

  version      `<binary> --version` prints exactly "opencode v<pinned>" (note
               the "v": a reader comparing it with pinned_version() strips it),
               and GET /api/info's version is the pinned version.
  lazy load    /api/info answering 200 does NOT mean the location has loaded
               its config. The first GET /api/agent/<charter> is 404 and the
               first GET /api/model/default is null; the load starts with the
               first location-bound request and takes about 0.3-1.2 s; while it
               runs the default reads the bundled catalog's default (the
               FALLBACK, openai/gpt-6.2-sol-healthcare on 2.5.1) before it
               settles on the declared model. 12 of 12 starts showed all three
               stages under tight polling. A reader that checks the model once,
               right after /api/info, sees null or the fallback.
  declared     with the catalog fetch off and models.json's entry under
  model        providers.openai.models, the default settles at
               openai/gpt-6.3-astra. A fake key is enough: no model call.
  charter      a markdown charter (agents dir) whose frontmatter is
  model line   `model: {"providerID": "openai", "model": "gpt-6.3-astra",
               "variant": "high"}` gives GET /api/agent/<name> data.model =
               {"providerID": "openai", "id": "gpt-6.3-astra", "variant": "high"}.
  session      POST /api/session with a caller id is idempotent (the second
  (spike 3a)   call returns the first session, title unchanged), and POST
  model        /api/session/{id}/model moves data.model.
  ids          the longest ids the supervisor and the bridge build (a 58-char
               session id, an 89-char message id) are accepted and read back
               unchanged. opencode refuses NO id on create: a session id of 512
               chars is addressable, one of 513 is created and listed but GET
               /api/session/{id} answers 404; a 65,536-char message id is
               accepted and read back.
  location     GET /api/form and GET /api/permission/request take the location
               as `location[directory]=` (deepObject). `?directory=` is ignored
               and the server's own cwd is used, so a check made with a session
               AT the server's cwd cannot tell the two apart: every listing here
               is made for a session located elsewhere, and must not appear
               under the server's cwd.
  forms        a form created with POST /api/session/{id}/form is listed by
               pending_asks(<its directory>) and rejected once by reject().
  queue        compact(..., delivery="queue") is accepted and its record is
               the compaction; a queued synthetic posted after it runs after it.
  M1           the model's shell tool runs `<config shell> -c <command>`.
  tools        with the three permission rules (allow all, deny question, deny
               execute) the model is offered exactly TOOLS_WITH_RULES: no
               `execute`, no `question`, and opencode's ten opencode_* tools,
               which it offers directly once `execute` is denied.
  M5           five steer synthetics posted to an idle session make ONE
               execution (one idle record), and all five lines reach the model.
               The first one asks the fake model to sleep, so the other four
               arrive during it on any machine.
  M6           a shell `ask` rule blocks the turn until reject(); the model's
               next request carries permission.rejected with the message, and
               the command never runs.
  M7           compact gives a compaction record with the POST's id, status
               completed; BADSUMMARY gives status failed with error.message,
               and that execution still ends `succeeded`.
  M10          OPENCODE_DISABLE_PROJECT_CONFIG=1 ignores the checkout's
               opencode.jsonc.
  M11          HTTP401 ends the turn as provider.auth, HTTP429PROJECT and
               HTTP429KEY (api_key_spend_limit_exceeded) as provider.quota, each
               after one request to the model. The class comes from the body's
               error.type when it is insufficient_quota (quota, whatever the
               status), else from the status (401 and 403 auth, 402 quota); a
               429 without that type is retried as a rate limit (8 requests in
               60 s, no outcome), and error.code is not read. A key's spend
               limit that does not carry type insufficient_quota therefore
               retries instead of failing the turn.
  prompt       a prompt posted with a `description` (not in its schema) is
               accepted, and the description is not stored.
  M9           after SIGTERM to the server mid-tool-call and a restart: every
               process of the call is gone, the steer and queue items are still
               in the inbox, nothing runs until the next post, the next prompt
               delivers the steer item with it and the queue item after it, and
               the cut call reads one of the two CUT_CALLS forms. Which one is
               a race inside opencode's graceful shutdown: in 16 SIGTERM stops
               10 read {"type": "aborted", "message": "Tool execution
               interrupted"} (the step was interrupted first) and 6 read
               {"type": "unknown", "message": "Command cancelled"} (the shell
               command was cancelled first). The delay before the stop did not
               decide it. A reader of the cut call (BOOT's text included) keys
               on neither message alone. The run prints which one it saw.
  E4           OPENCODE_DISABLE_FREE_MODELS=1 lists no opencode/* model when no
               provider restriction is set.
  empty        with OPENCODE_MODELS_PATH naming the {} file render() writes, and
  catalog      the config render() writes for openai/gpt-6.3-astra with variant
  (R10)        high (only the entry's baseURL moved to a loopback listener):
               GET /api/model lists exactly that one model, with variants
               ["high"]; the default settles on it; and a prompt reaches the
               listener for gpt-6.3-astra with "Authorization: Bearer <key>",
               the key read from the variable providers.json names. This is
               what refuses a subagent tool call naming any other model: with
               the catalog emptied, nothing else is known.

NEGATIVE CONTROLS (each must FAIL its check, against a mutant server or input):

  ids          a 513-char session id: the read-back check fails (GET 404).
  location     each listing for a session elsewhere is also read under the
               server's cwd and must NOT find the ask there.
  M1           the same config without `shell`: the tool still runs (its output
               reaches the model) and the wrapper log stays empty.
  tools        the same config without the execute rule: `execute` is offered
               (the tool list is exactly TOOLS_WITHOUT_EXECUTE_RULE). If execute
               is offered WITH the rule, the action name is wrong. And without
               the question rule: `question` is offered.
  prompt       the same description posted on a synthetic is stored.
  M7           the failed path is the completed path's control.
  M9           the cut-call check against M1's call, which completed.
  M10          the same home without the switch: the project marker loads.
  E4           the same config without the switch: an opencode/* model is
               listed.
  declared     the same config without `providers`: the default settles on
  model        something that is NOT the pin (the fallback).
  charter      a charter with no model line: data.model has no variant.
  empty        the same config without providers.openai.env: the request
  catalog      reaches the listener with NO Authorization header (with the
               catalog emptied, the env is the only place opencode learns the
               key's variable); the same home without OPENCODE_MODELS_PATH:
               the bundled catalog lists more than one OpenAI model.
  sweep        the /proc sweep must find this run's live servers before
               teardown.
"""

import importlib.util
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True     # importing fleetlib must leave nothing in the tree

HERE = Path(os.path.realpath(__file__)).parent
FLEET = HERE.parents[1]
sys.path.insert(0, str(FLEET / "lib"))

from fleetlib import EnvironmentFault  # noqa: E402

if importlib.util.find_spec("fleetlib.opencode") is None:
    # The client this test makes every call through is not in this tree: nothing
    # can be checked, so no verdict - which tests/run-all.sh counts as a failure.
    print("[NO VERDICT] lib/fleetlib/opencode.py is missing; this test calls opencode only through it")
    sys.exit(3)
from fleetlib import opencode  # noqa: E402

FAKEMODEL = HERE / "fakemodel.py"
MODELS = json.loads((HERE / "models.json").read_text(encoding="utf-8"))
PIN_MODEL = "openai/gpt-6.3-astra"
STAMP = "20261216T093000"
AGENT = "fleettest"
AGENT32 = "agent-name-with-thirty-two-chars"
JOB32 = "job-name-that-is-thirty-two-char"
FAKE_KEY = "sk-FAKE-contract-test"
SYSTEM_PATH = "/usr/local/bin:/usr/bin:/bin"
SWITCHES = ("OPENCODE_DISABLE_CLAUDE_CODE_SKILLS", "OPENCODE_DISABLE_MODELS_FETCH", "OPENCODE_DISABLE_FREE_MODELS",
            "OPENCODE_DISABLE_PROJECT_CONFIG", "OPENCODE_DISABLE_AUTOUPDATE")
RULES = [{"action": "*", "resource": "*", "effect": "allow"},
         {"action": "question", "resource": "*", "effect": "deny"},
         {"action": "execute", "resource": "*", "effect": "deny"}]
ASK_RULE = {"action": "shell", "resource": "*M6-ASK*", "effect": "ask"}
# Measured on 2.5.1 with this file's config (fleettest charter, RULES + ASK_RULE).
TOOLS_WITH_RULES = {"edit", "glob", "grep", "read", "shell", "skill", "subagent", "webfetch", "websearch", "write",
                    "opencode_list_mcp_events", "opencode_list_mcp_resources", "opencode_models",
                    "opencode_read_mcp_resource", "opencode_session_interrupt", "opencode_session_move",
                    "opencode_session_rename", "opencode_worktree_create", "opencode_worktree_list",
                    "opencode_worktree_remove"}
TOOLS_WITHOUT_EXECUTE_RULE = {"edit", "glob", "grep", "read", "shell", "skill", "subagent", "webfetch", "websearch",
                              "write", "execute"}
# The two (type, message) pairs a tool call cut by SIGTERM reads on 2.5.1 (M9).
CUT_CALLS = {("aborted", "Tool execution interrupted"), ("unknown", "Command cancelled")}
DEADLINE_S = 280

_failures, _no_verdict, FACTS = [], [], {}


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        _failures.append(name)
    return ok


def control(name, reached, check_passes, detail=""):
    """A negative control: `check_passes` is whether the check passed against the
    mutant, which it must not; `reached` is positive evidence the mutant ran at all."""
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


def _deadline(signum, frame):
    raise Deadline(f"signal {signum}: the run exceeded its bound or was told to stop")


def data(x):
    return x.get("data") if isinstance(x, dict) and "data" in x else x


def wait_for(fn, timeout, step=0.05):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return None


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def ref(model_id, variant=None):
    provider, _, mid = model_id.partition("/")
    r = {"providerID": provider, "id": mid}
    if variant:
        r["variant"] = variant
    return r


def model_name(m):
    return f"{m.get('providerID')}/{m.get('id')}" if isinstance(m, dict) else None


class Run:
    """Every process the test starts, and the /proc sweep that proves none is left."""

    def __init__(self, root):
        self.root = root
        self.children = []

    def spawn(self, argv, **kw):
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, **kw)
        self.children.append(p)
        return p

    def sweep(self, marker=None):
        """(pid, command) of every process of this uid whose environment holds `marker`
        (default: this run's root), read from /proc."""
        needle = (marker or f"={self.root}/").encode()
        found = []
        for d in os.listdir("/proc"):
            if not d.isdigit() or int(d) == os.getpid():
                continue
            try:
                with open(f"/proc/{d}/environ", "rb") as f:
                    env = f.read()
                with open(f"/proc/{d}/cmdline", "rb") as f:
                    cmd = f.read().replace(b"\0", b" ")[:100].decode(errors="replace")
            except OSError:
                continue
            if needle in env:
                found.append((int(d), cmd))
        return found

    def stop(self, p, sig=signal.SIGTERM, wait=20):
        if p.poll() is None:
            p.send_signal(sig)
            try:
                p.wait(wait)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(10)

    def teardown(self):
        for p in reversed(self.children):
            self.stop(p)
        for pid, _ in self.sweep():
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        wait_for(lambda: not self.sweep(), 10, 0.2)


class Fake:
    def __init__(self, run, name):
        self.dir = run.root / f"fake-{name}"
        self.dir.mkdir()
        self.port = free_port()
        self.log = self.dir / "requests.jsonl"
        env = {"PATH": SYSTEM_PATH, "TMPDIR": str(self.dir)}
        self.proc = run.spawn([sys.executable, "-I", str(FAKEMODEL), str(self.port), str(self.log)], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def provider(self, models=("m1", "m2")):
        return {"fake": {"npm": "@ai-sdk/openai-compatible", "name": "Fake", "env": ["FAKE_API_KEY"],
                         "options": {"baseURL": f"http://127.0.0.1:{self.port}/v1"},
                         "models": {m: {"name": f"Fake {m}", "tool_call": True,
                                        "limit": {"context": 20000, "output": 2000}} for m in models}}}

    def requests(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines() if line.strip()]


class Home:
    """One temporary agent home: a git checkout, the opencode paths, a rendered
    charter, a logging shell wrapper, and a server started on demand."""

    def __init__(self, run, name, binary):
        self.run, self.name, self.binary = run, name, binary
        self.home = run.root / name
        self.p = opencode.paths(self.home)
        self.checkout = self.home / "checkout"
        self.other = self.home / "other"
        for d in (self.checkout, self.other, self.p.xdg_config, self.p.xdg_data, self.p.xdg_state,
                  self.p.xdg_cache, self.p.tmp, self.p.skills, self.p.agents_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.p.pty.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.p.shell_env.write_bytes(b"")
        os.chmod(self.p.shell_env, 0o600)
        git = ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.name=Test",
               "-c", "user.email=test@example.com", "-C", str(self.checkout)]
        genv = {"PATH": SYSTEM_PATH, "HOME": str(self.home), "GIT_CONFIG_NOSYSTEM": "1"}
        subprocess.run(["git", "init", "-q", str(self.checkout)], env=genv, check=True)
        (self.checkout / "README").write_text("contract-test fixture\n")
        subprocess.run(git + ["add", "README"], env=genv, check=True)
        subprocess.run(git + ["commit", "-qm", "fixture"], env=genv, check=True)
        self.wrapper_log = self.home / "wrapper.log"
        self.wrapper = self.home / "bin" / "bash"
        self.wrapper.parent.mkdir()
        # argv and the NAMES of the environment, never a value
        self.wrapper.write_text("#!/bin/bash\n{ printf 'ARGV'; printf ' [%s]' \"$@\"; printf '\\n'; "
                                "printf 'NAMES %s\\n' \"$(compgen -e | tr '\\n' ' ')\"; } >> '"
                                + str(self.wrapper_log) + "'\nexec /bin/bash \"$@\"\n")
        os.chmod(self.wrapper, 0o755)
        self.password = secrets.token_urlsafe(32)
        self.server = None
        self.client = None
        self.port = None
        self.log = None

    def charter(self, name, mode, model_line=None):
        fm = [f'description: "Contract-test charter {name}."', f"mode: {mode}"]
        if model_line:
            fm.append(model_line)
        (self.p.agents_dir / f"{name}.md").write_text("---\n" + "\n".join(fm) + f"\n---\nCHARTER {name}\n")

    def config(self, cfg):
        self.p.config_file.write_text(json.dumps(cfg, indent=1))

    def env(self, keys, drop=()):
        e = {"PATH": SYSTEM_PATH, "LANG": "C.UTF-8", "HOME": str(self.home),
             "XDG_CONFIG_HOME": str(self.p.xdg_config), "XDG_DATA_HOME": str(self.p.xdg_data),
             "XDG_STATE_HOME": str(self.p.xdg_state), "XDG_CACHE_HOME": str(self.p.xdg_cache),
             "TMPDIR": str(self.p.tmp), "OPENCODE_PTY_SOCKET_DIR": str(self.p.pty),
             **{s: "1" for s in SWITCHES}, "OPENCODE_PASSWORD": self.password,
             "FLEET_OPENCODE_SHELL_ENV": str(self.p.shell_env), **keys}
        for k in drop:
            e.pop(k, None)
        return e

    def start(self, keys, drop=()):
        self.port = free_port()
        if self.log:
            self.log.close()
        self.log = open(self.home / "server.log", "ab")
        self.server = self.run.spawn([str(self.binary), "serve", "--hostname", "127.0.0.1", "--port", str(self.port)],
                                     cwd=self.checkout, env=self.env(keys, drop), stdout=self.log,
                                     stderr=subprocess.STDOUT)
        self.client = opencode.Client(f"http://127.0.0.1:{self.port}", self.password)

        def ready():
            if self.server.poll() is not None:
                raise RuntimeError(f"{self.name}: opencode serve exited {self.server.returncode}")
            try:
                return self.client.info()
            except (opencode.Unreachable, opencode.ApiError):
                return None
        info = wait_for(ready, 60, 0.2)
        if not info:
            raise RuntimeError(f"{self.name}: /api/info did not answer within 60 s")
        return info

    def wait_loaded(self, agent, model_id, timeout=30):
        """Until the location has loaded: the charter answers and the default is `model_id`."""
        def loaded():
            try:
                self.client.agent_info(agent)
                return model_name(self.client.default_model()) == model_id
            except opencode.ApiError:
                return False
        if not wait_for(loaded, timeout, 0.1):
            raise RuntimeError(f"{self.name}: the location did not load {agent} / {model_id} in {timeout} s")

    def wrapper_lines(self):
        return self.wrapper_log.read_text().splitlines() if self.wrapper_log.exists() else []

    def session(self, tag, directory=None, model=None, title=None):
        sid = f"ses_fleet_{tag}_{STAMP}"
        self.client.ensure_session(sid, AGENT, str(directory or self.checkout), title or tag,
                                   ref(model or "fake/m1"))
        return sid

    def idle_records(self, sid):
        return [m for m in data(self.client.messages(sid, 200)) or [] if m.get("type") == "idle"]

    def wait_turn(self, sid, before, timeout=60):
        """Until the session has more than `before` idle records and is not active."""
        def done():
            return len(self.idle_records(sid)) > before and sid not in self.client.active()
        return wait_for(done, timeout, 0.2)


def base_config(fake, *, shell=None, rules=RULES, extra_rules=(), enabled=("fake",)):
    cfg = {"$schema": "https://opencode.ai/config.json", "update": "disable", "share": "disabled",
           "automations": False, "snapshots": False, "default_agent": AGENT,
           "model": "fake/m1", "small_model": "fake/m1", "provider": fake.provider(),
           "permissions": list(rules) + list(extra_rules)}
    if enabled:
        cfg["enabled_providers"] = list(enabled)
    if shell:
        cfg["shell"] = str(shell)
    return cfg


def turn(h, sid, kind, text, tag, **kw):
    before = len(h.idle_records(sid))
    h.client.post(sid, kind, f"msg_fleet_{STAMP}_{tag}", text, description=tag, metadata={"fleet": {"job": tag}},
                  **kw)
    return h.wait_turn(sid, before)


def request_answering(fake, text):
    """The model request whose last user message is `text`."""
    for q in fake.requests():
        users = [t for t in q.get("tail", []) if t["role"] == "user"]
        if users and users[-1]["text"] == text:
            return q
    return None


# --------------------------------------------------------------------- sections

def version_section(run, binary, pinned):
    vhome = run.root / "version"
    vhome.mkdir()
    env = {"PATH": SYSTEM_PATH, "HOME": str(vhome), "TMPDIR": str(vhome), "XDG_CONFIG_HOME": str(vhome / "c"),
           "XDG_DATA_HOME": str(vhome / "d"), "XDG_STATE_HOME": str(vhome / "s"),
           "XDG_CACHE_HOME": str(vhome / "k")}
    out = subprocess.run([str(binary), "--version"], env=env, capture_output=True, text=True, timeout=60,
                         stdin=subprocess.DEVNULL)
    fact("binary --version", out.stdout.strip())
    check("version: `<binary> --version` prints exactly 'opencode v<pinned>'",
          out.returncode == 0 and out.stdout.strip() == f"opencode v{pinned}", repr(out.stdout))


def main_section(run, binary, pinned):
    fake = Fake(run, "main")
    h = Home(run, "main", binary)
    h.charter(AGENT, "primary")
    (h.checkout / "opencode.jsonc").write_text(json.dumps(
        {"agents": {"m10marker": {"description": "project config marker", "mode": "subagent", "system": "M10"}}}))
    h.config(base_config(fake, shell=h.wrapper, extra_rules=[ASK_RULE]))
    info = h.start({"FAKE_API_KEY": FAKE_KEY})
    check("version: GET /api/info reports the pinned version", info.get("version") == pinned, info.get("version"))
    h.wait_loaded(AGENT, "fake/m1")
    c = h.client

    # spike 3a: ensure_session is idempotent
    sid = f"ses_fleet_idem_{STAMP}"
    a = data(c.ensure_session(sid, AGENT, str(h.checkout), "first title", ref("fake/m1")))
    b = data(c.ensure_session(sid, AGENT, str(h.checkout), "second title", ref("fake/m1")))
    got = c.get_session(sid)
    check("spike 3a: two ensure_session calls return the same session, the first title kept",
          a.get("id") == b.get("id") == sid and got.get("title") == "first title", (a.get("id"), got.get("title")))

    # session model
    mid = h.session("model")
    c.set_session_model(mid, ref("fake/m2"))
    check("session model: POST /api/session/{id}/model moves data.model",
          model_name(c.get_session(mid).get("model")) == "fake/m2", c.get_session(mid).get("model"))

    # ids: the longest forms the supervisor and the bridge build, and opencode's limit
    sid58 = f"ses_fleet_{AGENT32}_{STAMP}"
    msg89 = f"msg_fleet_{STAMP}_{JOB32}_1765877400_999999_999999999999"
    assert (len(sid58), len(msg89)) == (58, 89)
    c.ensure_session(sid58, AGENT, str(h.checkout), "ids", ref("fake/m1"))
    c.post(sid58, "synthetic", msg89, "id-length line", description=JOB32,
           metadata={"fleet": {"job": JOB32, "born": 1765877400, "gen": 999999, "offset": 999999999999}},
           resume=False)
    check("ids: the 58-char session id reads back unchanged", c.get_session(sid58).get("id") == sid58)
    check("ids: the 89-char message id reads back unchanged from the inbox",
          msg89 in [x.get("id") for x in data(c.inbox(sid58)) or []])

    def reads_back(n):
        s = "ses_fleet_" + "x" * (n - 10)
        c.ensure_session(s, AGENT, str(h.checkout), f"len{n}", ref("fake/m1"))
        listed = s in [x.get("id") for x in data(c.sessions()) or []]
        try:
            return listed, c.get_session(s).get("id") == s, None
        except opencode.ApiError as e:
            return listed, False, (e.status, e.body)
    listed512, ok512, _ = reads_back(512)
    check("ids: a 512-char session id is created, listed and reads back", listed512 and ok512)
    listed513, ok513, err513 = reads_back(513)
    fact("ids: GET of a 513-char session id", err513)
    control("ids: a 513-char session id (created and listed, then GET 404 with no body)", listed513, ok513,
            f"error {err513}")
    msg64k = "msg_fleet_" + "y" * (65536 - 10)
    c.post(sid58, "synthetic", msg64k, "long id line", description="ids", metadata={"fleet": {}}, resume=False)
    check("ids: a 65,536-char message id is accepted and reads back unchanged",
          msg64k in [x.get("id") for x in data(c.inbox(sid58)) or []])

    # forms, at a location that is not the server's cwd
    fsid = h.session("forms", directory=h.other)
    form = data(c.call("POST", f"/api/session/{fsid}/form",
                       {"title": "contract probe", "fields": [{"key": "k", "type": "string", "title": "K"}]}))
    fid = form.get("id")
    here = [x for x in c.pending_asks(str(h.other)) if x.id == fid]
    at_cwd = [x for x in c.pending_asks(str(h.checkout)) if x.id == fid]
    check("forms: pending_asks(<the session's directory>) lists the form",
          len(here) == 1 and here[0].session_id == fsid, here)
    control("location: the same form under the server's cwd", bool(fid), bool(at_cwd), "pending_asks(cwd)")
    first = c.reject(here[0], "contract test") if here else None
    try:
        c.call("DELETE", f"/api/session/{fsid}/form/{fid}", query={"message": "again"})
        second = "accepted"
    except opencode.ApiError as e:
        second = [e.status, (e.body or {}).get("_tag") if isinstance(e.body, dict) else e.body]
    fact("forms: cancelling a form that is already settled", second)
    check("forms: reject() cancels the form, and it leaves the listing",
          first is True and not [x for x in c.pending_asks(str(h.other)) if x.id == fid], first)
    check("forms: a second cancel answers 409 FormAlreadySettledError (a permission answers 404)",
          second == [409, "FormAlreadySettledError"], second)

    # M1 and the tools offered
    sid = h.session("m1")
    turn(h, sid, "prompt", 'CALL shell {"command": "echo M1-PROBE", "description": "probe"}', "m1")
    argv = [ln for ln in h.wrapper_lines() if ln.startswith("ARGV") and "M1-PROBE" in ln]
    check("M1: the shell tool runs `<config shell> -c <command>`", argv == ["ARGV [-c] [echo M1-PROBE]"], argv)
    names = next((ln for ln in h.wrapper_lines() if ln.startswith("NAMES")), "").split()[1:]
    fact("M1: environment names the shell tool receives (the server's, before the wrapper scrubs)", sorted(names))
    q = request_answering(fake, 'CALL shell {"command": "echo M1-PROBE", "description": "probe"}')
    offered = set(q["tools"]) if q else set()
    fact("tools offered with the three permission rules", sorted(offered))
    check("tools: the model is offered exactly TOOLS_WITH_RULES", offered == TOOLS_WITH_RULES,
          f"extra {sorted(offered - TOOLS_WITH_RULES)}, missing {sorted(TOOLS_WITH_RULES - offered)}")
    check("tools: no request offers execute or question",
          all(not ({"execute", "question"} & set(r["tools"])) for r in fake.requests()),
          "if execute is offered WITH the rule, the action name is wrong")

    # M5
    sid = h.session("m5")
    before = len(h.idle_records(sid))
    for i in range(1, 6):
        c.post(sid, "synthetic", f"msg_fleet_{STAMP}_m5_{i}", f"SLEEP 3 M5-LINE-{i}" if i == 1 else f"M5-LINE-{i}",
               description="m5", metadata={"fleet": {"job": "m5"}})
    h.wait_turn(sid, before)
    time.sleep(2)
    check("M5: five steer synthetics on an idle session give exactly one idle record",
          len(h.idle_records(sid)) == before + 1, len(h.idle_records(sid)) - before)
    users = [t["text"] for r in fake.requests() for t in r["tail"] if t["role"] == "user"]
    check("M5: all five lines reach the model in that one execution",
          all(any(f"M5-LINE-{i}" in t for t in users) for i in range(1, 6)),
          [i for i in range(1, 6) if not any(f"M5-LINE-{i}" in t for t in users)])

    # M6: a permission ask, at a location that is not the server's cwd
    sid = h.session("m6", directory=h.other)
    before = len(h.idle_records(sid))
    c.post(sid, "prompt", f"msg_fleet_{STAMP}_m6", 'CALL shell {"command": "echo M6-ASK-PROBE", "description": "ask"}')
    asks = wait_for(lambda: [x for x in c.pending_asks(str(h.other)) if x.session_id == sid], 20, 0.2) or []
    at_cwd = [x for x in c.pending_asks(str(h.checkout)) if x.session_id == sid]
    check("M6: the ask is listed by pending_asks(<the session's directory>)",
          len(asks) == 1 and asks[0].kind == "permission", asks)
    control("location: the same permission ask under the server's cwd", bool(asks), bool(at_cwd),
            "pending_asks(cwd)")
    time.sleep(2)
    check("M6: the turn stays blocked while the ask is pending",
          sid in c.active() and len(h.idle_records(sid)) == before)
    message = "M6-REJECTED-BY-THE-CONTRACT-TEST"
    check("M6: reject() answers the ask", bool(asks) and c.reject(asks[0], message) is True)
    h.wait_turn(sid, before)
    tool_texts = [t["text"] for r in fake.requests() for t in r["tail"] if t["role"] == "tool"]
    check("M6: the model's next request holds permission.rejected and the reject message",
          any('"permission.rejected"' in t and message in t for t in tool_texts))
    # The wrapper log is only evidence because M1's call, earlier on this server, wrote to it.
    check("M6: the rejected command never ran (the shell wrapper logs every call)",
          any("M1-PROBE" in ln for ln in h.wrapper_lines())
          and not any("M6-ASK-PROBE" in ln for ln in h.wrapper_lines()))
    check("M6: a second reject() reports the ask already answered", bool(asks) and c.reject(asks[0], "x") is False)

    # M7 and queue delivery
    sid = h.session("m7")
    turn(h, sid, "prompt", "M7 first turn", "m7a")
    before = len(h.idle_records(sid))
    cid = f"msg_fleet_{STAMP}_compact_1765877400"
    item = data(c.compact(sid, cid, delivery="queue"))
    check("queue: compact with delivery queue is accepted as a queued compaction",
          isinstance(item, dict) and item.get("type") == "compaction" and item.get("delivery") == "queue", item)
    c.post(sid, "synthetic", f"msg_fleet_{STAMP}_m7_after", "M7-AFTER-COMPACT", description="m7",
           metadata={"fleet": {}}, delivery="queue")
    h.wait_turn(sid, before)
    msgs = data(c.messages(sid, 50)) or []
    ids = [m.get("id") for m in msgs]
    rec = next((m for m in msgs if m.get("type") == "compaction"), {})
    check("M7: compact gives a compaction record with the POST's id and status completed",
          rec.get("id") == cid and rec.get("status") == "completed", {k: rec.get(k) for k in ("id", "status")})
    check("queue: a queued synthetic posted after the compaction runs after it",
          f"msg_fleet_{STAMP}_m7_after" in ids and ids.index(f"msg_fleet_{STAMP}_m7_after") < ids.index(cid)
          if cid in ids else False, ids)
    sid = h.session("m7f")
    turn(h, sid, "prompt", "BADSUMMARY first turn", "m7fa")
    before = len(h.idle_records(sid))
    c.compact(sid, f"msg_fleet_{STAMP}_compact_failed", delivery="queue")
    h.wait_turn(sid, before)
    msgs = data(c.messages(sid, 50)) or []
    rec = next((m for m in msgs if m.get("type") == "compaction"), {})
    idle = next((m for m in msgs if m.get("type") == "idle"), {})
    fact("M7: failed compaction error", rec.get("error"))
    control("M7: BADSUMMARY (the failed path)", bool(rec), rec.get("status") == "completed", rec.get("status"))
    check("M7: BADSUMMARY gives status failed with an error message",
          rec.get("status") == "failed" and bool((rec.get("error") or {}).get("message")))
    check("M7: the execution of a failed compaction still ends succeeded", idle.get("outcome") == "succeeded",
          idle.get("outcome"))

    # M10: the checkout's opencode.jsonc is ignored with the switch on
    seen = set()
    end = time.time() + 3
    while time.time() < end:
        seen |= {x.get("id") for x in data(c.call("GET", "/api/agent")) or []}
        time.sleep(0.2)
    check("M10: with OPENCODE_DISABLE_PROJECT_CONFIG=1 the project marker never loads (charter loaded)",
          AGENT in seen and "m10marker" not in seen, sorted(seen))

    # M11 and HTTP429KEY
    for trigger, want in (("HTTP401", "provider.auth"), ("HTTP429PROJECT", "provider.quota"),
                          ("HTTP429KEY", "provider.quota")):
        sid = h.session(f"m11-{trigger.lower()}")
        n = len([r for r in fake.requests() if r["answer"].get("error") == trigger])
        turn(h, sid, "prompt", trigger, f"m11_{trigger.lower()}")
        idle = (h.idle_records(sid) or [{}])[0]
        err = idle.get("error") or {}
        sent = len([r for r in fake.requests() if r["answer"].get("error") == trigger]) - n
        fact(f"M11: {trigger}", {"outcome": idle.get("outcome"), "type": err.get("type"),
                                 "status": err.get("status"), "requests": sent})
        check(f"M11: {trigger} ends the turn as {want} after one request",
              idle.get("outcome") == "failed" and err.get("type") == want and sent == 1)

    # a prompt with a description, posted raw (Client.post sends a description with a synthetic only)
    sid = h.session("desc")
    marker = "DESCRIPTION-MARKER-OF-THE-CONTRACT-TEST"

    def posted(kind, mid):
        item = data(c.call("POST", f"/api/session/{sid}/{kind}",
                           {"id": mid, "text": f"{kind} text", "description": marker, "resume": False}))
        held = [x for x in data(c.inbox(sid)) or [] if x.get("id") == mid]
        return item, held
    pid = f"msg_fleet_{STAMP}_boot_1765877400"
    item, held = posted("prompt", pid)
    check("prompt: a prompt with a description is accepted, and the description is not stored",
          isinstance(item, dict) and item.get("id") == pid and len(held) == 1
          and marker not in json.dumps([item, held]), [item, held])
    s_item, s_held = posted("synthetic", f"msg_fleet_{STAMP}_synthetic_described")
    control("prompt: the same description on a synthetic, which stores it", len(s_held) == 1,
            marker not in json.dumps([s_item, s_held]), s_held)

    m9(h, fake, run)


def m9(h, fake, run):
    c = h.client
    sid = h.session("m9")
    long_call = 'CALL shell {"command": "sleep 60; echo M9-LONG", "description": "long"}'
    c.post(sid, "prompt", f"msg_fleet_{STAMP}_m9_long", long_call)
    started = wait_for(lambda: any("M9-LONG" in ln for ln in h.wrapper_lines()), 20, 0.1)
    time.sleep(0.5)
    c.post(sid, "synthetic", f"msg_fleet_{STAMP}_m9_steer", "M9-STEER-LINE", description="m9", metadata={})
    c.post(sid, "synthetic", f"msg_fleet_{STAMP}_m9_queue", "M9-QUEUE-LINE", description="m9", metadata={},
           delivery="queue")
    marker = f"TMPDIR={h.p.tmp}"
    procs = run.sweep(marker)
    fact("M9: processes of the main server mid-call", [cmd for _, cmd in procs])
    stopped_ok = False
    if started:
        h.server.send_signal(signal.SIGTERM)
        try:
            h.server.wait(20)
            stopped_ok = True
        except subprocess.TimeoutExpired:
            h.server.kill()
            h.server.wait(10)
    check("M9: the server stops on SIGTERM mid-tool-call", bool(started) and stopped_ok)
    # Polled, not slept: after a SIGKILL the call's processes die later than the
    # server (still alive 0.5 s after it in one run, gone after 1 s in another).
    t_stop = time.time()
    gone = wait_for(lambda: not run.sweep(marker), 10, 0.1)
    fact("M9: seconds from the server's exit until no process of it is left", round(time.time() - t_stop, 2))
    control("sweep: it sees the server and the cut call's processes while they live", True,
            not any("sleep 60" in cmd for _, cmd in procs), procs)
    check("M9: no process of the server or the cut call outlives the stop by 10 s", bool(gone), run.sweep(marker))
    n = len(fake.requests())
    h.start({"FAKE_API_KEY": FAKE_KEY})
    h.wait_loaded(AGENT, "fake/m1")
    c = h.client
    held = [x.get("id") for x in data(c.inbox(sid)) or []]
    check("M9: the steer and queue items wait in the inbox after the restart",
          held == [f"msg_fleet_{STAMP}_m9_steer", f"msg_fleet_{STAMP}_m9_queue"], held)
    time.sleep(1)
    check("M9: nothing runs until the next post", sid not in c.active() and len(fake.requests()) == n)
    before = len(h.idle_records(sid))
    c.post(sid, "prompt", f"msg_fleet_{STAMP}_m9_wake", "M9-WAKE")
    h.wait_turn(sid, before)
    after = fake.requests()[n:]
    first_users = [t["text"] for t in after[0]["tail"] if t["role"] == "user"] if after else []
    check("M9: the wake delivers the steer item with it and the queue item after it",
          "M9-STEER-LINE" in first_users and "M9-WAKE" in first_users and "M9-QUEUE-LINE" not in first_users
          and any("M9-QUEUE-LINE" in [t["text"] for t in r["tail"] if t["role"] == "user"] for r in after[1:]),
          [[t["text"][:20] for t in r["tail"] if t["role"] == "user"] for r in after])
    cut = [t["text"] for t in (after[0]["tail"] if after else []) if t["role"] == "tool"]
    fact("M9: what the model reads for the cut call", cut)
    check("M9: the cut call reads one of the two CUT_CALLS forms", len(cut) == 1 and is_cut(cut[0]), cut)
    # The check's control: a call that COMPLETED (M1's echo, earlier on this server)
    # must not read as cut, or the check passes whatever the stop did.
    done = [t["text"] for r in fake.requests() for t in r["tail"] if t["role"] == "tool" and "M1-PROBE" in t["text"]]
    control("M9: the cut-call check against a call that completed (M1's echo)", bool(done), is_cut(done[0])
            if done else False, done[:1])


def is_cut(text):
    """Whether a tool message the model reads is one of the CUT_CALLS errors."""
    try:
        err = json.loads(text).get("error")
    except (ValueError, AttributeError):
        return False
    return isinstance(err, dict) and (err.get("type"), err.get("message")) in CUT_CALLS


def m1_control(run, binary):
    fake = Fake(run, "nosh")
    h = Home(run, "nosh", binary)
    h.charter(AGENT, "primary")
    h.config(base_config(fake, extra_rules=[ASK_RULE]))
    h.start({"FAKE_API_KEY": FAKE_KEY})
    h.wait_loaded(AGENT, "fake/m1")
    sid = h.session("m1")
    turn(h, sid, "prompt", 'CALL shell {"command": "echo M1-PROBE", "description": "probe"}', "m1")
    ran = any(t["role"] == "tool" and "M1-PROBE" in t["text"] for r in fake.requests() for t in r["tail"])
    argv = [ln for ln in h.wrapper_lines() if ln.startswith("ARGV")]
    control("M1: the same config without `shell`", ran, argv == ["ARGV [-c] [echo M1-PROBE]"],
            "the tool ran (its output reached the model); the wrapper log must stay empty")


def tools_control(run, binary):
    """One server per deny rule, each with that rule removed: the tool it denies is offered."""
    for name, removed in (("nox", "execute"), ("noq", "question")):
        fake = Fake(run, name)
        h = Home(run, name, binary)
        h.charter(AGENT, "primary")
        h.config(base_config(fake, shell=h.wrapper, rules=[r for r in RULES if r["action"] != removed],
                             extra_rules=[ASK_RULE]))
        h.start({"FAKE_API_KEY": FAKE_KEY})
        h.wait_loaded(AGENT, "fake/m1")
        sid = h.session("tools")
        turn(h, sid, "prompt", "tools probe", "tools")
        q = request_answering(fake, "tools probe")
        offered = set(q["tools"]) if q else set()
        fact(f"tools offered without the {removed} rule", sorted(offered))
        control(f"tools: the same config without the {removed} rule", bool(q), removed not in offered,
                f"{removed} must be offered there")
        if removed == "execute":
            want = TOOLS_WITHOUT_EXECUTE_RULE
            check("tools: without the execute rule the model is offered exactly TOOLS_WITHOUT_EXECUTE_RULE",
                  offered == want, f"extra {sorted(offered - want)}, missing {sorted(want - offered)}")
        run.stop(h.server)


def m10_control(run, binary):
    fake = Fake(run, "m10off")
    h = Home(run, "m10off", binary)
    h.charter(AGENT, "primary")
    (h.checkout / "opencode.jsonc").write_text(json.dumps(
        {"agents": {"m10marker": {"description": "project config marker", "mode": "subagent", "system": "M10"}}}))
    h.config(base_config(fake))
    h.start({"FAKE_API_KEY": FAKE_KEY}, drop=("OPENCODE_DISABLE_PROJECT_CONFIG",))
    h.wait_loaded(AGENT, "fake/m1")
    seen = wait_for(lambda: "m10marker" in {x.get("id") for x in data(h.client.call("GET", "/api/agent")) or []},
                    20, 0.2)
    control("M10: the same home without OPENCODE_DISABLE_PROJECT_CONFIG", True, not seen,
            "the project marker must load there")


def e4_section(run, binary):
    listed = {}
    for name, drop in (("e4on", ()), ("e4off", ("OPENCODE_DISABLE_FREE_MODELS",))):
        fake = Fake(run, name)
        h = Home(run, name, binary)
        h.charter(AGENT, "primary")
        h.config(base_config(fake, enabled=()))
        h.start({"FAKE_API_KEY": FAKE_KEY}, drop=drop)

        def models():
            return [model_name(m) for m in data(h.client.call("GET", "/api/model")) or []]
        wait_for(lambda: "fake/m1" in models(), 20, 0.1)
        seen = set()
        end = time.time() + (3 if name == "e4on" else 20)
        while time.time() < end:
            seen |= set(models())
            if name == "e4off" and any(m.startswith("opencode/") for m in seen):
                break
            time.sleep(0.2)
        listed[name] = seen
        h.run.stop(h.server)
    free = sorted(m for m in listed["e4off"] if m.startswith("opencode/"))
    fact("E4: opencode/* models listed without OPENCODE_DISABLE_FREE_MODELS", free)
    check("E4: with OPENCODE_DISABLE_FREE_MODELS=1 /api/model lists no opencode/* model (fake/m1 listed)",
          "fake/m1" in listed["e4on"] and not any(m.startswith("opencode/") for m in listed["e4on"]),
          sorted(listed["e4on"]))
    control("E4: the same config without OPENCODE_DISABLE_FREE_MODELS", "fake/m1" in listed["e4off"], not free,
            "an opencode/* model must be listed there")


def declared_section(run, binary):
    entry = MODELS[PIN_MODEL]
    provider, _, mid = PIN_MODEL.partition("/")
    line = 'model: {"providerID": "openai", "model": "gpt-6.3-astra", "variant": "high"}'
    results = {}
    for name, with_providers in (("decl", True), ("dnop", False)):
        h = Home(run, name, binary)
        h.charter("astraline", "primary", line)
        h.charter("plainline", "subagent")
        cfg = {"$schema": "https://opencode.ai/config.json", "update": "disable", "share": "disabled",
               "automations": False, "snapshots": False, "default_agent": "astraline", "model": PIN_MODEL,
               "small_model": PIN_MODEL, "enabled_providers": [provider], "permissions": RULES}
        if with_providers:
            cfg["providers"] = {provider: {"models": {mid: entry}}}
        h.config(cfg)
        h.start({"OPENAI_API_KEY": FAKE_KEY})
        c = h.client
        try:
            c.agent_info("astraline")
            first_agent = 200
        except opencode.ApiError as e:
            first_agent = e.status
        sequence, last = [], object()
        end = time.time() + 20
        while time.time() < end:
            cur = model_name(c.default_model())
            if cur != last:
                sequence.append(cur)
                last = cur
            if cur == PIN_MODEL or (not with_providers and cur and len(sequence) > 1):
                break
        time.sleep(1.5)
        settled = model_name(c.default_model())
        astra = c.agent_info("astraline").get("model")
        plain = c.agent_info("plainline").get("model")
        results[name] = (first_agent, sequence, settled, astra, plain)
        fact(f"declared model ({name}): first agent status, default readings, settled default",
             [first_agent, sequence, settled])
        run.stop(h.server)
    first_agent, sequence, settled, astra, plain = results["decl"]
    check("lazy load: right after /api/info the charter is 404 and the default is null",
          first_agent == 404 and sequence[:1] == [None], [first_agent, sequence[:1]])
    fallback = [m for m in sequence if m not in (None, PIN_MODEL)]
    check("lazy load: during the load the default reads a fallback before the declared model",
          len(fallback) == 1 and sequence[-1] == PIN_MODEL and sequence.index(fallback[0]) < len(sequence) - 1,
          sequence)
    check("declared model: the default settles on openai/gpt-6.3-astra", settled == PIN_MODEL, settled)
    check("charter model line: data.model is the pinned Model.Ref with variant high",
          astra == {"providerID": "openai", "id": "gpt-6.3-astra", "variant": "high"}, astra)
    control("charter model line: a charter with no model line", True, isinstance(plain, dict)
            and plain.get("variant") == "high", f"data.model {plain}")
    d_first, d_sequence, d_settled, _, _ = results["dnop"]
    fact("declared model: the default without `providers`", d_settled)
    control("declared model: the same config without `providers`", d_settled is not None, d_settled == PIN_MODEL,
            f"settled {d_settled}")
    check("lazy load: the fallback during the load is the default the config without `providers` settles on",
          fallback[:1] == [d_settled], [fallback, d_settled])


class Listener:
    """A stand-in for the provider's API on loopback (stdlib http.server, a
    thread of this process): it records each request's path, its body's
    `model` and its Authorization header, and answers 400, so no turn ever
    succeeds and nothing is retried as a rate limit."""

    def __init__(self):
        import http.server
        import threading
        seen = self.seen = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                try:
                    model = json.loads(raw).get("model")
                except (ValueError, AttributeError):
                    model = None
                seen.append({"path": self.path, "model": model, "authorization": self.headers.get("Authorization")})
                body = b'{"error": {"message": "contract-test listener", "type": "invalid_request_error"}}'
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def empty_catalog_section(run, binary):
    """design 3.4 and R10: with OPENCODE_MODELS_PATH naming a file holding {},
    opencode knows only the models the config declares, and the key reaches
    the provider only through the `env` providers.json gives. The config is the
    one render() writes for the pin with variant high, read back from the home,
    with only the entry's baseURL moved to a loopback Listener."""
    from fleetlib import opencode_home
    provider, _, mid = PIN_MODEL.partition("/")
    out = {}
    for name, with_env, with_path in (("ecat", True, True), ("ecnoenv", False, True), ("ecbundled", True, False)):
        h = Home(run, name, binary)
        (h.checkout / ".claude" / "agents").mkdir(parents=True)
        (h.checkout / ".claude" / "agents" / f"{AGENT}.md").write_text(
            f"---\nname: {AGENT}\ndescription: The contract test's agent.\n---\nCHARTER {AGENT}\n")
        h.p.credential_file.parent.mkdir(parents=True)
        h.p.credential_file.write_text(f"OPENAI_API_KEY={FAKE_KEY}\n")
        listener = Listener()
        try:
            opencode_home.render(h.home, AGENT, FLEET, "checkout", PIN_MODEL, free_port(), variant="high",
                                 login_path=SYSTEM_PATH)
            # render() wrote this process's environment there; this section runs no shell
            h.p.shell_env.write_bytes(b"")
            cfg = json.loads(h.p.config_file.read_text())
            block = cfg["providers"][provider]
            block["models"][mid]["settings"] = dict(block["models"][mid].get("settings") or {}, baseURL=listener.url)
            if not with_env:
                del block["env"]
            h.config(cfg)
            keys = {"OPENAI_API_KEY": FAKE_KEY}
            if with_path:
                keys["OPENCODE_MODELS_PATH"] = str(h.p.catalog_file)
            h.start(keys)

            def listing():
                rows = data(h.client.call("GET", "/api/model")) or []
                return {model_name(m): [v.get("id") if isinstance(v, dict) else v for v in m.get("variants") or []]
                        for m in rows if isinstance(m, dict)}
            listed = wait_for(lambda: (lambda d: d if PIN_MODEL in d else None)(listing()), 20, 0.1) or listing()
            settled = wait_for(lambda: model_name(h.client.default_model()) == PIN_MODEL, 20, 0.1)
            sid = f"ses_fleet_{name}_{STAMP}"
            h.client.ensure_session(sid, AGENT, str(h.checkout), name, ref(PIN_MODEL, "high"))
            h.client.post(sid, "prompt", f"msg_fleet_{STAMP}_{name}", "EMPTY-CATALOG hello")
            wait_for(lambda: listener.seen, 30, 0.1)
            time.sleep(1.0)
            out[name] = {"listed": listed, "settled": bool(settled), "requests": list(listener.seen)}
            fact(f"empty catalog ({name}): OpenAI models listed, requests to the listener (path, model, auth)",
                 [sum(1 for m in listed if m.startswith(provider + "/")),
                  [(q["path"], q["model"], {None: None, f"Bearer {FAKE_KEY}": "Bearer <FAKE_KEY>"}.get(
                      q["authorization"], "other")) for q in listener.seen[:3]]])
        finally:
            listener.close()
            if h.server:
                run.stop(h.server)

    def bearer(r):
        return [q for q in r["requests"] if q["model"] == mid and q["authorization"] == f"Bearer {FAKE_KEY}"]
    r = out["ecat"]
    check("empty catalog: GET /api/model lists exactly one model, openai/gpt-6.3-astra, with variants [\"high\"]",
          r["listed"] == {PIN_MODEL: ["high"]}, r["listed"])
    check("empty catalog: the default settles on openai/gpt-6.3-astra", r["settled"])
    check("empty catalog: a prompt reaches the listener for gpt-6.3-astra with Authorization: Bearer <FAKE_KEY>, "
          "and every request it gets is that", bool(r["requests"]) and bearer(r) == r["requests"], r["requests"])
    n = out["ecnoenv"]
    control("empty catalog: the same config without providers.openai.env",
            any(q["model"] == mid for q in n["requests"]), bool(n["requests"]) and bearer(n) == n["requests"],
            f"requests {n['requests']}: they must reach the listener with no Authorization")
    check("empty catalog control: without env the request carries no Authorization header at all",
          bool(n["requests"]) and all(q["authorization"] is None for q in n["requests"]), n["requests"])
    b = out["ecbundled"]
    openai_listed = sorted(m for m in b["listed"] if m.startswith(provider + "/"))
    control("empty catalog: the same config without OPENCODE_MODELS_PATH", PIN_MODEL in b["listed"],
            b["listed"] == {PIN_MODEL: ["high"]}, f"{len(openai_listed)} OpenAI models listed; must be more than one")
    check("empty catalog control: without OPENCODE_MODELS_PATH the bundled catalog lists more than one OpenAI model",
          len(openai_listed) > 1, openai_listed[:5])


def main():
    signal.signal(signal.SIGALRM, _deadline)
    signal.signal(signal.SIGTERM, _deadline)
    signal.alarm(DEADLINE_S)
    try:
        binary = opencode.binary(FLEET)
        pinned = opencode.pinned_version(FLEET)
    except EnvironmentFault as e:
        print(f"[NO VERDICT] the pinned opencode is not usable here: {e}")
        print("== NO VERDICT: nothing was checked (npm ci --prefix systemd/opencode installs it)")
        return 3
    base = tempfile.gettempdir()
    # a unix-socket path must fit 108 bytes; the PTY sockets live under the home
    root = Path(tempfile.mkdtemp(prefix="occt-", dir=base if len(base) <= 20 else "/tmp"))
    run = Run(root)
    t0 = time.time()
    try:
        version_section(run, binary, pinned)
        declared_section(run, binary)
        empty_catalog_section(run, binary)
        e4_section(run, binary)
        main_section(run, binary, pinned)
        m1_control(run, binary)
        tools_control(run, binary)
        m10_control(run, binary)
        live = run.sweep()
        control("sweep: it finds this run's live processes before teardown", True, not live, f"{len(live)} found")
    except Deadline as e:
        check(f"the run finishes within {DEADLINE_S} s", False, str(e))
    except Exception as e:  # a crash is a failure, never a pass
        check("the run completes", False, f"{type(e).__name__}: {e}")
    finally:
        signal.alarm(0)
        run.teardown()
        left = run.sweep()
        check("no process of this run is left", not left, left)
        shutil.rmtree(root, ignore_errors=True)
    print(f"== {time.time() - t0:.0f} s; FACTS: {json.dumps(FACTS, sort_keys=True)}")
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

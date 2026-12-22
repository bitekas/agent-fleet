#!/usr/bin/env python3
"""Offline test for agent-daemons.py.

Run:  python3 systemd/agent-daemons.test.py

Nothing here reaches a real unit, log, cursor, process or host setting:
  - systemctl is a FAKE written into a temp directory (AGENT_DAEMONS_SYSTEMCTL)
    that answers from a JSON file and records every call; no unit is rendered
    into the real user unit directory, linked, enabled or started;
  - the agents root is a temp tree, named by a temp host settings file
    (FLEET_HOST_CONFIG), and HOME is a temp directory;
  - /proc is a fake tree (AGENT_DAEMONS_PROC) holding the processes `refresh`
    inspects;
  - the transport registry is the fixture descriptors in
    tests/fixtures/systemd/transports/ (FLEET_TRANSPORTS_DIR): a working Slack
    descriptor with the contract's values and a placeholder Discord one;
  - launchctl, in section LD, is tests/fixtures/launchd/fake-launchctl
    (FLEET_LAUNCHCTL), pinned to a capture of the real one's output.
The one exception is section LIVE, which runs in a macOS CI job only
(sys.platform darwin and GITHUB_ACTIONS=true), on the repository owner's own
runner: it bootstraps one temporary LaunchAgent, labelled
com.agent-fleet-test.smoke<pid>.sched.smoke, in the runner user's gui domain,
from a plist under a temp directory, kills it, and boots it out; anywhere else
it prints NOT RUN. A runner whose user has no GUI login session (a LaunchDaemon
with a UserName: fleetlib.services.gui_session is False) has no domain LIVE can
bootstrap into, so there LIVE prints one line starting SKIPPED, naming the
missing session and what is not covered, and runs none of its checks; live_gate
decides, and its checks, run everywhere, fake the detector's answer. A run killed
before its finally (a cancelled or timed-out job)
leaves that job loaded, and its finally is the only one that names its pid, so
LIVE first boots out every com.agent-fleet-test.smoke* label the domain holds
(stale_smoke_labels, checked offline). With a GUI login session it never reports
a pass it did not reach: a bootstrap that fails is a failed check, not a skip.

Exit 0 every check passed; 1 a check failed (a failure is a finding whatever
the controls say); 3 NO VERDICT: no check failed, but a negative control did not
fail either, so at least one green is unproven and no pass is claimed.

NEGATIVE CONTROLS. Each check that pins a property this file exists for is run
a second time against a MUTANT of agent-daemons.py (or of a template) that
breaks exactly that property, and it must FAIL there:

  K  the follower saves the cursor before printing         kill-mid-delivery
  J  a transport's config file named <name>-watch, not      jobs derived from
     after its watch.job                                    the descriptors
  Q  jobs --json reports a log path the units do not       the job table fleet
     write                                                  reads
  P  the line prefix escaped together with its ' DM '      the priority regex
  F  the descriptor's follow_include not applied            follow's default filter
  X  refresh reads the job's own script path instead of     refresh reads the
     the process's cmdline                                  RUNNING script
  D  --dry-run ignored                                      dry run restarts nothing
  L  the unit file written through the existing path        render replaces a link
  T  RestartPreventExitStatus=0 deleted from the watch      rendered unit equals
     template                                               today's unit
  I  the scheduler template names the agents root as        ...and writes the literal
     %h/agents on one line                                  agents root where the host
                                                            unit has %h/agents
  O  the fixture's %h/agents de-identified to /srv/agents   ...and that %h-to-literal
     again (a mutant of the FIXTURE, not the subject)       change stays named, never
                                                            hidden by the reference
  A  the fleet tree found with abspath, not realpath        run through a link
  G  the systemd interpreter default changed                Linux units are v1.0.3's,
                                                            byte for byte
  E  `exec` imports fleetlib                                the shim runs with no lib/
  V  the unreadable macOS environment read as empty         refresh reads the launchd
                                                            job's definition
  B  PYTHONDONTWRITEBYTECODE deleted from the watch         no unit or plist writes
     template                                               bytecode into the checkout
  C  FLEET_HOST_CONFIG deleted from the refresh service     every systemd unit names
     template                                               the render's host settings
  R  a rise in launchd's `runs` after a check that saw the  the kickstart a GUARD alert
     unit stopped counted as a restart of its own           names reads as recovery
  S  that stopped mark dropped on every arm                 ...also across a re-arm
  W  every rise after a not-active check excused            a crash in launchd's
                                                            throttle is still alerted
  H  the refresh plist names no FLEET_HOST_CONFIG           the refresh job finds the
                                                            install under launchd's HOME
  N  refresh does not read the host settings first          no host.json is exit 3 and
                                                            one line, not a silent 0
  Y  render-units ignores --host-config                     every unit and plist names
                                                            the file install WRITES,
                                                            not the candidate it read
  Z  refresh does not ask whether the process writes to     refresh restarts a daemon
     the log (log_drift dropped)                            whose log was replaced
  U  the reader's inode comparison dropped                  ...and keeps one whose log
                                                            is appended to normally
  M  status does not count a DEAF job in its exit code      status names a daemon
                                                            writing to a replaced log
  SV the salvaged lines counted in the note but never       refresh appends what the
     written into the log                                   daemon wrote to the replaced
                                                            log, and the follower
                                                            delivers it once
  SA the boundary ignored, the whole replaced file          ...only what nobody has:
     salvaged                                               never a duplicate
  SC the follower keeps no record of the file it left      ...an empty new file falls
     at a replacement                                       back to the follower's place
  SH rewritten() without its unchanged-start-and-end rule   ...a rewrite that changes a
                                                            line's word count is still
                                                            recognised as one
  SW rewritten() without its word rule                      ...and so is one that edits
                                                            both ends of a line
  SD refresh's own lines kept in the comparison             ...a repeated salvage adds
                                                            only what is new since
  SI the reader's inode check dropped                       a name that now holds another
                                                            file is never read as the
                                                            daemon's
  SR1 the boundary's rule 1 (the new file's last line)      ...with the follower behind,
      dropped                                               the FILES give the boundary:
  SR2 rule 2 (a rewritten prefix) giving 0                  each rule measured, never
                                                            hidden by the follower's place
  SN the block appended with no newline before it           the block starts a line of
                                                            its own after a copy that
                                                            lost its last newline
  S1 <log>.1 the follower still names salvaged as if gone   a live rotation is drained by
                                                            the follower alone: no double
  SL refresh without its lock                               two refresh runs never salvage
                                                            the same lines twice
  SY the dry run takes the lock too                         ...a dry run takes none: it
                                                            writes nothing, and runs
                                                            while another refresh does
  SU a lock refresh cannot make stops the run               ...and a lock it cannot make
                                                            never leaves a deaf daemon deaf
  SX the word rule counting words, not the characters       rewritten() refuses a line
     they hold                                              that shares one short word
  SG the follower's record trusted whatever file its        an old record never meets a
     cursor names                                           reused inode number
  DK drain() passes no key                                  every line read from the log
                                                            reaches emit keyed (born,
                                                            gen, offset), DAEMON-REFRESH
                                                            and DAEMON-SALVAGE included
  DN the DAEMON-BACKLOG header given a key                  ...and a line the follower
                                                            makes itself with key None
  DE emit's key parameter under another name                the base emit is (line,
                                                            key=None), the signature a
                                                            delivering subclass overrides
  DG a truncation that does not raise gen                   gen rises at every start-over
  DR gen raised before the rotation drains .1               ...after the .1 drain, so the
                                                            old file's lines keep its gen
  DB the rotation's new cursor dict without born            born survives every start-over
  DL load() that does not complete a cursor without         a cursor written before born
     born/gen                                               and gen loads, and gains both
  DS born taken from the clock, not from saved_at           ...the same born on every load
                                                            until its next save
  DZ born 0 for a cursor with no saved_at                   ...or the clock when it has none
  DC a cursor that is JSON but no object taken as one       such a cursor is no cursor
  DU a start-over that keeps only born and gen              a restart whose start rotated
                                                            the log is still alerted
  GS the golden one line short                              follow's stdout is byte for
  GX the golden one line long                               byte the golden: exact, not a
                                                            prefix either way
  GE the base emit prints the key it is given               ...and the golden sees a key
                                                            that reaches the printed line
  DT the rotation's new cursor dict re-stamps born from     born survives a start-over by
     the clock                                              VALUE, not only by presence
  DW a born taken from the clock left unsaved until the     ...and a born from the clock
     next save                                              is on disk when load() returns

  Section OC, the opencode supervisor and opencode-facts (plan T5's items):
  OCL opencode_lib() with `import fleetlib.<module>`, a      both modes, run as units run
      local fleetlib: UnboundLocalError                     them, reach their own refusal
  OC1 FLEET_OPENCODE_SPEND_LIMITS never parsed              a refusal starts no server
  OC1L the follow lock not taken                            a held follow lock exits 1, no
                                                            server
  OC15 render()'s EnvironmentFault exited 2                 a host fault is exit 3, not 2
  OC3 the server env built on the supervisor's own          the server env is exactly step
                                                            4's: SECRET_PROBE never in it
  OC4 the session check's output not appended               BOOT ends with NOTICE-X
  OC9 the output not redacted                               the password reads <redacted>
  OC16 the password file read raw (newline kept)            the stub, accepting only the
                                                            literal, gets BOOT
  OC11 the variant never passed to render()                 variant high reaches render()
  OC5 a 503 line counted as delivered                       the cursor waits for the post
  OC8T the server not sent SIGTERM                          a stop signals the server
  OC8E the loop's exception not caught                      a bridge bug keeps the server
  OC8D a dead server not noticed                            the stub's death is exit 1
  OC2 the password file created 644                         it is created 600
  OC12 / OC12D each model reading read once                 readings polled to the deadline,
                                                            refused at it, not before
  OC12M the session never moved to the pin                  one POST .../model, start goes on
  OC12S the re-read session not compared                    a sticky old model is exit 2
  OC12V a variant "default" read as a variant               R8: "default" is no variant
  OC12F the readings not compared in opencode-facts         a mismatched default is a problem
  OC6 a line posted resume:true under a hold                the provider hold holds lines
  OCT5V secret_set() without the credential values          an echoed key reads <redacted>
                                                            (plan T5a's items, T5a-n)
  OCT5N redact() without the CR/LF step                     a newline cannot forge a line
  OCT5O CR/LF escaped before the secrets are replaced       a secret holding a newline is
                                                            still found whole
  OCT5S the 8-character threshold dropped                   a short value is left alone
  OCT5I opencode_home.one_line() without the escaping       ...and redact() escapes through
        (a copy of lib/ carries this mutant)                it (plan T5a part 3, T5a-P3-n)
  OCT5P the supervisor's password-mode check removed        a 644 password file is exit 2
  OCT5C the supervisor's credential-mode check removed      a 644 credential file is exit 2
                                                            and says the key is replaced
  OCT5G opencode_home._log() without one_line()             a charter or skill name holding
        (a copy of lib/ carries this mutant)                a newline forges no line
  OCT5F the provider.auth-only failed-turn rule             a rate-limit turn is a problem
  OCT5H the failed-turn problem added under a hold          a hold's problem stands alone
  OCT5E / OCT5K the idle's error, or its type, read         an error of another shape never
        whatever its shape                                  crashes opencode-facts
  OCT5D database_bytes from the database file alone         the -wal file is counted
  OCT5R opencode-facts printed without replace_secrets()    an echoed key reads <redacted>
                                                            in last_error and problem
                                                            (plan T5a part 2, T5a-P2-n)
  OCT5W secret_set() without the credential values, as      ...and facts builds its set
        opencode-facts reads it                             with the supervisor's function
  OCT5J each secret looked for as written, not as JSON      a value holding a quote is
        writes it                                           still found in the JSON text
  OCT5Q credential_pairs() without the quote rule           a quoted value is redacted too
        (a copy of lib/ carries this mutant)
  OCT5U the unreadable-file fallback removed                no message is printed when
                                                            the credential file cannot
                                                            be read
  OC17F a first run marked by bridge.json's absence         the key's absence marks it
  OC17S a record marked seen whatever its post did          a 503 notice is posted again
  OC13L / OC10 the session list never read                  a child's cost is counted
  OC13R the root never read by id                           a root off the list still counts
  OC13O the list reading processed after the id one         a stale list never wins a pass
  OC13F `last` kept at the higher reading                   a fall then a rise adds the rise
  OC13E session entries kept 36 days                        dropped at 35, kept at 34
  OC13W the week starting on the month's first day          ISO weeks across a year end
  OC14H the provider hold's clearing clears the spend       the two holds are two fields
        hold too
  OC14T total summed like a calendar window                 a total limit never lifts by time
  OC14B the spend notices resume:true whatever the          3.3's table under both holds
        provider hold

Section 11b is the one that runs a REAL process: a child writing to its log,
which the test then replaces the way `sed -i` does (a new file renamed over the
path). Only a real descriptor shows a deleted inode; a fake /proc of symlinks
follows the path to the new file and cannot. On Linux the child's fds are read
through the fake /proc (its `fd` entry links to the real /proc/<pid>/fd), so
the subject runs exactly as `refresh` does; macOS has no /proc, so there the
platform's own reader (lsof) is driven on the same child and the refresh run
prints NOT RUN. Both platforms also run lsof's parser on a real lsof's output.
Section 11c runs real processes too: a child that writes the lines the test
sends it, a REAL `sed -i` over its log, more lines that reach only the deleted
file, then refresh and real follower passes; each case states exactly which
lines must come back, once. Its refresh runs are Linux-only for the same
reason; its reader checks run on both platforms.
Section OC runs real processes too, on both platforms: `agent-daemons.py
opencode` and `opencode-facts`, each through the script's own entry point (a
subprocess, as a unit runs it), against OC_STUB, a Python stand-in for `opencode
serve` on a loopback port; never a real opencode and never a model. Every
supervisor runs in a process group of its own, which the section's finally
kills by that group's id.

A check that passes against its mutant cannot see the defect it is there for,
so every green it reports is decoration: the run then ends NO VERDICT (exit 3)
instead of reporting a pass. Deleting a control() call turns its check back into
one that cannot fail for its reason; the list above is what each one is for.
A control that cannot be BUILT, because the text it
mutates no longer occurs exactly once, is NO VERDICT too: re-point the control
at the new text, never delete it.
"""

import datetime
import difflib
import fcntl
import importlib.util
import inspect
import io
import json
import os
import plistlib
import re
import select
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.parse

sys.dont_write_bytecode = True     # importing the subject must leave nothing in the repo

HERE = os.path.dirname(os.path.realpath(__file__))
FLEET = os.path.dirname(HERE)
SCRIPT = os.path.join(HERE, "agent-daemons.py")
FIX = os.path.join(FLEET, "tests", "fixtures", "systemd")
REGISTRY = os.path.join(FIX, "transports")
TEMPLATES = ("agent-sched@.service.in", "agent-watch@.service.in",
             "agent-daemons-refresh.service.in", "agent-daemons-refresh.timer",
             "agent-sched.plist.in", "agent-watch.plist.in", "agent-daemons-refresh.plist.in")
SLACK_PRIORITY = r"^(SCHED due|SCHED alert|SLACK DM |DAEMON-)"
_failures, _no_verdict = [], []


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" - {detail}" if detail and not cond else ""))
    if not cond:
        _failures.append(name)


def control(name, subject, probe):
    """`probe(subject)` must be False: the check fails against the mutant."""
    if subject is None:
        print(f"[NO VERDICT] CONTROL {name}: the mutant could not be built")
        _no_verdict.append(name)
    elif probe(subject):
        print(f"[NO VERDICT] CONTROL {name}: the check PASSED against a subject that breaks it")
        _no_verdict.append(name)
    else:
        print(f"[PASS] CONTROL {name}: the check fails against the mutant")


TMP = tempfile.mkdtemp(prefix="agent-daemons-test-")
ROOT = os.path.join(TMP, "agents")
HOST = os.path.join(TMP, "host.json")
FAKE = os.path.join(TMP, "systemctl")
STATE = os.path.join(TMP, "units.json")
CALLS = os.path.join(TMP, "calls.log")
PROC = os.path.join(TMP, "proc")
UNITDIR = os.path.join(TMP, "home", ".config", "systemd", "user")

with open(HOST, "w") as f:
    json.dump({"schema": 1, "agents_root": ROOT, "fleet_checkout": FLEET,
               "claims_dir": os.path.join(TMP, "claims")}, f)

with open(FAKE, "w") as f:
    f.write(r'''#!/usr/bin/env python3
import fnmatch, json, os, sys
state_p, calls_p = os.environ["FAKE_STATE"], os.environ["FAKE_CALLS"]
args = sys.argv[1:]
with open(calls_p, "a") as f:
    f.write(" ".join(args) + "\n")
if args and args[0] == "--user":
    args = args[1:]
try:
    state = json.load(open(state_p))
except (OSError, ValueError):
    state = {}
if args[:1] == ["show"]:
    u = state.get(args[1], {"LoadState": "not-found", "ActiveState": "inactive",
                            "SubState": "dead", "Result": "success", "NRestarts": "0",
                            "MainPID": "0"})
    props = [args[i + 1] for i, a in enumerate(args) if a == "-p"]
    for p in props:
        print(f"{p}={u.get(p, '')}")
elif args[:1] == ["list-units"]:
    pats = [a for a in args[1:] if not a.startswith("-")]
    for name in state:
        if any(fnmatch.fnmatch(name, p) for p in pats):
            print(f"{name} loaded active running x")
elif args[:1] == ["restart"]:
    state.setdefault(args[1], {})["NRestarts"] = "0"
    json.dump(state, open(state_p, "w"))
''')
os.chmod(FAKE, 0o755)


def set_units(d):
    with open(STATE, "w") as f:
        json.dump(d, f)


def calls():
    try:
        return open(CALLS).read().splitlines()
    except FileNotFoundError:
        return []


# The test's environment, and nothing inherited that could point the subject at
# a real host: every AGENT_DAEMONS_* and FLEET_* variable of the caller is dropped
# but FLEET_OPENCODE_TEST_UNCHECKED_LISTENER, which names no host: run-all.sh sets
# it off Linux, where fleetlib.opencode's Client refuses every request without it.
# Sections 1-13 test the systemd backend, forced, so they run unchanged on macOS;
# section LD below runs the same subject under launchd with the fake launchctl.
# XDG_CONFIG_HOME is dropped with the fleet's own variables: the user unit
# directory is $XDG_CONFIG_HOME/systemd/user when it is set (a CI runner sets
# it), and an inherited one would point the subject at a real directory.
ENV = {k: v for k, v in os.environ.items()
       if not k.startswith(("AGENT_DAEMONS_", "FLEET_")) and k != "XDG_CONFIG_HOME"}
ENV.update({"FLEET_HOST_CONFIG": HOST, "FLEET_TRANSPORTS_DIR": REGISTRY,
            "AGENT_DAEMONS_SYSTEMCTL": FAKE, "AGENT_DAEMONS_PROC": PROC,
            "FLEET_SERVICE_BACKEND": "systemd",
            "FAKE_STATE": STATE, "FAKE_CALLS": CALLS, "HOME": os.path.join(TMP, "home")})
ENV.update({k: os.environ[k] for k in ("FLEET_OPENCODE_TEST_UNCHECKED_LISTENER",) if k in os.environ})
for k in [k for k in os.environ if k.startswith(("AGENT_DAEMONS_", "FLEET_")) or k == "XDG_CONFIG_HOME"]:
    del os.environ[k]
os.environ.update({k: ENV[k] for k in ("FLEET_HOST_CONFIG", "FLEET_TRANSPORTS_DIR",
                                       "AGENT_DAEMONS_SYSTEMCTL", "AGENT_DAEMONS_PROC",
                                       "FLEET_SERVICE_BACKEND", "FAKE_STATE", "FAKE_CALLS")})

_n = [0]


def fresh(name, base=None):
    """A path no other call has returned: <base or TMP>/<name><n>."""
    _n[0] += 1
    return os.path.join(base or TMP, f"{name}{_n[0]}")


def load(path, name=None):
    spec = importlib.util.spec_from_file_location(name or os.path.basename(fresh("mod")), path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def tree(script_text=None, template_edits=None):
    """A throwaway fleet tree: systemd/ holding the subject (or `script_text`) and
    the templates (with `template_edits` applied), lib/ linked to the real library.
    None when an edit's text does not occur exactly once."""
    d = fresh("tree")
    os.makedirs(os.path.join(d, "systemd"))
    os.symlink(os.path.join(FLEET, "lib"), os.path.join(d, "lib"))
    for t in TEMPLATES:
        text = open(os.path.join(HERE, t)).read()
        for old, new in (template_edits or {}).get(t, ()):
            if text.count(old) != 1:
                return None
            text = text.replace(old, new)
        with open(os.path.join(d, "systemd", t), "w") as f:
            f.write(text)
    p = os.path.join(d, "systemd", "agent-daemons.py")
    with open(p, "w") as f:
        f.write(open(SCRIPT).read() if script_text is None else script_text)
    return p


def mutant(old, new):
    src = open(SCRIPT).read()
    return tree(src.replace(old, new)) if src.count(old) == 1 else None


def run(script, *args, env=None):
    return subprocess.run([sys.executable, script, *args], capture_output=True, text=True,
                          env=env or ENV)


ad = load(SCRIPT, "agent_daemons")
LOG = os.path.join(ROOT, "fake", "state", "daemons", "sched.log")
AGENT = "fake"
# Unit names are built, never written as literals: `<job>@<agent>.service` has the
# shape of an e-mail address, which the commit gate's public patterns refuse.
UNIT = f"agent-sched@{AGENT}.service"
WUNIT = f"agent-slack-watch@{AGENT}.service"
ACTIVE = {"LoadState": "loaded", "ActiveState": "active", "SubState": "running",
          "Result": "success", "NRestarts": "0"}
os.makedirs(os.path.dirname(LOG))
os.makedirs(os.path.join(ROOT, "fake", "product", ".claude"))
with open(os.path.join(ROOT, "fake", "product", ".claude", "fleet.json"), "w") as f:
    f.write("{}\n")                 # render-units finds the install checkout by this file
set_units({UNIT: dict(ACTIVE)})


def append(text, path=LOG):
    with open(path, "a") as f:
        f.write(text)


def follow_once(*extra, log=LOG, script=SCRIPT, job="sched", env=None):
    """One follower PROCESS: load cursor, deliver, one unit check, exit. A fresh
    process per call is the restart the cursor has to survive."""
    r = run(script, "follow", "fake", job, "--once", "--log", log, "--unit", UNIT, *extra,
            env=env)
    return r.stdout.splitlines(), r


# === 1. first run starts at the end ==========================================
print("--- 1. no cursor: start at end of file ---")
append("old 1\nold 2\nold 3\n")
out, _ = follow_once()
check("a first run with no cursor prints nothing that was already there", out == [], str(out))
check("...and leaves a cursor beside the log", os.path.exists(LOG + ".cursor"))

# === 2. resume across a restart ==============================================
print("--- 2. resume across follower restarts ---")
append("a\nb\n")
out1, _ = follow_once()
append("c\n")
out2, _ = follow_once()
out3, _ = follow_once()
check("lines written while no follower ran are delivered on the next run",
      out1 == ["a", "b"], str(out1))
check("a restart delivers only what is new - nothing doubled", out2 == ["c"], str(out2))
check("a run with nothing new prints nothing", out3 == [], str(out3))

# === 3. partial line =========================================================
print("--- 3. a partial line waits until it is complete ---")
append("SCHED due [tsk_1] run=1 half")
out, _ = follow_once()
check("a line with no newline yet is NOT printed", out == [], str(out))
append(" and the rest\n")
out, _ = follow_once()
check("...and is printed once, whole, when it completes",
      out == ["SCHED due [tsk_1] run=1 half and the rest"], str(out))

# === 4. truncation ===========================================================
print("--- 4. truncation ---")
with open(LOG, "w") as f:
    f.write("x1\n")
out, _ = follow_once()
check("a log shorter than the cursor is announced in ONE line and read from 0",
      len(out) == 2 and out[0].startswith("DAEMON-FOLLOW") and "truncated" in out[0]
      and out[1] == "x1", str(out))

# === 5. rotation =============================================================
print("--- 5. rotation ---")
append("before-rotate\n")
subprocess.run([sys.executable, SCRIPT, "rotate", LOG, "--max-bytes", "1"], env=ENV, check=True)
check("rotate moves an oversized log to .1", os.path.exists(LOG + ".1") and not os.path.exists(LOG))
append("after-rotate\n")
out, _ = follow_once()
check("an undelivered tail in .1 is drained before the new file, with no notice",
      out == ["before-rotate", "after-rotate"], str(out))
subprocess.run([sys.executable, SCRIPT, "rotate", LOG, "--max-bytes", "10000"], env=ENV, check=True)
check("rotate leaves a small log alone", os.path.exists(LOG))
append("lost-with-old\n")
os.replace(LOG, LOG + ".gone")
append("fresh\n")
out, _ = follow_once()
check("a replaced log whose old file is gone is announced once and read from 0",
      len(out) == 2 and out[0].startswith("DAEMON-FOLLOW") and "replaced" in out[0]
      and out[1] == "fresh", str(out))
# rotate is every unit's ExecStartPre: it must work with no host settings and no
# transport registry, or a broken fleet install keeps every daemon from starting.
broken = {**ENV, "FLEET_HOST_CONFIG": os.path.join(TMP, "absent.json"),
          "FLEET_TRANSPORTS_DIR": os.path.join(TMP, "absent-registry")}
big = os.path.join(TMP, "rotate-alone.log")
append("x" * 100 + "\n", path=big)
r = run(SCRIPT, "rotate", big, "--max-bytes", "10", env=broken)
check("rotate works with no host settings and no transport registry",
      r.returncode == 0 and os.path.exists(big + ".1"), r.stderr)
r = run(SCRIPT, "follow", "fake", "sched", "--once", env=broken)
check("...where follow, which needs both, exits 3 naming `fleet install` "
      "(control: that environment really is broken)",
      r.returncode == 3 and "fleet install" in r.stderr, f"{r.returncode} {r.stderr}")

# === 6. backlog cap ==========================================================
print("--- 6. a long gap is condensed, not dumped ---")
lines = [f"SLACK #general message [ts {i}] chatter {i}" for i in range(100)]
lines[5] = "SCHED due [tsk_old] run=9 the one that matters"
lines[50] = "SLACK DM message [ts 50] U1: are you there"
append("\n".join(lines) + "\n")
out, _ = follow_once("--replay-max", "10")
check("a backlog over --replay-max prints a header plus exactly M lines",
      len(out) == 11 and out[0].startswith("DAEMON-BACKLOG") and "100 lines since" in out[0],
      f"{len(out)} lines, first={out[:1]}")
check("the due line and the DM survive the cap (the default --priority)",
      lines[5] in out and lines[50] in out, str(out))
check("the rest are the NEWEST lines, in log order",
      out[3:] == lines[92:], str(out[3:]))
check("the header says where the dropped lines are", LOG in out[0], out[0])
out, _ = follow_once()
check("the condensed backlog is consumed - the next run prints nothing", out == [], str(out))

# === 7. filters ==============================================================
print("--- 7. include / exclude ---")
append("SLACK DM keep\nWATCH-INFO retired DM DEXAMPLE1 noise\nSLACK #c keep2\n")
out, _ = follow_once("--exclude", r"retired DM DEXAMPLE1")
check("--exclude drops the matching line and keeps the rest",
      out == ["SLACK DM keep", "SLACK #c keep2"], str(out))
append("SCHED-INFO tick\nSCHED due [t] x\n")
out, _ = follow_once("--include", r"^SCHED due")
check("--include prints only matching lines", out == ["SCHED due [t] x"], str(out))
out, _ = follow_once()
check("filtered lines are consumed, not re-offered", out == [], str(out))

# === 8. unit checks ==========================================================
print("--- 8. unit checks ---")
out, _ = follow_once()
check("an active unit with no new restarts prints nothing", out == [], str(out))
set_units({UNIT: {**ACTIVE, "NRestarts": "2"}})
out, _ = follow_once()
check("a restart count that rose gives ONE alert",
      len(out) == 1 and out[0].startswith("DAEMON-ALERT") and "2 time(s)" in out[0], str(out))
out, _ = follow_once()
check("...and no second alert for the same count", out == [], str(out))
set_units({UNIT: {"LoadState": "loaded", "ActiveState": "inactive", "SubState": "dead",
                  "Result": "success", "NRestarts": "0"}})
out, _ = follow_once()
check("a unit that is down is alerted on arm, naming the GUARD case",
      len(out) == 1 and out[0].startswith("DAEMON-ALERT") and "GUARD" in out[0], str(out))
f = ad.Follower(LOG, UNIT, out=io.StringIO())
f.load()
f.cur.pop("was_active", None)      # what run() does on every arm
f.check_unit(time.time())          # the arm's first check, then a minute later, still down
f.check_unit(time.time() + 60)
check("a follower that already alerted stays quiet while the unit stays down",
      f.out.getvalue().count("DAEMON-ALERT") == 1, f.out.getvalue())
f.check_unit(time.time() + ad.REALERT_SECS + 61)
check("...and re-announces it once the re-alert interval has passed",
      f.out.getvalue().count("DAEMON-ALERT") == 2, f.out.getvalue())
set_units({UNIT: dict(ACTIVE)})
f.check_unit(time.time() + ad.REALERT_SECS + 120)
check("recovery prints one DAEMON-OK", "DAEMON-OK" in f.out.getvalue(), f.out.getvalue())
set_units({})
out, _ = follow_once()
check("a unit that is not installed says so",
      len(out) == 1 and "not installed" in out[0], str(out))
set_units({UNIT: dict(ACTIVE)})

# === 9. killed mid-delivery, and its negative control (K) ====================
print("--- 9. killed mid-delivery: repeat, never lose ---")


class DiesAfter(io.StringIO):
    def __init__(self, n):
        super().__init__()
        self.n = n

    def write(self, s):
        if self.getvalue().count("\n") >= self.n:
            raise BrokenPipeError(32, "Broken pipe")
        return super().write(s)


def kill_case(mod):
    """Deliver l1..l4 to a reader that dies after two lines, then restart. The
    union of what the reader saw must be l1..l4: nothing missing."""
    log = fresh("kill-", os.path.join(ROOT, "fake", "state", "daemons")) + ".log"
    open(log, "w").close()
    f0 = mod.Follower(log, UNIT, out=io.StringIO()); f0.load()
    append("l1\nl2\nl3\nl4\n", path=log)
    dead = DiesAfter(2)
    f1 = mod.Follower(log, UNIT, out=dead); f1.load()
    try:
        f1.poll_log()
    except BrokenPipeError:
        pass
    f2 = mod.Follower(log, UNIT, out=io.StringIO()); f2.load()
    f2.poll_log()
    return dead.getvalue().splitlines() + f2.out.getvalue().splitlines()


seen = kill_case(ad)
check("a reader killed after two lines: the restart delivers the rest, nothing lost",
      [l for l in ["l1", "l2", "l3", "l4"] if l not in seen] == [], str(seen))
check("...and nothing the dead reader already printed is repeated",
      seen == ["l1", "l2", "l3", "l4"], str(seen))
control("K: a follower that saves the cursor before printing LOSES a line",
        mutant('            self.emit(text, key=(self.cur["born"], self.cur["gen"], pos))\n'
               '            self.cur["offset"] = pos\n            self.save()\n',
               '            self.cur["offset"] = pos\n            self.save()\n'
               '            self.emit(text, key=(self.cur["born"], self.cur["gen"], pos))\n'),
        lambda s: [l for l in ["l1", "l2", "l3", "l4"] if l not in kill_case(load(s))] == [])

# === 9b. the follower ends itself before the Monitor's kill ==================
print("--- 9b. self-stop before the harness kill ---")
blog = os.path.join(ROOT, "fake", "state", "daemons", "bound.log")
open(blog, "w").close()
follow_once(log=blog)                                   # cursor at the (empty) end
p = subprocess.Popen([sys.executable, SCRIPT, "follow", "fake", "sched", "--log", blog,
                      "--unit", UNIT, "--max-secs", "1.5", "--poll-secs", "0.1",
                      "--check-secs", "999"],
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=ENV)
time.sleep(0.5)
append("before-stop\n", path=blog)
try:
    bout, _ = p.communicate(timeout=10)
    brc = p.returncode
except subprocess.TimeoutExpired:
    p.kill(); bout, brc = p.communicate()[0], "timeout"
blines = bout.splitlines()
check("a follower past --max-secs exits on its own with 0", brc == 0, str(brc))
check("...having delivered the line written before it stopped",
      "before-stop" in blines, str(blines))
check("...and its LAST line says it stopped and to re-arm",
      bool(blines) and blines[-1].startswith("DAEMON-FOLLOW follow fake sched: stopping")
      and "re-arm" in blines[-1], str(blines))
append("after-stop\n", path=blog)
nout, _ = follow_once(log=blog)
check("a line written after the self-stop is delivered by the next arm",
      "after-stop" in nout and "before-stop" not in nout, str(nout))
p = subprocess.Popen([sys.executable, SCRIPT, "follow", "fake", "sched", "--log", blog,
                      "--unit", UNIT, "--max-secs", "0", "--poll-secs", "0.1",
                      "--check-secs", "999"],
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=ENV)
try:
    p.wait(timeout=3); still = False
except subprocess.TimeoutExpired:
    still = True
p.kill(); p.communicate()
check("--max-secs 0 never self-stops (control: the bound is what ended the first one)", still)

# === 10. one follower per log ================================================
print("--- 10. duplicate follower ---")
p = subprocess.Popen([sys.executable, SCRIPT, "follow", "fake", "sched", "--log", LOG,
                      "--unit", UNIT, "--check-secs", "3600"],
                     stdout=subprocess.PIPE, text=True, env=ENV)
time.sleep(0.6)
append("live line\n")
ready, _, _ = select.select([p.stdout], [], [], 5)
live = p.stdout.readline().strip() if ready else None
check("a running follower delivers a line appended while it runs, within its poll",
      live == "live line", repr(live))
out, r = follow_once()
p.terminate(); p.wait()
check("a second follower on the same log exits 0 with one DAEMON-FOLLOW line",
      r.returncode == 0 and len(out) == 1 and "another follower" in out[0], str(out))

# === 10b. where the agents root comes from ===================================
print("--- 10b. the agents root: host.json, or AGENT_DAEMONS_ROOT ---")
alt = os.path.join(TMP, "alt-root")
run(SCRIPT, "follow", "rootcheck", "sched", "--once", "--unit", UNIT)
check("with no override the log lives under host.json's agents_root",
      os.path.exists(os.path.join(ROOT, "rootcheck", "state", "daemons", "sched.log.cursor")))
run(SCRIPT, "follow", "rootcheck2", "sched", "--once", "--unit", UNIT,
    env={**ENV, "AGENT_DAEMONS_ROOT": alt})
check("...and AGENT_DAEMONS_ROOT overrides it (and only it is written)",
      os.path.exists(os.path.join(alt, "rootcheck2", "state", "daemons", "sched.log.cursor"))
      and not os.path.exists(os.path.join(ROOT, "rootcheck2")))

# === 10c. the delivery key ===================================================
# emit(line, key) gets (born, gen, offset) for a line read from the log and None
# for a line the follower makes itself; a subclass that delivers elsewhere (the
# opencode bridge) names the line by it. Every expected offset is the file's size
# right after the test wrote that line, measured from the file, never computed the
# way the subject computes it.
print("--- 10c. the delivery key: emit(line, key), the cursor's born and gen ---")
KUNIT = "keyed.service"          # no @ (see UNIT); the fake systemctl answers for it
OLD_SAVED_AT = 1000000000.75     # 2001: a `born` taken from the clock, not from this, differs
B_OLD = 1000000000               # int(OLD_SAVED_AT): the .75 tells int() from round()
DOWN = {"LoadState": "loaded", "ActiveState": "failed", "SubState": "failed",
        "Result": "exit-code", "NRestarts": "0"}


def add(path, *lines):
    """Append each line to `path`; [(line, the file's size right after it)]."""
    out = []
    for ln in lines:
        with open(path, "ab") as f:
            f.write(ln.encode() + b"\n")
        out.append((ln, os.path.getsize(path)))
    return out


def keyed(pairs, born, gen):
    return [(ln, (born, gen, end)) for ln, end in pairs]


def recorder(mod):
    """A subclass of `mod`'s Follower that records every emit(line, key), as a
    delivering subclass receives it, and passes it on to the base."""
    class Recorder(mod.Follower):
        got = None

        def emit(self, line, key=None):
            self.got.append((line, key))
            super().emit(line, key)
    return Recorder


def same(got, want):
    """A line the follower makes itself is wanted by its first word, with key None
    (its text is 10d's business); a log line in full, with its key."""
    return (isinstance(got, list) and len(got) == len(want)
            and all(gk == wk and (gl == wl or (wk is None and gl.split(" ", 1)[0] == wl))
                    for (gl, gk), (wl, wk) in zip(got, want)))


def key_case(mod):
    """One follower of `mod`'s through every path that reaches emit(), in order.
    Its cursor starts as an old one (no born, no gen) on a log that does not exist
    yet. Returns ({step: (got, want)}, the cursor file's (born, gen) at the end); a
    step that raised has the exception as its `got`, and the later steps are not run."""
    d = fresh("keyed")
    os.makedirs(d)
    log = os.path.join(d, "sched.log")
    with open(log + ".cursor", "w") as fh:
        json.dump({"ino": None, "offset": 0, "saved_at": OLD_SAVED_AT}, fh)
    f = recorder(mod)(log, KUNIT, priority=SLACK_PRIORITY, replay_max=4, out=io.StringIO())

    def appear():
        f.load()
        # refresh's order: the salvage header, what it salvaged, then its own line
        w = add(log, "first line",
                "DAEMON-SALVAGE 1 line(s) the daemon wrote to the replaced log x before this restart",
                "a salvaged line", "DAEMON-REFRESH restarting x: a reason; salvage: 1 line(s)")
        f.poll_log()
        return keyed(w, B_OLD, 1)

    def backlog():
        w = add(log, "chatter 0", "SCHED due [t] run=1 the one kept first", "chatter 1",
                "chatter 2", "chatter 3", "chatter 4")
        f.poll_log()                 # 6 lines over replay_max 4: the due line, the newest three
        return [("DAEMON-BACKLOG", None)] + keyed([w[1], w[3], w[4], w[5]], B_OLD, 1)

    def truncate():
        open(log, "w").close()
        w = add(log, "after the truncation")
        f.poll_log()
        return [("DAEMON-FOLLOW", None)] + keyed(w, B_OLD, 2)

    def rotate():
        old = add(log, "the last line of the old file")
        os.replace(log, log + ".1")
        new = add(log, "the first line of the new file")
        f.poll_log()
        return keyed(old, B_OLD, 2) + keyed(new, B_OLD, 3)

    def replace():
        add(log, "a line in a file that goes away")
        os.replace(log, log + ".gone")
        w = add(log, "the first line after the replacement")
        f.poll_log()
        return [("DAEMON-FOLLOW", None)] + keyed(w, B_OLD, 4)

    def unit(state, first=False):
        def act():
            set_units({UNIT: dict(ACTIVE), KUNIT: state})
            if first:
                f.cur.pop("was_active", None)
            f.check_unit(time.time())
            return [("DAEMON-OK" if state is ACTIVE else "DAEMON-ALERT", None)]
        return act

    def stop():
        f.max_secs, f.check_secs, f.poll_secs = 0.05, 999, 0.01
        f.run()
        return [("DAEMON-FOLLOW", None)]

    steps = {}
    for name, act in (("appear", appear), ("backlog", backlog), ("truncate", truncate),
                      ("rotate", rotate), ("replace", replace),
                      ("down", unit(DOWN, first=True)), ("up", unit(ACTIVE)),
                      ("restarted", unit({**ACTIVE, "NRestarts": "2"})), ("stop", stop)):
        f.got = []
        try:
            want = act()
        except Exception as e:  # noqa: BLE001 - a mutant may raise anything; it is the finding
            steps[name] = (f"{type(e).__name__}: {e}", None)
            break
        steps[name] = (f.got, want)
    set_units({UNIT: dict(ACTIVE)})
    try:
        with open(log + ".cursor") as fh:
            c = json.load(fh)
        final = (c.get("born"), c.get("gen"))
    except (OSError, ValueError) as e:
        final = repr(e)
    return steps, final


def step_ok(case, name):
    got, want = case[0].get(name, ("not reached", None))
    return want is not None and same(got, want)


def step_detail(case, name):
    got, want = case[0].get(name, ("not reached", None))
    return f"got {got!r}; want {want!r}"


KEYS = key_case(ad)
for _name, _claim in (
        ("appear", "the log's first appearance raises gen 0 -> 1, born comes from the old cursor's "
                   "saved_at, and every line read from the log is keyed (born, gen, the offset "
                   "just past it), DAEMON-SALVAGE and DAEMON-REFRESH like any other"),
        ("backlog", "a backlog: DAEMON-BACKLOG gets key None, each kept line its own offset"),
        ("truncate", "a truncation: DAEMON-FOLLOW gets key None, and gen rises to 2"),
        ("rotate", "a rotation: the .1 drain keys the old file's line with the OLD gen (2), "
                   "the new file's with gen 3"),
        ("replace", "a replacement whose old file is gone: DAEMON-FOLLOW gets key None, gen 4"),
        ("down", "DAEMON-ALERT (the unit is down) gets key None"),
        ("up", "DAEMON-OK gets key None"),
        ("restarted", "DAEMON-ALERT (restarted on its own) gets key None"),
        ("stop", "the self-stop's DAEMON-FOLLOW gets key None")):
    check(_claim, step_ok(KEYS, _name), step_detail(KEYS, _name))
check("the cursor file keeps born through all four start-overs and ends at gen 4",
      KEYS[1] == (B_OLD, 4), str(KEYS[1]))


def emit_signature_ok(mod):
    p = inspect.signature(mod.Follower.emit).parameters
    return list(p) == ["self", "line", "key"] and p["key"].default is None


check("the base emit takes (line, key=None): the signature a delivering subclass overrides",
      emit_signature_ok(ad))
control("DE: emit's key parameter under another name",
        # The base class's emit, by its docstring's first line: DeliveringFollower
        # overrides it with the same signature, so the def line alone occurs twice.
        mutant('def emit(self, line: str, key=None) -> None:\n        """Print, flush, THEN',
               'def emit(self, line: str, delivery=None) -> None:\n        """Print, flush, THEN'),
        lambda s: emit_signature_ok(load(s)))
control("DK: drain() passes no key",
        mutant('self.emit(text, key=(self.cur["born"], self.cur["gen"], pos))', "self.emit(text)"),
        lambda s: step_ok(key_case(load(s)), "appear"))
control("DN: the DAEMON-BACKLOG header given a key",
        mutant('from byte {start}")', 'from byte {start}", (0, 0, start))'),
        lambda s: step_ok(key_case(load(s)), "backlog"))
control("DG: a truncation that does not raise gen",
        mutant('            self.cur["offset"] = 0\n            self.cur |= self.carried()\n',
               '            self.cur["offset"] = 0\n'),
        lambda s: step_ok(key_case(load(s)), "truncate"))
control("DR: gen raised BEFORE the rotation drains .1",
        mutant('            if not self.drain(self.log + ".1", ino):\n',
               '            self.cur |= self.carried()\n'
               '            if not self.drain(self.log + ".1", ino):\n'),
        lambda s: step_ok(key_case(load(s)), "rotate"))
control("DB: the rotation's new cursor dict assigned without carrying born",
        mutant('"offset": self.cur["offset"]}} | self.carried()',
               '"offset": self.cur["offset"]}} | {"gen": self.cur["gen"] + 1}'),
        lambda s: (lambda c: step_ok(c, "rotate") and c[1] == (B_OLD, 4))(key_case(load(s))))
control("DT: the rotation's new cursor dict re-stamps born from the clock",
        mutant('"offset": self.cur["offset"]}} | self.carried()',
               '"offset": self.cur["offset"]}} | self.carried() | {"born": int(time.time())}'),
        lambda s: (lambda c: step_ok(c, "rotate") and c[1] == (B_OLD, 4))(key_case(load(s))))


def old_cursor_case(mod, cursor):
    """A log with one delivered line and `cursor` written beside it: what load()
    makes of it, whether load() rewrote the file, and the next save."""
    d = fresh("oldcur")
    os.makedirs(d)
    log = os.path.join(d, "sched.log")
    add(log, "delivered before")
    with open(log + ".cursor", "w") as fh:
        json.dump({"ino": os.stat(log).st_ino, "offset": os.path.getsize(log), **cursor}, fh)
    with open(log + ".cursor", "rb") as fh:
        before = fh.read()
    try:
        f = recorder(mod)(log, KUNIT, out=io.StringIO())
        f.got = []
        t0 = time.time()
        f.load()
        t1 = time.time()
        loaded = (f.cur.get("born"), f.cur.get("gen"))
        with open(log + ".cursor", "rb") as fh:
            after = fh.read()
        untouched = after == before
        at_load = (json.loads(after).get("born"), json.loads(after).get("gen"))
        w = add(log, "the next line")
        f.poll_log()
        with open(log + ".cursor") as fh:
            c = json.load(fh)
        return {"loaded": loaded, "untouched": untouched, "at_load": at_load,
                "saved": (c.get("born"), c.get("gen")),
                "got": f.got, "w": w, "clock": (int(t0), int(t1))}
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}


def old_cursor_ok(r):
    return (r.get("loaded") == (B_OLD, 0) and r.get("untouched") is True
            and r.get("saved") == (B_OLD, 0) and r.get("got") == keyed(r["w"], B_OLD, 0))


OLD = old_cursor_case(ad, {"saved_at": OLD_SAVED_AT})
check("a cursor without born/gen loads with born = int(saved_at) and gen 0, load() leaves the "
      "file as it was, the next save writes both, and its first line is keyed with them",
      old_cursor_ok(OLD), str(OLD))


def clock_born_ok(r):
    return ("error" not in r and r["clock"][0] <= r["loaded"][0] <= r["clock"][1]
            and r["saved"] == r["loaded"])


NOSAVE = old_cursor_case(ad, {})
check("...and one without saved_at either takes born from the clock",
      clock_born_ok(NOSAVE), str(NOSAVE))
control("DZ: born 0 for a cursor with no saved_at",
        mutant('int(self.cur.get("saved_at") or time.time())', 'int(self.cur.get("saved_at") or 0)'),
        lambda s: clock_born_ok(old_cursor_case(load(s), {})))
control("DL: load() that does not complete a cursor without born/gen",
        mutant('        self.cur.setdefault("born", int(self.cur.get("saved_at") or time.time()))\n'
               '        self.cur.setdefault("gen", 0)\n', ""),
        lambda s: old_cursor_ok(old_cursor_case(load(s), {"saved_at": OLD_SAVED_AT})))


def clock_born_saved(r):
    return "error" not in r and r["at_load"] == r["loaded"]


check("...and a born taken from the clock is on disk once load() returns, so the next load "
      "reads it instead of the clock again", clock_born_saved(NOSAVE), str(NOSAVE))
control("DW: a born taken from the clock left unsaved until the next save",
        mutant("        if fresh or not self.cur.get(\"saved_at\"):\n", "        if fresh:\n"),
        lambda s: clock_born_saved(old_cursor_case(load(s), {})))
control("DS: born taken from the clock instead of the cursor's saved_at",
        mutant('int(self.cur.get("saved_at") or time.time())', "int(time.time())"),
        lambda s: old_cursor_ok(old_cursor_case(load(s), {"saved_at": OLD_SAVED_AT})))

# The same through the follow mode itself, and a cursor that is JSON but no object.
olog = os.path.join(ROOT, "fake", "state", "daemons", "oldcur.log")
add(olog, "delivered before")
with open(olog + ".cursor", "w") as fh:
    json.dump({"ino": os.stat(olog).st_ino, "offset": os.path.getsize(olog),
               "saved_at": OLD_SAVED_AT}, fh)
add(olog, "after the upgrade")
out, r = follow_once(log=olog)
with open(olog + ".cursor") as fh:
    oc = json.load(fh)
check("follow with a cursor written before born/gen delivers the next line and saves both",
      r.returncode == 0 and out == ["after the upgrade"]
      and (oc.get("born"), oc.get("gen")) == (B_OLD, 0), f"{out} {oc} {r.stderr}")


def non_object_cursor(script):
    log = fresh("nonobj", os.path.join(ROOT, "fake", "state", "daemons")) + ".log"
    add(log, "there before the arm")
    with open(log + ".cursor", "w") as fh:
        fh.write("[]")
    out, r = follow_once(log=log, script=script)
    add(log, "after the arm")
    out2, r2 = follow_once(log=log, script=script)
    return r.returncode == 0 and out == [] and r2.returncode == 0 and out2 == ["after the arm"], \
        f"{r.returncode} {out} {r.stderr[-300:]} / {r2.returncode} {out2}"


ok, why = non_object_cursor(SCRIPT)
check("a cursor that is JSON but not an object is no cursor: the arm starts at the end, and "
      "the next one delivers what follows", ok, why)
control("DC: a cursor that is JSON but not an object taken as one",
        mutant("        if not isinstance(self.cur, dict):\n            self.cur = None\n", ""),
        lambda s: non_object_cursor(s)[0])


def restart_that_rotated(script):
    """Two follow arms: the first records the unit's restart count; between them
    the unit restarts and its start rotates the log (the real `rotate` mode, as
    ExecStartPre runs it). The second arm's output."""
    log = fresh("rotunit", os.path.join(ROOT, "fake", "state", "daemons")) + ".log"
    add(log, "x" * 50)
    try:
        follow_once(log=log, script=script)
        set_units({UNIT: {**ACTIVE, "NRestarts": "1"}})
        subprocess.run([sys.executable, script, "rotate", log, "--max-bytes", "10"], env=ENV,
                       check=True)
        add(log, "the restarted daemon's first line")
        out, r = follow_once(log=log, script=script)
        return out
    finally:
        set_units({UNIT: dict(ACTIVE)})


def restart_alerted(out):
    return (len(out) == 2 and out[0] == "the restarted daemon's first line"
            and out[1].startswith(f"DAEMON-ALERT {UNIT} restarted on its own 1 time(s)"))


ROT = restart_that_rotated(SCRIPT)
check("a start-over keeps the unit check's state: a restart whose start rotated the log is "
      "still alerted", restart_alerted(ROT), str(ROT))
control("DU: a start-over that keeps only born and gen",
        mutant('        kept = {k: v for k, v in self.cur.items() if k not in ("ino", "offset", "replaced")}\n'
               '        return kept | {"gen": self.cur["gen"] + 1}\n',
               '        return {"born": self.cur["born"], "gen": self.cur["gen"] + 1}\n'),
        lambda s: restart_alerted(restart_that_rotated(s)))

# === 10d. follow's stdout is byte for byte what it was ========================
# The delivery key must not change what the follow mode prints. GOLDEN is the
# follow mode's stdout over the arms below, captured from agent-daemons.py BEFORE
# the key existed; a change that alters a byte of it reds here. The arms reach every
# line a follow arm prints but DAEMON-OK, which takes two unit checks inside one
# arm (section LD's OK_LINE pins its text, 10c its key). Each step is
# a separate follower process (`follow --once` but for the self-stop), in a
# directory of its own and with a relative --log, so no temporary path reaches the
# output; the backlog's "since" is pinned by writing the cursor's saved_at. Each
# step's header carries the process's exit status. PYTHONUTF8 pins stdout's
# encoding: the replacement character of the invalid-UTF-8 line is the follower's
# output, the runner's locale is not.
print("--- 10d. follow's stdout, byte for byte the golden ---")
GUNIT = "golden.service"          # no @ (see UNIT)
GOLDEN_SAVED_AT = 1765000000.0    # 2025-12-06T05:46:40Z, printed by the backlog header
GOLDEN = (
    "=== first arm, no cursor (exit 0)\n"
    "=== lines, blank and whitespace lines dropped, a partial line held (exit 0)\n"
    "plain\n"
    "DAEMON-SALVAGE 1 line(s) the daemon wrote to the replaced log x before this restart\n"
    "salvaged\n"
    "DAEMON-REFRESH restarting x: why; salvage: 1 line(s)\n"
    "crlf\n"
    "bad � byte\n"
    "caf\xe9\n"
    "mid\rline\n"
    "=== the partial line completed (exit 0)\n"
    "partial done\n"
    "=== --include and --exclude (exit 0)\n"
    "SCHED due [t] x\n"
    "=== a backlog over --replay-max (exit 0)\n"
    "DAEMON-BACKLOG golden.service: 32 lines since 2025-12-06T05:46:40Z, showing the newest 5 "
    "(2 priority lines kept first); all 32 are in daemons/golden.log from byte 267\n"
    "SCHED due [t] the due line\n"
    "SLACK DM U1: a direct message\n"
    "SLACK #general chatter 27\n"
    "SLACK #general chatter 28\n"
    "SLACK #general chatter 29\n"
    "=== truncated (exit 0)\n"
    "DAEMON-FOLLOW daemons/golden.log is shorter than the saved position (3 < 1094): "
    "truncated; reading from the start\n"
    "t1\n"
    "=== rotated: .1 drained, then the new file (exit 0)\n"
    "before the rotation\n"
    "after the rotation\n"
    "=== replaced, the old file gone (exit 0)\n"
    "DAEMON-FOLLOW daemons/golden.log was replaced and the file the cursor named is gone; "
    "reading the new one from the start\n"
    "fresh\n"
    "=== restarted on its own (exit 0)\n"
    "DAEMON-ALERT golden.service restarted on its own 2 time(s) since the last check "
    "(active/running, result=success); the reason is in daemons/golden.log\n"
    "=== down after a clean exit (GUARD) (exit 0)\n"
    "DAEMON-ALERT golden.service is not active (inactive/dead, result=success) - a clean exit "
    "is a GUARD refusal (another copy holds the lock, or CLAUDE_CONFIG_DIR is not the owner); "
    "its line is in the log; fix that, then systemctl --user start golden.service\n"
    "=== not installed (exit 0)\n"
    "DAEMON-ALERT golden.service is not active (inactive/dead, result=success, "
    "load=not-found) - the unit is not installed (agent-daemons.py --install)\n"
    "=== self-stop (exit 0)\n"
    "before the self-stop\n"
    "DAEMON-FOLLOW follow fake sched: stopping after 1 s, before the Monitor's 30-minute "
    "kill; nothing undelivered is lost - re-arm the follower to keep receiving\n"
    "=== another follower holds the log (exit 0)\n"
    "DAEMON-FOLLOW another follower already delivers daemons/golden.log; not following\n"
)


def golden_run(script):
    d = fresh("golden")
    os.makedirs(os.path.join(d, "daemons"))
    rel = os.path.join("daemons", "golden.log")
    log = os.path.join(d, rel)
    env = {**ENV, "PYTHONUTF8": "1"}
    parts = []

    def arm(name, *extra, once=True):
        r = subprocess.run([sys.executable, script, "follow", "fake", "sched", "--log", rel,
                            "--unit", GUNIT, *(["--once"] if once else []), *extra],
                           cwd=d, env=env, capture_output=True)
        parts.append(f"=== {name} (exit {r.returncode})\n".encode() + r.stdout)

    def raw(data):
        with open(log, "ab") as f:
            f.write(data)

    set_units({UNIT: dict(ACTIVE), GUNIT: dict(ACTIVE)})
    raw(b"there before the first arm\n")
    arm("first arm, no cursor")
    raw(b"plain\nDAEMON-SALVAGE 1 line(s) the daemon wrote to the replaced log x before this "
        b"restart\nsalvaged\nDAEMON-REFRESH restarting x: why; salvage: 1 line(s)\ncrlf\r\n"
        b"bad \xff byte\ncaf\xc3\xa9\n\n   \nmid\rline\npartial")
    arm("lines, blank and whitespace lines dropped, a partial line held")
    raw(b" done\n")
    arm("the partial line completed")
    raw(b"SCHED-INFO tick\nSCHED due [t] x\nnoise\n")
    arm("--include and --exclude", "--include", "^SCHED", "--exclude", "INFO")
    raw(b"".join(b"SLACK #general chatter %d\n" % i for i in range(30))
        .replace(b"chatter 3\n", b"chatter 3\nSCHED due [t] the due line\n")
        .replace(b"chatter 9\n", b"chatter 9\nSLACK DM U1: a direct message\n"))
    with open(log + ".cursor") as f:
        c = json.load(f)
    c["saved_at"] = GOLDEN_SAVED_AT
    with open(log + ".cursor", "w") as f:
        json.dump(c, f)
    arm("a backlog over --replay-max", "--replay-max", "5")
    with open(log, "wb") as f:
        f.write(b"t1\n")
    arm("truncated")
    raw(b"before the rotation\n")
    subprocess.run([sys.executable, script, "rotate", rel, "--max-bytes", "1"], cwd=d, env=env,
                   check=True)
    raw(b"after the rotation\n")
    arm("rotated: .1 drained, then the new file")
    raw(b"lost with the old file\n")
    os.replace(log, log + ".gone")
    raw(b"fresh\n")
    arm("replaced, the old file gone")
    set_units({UNIT: dict(ACTIVE), GUNIT: {**ACTIVE, "NRestarts": "2"}})
    arm("restarted on its own")
    set_units({UNIT: dict(ACTIVE), GUNIT: {"LoadState": "loaded", "ActiveState": "inactive",
                                           "SubState": "dead", "Result": "success",
                                           "NRestarts": "2"}})
    arm("down after a clean exit (GUARD)")
    set_units({UNIT: dict(ACTIVE)})
    arm("not installed")
    set_units({UNIT: dict(ACTIVE), GUNIT: dict(ACTIVE)})
    raw(b"before the self-stop\n")
    arm("self-stop", "--max-secs", "1", "--poll-secs", "0.1", "--check-secs", "999", once=False)
    lock = os.open(log + ".follow.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        arm("another follower holds the log")
    finally:
        os.close(lock)
    set_units({UNIT: dict(ACTIVE)})
    return b"".join(parts)


def nl_lines(text):
    """Lines split at \\n alone: a \\r inside a line is the line's own byte."""
    return re.findall(r"[^\n]*\n|[^\n]+\Z", text)


def golden_diff(out, golden):
    return "".join(difflib.unified_diff(nl_lines(golden), nl_lines(out.decode("utf-8", "replace")),
                                        "golden", "follow's stdout"))


def golden_ok(out, golden):
    """THE golden check. The controls below call it, never a copy of it: a copy
    would keep failing against the mutants after this one was weakened (say, to
    a prefix match), and the controls would vouch for a check that no longer
    exists. GS catches a match that accepts more output than the golden, GX one
    that accepts less."""
    return out == golden.encode()


GOLD_OUT = golden_run(SCRIPT)
check("follow's stdout over the golden arms is byte for byte the golden",
      golden_ok(GOLD_OUT, GOLDEN), golden_diff(GOLD_OUT, GOLDEN))
_glines = nl_lines(GOLDEN)
control("GS: a golden one line short (the last)", "".join(_glines[:-1]) if _glines else None,
        lambda g: golden_ok(GOLD_OUT, g))
control("GX: a golden one line long", GOLDEN + "one line more\n",
        lambda g: golden_ok(GOLD_OUT, g))
control("GE: the base emit prints the key it is given",
        mutant('        self.out.write(line + "\\n")\n',
               '        self.out.write(line + (f" {key}" if key else "") + "\\n")\n'),
        lambda s: golden_ok(golden_run(s), GOLDEN))

# === J. jobs come from the transport descriptors =============================
print("--- J. jobs: sched plus one per working transport ---")
js = ad.jobs()
check("the fixture registry (Slack working, Discord placeholder) gives exactly sched and "
      "slack-watch: a placeholder gets no job", list(js) == ["sched", "slack-watch"], str(list(js)))
sw = js.get("slack-watch", {})
check("the Slack job's names are today's, literally",
      ad.unit_name("slack-watch", "") == "agent-slack-watch@.service"
      and sw.get("config") == "config/slack-watch.json"
      and sw.get("config_env") == "SLACK_WATCH_CONFIG"
      and ad.log_path("fake", "slack-watch")
      == os.path.join(ROOT, "fake", "state", "daemons", "slack-watch.log"), str(sw))

# A second working transport whose watch.job is NOT <name>-watch, so a derivation
# that guessed the names from the transport name cannot pass by coincidence.
REG2 = os.path.join(TMP, "registry2")
for d in os.listdir(REGISTRY):
    shutil.copytree(os.path.join(REGISTRY, d), os.path.join(REG2, d))
os.makedirs(os.path.join(REG2, "example-communication"))
with open(os.path.join(REG2, "example-communication", "transport.json"), "w") as f:
    json.dump({"schema": 1, "name": "example", "status": "working", "line_prefix": "EXAMPLE",
               "kinds": ["channel", "dm"],
               "ids": {"user": "^E[0-9]{3}$", "conversation": "^C[0-9]{3}$",
                       "message": "^[0-9]+$"},
               "watch": {"script": "poll.py", "job": "example-relay",
                         "config_env": "EXAMPLE_RELAY_CONFIG",
                         "follow_include": "^EXAMPLE |^DAEMON-"}}, f)


def render_all(script, registry=REGISTRY, units="all", out=None, env=None):
    out = out or fresh("render")
    r = run(script, "render-units", "--units", units, "--out", out,
            env={**(env or ENV), "FLEET_TRANSPORTS_DIR": registry})
    files = ({n: open(os.path.join(out, n)).read() for n in sorted(os.listdir(out))}
             if os.path.isdir(out) else {})
    return r, files


def probe_jobs(script):
    r, files = render_all(script, REG2)
    want = ["agent-daemons-refresh.service", "agent-daemons-refresh.timer",
            "agent-example-relay@.service", "agent-sched@.service", "agent-slack-watch@.service"]
    problems = [] if r.returncode == 0 else [f"exit {r.returncode}: {r.stderr.strip()}"]
    if sorted(files) != want:
        problems.append(f"unit files {sorted(files)}")
    for unit, job, var in (("agent-slack-watch@.service", "slack-watch", "SLACK_WATCH_CONFIG"),
                           ("agent-example-relay@.service", "example-relay",
                            "EXAMPLE_RELAY_CONFIG")):
        have = files.get(unit, "").splitlines()
        for line in (f"Environment={var}={ROOT}/%i/config/{job}.json",
                     f"EnvironmentFile=-{ROOT}/%i/config/{job}.env",
                     f"StandardOutput=append:{ROOT}/%i/state/daemons/{job}.log"):
            if line not in have:
                problems.append(f"{unit} has no line {line}")
    return not problems, "; ".join(problems)


check("a second working transport gets its own unit, config file, config variable and log, "
      "all named from its descriptor; the placeholder still gets none", *probe_jobs(SCRIPT))
control("J: config file named <name>-watch instead of the descriptor's watch.job",
        mutant('"config": f"config/{job}.json"', '"config": f"config/{t[\'name\']}-watch.json"'),
        lambda s: probe_jobs(s)[0])

# === Q. the job table `fleet` reads ==========================================
print("--- Q. jobs --json is the table the units are rendered from ---")


def probe_jobs_json(script):
    """`fleet pin-daemons` writes drop-ins from jobs --json, so every job it names
    must be a rendered unit whose ExecStart runs the table's python on the table's
    script, logging to the table's log. Judged against the units rendered from the
    same tree and registry, not against values written here. No host settings."""
    r = run(script, "jobs", "--json", env={**ENV, "FLEET_TRANSPORTS_DIR": REG2,
                                           "FLEET_HOST_CONFIG": os.path.join(TMP, "absent.json")})
    try:
        table = json.loads(r.stdout)
        jobs_ = table["jobs"]
    except (ValueError, KeyError, TypeError):
        return False, f"exit {r.returncode}, not a job table: {r.stdout}{r.stderr}"
    _, files = render_all(script, REG2)
    want = sorted(n for n in files if "@" in n)
    problems = [] if sorted(j["unit"] for j in jobs_.values()) == want else [
        f"units {sorted(j['unit'] for j in jobs_.values())} != rendered {want}"]
    if "sched" not in jobs_:      # the positive control: an empty table matching an empty render
        problems.append(f"no sched job in {sorted(jobs_)}")
    for j in jobs_.values():
        have = files.get(j["unit"], "").splitlines()
        for line in (f"ExecStart={table['python']} -u {j['script']}",
                     f"StandardOutput=append:{ROOT}/%i/{j['log']}",
                     f"Environment={j['config_env']}={ROOT}/%i/{j['config']}"):
            if line not in have:
                problems.append(f"{j['unit']} has no line {line}")
    return not problems, "; ".join(problems)


check("jobs --json, with no host settings, names exactly the rendered job units, and each "
      "one's interpreter, script, log and config are the rendered unit's", *probe_jobs_json(SCRIPT))
control("Q: jobs --json reports a log path the units do not write",
        mutant('"log": log_rel(job)}', '"log": f"{job}.log"}'),
        lambda s: probe_jobs_json(s)[0])

# === P. the priority regex ===================================================
print("--- P. the default --priority ---")


def priority_of(script, registry=REGISTRY):
    os.environ["FLEET_TRANSPORTS_DIR"] = registry
    try:
        return load(script).priority_default()
    finally:
        os.environ["FLEET_TRANSPORTS_DIR"] = REGISTRY


check(f"with Slack the only working transport it is exactly {SLACK_PRIORITY}",
      priority_of(SCRIPT) == SLACK_PRIORITY, priority_of(SCRIPT))
check("each further working transport adds its own '<PREFIX> DM '",
      priority_of(SCRIPT, REG2) == r"^(SCHED due|SCHED alert|EXAMPLE DM |SLACK DM |DAEMON-)",
      priority_of(SCRIPT, REG2))
control("P: the prefix escaped together with ' DM ' (re.escape escapes the spaces)",
        mutant('re.escape(j["line_prefix"]) + " DM |"', 're.escape(j["line_prefix"] + " DM ") + "|"'),
        lambda s: priority_of(s) == SLACK_PRIORITY)

# === F. follow's default filter ==============================================
print("--- F. follow with no --include applies the descriptor's filter ---")
F_LINES = ["SLACK #general message [ts 1.000001] Ada: hello",
           "WATCH-ERROR conversations.history CEXAMPLE1: HTTP 429 Too Many Requests",
           "WATCH-ERROR discovery: users.conversations failed",
           "some unrelated chatter",
           f"DAEMON-REFRESH restarting {WUNIT}: daily restart"]
F_KEPT = [F_LINES[0], F_LINES[2], F_LINES[4]]


def follow_fresh(script, job, *extra):
    log = fresh("filter-", os.path.join(ROOT, "fake", "state", "daemons")) + ".log"
    open(log, "w").close()
    follow_once(log=log, script=script, job=job)        # cursor at the (empty) end
    append("\n".join(F_LINES) + "\n", path=log)
    return follow_once(*extra, log=log, script=script, job=job)[0]


def probe_follow_filter(script):
    out = follow_fresh(script, "slack-watch")
    return out == F_KEPT, str(out)


check("follow <agent> slack-watch with no --include delivers only what follow_include "
      "keeps (the per-conversation 429 and the chatter are dropped)", *probe_follow_filter(SCRIPT))
out = follow_fresh(SCRIPT, "slack-watch", "--include", "")
check("...while --include '' delivers all five (control: the lines reach the follower, and "
      "the filter is what dropped two)", out == F_LINES, str(out))
out = follow_fresh(SCRIPT, "sched")
check("...and the sched job, which has no descriptor, gets no default filter",
      out == F_LINES, str(out))
control("F: --include left as given, the descriptor's filter never applied",
        mutant('include = js[a.job]["include"] if a.include is None else a.include',
               'include = a.include'),
        lambda s: probe_follow_filter(s)[0])

# === 11. refresh reads the running process ===================================
print("--- 11. refresh: staleness from /proc, and the daily restart ---")
CLK = os.sysconf("SC_CLK_TCK")
NOW = time.time()
BTIME = int(NOW) - 3 * 86400
STARTED = NOW - 3600             # both fake processes started an hour ago
OLD = NOW - 7200                 # every input file is older than that
HOME_ = os.path.join(ROOT, "fake")
CANARY = os.path.join(TMP, "canary", "scheduled-tasks", "sched.py")   # what the process runs
PRODUCT = os.path.join(HOME_, "product", ".claude", "skills", "scheduled-tasks", "sched.py")
ALT_CFG = os.path.join(TMP, "alt-config", "scheduler.json")          # what its environ names
DEFAULT_CFG = os.path.join(HOME_, "config", "scheduler.json")
ENVFILE = os.path.join(HOME_, "config", "sched.env")
W_SCRIPT = os.path.join(TMP, "canary", "slack-communication", "watch.py")
W_CFG = os.path.join(TMP, "alt-config", "slack-watch.json")
INPUTS = (CANARY, PRODUCT, ALT_CFG, DEFAULT_CFG, ENVFILE, W_SCRIPT, W_CFG)
for pth in INPUTS:
    os.makedirs(os.path.dirname(pth), exist_ok=True)
    with open(pth, "w") as f:
        f.write("x\n")
os.makedirs(PROC)
with open(os.path.join(PROC, "stat"), "w") as f:
    f.write(f"cpu  1 2 3 4\nbtime {BTIME}\nprocesses 1\n")


def fake_process(pid, argv, environ, cwd, started):
    d = os.path.join(PROC, str(pid))
    os.makedirs(d)
    fields = ["S"] + ["0"] * 18 + [str(int((started - BTIME) * CLK))] + ["0"] * 20
    with open(os.path.join(d, "stat"), "w") as f:
        f.write(f"{pid} (python3 (x)) " + " ".join(fields) + "\n")
    for name, items in (("cmdline", argv), ("environ", environ)):
        with open(os.path.join(d, name), "wb") as f:
            f.write(b"".join(x.encode() + b"\0" for x in items))
    os.symlink(cwd, os.path.join(d, "cwd"))


fake_process(4242, ["/usr/bin/python3", "-u", CANARY],
             ["CLAUDE_CONFIG_DIR=" + os.path.join(HOME_, ".claude"), "SCHED_CONFIG=" + ALT_CFG],
             os.path.join(HOME_, "product"), STARTED)
fake_process(4243, ["/usr/bin/python3", "-u", W_SCRIPT], ["SLACK_WATCH_CONFIG=" + W_CFG],
             os.path.join(HOME_, "product"), STARTED)
UNITS_UP = {UNIT: {**ACTIVE, "MainPID": "4242"}, WUNIT: {**ACTIVE, "MainPID": "4243"}}


def age_all():
    for pth in INPUTS:
        os.utime(pth, (OLD, OLD))
    set_units(UNITS_UP)


def refresh(*extra, script=SCRIPT):
    open(CALLS, "w").close()
    r = run(script, "refresh", *extra)
    return [c for c in calls() if c.startswith("--user restart")], r


age_all()
got, r = refresh()
check("no input newer than either process, both young: no restart",
      got == [] and r.returncode == 0, f"{got} {r.stderr}")
size0 = os.path.getsize(LOG)


def probe_running_script(script):
    age_all()
    os.utime(CANARY, None)
    return refresh(script=script)[0] == [f"--user restart {UNIT}"]


check("the script named in /proc/<pid>/cmdline changed: its unit restarts",
      probe_running_script(SCRIPT), str(calls()))
tail = open(LOG).read()[size0:]
check("...and the reason is written into the log the session reads",
      f"DAEMON-REFRESH restarting {UNIT}: {CANARY} changed after the process started" in tail,
      tail)
age_all()
os.utime(PRODUCT, None)
check("a copy of the script the process does NOT run changed: no restart (control: the "
      "decision comes from the process, not from a path the code assumes)",
      refresh()[0] == [], str(calls()))
control("X: refresh checks the job's own script path, not the process's cmdline",
        mutant('script = next((x for x in argv[1:] if not x.startswith("-")), None)',
               'script = j["script"]'),
        probe_running_script)
age_all()
os.utime(ALT_CFG, None)
check("the config file named by the process's SCHED_CONFIG changed: restart",
      refresh()[0] == [f"--user restart {UNIT}"], str(calls()))
age_all()
os.utime(DEFAULT_CFG, None)
check("the agent's default config changed while the process names another: no restart",
      refresh()[0] == [], str(calls()))
age_all()
os.utime(ENVFILE, None)
size1 = os.path.getsize(LOG)
check("<home>/config/<job>.env changed: restart",
      refresh()[0] == [f"--user restart {UNIT}"], str(calls()))
check("...its reason names the file relative to the agent home, as the reasons always have",
      "config/sched.env changed after the process started\n" in open(LOG).read()[size1:])
age_all()
os.utime(W_CFG, None)
check("a watch job's config comes from its descriptor's config_env (SLACK_WATCH_CONFIG) in "
      "the process environment", refresh()[0] == [f"--user restart {WUNIT}"], str(calls()))
age_all()
got = refresh("--max-age-hours", "0")[0]
check("a process older than --max-age-hours is restarted (the daily restart)",
      sorted(got) == sorted([f"--user restart {UNIT}", f"--user restart {WUNIT}"]), str(got))
set_units({UNIT: {"LoadState": "loaded", "ActiveState": "inactive", "MainPID": "0"},
           WUNIT: {**ACTIVE, "MainPID": "4243"}})
got = refresh("--max-age-hours", "0")[0]
check("a unit that is down is left to the follower's alert, never started by refresh",
      got == [f"--user restart {WUNIT}"], str(got))

# === D. refresh --dry-run ====================================================
print("--- D. refresh --dry-run restarts nothing ---")


def probe_dry_run(script):
    age_all()
    os.utime(CANARY, None)
    size = os.path.getsize(LOG)
    got, r = refresh("--dry-run", script=script)
    problems = []
    if got:
        problems.append(f"restarted {got}")
    if f"DRY-RUN restart {UNIT}: " not in r.stdout:
        problems.append("no DRY-RUN restart line for the stale unit")
    if f"DRY-RUN keep {WUNIT}: " not in r.stdout:
        problems.append("no DRY-RUN keep line for the fresh unit")
    if os.path.getsize(LOG) != size:
        problems.append("it wrote into the log")
    return not problems, "; ".join(problems) + f" | {r.stdout}{r.stderr}"


check("a stale unit under --dry-run: a decision line for every unit, no restart, nothing "
      "written to the log", *probe_dry_run(SCRIPT))
age_all()
os.utime(CANARY, None)
check("...where the same state without --dry-run restarts it (control: the state is stale)",
      refresh()[0] == [f"--user restart {UNIT}"], str(calls()))
set_units({UNIT: {"LoadState": "loaded", "ActiveState": "inactive", "MainPID": "0"}})
got, r = refresh("--dry-run")
check("--dry-run names a unit that is down as skipped",
      got == [] and f"DRY-RUN skip {UNIT}: not active" in r.stdout, r.stdout)
control("D: --dry-run ignored", mutant('dry = "DRY-RUN " if a.dry_run else ""', 'dry = ""'),
        lambda s: probe_dry_run(s)[0])

# === 11b. a daemon writing to a replaced log =================================
print("--- 11b. refresh restarts a daemon whose log was replaced (a real process) ---")
DEAF = "deaf"
DUNIT = f"agent-sched@{DEAF}.service"
DLOG = os.path.join(ROOT, DEAF, "state", "daemons", "sched.log")
os.makedirs(os.path.dirname(DLOG))
os.makedirs(os.path.join(ROOT, DEAF, "config"))
with open(os.path.join(ROOT, DEAF, "config", "scheduler.json"), "w") as f:
    f.write("{}\n")             # the scheduler is configured for this agent: status counts it
CHILD = ("import sys, time\n"
         "while True:\n"
         "    print('SCHED tick', flush=True)\n"
         "    time.sleep(0.1)\n")


def start_child(log, out=None):
    """A process writing to `log` as a unit's StandardOutput=append: does, or to a pipe."""
    if out is None:
        with open(log, "a") as f:
            return subprocess.Popen([sys.executable, "-c", CHILD], stdout=f, stderr=subprocess.STDOUT)
    return subprocess.Popen([sys.executable, "-c", CHILD], stdout=out, stderr=subprocess.STDOUT)


def replace_like_sed(log):
    """What `sed -i` does: write the edited text to a new file, rename it over the path."""
    with open(log) as f:
        text = f.read().replace("tick", "tock")
    tmp = os.path.join(os.path.dirname(log), ".sedXXXX")
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, log)


def wait_growth(log, size, secs=10.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if os.path.exists(log) and os.path.getsize(log) > size:
            return True
        time.sleep(0.05)
    return False


def native_reader(pid):
    """The platform's own reader, as a refresh outside this test reads it: no fake /proc."""
    saved = os.environ.pop("AGENT_DAEMONS_PROC")
    try:
        return ad.stdio_files(pid)
    finally:
        os.environ["AGENT_DAEMONS_PROC"] = saved


def real_lsof(pid):
    lsof = shutil.which("lsof") or (ad.LSOF if os.path.exists(ad.LSOF) else None)
    if not lsof:
        return None
    r = subprocess.run([lsof, "-n", "-P", "+L", "-a", "-p", str(pid), "-d", "1,2", "-F", "ftikn"],
                       capture_output=True, text=True, timeout=30)
    return r.stdout


# lsof's -F output as macOS and Linux print it, for a live file and an unlinked one.
LSOF_LIVE = "p77\nf1\ntREG\ni1234\nk1\nn/x/sched.log\nf2\ntREG\ni1234\nk1\nn/x/sched.log\n"
LSOF_GONE = "p77\nf1\ntREG\ni1234\nk0\nn/x/sched.log (deleted)\nf2\ntPIPE\ni55\nnpipe\n"
check("lsof's fields parse into the regular files with their inode and link count",
      ad.parse_lsof(LSOF_LIVE) == {1: ("/x/sched.log", 1234, None, False), 2: ("/x/sched.log", 1234, None, False)}
      and ad.parse_lsof(LSOF_GONE) == {1: ("/x/sched.log", 1234, None, True)}, str(ad.parse_lsof(LSOF_GONE)))

linux = os.path.isdir("/proc/self/fd")
child = start_child(DLOG)
pipe_child = start_child(DLOG, out=subprocess.PIPE)
try:
    check("the child appends to its log (the fixture runs)", wait_growth(DLOG, 0), DLOG)
    files = native_reader(child.pid)
    check("the platform's reader sees the child's stdout and stderr on the log, and no drift",
          sorted(files) == [1, 2] and ad.replaced_log(files, DLOG) is None, f"{files}")
    check("a stdout that is a pipe is not judged at all (a daemon run by hand never starts a restart loop)",
          native_reader(pipe_child.pid) == {}, str(native_reader(pipe_child.pid)))
    lsof_before = real_lsof(child.pid)
    lsof_before = None if lsof_before is None else ad.replaced_log(ad.parse_lsof(lsof_before), DLOG) or ""

    def probe_kept_reader(script):
        got = load(script).replaced_log(native_reader(child.pid), DLOG)
        return got is None, str(got)

    control("U: the reader's inode comparison dropped (every file then reads as another)",
            mutant("if not (here and e[1] == here[0] and e[2] in (None, here[1]))]", "]"),
            lambda s: probe_kept_reader(s)[0])
    if linux:
        fake_process(child.pid, ["/usr/bin/python3", "-u", CANARY],
                     ["CLAUDE_CONFIG_DIR=" + os.path.join(ROOT, DEAF, ".claude"), "SCHED_CONFIG=" + ALT_CFG],
                     os.path.join(HOME_, "product"), STARTED)
        os.symlink(f"/proc/{child.pid}/fd", os.path.join(PROC, str(child.pid), "fd"))

    def deaf_refresh(*extra, script=SCRIPT):
        age_all()
        set_units({DUNIT: {**ACTIVE, "MainPID": str(child.pid)}})
        return refresh(*extra, script=script)

    def probe_kept(script):
        got, r = deaf_refresh(script=script)
        return got == [], f"{got} {r.stdout}{r.stderr}"

    def probe_replaced(script):
        size = os.path.getsize(DLOG)
        got, r = deaf_refresh(script=script)
        tail = open(DLOG).read()[size:]
        want = (f"DAEMON-REFRESH restarting {DUNIT}: writes to a replaced log ({DLOG}: "
                "the daemon's fd points at a deleted inode")
        return got == [f"--user restart {DUNIT}"] and want in tail, f"{got} | log tail {tail!r} | {r.stderr}"

    def deaf_status(script=SCRIPT):
        """(exit, the sched job's log_replaced, its text row) of `status deaf`."""
        set_units({DUNIT: {**ACTIVE, "MainPID": str(child.pid)}})
        rj = run(script, "status", DEAF, "--json")
        rt = run(script, "status", DEAF)
        try:
            field = json.loads(rj.stdout)["jobs"]["sched"].get("log_replaced", "<absent>")
        except (ValueError, KeyError) as e:
            field = f"<no reading: {e}>"
        row = next((ln for ln in rt.stdout.splitlines() if f"\t{DUNIT}\t" in ln), "")
        return rt.returncode, field, row

    def probe_deaf_status(script):
        rc, field, row = deaf_status(script)
        want = (f"writes to a replaced log ({DLOG}: the daemon's fd points at a deleted inode)")
        return (rc == 1 and field == want and row.startswith("DEAF  sched\t") and want in row
                and "; run refresh, which salvages what it wrote there and restarts it (" in row
                and row.endswith(f" {os.path.realpath(script)} refresh)")), f"exit {rc} | {field!r} | {row!r}"

    if linux:
        check("CONTROL: the log appended to normally: refresh keeps the unit", *probe_kept(SCRIPT))
        rc, field, row = deaf_status()
        check("CONTROL: status of the same job: log_replaced false, an ok row, exit 0",
              rc == 0 and field is False and row.startswith("ok    sched\t"), f"exit {rc} | {field!r} | {row!r}")
    size = os.path.getsize(DLOG)
    replace_like_sed(DLOG)
    time.sleep(0.5)
    check("after the replacement the child writes on, and the file at the path never grows (the deaf state)",
          not wait_growth(DLOG, os.path.getsize(DLOG), secs=1.0) and child.poll() is None, str(size))
    files = native_reader(child.pid)
    check("the platform's reader names the deleted inode",
          ad.replaced_log(files, DLOG) == "the daemon's fd points at a deleted inode", f"{files}")
    lsof_after = real_lsof(child.pid)
    if lsof_before is None:
        print("[NOT RUN] no lsof on this machine: its parser is checked on the fixture text above only")
    else:
        check("lsof's route, on a real lsof's output: no drift before the replacement, a deleted inode after",
              lsof_before == ""
              and ad.replaced_log(ad.parse_lsof(lsof_after), DLOG) == "the daemon's fd points at a deleted inode",
              f"before {lsof_before!r} after {lsof_after!r}")
    if linux:
        got, r = deaf_refresh("--dry-run")
        check("refresh --dry-run names the replaced log and restarts nothing",
              got == [] and f"DRY-RUN restart {DUNIT}: writes to a replaced log ({DLOG}: the daemon's fd points "
                            "at a deleted inode)" in r.stdout, r.stdout + r.stderr)
        check("refresh restarts it, with the reason written into the file the follower reads",
              *probe_replaced(SCRIPT))
        control("Z: refresh that does not ask whether the process writes to its log",
                mutant("drift = log_drift(pid, agent, job)\n", "drift = None\n"),
                       lambda s: probe_replaced(s)[0])
        check("status names it: log_replaced is the reason, the row is DEAF with the remedy, exit 1",
              *probe_deaf_status(SCRIPT))
        control("M: status that does not count a DEAF job in its exit code",
                mutant('down += configured and (s["active"] != "active" or isinstance(drift, str))',
                       'down += configured and s["active"] != "active"'),
                lambda s: probe_deaf_status(s)[0])
    else:
        print("[NOT RUN] refresh against the replaced log: no /proc to link the fake one to on this platform; "
              "the platform's reader is checked on the same child above")
finally:
    for c in (child, pipe_child):
        c.kill()
        c.wait()
    if pipe_child.stdout:
        pipe_child.stdout.close()
set_units({UNIT: dict(ACTIVE)})

# === 11c. refresh salvages what the daemon wrote to the replaced log =========
print("--- 11c. refresh salvages what the daemon wrote to the replaced log (a real process, real sed -i) ---")
# A real child appends every line it is sent to its log (stdout and stderr on one
# O_APPEND file, as a unit's StandardOutput=append: is), so each line exists
# because the test sent it, and a case knows exactly which lines came after the
# replacement. A case: the follower's cursor first (as --install writes it), six
# lines, a follower pass, a REAL `sed -i` over the log (a new inode at the path),
# lines written after it, which reach only the deleted file, a follower pass (the
# armed Monitor; it re-reads the new file from 0, as it always has), then
# refresh --dry-run, refresh, and two follower passes. The scenario needs /proc
# (the child's fd is read through the fake one), so it runs on Linux; the reader
# checks after it run on both platforms.
ECHO = ("import sys\n"
        "for line in sys.stdin:\n"
        "    sys.stdout.write(line)\n"
        "    sys.stdout.flush()\n")
PRE = [f"SCHED due [t-000{i}] run={i} task {i}, before the replacement" for i in range(1, 7)]
POST = [f"SCHED due [t-001{i}] run={i + 6} task {i + 6}, after the replacement" for i in range(1, 4)]
SED = ["sed", "-i", ""] if sys.platform == "darwin" else ["sed", "-i"]     # BSD sed takes a suffix
REPLACED = "the daemon's fd points at a deleted inode"


def echo_child(log):
    with open(log, "ab") as f:
        return subprocess.Popen([sys.executable, "-c", ECHO], stdin=subprocess.PIPE, stdout=f,
                                stderr=subprocess.STDOUT)


def say(child, lines, size_of):
    """Send `lines` to the child; True once the file it writes holds them
    (`size_of()` reads that file's size)."""
    data = "".join(ln + "\n" for ln in lines).encode()
    want = size_of() + len(data)
    child.stdin.write(data)
    child.stdin.flush()
    end = time.monotonic() + 10.0
    while time.monotonic() < end:
        if size_of() >= want:
            return True
        time.sleep(0.02)
    return False


def stop(child):
    child.stdin.close()
    child.kill()
    child.wait()


def _ino_of(path):
    try:
        return os.stat(path).st_ino
    except OSError:
        return None


REFRESH_LOCK = os.path.join(ENV["HOME"], ".local", "state", "agent-fleet", "daemons-refresh.lock")


def salvage_case(script, expr, post=POST, follow_after=True, again=None, lag=len(PRE), late=None,
                 hold_lock=False):
    """One daemon's log through a replacement and a refresh by `script`: what each
    step left (see the section comment). `expr` is a real `sed -i` expression, or
    a function that replaces the log itself. `lag`: the follower's pass before
    the replacement comes after only that many of the six lines (a follower
    behind, so its position cannot hide the boundary the files give). `late`:
    lines the child writes after the follower's pass that follows the
    replacement. `hold_lock`: the test holds refresh's lock during the refresh.
    With `again`, the child then writes those lines too and refresh runs a second
    time: the fake restart left it running, as a restart that failed would, so it
    still writes to the replaced file. seen["again"] is that round's record."""
    agent = os.path.basename(fresh("salv"))
    log = os.path.join(ROOT, agent, "state", "daemons", "sched.log")
    unit = f"agent-sched@{agent}.service"
    os.makedirs(os.path.dirname(log))
    seen = {"log": log, "unit": unit, "fixture": []}

    def follow():
        r = run(script, "follow", agent, "sched", "--once", "--log", log, "--unit", unit,
                "--replay-max", "100")
        return r.stdout.splitlines()

    def refresh_round(rec, delivered):
        """refresh --dry-run, refresh and two follower passes, recorded into `rec`.
        The tail is the lines past the ones the file held before, so a block that
        completes an unfinished last line still reads as the lines it added."""
        age_all()
        set_units({unit: {**ACTIVE, "MainPID": str(child.pid)}})
        with open(log, "rb") as f:
            before = f.read()
        held = None
        if hold_lock:                     # held across the dry run too: a dry run takes no lock
            os.makedirs(os.path.dirname(REFRESH_LOCK), exist_ok=True)
            held = os.open(REFRESH_LOCK, os.O_CREAT | os.O_RDWR, 0o600)
            fcntl.flock(held, fcntl.LOCK_EX)
        try:
            _, dry = refresh("--dry-run", script=script)
            with open(log, "rb") as f:
                rec["dry_wrote"] = f.read() != before
            rec["dry"] = dry.stdout + dry.stderr
            rec["restarts"], r = refresh(script=script)
        finally:
            if held is not None:
                os.close(held)
        rec["refresh"] = r.stdout + r.stderr
        with open(log, "rb") as f:
            text = f.read()
        rec.update(log=log, unit=unit, fixture=rec.get("fixture", []),
                   tail=text.decode().splitlines()[len(before.decode().splitlines()):],
                   file=text.decode().splitlines(), delivered=delivered + follow() + follow())

    set_units({unit: dict(ACTIVE)})
    follow()
    child = echo_child(log)
    try:
        fd1 = f"/proc/{child.pid}/fd/1"

        def size():
            return os.stat(fd1).st_size
        wrote = say(child, PRE[:lag], size)
        follow()
        if not (wrote and say(child, PRE[lag:], size)):
            seen["fixture"].append("the child did not write the lines before the replacement")
            return seen
        ino = os.stat(log).st_ino
        if callable(expr):
            expr(log)
            how = "the replacement"
        else:
            sed = subprocess.run(SED + [expr, log], capture_output=True, text=True)
            how = f"sed -i (exit {sed.returncode}: {sed.stderr.strip()})"
        if _ino_of(log) in (None, ino):
            seen["fixture"].append(f"{how} did not put a new file at the log path")
            return seen
        if post and not say(child, post, size):
            seen["fixture"].append("the child did not write the lines after the replacement")
            return seen
        after = follow() if follow_after else []
        if late and not say(child, late, size):
            seen["fixture"].append("the child did not write the late lines")
            return seen
        entry = os.path.join(PROC, str(child.pid))
        if os.path.isdir(entry):
            shutil.rmtree(entry)          # a pid an earlier child of this test had
        fake_process(child.pid, ["/usr/bin/python3", "-u", CANARY], ["SCHED_CONFIG=" + ALT_CFG],
                     os.path.join(HOME_, "product"), STARTED)
        os.symlink(f"/proc/{child.pid}/fd", os.path.join(entry, "fd"))
        refresh_round(seen, after)
        if again:
            seen["again"] = {"fixture": [] if say(child, again, size) else
                             ["the child did not write the lines after the first refresh"]}
            refresh_round(seen["again"], [])
        return seen
    finally:
        stop(child)


def salvage_problems(seen, lines, heard=None, why=REPLACED):
    """What is wrong with a case whose refresh must salvage exactly `lines` (None:
    the boundary is not found, nothing is salvaged, and the restart says so).
    `heard`: the lines the follower must deliver exactly once (default `lines`),
    salvaged or not. `why`: the replaced-log reason, `{log}` filled in."""
    if seen["fixture"]:
        return seen["fixture"]
    p, log, unit = [], seen["log"], seen["unit"]
    note = "; salvage: none, boundary not found" if lines is None else f"; salvage: {len(lines)} line(s)"
    lines = lines or []
    head = f"DAEMON-SALVAGE {len(lines)} line(s) the daemon wrote to the replaced log {log} before this restart"
    reason = f"writes to a replaced log ({log}: {why.format(log=log)}){note}"
    if f"DRY-RUN restart {unit}: {reason}\n" not in seen["dry"]:
        p.append(f"no `DRY-RUN restart ...{note}` line: {seen['dry']!r}")
    if seen["dry_wrote"]:
        p.append("the dry run wrote into the log")
    if seen["restarts"] != [f"--user restart {unit}"]:
        p.append(f"restart calls {seen['restarts']} ({seen['refresh']!r})")
    want = ([head] if lines else []) + lines + [f"DAEMON-REFRESH restarting {unit}: {reason}"]
    if seen["tail"] != want:
        p.append(f"refresh appended {seen['tail']!r}")
    for ln in lines:
        if seen["file"].count(ln) != 1:
            p.append(f"{ln!r} is in the log {seen['file'].count(ln)} time(s)")
    for ln in lines if heard is None else heard:
        if seen["delivered"].count(ln) != 1:
            p.append(f"the follower delivered {ln!r} {seen['delivered'].count(ln)} time(s)")
    if lines and seen["delivered"].count(head) != 1:
        p.append(f"the follower delivered the header {seen['delivered'].count(head)} time(s)")
    return p


def salvage_findings(seen, lines, again=None, heard=None, why=REPLACED):
    p = salvage_problems(seen, lines, heard, why)
    if again and not p:
        p += [f"second refresh: {x}" for x in salvage_problems(seen["again"], again)]
        p += [f"{ln!r} is in the log {seen['again']['file'].count(ln)} time(s) after the second refresh"
              for ln in lines if seen["again"]["file"].count(ln) != 1]
    return p


def probe_salvage(script, expr, lines=POST, heard=None, why=REPLACED, **kw):
    p = salvage_findings(salvage_case(script, expr, **kw), lines, kw.get("again"), heard, why)
    return not p, "; ".join(p)


def salvage_control(expr, lines=POST, heard=None, why=REPLACED, **kw):
    """A control's probe: the case's check against a mutant. A case whose fixture did
    not run is a FAILED check of its own and never the control's catch: a control
    must fail for its reason, not because its child never wrote."""
    def probe(script):
        seen = salvage_case(script, expr, **kw)
        broken = seen["fixture"] + seen.get("again", {}).get("fixture", [])
        if broken:
            check("the salvage fixture ran against a control's mutant", False, "; ".join(broken))
            return True
        return not salvage_findings(seen, lines, kw.get("again"), heard, why)
    return probe


def rotate_live(log):
    """The log moved to <log>.1 while the daemon writes to it, and an empty log
    created in its place (a rotation run against a live daemon)."""
    os.replace(log, log + ".1")
    open(log, "w").close()


def no_last_newline(log):
    """A replacement the way sed -i makes one (a new file renamed over the path)
    that leaves the copied text without its final newline."""
    with open(log, "rb") as f:
        text = f.read()
    tmp = os.path.join(os.path.dirname(log), ".rewrite")
    with open(tmp, "wb") as f:
        f.write(text.rstrip(b"\n"))
    os.replace(tmp, log)


def probe_lock(script, for_control=False):
    seen = salvage_case(script, IDENTITY, hold_lock=True)
    if seen["fixture"]:
        check("the salvage fixture ran for the lock case", False, "; ".join(seen["fixture"]))
        return for_control, "fixture"     # a failed check, and never the control's catch
    ok = (seen["restarts"] == [] and seen["tail"] == []
          and f"another refresh holds {REFRESH_LOCK}; this one does nothing" in seen["refresh"]
          and f"DRY-RUN restart {seen['unit']}: " in seen["dry"])
    return ok, f"restarts {seen['restarts']} tail {seen['tail']} out {seen['refresh']!r} dry {seen['dry']!r}"


def probe_unlockable(script, for_control=False):
    """A lock refresh can neither make nor open (its directory is a file): the run
    goes on, salvages as ever, and says it ran without the lock."""
    state = os.path.dirname(REFRESH_LOCK)
    os.makedirs(state, exist_ok=True)
    os.rename(state, state + ".aside")
    open(state, "w").close()
    try:
        seen = salvage_case(script, IDENTITY)
    finally:
        os.remove(state)
        os.rename(state + ".aside", state)
    if seen["fixture"]:
        check("the salvage fixture ran for the unlockable case", False, "; ".join(seen["fixture"]))
        return for_control, "fixture"     # a failed check, and never the control's catch
    p = salvage_problems(seen, POST)
    if not seen["fixture"] and f"refresh runs without its lock: {REFRESH_LOCK}" not in seen["refresh"]:
        p.append(f"no `runs without its lock` line: {seen['refresh']!r}")
    return not p, "; ".join(p)


def probe_rewritten(script):
    """rewritten() takes a rewrite and refuses a look-alike: a line sharing one short
    word with another, or nothing at all, is no rewrite of it."""
    m, line = load(script), PRE[0].encode()
    takes = [line.replace(b"t-0001", b"x-9991"), line.replace(b" task ", b" scheduled task "),
             b"JOB" + line[5:].replace(b"replacement", b"swap")]
    refuses = [(b"a " + b"x" * 40, b"a " + b"y" * 40), (line, b"redacted")]
    wrong = ([f"refused {b!r}" for b in takes if not m.rewritten(line, b)]
             + [f"took {b!r} for {a!r}" for a, b in refuses if m.rewritten(a, b)])
    return not wrong, "; ".join(wrong)


def probe_stale_record(script):
    """delivered_offset trusts the follower's `replaced` record only while the file
    its cursor names is the one at the path."""
    m = load(script)
    d = fresh("stale")
    os.makedirs(d)
    log = os.path.join(d, "sched.log")
    open(log, "w").close()
    here, gone = os.stat(log).st_ino, 424242

    def offset(cur_ino):
        with open(log + ".cursor", "w") as f:
            json.dump({"ino": cur_ino, "offset": 0, "replaced": {"ino": gone, "offset": 5}}, f)
        return m.delivered_offset(log, gone, 100)
    current, stale = offset(here), offset(here + 1)
    return current == 5 and stale is None, f"cursor on the file at the path: {current!r}; on another: {stale!r}"


AT_ONE = "the daemon's fd points at {log}.1, not the file at that path"
LATE = ["SCHED due [t-0031] run=12 task 12, after the follower drained the rotated log"]


IDENTITY = r"s/^$//"                                   # rewrites the file, changes no byte
SAME_LEN = r"s/t-000\([0-9]\)/x-999\1/"                # ids renamed to equal-length ids
LONGER = r"s/t-000\([0-9]\)/renamed-task-\1/"          # ids renamed to longer ones
WORDIER = r"s/ task / scheduled task /"                # one more word in every line
BOTH_ENDS = r"s/^SCHED/JOB/;s/replacement$/swap/"      # two edits, at the start and the end
AGAIN = ["SCHED due [t-0021] run=10 task 10, after the first refresh",
         "SCHED alert [t-0022] run=11 task 11, after the first refresh"]
if linux:
    check("sed -i that changes no byte: only the lines written after it are salvaged, once, under "
          "the header, and the follower delivers them once", *probe_salvage(SCRIPT, IDENTITY))
    check("sed -i renaming ids to equal-length ids: the same", *probe_salvage(SCRIPT, SAME_LEN))
    check("sed -i renaming ids to longer ids (every line changes length): the same",
          *probe_salvage(SCRIPT, LONGER))
    check("sed -i adding a word to every line (the words no longer line up; the unchanged start and "
          "end do): the same", *probe_salvage(SCRIPT, WORDIER))
    check("sed -i editing both ends of every line (start and end both changed; the words in between "
          "line up): the same", *probe_salvage(SCRIPT, BOTH_ENDS))
    check("sed -i deleting a line before the last: the same (the new file's last line is found)",
          *probe_salvage(SCRIPT, "/run=3 /d"))
    check("sed -i deleting every line (an empty new file), the follower having seen the replacement: "
          "the same, from where the follower left the old file", *probe_salvage(SCRIPT, "d"))
    check("...and with no follower pass since the replacement (its cursor still names the old file)",
          *probe_salvage(SCRIPT, "d", follow_after=False))
    check("sed -i rewriting every line beyond recognition: nothing salvaged, and the restart says "
          "`salvage: none, boundary not found`", *probe_salvage(SCRIPT, r"s/.*/redacted/", lines=None))
    check("CONTROL: nothing written after the replacement: 0 lines salvaged, no header",
          *probe_salvage(SCRIPT, IDENTITY, lines=[], post=[]))
    check("a second refresh while the daemon still writes to the deleted file (its restart did not "
          "happen) salvages only the lines written since, and the first ones stay once",
          *probe_salvage(SCRIPT, SAME_LEN, again=AGAIN))
    # The follower behind (its last pass after 2 of the 6 lines): its position is
    # earlier than the boundary, so the boundary the FILES give is what is measured.
    check("the follower behind, ids renamed (the last line rewritten): the new file's lines are "
          "matched as a rewritten prefix, and only the later lines are salvaged",
          *probe_salvage(SCRIPT, SAME_LEN, lag=2))
    check("the follower behind, a line deleted: the new file's last line is found in the old one, "
          "and only the later lines are salvaged", *probe_salvage(SCRIPT, "/run=3 /d", lag=2))
    check("the follower behind, every line deleted: the lines no follower delivered come back, once "
          "(they were never heard), then the later ones", *probe_salvage(SCRIPT, "d", lines=PRE[2:] + POST, lag=2))
    check("a copy without its final newline: the block starts on a line of its own",
          *probe_salvage(SCRIPT, no_last_newline))
    check("the log moved to <log>.1 under a live daemon, no follower pass since: the follower drains "
          "<log>.1 itself, so 0 lines are salvaged and each is delivered once",
          *probe_salvage(SCRIPT, rotate_live, lines=[], heard=POST, why=AT_ONE, follow_after=False))
    check("...and lines the daemon wrote there after the follower drained it are salvaged, once",
          *probe_salvage(SCRIPT, rotate_live, lines=LATE, heard=POST + LATE, why=AT_ONE, late=LATE))
    check("refresh while another refresh holds the lock: it says so, restarts nothing and writes nothing",
          *probe_lock(SCRIPT))
    control("SL: refresh without its lock",
            mutant("    if not dry:\n        # One refresh at a time", "    if False:\n        # One refresh at a time"),
            lambda s: probe_lock(s, for_control=True)[0])
    control("SY: the dry run takes the lock too",
            mutant("    if not dry:\n        # One refresh at a time", "    if True:\n        # One refresh at a time"),
            lambda s: probe_lock(s, for_control=True)[0])
    check("a lock refresh cannot make: it runs without it, salvages as ever, and says so",
          *probe_unlockable(SCRIPT))
    control("SU: a lock refresh cannot make stops the run",
            mutant("# flock needs no write access\n            except OSError as e:",
                   "# flock needs no write access\n            except ZeroDivisionError as e:"),
            lambda s: probe_unlockable(s, for_control=True)[0])
    control("SR1: the boundary's rule 1 (the new file's last line) dropped",
            mutant("if n and o.count(n[-1]) == 1:\n        k = o.index(n[-1]) + 1\n    elif",
                   "if False:\n        k = o.index(n[-1]) + 1\n    elif"),
            salvage_control("/run=3 /d", lag=2))
    control("SR2: the boundary's rule 2 (a rewritten prefix) giving 0",
            mutant("        k = len(n)\n", "        k = 0\n"),
            salvage_control(SAME_LEN, lag=2))
    control("SN: the block appended with no newline before it",
            mutant('if end and os.pread(fd, 1, end - 1) != b"\\n":', "if False:"),
            salvage_control(no_last_newline))
    control("S1: <log>.1 that the follower still names salvaged as if it were gone",
            mutant('return size if _ino(log + ".1") == ino else cur["offset"]', 'return cur["offset"]'),
            salvage_control(rotate_live, lines=[], heard=POST, why=AT_ONE, follow_after=False))
    control("SV: the salvaged lines counted in the note but never written into the log",
            mutant("text, salvaged = salvage(pid, log_path(agent, job))",
                   "_, salvaged = salvage(pid, log_path(agent, job))"),
            salvage_control(IDENTITY))
    control("SA: the boundary ignored, the whole replaced file salvaged",
            mutant("return o[max(k, seen or 0):], None", "return o, None"),
            salvage_control(IDENTITY))
    control("SC: the follower keeps no record of the file it left at a replacement",
            mutant('self.cur = {"ino": st.st_ino, "offset": 0,\n'
                   '                        "replaced": {"ino": ino, "offset": self.cur["offset"]}}',
                   'self.cur = {"ino": st.st_ino, "offset": 0}'),
            salvage_control("d"))
    control("SH: rewritten() without its unchanged-start-and-end rule",
            mutant("    if 4 * (head + min(_common(a, b, True), min(len(a), len(b)) - head)) >= len(a) + len(b):\n"
                   "        return True\n", ""),
            salvage_control(WORDIER))
    control("SW: rewritten() without its word rule",
            mutant("return len(wa) == len(wb) > 0 and 4 * sum(len(x) for x, y in zip(wa, wb) if x == y) >= len(a) + len(b)",
                   "return False"),
            salvage_control(BOTH_ENDS))
    control("SD: refresh's own lines kept in the comparison",
            mutant("return [ln for ln in lines if not ln.startswith(SALVAGE_OWN)]", "return lines"),
            salvage_control(SAME_LEN, again=AGAIN))
else:
    print("[NOT RUN] the salvage scenario: no /proc to link the fake one to on this platform; the reader "
          "checks below run here")

# The reader, on both platforms: a moved log is read through the daemon's fd or by
# the name lsof reports; a deleted one through /proc only. Linux also drives the
# macOS branch (no procfs: the name lsof printed) on a real lsof's output.


def native_read(pid, log):
    """(data, why) from the platform's own reader, as refresh outside this test
    reads it (no fake /proc): the first drifted descriptor of `pid` for `log`."""
    saved = os.environ.pop("AGENT_DAEMONS_PROC")
    try:
        drift = ad.drifted(ad.stdio_files(pid), log)
        return ad.read_replaced(pid, *drift[0], ad.svc()._procfs()) if drift else (None, "no drift seen")
    finally:
        os.environ["AGENT_DAEMONS_PROC"] = saved


def reader_case(replace):
    """{native, mac}: (data, why) read from a child whose log `replace(log)`
    replaced, by the platform's reader and (with lsof) by the macOS branch."""
    log = os.path.join(fresh("reader"), "sched.log")
    os.makedirs(os.path.dirname(log))
    child = echo_child(log)
    try:
        out = {"fixture": say(child, PRE, lambda: os.path.getsize(log)), "log": log,
               "ino": os.stat(log).st_ino}
        replace(log)
        out["native"] = native_read(child.pid, log)
        lsof = real_lsof(child.pid)
        if lsof is not None:
            drift = ad.drifted(ad.parse_lsof(lsof), log)
            out["mac"] = ad.read_replaced(child.pid, *drift[0], None) if drift else (None, "no drift in lsof's output")
        return out
    finally:
        stop(child)


WROTE = "".join(ln + "\n" for ln in PRE).encode()
moved = reader_case(lambda p: os.replace(p, p + ".moved"))
check("the reader fixture's child wrote its lines", moved["fixture"])
check("a moved log: the platform's reader returns what the daemon wrote", moved["native"][0] == WROTE,
      str(moved["native"]))
if "mac" not in moved:
    print("[NOT RUN] no lsof on this machine: the reader's macOS branch is checked on macOS only")
else:
    check("...and so does the macOS branch, by the name lsof reports", moved["mac"][0] == WROTE, str(moved["mac"]))
# SAME_LEN, not IDENTITY: the copy at the path then differs from what the daemon
# wrote, so a reader that opened the path instead of the daemon's file cannot pass.
sedded = reader_case(lambda p: subprocess.run(SED + [SAME_LEN, p], check=True))
check("the reader fixture's child wrote its lines (sed -i case)", sedded["fixture"])


def probe_inode_checked(script):
    """A name that now holds another file (the sed copy at the path) is refused."""
    got = load(script).read_replaced(0, 1, (sedded["log"], sedded["ino"], None, None), None)
    return got[0] is None and "no longer the file" in got[1], str(got)


check("rewritten() takes an id rename, an added word and two edited ends, and refuses a line that "
      "shares only a short word, or nothing", *probe_rewritten(SCRIPT))
control("SX: the word rule counting words instead of the characters they hold",
        mutant("4 * sum(len(x) for x, y in zip(wa, wb) if x == y) >= len(a) + len(b)",
               "2 * sum(x == y for x, y in zip(wa, wb)) >= len(wa)"),
        lambda s: probe_rewritten(s)[0])
check("the follower's record of a replaced file counts only while its cursor's file is the one at "
      "the path (an older record never meets a reused inode number)", *probe_stale_record(SCRIPT))
control("SG: the record trusted whatever file the cursor names",
        mutant('\n            and cur.get("ino") is not None and _ino(log) == cur["ino"]):', "):"),
        lambda s: probe_stale_record(s)[0])
check("a name lsof reported that now holds another file is refused, never read as the daemon's",
      *probe_inode_checked(SCRIPT))
control("SI: the reader's inode check dropped",
        mutant('if os.fstat(f.fileno()).st_ino != ino:\n                return None, f"{path} is no longer',
               'if False:\n                return None, f"{path} is no longer'),
        lambda s: probe_inode_checked(s)[0])
if linux:
    check("a log replaced by sed -i: Linux reads the deleted file through /proc", sedded["native"][0] == WROTE,
          str(sedded["native"]))
else:
    check("a log replaced by sed -i: macOS cannot read the deleted file, and says why",
          sedded["native"][0] is None and "deleted" in sedded["native"][1], str(sedded["native"]))
if "mac" in sedded:
    check("...where the macOS branch (no /proc) refuses it, naming the deleted file",
          sedded["mac"][0] is None and "deleted" in sedded["mac"][1], str(sedded["mac"]))
set_units({UNIT: dict(ACTIVE)})

# === R. render-units =========================================================
print("--- R. render-units ---")
r = run(SCRIPT, "render-units", "--units", "refresh", "--list")
check("--units refresh --list prints the refresh service and timer",
      r.stdout.split() == ["agent-daemons-refresh.service", "agent-daemons-refresh.timer"],
      r.stdout + r.stderr)
ALL = ["agent-daemons-refresh.service", "agent-daemons-refresh.timer",
       "agent-sched@.service", "agent-slack-watch@.service"]
r = run(SCRIPT, "render-units", "--units", "all", "--list")
check("--units all --list adds the scheduler template and one per working transport",
      r.stdout.split() == ALL, r.stdout + r.stderr)


def probe_link_replaced(script):
    out, target = fresh("linkdir"), os.path.join(fresh("linktarget"), "refresh.service")
    os.makedirs(out)
    os.makedirs(os.path.dirname(target))
    with open(target, "w") as f:
        f.write("ORIGINAL\n")
    dest = os.path.join(out, "agent-daemons-refresh.service")
    os.symlink(target, dest)
    r = run(script, "render-units", "--units", "refresh", "--out", out)
    problems = [] if r.returncode == 0 else [f"exit {r.returncode}: {r.stderr.strip()}"]
    if open(target).read() != "ORIGINAL\n":
        problems.append("the link's target was overwritten")
    if os.path.islink(dest):
        problems.append("the destination is still a link")
    elif not open(dest).read().startswith("# Rendered by fleet install from "
                                          "systemd/agent-daemons-refresh.service.in at "):
        problems.append("the destination is not the rendered unit")
    if f"replacing a link to {target}" not in r.stdout:
        problems.append("the replaced link is not reported")
    return not problems, "; ".join(problems)


check("rendering over a symlink replaces the link and leaves its target byte-identical",
      *probe_link_replaced(SCRIPT))
control("L: the unit written through the path instead of renamed over it",
        mutant("os.replace(tmp, path)",
               'open(path, "wb").write(open(tmp, "rb").read()); os.unlink(tmp)'),
        lambda s: probe_link_replaced(s)[0])

out = fresh("render")
r1, files1 = render_all(SCRIPT, out=out)
r2, files2 = render_all(SCRIPT, out=out)
check("a second render into the same directory prints `nothing changed` and changes nothing",
      r1.returncode == 0 and len(r1.stdout.splitlines()) == 4
      and r2.returncode == 0 and r2.stdout.strip() == "nothing changed" and files1 == files2,
      r1.stdout + r2.stdout + r2.stderr)
check("the refresh service runs this tree's agent-daemons.py",
      f"ExecStart=/usr/bin/python3 {FLEET}/systemd/agent-daemons.py refresh"
      in files1.get("agent-daemons-refresh.service", "").splitlines())


# The deliberate changes to the Linux units since the references were taken (the
# golden render of v1.0.3, and the units copied from a running host), each
# applied to a reference before it is compared: insert these lines after the
# anchor line. An anchor that does not occur exactly once is a failure, so the
# list can hide no change it does not name, and a delta the templates lost reds
# the comparison. A unit's deltas apply in order, so an anchor may be a line an
# earlier delta inserted. HOST_TOKEN stands for the host settings file of the
# render each comparison makes (fixture_lines and golden_render put it back).
NO_BYTECODE = ["# No bytecode: the fleet checkout is code the agents user may not write.",
               "Environment=PYTHONDONTWRITEBYTECODE=1"]
HOST_TOKEN = "<host-config>"
HOST_CONFIG_JOB = ["# The host settings file fleet install writes (render-units --host-config), so",
                   "# the daemon reads it whatever HOME is. A path, so never set in the env file below.",
                   f"Environment=FLEET_HOST_CONFIG={HOST_TOKEN}"]
HOST_CONFIG_REFRESH = ["# The host settings file fleet install writes (render-units --host-config):",
                       "# refresh reads it first, and exits 3 with one line naming it when it is missing.",
                       f"Environment=FLEET_HOST_CONFIG={HOST_TOKEN}"]
UNIT_DELTAS = {
    "agent-sched@.service": [("Environment=PYTHONUNBUFFERED=1", NO_BYTECODE),
                             ("Environment=PYTHONDONTWRITEBYTECODE=1", HOST_CONFIG_JOB)],
    "agent-slack-watch@.service": [("Environment=PYTHONUNBUFFERED=1", NO_BYTECODE),
                                   ("Environment=PYTHONDONTWRITEBYTECODE=1", HOST_CONFIG_JOB)],
    "agent-daemons-refresh.service": [("Type=oneshot", NO_BYTECODE),
                                      ("Environment=PYTHONDONTWRITEBYTECODE=1", HOST_CONFIG_REFRESH)],
}


def with_deltas(name, lines):
    """`lines` of the reference unit `name` with UNIT_DELTAS applied; None when an
    anchor does not occur exactly once."""
    out = list(lines)
    for anchor, new in UNIT_DELTAS.get(name, []):
        at = [i for i, l in enumerate(out) if l == anchor]
        if len(at) != 1:
            return None
        out[at[0] + 1:at[0] + 1] = new
    return out


# The host's unit names the agents root through the specifier %h/agents (a user
# unit's %h is its manager's home) on these lines, in this order, and the render
# writes the literal agents_root from host.json there: a deliberate change,
# applied to the reference like UNIT_DELTAS. The fixture keeps %h verbatim and
# this list names every line that carries it, so the specifier-to-literal class
# shows up here, named, instead of vanishing into the fixture's de-identification;
# a `%h` on any other line, or one missing here, fails the comparison.
SPECIFIER_LINES = ["WorkingDirectory", "Environment", "Environment", "EnvironmentFile", "ExecStartPre",
                   "ExecStart", "StandardOutput", "StandardError"]


def fixture_lines(name, fix=FIX):
    """(lines, problem): today's unit (the fixture), its #fixture header dropped, our
    agents root in place of the synthetic one and of the %h/agents SPECIFIER_LINES
    names, the deliberate deltas applied with render_all's host file."""
    raw = [l for l in open(os.path.join(fix, name)).read().splitlines() if not l.startswith("#fixture")]
    spec = [l.split("=", 1)[0] for l in raw if "%h" in l]
    if spec != SPECIFIER_LINES:
        return None, f"the {name} fixture's %h lines are {spec}, not SPECIFIER_LINES {SPECIFIER_LINES}"
    lines = with_deltas(name, [l.replace("%h/agents", ROOT).replace("/srv/agents", ROOT) for l in raw])
    if lines is None:
        return None, f"a UNIT_DELTAS anchor does not occur exactly once in the {name} fixture"
    return [l.replace(HOST_TOKEN, HOST) for l in lines], ""


def same_but_script_dir(a, b):
    """Two Exec lines that are equal except for the directory their script sits in."""
    ta, tb = a.split(), b.split()
    return len(ta) == len(tb) and all(
        x == y or (x.endswith(".py") and x.split("/")[-2:] == y.split("/")[-2:])
        for x, y in zip(ta, tb))


def probe_vs_today(script, unit, template, fix=FIX):
    r, files = render_all(script)
    (want, problem), got = fixture_lines(unit, fix), files.get(unit, "").splitlines()
    if want is None:
        return False, problem
    header = re.compile(rf"# Rendered by fleet install from systemd/{re.escape(template)} at "
                        rf"\S+\. Edit the template, not this file\.")
    only_want, only_got = [], []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=want, b=got, autojunk=False).get_opcodes():
        if op != "equal":
            only_want += want[i1:i2]
            only_got += got[j1:j2]
    problems = [] if r.returncode == 0 else [f"exit {r.returncode}: {r.stderr.strip()}"]
    if not got or not header.fullmatch(got[0]):
        problems.append(f"the first line is not the rendered-by header: {got[:1]}")
    only_got = [l for l in only_got if not header.fullmatch(l)]
    keys = ["Documentation", "ExecStart", "ExecStartPre"]
    if (sorted(l.split("=", 1)[0] for l in only_want) != keys
            or sorted(l.split("=", 1)[0] for l in only_got) != keys):
        problems.append("lines other than Documentation=, ExecStartPre= and ExecStart= differ")
    else:
        for k in ("ExecStartPre=", "ExecStart="):
            a = next(l for l in only_want if l.startswith(k))
            b = next(l for l in only_got if l.startswith(k))
            if not same_but_script_dir(a, b):
                problems.append(f"{k} differs in more than its script's directory")
        if not re.fullmatch(r"Documentation=file:///\S+/systemd/README\.md",
                            next(l for l in only_got if l.startswith("Documentation="))):
            problems.append("Documentation= does not name the tree's systemd/README.md")
    if problems:
        problems.append("diff:\n" + "\n".join(difflib.unified_diff(want, got, "today", "rendered",
                                                                    lineterm="")))
    return not problems, "; ".join(problems)


check("the rendered agent-slack-watch@.service is today's unit except the rendered-by header, "
      "Documentation=, the ExecStartPre=/ExecStart= script paths, and the literal agents root on the "
      "lines where today's unit has %h/agents (SPECIFIER_LINES) (by diff)",
      *probe_vs_today(SCRIPT, "agent-slack-watch@.service", "agent-watch@.service.in"))
check("...and so is the rendered agent-sched@.service",
      *probe_vs_today(SCRIPT, "agent-sched@.service", "agent-sched@.service.in"))
control("T: RestartPreventExitStatus=0 deleted from the watch template",
        tree(template_edits={"agent-watch@.service.in": [("RestartPreventExitStatus=0\n", "")]}),
        lambda s: probe_vs_today(s, "agent-slack-watch@.service", "agent-watch@.service.in")[0])
control("I: the scheduler template names the agents root as %h/agents on one line",
        tree(template_edits={"agent-sched@.service.in": [("WorkingDirectory=@AGENTS_ROOT@/",
                                                          "WorkingDirectory=%h/agents/")]}),
        lambda s: probe_vs_today(s, "agent-sched@.service", "agent-sched@.service.in")[0])


def deidentified_fixture():
    """A copy of the unit fixtures with every %h/agents rewritten to /srv/agents:
    the de-identification that once hid the specifier-to-literal class."""
    d = fresh("fixture-deid")
    os.makedirs(d)
    for n in ("agent-sched@.service", "agent-slack-watch@.service"):
        with open(os.path.join(FIX, n)) as src, open(os.path.join(d, n), "w") as dst:
            dst.write(src.read().replace("%h/agents", "/srv/agents"))
    return d


_deid = deidentified_fixture()
control("O: the scheduler fixture's %h/agents de-identified to /srv/agents again", SCRIPT,
        lambda s: probe_vs_today(s, "agent-sched@.service", "agent-sched@.service.in", fix=_deid)[0])

bad = tree(template_edits={"agent-daemons-refresh.service.in": [("[Service]", "[Service]\n@NOPE@")]})
out = fresh("render")
r = run(bad, "render-units", "--units", "refresh", "--out", out)
check("a template placeholder with no value is refused (exit 3) and nothing is written",
      r.returncode == 3 and "@NOPE@" in r.stderr and not os.path.exists(out), r.stderr)
os.makedirs(os.path.join(ROOT, "bob", "other", ".claude"))
with open(os.path.join(ROOT, "bob", "other", ".claude", "fleet.json"), "w") as f:
    f.write("{}\n")
r = run(SCRIPT, "render-units", "--units", "all", "--out", fresh("render"))
check("agent homes whose install checkouts have different names are refused (exit 3), "
      "naming both", r.returncode == 3 and "product" in r.stderr and "other" in r.stderr,
      r.stderr)
r = run(SCRIPT, "render-units", "--units", "refresh", "--out", fresh("render"))
check("...where --units refresh, which needs no checkout name, still renders",
      r.returncode == 0, r.stderr)
shutil.rmtree(os.path.join(ROOT, "bob"))

# === A. run through a symlink ================================================
print("--- A. run through a link from outside the tree ---")


def probe_via_link(script):
    link = os.path.join(fresh("retired-copy"), "agent-daemons.py")
    os.makedirs(os.path.dirname(link))
    os.symlink(script, link)
    r = run(link, "render-units", "--units", "all", "--list")
    return r.returncode == 0 and r.stdout.split() == ALL, f"{r.returncode} {r.stdout}{r.stderr}"


check("invoked through a symlink in another directory it still finds its lib/ and templates",
      *probe_via_link(SCRIPT))
control("A: the fleet tree found through abspath",
        mutant("HERE = os.path.dirname(os.path.realpath(__file__))",
               "HERE = os.path.dirname(os.path.abspath(__file__))"),
        lambda s: probe_via_link(s)[0])

# === 12. install =============================================================
print("--- 12. install (fake systemctl) ---")
open(CALLS, "w").close()
r = run(SCRIPT, "--install", "fake")
check("install refuses (exit 2) while the units are not rendered, naming the fix, and "
      "calls nothing", r.returncode == 2 and "fleet install --agents-root /" in r.stderr
      and " --units all, with --part agents where an administrator owns" in r.stderr
      and calls() == [], f"{r.returncode} {r.stderr} {calls()}")
r = run(SCRIPT, "render-units", "--units", "all", "--out", UNITDIR)
open(CALLS, "w").close()
r = run(SCRIPT, "--install", "fake")
c = calls()
check("install reloads and enables the timer, and links nothing",
      "--user daemon-reload" in c and "--user enable --now agent-daemons-refresh.timer" in c
      and not any(x.startswith("--user link") for x in c), str(c))
check("install enables the job whose config exists", f"--user enable --now {UNIT}" in c, str(c))
check("...and SKIPS the job whose config is missing, saying so",
      f"--user enable --now {WUNIT}" not in c and f"SKIPPED {WUNIT}" in r.stdout, r.stdout)
r = run(SCRIPT, "--install", "nobody")
check("install refuses an agent with no home",
      r.returncode == 2 and "REFUSED" in r.stderr, r.stderr)

# === 13. the rendered units themselves =======================================
print("--- 13. unit files ---")
for job, env_line in (("sched", f"SCHED_CONFIG={ROOT}/%i/config/scheduler.json"),
                      ("slack-watch", f"SLACK_WATCH_CONFIG={ROOT}/%i/config/slack-watch.json")):
    u = open(os.path.join(UNITDIR, f"agent-{job}@.service")).read()
    check(f"agent-{job}@ sets CLAUDE_CONFIG_DIR and its config IN the unit",
          f"Environment=CLAUDE_CONFIG_DIR={ROOT}/%i/.claude" in u
          and f"Environment={env_line}" in u)
    check(f"agent-{job}@ restarts always but never retries a GUARD exit 0",
          "Restart=always" in u and "RestartPreventExitStatus=0" in u
          and "StartLimitIntervalSec=0" in u and "RestartSteps=" in u)
    check(f"agent-{job}@ logs to the path the follower reads",
          f"append:{ROOT}/%i/state/daemons/{job}.log" in u)
    check(f"agent-{job}@ rotates with this tree's agent-daemons.py",
          f"ExecStartPre=/usr/bin/python3 {FLEET}/systemd/agent-daemons.py rotate " in u)


def probe_no_bytecode(script):
    """Every unit and plist render-units writes, both backends, sets
    PYTHONDONTWRITEBYTECODE=1: the checkout is code the agents user may not write."""
    problems = []
    _, files = render_all(script)
    for n in ("agent-daemons-refresh.service", "agent-sched@.service", "agent-slack-watch@.service"):
        if "Environment=PYTHONDONTWRITEBYTECODE=1" not in files.get(n, "").splitlines():
            problems.append(n)
    for t in ("agent-sched.plist.in", "agent-watch.plist.in", "agent-daemons-refresh.plist.in"):
        text = open(os.path.join(os.path.dirname(script), t)).read()
        if "<key>PYTHONDONTWRITEBYTECODE</key>\n    <string>1</string>" not in text:
            problems.append(t)
    return not problems, f"no PYTHONDONTWRITEBYTECODE=1 in: {problems}"


check("every rendered unit (refresh, scheduler, watcher) and every plist template sets "
      "PYTHONDONTWRITEBYTECODE=1", *probe_no_bytecode(SCRIPT))
control("B: PYTHONDONTWRITEBYTECODE deleted from the watch template",
        tree(template_edits={"agent-watch@.service.in": [("Environment=PYTHONDONTWRITEBYTECODE=1\n", "")]}),
        lambda s: probe_no_bytecode(s)[0])

HOST2 = os.path.join(TMP, "host-second.json")
shutil.copy(HOST, HOST2)
HOST_UNITS = ("agent-daemons-refresh.service", "agent-sched@.service", "agent-slack-watch@.service")


def probe_host_config(script):
    """Every systemd unit render-units writes names, in exactly one
    Environment=FLEET_HOST_CONFIG= line, the host settings file of THAT render:
    two renders from two host files must give two values, so a constant fails.
    A render that wrote nothing has no such line and fails too."""
    problems = []
    for host in (HOST, HOST2):
        r, files = render_all(script, env={**ENV, "FLEET_HOST_CONFIG": host})
        if r.returncode != 0:
            problems.append(f"render with {host}: exit {r.returncode}: {r.stderr.strip()}")
        for n in HOST_UNITS:
            got = [l for l in files.get(n, "").splitlines() if l.startswith("Environment=FLEET_HOST_CONFIG=")]
            if got != [f"Environment=FLEET_HOST_CONFIG={host}"]:
                problems.append(f"{n} rendered with {host}: {got}")
    return not problems, "; ".join(problems)


check("every rendered unit (refresh, scheduler, watcher) names the host settings file the render "
      "read, whichever file that was", *probe_host_config(SCRIPT))
control("C: FLEET_HOST_CONFIG deleted from the refresh service template",
        tree(template_edits={"agent-daemons-refresh.service.in": [("Environment=FLEET_HOST_CONFIG=@HOST_CONFIG@\n", "")]}),
        lambda s: probe_host_config(s)[0])

# === G. Linux units are v1.0.3's, byte for byte ==============================
print("--- G. render-units under systemd: byte-identical to v1.0.3 ---")
GOLDEN = os.path.join(FLEET, "tests", "fixtures", "systemd", "golden-v1.0.3")


def golden_render(script_text=None):
    """render-units --units all of `script_text` (default: this tree's script) in a
    tree laid out as the golden fixture was made (README.md there): the registry
    inside the tree, one agent home whose checkout is `product`. Paths and the tag
    normalized as the fixture is. Returns ({name: text}, problems)."""
    g = fresh("golden")
    t, agents = os.path.join(g, "fleet"), os.path.join(g, "agents")
    os.makedirs(os.path.join(t, "systemd"))
    os.symlink(os.path.join(FLEET, "lib"), os.path.join(t, "lib"))
    for name in TEMPLATES:
        shutil.copy(os.path.join(HERE, name), os.path.join(t, "systemd", name))
    with open(os.path.join(t, "systemd", "agent-daemons.py"), "w") as f:
        f.write(open(SCRIPT).read() if script_text is None else script_text)
    for d in os.listdir(REGISTRY):
        os.makedirs(os.path.join(t, ".claude", "skills", d))
        shutil.copy(os.path.join(REGISTRY, d, "transport.json"), os.path.join(t, ".claude", "skills", d))
    os.makedirs(os.path.join(agents, "ada", "product", ".claude"))
    with open(os.path.join(agents, "ada", "product", ".claude", "fleet.json"), "w") as f:
        f.write("{}\n")
    host = os.path.join(g, "host.json")
    with open(host, "w") as f:
        json.dump({"schema": 1, "agents_root": agents, "fleet_checkout": t,
                   "claims_dir": os.path.join(agents, "claims")}, f)
    out = os.path.join(g, "out")
    r = run(os.path.join(t, "systemd", "agent-daemons.py"), "render-units", "--units", "all", "--out", out,
            env={**ENV, "FLEET_HOST_CONFIG": host, "FLEET_TRANSPORTS_DIR": os.path.join(t, ".claude", "skills")})
    if r.returncode != 0:
        return {}, [f"exit {r.returncode}: {r.stderr.strip()}"]
    tag = re.compile(r"(# Rendered by fleet install from systemd/\S+ at )\S+(\. Edit the template)")

    def norm(text):
        # realpath first: the script names its tree through realpath, and on macOS
        # the temp directory /var/folders is /private/var/folders.
        for path, token in ((os.path.realpath(host), HOST_TOKEN), (host, HOST_TOKEN),
                            (os.path.realpath(t), "<fleet>"), (t, "<fleet>"),
                            (os.path.realpath(agents), "<agents-root>"), (agents, "<agents-root>")):
            text = text.replace(path, token)
        return tag.sub(r"\1<tag>\2", text)
    return {n: norm(open(os.path.join(out, n)).read()) for n in sorted(os.listdir(out))}, []


def probe_golden(script_text=None):
    got, problems = golden_render(script_text)
    want = {}
    for n in sorted(os.listdir(GOLDEN)):
        if n == "README.md":
            continue
        lines = with_deltas(n, open(os.path.join(GOLDEN, n)).read().split("\n"))
        if lines is None:
            problems.append(f"a UNIT_DELTAS anchor does not occur exactly once in the golden {n}")
        else:
            want[n] = "\n".join(lines)
    if len(want) != 4:
        problems.append(f"the golden fixture holds {sorted(want)}, not the four units")
    if sorted(got) != sorted(want):
        problems.append(f"rendered {sorted(got)} != golden {sorted(want)}")
    for n in sorted(set(got) & set(want)):
        if got[n] != want[n]:
            problems.append(f"{n} differs:\n" + "\n".join(difflib.unified_diff(
                want[n].splitlines(), got[n].splitlines(), "v1.0.3", "now", lineterm="")))
    return not problems, "; ".join(problems)


check("render-units --units all under systemd writes v1.0.3's four units, byte for byte, but "
      "for the deltas UNIT_DELTAS names (paths and tag normalized)", *probe_golden())
_src = open(SCRIPT).read()
_old = 'PYTHON = "/usr/bin/python3"   '
control("G: the systemd interpreter default changed to the launchd one",
        _src.replace(_old, 'PYTHON = "/opt/homebrew/bin/python3"   ') if _src.count(_old) == 1 else None,
        lambda s: probe_golden(s)[0])

# === E. the exec shim =========================================================
print("--- E. exec: rotate, the log on stdout and stderr, the env file, the same pid ---")
TARGET = os.path.join(TMP, "shim-target.py")
with open(TARGET, "w") as f:
    f.write("import os, sys\nprint('pid', os.getpid())\nprint('tune', os.environ.get('TUNE'))\n"
            "print('quoted', os.environ.get('Q'))\nprint('kept', os.environ.get('KEPT'))\n"
            "print('err-line', file=sys.stderr)\nsys.exit(int(os.environ.get('RC', '0')))\n")


def nolib_tree(script_text=None):
    """A tree holding only systemd/agent-daemons.py: no lib/, no fleetlib."""
    d = fresh("nolib")
    os.makedirs(os.path.join(d, "systemd"))
    p = os.path.join(d, "systemd", "agent-daemons.py")
    with open(p, "w") as f:
        f.write(open(SCRIPT).read() if script_text is None else script_text)
    return p


def probe_shim(script):
    d = fresh("shim")
    os.makedirs(d)
    log, envf = os.path.join(d, "job.log"), os.path.join(d, "job.env")
    with open(log, "w") as f:
        f.write("x" * 50 + "\n")
    with open(envf, "w") as f:
        f.write("# tunables\n\nTUNE=7\n; also a comment\nQ='a b'\n")
    env = {**ENV, "TUNE": "1", "KEPT": "yes", "RC": "5", "FLEET_HOST_CONFIG": os.path.join(TMP, "absent.json")}
    p = subprocess.Popen([sys.executable, script, "exec", "--log", log, "--env-file", envf, "--max-bytes", "10",
                          "--", sys.executable, "-u", TARGET], env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    out, err = p.communicate(timeout=60)
    text = open(log).read() if os.path.exists(log) else ""
    problems = []
    # 5: no exit this script gives itself (2 usage, 3 fault, 127 cannot run), so
    # only the exec'd target can produce it.
    if p.returncode != 5:
        problems.append(f"exit {p.returncode}, not the target's 5 ({err.strip()})")
    if f"pid {p.pid}" not in text.splitlines():
        problems.append("the target did not run as the shim's own pid")
    for line in ("tune 7", "quoted a b", "kept yes", "err-line"):
        if line not in text.splitlines():
            problems.append(f"no line {line!r} in the log")
    if not os.path.exists(log + ".1") or "x" * 50 not in open(log + ".1").read():
        problems.append("the oversized log was not rotated to .1 first")
    if out or err:
        problems.append(f"output escaped the log: {out!r} {err!r}")
    return not problems, "; ".join(problems) + f" | log: {text!r}"


check("exec from a tree with NO lib/: rotates, sends stdout and stderr to the log, applies the "
      "env file over the environment, and becomes the target (same pid, its exit code)",
      *probe_shim(nolib_tree()))
_old = '    log = known["--log"]\n    rotate('
control("E: exec imports fleetlib before it execs",
        nolib_tree(_src.replace(_old, '    log = known["--log"]\n    fleetlib()\n    rotate('))
        if _src.count(_old) == 1 else None,
        lambda s: probe_shim(s)[0])
d = fresh("shim-missing")
os.makedirs(d)
r = run(nolib_tree(), "exec", "--log", os.path.join(d, "l.log"), "--", os.path.join(d, "no-such-python"))
check("a target that cannot run is exit 127, said in the log",
      r.returncode == 127 and "cannot run" in open(os.path.join(d, "l.log")).read(), f"{r.returncode}")
r = run(nolib_tree(), "exec", "--log", os.path.join(d, "l.log"), sys.executable)
check("exec with no `--` is a usage refusal (exit 2)", r.returncode == 2 and "usage" in r.stderr, r.stderr)

# === LD. the launchd backend, against the fake launchctl ======================
print("--- LD. launchd: plists, install, follow, refresh, status, uninstall ---")
PFX = "com.agent-fleet-test"
HOST_L = os.path.join(TMP, "host-launchd.json")
with open(HOST_L, "w") as f:
    json.dump({"schema": 1, "agents_root": ROOT, "fleet_checkout": FLEET,
               "claims_dir": os.path.join(TMP, "claims"), "launchd_prefix": PFX}, f)
HOME_L = os.path.join(TMP, "home-launchd")
LA = os.path.join(HOME_L, "Library", "LaunchAgents")
os.makedirs(LA)
LSTATE, LCALLS = os.path.join(TMP, "launchd.json"), os.path.join(TMP, "launchd-calls.log")
ENV_L = {**ENV, "FLEET_SERVICE_BACKEND": "launchd", "FLEET_HOST_CONFIG": HOST_L, "HOME": HOME_L,
         "FLEET_LAUNCHCTL": os.path.join(FLEET, "tests", "fixtures", "launchd", "fake-launchctl"),
         "FAKE_LAUNCHD_STATE": LSTATE, "FAKE_LAUNCHD_CALLS": LCALLS}
UID = os.getuid()
SLABEL, WLABEL, RLABEL = f"{PFX}.sched.{AGENT}", f"{PFX}.slack-watch.{AGENT}", f"{PFX}.daemons-refresh"
PY_L = "/opt/homebrew/bin/python3"


def lcalls(clear=False):
    got = open(LCALLS).read().splitlines() if os.path.exists(LCALLS) else []
    if clear:
        open(LCALLS, "w").close()
    return got


def lstate():
    return json.load(open(LSTATE)) if os.path.exists(LSTATE) else {}


def lstate_put(st):
    with open(LSTATE, "w") as f:
        json.dump(st, f)


r = run(SCRIPT, "render-units", "--units", "refresh", "--list", env=ENV_L)
check("under launchd --units refresh is one plist named by the host's prefix",
      r.stdout.split() == [f"{RLABEL}.plist"], r.stdout + r.stderr)
age_all()
r = run(SCRIPT, "--install", AGENT, env=ENV_L)
check("--install refuses (exit 2) while the refresh plist is not rendered, and calls launchctl for "
      "nothing", r.returncode == 2 and "fleet install --agents-root /" in r.stderr
      and " --units all" in r.stderr and lcalls() == [],
      f"{r.returncode} {r.stderr} {lcalls()}")
r = run(SCRIPT, "render-units", "--units", "refresh", "--out", LA, env=ENV_L)
rp = plistlib.load(open(os.path.join(LA, f"{RLABEL}.plist"), "rb")) if r.returncode == 0 else {}
check("the refresh plist runs this tree's refresh every 300 s, logging beside upgrades.log, with "
      "Homebrew first on PATH",
      rp.get("Label") == RLABEL and rp.get("StartInterval") == 300
      and rp.get("ProgramArguments") == [PY_L, f"{FLEET}/systemd/agent-daemons.py", "refresh"]
      and rp.get("StandardOutPath") == os.path.join(HOME_L, ".local", "state", "agent-fleet",
                                                    "daemons-refresh.log")
      and rp.get("EnvironmentVariables", {}).get("PATH", "").startswith("/opt/homebrew/bin:")
      and "RunAtLoad" not in rp, f"{r.stderr} {rp}")
r = run(SCRIPT, "--install", AGENT, env=ENV_L)
c = lcalls(clear=True)
sp_path = os.path.join(LA, f"{SLABEL}.plist")
sp = plistlib.load(open(sp_path, "rb")) if os.path.exists(sp_path) else {}
check("--install bootstraps the refresh job and renders and bootstraps the configured job's plist",
      r.returncode == 0 and f"bootstrap gui/{UID} {os.path.join(LA, RLABEL + '.plist')}" in c
      and f"bootstrap gui/{UID} {sp_path}" in c and f"enabled {SLABEL}" in r.stdout, f"{r.stdout}{r.stderr} {c}")
check("...and SKIPS the job whose config is missing, rendering nothing for it",
      f"SKIPPED {WLABEL}" in r.stdout and not os.path.exists(os.path.join(LA, f"{WLABEL}.plist")), r.stdout)
LOGL = os.path.join(ROOT, AGENT, "state", "daemons", "sched.log")
check("the job plist runs the exec shim, which rotates the job's log, applies its .env and execs "
      "the scheduler",
      sp.get("ProgramArguments") == [PY_L, f"{FLEET}/systemd/agent-daemons.py", "exec", "--log", LOGL,
                                     "--env-file", os.path.join(ROOT, AGENT, "config", "sched.env"), "--",
                                     PY_L, "-u", f"{FLEET}/.claude/skills/scheduled-tasks/sched.py"], str(sp))
check("...sets CLAUDE_CONFIG_DIR and its config IN the job, runs in the install checkout and logs "
      "where the follower reads",
      sp.get("EnvironmentVariables", {}).get("CLAUDE_CONFIG_DIR") == os.path.join(ROOT, AGENT, ".claude")
      and sp.get("EnvironmentVariables", {}).get("SCHED_CONFIG") == os.path.join(ROOT, AGENT, "config",
                                                                               "scheduler.json")
      and sp.get("WorkingDirectory") == os.path.join(ROOT, AGENT, "product")
      and sp.get("StandardOutPath") == LOGL == sp.get("StandardErrorPath"), str(sp))
check("...and restarts every exit but the GUARD's 0, 10 s apart, with a 15 s stop",
      sp.get("KeepAlive") == {"SuccessfulExit": False} and sp.get("RunAtLoad") is True
      and sp.get("ThrottleInterval") == 10 and sp.get("ExitTimeOut") == 15, str(sp))
check("...headed by the rendered-by comment after the XML declaration",
      open(sp_path).read().splitlines()[1].startswith(
          "<!-- Rendered by fleet install from systemd/agent-sched.plist.in at "), open(sp_path).read()[:300])
r = run(SCRIPT, "render-units", "--units", "all", "--list", env=ENV_L)
check("--units all under launchd lists the refresh plist and every installed job instance",
      r.stdout.split() == [f"{RLABEL}.plist", f"{SLABEL}.plist"], r.stdout + r.stderr)
r = run(SCRIPT, "jobs", "--json", env={**ENV_L, "FLEET_HOST_CONFIG": os.path.join(TMP, "absent.json")})
jt = json.loads(r.stdout) if r.returncode == 0 else {}
check("jobs --json under launchd reads no host settings, names the Homebrew interpreter and no "
      "shared unit", jt.get("python") == PY_L and all(j["unit"] is None for j in jt.get("jobs", {}).values())
      and "sched" in jt.get("jobs", {}), r.stdout + r.stderr)

HOST_PY = os.path.join(TMP, "host-python.json")
with open(HOST_PY, "w") as f:
    json.dump({**json.load(open(HOST_L)), "python": "/opt/fleet-test/bin/python3"}, f)
r = run(SCRIPT, "jobs", "--json", env={**ENV_L, "FLEET_HOST_CONFIG": HOST_PY})
r2 = run(SCRIPT, "jobs", "--json", env={**ENV_L, "FLEET_HOST_CONFIG": HOST_PY, "FLEET_PYTHON": "/opt/other/python3"})
out_py = fresh("render-py")
r3 = run(SCRIPT, "render-units", "--units", "refresh", "--out", out_py, env={**ENV_L, "FLEET_HOST_CONFIG": HOST_PY})
rp_py = plistlib.load(open(os.path.join(out_py, f"{RLABEL}.plist"), "rb")) if r3.returncode == 0 else {}
check("host.json's python is every render's interpreter (so FLEET_PYTHON is set once, at install), and "
      "FLEET_PYTHON still wins",
      json.loads(r.stdout or "{}").get("python") == "/opt/fleet-test/bin/python3"
      and json.loads(r2.stdout or "{}").get("python") == "/opt/other/python3"
      and rp_py.get("ProgramArguments", [""])[0] == "/opt/fleet-test/bin/python3",
      f"{r.stdout[:80]} {r2.stdout[:80]} {r3.stderr} {rp_py}")


def host_env(p):
    return p.get("EnvironmentVariables", {}).get("FLEET_HOST_CONFIG")


check("the refresh plist and the job plist name the host settings the render read, whichever file "
      "that was (launchd starts a job with the user's real HOME)",
      host_env(rp) == HOST_L and host_env(sp) == HOST_L and host_env(rp_py) == HOST_PY,
      f"{host_env(rp)} {host_env(sp)} {host_env(rp_py)}")


RENDER_FAILED = "render did not run"


def probe_host_config_named(script):
    """render-units --host-config <file>: every systemd unit and the refresh plist
    name THAT file as FLEET_HOST_CONFIG, while the settings are still READ from
    FLEET_HOST_CONFIG: `fleet install` reads a candidate in a temporary
    directory, gone when it returns, and names the file it writes. The named file
    does not exist yet, as on a first install. Two named files must give two
    values (a constant fails); the agents root and the label prefix are the ones
    read (the units carry ROOT, the plist is named after HOST_L's prefix); the
    file read is named nowhere."""
    problems = []
    for named in (os.path.join(TMP, "named-one", "host.json"), os.path.join(TMP, "named-two", "host.json")):
        out = fresh("render-named")
        r = run(script, "render-units", "--units", "all", "--out", out, "--host-config", named,
                env={**ENV, "FLEET_HOST_CONFIG": HOST2, "FLEET_TRANSPORTS_DIR": REGISTRY})
        if r.returncode != 0:
            problems.append(f"{RENDER_FAILED}: systemd, naming {named}: exit {r.returncode}: {r.stderr.strip()}")
            continue
        for n in HOST_UNITS:
            text = open(os.path.join(out, n)).read() if os.path.exists(os.path.join(out, n)) else ""
            got = [l for l in text.splitlines() if l.startswith("Environment=FLEET_HOST_CONFIG=")]
            if got != [f"Environment=FLEET_HOST_CONFIG={named}"] or HOST2 in text:
                problems.append(f"{n} naming {named}: {got}")
        if f"WorkingDirectory={ROOT}/%i/" not in open(os.path.join(out, "agent-sched@.service")).read():
            problems.append("agent-sched@.service does not carry the agents root read")
        out = fresh("render-named-launchd")
        r = run(script, "render-units", "--units", "refresh", "--out", out, "--host-config", named, env=ENV_L)
        plist = os.path.join(out, f"{RLABEL}.plist")
        if r.returncode != 0 or not os.path.exists(plist):
            problems.append(f"{RENDER_FAILED}: launchd, naming {named}: exit {r.returncode}: {r.stderr.strip()}")
        elif host_env(plistlib.load(open(plist, "rb"))) != named or HOST_L in open(plist).read():
            problems.append(f"{RLABEL}.plist names {host_env(plistlib.load(open(plist, 'rb')))}, not {named}")
    return not problems, "; ".join(problems)


check("render-units --host-config: every unit and plist names that file while the settings are read "
      "from FLEET_HOST_CONFIG (fleet install names the file it writes, not its temporary candidate)",
      *probe_host_config_named(SCRIPT))
# The mutant must fail by NAMING the wrong file: one whose render does not run
# at all fails the probe too, and counting that as caught would let a control
# that measures a crash pass for this one.
control("Y: render-units ignores --host-config",
        mutant("substitutions(job, agent, a.host_config)", "substitutions(job, agent)"),
        lambda s: (lambda good, why: good or RENDER_FAILED in why)(*probe_host_config_named(s)))


def follow_l(*extra):
    r = run(SCRIPT, "follow", AGENT, "sched", "--once", "--log", LOGL, "--unit", SLABEL, *extra, env=ENV_L)
    return r.stdout.splitlines()


follow_l()
out = follow_l()
check("a running job with no restarts: the follower is silent", out == [], str(out))
subprocess.run([ENV_L["FLEET_LAUNCHCTL"], "kickstart", "-k", f"gui/{UID}/{SLABEL}"], env=ENV_L, check=True)
out = follow_l()
check("launchd's respawn after a crash (its `runs` count) is a restart the follower alerts on",
      len(out) == 1 and out[0].startswith(f"DAEMON-ALERT {SLABEL} restarted on its own 1 time(s)"), str(out))
st = lstate()
job = st["loaded"][f"gui/{UID}"][SLABEL]
job.update(state="not running", last_exit="0")
job.pop("pid", None)
lstate_put(st)
out = follow_l()
check("a job that exited 0 and stays down is the GUARD alert, naming launchctl kickstart",
      len(out) == 1 and "inactive/dead, result=success" in out[0] and "GUARD" in out[0]
      and f"launchctl kickstart gui/{UID}/{SLABEL}" in out[0], str(out))
subprocess.run([ENV_L["FLEET_LAUNCHCTL"], "kickstart", f"gui/{UID}/{SLABEL}"], env=ENV_L, check=True)
r = run(SCRIPT, "status", AGENT, "--json", env=ENV_L)
sj = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
check("status <agent> --json under launchd: the configured job active with its pid, the "
      "unconfigured one reported and not counted, exit 0",
      r.returncode == 0 and sj.get("jobs", {}).get("sched", {}).get("active") == "active"
      and sj["jobs"]["sched"]["pid"] > 0 and sj["jobs"]["slack-watch"]["configured"] is False,
      r.stdout + r.stderr)

# The follower's restart arithmetic against CAPTURED `launchctl print` layouts
# (tests/fixtures/launchd/print-*.txt, canned into the fake one at a time).
# launchd counts every spawn in `runs`, a manual kickstart included; systemd's
# NRestarts counts only Restart='s. The capture sequence is the macOS runbook's:
# a kill -9 respawn, the GUARD's exit 0, then the kickstart the alert names.
LFIX = os.path.join(FLEET, "tests", "fixtures", "launchd")
LPRINT = f"print gui/{UID}/{SLABEL}"
LENV_KEYS = ("FLEET_SERVICE_BACKEND", "FLEET_HOST_CONFIG", "HOME", "FLEET_LAUNCHCTL",
             "FAKE_LAUNCHD_STATE", "FAKE_LAUNCHD_CALLS")


def canned_print(fixture):
    st = lstate()
    if fixture is None:
        st.get("canned", {}).pop(LPRINT, None)
    else:
        st.setdefault("canned", {})[LPRINT] = {"file": os.path.join(LFIX, fixture), "exit": 0}
    lstate_put(st)


def checks_in_one_arm(script, prints):
    """One in-process Follower of `script` under launchd, ONE arm: a unit check
    per captured print, a minute apart. [the lines each check printed]."""
    m = load(script)
    saved = dict(os.environ)
    os.environ.update({k: ENV_L[k] for k in LENV_KEYS})
    f = m.Follower(fresh("ld-arm") + ".log", SLABEL, out=io.StringIO())
    outs = []
    try:
        f.load()
        f.cur.pop("was_active", None)          # what run() does on every arm
        for i, fixture in enumerate(prints):
            canned_print(fixture)
            before = len(f.out.getvalue())
            f.check_unit(time.time() + 60 * i)
            outs.append(f.out.getvalue()[before:].splitlines())
    finally:
        canned_print(None)
        os.environ.clear()
        os.environ.update(saved)
    return outs


def checks_one_arm_each(script, prints):
    """A fresh `follow --once` PROCESS per captured print, so every check is a new
    arm (the Monitor re-arms the follower every 30 minutes)."""
    log, outs = fresh("ld-arms") + ".log", []
    try:
        for fixture in prints:
            canned_print(fixture)
            outs.append(run(script, "follow", AGENT, "sched", "--once", "--log", log, "--unit", SLABEL,
                            env=ENV_L).stdout.splitlines())
    finally:
        canned_print(None)
    return outs


OK_LINE = f"DAEMON-OK {SLABEL} is active again"
RECOVERY = ["print-respawned-signal.txt", "print-guard-exit.txt", "print-kickstarted.txt"]


def probe_kickstart_recovers(script):
    o = checks_in_one_arm(script, RECOVERY)
    return (len(o) == 3 and o[0] == [] and len(o[1]) == 1 and "GUARD" in o[1][0]
            and "inactive/dead, result=success" in o[1][0] and o[2] == [OK_LINE])


def probe_kickstart_across_arms(script):
    o = checks_one_arm_each(script, RECOVERY)
    return len(o) == 3 and o[0] == [] and len(o[1]) == 1 and "GUARD" in o[1][0] and o[2] == []


def probe_throttled_crash_alerts(script):
    o = checks_in_one_arm(script, ["print-running.txt", "print-spawn-scheduled.txt",
                                   "print-respawned-signal.txt"])
    return (len(o) == 3 and o[0] == []
            and o[1] == [f"DAEMON-ALERT {SLABEL} is not active (activating/auto-restart, result=exit-code)"]
            and len(o[2]) == 1 and o[2][0].startswith(f"DAEMON-ALERT {SLABEL} restarted on its own 1 time(s)"))


def probe_killed_alerts(script):
    o = checks_in_one_arm(script, ["print-running.txt", "print-respawned-signal.txt"])
    return (len(o) == 2 and o[0] == [] and len(o[1]) == 1
            and o[1][0].startswith(f"DAEMON-ALERT {SLABEL} restarted on its own 1 time(s) since the last "
                                   f"check (active/running, result=signal)"))


check("after the GUARD stop, the kickstart its alert names is recovery: DAEMON-OK, not a restart "
      "(captured prints: runs 2 -> 3 -> 4)", probe_kickstart_recovers(SCRIPT),
      str(checks_in_one_arm(SCRIPT, RECOVERY)))
control("R: a rise after a stopped check counted as the unit's own restart", mutant(
    'and not self.cur.get("stopped")', ""), probe_kickstart_recovers)
check("...and a kickstart made while no follower ran (a new arm between) raises no restart alert",
      probe_kickstart_across_arms(SCRIPT), str(checks_one_arm_each(SCRIPT, RECOVERY)))
control("S: the stopped mark dropped on every arm, as was_active is", mutant(
    'self.cur.pop("was_active", None)\n', 'self.cur.pop("was_active", None)\n'
    '        self.cur.pop("stopped", None)\n'), probe_kickstart_across_arms)
check("a crash held in launchd's throttle (spawn scheduled) is alerted as not active, and its respawn "
      "as a restart of its own", probe_throttled_crash_alerts(SCRIPT))
control("W: every rise after a not-active check excused, launchd's own respawn included", mutant(
    'self.cur["stopped"] = s["active"] in ("inactive", "failed")', 'self.cur["stopped"] = not active'),
    probe_throttled_crash_alerts)
check("a kill -9 that launchd respawned between two checks is a restart of its own, result=signal",
      probe_killed_alerts(SCRIPT))

# refresh: the process's environment is unreadable (no environ file, macOS's
# shape), so the config the job was started with comes from its definition.
SPID = lstate()["loaded"][f"gui/{UID}"][SLABEL]["pid"]


def fake_process_noenv(pid):
    shutil.rmtree(os.path.join(PROC, str(pid)), ignore_errors=True)
    fake_process(pid, [PY_L, "-u", CANARY], [], os.path.join(HOME_, "product"), STARTED)
    os.remove(os.path.join(PROC, str(pid), "environ"))


def loaded_env(config):
    st = lstate()
    st["loaded"][f"gui/{UID}"][SLABEL]["env"]["SCHED_CONFIG"] = config
    lstate_put(st)


def refresh_l(*extra, script=SCRIPT):
    lcalls(clear=True)
    r = run(script, "refresh", *extra, env=ENV_L)
    return [c for c in lcalls() if c.split()[0] in ("bootout", "bootstrap", "kickstart")], r


def probe_definition_env(script):
    age_all()
    pid = lstate()["loaded"][f"gui/{UID}"][SLABEL]["pid"]
    fake_process_noenv(pid)
    loaded_env(ALT_CFG)
    os.utime(ALT_CFG, None)
    got, r = refresh_l(script=script)
    return got == [f"bootout gui/{UID}/{SLABEL}", f"bootstrap gui/{UID} {sp_path}"], f"{got} {r.stderr}"


fake_process_noenv(SPID)
loaded_env(ALT_CFG)
age_all()
got, r = refresh_l("--dry-run")
check("refresh --dry-run under launchd keeps a fresh job and says its config came from the job "
      "definition", got == [] and f"DRY-RUN keep {SLABEL}: " in r.stdout
      and "(config from job definition)" in r.stdout, r.stdout + r.stderr)
check("the config the launchd job was started with changed: refresh restarts it by bootout then "
      "bootstrap, never kickstart", *probe_definition_env(SCRIPT))
check("...and notes why in the job's log", f"DAEMON-REFRESH restarting {SLABEL}: " in open(LOGL).read())
_old = '    env, source, defn = S.proc_env(pid), "process", None\n'
control("V: the unreadable macOS process environment read as empty",
        mutant(_old, '    env, source, defn = S.proc_env(pid) or {}, "process", None\n'),
        lambda s: probe_definition_env(s)[0])
age_all()
fake_process_noenv(lstate()["loaded"][f"gui/{UID}"][SLABEL]["pid"])
loaded_env(ALT_CFG)
os.utime(DEFAULT_CFG, None)
got, _ = refresh_l()
check("...while the default config, which the job does not run with, changing restarts nothing "
      "(control: the decision is the definition's)", got == [], str(got))

# The refresh job as launchd runs it: the plist's EnvironmentVariables over the
# user's REAL home, which holds the LaunchAgents but, on a host whose host.json
# lives elsewhere, no host settings at the default path (HOME_L has none: HOST_L
# is outside it). Only this test's seams are added; FLEET_HOST_CONFIG comes from
# the plist or not at all.
LD_SEAMS = ("FLEET_SERVICE_BACKEND", "FLEET_LAUNCHCTL", "FAKE_LAUNCHD_STATE", "FAKE_LAUNCHD_CALLS",
            "FLEET_TRANSPORTS_DIR", "AGENT_DAEMONS_PROC")


def probe_refresh_as_launchd_runs_it(script):
    out = fresh("ld-refresh-plist")
    r = run(script, "render-units", "--units", "refresh", "--out", out, env=ENV_L)
    if r.returncode != 0:
        return False, f"render: {r.stderr}"
    p = plistlib.load(open(os.path.join(out, f"{RLABEL}.plist"), "rb"))
    env = {**{k: ENV_L[k] for k in LD_SEAMS}, "HOME": HOME_L, **p.get("EnvironmentVariables", {})}
    r = subprocess.run([sys.executable, script, "refresh", "--dry-run"], capture_output=True, text=True,
                       env=env)
    return r.returncode == 0 and SLABEL in r.stdout, f"exit {r.returncode}: {r.stdout}{r.stderr}"


def probe_refresh_without_host(script):
    absent = os.path.join(TMP, "no-such-host.json")
    r = run(script, "refresh", env={**ENV_L, "FLEET_HOST_CONFIG": absent})
    lines = r.stderr.splitlines()
    return (r.returncode == 3 and r.stdout == "" and len(lines) == 1 and absent in lines[0],
            f"exit {r.returncode}: {r.stdout!r} {r.stderr!r}")


check("the refresh job, run with its plist's environment and the user's real HOME, finds this "
      "install's jobs through the FLEET_HOST_CONFIG the plist names",
      *probe_refresh_as_launchd_runs_it(SCRIPT))
_hc = "    <key>FLEET_HOST_CONFIG</key>\n    <string>@HOST_CONFIG@</string>\n"
control("H: the refresh plist names no FLEET_HOST_CONFIG",
        tree(template_edits={"agent-daemons-refresh.plist.in": [(_hc, "")]}),
        lambda s: probe_refresh_as_launchd_runs_it(s)[0])
check("refresh with no host settings exits 3 with ONE line naming the file it looked for, and "
      "prints nothing else", *probe_refresh_without_host(SCRIPT))
control("N: refresh that does not read the host settings first",
        mutant("    fleetlib().paths.host()\n    S = svc()\n", "    S = svc()\n"),
        lambda s: probe_refresh_without_host(s)[0])

st = lstate()
st["loaded"][f"gui/{UID}"][SLABEL].update(state="not running", last_exit="1")
st["loaded"][f"gui/{UID}"][SLABEL].pop("pid", None)
lstate_put(st)
r = run(SCRIPT, "status", AGENT, env=ENV_L)
check("status <agent> exits 1 naming the configured job that is down",
      r.returncode == 1 and any(l.startswith("DOWN") and "sched" in l for l in r.stdout.splitlines()),
      r.stdout + r.stderr)
lcalls(clear=True)
r = run(SCRIPT, "--uninstall", AGENT, env=ENV_L)
check("--uninstall <agent> boots its jobs out and removes their plists; the refresh job stays",
      r.returncode == 0 and f"bootout gui/{UID}/{SLABEL}" in lcalls() and not os.path.exists(sp_path)
      and os.path.exists(os.path.join(LA, f"{RLABEL}.plist")), f"{r.stdout}{r.stderr} {lcalls()}")
r = run(SCRIPT, "--uninstall", env=ENV_L)
check("--uninstall with no agent also boots out and removes the refresh job: nothing is left",
      r.returncode == 0 and os.listdir(LA) == [] and not lstate()["loaded"].get(f"gui/{UID}"),
      f"{r.stdout}{r.stderr} {os.listdir(LA)} {lstate()}")
set_units({UNIT: {**ACTIVE, "MainPID": "4242"}})
r = run(SCRIPT, "status", AGENT, env=ENV)
check("status <agent> under systemd reads the same table: the configured scheduler active, exit 0",
      r.returncode == 0 and f"agent-sched@{AGENT}.service\tactive/running pid=4242" in r.stdout, r.stdout + r.stderr)
set_units({})
r = run(SCRIPT, "status", AGENT, env=ENV)
check("...and exit 1 naming it once its unit is gone",
      r.returncode == 1 and f"DOWN  sched\tagent-sched@{AGENT}.service" in r.stdout, r.stdout + r.stderr)

# === LIVE. a real LaunchAgent, in a macOS CI job only =========================
print("--- LIVE. launchd on this machine ---")
# A LIVE run killed before its finally leaves its job loaded, and KeepAlive keeps
# it running in the runner's session. Its label carries that run's pid, so no later
# run's finally reaches it: LIVE starts by booting out every smoke label in the
# domain, whatever its pid. The check below runs everywhere; it fails both a
# matcher keyed on one pid and one that takes any com.agent-fleet-test job.
SMOKE_LABEL = re.compile(r"\bcom\.agent-fleet-test\.smoke[\w.-]*")


def stale_smoke_labels(domain_print):
    return sorted(set(SMOKE_LABEL.findall(domain_print)))


_dp = ("gui/501 = {\n\tservices = {\n\t\t     598      -   \tcom.apple.Finder\n"
       "\t\t     812      -   \tcom.agent-fleet-test.smoke4242.sched.smoke\n"
       "\t\t       0     78   \tcom.agent-fleet-test.smoke77.sched.smoke\n"
       "\t\t     900      -   \tcom.agent-fleet-test.sched.ada\n\t}\n}\n")
check("LIVE's start finds every smoke job an earlier run left loaded, whatever its pid, and no other job",
      stale_smoke_labels(_dp) == ["com.agent-fleet-test.smoke4242.sched.smoke",
                                  "com.agent-fleet-test.smoke77.sched.smoke"], str(stale_smoke_labels(_dp)))


def live_smoke():
    import signal
    sys.path.insert(0, os.path.join(FLEET, "lib"))
    from fleetlib import services as S
    lhome = os.path.join(TMP, "live-home")
    os.makedirs(os.path.join(lhome, "Library", "LaunchAgents"))
    prefix = f"com.agent-fleet-test.smoke{os.getpid()}"
    lc = "/bin/launchctl"
    host = os.path.join(TMP, "live-host.json")
    with open(host, "w") as f:
        json.dump({"schema": 1, "agents_root": os.path.join(TMP, "live-agents"), "fleet_checkout": FLEET,
                   "claims_dir": os.path.join(TMP, "claims"), "launchd_prefix": prefix,
                   "launchd_domain": "gui"}, f)
    saved = dict(os.environ)
    os.environ.update({"FLEET_SERVICE_BACKEND": "launchd", "FLEET_HOST_CONFIG": host, "HOME": lhome})
    for k in ("FLEET_LAUNCHCTL", "AGENT_DAEMONS_PROC", "FLEET_PROC"):
        os.environ.pop(k, None)
    agents = os.path.join(TMP, "live-agents")
    os.makedirs(os.path.join(agents, "smoke", "product"))
    os.makedirs(os.path.join(agents, "smoke", "state", "daemons"))
    flag, smoke = os.path.join(TMP, "live-exit0"), os.path.join(TMP, "live-smoke.py")
    with open(smoke, "w") as f:
        f.write("import os, sys, time\nprint('up', os.getpid(), os.environ.get('SCHED_CONFIG'), flush=True)\n"
                f"while not os.path.exists({flag!r}):\n    time.sleep(0.2)\nsys.exit(0)\n")
    label = S.unit("job", "smoke", "sched")
    log = os.path.join(agents, "smoke", "state", "daemons", "sched.log")
    subs = live_subs(agents, smoke, label, host)
    plist = os.path.join(str(S.unit_dir()), S.unit_file(label))
    with open(plist, "wb") as f:
        f.write(S.render("agent-sched.plist.in", open(os.path.join(HERE, "agent-sched.plist.in")).read(),
                         subs, "smoke"))

    def wait(pred, secs):
        end = time.time() + secs
        while time.time() < end:
            s = S.status(label)
            if pred(s):
                return s
            time.sleep(0.25)
        return S.status(label)

    def raw():
        return subprocess.run([lc, "print", S.domain() + "/" + label], capture_output=True, text=True).stdout

    for stale in stale_smoke_labels(subprocess.run([lc, "print", S.domain()], capture_output=True, text=True).stdout):
        r = subprocess.run([lc, "bootout", S.domain() + "/" + stale], capture_output=True, text=True)
        print(f"LIVE: booted out {stale}, left by an earlier run (exit {r.returncode})")
    try:
        S.enable(label, now=True)
        s1 = wait(lambda s: s["active"] == "active" and s["pid"] > 0, 15)
        check("LIVE (gui domain): bootstrap starts the job", s1["active"] == "active", f"{s1} {raw()}")
        # The shim execs the script a moment after launchd reports the pid: wait for
        # the script's own line. argv[0] is not compared: a framework Python (the
        # runner's, Homebrew's) re-execs itself as its Python.app binary, which
        # rewrites argv[0] and keeps the pid and the rest of argv.
        up = f"up {s1['pid']} {agents}/smoke/config/scheduler.json"
        end = time.time() + 15
        while time.time() < end and not (os.path.exists(log) and up in open(log).read()):
            time.sleep(0.2)
        argv = S.proc_argv(s1["pid"])
        check("LIVE: the exec shim became the job: the pid runs the script, with the plist's config, "
              "its output in the log",
              bool(argv) and argv[1:] == ["-u", smoke] and up in open(log).read(),
              f"{argv} {open(log).read() if os.path.exists(log) else '<no log>'}")
        d = S.definition(label)
        check("LIVE: the definition read from launchctl print carries the job's environment",
              d and d["source"] == "loaded" and d["env"].get("SCHED_CONFIG") == f"{agents}/smoke/config/scheduler.json",
              f"{d} {raw()}")
        os.kill(s1["pid"], signal.SIGKILL)
        s2 = wait(lambda s: s["active"] == "active" and s["pid"] not in (0, s1["pid"]), 25)
        check("LIVE: KeepAlive respawns the job after kill -9, and status counts the restart",
              s2["active"] == "active" and s2["pid"] != s1["pid"] and s2["restarts"] >= 1, f"{s2} {raw()}")
        open(flag, "w").close()
        s3 = wait(lambda s: s["active"] != "active", 15)
        time.sleep(12)
        s3 = S.status(label)
        check("LIVE: an exit 0 (the GUARD's) is not respawned: inactive, result success, 12 s later",
              s3["active"] == "inactive" and s3["result"] == "success" and s3["pid"] == 0, f"{s3} {raw()}")
        os.remove(flag)
        S.restart(label)
        s4 = wait(lambda s: s["active"] == "active" and s["pid"] > 0, 15)
        check("LIVE: restart (bootout, then bootstrap) brings it back", s4["active"] == "active", f"{s4} {raw()}")
        S.disable(label)
        os.remove(plist)
        gone = subprocess.run([lc, "print", S.domain() + "/" + label], capture_output=True, text=True)
        check("LIVE: disable boots it out; launchd holds nothing of it",
              S.status(label)["load"] == "not-found" and "Could not find service" in gone.stdout + gone.stderr,
              gone.stdout + gone.stderr)
    finally:
        subprocess.run([lc, "bootout", S.domain() + "/" + label], capture_output=True)
        os.environ.clear()
        os.environ.update(saved)


def live_subs(agents, smoke, label, host):
    """LIVE's own values for every placeholder of agent-sched.plist.in. They are
    LIVE's, not agent-daemons.py's (its script is the smoke script), so a placeholder
    a template gains needs a value here too: the check below renders with them on
    every system, because LIVE itself runs in a macOS CI job only."""
    return {"FLEET": FLEET, "PYTHON": sys.executable, "LABEL": label, "AGENTS_ROOT": agents, "AGENT": "smoke",
            "PROJECT_DIR": "product", "JOB": "sched", "SCRIPT": smoke, "CONFIG": "config/scheduler.json",
            "CONFIG_ENV": "SCHED_CONFIG", "HOST_CONFIG": host,
            "PATH": f"{os.path.dirname(sys.executable)}:/usr/bin:/bin:/usr/sbin:/sbin"}


def live_render(subs):
    sys.path.insert(0, os.path.join(FLEET, "lib"))
    from fleetlib import services
    try:
        return plistlib.loads(services.render("agent-sched.plist.in", open(os.path.join(HERE, "agent-sched.plist.in"))
                                              .read(), subs, "smoke")), ""
    except Exception as e:
        return {}, f"{type(e).__name__}: {e}"


_lp, _lerr = live_render(live_subs(os.path.join(TMP, "live-agents"), os.path.join(TMP, "live-smoke.py"),
                                   "com.agent-fleet-test.smoke1.sched.smoke", os.path.join(TMP, "live-host.json")))
check("LIVE's substitutions fill every placeholder of agent-sched.plist.in, its host settings included",
      _lp.get("EnvironmentVariables", {}).get("FLEET_HOST_CONFIG") == os.path.join(TMP, "live-host.json"),
      _lerr or str(_lp))


LIVE_SKIPPED = ("SKIPPED LIVE: no GUI login session for this user on this runner (launchctl print gui/<uid> "
                "fails, fleetlib.services.gui_session), so bootstrapping, respawning and booting out a real "
                "LaunchAgent is NOT covered here")


def live_gate(platform, ci, gui_session):
    """What LIVE does here: "not-run" off a macOS CI job, without asking
    `gui_session`; "skip" in one whose user has no GUI login session, where the
    bootstrap fails (user/<uid>: 5, Input/output error); "run" otherwise."""
    if platform != "darwin" or not ci:
        return "not-run"
    return "run" if gui_session() else "skip"


_asked = []


def _session(answer):
    def ask():
        _asked.append(answer)
        return answer
    return ask


check("LIVE off a macOS CI job is NOT RUN, and never asks whether there is a GUI login session "
      "(negative control: the skip below cannot fire on Linux)",
      [live_gate("linux", True, _session(False)), live_gate("darwin", False, _session(False))]
      == ["not-run", "not-run"] and _asked == [], str(_asked))
check("LIVE in a macOS CI job runs when its user has a GUI login session, and is SKIPPED when it has none",
      [live_gate("darwin", True, _session(True)), live_gate("darwin", True, _session(False))]
      == ["run", "skip"] and _asked == [True, False], str(_asked))
check("LIVE's skip line says SKIPPED, names the missing session and that LIVE is NOT covered",
      LIVE_SKIPPED.startswith("SKIPPED LIVE: no GUI login session") and "NOT covered here" in LIVE_SKIPPED)

sys.path.insert(0, os.path.join(FLEET, "lib"))
from fleetlib import services as live_services  # noqa: E402

LIVE = live_gate(sys.platform, os.environ.get("GITHUB_ACTIONS") == "true", live_services.gui_session)
if LIVE == "run":
    live_smoke()
elif LIVE == "skip":
    print(LIVE_SKIPPED)
else:
    print("[NOT RUN] LIVE: a real LaunchAgent is bootstrapped in a macOS CI job only "
          "(sys.platform darwin and GITHUB_ACTIONS=true)")

# === OC. the opencode supervisor, its bridge and opencode-facts ===============
# Plan T5's acceptance, item by item: every check name starts with its item
# number. The server is OC_STUB, a stand-in for `opencode serve` answering the
# endpoints the supervisor and opencode-facts read. It accepts ONLY the Basic
# credential its control.json names (the literal OC_PASSWORD), never the
# OPENCODE_PASSWORD it is handed: a supervisor that read the password file raw
# would hand both sides the same wrong value, and a stub that trusted it would let
# that through, so item 16's control could not go red. It re-reads control.json
# on every request, so a test steers it mid-run, and appends every request to
# requests.jsonl, which is what every check reads. Every supervisor runs from an
# oc_tree() (its own bin/fleet and the two pin files render() and
# pinned_version() read) in a process group of its own; the stub is in that group
# because the supervisor starts it in its own (design 3.3 step 5), and the
# section's finally kills every group whatever happened, so nothing outlives the
# run. The clock is a file (--clock): every stored epoch and every epoch in an id
# is read from it, so a test moves time by writing it.
print("--- OC. agent-daemons.py opencode and opencode-facts against a stub server ---")
sys.path.insert(0, os.path.join(FLEET, "lib"))
from fleetlib import opencode as oc_lib  # noqa: E402
from fleetlib import services as oc_services  # noqa: E402

OC_STUB = r'''#!@PYTHON@
"""A stand-in for `opencode serve`, for agent-daemons.test.py's section OC only."""
import base64
import http.server
import json
import os
import signal
import sys
import threading
import time

D = os.path.dirname(os.path.abspath(__file__))
LOCK = threading.Lock()
COUNT, MODELS = {}, {}


def control():
    try:
        with open(os.path.join(D, "control.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def stopped(signum, frame):
    with open(os.path.join(D, "signals.log"), "a") as f:
        f.write(f"{signum}\n")
    os._exit(0)


def nth(name, items):
    """The next reading of the scripted sequence `name`; its last one repeats."""
    with LOCK:
        i = COUNT.get(name, 0)
        COUNT[name] = i + 1
    return items[min(i, len(items) - 1)]


def root(sid, c):
    info = {"id": sid, "cost": 0.0, "model": MODELS.get(sid),
            "tokens": {"input": 0, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}}}
    info.update(c.get("root", {}))
    return info


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        return status

    def do_GET(self):
        self.serve("GET")

    def do_POST(self):
        self.serve("POST")

    def serve(self, method):
        c = control()
        path, _, query = self.path.partition("?")
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n)) if n else None
        want = c.get("password")
        if want is None:
            want = os.environ.get("OPENCODE_PASSWORD", "")
        token = base64.b64encode(f"opencode:{want}".encode()).decode()
        if self.headers.get("Authorization") != "Basic " + token:
            status = self.send(401, {"error": "unauthorized"})
        else:
            status = self.route(method, path, body, c)
        with LOCK, open(os.path.join(D, "requests.jsonl"), "a") as f:
            f.write(json.dumps({"method": method, "path": path, "query": query, "body": body,
                                "status": status, "t": time.time()}) + "\n")

    def route(self, method, path, body, c):
        pin = c["pin"]
        parts = path.split("/")
        if path == "/api/info":
            return self.send(200, {"version": c.get("version", "2.5.1"), "pid": os.getpid()})
        if path == "/api/model/default":
            r = nth("default", c.get("default") or [{k: v for k, v in pin.items() if k != "variant"}])
            if isinstance(r, dict) and "status" in r:
                return self.send(r["status"], {"error": "scripted"})
            return self.send(200, {"location": {}, "data": r})
        if parts[:3] == ["", "api", "agent"] and len(parts) == 4:
            r = nth("agent", c.get("agent") or [pin])
            if isinstance(r, dict) and "status" in r:
                return self.send(r["status"], {"error": "scripted"})
            return self.send(200, {"data": {"name": parts[3], "model": r}})
        if path == "/api/session" and method == "POST":
            MODELS.setdefault(body["id"], c.get("session_model") or body["model"])
            return self.send(200, {"data": root(body["id"], c)})
        if path == "/api/session":
            if c.get("list_status"):
                return self.send(c["list_status"], {"error": "scripted"})
            listed = [dict(s) for s in c.get("sessions", [])]
            if c.get("root_in_list", True):
                for sid in MODELS:
                    info = root(sid, c)
                    if "root_list_cost" in c:
                        info["cost"] = c["root_list_cost"]
                    listed.insert(0, info)
            return self.send(200, {"data": listed, "cursor": None})
        if path == "/api/session/active":
            return self.send(200, {"data": {sid: {} for sid in c.get("active", [])}})
        if path in ("/api/permission/request", "/api/form"):
            return self.send(200, {"data": []})
        if parts[:3] == ["", "api", "session"] and len(parts) == 4:
            if c.get("get_status"):
                return self.send(c["get_status"], {"error": "scripted"})
            if parts[3] in MODELS:
                return self.send(200, {"data": root(parts[3], c)})
            return self.send(404, {"error": "no session " + parts[3]})
        if parts[:3] == ["", "api", "session"] and len(parts) == 5 and parts[3] in MODELS:
            if parts[4] == "model" and method == "POST":
                if not c.get("sticky_model"):
                    MODELS[parts[3]] = body["model"]
                return self.send(200, {"data": True})
            if parts[4] == "message":
                return self.send(200, {"data": c.get("messages", [])})
            if parts[4] in ("prompt", "synthetic") and method == "POST":
                status = c.get("post_status", 200)
                for part, scripted in c.get("post_status_match", {}).items():
                    if part in body["id"]:
                        status = scripted
                if status == 200:
                    return self.send(200, {"data": {"id": body["id"]}})
                return self.send(status, {"error": f"scripted {status}"})
        return self.send(404, {"error": "no route " + path})


signal.signal(signal.SIGTERM, stopped)
with open(os.path.join(D, "starts.log"), "a") as f:
    f.write(json.dumps({"pid": os.getpid(), "cwd": os.getcwd(), "argv": sys.argv[1:]}) + "\n")
with open(os.path.join(D, "env.json"), "w") as f:
    json.dump(dict(os.environ), f)
for sid in control().get("known", []):
    MODELS[sid] = control()["pin"]
if control().get("print_password"):
    print("stub: the password is " + os.environ.get("OPENCODE_PASSWORD", "") + ", said aloud", flush=True)
server = http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), Handler)
server.daemon_threads = True
server.serve_forever()
'''

# bin/fleet of an oc_tree(): `session-check` does what $OC_TEST_SESSION_CHECK
# says. The supervisor hands its own environment (credentials removed) to the
# check, so each agent's unit environment picks its own behaviour.
OC_FLEET = '''#!/bin/sh
case "$OC_TEST_SESSION_CHECK" in
  print) echo "NOTICE-X" ;;
  fail) echo "boom" >&2; exit 1 ;;
  sleep) exec sleep 30 ;;
esac
exit 0
'''

OC_PIN = {"providerID": "openai", "id": "gpt-6.3-astra", "variant": "high"}
OC_DEFAULT = {"providerID": "openai", "id": "gpt-6.3-astra"}
OC_FALLBACK = {"providerID": "openai", "id": "gpt-6.2-sol-healthcare"}
OC_MODEL = "openai/gpt-6.3-astra"
OC_PASSWORD = "probe-password"
OC_KEY = "sk-FAKE-opencode-test"
OC_T0 = "2026-12-17T12:00:00Z"
OC_SWITCHES = ("OPENCODE_DISABLE_CLAUDE_CODE_SKILLS", "OPENCODE_DISABLE_MODELS_FETCH",
               "OPENCODE_DISABLE_FREE_MODELS", "OPENCODE_DISABLE_PROJECT_CONFIG",
               "OPENCODE_DISABLE_AUTOUPDATE")
OC_PROCS = []          # every process group this section starts; its finally kills them all


def oc_epoch(iso):
    return int(datetime.datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ")
               .replace(tzinfo=datetime.timezone.utc).timestamp())


def oc_stamp(iso):
    return iso.replace("-", "").replace(":", "").rstrip("Z")


def oc_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def add_units(units):
    try:
        with open(STATE) as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    state.update(units)
    set_units(state)


def oc_tree(script_text=None, models=True, providers=True):
    """tree() plus what the opencode mode reads from its fleet tree: the pin
    files (render() refuses without models.json or providers.json, design 3.3,
    3.5) and a bin/fleet for the session check. None when the subject could not
    be built."""
    p = tree(script_text)
    if p is None:
        return None
    d = os.path.dirname(os.path.dirname(p))
    os.makedirs(os.path.join(d, "systemd", "opencode"))
    names = ["package.json"] + ["models.json"] * models + ["providers.json"] * providers
    for name in names:
        shutil.copy(os.path.join(HERE, "opencode", name), os.path.join(d, "systemd", "opencode", name))
    os.makedirs(os.path.join(d, "bin"))
    with open(os.path.join(d, "bin", "fleet"), "w") as f:
        f.write(OC_FLEET)
    os.chmod(os.path.join(d, "bin", "fleet"), 0o755)
    return p


def oc_mutant(old, new):
    src = open(SCRIPT).read()
    return oc_tree(src.replace(old, new)) if src.count(old) == 1 else None


def oc_lib_mutant(module, old, new):
    """oc_tree() with a COPY of lib/ in place of the link to the real library,
    lib/fleetlib/<module> carrying the edit: the mutant of a rule the library
    holds, which oc_mutant() cannot reach (a mutant written through the link
    would change the real file). None when `old` does not occur exactly once."""
    p = oc_tree()
    if p is None:
        return None
    lib = os.path.join(os.path.dirname(os.path.dirname(p)), "lib")
    os.unlink(lib)
    shutil.copytree(os.path.join(FLEET, "lib"), lib, ignore=shutil.ignore_patterns("__pycache__"))
    target = os.path.join(lib, "fleetlib", module)
    with open(target) as f:
        src = f.read()
    if src.count(old) != 1:
        return None
    with open(target, "w") as f:
        f.write(src.replace(old, new))
    return p


def oc_boot_text(oc, jobs="sched"):
    """BOOT as design 3.3 step 8 words it: the oracle, restated on purpose."""
    charter = os.path.join(oc.project, ".claude", "agents", f"{oc.agent}.md")
    return ("You are Fake Agent, started by your service on the opencode harness. Your charter is your "
            "system prompt and is already loaded; its source file is " + charter + ", and there is no "
            "other charter file. If you had an earlier conversation, it was resumed. A tool call the "
            "restart cut off shows as an error saying it was cancelled or interrupted: run it again if it "
            "is still needed. Before anything else, load the agent skill. Every path a skill gives you is "
            "absolute: use it exactly as written, never a $HOME-relative form of it, because your shell's "
            "HOME is not your agent home. Your scheduler and chat watcher lines (" + jobs + ") reach you as "
            "messages by themselves: there is no follower to arm and no Monitor tool here. Never start "
            "opencode yourself: fleet scripts reach your own server. Then carry on with the duties your "
            "charter names.")


def oc_idle(outcome, error_type=None, message="", at=1):
    m = {"id": f"msg_idle{at}", "type": "idle", "time": {"created": at}, "outcome": outcome}
    if error_type:
        m["error"] = {"type": error_type, "message": message}
    return m


def oc_compaction(n, status="completed", reason="auto", error=None):
    m = {"id": f"msg_cmp{n}", "type": "compaction", "time": {"created": 1797508800000 + n},
         "status": status, "reason": reason}
    if error:
        m["error"] = {"message": error}
    return m


class OC:
    """One opencode agent: its home under ROOT, its stub's directory and its
    supervisor, started as often as a test needs (a restart is stop + start)."""

    def __init__(self, script=None, control=None, env=None, follow=("sched",), password=OC_PASSWORD + "\n",
                 limits=None, variant="high", clock=OC_T0, charter=True, credentials=True, bridge=None,
                 model_secs=10, check_secs=10):
        # Every deadline is generous unless a case measures it: a start whose
        # readings settle returns at the match, so a long deadline costs nothing,
        # and a short one refuses a loaded machine's start at random.
        self.model_secs, self.check_secs = model_secs, check_secs
        self.script = script or OC_SCRIPT
        self.agent = os.path.basename(fresh("oc"))
        self.home = os.path.join(ROOT, self.agent)
        self.project = os.path.join(self.home, "product")
        self.p = oc_lib.paths(self.home)
        self.dir = fresh("stub")
        os.makedirs(self.dir)
        self.binary = os.path.join(self.dir, "opencode")
        with open(self.binary, "w") as f:
            f.write(OC_STUB.replace("@PYTHON@", sys.executable, 1))
        os.chmod(self.binary, 0o755)
        self.clock_file = os.path.join(self.dir, "clock")
        self.set_clock(clock)
        self.control = {"password": OC_PASSWORD, "pin": dict(OC_PIN)}
        self.set(**(control or {}))
        os.makedirs(os.path.join(self.project, ".claude", "agents"))
        os.makedirs(os.path.join(self.home, ".claude"))
        with open(os.path.join(self.project, ".claude", "fleet.json"), "w") as f:
            f.write("{}\n")
        if charter:
            with open(os.path.join(self.project, ".claude", "agents", f"{self.agent}.md"), "w") as f:
                f.write(f"---\nname: {self.agent}\ndescription: a test agent\n---\nYou are a test agent.\n")
        os.makedirs(os.path.dirname(self.p.credential_file), mode=0o700)
        if credentials:
            with open(self.p.credential_file, "w") as f:
                f.write(f"# the provider key\nOPENAI_API_KEY={OC_KEY}\n")
            os.chmod(self.p.credential_file, 0o600)
        if password is not None:
            with open(self.p.password_file, "w") as f:
                f.write(password)
            os.chmod(self.p.password_file, 0o600)
        if bridge is not None:
            os.makedirs(self.p.root)
            with open(self.p.bridge_state, "w") as f:
                f.write(bridge if isinstance(bridge, str) else json.dumps(bridge))
        self.log = os.path.join(self.home, "state", "daemons", "sched.log")
        os.makedirs(os.path.dirname(self.log))
        open(self.log, "w").close()
        add_units({f"agent-{job}@{self.agent}.service": dict(ACTIVE) for job in ("sched", "slack-watch")})
        self.port = oc_port()
        self.env = dict(ENV, CLAUDE_CONFIG_DIR=os.path.join(self.home, ".claude"),
                        FLEET_OPENCODE_PORT=str(self.port), FLEET_OPENCODE_MODEL=OC_MODEL,
                        FLEET_OPENCODE_VARIANT=variant, OPENAI_API_KEY=OC_KEY,
                        SECRET_PROBE="probe-value-not-for-the-server")
        if limits is not None:
            self.env["FLEET_OPENCODE_SPEND_LIMITS"] = limits
        self.env.update(env or {})
        self.follow = follow
        self.out_path = os.path.join(self.dir, "supervisor.out")
        self.proc = None
        self.req_mark = self.out_mark = 0

    @property
    def sid(self):
        return f"ses_fleet_{self.agent}_{oc_stamp(OC_T0)}"

    def set(self, **kw):
        self.control.update(kw)
        tmp = os.path.join(self.dir, "control.json.tmp")
        with open(tmp, "w") as f:
            json.dump(self.control, f)
        os.replace(tmp, os.path.join(self.dir, "control.json"))

    def unset(self, *keys):
        for k in keys:
            self.control.pop(k, None)
        self.set()

    def set_clock(self, when):
        self.now = oc_epoch(when) if isinstance(when, str) else int(when)
        with open(self.clock_file + ".tmp", "w") as f:
            f.write(str(self.now))
        os.replace(self.clock_file + ".tmp", self.clock_file)

    def argv(self, *extra):
        argv = [sys.executable, self.script, "opencode", self.agent, "--name", "Fake Agent"]
        for job in self.follow:
            argv += ["--follow", job]
        return argv + ["--binary", self.binary, "--clock", self.clock_file, "--loop-secs", "0.05",
                       "--pass-secs", "0.1", "--model-secs", str(self.model_secs),
                       "--session-check-secs", str(self.check_secs), *extra]

    def spawn(self, argv, out):
        with open(out, "a") as f:
            p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                 env={k: v for k, v in self.env.items() if v is not None},
                                 start_new_session=True)
        OC_PROCS.append(p)
        return p

    def start(self, *extra):
        self.req_mark = len(self.reqs(everything=True))
        self.out_mark = len(self.out())
        self.proc = self.spawn(self.argv(*extra), self.out_path)
        return self

    def out(self):
        try:
            with open(self.out_path) as f:
                return f.read()
        except FileNotFoundError:
            return ""

    def lines(self):
        """The supervisor's output lines since the last start()."""
        return [line for line in self.out()[self.out_mark:].splitlines() if line.strip()]

    def reqs(self, everything=False):
        """The stub's complete request records, since the last start() unless
        `everything` (a line still being written is left out)."""
        try:
            with open(os.path.join(self.dir, "requests.jsonl")) as f:
                text = f.read()
        except FileNotFoundError:
            return []
        rs = [json.loads(line) for line in text.split("\n")[:-1]]
        return rs if everything else rs[self.req_mark:]

    def posts(self, part="", ok=None):
        """The item posts (prompt, synthetic) since the last start whose id is
        `part` (a whole id, msg_...) or holds it (a fragment): the body plus `kind`
        and the `status` the stub answered. A whole id never matches by
        containment: a line's id ending _12 is inside one ending _123."""
        out = []
        for r in self.reqs():
            kind = r["path"].rsplit("/", 1)[-1]
            mid = r["body"]["id"] if r["method"] == "POST" and kind in ("prompt", "synthetic") else None
            if mid is not None and (mid == part if part.startswith("msg_") else part in mid):
                if ok is None or (r["status"] == 200) == ok:
                    out.append(dict(r["body"], kind=kind, status=r["status"]))
        return out

    def wait(self, pred, secs=15.0):
        """`pred()` once it is truthy, or its last value at `secs`, or as soon as
        the supervisor has exited: everything it caused is written by then (it
        stops the stub before it exits), so waiting on a dead one only turns a
        fast red into a slow one. No caller reads a timed-out wait as a pass."""
        end = time.monotonic() + secs
        while True:
            done = getattr(self, "proc", None) is not None and self.proc.poll() is not None
            v = pred()
            if v or done or time.monotonic() >= end:
                return v
            time.sleep(0.05)

    def booted(self, secs=20.0):
        return self.wait(lambda: self.posts("_boot_", ok=True), secs)

    def passes(self):
        return sum(1 for r in self.reqs() if r["method"] == "GET" and r["path"].endswith("/message"))

    def settle(self, n=4):
        """Wait until the bridge has run `n` more 5 s passes (each reads the
        messages once), or its supervisor has exited: a dead one runs none, and
        the caller's own assertions say what that means."""
        k = self.passes()
        return self.wait(lambda: self.passes() >= k + n or self.proc.poll() is not None)

    def bridge(self):
        try:
            with open(self.p.bridge_state) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def spend(self):
        return (self.bridge() or {}).get("spend") or {}

    def cursor(self):
        with open(self.log + ".cursor") as f:
            return json.load(f)

    def line(self, text):
        """Append a line to the followed sched log; its end offset."""
        with open(self.log, "a") as f:
            f.write(text + "\n")
        return os.path.getsize(self.log)

    def line_id(self, end):
        cur = self.cursor()
        return f"msg_fleet_{oc_stamp(OC_T0)}_sched_{cur['born']}_{cur['gen']}_{end}"

    def stub_env(self):
        try:
            with open(os.path.join(self.dir, "env.json")) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def starts(self):
        try:
            with open(os.path.join(self.dir, "starts.log")) as f:
                return [json.loads(line) for line in f if line.strip()]
        except FileNotFoundError:
            return []

    def signals(self):
        try:
            with open(os.path.join(self.dir, "signals.log")) as f:
                return f.read().split()
        except FileNotFoundError:
            return []

    def code(self, secs=15.0):
        """The supervisor's exit code; None while it still runs after `secs`."""
        try:
            return self.proc.wait(secs)
        except subprocess.TimeoutExpired:
            return None

    def stop(self, secs=25.0):
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
        rc = self.code(secs)
        self.kill()
        return rc

    def kill(self):
        oc_kill(self.proc)

    def refused(self, *extra, secs=20.0):
        """(exit code, output lines, whether a server started) of a start expected to refuse."""
        self.start(*extra)
        # A server start already decides it: the start was not refused.
        self.wait(lambda: self.starts(), secs)
        rc = self.proc.poll()
        self.kill()
        return rc, self.lines(), bool(self.starts())

    def session_unit(self, active="active", limits=None, variant="high"):
        env = (f"FLEET_AGENT_HARNESS=opencode FLEET_OPENCODE_PORT={self.port} FLEET_OPENCODE_MODEL={OC_MODEL} "
               f"FLEET_OPENCODE_VARIANT={variant}" + (f" FLEET_OPENCODE_SPEND_LIMITS={limits}" if limits else ""))
        add_units({oc_services.unit("session", self.agent): {
            "LoadState": "loaded", "ActiveState": active, "SubState": "running", "Result": "success",
            "NRestarts": "0", "MainPID": "0", "Environment": env}})

    def serve(self):
        """The stub on its own, as the agent's server with no supervisor (opencode-facts)."""
        p = subprocess.Popen([self.binary, "serve", "--hostname", "127.0.0.1", "--port", str(self.port)],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             env={"OPENCODE_PASSWORD": OC_PASSWORD, "PATH": os.environ.get("PATH", "")},
                             start_new_session=True)
        OC_PROCS.append(p)
        self.wait(lambda: oc_listening(self.port), 10)
        return p

    def facts(self, script=None):
        """(the opencode-facts object or None, its exit code, the run)."""
        r = run(script or self.script, "opencode-facts", self.agent, "--clock", self.clock_file)
        try:
            return json.loads(r.stdout), r.returncode, r
        except ValueError:
            return None, r.returncode, r


def oc_listening(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def oc_kill(proc):
    """Kill the process group `proc` leads (the supervisor and the stub it
    started), by that exact group id."""
    if proc is None:
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        pass


def oc_read(path):
    with open(path, "rb") as f:
        return f.read()


# --- predicates: each reads one property off a run; a check and its control share it

def oc_env_exact(oc):
    """Item 3: the stub's environment holds exactly design 3.3 step 4's keys,
    with their values. PATH is the login PATH, which the shell environment
    render() wrote carries too. The two keys in `added` are set by the stub's
    own process at its start (macOS sets __CF_USER_TEXT_ENCODING in every
    process, PEP 538 may set LC_CTYPE), whatever environment it was given, so
    they are not read as the supervisor's: on macOS CI the stub reported
    __CF_USER_TEXT_ENCODING while the environment start_server builds holds no
    such key. A leak of the supervisor's own environment is still caught, by
    SECRET_PROBE, which only that environment holds."""
    env = oc.stub_env()
    if env is None:
        return False
    try:
        records = oc_read(oc.p.shell_env).split(b"\0")
        path = next(r.split(b"=", 1)[1].decode() for r in records if r.startswith(b"PATH="))
    except (OSError, StopIteration):
        return False
    p = oc.p
    want = {"PATH": path, "LANG": oc.env.get("LANG") or "C.UTF-8", "HOME": oc.home,
            "XDG_CONFIG_HOME": str(p.xdg_config), "XDG_DATA_HOME": str(p.xdg_data),
            "XDG_STATE_HOME": str(p.xdg_state), "XDG_CACHE_HOME": str(p.xdg_cache), "TMPDIR": str(p.tmp),
            "OPENCODE_PTY_SOCKET_DIR": str(p.pty), "OPENCODE_PASSWORD": OC_PASSWORD,
            "FLEET_OPENCODE_SHELL_ENV": str(p.shell_env), "OPENAI_API_KEY": OC_KEY,
            "OPENCODE_MODELS_PATH": str(p.catalog_file), **dict.fromkeys(OC_SWITCHES, "1")}
    added = {"__CF_USER_TEXT_ENCODING", "LC_CTYPE"} - set(want)
    return {k: v for k, v in env.items() if k not in added} == want


def oc_catalog_named(oc):
    """Item 3 (T4b): the server was handed OPENCODE_MODELS_PATH, and the file it
    names holds exactly the empty catalog (R10)."""
    path = (oc.stub_env() or {}).get("OPENCODE_MODELS_PATH")
    return bool(path) and os.path.isfile(path) and oc_read(path) == b"{}\n"


def oc_boot_ok(oc, text):
    boots = oc.posts("_boot_")
    return (len(boots) == 1 and boots[0]["status"] == 200 and boots[0]["kind"] == "prompt"
            and boots[0]["id"] == f"msg_fleet_{oc_stamp(OC_T0)}_boot_{oc.now}" and boots[0]["text"] == text
            and "description" not in boots[0] and boots[0]["resume"] is True and boots[0]["delivery"] == "steer")


def oc_redacted(oc):
    out = oc.out()
    return "stub: the password is <redacted>, said aloud" in out and OC_PASSWORD not in out


def oc_charter_text(oc):
    try:
        return oc_read(os.path.join(oc.p.agents_dir, f"{oc.agent}.md")).decode()
    except OSError:
        return ""


def oc_line_pending(oc):
    """Item 5: a line the stub answers 503 is tried again with the same id while
    the cursor stays; once the stub recovers it is posted with that id and the
    cursor moves past it. (tried, stayed, recovered, moved)."""
    # The cursor first takes every line already in the log: it is saved after the
    # stub has answered, so a line the caller has just seen posted may not be
    # counted yet, and `before` would then move under the 503.
    oc.wait(lambda: oc.cursor()["offset"] == os.path.getsize(oc.log), 5)
    # 503 first: a pass between the append and the switch would deliver the
    # line at once, and the check would red at random.
    oc.set(post_status=503)
    end = oc.line("line two")
    lid = oc.line_id(end)
    before = oc.cursor()["offset"]
    # A cursor past the line already decides it: it was counted as delivered.
    oc.wait(lambda: len(oc.posts(lid)) >= 2 or oc.cursor()["offset"] == end, 10)
    tried = len(oc.posts(lid)) >= 2
    stayed = oc.cursor()["offset"] == before and all(p["status"] == 503 for p in oc.posts(lid))
    if not (tried and stayed):
        oc.set(post_status=200)
        return tried, stayed, False, False
    oc.set(post_status=200)
    recovered = bool(oc.wait(lambda: oc.posts(lid, ok=True), 20))
    moved = bool(oc.wait(lambda: oc.cursor()["offset"] == end, 5))
    return tried, stayed, recovered, moved


def oc_booted(oc):
    return bool(oc.posts("_boot_", ok=True))


def oc_run_probe(script, body, reached=None, **kw):
    """Run `body(oc)` on a new agent whose supervisor is `script`, and always kill
    it. With `reached`, this is a control's probe, and it returns True - the
    control then reads NO VERDICT - unless `reached(oc)` holds after the body:
    positive evidence that the mutant got as far as the property it breaks. A
    mutant that died before that point (a typo, an import, a start that never
    reached BOOT) fails every probe, and without this a control would report
    that crash as the defect it is there to see."""
    if script is None:
        return None
    oc = OC(script=script, **kw)
    try:
        result = body(oc)
        if reached is not None and not reached(oc):
            return True
        return result
    finally:
        oc.kill()


def oc_section():
    global OC_SCRIPT
    OC_SCRIPT = oc_tree()
    stamp = oc_stamp(OC_T0)
    t0 = oc_epoch(OC_T0)

    # --- items 1, 14 (the refused values) and 15: refusals before any server ---
    bad_limits = [("daily=0", "daily=0 holds the agent for ever: leave the window out to switch it off"),
                  ("daily=5,daily=6", "daily named twice"), ("hourly=5", "not <window>=<dollars>[,...]"),
                  ("total=1e3", "not <window>=<dollars>[,...]"), ("total=2300.001", "not <window>=<dollars>[,...]"),
                  ("total=-1", "not <window>=<dollars>[,...]"), ("total=12345678", "not <window>=<dollars>[,...]"),
                  ("total=2300\n", "not <window>=<dollars>[,...]")]
    cases = [
        ("the launchd backend", dict(env={"FLEET_SERVICE_BACKEND": "launchd"}),
         lambda oc: "OPENCODE-CONFIG the opencode harness runs on Linux only in this release"),
        ("a wrong CLAUDE_CONFIG_DIR", dict(env={"CLAUDE_CONFIG_DIR": os.path.join(TMP, "elsewhere", ".claude")}),
         lambda oc: "OPENCODE-CONFIG CLAUDE_CONFIG_DIR="),
        ("a missing port", dict(env={"FLEET_OPENCODE_PORT": None}),
         lambda oc: "OPENCODE-CONFIG FLEET_OPENCODE_PORT=None"),
        ("a non-numeric port", dict(env={"FLEET_OPENCODE_PORT": "http"}),
         lambda oc: "OPENCODE-CONFIG FLEET_OPENCODE_PORT='http'"),
        ("a malformed model", dict(env={"FLEET_OPENCODE_MODEL": "gpt-6.3-astra"}),
         lambda oc: "OPENCODE-CONFIG FLEET_OPENCODE_MODEL='gpt-6.3-astra'"),
        ("a missing credential file", dict(credentials=False),
         lambda oc: f"OPENCODE-CONFIG the credential file {oc.p.credential_file} is missing"),
        ("a missing own charter", dict(charter=False),
         lambda oc: f"OPENCODE-CONFIG the agent's own charter {oc.project}/.claude/agents/{oc.agent}.md is missing"),
        ("an unknown --follow job", dict(follow=("sched", "nosuch")), lambda oc: "OPENCODE-CONFIG --follow 'nosuch'"),
        ("a --follow job named Sched", dict(follow=("Sched",)), lambda oc: "OPENCODE-CONFIG --follow 'Sched'"),
        ("an unparseable bridge.json", dict(bridge="{not json"),
         lambda oc: f"OPENCODE-CONFIG {oc.p.bridge_state}: unreadable: "),
        ("a bridge.json of the wrong shape (\"hold\": 5)", dict(bridge={"hold": 5}),
         lambda oc: f"OPENCODE-CONFIG {oc.p.bridge_state}: unreadable: "),
    ] + [(f"FLEET_OPENCODE_SPEND_LIMITS={v!r}", dict(limits=v),
          (lambda r: lambda oc: f"OPENCODE-CONFIG FLEET_OPENCODE_SPEND_LIMITS: {r}")(r)) for v, r in bad_limits]
    for name, kw, want in cases:
        oc = OC(**kw)
        before = oc_read(oc.p.bridge_state) if "bridge" in kw else None
        rc, lines, started = oc.refused()
        exact = name.startswith("FLEET_OPENCODE_SPEND_LIMITS")
        check(f"1 {name}: exit 2, ONE line naming the cause, and no server started",
              rc == 2 and len(lines) == 1 and (lines[0] == want(oc) if exact else lines[0].startswith(want(oc)))
              and not started, f"rc={rc} lines={lines} started={started}")
        if before is not None:
            check(f"1 {name}: the file is left unchanged", oc_read(oc.p.bridge_state) == before)

    def entry_reached(script):
        """Both modes, run as their units run them, get past opencode_lib() to a
        refusal of their own: exit 2 and its line, never a traceback."""
        rc, lines, _ = OC(script=script, env={"FLEET_SERVICE_BACKEND": "launchd"}).refused()
        r = run(script, "opencode-facts", "nobody-here")
        return (rc == 2 and lines == ["OPENCODE-CONFIG the opencode harness runs on Linux only in this release"]
                and r.returncode == 2 and "Traceback" not in r.stderr
                and r.stderr.startswith("opencode-facts: nobody-here does not run on the opencode harness")), \
            (rc, lines, r.returncode, r.stderr[-600:])
    ok, detail = entry_reached(OC_SCRIPT)
    check("1 the real entry point reaches opencode_lib(): `opencode` and `opencode-facts` refuse with their own "
          "line and exit 2", ok, str(detail))
    control("OCL opencode_lib() importing with `import fleetlib.<module>`, which makes fleetlib a local name "
            "(UnboundLocalError on every start)",
            oc_mutant('    fleetlib()\n    return importlib.import_module("fleetlib.opencode"), '
                      'importlib.import_module("fleetlib.opencode_home")\n',
                      "    fleetlib()\n    import fleetlib.opencode\n    import fleetlib.opencode_home\n"
                      "    return fleetlib.opencode, fleetlib.opencode_home\n"),
            lambda s: (lambda r: r[0] or "UnboundLocalError" not in r[1][3])(entry_reached(s)))

    def limit_refusal(script):
        """The refusal, or, for a control, no verdict unless the mutant got as
        far as starting a server (positive evidence the refusal was its subject)."""
        rc, lines, started = OC(script=script, limits="daily=0").refused()
        return not started
    control("OC1 a FLEET_OPENCODE_SPEND_LIMITS never parsed (the refusal's subject): a server starts",
            oc_mutant('            self.limits = parse_spend_limits(env.get("FLEET_OPENCODE_SPEND_LIMITS"))',
                      '            self.limits = parse_spend_limits(None)'), limit_refusal)

    oc = OC().start()
    first_booted = oc.booted()
    second = os.path.join(oc.dir, "second.out")
    p2 = oc.spawn(oc.argv(), second)
    try:
        rc2 = p2.wait(20)
    except subprocess.TimeoutExpired:
        rc2 = None
    oc_kill(p2)
    lines2 = [line for line in open(second).read().splitlines() if line.strip()]
    check("1 a second supervisor started while the first holds the lock: exit 2, one line, no second server",
          first_booted and rc2 == 2 and len(lines2) == 1
          and lines2[0] == f"OPENCODE-CONFIG another supervisor holds {oc.p.lock}" and len(oc.starts()) == 1,
          f"rc={rc2} lines={lines2} starts={len(oc.starts())}")
    oc.stop()

    def follow_lock_held(script):
        oc = OC(script=script)
        lock = os.open(oc.log + ".follow.lock", os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            rc, lines, started = oc.refused()
        finally:
            os.close(lock)
        # Step 3 renders first, so its OPENCODE-RENDER line comes before the refusal.
        return (rc == 1 and lines[-1:] == [f"OPENCODE-BRIDGE another follower already delivers {oc.log}; "
                                           "the unit tries again"]
                and all(line.startswith("OPENCODE-RENDER ") for line in lines[:-1]) and not started), \
            (rc, lines, started)
    ok, detail = follow_lock_held(OC_SCRIPT)
    check("1 a follow lock another process holds: exit 1 (not 2), its line after step 3's render, and no server",
          ok, str(detail))
    control("OC1L the follow lock not taken: the start goes on to a server",
            oc_mutant("            lock = take_follow_lock(log)\n",
                      "            lock = take_follow_lock(log) or 0\n"),
            lambda s: (lambda r: r[0] or not r[1][2])(follow_lock_held(s)))

    def models_missing(script):
        oc = OC(script=script)
        rc, lines, started = oc.refused()
        return rc == 3 and len(lines) == 1 and lines[0].startswith("OPENCODE-ENVIRONMENT ") \
            and "models.json" in lines[0] and not started, (rc, lines, started)
    ok, detail = models_missing(oc_tree(models=False))
    check("15 a fleet tree without systemd/opencode/models.json: exit 3, OPENCODE-ENVIRONMENT, no server",
          ok, str(detail))
    src = open(SCRIPT).read()
    old15 = ('            self.fail(3, f"OPENCODE-ENVIRONMENT {e}")\n'
             '        self.log("OPENCODE-RENDER "')
    control("OC15 render()'s EnvironmentFault exited 2, like a refusal",
            oc_tree(src.replace(old15, old15.replace("fail(3", "fail(2")), models=False)
            if src.count(old15) == 1 else None,
            lambda s: (lambda r: r[0] or not any(line.startswith("OPENCODE-ENVIRONMENT ") for line in r[1][1]))(
                models_missing(s)))

    # T4b: providers.json is a release file like models.json (design 3.5): the
    # pinned model's provider key is read from it, so without it the start is a
    # host fault, exit 3, before any server. OC15P is OC15's mutant on this
    # tree; OC15Q runs the same predicate on the whole tree, where a server
    # starts, so the check cannot pass for any reason but the missing file.
    def providers_missing(script):
        rc, lines, started = OC(script=script).refused()
        return rc == 3 and len(lines) == 1 and lines[0].startswith("OPENCODE-ENVIRONMENT ") \
            and "providers.json" in lines[0] and not started, (rc, lines, started)
    ok, detail = providers_missing(oc_tree(providers=False))
    check("15 a fleet tree without systemd/opencode/providers.json: exit 3, OPENCODE-ENVIRONMENT naming it, "
          "no server", ok, str(detail))
    control("OC15P render()'s EnvironmentFault for providers.json exited 2, like a refusal",
            oc_tree(src.replace(old15, old15.replace("fail(3", "fail(2")), providers=False)
            if src.count(old15) == 1 else None,
            lambda s: (lambda r: r[0] or not any(line.startswith("OPENCODE-ENVIRONMENT ") for line in r[1][1]))(
                providers_missing(s)))
    control("OC15Q the same predicate on a tree WITH providers.json (a server starts)", oc_tree(),
            lambda s: (lambda r: r[0] or not r[1][2])(providers_missing(s)))

    # --- items 2, 3, 4, 5, 8, 9, 11, 12, 16: one start, then the bridge ---
    oc = OC(control={"print_password": True}, env={"OC_TEST_SESSION_CHECK": "print"})
    os.makedirs(oc.p.pty)
    os.chmod(oc.p.pty, 0o755)
    oc.start()
    booted = oc.booted()
    check("16 the start reaches BOOT: the supervisor and the stub agree on the password read stripped "
          "(the stub accepts only opencode:probe-password)", bool(booted), oc.out()[-2000:])
    modes = {d: (stat.S_IMODE(os.stat(getattr(oc.p, d)).st_mode) if os.path.isdir(getattr(oc.p, d)) else None)
             for d in ("tmp", "pty", "xdg_config", "xdg_data", "xdg_state", "xdg_cache")}
    check("16 tmp, pty and the four XDG directories exist, each mode 700; pty, left at 755, is 700",
          all(m == 0o700 for m in modes.values()), str(modes))
    check("2 a password file that exists is left alone: same bytes, mode 600",
          oc_read(oc.p.password_file) == (OC_PASSWORD + "\n").encode()
          and stat.S_IMODE(os.stat(oc.p.password_file).st_mode) == 0o600)
    check("3 the server's environment is exactly design 3.3 step 4's (SECRET_PROBE, in the supervisor's, "
          "is not in it)", oc_env_exact(oc), str(sorted(oc.stub_env() or {})))
    check("3 OPENCODE_MODELS_PATH names a file holding exactly {} (render() writes it at step 3; any other "
          "object would be opencode's whole catalog)", oc_catalog_named(oc), str(oc.stub_env()))
    start = oc.starts()[0] if oc.starts() else {}
    check("5 (step 5) the server is `serve --hostname 127.0.0.1 --port <port>`, in <home>/<project-dir>",
          start.get("argv") == ["serve", "--hostname", "127.0.0.1", "--port", str(oc.port)]
          and os.path.realpath(start.get("cwd", "")) == os.path.realpath(oc.project), str(start))
    check("4 BOOT is posted once, a prompt, id msg_fleet_<stamp>_boot_<epoch>, no description, steer, "
          "resume true, its exact text, NOTICE-X after a blank line",
          oc_boot_ok(oc, oc_boot_text(oc) + "\n\nNOTICE-X"), json.dumps(oc.posts("_boot_"))[:1500])
    check("9 a stub line printing the password reaches the supervisor's output as <redacted>",
          oc_redacted(oc), oc.out()[-1500:])
    ensure = [r for r in oc.reqs() if r["method"] == "POST" and r["path"] == "/api/session"]
    check("12 ensure_session's body carries the pinned Model.Ref, the agent, the title and the location",
          len(ensure) == 1 and ensure[0]["body"] == {"id": oc.sid, "title": "Fake Agent", "agent": oc.agent,
                                                     "model": OC_PIN, "location": {"directory": oc.project}},
          str(ensure))
    reads = [r for r in oc.reqs() if r["method"] == "GET" and
             (r["path"] == "/api/model/default" or r["path"].startswith("/api/agent/"))]
    check("12 both model reads carry location[directory]=<home>/<project-dir>",
          any(r["path"] == "/api/model/default" for r in reads) and any(r["path"].startswith("/api/agent/")
                                                                        for r in reads)
          and all(urllib.parse.parse_qs(r["query"]) == {"location[directory]": [oc.project]} for r in reads),
          str(reads[:3]))
    check("12 readings that all equal the pin start with no OPENCODE-MODEL line",
          booted and "OPENCODE-MODEL" not in oc.out())
    check("11 FLEET_OPENCODE_VARIANT=high reaches render() as variant=\"high\" (the rendered charter's model)",
          '"variant": "high"' in oc_charter_text(oc), oc_charter_text(oc)[:400])
    check("14 the start logs OPENCODE-SPEND limits, off for a window with no limit",
          f"OPENCODE-SPEND limits daily=off weekly=off monthly=off total=off; counted $0.00 since {OC_T0}"
          in oc.lines(), str(oc.lines()))
    end1 = oc.line("line one")
    got = oc.wait(lambda: oc.posts("_sched_", ok=True))
    cur = oc.cursor()
    first = got[0] if got else {}
    check("5 a line appended to a followed log is posted: synthetic, id msg_fleet_<stamp>_sched_<born>_<gen>_"
          "<offset>, description sched, metadata {fleet: job, born, gen, offset}, steer, resume true",
          first.get("id") == f"msg_fleet_{stamp}_sched_{cur['born']}_{cur['gen']}_{end1}"
          and first.get("kind") == "synthetic" and first.get("text") == "line one"
          and first.get("description") == "sched" and first.get("delivery") == "steer"
          and first.get("resume") is True
          and first.get("metadata") == {"fleet": {"job": "sched", "born": cur["born"], "gen": cur["gen"],
                                                  "offset": end1}}, json.dumps(first))
    tried, stayed, recovered, moved = oc_line_pending(oc)
    check("5 while the stub answers 503 the line is posted again with the same id and the cursor stays",
          tried and stayed, f"tried={tried} stayed={stayed}")
    check("5 ...and once the stub recovers it is posted with that id, and only then the cursor moves",
          recovered and moved, f"recovered={recovered} moved={moved}")
    oc.set(post_status=409)
    end3 = oc.line("line three")
    id3 = oc.line_id(end3)
    dropped = oc.wait(lambda: f"OPENCODE-BRIDGE dropped {id3}: 409 " in oc.out())
    oc.set(post_status=200)
    end4 = oc.line("line four")
    got4 = oc.wait(lambda: oc.posts(oc.line_id(end4), ok=True))
    # A wait, not one read: the stub records a post after it has answered it, and
    # the follower saves its cursor after that answer too, so the record can be
    # seen before the cursor is written, and on a slow runner it is.
    moved4 = bool(oc.wait(lambda: oc.cursor()["offset"] == end4, 5))
    check("5 a line the stub answers 409 is logged as dropped, and the next line is still delivered",
          bool(dropped) and bool(got4) and moved4, f"cursor {oc.cursor()} " + oc.out()[-800:])
    oc.set(messages={"not": "a list"})
    raised = oc.wait(lambda: "OPENCODE-BRIDGE TypeError: " in oc.out())
    oc.settle(2)
    alive = oc.proc.poll() is None and oc_listening(oc.port)
    oc.set(messages=[])
    check("8 an exception raised in the loop is logged (OPENCODE-BRIDGE <type>: ...), and the server keeps "
          "running", bool(raised) and alive, oc.out()[-800:])
    rc = oc.stop()
    check("8 on SIGTERM the stub receives SIGTERM and the supervisor exits 0",
          rc == 0 and "15" in oc.signals(), f"rc={rc} signals={oc.signals()}")

    def env_probe(oc):
        oc.start()
        oc.booted()
        return oc_env_exact(oc)
    control("OC3 the server's environment built on the supervisor's own (SECRET_PROBE reaches the server)",
            oc_mutant("        env = dict(self.credential_env)\n",
                      "        env = dict(os.environ, **self.credential_env)\n"),
            lambda s: oc_run_probe(s, env_probe, reached=oc_booted))
    no_catalog = oc_mutant('                    "OPENCODE_MODELS_PATH": str(p.catalog_file)})\n', "                    })\n")
    control("OC3M the server's environment without OPENCODE_MODELS_PATH (opencode keeps its bundled catalog: "
            "a subagent can name any of its models)", no_catalog,
            lambda s: oc_run_probe(s, env_probe, reached=oc_booted))

    def catalog_probe(oc):
        oc.start()
        oc.booted()
        return oc_catalog_named(oc)
    control("OC3C the catalog check against that mutant", no_catalog,
            lambda s: oc_run_probe(s, catalog_probe, reached=oc_booted))

    def notice_probe(oc):
        oc.start()
        oc.booted()
        return oc_boot_ok(oc, oc_boot_text(oc) + "\n\nNOTICE-X")
    control("OC4 the session-check's notice not appended to BOOT",
            oc_mutant('                text += "\\n\\n" + r.stdout.strip()\n', "                pass\n"),
            lambda s: oc_run_probe(s, notice_probe, reached=oc_booted, env={"OC_TEST_SESSION_CHECK": "print"}))

    def redact_probe(oc):
        oc.start()
        oc.booted()
        return oc_redacted(oc)
    # The mutant is in replace_secrets(), which opencode-facts uses too: the
    # supervisor's output going unredacted with it shows redact() keeps no copy.
    control("OC9 the supervisor's output not redacted",
            oc_mutant("    for s in secrets:\n", "    for s in ():\n"),
            lambda s: oc_run_probe(s, redact_probe, reached=oc_booted, control={"print_password": True}))

    def raw_probe(oc):
        oc.start()
        return bool(oc.booted(8))
    control("OC16 the password file read raw (its newline kept): 401, and BOOT is never posted",
            oc_mutant("            password = O.read_password(self.home)\n",
                      "            password = open(p.password_file).read()\n"),
            lambda s: oc_run_probe(s, raw_probe, reached=lambda oc: any(r["status"] == 401 for r in oc.reqs())))

    def variant_probe(oc):
        oc.start()
        oc.booted()
        return '"variant": "high"' in oc_charter_text(oc)
    control("OC11 FLEET_OPENCODE_VARIANT never passed to render()",
            oc_mutant("variant=self.variant, overlay=overlay", "variant=None, overlay=overlay"),
            lambda s: oc_run_probe(s, variant_probe, reached=oc_booted))

    def pending_probe(oc):
        oc.start()
        oc.booted()
        oc.line("line one")
        oc.wait(lambda: oc.posts("_sched_", ok=True))
        tried, stayed, recovered, moved = oc_line_pending(oc)
        return tried and stayed and recovered and moved
    control("OC5 a line the server did not take counted as delivered (no DeliveryPending): the cursor moves "
            "past it and it is never posted",
            oc_mutant("            raise DeliveryPending(msg_id)\n        b.posted = True\n",
                      "            return\n        b.posted = True\n"),
            lambda s: oc_run_probe(s, pending_probe, reached=oc_booted))

    def sigterm_probe(oc):
        oc.start()
        oc.booted()
        oc.proc.send_signal(signal.SIGTERM)
        return bool(oc.wait(lambda: "15" in oc.signals(), 4))
    control("OC8T the server not sent SIGTERM at a stop",
            oc_mutant("            srv.send_signal(signal.SIGTERM)\n", "            pass\n"),
            lambda s: oc_run_probe(s, sigterm_probe, reached=oc_booted))

    def exception_probe(oc):
        oc.start()
        oc.booted()
        oc.set(messages={"not": "a list"})
        raised = oc.wait(lambda: "OPENCODE-BRIDGE TypeError: " in oc.out(), 5)
        oc.settle(2)
        return bool(raised) and oc.proc.poll() is None and oc_listening(oc.port)
    control("OC8E an exception in the loop not caught: the supervisor stops the server and exits",
            oc_mutant("            except Exception as e:\n                self.log(f\"OPENCODE-BRIDGE ",
                      "            except ZeroDivisionError as e:\n                self.log(f\"OPENCODE-BRIDGE "),
            lambda s: oc_run_probe(s, exception_probe, reached=oc_booted))

    def died_probe(oc):
        oc.start()
        oc.booted()
        os.kill(oc.starts()[0]["pid"], signal.SIGKILL)
        rc = oc.code(8)
        return rc == 1 and "OPENCODE-SERVER exited" in oc.out(), rc
    ok, rc = oc_run_probe(OC_SCRIPT, died_probe)
    check("8 when the stub dies the supervisor exits 1", ok, f"rc={rc}")
    control("OC8D a dead server not noticed",
            oc_mutant("        if self.server is not None and self.server.poll() is not None:\n",
                      "        if False:\n"),
            lambda s: oc_run_probe(s, lambda oc: died_probe(oc)[0], reached=oc_booted))

    # --- items 2 (creation) and 11 (an empty variant) ---
    def created_probe(oc):
        oc.start()
        oc.booted()
        try:
            st = os.stat(oc.p.password_file)
        except FileNotFoundError:
            return False
        return (stat.S_IMODE(st.st_mode) == 0o600 and len(oc_read(oc.p.password_file).strip()) >= 32
                and f"OPENCODE-PASSWORD created {oc.p.password_file}" in oc.lines())
    fresh_kw = dict(password=None, variant="", control={"password": None, "pin": dict(OC_DEFAULT),
                                                        "session_model": dict(OC_DEFAULT, variant="default")})
    oc = OC(**fresh_kw)
    check("2 an absent opencode-password is created, mode 600, a token, and logged by path",
          created_probe(oc), oc.out()[-800:])
    check("11 an empty FLEET_OPENCODE_VARIANT reaches render() as None: the rendered charter names no variant",
          "variant" not in oc_charter_text(oc) and '"model": "gpt-6.3-astra"' in oc_charter_text(oc),
          oc_charter_text(oc)[:400])

    def no_variant(oc):
        """R8 with nothing pinned: a session reading variant "default" is the pin.
        The start logs no OPENCODE-MODEL and posts no .../model, and opencode-facts
        prints every reading with no #variant and no problem."""
        oc.session_unit(variant="")
        facts, rc, r = oc.facts()
        moved = [q for q in oc.reqs() if q["method"] == "POST" and q["path"].endswith("/model")]
        return (facts is not None and "OPENCODE-MODEL" not in oc.out() and not moved
                and facts["model"] == dict.fromkeys(("pinned", "default", "agent", "session"), OC_MODEL)
                and facts["problem"] is None), (facts and facts["model"], facts and facts["problem"], moved)
    ok, detail = no_variant(oc)
    check("12 (R8) no variant pinned and a session reading variant \"default\": no OPENCODE-MODEL line, no "
          "POST .../model, and opencode-facts prints all readings with no #variant, problem null", ok, str(detail))
    oc.stop()

    def no_variant_probe(oc):
        oc.start()
        oc.booted()
        return no_variant(oc)[0]
    control("OC12V a variant \"default\" read as a variant (fake/m1#default)",
            oc_mutant('    return None if v in (None, "default") else v\n', "    return v\n"),
            lambda s: oc_run_probe(s, no_variant_probe, reached=oc_booted, **fresh_kw))
    # Its evidence is the creation line, not BOOT: a file created 644 is refused at
    # step 2 by the supervisor's own mode check (plan T5a), so this mutant never
    # boots, and BOOT as evidence would leave the control no verdict to give.
    control("OC2 the password file created with mode 644",
            oc_mutant("os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)", "os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)"),
            lambda s: oc_run_probe(s, created_probe, **fresh_kw,
                                   reached=lambda oc: f"OPENCODE-PASSWORD created {oc.p.password_file}" in oc.lines()))

    # --- item 4: a session check that fails or hangs ---
    for mode, why in (("fail", "OPENCODE-SESSION-CHECK failed: exit 1: boom"),
                      ("sleep", "OPENCODE-SESSION-CHECK failed: timed out after 2 s")):
        oc = OC(env={"OC_TEST_SESSION_CHECK": mode}, check_secs=2).start()
        oc.booted()
        check(f"4 a session check that {'exits 1' if mode == 'fail' else 'sleeps past the timeout'}: BOOT "
              f"is posted without a notice and `{why}` is logged",
              oc_boot_ok(oc, oc_boot_text(oc)) and why in oc.lines(), str(oc.lines()))
        oc.stop()

    # --- item 12: the model check ---
    def settles(oc):
        oc.start()
        booted = oc.booted()
        return bool(booted) and "OPENCODE-MODEL" not in oc.out(), oc.out()[-600:]
    settle_kw = dict(control={"default": [None, None, OC_FALLBACK, OC_FALLBACK, OC_DEFAULT],
                              "agent": [{"status": 404}, OC_PIN]})
    ok, detail = oc_run_probe(OC_SCRIPT, settles, **settle_kw)
    check("12 default null twice, the fallback twice, then the pin, and the agent 404 once: the start goes "
          "on with no OPENCODE-MODEL line", ok, detail)
    reads_once = oc_mutant("            self.sleep(MODEL_POLL_SECS)\n",
                           '            self.fail(2, "OPENCODE-MODEL refused: read once")\n')
    read_once = lambda oc: "OPENCODE-MODEL refused: read once" in oc.out()  # noqa: E731 - the mutant's own line
    control("OC12 each model reading read once", reads_once,
            lambda s: oc_run_probe(s, lambda oc: settles(oc)[0], reached=read_once, **settle_kw))

    def refuses_at_deadline(oc, want):
        oc.start()
        rc = oc.code(20)
        reads = [r["t"] for r in oc.reqs() if r["path"] == "/api/model/default"]
        # The last read comes at the deadline or past it, never more than one
        # poll interval (0.5 s) before it, whatever the machine's load.
        late = len(reads) >= 2 and reads[-1] - reads[0] >= oc.model_secs - 0.6
        return (rc == 2 and want in oc.lines() and late and "15" in oc.signals()), (rc, oc.lines(), late)
    for name, kw, want in (
            ("a default that keeps naming another id", dict(control={"default": [OC_FALLBACK]}, model_secs=2),
             "OPENCODE-MODEL refused: default openai/gpt-6.2-sol-healthcare, agent openai/gpt-6.3-astra#high, "
             "pinned openai/gpt-6.3-astra#high"),
            ("an agent model that keeps another variant",
             dict(control={"agent": [dict(OC_PIN, variant="low")]}, model_secs=2),
             "OPENCODE-MODEL refused: default openai/gpt-6.3-astra, agent openai/gpt-6.3-astra#low, "
             "pinned openai/gpt-6.3-astra#high")) + tuple(
            (f"(R8) with high pinned, an agent reading of variant {form}", dict(control={"agent": [ref]},
                                                                                 model_secs=2),
             "OPENCODE-MODEL refused: default openai/gpt-6.3-astra, agent openai/gpt-6.3-astra, "
             "pinned openai/gpt-6.3-astra#high")
            for form, ref in (('"default"', dict(OC_DEFAULT, variant="default")),
                              ("null", dict(OC_DEFAULT, variant=None)), ("absent", dict(OC_DEFAULT)))):
        ok, detail = oc_run_probe(OC_SCRIPT, lambda oc: refuses_at_deadline(oc, want), **kw)
        check(f"12 {name}: OPENCODE-MODEL refused at the deadline, not before it, the stub stopped, exit 2",
              ok, str(detail))
    control("OC12D the model refused at the first differing reading, before the deadline", reads_once,
            lambda s: oc_run_probe(s, lambda oc: refuses_at_deadline(
                oc, "OPENCODE-MODEL refused: read once")[0], reached=read_once,
                control={"default": [OC_FALLBACK]}, model_secs=2))

    def moves(oc, old="openai/gpt-6.2-sol-healthcare"):
        oc.start()
        booted = oc.booted()
        moved = [r for r in oc.reqs() if r["method"] == "POST" and r["path"] == f"/api/session/{oc.sid}/model"]
        return (bool(booted) and len(moved) == 1 and moved[0]["body"] == {"model": OC_PIN}
                and f"OPENCODE-MODEL session moved {old} -> openai/gpt-6.3-astra#high" in oc.lines()), \
            (moved, oc.lines())
    ok, detail = oc_run_probe(OC_SCRIPT, moves, control={"session_model": OC_FALLBACK})
    check("12 a session whose data.model differs gets exactly one POST /api/session/{sid}/model with the pin, "
          "and the start goes on", ok, str(detail))
    ok, detail = oc_run_probe(OC_SCRIPT, lambda oc: moves(oc, "openai/gpt-6.3-astra"),
                              control={"session_model": dict(OC_DEFAULT, variant="default")})
    check("12 (R8) with high pinned, a session reading variant \"default\" is a mismatch: one POST .../model "
          "and the start goes on", ok, str(detail))
    control("OC12M the session never moved to the pin",
            oc_mutant("            self.client.set_session_model(sid, self.pin)\n", "            pass\n"),
            lambda s: oc_run_probe(s, lambda oc: moves(oc)[0],
                                   reached=lambda oc: "OPENCODE-MODEL session moved" in oc.out(),
                                   control={"session_model": OC_FALLBACK}))

    def sticky(oc):
        oc.start()
        # A BOOT already decides it: the start went on.
        oc.wait(lambda: oc.posts("_boot_"), 20)
        rc = oc.proc.poll()
        return rc == 2 and "15" in oc.signals() and any(
            line.startswith("OPENCODE-MODEL refused: session openai/gpt-6.2-sol-healthcare") for line in oc.lines()), \
            (rc, oc.lines())
    ok, detail = oc_run_probe(OC_SCRIPT, sticky, control={"session_model": OC_FALLBACK, "sticky_model": True})
    check("12 a session that keeps the old model after the move: the stub stopped, exit 2", ok, str(detail))
    control("OC12S the session re-read not compared after the move",
            oc_mutant("            if not model_matches(now_model, self.pin):\n                self.fail(2, f\"OPENCODE-MODEL refused: session",
                      "            if False:\n                self.fail(2, f\"OPENCODE-MODEL refused: session"),
            lambda s: oc_run_probe(s, lambda oc: sticky(oc)[0], reached=oc_booted,
                                   control={"session_model": OC_FALLBACK, "sticky_model": True}))

    # --- items 6 and 17: the provider hold and FLEET-PROVIDER-RETRY ---
    quota = [oc_idle("failed", "provider.quota", "quota exceeded")]
    retry_text = ("FLEET-PROVIDER-RETRY: the provider refused your last turn (provider.quota: quota exceeded); "
                  "lines received meanwhile follow.")

    def hold_line(oc):
        """Enter the provider hold; (held, the next line's post)."""
        oc.set(messages=quota)
        held = oc.wait(lambda: (oc.bridge() or {}).get("hold"))
        end = oc.line("held line")
        got = oc.wait(lambda: oc.posts(oc.line_id(end), ok=True))
        return held, (got or [{}])[0]

    oc = OC().start()
    oc.booted()
    held, post = hold_line(oc)
    check("6 a newest idle failed/provider.quota enters the hold: bridge.json hold {type, message, since}, "
          "OPENCODE-HOLD logged", held == {"type": "provider.quota", "message": "quota exceeded", "since": t0}
          and "OPENCODE-HOLD provider.quota: quota exceeded" in oc.lines(), f"{held} {oc.lines()}")
    check("6 ...and the next line goes resume:false", post.get("resume") is False, json.dumps(post))
    oc.set_clock(t0 + 899)
    oc.settle()
    check("17 no FLEET-PROVIDER-RETRY before since + 900", not oc.posts("_providerretry_"))
    oc.set(post_status_match={"_providerretry_": 503})
    oc.set_clock(t0 + 900)
    rid = f"msg_fleet_{stamp}_providerretry_{t0 + 900}"
    tried = oc.wait(lambda: len(oc.posts(rid)) >= 2)
    check("17 the retry, due at since + 900, is posted with id providerretry_<since + 900>; a 503 posts the "
          "same id again at the next pass, and last_retry stays null",
          tried and all(p["status"] == 503 for p in oc.posts("_providerretry_"))
          and (oc.bridge() or {}).get("last_retry") is None, json.dumps(oc.posts("_providerretry_"))[:600])
    oc.set_clock(t0 + 950)
    oc.set(post_status_match={})
    accepted = oc.wait(lambda: oc.posts("_providerretry_", ok=True))
    oc.settle()
    ok_retries = oc.posts("_providerretry_", ok=True)
    check("6 exactly one FLEET-PROVIDER-RETRY is accepted: resume true, steer, description provider, its text",
          bool(accepted) and len(ok_retries) == 1 and ok_retries[0]["id"] == rid and ok_retries[0]["resume"] is True
          and ok_retries[0]["delivery"] == "steer" and ok_retries[0]["description"] == "provider"
          and ok_retries[0]["text"] == retry_text, json.dumps(ok_retries))
    check("17 once accepted, last_retry is that pass's time", (oc.bridge() or {}).get("last_retry") == t0 + 950,
          str(oc.bridge()))
    oc.set_clock(t0 + 1849)
    oc.settle()
    none_early = len(oc.posts("_providerretry_", ok=True)) == 1
    oc.set_clock(t0 + 1850)
    nxt = oc.wait(lambda: oc.posts(f"_providerretry_{t0 + 1850}", ok=True))
    check("17 ...and the next id is providerretry_<that pass's time + 900>, posted no earlier",
          none_early and bool(nxt), json.dumps(oc.posts("_providerretry_"))[:800])
    oc.set(messages=[oc_idle("succeeded", at=2)])
    cleared = oc.wait(lambda: (oc.bridge() or {}).get("hold") is None)
    end = oc.line("free line")
    got = oc.wait(lambda: oc.posts(oc.line_id(end), ok=True))
    check("6 a newest idle succeeded clears the hold (last_retry null) and the next line goes resume:true",
          cleared and (oc.bridge() or {}).get("last_retry") is None and got and got[0]["resume"] is True,
          str(oc.bridge()))
    oc.stop()

    def hold_probe(oc):
        oc.start()
        oc.booted()
        return hold_line(oc)[1].get("resume") is False
    control("OC6 a follower line posted resume:true whatever the holds",
            oc_mutant("        return not (provider or spend)      # a follower line, a compaction notice\n",
                      "        return True\n"),
            lambda s: oc_run_probe(s, hold_probe, reached=oc_booted))

    # --- plan T5a item 1: redaction and one line per line (T15 F5) ---
    # The provider refuses the key and echoes it, which is how the key reached
    # the journal, bridge.json and opencode-facts' hold in T15. The message also
    # holds a newline and a forged line. SECOND_SECRET's value holds a newline of
    # its own: it is found only when the secrets are replaced BEFORE CR and LF are
    # escaped, so it is what shows that order.
    t5a_key, t5a_two = "sk-FAKE-T5A-0123456789", "T5A-two\nlines-0123"
    forged = "FORGED-LINE: a second journal line made by a newline in a message"

    def keyed(value, script=None, **kw):
        """An agent whose credential file names OPENAI_API_KEY and SECOND_SECRET.
        The supervisor takes the names from the file and each value from its own
        environment, as systemd's EnvironmentFile= hands it over (plan T5a's trap),
        so the values go in both places."""
        oc = OC(script=script, env={"OPENAI_API_KEY": value, "SECOND_SECRET": t5a_two}, **kw)
        with open(oc.p.credential_file, "w") as f:
            f.write(f"# the provider key\nOPENAI_API_KEY={value}\nSECOND_SECRET=see-the-unit\n")
        return oc

    def echoed(oc, value):
        """(the OPENCODE-HOLD lines, bridge.json's hold) once the provider hold is
        entered on a refusal whose message echoes both values and a forged line."""
        oc.start()
        oc.booted()
        oc.set(messages=[oc_idle("failed", "provider.auth",
                                 f"Incorrect API key provided: {value} (and {t5a_two})\n{forged}")])
        oc.wait(lambda: (oc.bridge() or {}).get("hold"))
        oc.wait(lambda: any(line.startswith("OPENCODE-HOLD ") for line in oc.lines()), 5)
        return [line for line in oc.lines() if line.startswith("OPENCODE-HOLD ")], (oc.bridge() or {}).get("hold") or {}

    def hold_logged(oc):
        """A control's evidence that its mutant reached the property: the hold was entered and logged."""
        return any(line.startswith("OPENCODE-HOLD ") for line in oc.lines())

    redacted = r"Incorrect API key provided: <redacted> (and <redacted>)\n" + forged
    oc = keyed(t5a_key)
    holds, hold = echoed(oc, t5a_key)
    out = oc.out()
    check("T5a-1 a provider error echoing two credential values of 8 or more characters: the OPENCODE-HOLD line "
          "reads <redacted> for each, and neither value is anywhere in the supervisor's output",
          holds == ["OPENCODE-HOLD provider.auth: " + redacted] and t5a_key not in out and "lines-0123" not in out,
          f"{holds} {out[-600:]}")
    check("T5a-1 ...and the newline in the message is written \\n: no output line starts with FORGED-LINE",
          bool(holds) and not any(line.startswith("FORGED-LINE") for line in out.splitlines()), out[-600:])
    check("T5a-1 ...and bridge.json's hold.message is stored the same way, neither value in the file",
          hold.get("message") == redacted and t5a_key not in oc_read(oc.p.bridge_state).decode()
          and "lines-0123" not in oc_read(oc.p.bridge_state).decode(), str(hold))
    oc.session_unit()
    facts, rc, r = oc.facts()
    check("T5a-1 ...and opencode-facts' hold and problem carry it redacted, as bridge.json holds it",
          facts is not None and facts["hold"] == hold
          and facts["problem"] == "provider hold provider.auth: " + redacted, json.dumps(facts)[:900])
    oc.stop()

    def keyed_probe(script, body, value=t5a_key):
        """oc_run_probe for a keyed() agent: `body(oc)`, or True - the control then
        reads NO VERDICT - unless the mutant entered and logged the hold, the
        point every property below is read at. The agent is always killed."""
        oc = keyed(value, script=script)
        try:
            result = body(oc)
            return result if hold_logged(oc) else True
        finally:
            oc.kill()

    def no_value(oc):
        echoed(oc, t5a_key)
        return t5a_key not in oc.out()

    def one_line(oc):
        echoed(oc, t5a_key)
        return not any(line.startswith("FORGED-LINE") for line in oc.out().splitlines())

    def no_newline_secret(oc):
        echoed(oc, t5a_key)
        return "lines-0123" not in oc.out()
    # secret_set() is the one statement of what is redacted, for the supervisor
    # and opencode-facts alike (plan T5a part 2): this mutant of it is read by
    # both, OCT5V here and OCT5W below, so neither can keep a copy of its own.
    values_dropped = ("    long_values = {v for v in values if len(v) >= 8}\n", "    long_values = set()\n")
    control("OCT5V secret_set() without the credential values: the echoed key reaches the output",
            oc_mutant(*values_dropped), lambda s: keyed_probe(s, no_value))
    escaped = "        return self.H.one_line(replace_secrets(text, self.secrets))\n"
    control("OCT5N redact() without the CR/LF step: the message's newline makes a line starting FORGED-LINE",
            oc_mutant(escaped, "        return replace_secrets(text, self.secrets)\n"),
            lambda s: keyed_probe(s, one_line))
    control("OCT5O CR and LF escaped before the secrets are replaced: a secret holding a newline is not found",
            oc_mutant(escaped, "        return replace_secrets(self.H.one_line(text), self.secrets)\n"),
            lambda s: keyed_probe(s, no_newline_secret))
    # The escaping lives in opencode_home.one_line() alone (plan T5a part 3): this
    # mutant of it, in a copy of lib/, reaches the supervisor's own lines too.
    control("OCT5I opencode_home.one_line() without the escaping, read by redact(): a line starts FORGED-LINE",
            oc_lib_mutant("opencode_home.py", '    return text.replace("\\r", "\\\\r").replace("\\n", "\\\\n")\n',
                          "    return text\n"),
            lambda s: keyed_probe(s, one_line))

    # The threshold, a control by scenario: a short value is left alone, because
    # it would garble every line that happens to contain it (plan T5a).
    short = "sk-FAK7"

    def short_kept(oc):
        holds, _ = echoed(oc, short)
        return holds == [f"OPENCODE-HOLD provider.auth: Incorrect API key provided: {short} (and <redacted>)\\n"
                         + forged], holds
    r = keyed_probe(OC_SCRIPT, short_kept, value=short)
    ok, detail = (False, "the hold was never logged") if r is True else r
    check("T5a-1 (control by scenario) a 7-character credential value is left as it is in the same line",
          ok, str(detail))
    control("OCT5S the 8-character threshold dropped: a 7-character value is redacted too",
            oc_mutant(values_dropped[0], "    long_values = {v for v in values if len(v) >= 1}\n"),
            lambda s: (lambda r: r is True or r[0])(keyed_probe(s, short_kept, value=short)))

    # --- plan T5a item 2: the password file's mode (design 3.2, 3.3 step 2) ---
    def mode_refused(script):
        """A password file left at 644: (refused as the supervisor's own check
        does it, (exit code, lines, a server started, the file)). read_password()
        refuses that file too, at exit 3, which the unit restarts every 5 s; so the
        exit code 2 and the OPENCODE-CONFIG line are what show the supervisor's
        check, not the absence of a server, which either refusal gives."""
        oc = OC(script=script)
        os.chmod(oc.p.password_file, 0o644)
        rc, lines, started = oc.refused()
        # Design 3.3 step 2: it says what the fault calls for, a new password,
        # because a chmod alone keeps one another uid may have read (plan T5a part 3).
        want = (f"OPENCODE-CONFIG the password file {oc.p.password_file} has mode 644; another uid may have read "
                "the password: delete the file and start the unit again, and the supervisor writes a new one (a "
                "chmod 600 would keep the old password in force)")
        return rc == 2 and lines == [want] and not started, (rc, lines, started, str(oc.p.password_file))
    ok, detail = mode_refused(OC_SCRIPT)
    check("T5a-2 a password file of mode 644: exit 2, ONE line `OPENCODE-CONFIG the password file <path> has mode "
          "644; another uid may have read the password: delete the file ...`, and no server started", ok, str(detail))
    control("OCT5P the supervisor's own mode check removed: the start goes on to read_password() (exit 3)",
            oc_mutant("        if st is not None and st.st_mode & 0o077:\n", "        if False:\n"),
            # NO VERDICT unless the mutant reached step 2's read of that file: a line names it.
            lambda s: (lambda r: r[0] or not any(r[1][3] in line for line in r[1][1]))(mode_refused(s)))

    # --- plan T5a part 3: the credential file's mode refusal says what to do (design 3.3 step 2) ---
    def credential_mode_refused(script):
        """A credential file left at 644: (refused with the line that says the key
        is replaced at the provider, (exit code, lines, a server started))."""
        oc = OC(script=script)
        os.chmod(oc.p.credential_file, 0o644)
        rc, lines, started = oc.refused()
        want = (f"OPENCODE-CONFIG the credential file {oc.p.credential_file} has mode 644; it must be 600, and a "
                "key another uid may have read is replaced at the provider, not only chmodded")
        return rc == 2 and lines == [want] and not started, (rc, lines, started)
    ok, detail = credential_mode_refused(OC_SCRIPT)
    check("T5a-P3-3 a credential file of mode 644: exit 2, ONE line `OPENCODE-CONFIG the credential file <path> has "
          "mode 644; it must be 600, and a key ... is replaced at the provider, not only chmodded`, and no server",
          ok, str(detail))
    control("OCT5C the credential file's mode check removed: the start goes on to a server",
            oc_mutant("        if st.st_mode & 0o077:\n", "        if False:\n"),
            # NO VERDICT unless the mutant got past step 2: it started a server.
            lambda s: (lambda r: r[0] or not r[1][2])(credential_mode_refused(s)))

    # --- plan T5a part 3: the renderer's own lines are one line each (design 3.3 step 5, T15 round 2) ---
    # opencode_home logs a subagent charter it cannot render and a skill another
    # one shadows, by name, on its own stderr line. Each name here holds a newline
    # followed by a forged line, which written raw would start a journal line.
    forged_charter, forged_skill = "helper\nFORGED-LINE: charter", "x\nFORGED-LINE: skill"

    def render_lines(oc):
        """(whether the opencode_home lines name both with \\n and no line starts
        FORGED-LINE, the output lines), from one start that reached BOOT."""
        agents = os.path.join(oc.project, ".claude", "agents")
        with open(os.path.join(agents, forged_charter + ".md"), "w") as f:
            f.write("no frontmatter\n")
        source = os.path.join(oc.dir, "linked-skill")
        os.makedirs(source)
        with open(os.path.join(source, "SKILL.md"), "w") as f:
            f.write("---\nname: x\ndescription: the linked skill\n---\nbody\n")
        linked = os.path.join(oc.home, ".claude", "skills", forged_skill)
        os.makedirs(os.path.dirname(linked), exist_ok=True)
        os.symlink(source, linked)
        shadowed = os.path.join(oc.project, ".claude", "skills", forged_skill)
        os.makedirs(shadowed)
        with open(os.path.join(shadowed, "SKILL.md"), "w") as f:
            f.write("---\nname: x\ndescription: the checkout's copy\n---\nbody\n")
        oc.start()
        oc.booted()
        lines = oc.lines()
        # The escaped names written out by hand, not by one_line(): an oracle
        # built from the function under test agrees with it when it is wrong.
        want = [f"opencode_home: charter {agents}/helper\\nFORGED-LINE: charter.md skipped: line 1: the "
                "frontmatter must open with '---'",
                f"opencode_home: skill {oc.project}/.claude/skills/x\\nFORGED-LINE: skill is shadowed by "
                f"{oc.home}/.claude/skills/x\\nFORGED-LINE: skill"]
        return all(w in lines for w in want) and not any(line.startswith("FORGED-LINE") for line in lines), lines
    ok, detail = oc_run_probe(OC_SCRIPT, render_lines)
    check("T5a-P3-1 a subagent charter and a linked skill whose names hold a newline then FORGED-LINE: the "
          "opencode_home lines carry \\n, and no output line starts with FORGED-LINE", ok, str(detail)[-1200:])
    control("OCT5G opencode_home._log() without one_line() (a copy of lib/ carries it): lines start FORGED-LINE",
            oc_lib_mutant("opencode_home.py", '    print(one_line(f"opencode_home: {message}"), file=sys.stderr, '
                                              "flush=True)\n",
                          '    print(f"opencode_home: {message}", file=sys.stderr, flush=True)\n'),
            # NO VERDICT unless the mutant's renderer logged the charter at all.
            lambda s: oc_run_probe(s, lambda oc: render_lines(oc)[0],
                                   reached=lambda oc: "opencode_home: charter " in oc.out()))

    # --- plan T5a items 3 and 4: opencode-facts, the failed last turn (T15 F4, R12) and database_bytes ---
    # The stub alone, as the agent's server, with every model reading on the pin and
    # no bridge.json: nothing but the case under test can set `problem`.
    oc = OC()
    oc.session_unit()
    os.makedirs(oc.p.root)
    with open(oc.p.session_file, "w") as f:
        f.write(oc.sid + "\n")
    oc.set(known=[oc.sid])
    stub = oc.serve()

    def turn_facts(messages, script=None):
        oc.set(messages=messages)
        facts, rc, r = oc.facts(script)
        return facts, r

    def failed(kind, message):
        return [oc_idle("failed", kind, message, at=5)]

    turns = [("provider.rate-limit", "Rate limit reached for requests",
              "the last turn failed: provider.rate-limit: Rate limit reached for requests"),
             ("provider.internal", "The server had an error while processing your request",
              "the last turn failed: provider.internal: The server had an error while processing your request"),
             ("provider.auth", "Incorrect API key provided",
              "the provider refused the key: Incorrect API key provided")]
    for kind, message, want in turns:
        facts, r = turn_facts(failed(kind, message))
        check(f"T5a-3 a newest idle failed with {kind} and no hold: problem is exactly `{want}`",
              facts is not None and facts["answers"] and facts["problem"] == want, json.dumps(facts) + r.stderr[-400:])
    rate_kind, rate_message, rate_want = turns[0]

    def rate_problem(script):
        """The rate-limit turn read by `script`'s opencode-facts: True (NO VERDICT)
        when that run printed no answering facts, else whether problem is the rule's."""
        facts, r = turn_facts(failed(rate_kind, rate_message), script)
        return facts is None or not facts["answers"] or facts["problem"] == rate_want
    control("OCT5F the provider.auth-only rule: a rate-limit turn prints problem null",
            oc_mutant('isinstance(kind, str) and kind.startswith("provider.")', 'kind == "provider.auth"'),
            rate_problem)
    facts, r = turn_facts(failed("permission.rejected", "the user rejected permission to use this tool"))
    check("T5a-3 a failed turn whose type is permission.rejected (not provider.*): no problem",
          facts is not None and facts["answers"] and facts["last_outcome"] == "failed" and facts["problem"] is None,
          json.dumps(facts))
    shapes = [("an error that is a string", {"id": "msg_idle6", "type": "idle", "time": {"created": 6},
                                             "outcome": "failed", "error": "boom"}),
              ("an error whose type is null", oc_idle("failed", None, at=6) | {"error": {"type": None}})]
    for what, m in shapes:
        facts, r = turn_facts([m])
        # last_outcome failed: the idle message was read, so the null problem is the rule's.
        check(f"T5a-3 a failed turn with {what}: exit 0, no problem, no traceback",
              facts is not None and facts["answers"] and facts["last_outcome"] == "failed"
              and facts["problem"] is None and "Traceback" not in r.stderr, r.stdout[-300:] + r.stderr[-600:])

    def shape_read(script, m, crash):
        """`m` read by `script`'s opencode-facts: True (NO VERDICT) unless the run
        crashed with `crash`, the defect its mutant carries, else whether it passed."""
        facts, r = turn_facts([m], script)
        ok = (facts is not None and facts["answers"] and facts["last_outcome"] == "failed"
              and facts["problem"] is None)
        return ok or crash not in r.stderr
    control("OCT5E the idle's error read with .get whatever it is: a string error crashes opencode-facts",
            oc_mutant('                    err = idle.get("error") if isinstance(idle.get("error"), dict) else {}\n',
                      '                    err = idle.get("error") or {}\n'),
            lambda s: shape_read(s, shapes[0][1], "'str' object has no attribute 'get'"))
    control("OCT5K the error type not checked to be a string: a null type crashes opencode-facts",
            oc_mutant('isinstance(kind, str) and kind.startswith("provider.")', 'kind.startswith("provider.")'),
            lambda s: shape_read(s, shapes[1][1], "'NoneType' object has no attribute 'startswith'"))

    with open(oc.p.bridge_state, "w") as f:
        json.dump({"hold": {"type": "provider.quota", "message": "quota exceeded", "since": t0}, "last_retry": None}, f)
    held_want = "provider hold provider.quota: quota exceeded"
    for kind, message, _ in turns:
        facts, r = turn_facts(failed(kind, message))
        check(f"T5a-3 the same {kind} turn while bridge.json holds a provider hold: problem is the hold's alone",
              facts is not None and facts["answers"] and facts["problem"] == held_want, json.dumps(facts))

    def held_problem(script):
        facts, r = turn_facts(failed(rate_kind, rate_message), script)
        return facts is None or not facts["answers"] or facts["problem"] == held_want
    control("OCT5H the failed-turn problem added under a provider hold too",
            oc_mutant("\n                            and not hold):\n", "):\n"), held_problem)
    os.remove(oc.p.bridge_state)

    # database_bytes: the database file plus its -wal file.
    oc.set(messages=[])
    os.makedirs(os.path.dirname(oc.p.database))
    wal = f"{oc.p.database}-wal"
    with open(oc.p.database, "wb") as f:
        f.write(b"d" * 100)
    with open(wal, "wb") as f:
        f.write(b"w" * 300)

    def db_bytes(script=None):
        facts, rc, r = oc.facts(script)
        return facts and facts["database_bytes"]
    got = db_bytes()
    check("T5a-4 database_bytes with a 100-byte database and a 300-byte -wal file reads 400", got == 400, str(got))
    control("OCT5D database_bytes read from the database file alone",
            oc_mutant('    for part in (p.database, f"{p.database}-wal"):\n', "    for part in (p.database,):\n"),
            lambda s: (lambda b: b is None or b == 400)(db_bytes(s)))
    os.remove(wal)
    got = db_bytes()
    check("T5a-4 ...and with the database file alone, 100", got == 100, str(got))
    os.remove(oc.p.database)
    with open(wal, "wb") as f:
        f.write(b"w" * 300)
    got = db_bytes()
    check("T5a-4 ...and with the -wal file alone, 300", got == 300, str(got))
    os.remove(wal)

    # --- plan T5a part 2: opencode-facts redacts the text it prints (design 3.9, T15 F5) ---
    # A rate-limit turn whose message echoes the key, as a provider error can. The
    # facts run has none of the unit's environment: it reads the values from the
    # credential file, so the file is what each case changes.
    def credential_text(text):
        with open(oc.p.credential_file, "w") as f:
            f.write(text)

    def echo_facts(key, script=None):
        return turn_facts(failed("provider.rate-limit", f"Rate limit reached for the key {key}"), script)

    def redacted_facts(key):
        """(the check, its detail): last_error.message and problem read <redacted>
        where the message held `key`, and stdout holds the key in no form - as
        given, or as JSON writes it."""
        facts, r = echo_facts(key)
        red = "Rate limit reached for the key <redacted>"
        ok = (facts is not None and facts["answers"]
              and facts["last_error"] == {"type": "provider.rate-limit", "message": red}
              and facts["problem"] == f"the last turn failed: provider.rate-limit: {red}"
              and key not in r.stdout and json.dumps(key)[1:-1] not in r.stdout)
        return ok, r.stdout[-900:] + r.stderr[-400:]

    def key_kept_out(key):
        """A control's probe of `script`'s opencode-facts on the echoing turn: True
        (NO VERDICT) unless the run printed answering facts that read the failed
        idle message - the point the redaction is read at - else whether stdout
        holds the key in no form."""
        def probe(script):
            facts, r = echo_facts(key, script)
            if facts is None or not facts["answers"] or facts["last_outcome"] != "failed":
                return True
            return key not in r.stdout and json.dumps(key)[1:-1] not in r.stdout
        return probe

    credential_text(f"# the provider key\nOPENAI_API_KEY={t5a_key}\n")
    ok, detail = redacted_facts(t5a_key)
    check("T5a-P2-1 a rate-limit turn whose message echoes the credential file's key: opencode-facts prints "
          "last_error.message and problem with <redacted>, and the key nowhere", ok, detail)
    control("OCT5R opencode-facts printed without replace_secrets(): the echoed key is printed",
            oc_mutant("    print(replace_secrets(json.dumps(facts, indent=2), [json.dumps(s)[1:-1] for s in secrets]))\n",
                      "    print(json.dumps(facts, indent=2))\n"),
            key_kept_out(t5a_key))
    control("OCT5W secret_set() without the credential values (OCT5V's mutant), read by opencode-facts",
            oc_mutant(*values_dropped), key_kept_out(t5a_key))

    credential_text(f'OPENAI_API_KEY="{t5a_key}"\n')
    ok, detail = redacted_facts(t5a_key)
    check('T5a-P2-2 ...the same with the value written OPENAI_API_KEY="<key>": still redacted', ok, detail)
    control("OCT5Q credential_pairs() without the quote rule: the value is looked for with its quotes",
            oc_lib_mutant("opencode_home.py", "if len(value) >= 2 and value[0] == value[-1]", "if False"),
            key_kept_out(t5a_key))

    # A value holding a double quote is in the JSON text only as \" : looked for
    # as given, it is never found there.
    quoted_key = 'sk-FAKE-T5A-"q"-0123456789'
    credential_text(f"OPENAI_API_KEY={quoted_key}\n")
    ok, detail = redacted_facts(quoted_key)
    check("T5a-P2 ...and a value holding a double quote, which JSON writes \\\": still redacted", ok, detail)
    control("OCT5J each secret looked for as given, not as JSON writes it: the escaped value is printed",
            oc_mutant("[json.dumps(s)[1:-1] for s in secrets]", "secrets"), key_kept_out(quoted_key))

    # The credential file unreadable: a directory of the same name, which no uid
    # reads as a file, root included (a mode-000 file stays readable to root, so
    # the case would pass for the wrong reason under it).
    os.remove(oc.p.credential_file)
    os.mkdir(oc.p.credential_file)
    facts, r = echo_facts(t5a_key)
    check("T5a-P2-3 the credential file replaced by a directory: last_error is {\"type\": \"provider.rate-limit\"}, "
          "problem is `the last turn failed: provider.rate-limit`, and the key is nowhere",
          facts is not None and facts["answers"] and facts["last_error"] == {"type": "provider.rate-limit"}
          and facts["problem"] == "the last turn failed: provider.rate-limit" and t5a_key not in r.stdout,
          r.stdout[-900:] + r.stderr[-400:])
    control("OCT5U the unreadable-file fallback removed: the message is printed with the key in it",
            oc_mutant("            values = None\n", "            values = []\n"), key_kept_out(t5a_key))
    os.rmdir(oc.p.credential_file)
    oc_kill(stub)
    three = [oc_compaction(3), oc_compaction(2), oc_compaction(1)]
    compacted = ("FLEET-COMPACTED (auto): your context was compacted. Your charter is your system prompt and is "
                 "still loaded (its source file is {charter}). Load the agent skill again. Then look under "
                 "<recent-context> in the checkpoint: a line there that asked you to act was folded into the "
                 "summary, and it is still yours to handle now.")

    def first_run(oc):
        oc.start()
        oc.booted()
        oc.settle()
        return not oc.posts("_compaction_") and (oc.bridge() or {}).get("seen_compactions") == [
            "msg_cmp1", "msg_cmp2", "msg_cmp3"], (oc.posts("_compaction_"), oc.bridge())
    oc = OC(control={"messages": three})
    ok, detail = first_run(oc)
    check("7/17 no bridge.json and three completed records: the first pass posts nothing and writes "
          "seen_compactions with the three ids", ok, str(detail)[:800])
    reads = [urllib.parse.parse_qs(r["query"]) for r in oc.reqs() if r["path"].endswith("/message")]
    check("17 the first pass reads 200 messages, later passes 50, newest first",
          reads[0] == {"limit": ["200"], "order": ["desc"]} and reads[-1] == {"limit": ["50"], "order": ["desc"]},
          str(reads[:2]))
    charter = os.path.join(oc.project, ".claude", "agents", f"{oc.agent}.md")
    oc.set(messages=[oc_compaction(5, "failed", "manual", "too large"), oc_compaction(4)] + three)
    oc.wait(lambda: len(oc.posts("_compaction_", ok=True)) >= 2)
    oc.settle()
    notices = oc.posts("_compaction_", ok=True)
    check("7 one FLEET-COMPACTED for a new completed record and one FLEET-COMPACTION-FAILED for a failed one, "
          "never twice: ids compaction_<record id without msg_>, description compaction, steer, resume true",
          [(n["id"], n["text"], n["description"], n["delivery"], n["resume"]) for n in notices] == [
              (f"msg_fleet_{stamp}_compaction_cmp4", compacted.format(charter=charter), "compaction", "steer", True),
              (f"msg_fleet_{stamp}_compaction_cmp5", "FLEET-COMPACTION-FAILED (manual): too large. Your context "
               "was not compacted and the session continues as before; if this repeats, tell the person you "
               "answer to.", "compaction", "steer", True)], json.dumps(notices)[:1500])
    oc.stop()
    control("OC17F a first run marked by bridge.json's absence (step 7a writes it first): three notices",
            oc_mutant('        first = "seen_compactions" not in self.state\n',
                      '        first = not os.path.exists(self.paths.bridge_state)\n'
                      '        self.state.setdefault("seen_compactions", [])\n'),
            lambda s: oc_run_probe(s, lambda oc: first_run(oc)[0], reached=oc_booted, control={"messages": three}))

    ledger_only = {"hold": None, "last_retry": None,
                   "spend": {"counting_since": t0, "limit_dollars": dict.fromkeys(("daily", "weekly", "monthly", "total")),
                             "total_dollars": 0.0, "dollars_by_day": {}, "sessions": {}, "held": None}}
    ok, detail = oc_run_probe(OC_SCRIPT, first_run, control={"messages": three}, bridge=ledger_only)
    check("17 a bridge.json with a spend ledger and no seen_compactions key: the first pass posts nothing "
          "and writes the key", ok, str(detail)[:800])

    def running_first(oc):
        oc.start()
        oc.booted()
        oc.settle()
        marked = (oc.bridge() or {}).get("seen_compactions")
        oc.set(messages=[oc_compaction(9)] + three)
        oc.wait(lambda: oc.posts("_compaction_", ok=True))
        oc.settle()
        return marked == ["msg_cmp1", "msg_cmp2", "msg_cmp3"] and [
            n["id"] for n in oc.posts("_compaction_", ok=True)] == [f"msg_fleet_{stamp}_compaction_cmp9"], \
            (marked, oc.posts("_compaction_"))
    ok, detail = oc_run_probe(OC_SCRIPT, running_first, control={"messages": [oc_compaction(9, "running")] + three})
    check("17 a record running at the first pass is not marked, and gets one FLEET-COMPACTED once completed",
          ok, str(detail)[:800])

    def empty_list(oc):
        oc.start()
        oc.booted()
        oc.wait(lambda: len(oc.posts("_compaction_", ok=True)) >= 3)
        oc.settle()
        return [n["id"] for n in oc.posts("_compaction_", ok=True)] == [
            f"msg_fleet_{stamp}_compaction_cmp{i}" for i in (1, 2, 3)]
    check("17 a bridge.json holding seen_compactions [] and three records posts three notices, oldest first",
          oc_run_probe(OC_SCRIPT, empty_list, control={"messages": three},
                       bridge={"hold": None, "last_retry": None, "seen_compactions": []}))

    def compaction_503(oc):
        oc.start()
        oc.booted()
        cid = f"msg_fleet_{stamp}_compaction_cmp1"
        seen = lambda: "msg_cmp1" in (oc.bridge() or {}).get("seen_compactions", [])  # noqa: E731
        # The record in seen_compactions before any post was accepted already decides it.
        oc.wait(lambda: len(oc.posts(cid)) >= 2 or seen())
        tried = len(oc.posts(cid)) >= 2
        unseen = not seen()
        if not (tried and unseen):
            return False, (tried, unseen)
        oc.set(post_status_match={})
        accepted = oc.wait(lambda: oc.posts(cid, ok=True))
        joined = oc.wait(lambda: "msg_cmp1" in (oc.bridge() or {}).get("seen_compactions", []))
        oc.settle()
        return (bool(tried) and unseen and bool(accepted) and bool(joined)
                and len(oc.posts(cid, ok=True)) == 1), (tried, unseen, accepted, joined)
    c503 = dict(control={"messages": [oc_compaction(1)], "post_status_match": {"_compaction_": 503}},
                bridge={"hold": None, "last_retry": None, "seen_compactions": []})
    ok, detail = oc_run_probe(OC_SCRIPT, compaction_503, **c503)
    check("17 a FLEET-COMPACTED answered 503 is posted again with the same id, and the record joins "
          "seen_compactions only once accepted", ok, str(detail))
    control("OC17S a compaction record marked seen whatever its post did",
            oc_mutant('            if self.deliver("synthetic", msg_id, text, "compaction", self.post_resume("line")):\n',
                      '            self.deliver("synthetic", msg_id, text, "compaction", self.post_resume("line"))\n'
                      '            if True:\n'),
            lambda s: oc_run_probe(s, lambda oc: compaction_503(oc)[0], reached=oc_booted, **c503))

    # --- item 17: BOOT's own failures, and the provider hold alone ---
    def boot_503(oc):
        # The line is appended once BOOT is pending: a follower with no cursor
        # starts at the end of its log, so a line written before the start is
        # never this run's.
        oc.start()
        bid = f"msg_fleet_{stamp}_boot_{t0}"
        oc.wait(lambda: oc.posts(bid))
        end = oc.line("while boot is pending")
        tried = oc.wait(lambda: len(oc.posts(bid)) >= 3)
        quiet = not oc.posts("_sched_") and oc.passes() == 0
        oc.set(post_status_match={})
        booted = oc.booted()
        lines = oc.wait(lambda: oc.posts(oc.line_id(end), ok=True))
        return (bool(tried) and all(p["status"] == 503 for p in oc.posts(bid)[:-1]) and quiet and bool(booted)
                and bool(lines)), (tried, quiet, booted, lines)
    ok, detail = oc_run_probe(OC_SCRIPT, boot_503, control={"post_status_match": {"_boot_": 503}})
    check("17 BOOT answered 503 is posted again with the same id, and no follower line and no pass runs "
          "until it is accepted; then the line waiting meanwhile is delivered", ok, str(detail)[:1500])

    def boot_400(oc):
        oc.start()
        dropped = oc.wait(lambda: f"OPENCODE-BRIDGE dropped msg_fleet_{stamp}_boot_{t0}: 400 " in oc.out())
        end = oc.line("after a dropped boot")
        return bool(dropped) and bool(oc.wait(lambda: oc.posts(oc.line_id(end), ok=True)))
    check("17 a BOOT answered 400 logs OPENCODE-BRIDGE dropped and the bridge goes on",
          oc_run_probe(OC_SCRIPT, boot_400, control={"post_status_match": {"_boot_": 400}}))

    oc = OC(control={"messages": quota + three})
    oc.start()
    oc.booted()
    oc.wait(lambda: (oc.bridge() or {}).get("hold"))
    oc.stop()
    oc.set_clock(t0 + 60)
    oc.set(messages=[oc_compaction(4)] + quota + three)
    oc.start()
    booted = oc.booted()
    notice = oc.wait(lambda: oc.posts("_compaction_cmp4", ok=True))
    end = oc.line("provider-held line")
    line = oc.wait(lambda: oc.posts(oc.line_id(end), ok=True))
    check("17 the provider hold alone: a restart's BOOT goes resume:true, a compaction notice and a follower "
          "line go resume:false",
          booted and booted[0]["resume"] is True and notice and notice[0]["resume"] is False
          and line and line[0]["resume"] is False, json.dumps([booted, notice, line])[:1000])
    oc.stop()

    # --- items 13 and 14: the spend ledger and the limits, through the supervisor ---
    def total():
        return (oc.spend() or {}).get("total_dollars")

    def counts(value):
        return oc.wait(lambda: total() is not None and abs(total() - value) < 1e-9, 10)

    oc = OC(control={"root": {"cost": 1.0}})
    oc.start()
    oc.booted()
    check("13 no bridge.json: a new ledger, counting_since the start, counting the root in full",
          counts(1.0) and oc.spend().get("counting_since") == t0, str(oc.spend()))
    oc.set(root={"cost": 1.5})
    check("13 a root going from 1.00 to 1.50 adds 0.50 to total_dollars and to today's dollars_by_day",
          counts(1.5) and oc.spend()["dollars_by_day"] == {"2026-12-17": 1.5}, str(oc.spend()))
    oc.set(sessions=[{"id": "ses_child", "parentID": oc.sid, "cost": 0.2}])
    check("13 a new child at 0.20 adds 0.20", counts(1.7), str(oc.spend()))
    oc.set(root={"cost": 1.5}, root_in_list=False)
    oc.set(root={"cost": 1.6})
    check("13 a root absent from the list but read by id still counts", counts(1.8), str(oc.spend()))
    oc.set(root_in_list=True, root_list_cost=1.6, root={"cost": 1.8})
    stale = counts(2.0)
    oc.unset("root_list_cost")
    oc.settle()
    check("13 a pass whose list read is stale (1.60 listed, 1.80 by id) counts 0.20 once, and the next pass "
          "at 1.80 counts nothing", stale and abs(total() - 2.0) < 1e-9, str(oc.spend()))
    oc.set(list_status=500, root={"cost": 1.9})
    by_id = counts(2.1)
    oc.set(list_status=None, get_status=500, sessions=[{"id": "ses_child", "parentID": oc.sid, "cost": 0.3}])
    by_list = counts(2.2)
    oc.set(get_status=None)
    check("13 a list that raises still counts the root by id, and a root read that raises still counts the list",
          by_id and by_list, str(oc.spend()))
    oc.set(sessions=[])
    oc.settle()
    kept = "ses_child" in oc.spend()["sessions"]
    oc.set(sessions=[{"id": "ses_child", "parentID": oc.sid, "cost": 0.3}])
    oc.settle()
    check("13 a session missing from one pass and back in the next with the same cost counts nothing",
          kept and abs(total() - 2.2) < 1e-9, str(oc.spend()))
    oc.set(sessions=[{"id": "ses_child", "parentID": oc.sid, "cost": 0.3},
                     {"id": "ses_falls", "parentID": oc.sid, "cost": 1.0}])
    counts(3.2)
    oc.set(sessions=[{"id": "ses_child", "parentID": oc.sid, "cost": 0.3},
                     {"id": "ses_falls", "parentID": oc.sid, "cost": 0.3}])
    oc.wait(lambda: oc.spend()["sessions"].get("ses_falls", {}).get("dollars") == 0.3)
    oc.set(sessions=[{"id": "ses_child", "parentID": oc.sid, "cost": 0.3},
                     {"id": "ses_falls", "parentID": oc.sid, "cost": 0.4}])
    check("13 a session whose cost falls from 1.00 to 0.30, then rises to 0.40, adds 0.10", counts(3.3),
          str(oc.spend()))
    oc.stop()
    oc.set_clock(t0 + 60)
    oc.start()
    oc.booted()
    oc.settle()
    check("13 restart: a second supervisor over the same bridge.json and the same stub counts nothing twice",
          abs(total() - 3.3) < 1e-9 and oc.spend()["counting_since"] == t0, str(oc.spend()))
    oc.set(root={"cost": 0.0}, sessions=[{"id": "ses_new", "parentID": oc.sid, "cost": 0.0}])
    oc.settle()
    reset = abs(total() - 3.3) < 1e-9
    oc.set(root={"cost": 0.25}, sessions=[{"id": "ses_new", "parentID": oc.sid, "cost": 0.5}])
    check("13 a database reset (every session back at 0) leaves total_dollars unchanged, and later costs add",
          reset and counts(4.05), str(oc.spend()))
    oc.stop()

    def child_counted(oc):
        oc.start()
        oc.booted()
        oc.settle()
        return abs((oc.spend() or {}).get("total_dollars", 0) - 1.2) < 1e-9
    child_kw = dict(control={"root": {"cost": 1.0}, "sessions": [{"id": "ses_kid", "parentID": "x", "cost": 0.2}]})
    control("OC13L the list never read, only the root by id: a child's cost is lost",
            oc_mutant("            listed = [(s[\"id\"], s[\"cost\"]) for s in self.client.sessions() or []\n",
                      "            listed = None if True else [(s[\"id\"], s[\"cost\"]) for s in self.client.sessions() or []\n"),
            lambda s: oc_run_probe(s, child_counted, reached=oc_booted, **child_kw))

    def root_by_id(oc):
        oc.start()
        oc.booted()
        oc.settle()
        return abs((oc.spend() or {}).get("total_dollars", 0) - 1.0) < 1e-9
    control("OC13R the root never read by id: a root absent from the list counts nothing",
            oc_mutant("            root_reading = (self.sid, cost) if _number(cost) else None\n",
                      "            root_reading = None\n"),
            lambda s: oc_run_probe(s, root_by_id, reached=oc_booted, control={"root": {"cost": 1.0}, "root_in_list": False}))

    def stale_list(oc):
        oc.start()
        oc.booted()
        oc.settle()
        oc.set(root_list_cost=1.0, root={"cost": 1.2})
        oc.settle()
        return abs((oc.spend() or {}).get("total_dollars", 0) - 1.2) < 1e-9
    control("OC13O the list reading processed after the id reading: the stale one wins the pass",
            oc_mutant("        return spend_pass(self.state[\"spend\"], listed, root_reading, now)\n",
                      "        return spend_pass(self.state[\"spend\"], ([root_reading] if root_reading else [])"
                      " + (listed or []), None, now)\n"),
            lambda s: oc_run_probe(s, stale_list, reached=oc_booted, control={"root": {"cost": 1.0}}))

    def falls(oc):
        oc.start()
        oc.booted()
        oc.settle()
        for cost in (0.3, 0.4):
            oc.set(root={"cost": cost})
            oc.settle()
        return abs((oc.spend() or {}).get("total_dollars", 0) - 1.1) < 1e-9
    control("OC13F `last` kept at the higher reading: a fall then a rise adds 0",
            oc_mutant('        sessions[session_id] = {"dollars": float(cost), "last_seen": day}\n',
                      '        sessions[session_id] = {"dollars": max(float(cost), last), "last_seen": day}\n'),
            lambda s: oc_run_probe(s, falls, reached=oc_booted, control={"root": {"cost": 1.0}}))

    # entries and windows: the arithmetic the bridge calls, in process (design 3.12)
    def entries(m):
        ledger = m.new_ledger(t0, {})
        m.spend_pass(ledger, [("ses_old", 1.0), ("ses_kept", 1.0)], None, t0)
        m.spend_pass(ledger, [("ses_kept", 1.0)], None, t0 + 1 * 86400)
        m.spend_pass(ledger, [], None, t0 + 35 * 86400)
        dropped_35 = "ses_old" not in ledger["sessions"] and "ses_kept" in ledger["sessions"]
        m.spend_pass(ledger, [], None, t0 + 62 * 86400)
        kept_62 = "2026-12-17" in ledger["dollars_by_day"]
        m.spend_pass(ledger, [], None, t0 + 63 * 86400)
        return dropped_35 and kept_62 and "2026-12-17" not in ledger["dollars_by_day"]
    check("13 a session entry not read for 35 days is dropped and one read on day 34 is kept; a dollars_by_day "
          "date older than 62 days is dropped", entries(ad))
    src = open(SCRIPT).read()
    control("OC13E entries kept 36 days unread",
            load(oc_tree(src.replace("SPEND_SESSION_UNREAD_DAYS = 35", "SPEND_SESSION_UNREAD_DAYS = 36")))
            if src.count("SPEND_SESSION_UNREAD_DAYS = 35") == 1 else None, entries)

    def windows(m):
        ledger = m.new_ledger(oc_epoch("2026-12-31T00:00:00Z"), {})
        m.spend_pass(ledger, [("ses_w", 1.0)], None, oc_epoch("2026-12-31T23:59:50Z"))
        w = [m.spend_windows(ledger, oc_epoch(t)) for t in
             ("2026-12-31T23:59:50Z", "2027-01-01T00:00:10Z", "2027-01-04T00:00:00Z")]
        return (w[0] == {"daily": 1.0, "weekly": 1.0, "monthly": 1.0, "total": 1.0}
                and w[1] == {"daily": 0.0, "weekly": 1.0, "monthly": 0.0, "total": 1.0}
                and w[2] == {"daily": 0.0, "weekly": 0.0, "monthly": 0.0, "total": 1.0}), w
    ok, detail = windows(ad)
    check("13 windows from 1.00 spent at 2026-12-31T23:59:50Z: all 1.00; at 2027-01-01T00:00:10Z daily and "
          "monthly 0, weekly 1.00 (2026-W53); at 2027-01-04T00:00:00Z weekly 0; total 1.00 throughout",
          ok, str(detail))
    old_week = ("        first = today - datetime.timedelta(days=today.isocalendar().weekday - 1)\n")
    control("OC13W the week started on the month's first day",
            load(oc_tree(src.replace(old_week, "        first = today.replace(day=1)\n")))
            if src.count(old_week) == 1 else None, lambda m: windows(m)[0])

    # --- item 14: the limits ---
    for value, shown in (("total=2300", "daily=off weekly=off monthly=off total=2300.00"),
                         ("daily=5,total=2300.50", "daily=5.00 weekly=off monthly=off total=2300.50"),
                         ("", "daily=off weekly=off monthly=off total=off"),
                         (None, "daily=off weekly=off monthly=off total=off")):
        oc = OC(limits=value).start()
        booted = oc.booted()
        check(f"14 FLEET_OPENCODE_SPEND_LIMITS={value!r} starts and logs OPENCODE-SPEND limits {shown}",
              booted and f"OPENCODE-SPEND limits {shown}; counted $0.00 since {OC_T0}" in oc.lines(),
              str(oc.lines()))
        oc.stop()

    spend_text = ("FLEET-SPEND-LIMIT: your spend limit is reached: {}. These are opencode's estimates of what you "
                  "spent. Tell the person you answer to, in one short message, that you are paused and why. "
                  "Then end your turn: from now on, lines wait, and they reach you when the limit lifts.")
    resumed_text = "FLEET-SPEND-RESUMED: your spend limit no longer holds you; lines received meanwhile follow."

    def crossing(oc):
        """daily=1 crossed by the root; the announcement answered 503 first.
        (hold line, posts of the announcement, held, the next line's and the next
        compaction notice's posts)."""
        oc.start()
        oc.booted()
        oc.settle()
        oc.set(post_status_match={"_spendlimit_": 503}, root={"cost": 1.0})
        sid = f"msg_fleet_{stamp}_spendlimit_{t0}"
        tried = oc.wait(lambda: len(oc.posts(sid)) >= 2)
        unannounced = ((oc.spend().get("held") or {}).get("announced") is False)
        oc.set(post_status_match={})
        oc.wait(lambda: oc.posts(sid, ok=True))
        oc.wait(lambda: (oc.spend().get("held") or {}).get("announced") is True)
        end = oc.line("spend-held line")
        line = oc.wait(lambda: oc.posts(oc.line_id(end), ok=True))
        oc.set(messages=[oc_compaction(1)])
        notice = oc.wait(lambda: oc.posts("_compaction_cmp1", ok=True))
        return tried, unannounced, line, notice
    oc = OC(limits="daily=1", control={"root": {"cost": 0.5}})
    tried, unannounced, line, notice = crossing(oc)
    sid_ = f"msg_fleet_{stamp}_spendlimit_{t0}"
    limits_posts = oc.posts("_spendlimit_", ok=True)
    check("14 daily=1 crossed: one OPENCODE-SPEND-HOLD daily line, exactly",
          [ln for ln in oc.lines() if ln.startswith("OPENCODE-SPEND-HOLD")]
          == ["OPENCODE-SPEND-HOLD daily: $1.00 of $1.00 (2026-12-17)"], str(oc.lines()))
    check("14 exactly one FLEET-SPEND-LIMIT accepted: resume true, id spendlimit_<since>, description spend, "
          "steer, naming daily, the amounts and the next UTC midnight",
          len(limits_posts) == 1 and limits_posts[0]["id"] == sid_ and limits_posts[0]["resume"] is True
          and limits_posts[0]["description"] == "spend" and limits_posts[0]["delivery"] == "steer"
          and limits_posts[0]["text"] == spend_text.format("daily $1.00 of $1.00, lifts at 2026-12-18T00:00:00Z"),
          json.dumps(limits_posts)[:1200])
    check("14 the announcement answered 503 is posted again with the same id, and announced is true only once "
          "accepted", tried and unannounced and (oc.spend().get("held") or {}).get("announced") is True,
          str(oc.spend().get("held")))
    check("14 ...the next follower line and the next compaction notice go resume:false",
          line and line[0]["resume"] is False and notice and notice[0]["resume"] is False,
          json.dumps([line, notice])[:600])
    oc.set_clock(t0 + 120)
    facts, rc, r = (None, None, None)
    oc.session_unit(limits="daily=1")
    facts, rc, r = oc.facts()
    check("14 opencode-facts with the spend hold set: spend.held {limits [daily], since <iso>}, and problem "
          "names the window and both amounts",
          facts is not None and facts["spend"]["held"] == {"limits": ["daily"], "since": OC_T0}
          and "spend limit reached: daily $1.00 of $1.00" in (facts["problem"] or ""), r.stdout[-1500:])
    oc.set(messages=quota)
    oc.wait(lambda: (oc.bridge() or {}).get("hold"))
    oc.set_clock(t0 + 120 + 900)
    oc.settle()
    no_retry = not oc.posts("_providerretry_")
    spend_held = oc.spend().get("held")
    oc.set(messages=[oc_idle("succeeded", at=2)])
    oc.wait(lambda: (oc.bridge() or {}).get("hold") is None)
    oc.settle()
    end = oc.line("still spend-held")
    line = oc.wait(lambda: oc.posts(oc.line_id(end), ok=True))
    check("14 with a provider hold on and the clock 900 s on, no FLEET-PROVIDER-RETRY while the spend hold "
          "is set; the provider hold clearing leaves the spend hold as it was (same since, announced, one "
          "announcement) and the next line resume:false",
          no_retry and spend_held == {"limits": ["daily"], "since": t0, "announced": True}
          and oc.spend().get("held") == spend_held and len(oc.posts("_spendlimit_", ok=True)) == 1
          and line and line[0]["resume"] is False, json.dumps([spend_held, oc.spend().get("held"), line])[:600])
    oc.stop()
    oc.set_clock(t0 + 2000)
    oc.start()
    booted = oc.booted()
    oc.settle()
    check("14 a restart while held: BOOT resume:false, and no second FLEET-SPEND-LIMIT",
          booted and booted[0]["resume"] is False and not oc.posts("_spendlimit_"), json.dumps(booted))
    oc.set_clock("2026-12-18T00:00:05Z")
    resumed = oc.wait(lambda: oc.posts("_spendresume_", ok=True))
    oc.settle()
    end = oc.line("free again")
    line = oc.wait(lambda: oc.posts(oc.line_id(end), ok=True))
    rs = oc.posts("_spendresume_", ok=True)
    check("14 the clock at the next UTC day: exactly one FLEET-SPEND-RESUMED, resume true, id spendresume_"
          "<since>, description spend; one OPENCODE-SPEND-RESUMED line; held null; the next line resume:true",
          bool(resumed) and len(rs) == 1 and rs[0]["id"] == f"msg_fleet_{stamp}_spendresume_{t0}"
          and rs[0]["resume"] is True and rs[0]["text"] == resumed_text and rs[0]["description"] == "spend"
          and [ln for ln in oc.lines() if ln.startswith("OPENCODE-SPEND-RESUMED")]
          == ["OPENCODE-SPEND-RESUMED: daily period ended"] and oc.spend()["held"] is None
          and line and line[0]["resume"] is True, json.dumps(rs) + str(oc.lines()))
    oc.set(root={"cost": 2.0})
    oc.wait(lambda: oc.spend().get("held"))
    oc.stop()
    oc.env["FLEET_OPENCODE_SPEND_LIMITS"] = "daily=5"
    oc.set_clock("2026-12-18T00:10:00Z")
    oc.start()
    booted = oc.booted()
    oc.settle()
    check("14 a restart with the limit raised: BOOT resume:true, `no limit reached at start` logged, held "
          "null, and no FLEET-SPEND-RESUMED posted",
          booted and booted[0]["resume"] is True
          and "OPENCODE-SPEND-RESUMED: no limit reached at start" in oc.lines()
          and oc.spend()["held"] is None and not oc.posts("_spendresume_"), str(oc.lines()))
    oc.stop()

    def no_limit(oc):
        oc.start()
        oc.booted()
        oc.set(root={"cost": 1.0})
        oc.settle()
        end = oc.line("unlimited line")
        line = oc.wait(lambda: oc.posts(oc.line_id(end), ok=True))
        return bool(line) and line[0]["resume"] is True and not oc.posts("_spendlimit_")
    check("14 (control by scenario) the same stub with no limit: the next line goes resume:true and nothing "
          "is announced", oc_run_probe(OC_SCRIPT, no_limit, control={"root": {"cost": 0.5}}))

    def one_field(oc):
        oc.start()
        oc.booted()
        oc.set(root={"cost": 1.0})
        oc.wait(lambda: oc.spend().get("held"))
        oc.set(messages=quota)
        oc.wait(lambda: (oc.bridge() or {}).get("hold"))
        held = oc.spend().get("held")
        oc.set(messages=[oc_idle("succeeded", at=2)])
        oc.wait(lambda: (oc.bridge() or {}).get("hold") is None)
        oc.settle()
        end = oc.line("after the succeeded idle")
        line = oc.wait(lambda: oc.posts(oc.line_id(end), ok=True))
        # The limit is still reached, so a cleared spend hold is entered again in
        # the same pass and no line slips out: what the clearing changes is the
        # hold itself, a new `since` and a second announcement.
        return (bool(line) and line[0]["resume"] is False and oc.spend().get("held") == held
                and len(oc.posts("_spendlimit_", ok=True)) == 1)
    control("OC14H the two holds kept as one: the provider hold's clearing clears the spend hold too",
            oc_mutant('            self.state["hold"] = None\n            self.state["last_retry"] = None\n',
                      '            self.state["hold"] = None\n            self.state["last_retry"] = None\n'
                      '            self.state["spend"]["held"] = None\n'),
            lambda s: oc_run_probe(s, one_field, reached=oc_booted, limits="daily=1", control={"root": {"cost": 0.5}}))

    def total_held(oc):
        oc.start()
        boot = oc.booted()
        oc.wait(lambda: oc.posts("_spendlimit_", ok=True))
        text = (oc.posts("_spendlimit_", ok=True) or [{}])[0].get("text")
        oc.set_clock(t0 + 40 * 86400)
        oc.settle()
        return (boot and boot[0]["resume"] is False and text == spend_text.format(
            "total $1.00 of $1.00, lifts when a person raises it") and oc.spend().get("held") is not None
            and not oc.posts("_spendresume_")), (boot, text, oc.spend().get("held"))
    ok, detail = oc_run_probe(OC_SCRIPT, total_held, limits="total=1", control={"root": {"cost": 1.0}})
    check("14 a reached total: BOOT resume:false, the text says it lifts when a person raises it, and with the "
          "clock 40 days on it is still held", ok, str(detail))
    old_total = '            sums[window] = float(ledger["total_dollars"])\n'
    control("OC14T total treated as a calendar window (today's sum)",
            oc_mutant(old_total, '            sums[window] = by_day.get(today.isoformat(), 0.0)\n'),
            lambda s: oc_run_probe(s, lambda oc: total_held(oc)[0], reached=oc_booted, limits="total=1", control={"root": {"cost": 1.0}}))

    oc = OC(control={"root": {"cost": 3.0}})
    oc.start()
    oc.booted()
    counts(3.0)
    oc.stop()
    oc.env["FLEET_OPENCODE_SPEND_LIMITS"] = "daily=1,weekly=2,total=2.5"
    oc.set_clock(t0 + 60)
    oc.start()
    booted = oc.booted()
    oc.wait(lambda: oc.posts("_spendlimit_", ok=True))
    order = [p["id"] for p in oc.posts(ok=True)]
    check("14 a limit lowered below the spend at restart: one OPENCODE-SPEND-HOLD line per reached window at "
          "start, in window order, held set, BOOT resume:false, and the announcement follows BOOT",
          [ln for ln in oc.lines() if ln.startswith("OPENCODE-SPEND-HOLD")] == [
              "OPENCODE-SPEND-HOLD daily: $3.00 of $1.00 (2026-12-17)",
              "OPENCODE-SPEND-HOLD weekly: $3.00 of $2.00 (2026-W51)",
              f"OPENCODE-SPEND-HOLD total: $3.00 of $2.50 (since {OC_T0})"]
          and oc.spend()["held"]["limits"] == ["daily", "weekly", "total"]
          and booted and booted[0]["resume"] is False and len(order) >= 2
          and "_boot_" in order[0] and "_spendlimit_" in order[1], f"{oc.lines()} {order}")
    oc.stop()

    def both_holds(oc):
        oc.start()
        oc.booted()
        oc.set(messages=quota)
        oc.wait(lambda: (oc.bridge() or {}).get("hold"))
        oc.set(root={"cost": 1.0})
        limit = oc.wait(lambda: oc.posts("_spendlimit_", ok=True))
        return limit, oc
    oc = OC(limits="daily=1", control={"root": {"cost": 0.5}})
    limit, _ = both_holds(oc)
    for later in (900, 1800):
        oc.set_clock(t0 + later)
        oc.settle()
    no_retry = not oc.posts("_providerretry_")
    end = oc.line("doubly held")
    line = oc.wait(lambda: oc.posts(oc.line_id(end), ok=True))
    oc.stop()
    oc.set_clock(t0 + 1900)
    oc.start()
    booted = oc.booted()
    oc.set_clock("2026-12-18T00:00:05Z")
    resumed = oc.wait(lambda: oc.posts("_spendresume_", ok=True))
    retry = oc.wait(lambda: oc.posts(f"_providerretry_{t0 + 900}", ok=True))
    check("14 both holds: FLEET-SPEND-LIMIT resume:false; no retry at +900 s and +1800 s; lines resume:false; "
          "a restart's BOOT resume:false",
          limit and limit[0]["resume"] is False and no_retry and line and line[0]["resume"] is False
          and booted and booted[0]["resume"] is False, json.dumps([limit, line, booted])[:1200])
    check("14 both holds, then the next UTC day: FLEET-SPEND-RESUMED resume:false, and the first pass at or "
          "after the retry's due posts FLEET-PROVIDER-RETRY resume:true",
          resumed and resumed[0]["resume"] is False and retry and retry[0]["resume"] is True,
          json.dumps([resumed, retry])[:1200])
    oc.stop()
    control("OC14B the spend notices posted resume:true whatever the provider hold",
            oc_mutant('        if post == "spend":\n            return not provider\n',
                      '        if post == "spend":\n            return True\n'),
            lambda s: oc_run_probe(s, lambda oc: (lambda limit: bool(limit) and limit[0]["resume"] is False)(
                both_holds(oc)[0]), reached=oc_booted, limits="daily=1", control={"root": {"cost": 0.5}}))

    # formats (design 3.12), on the functions the supervisor logs and posts with
    ledger = ad.new_ledger(oc_epoch("2026-12-31T00:00:00Z"), ad.parse_spend_limits("daily=1000"))
    at = oc_epoch("2026-12-31T23:59:50Z")
    ad.spend_pass(ledger, [("ses_f", 1234.5678)], None, at)
    check("14 formats: the hold line, the notice's list, the start line and the resumed line, exactly",
          ad.spend_hold_line("daily", ledger, at) == "OPENCODE-SPEND-HOLD daily: $1234.57 of $1000.00 (2026-12-31)"
          and ad.spend_limit_text(["daily"], ledger, at)
          == spend_text.format("daily $1234.57 of $1000.00, lifts at 2027-01-01T00:00:00Z")
          and ad.spend_limits_line(ledger, at) == "OPENCODE-SPEND limits daily=1000.00 weekly=off monthly=off "
          "total=off; counted $1234.57 since 2026-12-31T00:00:00Z"
          and ad.spend_resumed_line(["weekly", "daily"]) == "OPENCODE-SPEND-RESUMED: daily, weekly period ended")

    # --- item 10 (and 12's facts): opencode-facts ---
    kid_tokens = {"input": 5, "output": 6, "reasoning": 7, "cache": {"read": 8, "write": 9}}
    root_tokens = {"input": 1, "output": 2, "reasoning": 3, "cache": {"read": 4, "write": 5}}
    oc = OC(limits="total=2300", control={"root": {"cost": 1.25, "tokens": root_tokens}})
    oc.set(sessions=[{"id": "ses_kid", "parentID": oc.sid, "cost": 0.5, "tokens": kid_tokens},
                     {"id": "ses_grandkid", "parentID": "ses_kid", "cost": 0.0, "tokens": kid_tokens},
                     {"id": "ses_other", "cost": 0.0, "tokens": kid_tokens}])
    oc.start()
    oc.booted()
    counts(1.75)
    oc.stop()
    oc.session_unit(limits="total=2300")
    oc.set(known=[oc.sid], messages=[oc_idle("succeeded", at=3), oc_compaction(1)])
    oc.serve()
    before = (oc_read(oc.p.bridge_state), os.stat(oc.p.bridge_state).st_mtime_ns)
    facts, rc, r = oc.facts()
    want = {"agent": oc.agent, "harness": "opencode", "url": f"http://127.0.0.1:{oc.port}", "unit_active": "active",
            "answers": True, "version": "2.5.1", "pinned": "2.5.1", "session": oc.sid, "busy": False,
            "model": {"pinned": "openai/gpt-6.3-astra#high", "default": "openai/gpt-6.3-astra",
                      "agent": "openai/gpt-6.3-astra#high", "session": "openai/gpt-6.3-astra#high"},
            "last_outcome": "succeeded", "last_error": None, "hold": None, "pending_asks": 0,
            "last_compaction": {"status": "completed", "reason": "auto", "at": ad.utc_iso((1797508800000 + 1) / 1000)},
            "estimated_cost_dollars": 1.75,
            "spend": {"counting_since": OC_T0, "daily_dollars": 1.75, "weekly_dollars": 1.75,
                      "monthly_dollars": 1.75,
                      "limit_dollars": {"daily": None, "weekly": None, "monthly": None, "total": 2300.0},
                      "held": None},
            "tokens_total": {"input": 1 + 10, "output": 2 + 12, "reasoning": 3 + 14, "cache_read": 4 + 16,
                             "cache_write": 5 + 18},
            "database_bytes": 0, "problem": None}
    check("10 opencode-facts prints the design's JSON, exit 0: the spend from the bridge.json the supervisor "
          "wrote, the child's cost included, tokens over the root's family", rc == 0 and facts == want,
          json.dumps(facts) + r.stderr[-400:])
    check("10 opencode-facts writes nothing (bridge.json's bytes and mtime unchanged) and calls no "
          "/api/experimental/", (oc_read(oc.p.bridge_state), os.stat(oc.p.bridge_state).st_mtime_ns) == before
          and not [q for q in oc.reqs(everything=True) if q["path"].startswith("/api/experimental")])
    oc.set(default=[OC_FALLBACK])
    facts, rc, r = oc.facts()
    check("12 opencode-facts against a stub with a mismatched default sets problem",
          rc == 0 and facts and "default openai/gpt-6.2-sol-healthcare" in (facts["problem"] or ""),
          json.dumps(facts))
    control("OC12F the model readings not compared with the pin",
            oc_mutant("        off = [f\"{k} {facts['model'][k]}\" for k, v in readings.items()\n",
                      "        off = [f\"{k} {facts['model'][k]}\" for k, v in {}.items()\n"),
            lambda s: (lambda f: f is None or not f["answers"]
                       or "default openai/gpt-6.2-sol-healthcare" in (f["problem"] or ""))(oc.facts(s)[0]))
    oc.set(default=None)
    good = oc_read(oc.p.bridge_state)
    with open(oc.p.bridge_state, "w") as f:
        f.write("{not json")
    facts, rc, r = oc.facts()
    check("10 with an unparseable bridge.json, problem names it",
          facts and f"{oc.p.bridge_state}: unreadable: " in (facts["problem"] or ""), json.dumps(facts))
    with open(oc.p.bridge_state, "wb") as f:
        f.write(good)
    oc_kill(OC_PROCS[-1])
    facts, rc, r = oc.facts()
    check("10 with no server answering: exit 1, answers false, problem names it",
          rc == 1 and facts and facts["answers"] is False and "no answer from" in (facts["problem"] or ""),
          json.dumps(facts))

    def kid_counted(oc):
        oc.set(sessions=[{"id": "ses_kid", "parentID": oc.sid, "cost": 0.5}])
        oc.start()
        oc.booted()
        oc.settle()
        oc.stop()
        oc.session_unit()
        oc.set(known=[oc.sid])
        oc.serve()
        facts, rc, r = oc.facts()
        oc_kill(OC_PROCS[-1])
        return facts is not None and facts["estimated_cost_dollars"] == 1.75
    control("OC10 only the root session read: the child's cost is left out of estimated_cost_dollars",
            oc_mutant("            listed = [(s[\"id\"], s[\"cost\"]) for s in self.client.sessions() or []\n",
                      "            listed = None if True else [(s[\"id\"], s[\"cost\"]) for s in self.client.sessions() or []\n"),
            lambda s: oc_run_probe(s, kid_counted, reached=oc_booted, control={"root": {"cost": 1.25}}))
    oc = OC()
    oc.session_unit()
    facts, rc, r = oc.facts()
    check("10 with no bridge.json, estimated_cost_dollars and spend are null",
          facts is not None and facts["estimated_cost_dollars"] is None and facts["spend"] is None,
          r.stdout + r.stderr)
    oc = OC()
    facts, rc, r = oc.facts()
    check("10 an agent that does not run on opencode: exit 2", rc == 2 and facts is None, r.stdout + r.stderr)

    # --- T4b: the subagent readings in opencode-facts (design 3.9, R10) ---
    # The one way off the pin the empty catalog leaves: a child given the pinned
    # model without its variant runs with none. supervisor_pid's mtime is the
    # start; A is a child at exactly that instant (the bound is "at or after")
    # on the pin without its variant, B a child off the pin from before it (an
    # earlier pin's child), C a child on the pin, X off the pin after it but
    # not of this root's family. Only A may be named: without the start bound
    # B joins it (OCSB), without the comparison nothing is named (OCSC).
    t0 = oc_epoch(OC_T0)
    oc = OC()
    oc.session_unit()
    os.makedirs(oc.p.root)
    with open(oc.p.session_file, "w") as f:
        f.write(oc.sid + "\n")
    with open(oc.p.supervisor_pid, "w") as f:
        f.write("1\n")
    os.utime(oc.p.supervisor_pid, (t0, t0))
    variantless = {"providerID": "openai", "id": "gpt-6.3-astra", "variant": "default"}
    oc.set(known=[oc.sid], sessions=[
        {"id": "ses_A", "parentID": oc.sid, "model": variantless, "time": {"updated": t0 * 1000}},
        {"id": "ses_B", "parentID": oc.sid, "model": OC_FALLBACK, "time": {"updated": (t0 - 5) * 1000}},
        {"id": "ses_C", "parentID": oc.sid, "model": OC_PIN, "time": {"updated": (t0 + 5) * 1000}},
        {"id": "ses_X", "model": OC_FALLBACK, "time": {"updated": (t0 + 5) * 1000}}])
    oc.serve()
    want_problem = "model readings differ from the pin openai/gpt-6.3-astra#high: subagent ses_A openai/gpt-6.3-astra"
    readings = {"pinned": "openai/gpt-6.3-astra#high", "default": "openai/gpt-6.3-astra",
                "agent": "openai/gpt-6.3-astra#high", "session": "openai/gpt-6.3-astra#high"}

    def family_read(f):
        """Positive evidence the run reached the subagent readings: it answered,
        read the root from session-id, and added up the family's tokens (the
        family's one other reader). A run that read no root names no child for
        that reason alone, which is not the defect a control is there for."""
        return f is not None and f["answers"] and f["session"] == oc.sid and f["tokens_total"] is not None

    def names_a_only(f):
        return family_read(f) and f["problem"] == want_problem and f["model"] == readings
    facts, rc, r = oc.facts()
    check("T4b opencode-facts names the child on the pin without its variant, updated at the supervisor's start "
          "(and not the earlier child, the child on the pin, or another root's session); `model` unchanged",
          rc == 0 and names_a_only(facts), json.dumps(facts) + r.stderr[-400:])
    for name, old, new in (
            ("OCSB the subagent readings without the start bound (an earlier pin's child is named)",
             '        if updated / 1000 >= start and not model_matches(s.get("model"), pin):\n',
             '        if not model_matches(s.get("model"), pin):\n'),
            ("OCSC no subagent comparison (problem null with a child off the pin)",
             "                    off += subagents_off_pin(family, sid, pin, start)\n",
             "                    pass\n")):
        control(name, oc_mutant(old, new),
                lambda s: (lambda f: not family_read(f) or names_a_only(f))(oc.facts(s)[0]))
    os.unlink(oc.p.supervisor_pid)
    facts, rc, r = oc.facts()
    check("T4b with no supervisor_pid no subagent is read: problem null for the same sessions",
          rc == 0 and family_read(facts) and facts["problem"] is None and facts["model"] == readings,
          json.dumps(facts))
    oc_kill(OC_PROCS[-1])


try:
    oc_section()
finally:
    for p in OC_PROCS:
        oc_kill(p)

# === S. the production Slack descriptor, once this tree has one ==============
print("--- S. this tree's own Slack descriptor ---")
sys.path.insert(0, os.path.join(FLEET, "lib"))
from fleetlib import transports  # noqa: E402

real = [t for t in transports.all(os.path.join(FLEET, ".claude", "skills")) if t["name"] == "slack"]
if real:
    w = real[0]["watch"]
    check("the Slack transport this tree ships keeps today's job, config variable, script and "
          "line prefix, so the units it renders are the ones already enabled",
          (w["job"], w["config_env"], w["script"], real[0]["line_prefix"])
          == ("slack-watch", "SLACK_WATCH_CONFIG", "watch.py", "SLACK"), str(real[0]))
else:
    print("[NOT RUN] this tree has no .claude/skills/*/transport.json named slack: nothing "
          "to compare (no verdict either way)")

shutil.rmtree(TMP)
print()
if _no_verdict:
    print(f"NO VERDICT for {len(_no_verdict)} control(s), not built or passed against "
          f"their mutant: {', '.join(_no_verdict)} - the checks they guard are not shown "
          "to see the defect they are for")
if _failures:
    print(f"FAILED: {len(_failures)} check(s): {', '.join(_failures)}")
    sys.exit(1)
if _no_verdict:
    print("NO VERDICT: no check failed, and no pass is claimed")
    sys.exit(3)
print("ALL CHECKS PASSED")

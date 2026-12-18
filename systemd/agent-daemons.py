#!/usr/bin/env python3
"""agent-daemons.py - each agent's scheduler and chat watchers as user services.

Every standing agent runs the scheduler (`sched.py`, from the scheduled-tasks
skill) and one watcher per WORKING chat transport (the transport's
`watch.script`, from that transport's skill). They run as user services of the
host's service manager, with a restart on every exit but 0, writing to a log
under the agent's own home:

    <agents root>/<agent>/state/daemons/<job>.log     job = sched | <watch.job>

Under systemd each job is a templated user unit, `agent-sched@<agent>.service`
and `agent-<watch.job>@<agent>.service` (for Slack,
`agent-slack-watch@<agent>.service`); under launchd (macOS) each is one
LaunchAgent per agent, `<prefix>.<job>.<agent>` (fleetlib.services names both).

The jobs are `sched` plus one per working transport, read from the transport
registry (`fleetlib.transports.working()`): a transport job's unit, its config
file under the agent home (`config/<watch.job>.json`), the environment variable
naming that file (`watch.config_env`), its script and its default follower
filter (`watch.follow_include`) all come from the transport's `transport.json`.
The agents root is `agents_root` in the host settings (`fleetlib.paths.host()`).

A session does not run the daemons. It runs the FOLLOWER (`follow`) under a
Monitor: the follower prints every complete line of the log it has not delivered
yet, from a byte cursor beside the log, so a line written while no Monitor was
armed is delivered on the next arm instead of being lost.

Modes (one script, one mode argument):

  follow <agent> <job>   print undelivered log lines; alert when the unit is down
  rotate <log>           systemd's ExecStartPre: move a log over --max-bytes aside
                         to <log>.1
  exec --log <log> [--env-file <f>] -- <argv>...
                         launchd's stand-in for ExecStartPre and EnvironmentFile:
                         rotate the log, point stdout and stderr at it, apply
                         <f>'s KEY=VALUE lines over the environment, and exec
                         <argv> (same pid, so the process is the daemon's)
  jobs [--json]          print the job table: one line per job, or with --json
                         the units' interpreter and every job's unit, script,
                         log and config as JSON, which `fleet pin-daemons` and
                         `fleet status` read instead of keeping their own copy;
                         of the host settings it reads only the optional
                         `python`, and runs without them
  status <agent> [--json]  each job's unit, state, pid, restarts and command
                         line, and whether it writes to a replaced log (DEAF;
                         --json: log_replaced, the reason, false, or null when
                         its output cannot be read); exit 1 when a job the
                         agent has a config for is not active or is DEAF. The
                         portable "are my daemons up" check
  refresh [--dry-run]    the timer's job: restart a unit whose process writes to a
                         replaced log (its stdout or stderr is not the file at
                         the job's log path), first appending to the log the
                         lines it wrote to the replaced file that nobody has
                         (SALVAGE below), or whose RUNNING script, config
                         file or <job>.env is newer than its process, or whose
                         process is over a day old; one run at a time (a
                         second exits 0 doing nothing); --dry-run prints every
                         unit's decision, with the lines it would salvage,
                         and restarts nothing
  render-units --units refresh|all (--out <dir> | --list) [--host-config <file>]
                         write the unit files rendered from this tree's
                         templates into <dir>, replacing (never writing through)
                         what is there; --list prints their names and writes
                         nothing. `fleet install` calls it. Under launchd `all`
                         is the refresh job plus a plist for every job instance
                         already installed (there are no template units). Every
                         unit names --host-config as FLEET_HOST_CONFIG, else the
                         host settings file the render reads
  --install <agent>...   enable --now the refresh job and each job whose config
                         file exists for each agent; under systemd the units
                         must already be rendered into the user unit directory,
                         under launchd the refresh plist must be and each
                         agent's job plists are rendered here
  --uninstall [<agent>...]  stop the agents' units; with no agent, also the
                         refresh job, and remove the rendered unit files
  opencode <agent> --name <Agent-Name> [--follow <job>]...
                         the session supervisor of an agent on the opencode
                         harness, its session unit's ExecStart (Linux only):
                         render the agent's opencode home, run its private
                         opencode server, and post into its one session the
                         boot message, every line of the --follow jobs' logs,
                         and the compaction, provider and spend notices; hold
                         the lines while the provider refuses the agent's key
                         or one of its spend limits (FLEET_OPENCODE_SPEND_LIMITS)
                         is reached. Exit 2 on a configuration error (the unit's
                         RestartPreventExitStatus), 3 on a host fault, 1 when the
                         server dies, 0 when stopped by a signal
  opencode-facts <agent> one JSON object: an opencode agent's unit, liveness,
                         version, model readings, holds, spend and spend limits
                         (from the bridge.json the supervisor writes; it writes
                         nothing). Exit 0 the server answers, 1 it does not, 2 a
                         usage error or not an opencode agent

Lines the follower prints itself, so a session can tell them from the daemon's:

  DAEMON-ALERT <unit> ...     the unit is not active, or it restarted on its own
  DAEMON-OK <unit> ...        an alerted unit is active again
  DAEMON-BACKLOG <unit> ...   more undelivered lines than --replay-max; header
                              for the condensed replay that follows it
  DAEMON-FOLLOW ...           the follower's own condition (another follower
                              holds the log, the log was truncated or replaced)
  DAEMON-REFRESH ...          written INTO the log by `refresh` before it restarts
                              a unit, so the reason reaches the session in order
  DAEMON-SALVAGE ...          written INTO the log by `refresh` before that line:
                              the header of the lines a daemon wrote to its
                              replaced log, which follow it

Exit codes: 0 ran (or refused as a duplicate follower), 2 usage/refused, 3
environment fault (no host settings, no fleetlib beside this script, a broken
transport descriptor, no install checkout to render the units against).

`rotate` and `exec` read no host settings and import nothing from the fleet:
one runs before every systemd unit and the other IS every launchd job's first
process, so anything they depended on could keep every daemon on the host from
starting. agent-daemons.test.py runs `exec` from a tree with no lib/ to pin it.

This script finds its fleet tree through `realpath(__file__)`, never `abspath`:
it is also run through a symlink from outside the tree (a retired copy's path
kept as a link), and the link's own directory holds neither `lib/` nor the
templates.

Stdlib only, plus fleetlib from this tree's lib/. Environment overrides exist
for the offline test and nothing else: AGENT_DAEMONS_ROOT (the agents root,
instead of host.json's agents_root); the service manager and process seams are
fleetlib.services' (FLEET_SERVICE_BACKEND, AGENT_DAEMONS_SYSTEMCTL or
FLEET_SYSTEMCTL, FLEET_LAUNCHCTL, AGENT_DAEMONS_PROC or FLEET_PROC).
FLEET_PYTHON names the units' interpreter, else host.json's `python` (which
`fleet install` writes from FLEET_PYTHON), else /usr/bin/python3 under systemd
and Homebrew's /opt/homebrew/bin/python3 under launchd, since macOS's own
/usr/bin/python3 is older than the fleet's floor.
"""

import argparse
import base64
import datetime
import fcntl
import functools
import glob
import importlib
import json
import os
import re
import secrets
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

# No bytecode from any mode, the follower a session runs included: the fleet
# checkout is code the agents user may not write (the units also set
# PYTHONDONTWRITEBYTECODE for the daemons and whatever they start).
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
FLEET = os.path.dirname(HERE)
# The two systemd units `--units refresh` renders: (template under systemd/, unit file).
TIMER = "agent-daemons-refresh.timer"
REFRESH_UNITS = (("agent-daemons-refresh.service.in", "agent-daemons-refresh.service"),
                 ("agent-daemons-refresh.timer", TIMER))
REFRESH_PLIST = "agent-daemons-refresh.plist.in"
# Job templates per backend: (scheduler, chat watcher).
TEMPLATES = {"systemd": ("agent-sched@.service.in", "agent-watch@.service.in"),
             "launchd": ("agent-sched.plist.in", "agent-watch.plist.in")}
PYTHON = "/usr/bin/python3"                  # systemd units' interpreter (@PYTHON@)
PYTHON_LAUNCHD = "/opt/homebrew/bin/python3"  # launchd jobs': macOS's own python3 is 3.9

REALERT_SECS = 1800       # a unit that stays down is re-announced at most this often
MAX_LOG_BYTES = 10 * 1024 * 1024
FIRST_CHECK_SECS = 10.0   # the first unit check after an arm
# The Monitor harness kills its command at 30 minutes. A line printed and flushed
# into the pipe in the moment before that kill is never read by the harness, and
# the cursor is already past it, so it is lost. The follower therefore ends ITSELF
# before the kill: what it printed is read to EOF, and a line written after it
# stops waits past the cursor for the next arm.
MAX_SECS_DEFAULT = 1740.0


class Fault(Exception):
    """The host or the fleet tree is not in a state this mode can work from (exit 3)."""


def refuse(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)
    sys.exit(2)


def fleetlib():
    lib = os.path.join(FLEET, "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    try:
        import fleetlib.paths
        import fleetlib.services
        import fleetlib.transports
    except ImportError as e:
        raise Fault(f"fleetlib is not importable from {lib} ({e}): "
                    f"run this script from a fleet tree") from None
    return fleetlib


def svc():
    """fleetlib.services: the service manager and the process readers."""
    return fleetlib().services


def python() -> str:
    """Every unit's interpreter, @PYTHON@ in the templates: $FLEET_PYTHON, else
    host.json's `python` (`fleet install` writes it from FLEET_PYTHON), else the
    backend's default."""
    return (os.environ.get("FLEET_PYTHON") or fleetlib().paths.host_option("python")
            or (PYTHON if svc().backend() == "systemd" else PYTHON_LAUNCHD))


@functools.cache
def root() -> str:
    env = os.environ.get("AGENT_DAEMONS_ROOT")
    if env:
        return env
    return os.path.expanduser(fleetlib().paths.host()["agents_root"]).rstrip("/")


@functools.cache
def jobs() -> dict:
    """job -> what runs it. `sched`, then one job per working transport (by name)."""
    sched_t, watch_t = TEMPLATES[svc().backend()]
    out = {"sched": {"template": sched_t,
                     "script": os.path.join(FLEET, ".claude", "skills", "scheduled-tasks",
                                            "sched.py"),
                     "config": "config/scheduler.json", "config_env": "SCHED_CONFIG",
                     "include": None, "transport": None, "line_prefix": None}}
    for t in fleetlib().transports.working():
        w = t["watch"]
        job = w["job"]
        if job in out:
            raise Fault(f"two daemon jobs are named {job!r} (transport {t['name']} and "
                        f"{out[job]['transport'] or 'the scheduler'}); a watch.job is unique")
        out[job] = {"template": watch_t,
                    "script": os.path.join(t["skill_dir"], w["script"]),
                    "config": f"config/{job}.json", "config_env": w["config_env"],
                    "include": w["follow_include"], "transport": t["name"],
                    "line_prefix": t["line_prefix"]}
    return out


def priority_default() -> str:
    """A backlog keeps these first: a due task and a direct message are the lines a
    condensed replay must not drop in favour of channel chatter. One `<PREFIX> DM `
    per working transport, so with Slack alone this is exactly
    ^(SCHED due|SCHED alert|SLACK DM |DAEMON-)."""
    dms = "".join(re.escape(j["line_prefix"]) + " DM |" for j in jobs().values()
                  if j["transport"])
    return f"^(SCHED due|SCHED alert|{dms}DAEMON-)"


def unit_name(job: str, agent: str) -> str:
    """The job's unit (systemd; the template when `agent` is empty) or label (launchd)."""
    return svc().unit("job", agent or None, job)


LOG_DIR = os.path.join("state", "daemons")    # under the agent home; --install creates it


def log_rel(job: str) -> str:
    """The job's log, relative to the agent home."""
    return os.path.join(LOG_DIR, f"{job}.log")


def log_path(agent: str, job: str) -> str:
    return os.path.join(root(), agent, log_rel(job))


def utc_iso(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# follow
# ---------------------------------------------------------------------------


class Follower:
    def __init__(self, log, unit, include=None, exclude=None, priority=None,
                 replay_max=20, check_secs=60.0, poll_secs=0.5, out=None,
                 max_secs=MAX_SECS_DEFAULT, label=None):
        self.log = log
        self.unit = unit
        self.cursor_path = log + ".cursor"
        self.include = re.compile(include) if include else None
        self.exclude = re.compile(exclude) if exclude else None
        self.priority = re.compile(priority) if priority else None
        self.replay_max = max(1, replay_max)
        self.check_secs = check_secs
        self.poll_secs = poll_secs
        self.out = out or sys.stdout
        self.max_secs = max_secs
        self.label = label or unit
        self.cur = None

    # -- cursor ---------------------------------------------------------------

    def load(self) -> None:
        try:
            with open(self.cursor_path) as f:
                self.cur = json.load(f)
        except (OSError, ValueError):
            self.cur = None
        if not isinstance(self.cur, dict):
            self.cur = None
        fresh = self.cur is None
        if fresh:
            # No cursor, or JSON that is not an object (every method here reads it as
            # one): start at the end of what is there now. A log that does not
            # exist yet starts at 0, so nothing the daemon writes after this is skipped.
            try:
                st = os.stat(self.log)
                self.cur = {"ino": st.st_ino, "offset": st.st_size}
            except FileNotFoundError:
                self.cur = {"ino": None, "offset": 0}
        # `born` and `gen` make the delivery key emit() receives, (born, gen,
        # offset). `born` is set when the cursor is created and never changes; `gen`
        # rises each time the cursor starts over on a file (carried()). So the key
        # names one line for as long as this cursor file lives, across rotations,
        # truncations and inode numbers the filesystem reuses. A cursor written
        # before the two existed gains them here, and on disk at its next save: its
        # `born` comes from its own saved_at, so every load until that save derives
        # the same key. load() does not save it itself, because saved_at dates the
        # next DAEMON-BACKLOG. A cursor with no saved_at (every version writes one;
        # a hand-made file may not) takes `born` from the clock, which a second load
        # would not derive again, so that one is saved at once: a kill before the
        # first line's save would otherwise give that line a second key.
        self.cur.setdefault("born", int(self.cur.get("saved_at") or time.time()))
        self.cur.setdefault("gen", 0)
        if fresh or not self.cur.get("saved_at"):
            self.save()

    def save(self) -> None:
        self.cur["saved_at"] = time.time()
        tmp = self.cursor_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.cur, f)
        os.replace(tmp, self.cursor_path)

    def carried(self) -> dict:
        """What the cursor keeps when it starts over on a file (the log appeared,
        was rotated or replaced, or was truncated): everything but its position in
        the old file (ino, offset, replaced), with `gen` one higher. `born` stays,
        so no line of the new file gets a key a line of the old one had; a new
        cursor dict without it would restart `gen` and reuse keys. The unit
        check's state stays too: a unit's start is what rotates its log
        (ExecStartPre, or `exec` under launchd), so a new dict that forgot
        `nrestarts` would let exactly that restart pass unalerted."""
        kept = {k: v for k, v in self.cur.items() if k not in ("ino", "offset", "replaced")}
        return kept | {"gen": self.cur["gen"] + 1}

    def emit(self, line: str, key=None) -> None:
        """Print, flush, THEN the caller saves. A follower killed between the two
        repeats the line on the next arm; it can never skip one.

        `key` is the line's delivery key: (born, gen, offset) for a line read from
        the log, offset being the cursor's position just past it; None for a line
        the follower makes itself (DAEMON-BACKLOG, DAEMON-FOLLOW, DAEMON-ALERT,
        DAEMON-OK). Printing ignores it. A subclass that delivers the line
        elsewhere names it by the key: a line repeated after a kill comes with the
        same key, so the receiver can tell it is the same line."""
        self.out.write(line + "\n")
        self.out.flush()

    # -- lines ----------------------------------------------------------------

    def wanted(self, line: str) -> bool:
        if not line.strip():
            return False
        if self.include and not self.include.search(line):
            return False
        if self.exclude and self.exclude.search(line):
            return False
        return True

    def drain(self, path: str, ino: int) -> bool:
        """Deliver every complete line of `path` past the cursor. False if the file
        is not the one the cursor names (gone, or a different inode)."""
        try:
            f = open(path, "rb")
        except FileNotFoundError:
            return False
        with f:
            if os.fstat(f.fileno()).st_ino != ino:
                return False
            start = self.cur["offset"]
            f.seek(start)
            data = f.read()
        end = data.rfind(b"\n")
        if end < 0:
            return True                      # nothing complete yet; a partial waits
        items, pos = [], start
        for raw in data[:end + 1].split(b"\n")[:-1]:
            pos += len(raw) + 1
            text = raw.decode("utf-8", "replace").rstrip("\r")
            if self.wanted(text):
                items.append((text, pos))
        last = start + end + 1
        if len(items) > self.replay_max:
            items = self.condense(items, start)
        for text, pos in items:
            self.emit(text, key=(self.cur["born"], self.cur["gen"], pos))
            self.cur["offset"] = pos
            self.save()
        if self.cur["offset"] != last:       # filtered or dropped tail
            self.cur["offset"] = last
            self.save()
        return True

    def condense(self, items, start):
        n, m = len(items), self.replay_max
        pri = [i for i, (t, _) in enumerate(items) if self.priority and self.priority.search(t)]
        keep = set(pri[-m:])
        for i in range(n - 1, -1, -1):
            if len(keep) >= m:
                break
            keep.add(i)
        since = utc_iso(self.cur.get("saved_at") or time.time())
        kept_pri = len(keep.intersection(pri))
        self.emit(f"DAEMON-BACKLOG {self.unit}: {n} lines since {since}, showing the "
                  f"newest {m}" + (f" ({kept_pri} priority lines kept first)" if kept_pri else "")
                  + f"; all {n} are in {self.log} from byte {start}")
        return [items[i] for i in sorted(keep)]

    def poll_log(self) -> None:
        try:
            st = os.stat(self.log)
        except FileNotFoundError:
            return
        ino = self.cur.get("ino")
        if ino is None:
            self.cur = {"ino": st.st_ino, "offset": 0} | self.carried()
            self.save()
            ino = st.st_ino
        if st.st_ino != ino:
            # Rotated: finish the old file first if `rotate` moved it to .1. Its lines
            # keep the old file's `gen`: the new dict below raises it, after the drain.
            if not self.drain(self.log + ".1", ino):
                self.emit(f"DAEMON-FOLLOW {self.log} was replaced and the file the cursor "
                          f"named is gone; reading the new one from the start")
            # How far the old file was delivered: refresh's salvage reads it
            # (delivered_offset) when a daemon still writes to that file.
            self.cur = {"ino": st.st_ino, "offset": 0,
                        "replaced": {"ino": ino, "offset": self.cur["offset"]}} | self.carried()
            self.save()
        elif st.st_size < self.cur["offset"]:
            self.emit(f"DAEMON-FOLLOW {self.log} is shorter than the saved position "
                      f"({st.st_size} < {self.cur['offset']}): truncated; reading from the start")
            self.cur["offset"] = 0
            self.cur |= self.carried()
            self.save()
        if st.st_size > self.cur["offset"] or st.st_ino != ino:
            self.drain(self.log, self.cur["ino"])

    # -- the unit -------------------------------------------------------------

    def check_unit(self, now: float) -> None:
        s = svc().status(self.unit)
        active = s["active"] == "active"
        nr = s["restarts"]
        prev_nr = self.cur.get("nrestarts")
        # A unit the last check saw STOPPED - inactive or failed, with nothing
        # going to restart it (a restart the manager has scheduled reads
        # activating) - can only be running again because something outside
        # started it: the start the GUARD alert below names, or a person's.
        # launchd counts that start in `runs` (restarts are runs - 1, kickstart
        # included), so without this the recovery the alert asked for reads as a
        # crash and its DAEMON-OK never comes. So that rise is no restart of the
        # unit's own. `stopped` is kept across arms (`was_active` is not), so a
        # start made while no follower ran is not misread either. The price: a
        # crash in the same interval as that start reads as the recovery too; its
        # lines are in the log the follower delivers, and the next one is counted.
        rose = prev_nr is not None and nr > prev_nr and not self.cur.get("stopped")
        desc = (f"{s['active']}/{s['sub']}, result={s['result']}"
                + (f", load={s['load']}" if s["load"] != "loaded" else ""))
        msg = None
        if not active:
            hint = ""
            if s["load"] == "not-found":
                hint = " - the unit is not installed (agent-daemons.py --install)"
            elif s["active"] == "inactive" and s["result"] == "success":
                hint = (" - a clean exit is a GUARD refusal (another copy holds the lock, "
                        "or CLAUDE_CONFIG_DIR is not the owner); its line is in the log; "
                        "fix that, then " + svc().hint("start", self.unit))
            due = (self.cur.get("was_active") is not False
                   or now - self.cur.get("alerted_at", 0) >= REALERT_SECS or rose)
            if due:
                msg = f"DAEMON-ALERT {self.unit} is not active ({desc}){hint}"
        elif rose:
            msg = (f"DAEMON-ALERT {self.unit} restarted on its own {nr - prev_nr} time(s) "
                   f"since the last check ({desc}); the reason is in {self.log}")
        elif self.cur.get("was_active") is False:
            msg = f"DAEMON-OK {self.unit} is active again"
        if msg:
            self.emit(msg)
            self.cur["alerted_at"] = now
        self.cur["was_active"] = active
        self.cur["stopped"] = s["active"] in ("inactive", "failed")
        self.cur["nrestarts"] = nr
        self.save()

    def run(self, once=False) -> None:
        self.load()
        # Forget the last arm's verdict: a session that just armed is told about a
        # unit that is down now, whatever an earlier follower already said.
        self.cur.pop("was_active", None)
        started = time.monotonic()
        next_check = started + min(self.check_secs, FIRST_CHECK_SECS)
        while True:
            if not once and self.max_secs and time.monotonic() - started >= self.max_secs:
                self.emit(f"DAEMON-FOLLOW {self.label}: stopping after {self.max_secs:.0f} s, "
                          f"before the Monitor's 30-minute kill; nothing undelivered is "
                          f"lost - re-arm the follower to keep receiving")
                return
            self.poll_log()
            if once or time.monotonic() >= next_check:
                self.check_unit(time.time())
                next_check = time.monotonic() + self.check_secs
            if once:
                return
            time.sleep(self.poll_secs)


def take_follow_lock(log: str):
    """The descriptor of `<log>.follow.lock` with an exclusive flock held on it, or
    None when another follower holds it. One follower per log, whether it prints
    (follow) or posts (the opencode bridge): two would each deliver every line."""
    os.makedirs(os.path.dirname(log), exist_ok=True)
    lock = os.open(log + ".follow.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(lock)
        return None
    return lock


def cmd_follow(a) -> None:
    js = jobs()
    if a.job not in js:
        refuse(f"unknown job {a.job!r}; one of {', '.join(js)}")
    # A watch job with no --include gets its transport's follow_include; an
    # explicit --include (an empty one included, which means no filter) wins.
    include = js[a.job]["include"] if a.include is None else a.include
    priority = priority_default() if a.priority is None else a.priority
    log = a.log or log_path(a.agent, a.job)
    unit = a.unit or unit_name(a.job, a.agent)
    if take_follow_lock(log) is None:
        print(f"DAEMON-FOLLOW another follower already delivers {log}; not following",
              flush=True)
        sys.exit(0)
    f = Follower(log, unit, include, a.exclude, priority, a.replay_max,
                 a.check_secs, a.poll_secs, max_secs=a.max_secs,
                 label=f"follow {a.agent} {a.job}")
    try:
        f.run(once=a.once)
    except BrokenPipeError:
        # The Monitor went away mid-line. The cursor was not advanced past it.
        os._exit(0)
    except KeyboardInterrupt:
        pass


# ---------------------------------------------------------------------------
# rotate, exec: no host settings, nothing from fleetlib
# ---------------------------------------------------------------------------


def rotate(log: str, max_bytes: int) -> None:
    try:
        size = os.path.getsize(log)
    except FileNotFoundError:
        return
    if size > max_bytes:
        os.replace(log, log + ".1")


def cmd_rotate(a) -> None:
    rotate(a.log, a.max_bytes)


def read_env_file(path: str) -> dict:
    """KEY=VALUE lines as systemd's EnvironmentFile reads them: blank lines and
    lines starting with # or ; skipped, one pair of matching outer quotes
    removed. A missing file is no variables (the units' EnvironmentFile=-)."""
    try:
        with open(path) as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        return {}
    out = {}
    for line in lines:
        line = line.strip()
        if not line or line[0] in "#;" or "=" not in line:
            continue
        k, v = (x.strip() for x in line.split("=", 1))
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        out[k] = v
    return out


def cmd_exec(argv) -> None:
    """exec --log <log> [--env-file <f>] [--max-bytes N] -- <argv>..."""
    usage = "usage: agent-daemons.py exec --log <log> [--env-file <f>] [--max-bytes N] -- <argv>..."
    if "--" not in argv:
        refuse(usage)
    i = argv.index("--")
    opts, target = argv[:i], argv[i + 1:]
    known = {"--log": None, "--env-file": None, "--max-bytes": str(MAX_LOG_BYTES)}
    while opts:
        if opts[0] not in known or len(opts) < 2:
            refuse(usage)
        known[opts[0]] = opts[1]
        opts = opts[2:]
    if not known["--log"] or not target:
        refuse(usage)
    log = known["--log"]
    rotate(log, int(known["--max-bytes"]))
    # launchd opened stdout and stderr on the log before this ran; after a
    # rotation those descriptors name <log>.1, so both are pointed at <log> again.
    fd = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    os.dup2(fd, 1)
    os.dup2(fd, 2)
    if fd > 2:
        os.close(fd)
    env = dict(os.environ)
    if known["--env-file"]:
        env.update(read_env_file(known["--env-file"]))
    try:
        os.execve(target[0], target, env)
    except OSError as e:
        print(f"agent-daemons.py exec: cannot run {target[0]}: {e}", file=sys.stderr, flush=True)
        sys.exit(127)


# ---------------------------------------------------------------------------
# spend ledger (design 3.12): pure arithmetic over bridge.json's `spend`
# ---------------------------------------------------------------------------
# The opencode supervisor's bridge and `opencode-facts` call these and restate
# none of them. Nothing here reads a file, the network or the clock, or logs:
# every `now` is epoch seconds passed in, and every date is the UTC date, never
# local time, so a day, an ISO week and a calendar month run on UTC boundaries
# and a held agent resumes at an instant a person can be told.
#
# Every figure is US dollars, the unit of opencode's `cost`. A sum or a
# difference of figures goes through _spend_sum(), never `+` on floats: ten
# increments of 0.1 added as floats make 0.9999999999999999, which is below a
# daily=1 limit, so a limit the decimal figures reach would not hold the agent.
# agent-daemons-spend.test.py pins each property below with a negative control.

SPEND_WINDOWS = ("daily", "weekly", "monthly", "total")
# FLEET_OPENCODE_SPEND_LIMITS's grammar, verbatim from design 3.12. It is matched
# with fullmatch(): `$` under match() also matches before a trailing newline.
# [0-9], never \d: \d matches every Unicode digit, and float() reads those too,
# so "total=" followed by an Arabic-Indic five would become a limit of 5.
SPEND_LIMITS_GRAMMAR = re.compile(r"^(daily|weekly|monthly|total)=[0-9]{1,7}(\.[0-9]{1,2})?(,(daily|weekly|monthly|total)=[0-9]{1,7}(\.[0-9]{1,2})?)*$")
# A session entry not read for this many days is dropped (at the first pass
# whose UTC date is last_seen + 35). A session read again after that is counted
# again in full: the error falls on the side of holding early.
SPEND_SESSION_UNREAD_DAYS = 35
# A dollars_by_day date older than this many days is dropped (kept through the
# pass on date + 62, dropped from date + 63). It must stay at least 30, the age
# of a month's first day on its 31st: below that a monthly window loses days and
# a monthly hold lifts early.
SPEND_DAY_KEEP_DAYS = 62
SPEND_RESUMED_TEXT = ("FLEET-SPEND-RESUMED: your spend limit no longer holds you; "
                      "lines received meanwhile follow.")
SPEND_RESUMED_AT_START_LINE = "OPENCODE-SPEND-RESUMED: no limit reached at start"
SPEND_LIMIT_TEMPLATE = ("FLEET-SPEND-LIMIT: your spend limit is reached: {}. These are "
                        "opencode's estimates of what you spent. Tell the person you "
                        "answer to, in one short message, that you are paused and why. "
                        "Then end your turn: from now on, lines wait, and they reach you "
                        "when the limit lifts.")


def _spend_sum(*amounts) -> float:
    """The dollars `amounts` add up to; a difference is a sum with a negated term.
    Each amount is taken as the decimal its repr prints, which is the number
    bridge.json stores and which reads back as the same float; the sum is exact
    in decimal and rounded to a float once. So figures with a few decimals,
    opencode's usual ones, add up to exactly their decimal total however many
    are added, and a sum that needs more digits than a float holds becomes the
    float nearest it (to within decimal's 28 significant digits), as one float
    addition would. The result is always a float: a Decimal in the ledger would
    make it unwritable as JSON."""
    import decimal
    return float(sum((decimal.Decimal(repr(float(a))) for a in amounts), decimal.Decimal(0)))


def _spend_today(now: float) -> datetime.date:
    return datetime.datetime.fromtimestamp(now, datetime.timezone.utc).date()


def _spend_bounds(window: str, today: datetime.date) -> tuple:
    """(first date, first date of the next window) of the calendar window holding
    `today`. The ISO week runs Monday to Sunday (`isocalendar`, weekday 1 is
    Monday) and crosses month and year ends: 2027-01-01 is in 2026-W53."""
    if window == "daily":
        return today, today + datetime.timedelta(days=1)
    if window == "weekly":
        first = today - datetime.timedelta(days=today.isocalendar().weekday - 1)
        return first, first + datetime.timedelta(days=7)
    if window == "monthly":
        first = today.replace(day=1)
        return first, (first + datetime.timedelta(days=31)).replace(day=1)
    raise ValueError(f"{window!r} is not a calendar window")


def spend_dollars(amount: float) -> str:
    """A dollar figure as every spend text prints it: two decimals, no sign, no
    grouping (2300.00). A limit has at most two decimals, so a spend at or above
    it never prints below it."""
    return f"{amount:.2f}"


def parse_spend_limits(value) -> dict:
    """FLEET_OPENCODE_SPEND_LIMITS (None when absent) -> {window: dollars or None}
    for all four windows; absent or empty is no limit. Anything else raises
    ValueError(<reason>), the reason exactly one of design 3.12's three, which
    the supervisor prints as `OPENCODE-CONFIG FLEET_OPENCODE_SPEND_LIMITS:
    <reason>` before it exits 2. A value with several faults gets the first
    reason in 3.12's order (grammar, a window named twice, an amount of 0), and
    within one reason the first window the value names."""
    limits = dict.fromkeys(SPEND_WINDOWS)
    if not value:
        return limits
    if not SPEND_LIMITS_GRAMMAR.fullmatch(value):
        raise ValueError("not <window>=<dollars>[,...]")
    pairs = [item.split("=") for item in value.split(",")]
    names = [window for window, _ in pairs]
    for window in names:
        if names.count(window) > 1:
            raise ValueError(f"{window} named twice")
    for window, dollars in pairs:
        if float(dollars) == 0:
            raise ValueError(f"{window}=0 holds the agent for ever: "
                             "leave the window out to switch it off")
        limits[window] = float(dollars)
    return limits


def new_ledger(now: float, limits: dict) -> dict:
    """A new `spend` ledger, counting from `now`; a window `limits` does not name
    has no limit."""
    return {"counting_since": int(now),
            "limit_dollars": {window: limits.get(window) for window in SPEND_WINDOWS},
            "total_dollars": 0.0, "dollars_by_day": {}, "sessions": {}, "held": None}


def _spend_reading(session_id, cost) -> bool:
    """Whether a pass counts this reading: an id that is a non-empty string and a
    cost that is a finite number of dollars, 0 or more. Anything else is left out
    of the pass like a read that raised, which loses nothing, because the cost is
    cumulative and the next good reading counts it. Kept, a NaN as `last` would
    make every later increment 0, an infinity would hold the agent for good, and
    an id that is not a string is another key once bridge.json is read back (7
    comes back as "7"), so its session would be counted again in full after every
    restart; beside string ids it would also make spend_pass's own sorted
    comparison raise, and no later pass would count anything."""
    return (isinstance(session_id, str) and session_id != ""
            and isinstance(cost, (int, float)) and not isinstance(cost, bool)
            and 0 <= cost < float("inf"))


def spend_pass(ledger: dict, list_reading, root_reading, now: float) -> bool:
    """One reading pass of design 3.12 over `ledger`, in place. `list_reading` is
    the (session id, cost) pairs `sessions()` returned and `root_reading` the
    pair `get_session(sid)` returned; either is None when its read raised, and
    the other still counts. Returns True when the ledger changed. It never
    touches `held` or `limit_dollars`.

    The readings go into ONE map, the list first and the root second, so a
    session read twice in a pass keeps its later reading. Processing a stale
    reading after a fresh one would move `last` back, and the next pass would
    count the difference a second time."""
    before = json.dumps(ledger, sort_keys=True)
    pairs = list(list_reading) if list_reading is not None else []
    if root_reading is not None:
        pairs.append(root_reading)
    readings = {}
    for session_id, cost in pairs:
        if _spend_reading(session_id, cost):
            readings[session_id] = cost
    today = _spend_today(now)
    day = today.isoformat()
    sessions, by_day = ledger["sessions"], ledger["dollars_by_day"]
    for session_id, cost in readings.items():
        entry = sessions.get(session_id)
        last = entry["dollars"] if entry else 0.0
        increment = max(0.0, _spend_sum(cost, -last))
        # `last` follows every reading, down as well as up, so a cost that falls
        # (a revert) never hides the spend after it.
        sessions[session_id] = {"dollars": float(cost), "last_seen": day}
        if increment:
            ledger["total_dollars"] = _spend_sum(ledger["total_dollars"], increment)
            by_day[day] = _spend_sum(by_day.get(day, 0.0), increment)
    # A session this pass did not read keeps its entry, so it is not counted again
    # when it shows; only a long-unread one goes. ISO dates compare as strings in
    # date order.
    unread = (today - datetime.timedelta(days=SPEND_SESSION_UNREAD_DAYS)).isoformat()
    for session_id in [s for s, e in sessions.items() if e["last_seen"] <= unread]:
        del sessions[session_id]
    oldest = (today - datetime.timedelta(days=SPEND_DAY_KEEP_DAYS)).isoformat()
    for date in [d for d in by_day if d < oldest]:
        del by_day[date]
    return json.dumps(ledger, sort_keys=True) != before


def spend_windows(ledger: dict, now: float) -> dict:
    """{"daily", "weekly", "monthly", "total"} -> dollars spent in the window that
    holds `now`. A calendar window's spend is the sum of `dollars_by_day` over
    the dates it covers; `total`'s is `total_dollars`, which no clock lowers."""
    today = _spend_today(now)
    by_day = ledger["dollars_by_day"]
    sums = {}
    for window in SPEND_WINDOWS:
        if window == "total":
            sums[window] = float(ledger["total_dollars"])
            continue
        first, end = _spend_bounds(window, today)
        dates = ((first + datetime.timedelta(days=i)).isoformat()
                 for i in range((end - first).days))
        sums[window] = _spend_sum(*(by_day.get(date, 0.0) for date in dates))
    return sums


def reached_windows(ledger: dict, now: float) -> list:
    """The windows whose spend is at or above their limit, in SPEND_WINDOWS order;
    a window whose limit is None has none."""
    spent, limits = spend_windows(ledger, now), ledger["limit_dollars"]
    return [window for window in SPEND_WINDOWS
            if limits.get(window) is not None and spent[window] >= limits[window]]


def spend_period(window: str, ledger: dict, now: float) -> str:
    """The window holding `now`, as the HOLD line names it: 2026-12-17, 2026-W51
    (the ISO year, which differs from the calendar year around January 1), 2026-12,
    or `since <counting_since>`."""
    today = _spend_today(now)
    if window == "daily":
        return today.isoformat()
    if window == "weekly":
        iso = today.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    if window == "monthly":
        return today.isoformat()[:7]
    if window == "total":
        return f"since {utc_iso(ledger['counting_since'])}"
    raise ValueError(f"{window!r} is not a spend window")


def next_window_start(window: str, now: float):
    """Epoch seconds at which the next `window` starts, or None for `total`, which
    no clock lifts. Calendar windows, never rolling: a daily window lifts at the
    next UTC midnight, not 24 hours after anything."""
    if window == "total":
        return None
    _, end = _spend_bounds(window, _spend_today(now))
    return datetime.datetime.combine(end, datetime.time(), datetime.timezone.utc).timestamp()


def spend_hold_line(window: str, ledger: dict, now: float) -> str:
    """The journal line for a reached `window`."""
    spent = spend_windows(ledger, now)[window]
    return (f"OPENCODE-SPEND-HOLD {window}: ${spend_dollars(spent)} of "
            f"${spend_dollars(ledger['limit_dollars'][window])} "
            f"({spend_period(window, ledger, now)})")


def _spend_ordered(windows) -> list:
    """`windows` in SPEND_WINDOWS order, the one order every spend text lists
    windows in, whatever order the caller holds them in. An unknown window
    raises ValueError rather than vanishing from the text."""
    return sorted(windows, key=SPEND_WINDOWS.index)


def spend_limit_text(windows, ledger: dict, now: float) -> str:
    """FLEET-SPEND-LIMIT for the reached `windows`, each as `<window> $<spent> of
    $<limit>, lifts <when>`, joined by `; `."""
    spent, parts = spend_windows(ledger, now), []
    for window in _spend_ordered(windows):
        start = next_window_start(window, now)
        when = "when a person raises it" if start is None else f"at {utc_iso(start)}"
        parts.append(f"{window} ${spend_dollars(spent[window])} of "
                     f"${spend_dollars(ledger['limit_dollars'][window])}, lifts {when}")
    return SPEND_LIMIT_TEMPLATE.format("; ".join(parts))


def spend_resumed_line(windows) -> str:
    """The journal line for a lift at a window start, `windows` being
    `held.limits` before the lift: `OPENCODE-SPEND-RESUMED: daily, weekly period
    ended`."""
    return f"OPENCODE-SPEND-RESUMED: {', '.join(_spend_ordered(windows))} period ended"


def spend_limits_line(ledger: dict, now: float) -> str:
    """The OPENCODE-SPEND line every start logs. `now` keeps the signature of the
    other texts; the line reads no window."""
    limits = ledger["limit_dollars"]
    shown = " ".join(f"{window}=" + ("off" if limits.get(window) is None
                                     else spend_dollars(limits[window]))
                     for window in SPEND_WINDOWS)
    return (f"OPENCODE-SPEND limits {shown}; counted ${spend_dollars(ledger['total_dollars'])} "
            f"since {utc_iso(ledger['counting_since'])}")


# ---------------------------------------------------------------------------
# jobs
# ---------------------------------------------------------------------------


def cmd_jobs(a) -> None:
    """The job table: jobs() plus each job's unit file and log (relative to the
    agent home). `fleet` reads the --json form, so this table is the only place
    the job list, the unit and log names and the interpreter are written down.
    Under launchd a job has no unit shared by every agent: `unit` is null, and
    each agent's label is fleetlib.services.unit("job", agent, job)."""
    templated = svc().backend() == "systemd"
    table = {job: {**j, "unit": unit_name(job, "") if templated else None, "log": log_rel(job)}
             for job, j in jobs().items()}
    if a.json:
        print(json.dumps({"python": python(), "jobs": table}, indent=2))
        return
    for job, j in table.items():
        print(f"{job}\t{j['unit'] or '-'}\t{j['script']}")


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------


def cmd_status(a) -> None:
    S = svc()
    rows, down = {}, 0
    for job, j in jobs().items():
        unit = unit_name(job, a.agent)
        s = S.status(unit)
        configured = os.path.exists(os.path.join(root(), a.agent, j["config"]))
        argv = S.proc_argv(s["pid"]) if s["pid"] > 0 else None
        # A daemon writing to a replaced log runs and is not heard: DEAF, exit 1.
        drift = log_drift(s["pid"], a.agent, job) if s["pid"] > 0 else None
        rows[job] = {"unit": unit, "configured": configured, **s, "argv": argv,
                     "log": log_path(a.agent, job), "log_replaced": drift}
        down += configured and (s["active"] != "active" or isinstance(drift, str))
    if a.json:
        print(json.dumps({"agent": a.agent, "backend": S.backend(), "jobs": rows}, indent=2))
    else:
        for job, r in rows.items():
            state = (f"{r['active']}/{r['sub']} pid={r['pid']} restarts={r['restarts']}"
                     if r["configured"] else f"no {jobs()[job]['config']}: not installed")
            flag = "ok  " if r["active"] == "active" or not r["configured"] else "DOWN"
            if r["configured"] and flag == "ok  " and isinstance(r["log_replaced"], str):
                # refresh, not a plain restart: refresh salvages what the daemon
                # wrote to the replaced file first, and a plain restart loses it.
                flag = "DEAF"
                state += (f"; {r['log_replaced']}; run refresh, which salvages what it wrote there and "
                          f"restarts it ({python()} {os.path.join(HERE, 'agent-daemons.py')} refresh)")
            print(f"{flag}  {job}\t{r['unit']}\t{state}")
    sys.exit(1 if down else 0)


# ---------------------------------------------------------------------------
# refresh
# ---------------------------------------------------------------------------


# The log a unit names is opened ONCE, when the process starts: systemd's
# StandardOutput=append:<log>, launchd's StandardOutPath plus the `exec` shim's
# reopen. A tool that rewrites the log in place (`sed -i`, any write-a-copy-
# and-rename) gives the path a new inode while the daemon keeps appending to the
# old one, now unlinked: the follower reads a file that never grows, and the
# agent is deaf with every unit active and every pid unchanged. Moving the log
# away does the same with the old inode still named. Only a restart reopens the
# path, so `refresh` restarts such a process and `status` reports it.
#
# The path compared is the job table's (log_path), not one read from the unit:
# systemd does not report an append: target (`systemctl show` prints
# `StandardOutput=append` and nothing else - measured on systemd 259), and the
# table is what the follower reads and what the units are rendered from
# (agent-daemons.test.py control Q). A unit edited by hand to write elsewhere
# is restarted on every refresh, each restart announced by a DAEMON-REFRESH line
# in the log the follower reads: loud, which that misconfiguration should be.
# A descriptor that is not a regular file (a pipe, a socket, a terminal: a
# daemon run by hand, or a unit writing to the journal) is not this check's to
# judge, so it can never start a restart loop.
LSOF = "/usr/sbin/lsof"   # macOS ships it there; launchd's PATH would find it too


def parse_lsof(text: str) -> dict:
    """{fd: (name, ino, dev, deleted)} for the regular files in `lsof -F ftikn`
    output (one field per line, a letter then the value; `f` starts a file).
    lsof gives no comparable device number, so dev is None; `deleted` is True
    when the link count (`k`, with +L) is 0, None when lsof printed none."""
    out, cur = {}, None
    for line in text.splitlines():
        key, val = line[:1], line[1:]
        if key == "f":
            cur = {}
            if val.isdigit():
                out[int(val)] = cur
        elif cur is not None and key in "tikn":
            cur[key] = val
    files = {}
    for fd, c in out.items():
        if c.get("t") != "REG" or not c.get("i", "").isdigit():
            continue
        name = c.get("n", "")
        k = c.get("k")
        deleted = (k == "0") if k is not None and k.isdigit() else None
        files[fd] = (name.removesuffix(" (deleted)"), int(c["i"]), None,
                     True if name.endswith(" (deleted)") else deleted)
    return files


def stdio_files(pid: int) -> dict:
    """{fd: (name, ino, dev, deleted)} for each of process `pid`'s stdout and
    stderr that is a regular file; an fd that cannot be read is left out, so {}
    is "nothing to judge", never "fine". A procfs (Linux, or the test seam on
    any OS): readlink and stat of <proc>/<pid>/fd/<n>; stat follows the fd to the
    open file even when no name is left (`st_nlink` 0, the link text ending in
    ` (deleted)`). macOS has no procfs: lsof, which ships with the system and
    reads the descriptors of the caller's own processes. fleetlib.services
    owns the choice of procfs, so it is asked for it."""
    proc = svc()._procfs()
    if proc:
        files = {}
        for fd in (1, 2):
            p = os.path.join(proc, str(pid), "fd", str(fd))
            try:
                name, st = os.readlink(p), os.stat(p)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                files[fd] = (name.removesuffix(" (deleted)"), st.st_ino, st.st_dev,
                             name.endswith(" (deleted)") or st.st_nlink == 0)
        return files
    if sys.platform != "darwin":
        return {}
    try:
        r = subprocess.run([LSOF, "-n", "-P", "+L", "-a", "-p", str(pid), "-d", "1,2", "-F", "ftikn"],
                           capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return parse_lsof(r.stdout)


def drifted(files: dict, log: str) -> list:
    """[(fd, entry)] of `files` (stdio_files) whose file is not the one at `log`
    (inode, and device where known), in fd order."""
    try:
        st = os.stat(log)
        here = (st.st_ino, st.st_dev)
    except OSError:
        here = None
    return [(fd, e) for fd, e in sorted(files.items())
            if not (here and e[1] == here[0] and e[2] in (None, here[1]))]


def replaced_log(files: dict, log: str):
    """Why the output in `files` (stdio_files) does not reach `log`, or None."""
    for _fd, (name, _ino, _dev, deleted) in drifted(files, log):
        if deleted or (deleted is None and name == log):
            return "the daemon's fd points at a deleted inode"
        return f"the daemon's fd points at {name}, not the file at that path"
    return None


def log_drift(pid: int, agent: str, job: str):
    """`writes to a replaced log (<log>: <why>)` for a running job; False when
    its output reaches the log; None when there is nothing to judge (no
    readable stdout or stderr that is a regular file). `status --json` carries
    the three as its `log_replaced`, and None is never read as False."""
    files = stdio_files(pid)
    if not files:
        return None
    log = log_path(agent, job)
    why = replaced_log(files, log)
    return f"writes to a replaced log ({log}: {why})" if why else False


# SALVAGE. Between the replacement and the restart the daemon writes into the
# replaced file, which no follower reads: exactly the lines the agent never
# heard. Before refresh restarts such a daemon it reads that file through the
# daemon's own descriptor (<proc>/<pid>/fd/<n>, which opens a file with no name
# left) and appends to the file at the log path, before its DAEMON-REFRESH line,
# the lines nobody has, under one header:
#   DAEMON-SALVAGE <n> line(s) the daemon wrote to the replaced log <log> before this restart
# They land after the follower's cursor, so its next pass delivers them like any
# line (more than --replay-max arrive condensed, as any backlog does). The
# DAEMON-REFRESH line ends `; salvage: <n> line(s)` or `; salvage: none, <why>`.
#
# THE BOUNDARY: how many leading lines of the replaced file (OLD) somebody
# already has. The replacing tool usually copied them into the new file (NEW),
# often edited (sed -i renames ids, changes lengths, deletes lines), and the
# follower delivered some of them from OLD before it lost it. refresh's own
# lines (DAEMON-SALVAGE, DAEMON-REFRESH) are left out of both files first, so a
# salvage repeated after a failed restart adds only what is new since.
#   1. NEW's last line occurs exactly once in OLD: everything up to it. Exact and
#      unique, it holds whatever the tool deleted or inserted above it.
#   2. Else NEW is OLD's first len(NEW) lines, each the same or a rewrite of it
#      (rewritten(): its unchanged start and end hold half the characters, or
#      the words unchanged in place do): that prefix. This is the case of a
#      rewritten last line.
#   3. NEW is empty (every line deleted, or the log moved away): the files hold
#      no evidence, so only the follower's position counts.
# The follower's position in OLD counts in every case (its cursor names OLD's
# inode, or records it as the file it left at the replacement): the boundary is
# the later of the two, which also covers lines it delivered from OLD after the
# tool read it. OLD at <log>.1 with the cursor still naming it is the
# follower's to drain whole (a rotation's path), so none of it is salvaged.
# NEW with lines and neither 1 nor 2, or NEW empty and no cursor naming OLD:
# nothing is salvaged, `salvage: none, boundary not found`.
# One refresh at a time (cmd_refresh's lock): two runs reading NEW before either
# appends would each salvage the same lines.
# Where it errs:
#   - rule 1 over- or under-includes when the tool rewrote NEW's last line into
#     exactly one other line of OLD (it anchors there);
#   - rule 2 on lines that look alike: a deleted or inserted line can pass as a
#     rewrite of its neighbour, so the salvage is off by that many lines - a
#     duplicate, which the follower's position corrects when it is later, or a
#     lost line;
#   - rule 3 includes lines written before the replacement that no follower had
#     delivered: heard once, for the first time, though the tool removed them;
#   - a second replacement after the follower's last pass leaves its `replaced`
#     record untrusted (the cursor's file is no longer at the path), so an empty
#     NEW then reads `boundary not found`;
#   - the lines the daemon writes between this read and its stop (and what it
#     prints on SIGTERM) are not salvaged.
# stdout and stderr are one file under every unit the fleet renders (systemd
# shares the descriptor, launchd's exec shim dups one fd to both), so the first
# descriptor that drifted is the file read.
# macOS has no /proc, and no unprivileged way to read a file another process
# holds once its last name is gone: lsof names the fd, nothing reads it. A
# moved log is read by the name lsof reports (its inode checked); a deleted one
# is not salvaged, and the DAEMON-REFRESH line says so.
SALVAGE_OWN = (b"DAEMON-SALVAGE ", b"DAEMON-REFRESH ")


def log_lines(data: bytes) -> list:
    """`data`'s lines without their newline, refresh's own lines left out; a last
    line with no newline counts (the restart ends it unfinished)."""
    lines = data.split(b"\n")
    if lines and not lines[-1]:
        lines.pop()
    return [ln for ln in lines if not ln.startswith(SALVAGE_OWN)]


def _common(a: bytes, b: bytes, tail: bool) -> int:
    """The length of the longest common prefix (or, with `tail`, suffix) of a and
    b, by bisection over slice comparisons: O(n log n) in C, not a Python loop."""
    lo, hi = 0, min(len(a), len(b))
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if (a[len(a) - mid:] == b[len(b) - mid:]) if tail else (a[:mid] == b[:mid]):
            lo = mid
        else:
            hi = mid - 1
    return lo


def rewritten(a: bytes, b: bytes) -> bool:
    """`b` is `a`, or `a` with part of it rewritten: the unchanged start and end
    hold half the characters (one edited stretch between them, as one sed s///
    makes), or the words unchanged in place do (several edits). Half means
    4 * kept >= len(a) + len(b), difflib's ratio 0.5. Near-linear in the line
    (bisection over slices), so a log rewritten end to end costs well under a
    second, not minutes."""
    if a == b:
        return True
    head = _common(a, b, False)
    if 4 * (head + min(_common(a, b, True), min(len(a), len(b)) - head)) >= len(a) + len(b):
        return True
    wa, wb = a.split(), b.split()
    return len(wa) == len(wb) > 0 and 4 * sum(len(x) for x, y in zip(wa, wb) if x == y) >= len(a) + len(b)


def salvage_lines(old: bytes, new: bytes, delivered=None):
    """(the lines of `old` nobody has, None) or (None, why): THE BOUNDARY above.
    `delivered` is the follower's byte offset in `old`, or None."""
    o, n = log_lines(old), log_lines(new)
    k = None
    if n and o.count(n[-1]) == 1:
        k = o.index(n[-1]) + 1
    elif n and len(n) <= len(o) and all(rewritten(x, y) for x, y in zip(n, o)):
        k = len(n)
    seen = (len(log_lines(old[:delivered]))
            if isinstance(delivered, int) and 0 <= delivered <= len(old) else None)
    if k is None:
        if n or seen is None:
            return None, "boundary not found"
        k = 0
    return o[max(k, seen or 0):], None


def _ino(path: str):
    try:
        return os.stat(path).st_ino
    except OSError:
        return None


def delivered_offset(log: str, ino: int, size: int):
    """How far the follower has delivered, or will deliver by itself, the file with
    inode `ino` and `size` bytes; None when its cursor does not say.
    - The cursor names that inode: its offset - or `size` when the file is
      <log>.1, which the follower drains whole on its next pass (poll_log), so
      nothing of it is the salvage's;
    - its `replaced` record names it (the follower left that file at a
      replacement): that offset, trusted only while the file the cursor names is
      still the one at the path, so a record from an older replacement never
      meets a reused inode number."""
    try:
        with open(log + ".cursor") as f:
            cur = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(cur, dict):
        return None
    if cur.get("ino") == ino and isinstance(cur.get("offset"), int):
        return size if _ino(log + ".1") == ino else cur["offset"]
    rep = cur.get("replaced")
    if (isinstance(rep, dict) and rep.get("ino") == ino and isinstance(rep.get("offset"), int)
            and cur.get("ino") is not None and _ino(log) == cur["ino"]):
        return rep["offset"]
    return None


def read_replaced(pid: int, fd: int, entry: tuple, proc):
    """(bytes, None) of the file process `pid` holds as `fd` (`entry` is
    stdio_files' (name, ino, dev, deleted)), or (None, why). Through
    <proc>/<pid>/fd/<fd> when there is a procfs; else (macOS) by the name lsof
    reported, which exists only while the file has one."""
    name, ino, _dev, deleted = entry
    if proc:
        path = os.path.join(proc, str(pid), "fd", str(fd))
    elif not deleted and name:
        path = name
    else:
        return None, "the replaced file is deleted, and without /proc (macOS) nothing can read it"
    try:
        with open(path, "rb") as f:
            if os.fstat(f.fileno()).st_ino != ino:
                return None, f"{path} is no longer the file the daemon writes"
            return f.read(), None
    except OSError as e:
        return None, f"the replaced file cannot be read ({e.strerror})"


def salvage(pid: int, log: str) -> tuple:
    """(what to append before the DAEMON-REFRESH line, the note that line ends
    with) for process `pid`, whose output goes to a replaced log: SALVAGE above."""
    drift = drifted(stdio_files(pid), log)
    if not drift:
        return b"", "salvage: none, the replaced file was not found again"
    fd, entry = drift[0]
    old, why = read_replaced(pid, fd, entry, svc()._procfs())
    if old is None:
        return b"", f"salvage: none, {why}"
    try:
        with open(log, "rb") as f:
            new = f.read()
    except FileNotFoundError:
        new = b""
    except OSError as e:
        return b"", f"salvage: none, {log} cannot be read ({e.strerror})"
    lines, why = salvage_lines(old, new, delivered_offset(log, entry[1], len(old)))
    if lines is None:
        return b"", f"salvage: none, {why}"
    head = (f"DAEMON-SALVAGE {len(lines)} line(s) the daemon wrote to the replaced log {log} "
            f"before this restart\n").encode()
    return (head + b"".join(ln + b"\n" for ln in lines) if lines else b""), f"salvage: {len(lines)} line(s)"


def process_inputs(pid: int, agent: str, job: str, unit: str) -> tuple:
    """(script, config, source) of the RUNNING process: the script is the first
    argument after the interpreter that is not an option (its argv), the config
    is the job's config variable in its environment, else the agent's
    config/<file>. Read from the process, so the answer is right whether it runs
    the product copy, the fleet copy or a canary tree. Where the environment
    cannot be read (macOS: always), the config comes from what the service
    manager started the job with (its definition), and `source` says so."""
    j = jobs()[job]
    S = svc()
    argv = S.proc_argv(pid) or []
    script = next((x for x in argv[1:] if not x.startswith("-")), None)
    env, source, defn = S.proc_env(pid), "process", None
    if env is None:
        defn = S.definition(unit)
        env, source = (defn["env"], "job definition") if defn else ({}, "default")
        if script is None and defn:
            # argv unreadable too: the definition's command, past the exec shim's `--`.
            tail = defn["argv"][defn["argv"].index("--") + 1:] if "--" in defn["argv"] else defn["argv"]
            script = next((x for x in tail[1:] if not x.startswith("-")), None)
    config = env.get(j["config_env"])
    if not config:
        config, source = os.path.join(root(), agent, j["config"]), "default"
    cwd = S.proc_cwd(pid) or (defn or {}).get("workdir")

    def absolute(p):
        return p if p is None or os.path.isabs(p) or cwd is None else os.path.join(cwd, p)
    return absolute(script), absolute(config), source


def _shown(path: str, home: str) -> str:
    """A path under the agent home is shown relative to it, as the reasons always were."""
    return os.path.relpath(path, home) if path.startswith(home + os.sep) else path


def stale_reason(agent: str, job: str, inputs: tuple, started: float, now: float,
                 max_age: float):
    home = os.path.join(root(), agent)
    script, config, _ = inputs
    for path in (script, config, os.path.join(home, "config", f"{job}.env")):
        if not path:
            continue
        try:
            if os.path.getmtime(path) > started:
                return f"{_shown(path, home)} changed after the process started"
        except OSError:
            continue
    if now - started > max_age:
        return f"daily restart (process up {(now - started) / 3600:.0f} h)"
    return None


def cmd_refresh(a) -> None:
    # The host settings first, or exit 3 with one line naming the path read. Without
    # them the label prefix falls back to its default, no job is found, and the run
    # would end 0 having refreshed nothing, which is all a timer's log could show.
    fleetlib().paths.host()
    S = svc()
    now = time.time()
    dry = "DRY-RUN " if a.dry_run else ""
    if not dry:
        # One refresh at a time on the host: the timer's and one run by hand would
        # otherwise each salvage the same lines (SALVAGE). The second one does
        # nothing and exits 0, as a duplicate follower does. A dry run writes
        # nothing, this file included. A lock that cannot be made is no reason to
        # leave every deaf daemon deaf: the run goes on without it, and says so.
        lock = refresh_lock()
        held = None
        try:
            os.makedirs(os.path.dirname(lock), exist_ok=True)
            held = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
        except OSError:
            try:
                held = os.open(lock, os.O_RDONLY)       # flock needs no write access
            except OSError as e:
                print(f"refresh runs without its lock: {lock}: {e.strerror}", file=sys.stderr, flush=True)
        if held is not None:
            try:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print(f"another refresh holds {lock}; this one does nothing", flush=True)
                return
            except OSError as e:
                # Not held by anyone: flock itself failed (a filesystem without locks).
                print(f"refresh runs without its lock: flock on {lock}: {e.strerror}", file=sys.stderr, flush=True)
    for job, agent, unit in S.instances(jobs()):
        s = S.status(unit)
        pid = s["pid"]
        if s["active"] != "active" or pid <= 0:
            # A unit that is down is the follower's alert, never started from here.
            if dry:
                print(f"{dry}skip {unit}: not active ({s['active']})", flush=True)
            continue
        started = S.proc_start(pid)
        if started is None:
            if dry:
                print(f"{dry}skip {unit}: no start time for pid {pid}", flush=True)
            continue
        inputs = process_inputs(pid, agent, job, unit)
        drift = log_drift(pid, agent, job)
        reason = drift or stale_reason(agent, job, inputs, started, now, a.max_age_hours * 3600)
        if not reason:
            if dry:
                home = os.path.join(root(), agent)
                script, config, source = inputs
                print(f"{dry}keep {unit}: up {(now - started) / 3600:.1f} h, script "
                      f"{_shown(script or '?', home)}, config {_shown(config, home)}"
                      + ("" if source == "process" else f" (config from {source})"), flush=True)
            continue
        # A daemon writing to a replaced log: the lines it wrote there go first (SALVAGE).
        text = b""
        if isinstance(drift, str):
            text, salvaged = salvage(pid, log_path(agent, job))
            reason = f"{reason}; {salvaged}"
        if dry:
            # Nothing is written to the log: a session would read it as a restart.
            print(f"{dry}restart {unit}: {reason}", flush=True)
            continue
        note = f"DAEMON-REFRESH restarting {unit}: {reason}"
        print(note, flush=True)
        # Into the file AT the log path, which is the one the follower reads; for a
        # replaced log that is the new file, so the salvage and the reason reach the
        # session, after its cursor and in order.
        try:
            data = text + (note + "\n").encode()
            fd = os.open(log_path(agent, job), os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                # On a line of its own: a file that ends mid-line (a tool that
                # dropped the last newline, a daemon cut off mid-write) would
                # otherwise glue the block to it, and `^DAEMON-` would match nothing.
                end = os.fstat(fd).st_size
                if end and os.pread(fd, 1, end - 1) != b"\n":
                    data = b"\n" + data
                while data:
                    data = data[os.write(fd, data):]
            finally:
                os.close(fd)
        except OSError as e:
            print(f"could not note the restart in the log: {e}", file=sys.stderr)
        try:
            S.restart(unit)
        except fleetlib().FleetError as e:
            print(f"restart of {unit} failed: {e}", file=sys.stderr)


# ---------------------------------------------------------------------------
# render-units
# ---------------------------------------------------------------------------


def unit_plan(units: str) -> list:
    """[(template under systemd/, unit file name, job or None, agent or None)] for --units."""
    S = svc()
    if S.backend() == "systemd":
        plan = [(src, name, None, None) for src, name in REFRESH_UNITS]
        if units == "all":
            plan += [(j["template"], unit_name(job, ""), job, None) for job, j in jobs().items()]
        return plan
    plan = [(REFRESH_PLIST, S.unit_file(S.unit("refresh")), None, None)]
    if units == "all":
        js = jobs()
        plan += [(js[job]["template"], S.unit_file(name), job, agent)
                 for job, agent, name in S.instances(js)]
    return plan


@functools.cache
def project_dir() -> str:
    """The install checkout's directory name under each agent home: the one
    directory holding .claude/fleet.json, required identical across every agent
    home under the agents root (the fleet tree itself is not an agent home)."""
    found = {}
    for m in glob.glob(os.path.join(glob.escape(root()), "*", "*", ".claude", "fleet.json")):
        checkout = os.path.dirname(os.path.dirname(m))
        home = os.path.dirname(checkout)
        if os.path.realpath(home) != FLEET:
            found.setdefault(home, []).append(os.path.basename(checkout))
    several = sorted(f"{h} ({', '.join(sorted(n))})" for h, n in found.items() if len(n) > 1)
    if several:
        raise Fault(f"more than one install checkout in an agent home: {'; '.join(several)}")
    names = sorted({n[0] for n in found.values()})
    if len(names) != 1:
        raise Fault(f"the agent homes under {root()} must hold their install checkout "
                    f"(<home>/<dir>/.claude/fleet.json) under ONE directory name; found "
                    + (", ".join(f"{h}: {n[0]}" for h, n in sorted(found.items())) or "none"))
    return names[0]


def refresh_log() -> str:
    """The launchd refresh job's log, beside the fleet's upgrades.log."""
    return os.path.join(os.path.expanduser("~"), ".local", "state", "agent-fleet", "daemons-refresh.log")


def refresh_lock() -> str:
    """The lock one refresh run holds, beside refresh_log()."""
    return os.path.join(os.path.dirname(refresh_log()), "daemons-refresh.lock")


def substitutions(job, agent=None, host_config=None) -> dict:
    S = svc()
    # Every unit and plist names a host settings file as FLEET_HOST_CONFIG: launchd
    # starts a job with the user's real HOME, and on both backends a daemon then
    # reads the file the install wrote, wherever it is. That file is `host_config`
    # (render-units --host-config) when given, else the one this render reads.
    # `fleet install` READS a candidate in a temporary directory, which is gone
    # when it returns, and names the file it writes; a unit naming the candidate
    # starts every daemon against a missing file (refresh exits 3).
    subs = {"FLEET": FLEET, "PYTHON": python(),
            "HOST_CONFIG": os.path.abspath(os.path.expanduser(host_config or fleetlib().paths.host_config_path()))}
    if S.backend() == "launchd":
        # launchd's own PATH lacks Homebrew, where the interpreter and tmux live.
        subs["PATH"] = f"{os.path.dirname(python())}:/usr/bin:/bin:/usr/sbin:/sbin"
        subs["LABEL"] = S.unit("refresh") if job is None else S.unit("job", agent, job)
        if job is None:
            subs["REFRESH_LOG"] = refresh_log()
    if job is None:
        return subs
    j = jobs()[job]
    subs.update(AGENTS_ROOT=root(), PROJECT_DIR=project_dir(), JOB=job,
                SCRIPT=j["script"], CONFIG=j["config"], CONFIG_ENV=j["config_env"])
    if agent:
        subs["AGENT"] = agent
    if j["transport"]:
        subs["DESC"] = f"{j['transport'].capitalize()} watcher ({os.path.basename(j['script'])})"
        subs["ENV_PREFIX"] = j["config_env"].removesuffix("_CONFIG")
    return subs


def fleet_tag() -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        r = subprocess.run(["git", "-C", FLEET, "describe", "--tags", "--always"],
                           capture_output=True, text=True, timeout=20, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else "unknown"


def render(src: str, subs: dict, tag: str) -> bytes:
    with open(os.path.join(HERE, src)) as f:
        text = f.read()
    return svc().render(src, text, subs, tag)


def replace_file(path: str, data: bytes, mode: int = 0o644) -> None:
    """Put `data` at `path`, with `mode`, by renaming a temp file in the same
    directory over it: a reader sees the old file or the new one, never half of
    one. A symlink at `path` is REPLACED, never written through: an open(path, 'w')
    follows the link and overwrites the file it points at, which for a unit linked
    from another repository is that repository's file."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path),
                               prefix=f".{os.path.basename(path)}.")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def cmd_render(a) -> None:
    plan = unit_plan(a.units)
    if a.list:
        for _, name, _, _ in plan:
            print(name)
        return
    if not a.out:
        refuse("render-units: give --out <dir> or --list")
    out = os.path.abspath(os.path.expanduser(a.out))
    tag = fleet_tag()
    # Every file is rendered before the first is written: a fault in one leaves
    # the directory as it was.
    rendered = [(src, os.path.join(out, name), render(src, substitutions(job, agent, a.host_config), tag))
                for src, name, job, agent in plan]
    os.makedirs(out, exist_ok=True)
    changed = 0
    for src, dest, data in rendered:
        link = os.readlink(dest) if os.path.islink(dest) else None
        if link is None:
            try:
                with open(dest, "rb") as f:
                    if f.read() == data:
                        continue
            except FileNotFoundError:
                pass
        replace_file(dest, data)
        changed += 1
        print(f"rendered {dest} from systemd/{src}"
              + (f", replacing a link to {link}" if link else ""), flush=True)
    if not changed:
        print("nothing changed")


# ---------------------------------------------------------------------------
# install / uninstall
# ---------------------------------------------------------------------------


def cmd_install(agents) -> None:
    for agent in agents:
        if not os.path.isdir(os.path.join(root(), agent)):
            refuse(f"REFUSED: {os.path.join(root(), agent)} is not an agent home")
    S = svc()
    unit_dir = str(S.unit_dir())
    launchd = S.backend() == "launchd"
    need = unit_plan("refresh" if launchd else "all")
    missing = [name for _, name, _, _ in need if not os.path.exists(os.path.join(unit_dir, name))]
    if missing:
        refuse(f"REFUSED: {', '.join(missing)} not in {unit_dir}: render the units first "
               f"(fleet install --agents-root {root()} --units all, with --part agents where an administrator "
               "owns the fleet checkout)")
    if launchd:
        os.makedirs(os.path.dirname(refresh_log()), exist_ok=True)
        S.enable(S.unit("refresh"), now=True)
    else:
        S.reload()
        S.enable(TIMER, now=True)
    tag = fleet_tag() if launchd else None
    for agent in agents:
        os.makedirs(os.path.join(root(), agent, LOG_DIR), mode=0o700, exist_ok=True)
        for job, j in jobs().items():
            unit = unit_name(job, agent)
            if not os.path.exists(os.path.join(root(), agent, j["config"])):
                print(f"SKIPPED {unit}: {agent} has no {j['config']}")
                continue
            # A cursor BEFORE the first start, so the first follower delivers the
            # unit's output from its first line rather than from wherever the log
            # had got to by the time a session armed it.
            Follower(log_path(agent, job), unit).load()
            if launchd:
                replace_file(os.path.join(unit_dir, S.unit_file(unit)),
                             render(j["template"], substitutions(job, agent), tag))
            S.enable(unit, now=True)
            print(f"enabled {unit}")


def cmd_uninstall(agents) -> None:
    S = svc()
    FleetError = fleetlib().FleetError
    launchd = S.backend() == "launchd"
    every = not agents
    if every:
        units = [name for _, _, name in S.instances(jobs())]
    else:
        units = [unit_name(j, a) for a in agents for j in jobs()]
    if every:
        units.append(S.unit("refresh") if launchd else TIMER)
    for unit in units:
        try:
            S.disable(unit, now=True)
        except FleetError as e:
            print(f"could not disable {unit}: {e}", file=sys.stderr)
        if launchd:
            try:
                os.remove(os.path.join(str(S.unit_dir()), S.unit_file(unit)))
            except FileNotFoundError:
                pass
        print(f"disabled {unit}")
    if every and not launchd:
        unit_dir = str(S.unit_dir())
        for _, name, _, _ in unit_plan("all"):
            try:
                os.remove(os.path.join(unit_dir, name))
            except FileNotFoundError:
                pass
        try:
            S.reload()
        except FleetError as e:
            print(f"daemon-reload failed: {e}", file=sys.stderr)


# ---------------------------------------------------------------------------
# opencode: the session supervisor and bridge (design 3.3), opencode-facts (3.9)
# ---------------------------------------------------------------------------
#
# An agent on the opencode harness runs `agent-daemons.py opencode <agent>` as its
# session unit's ExecStart. The supervisor renders the agent's opencode home
# (fleetlib.opencode_home), starts the agent's private opencode server, and then
# runs the BRIDGE: it posts the boot message, every line of the --follow jobs'
# logs, and the compaction, provider and spend notices into the agent's one
# session, and keeps bridge.json, which is also the agent's spend ledger (3.12).
#
# EXIT CODES carry the unit's restart policy (RestartPreventExitStatus=2):
#   2  a configuration error a person must fix (the unit stops): every one is
#      checked BEFORE the server starts, so none leaves a server running - except
#      the model checks of steps 6a and 7, which need the server's answers and
#      stop it before they exit;
#   3  a host fault that can clear by itself (models.json, providers.json, the
#      login PATH, the pinned binary): the unit tries again every 5 s;
#   1  the server died, or did not answer: the unit restarts;
#   0  stopped by SIGTERM or SIGINT, the server stopped first.
#
# THE TWO HOLDS are two fields: the provider hold, bridge_state["hold"], and the
# spend hold, bridge_state["spend"]["held"]. Clearing one never clears the other,
# and every post takes its `resume` from design 3.3's table, in post_resume():
# one field for both would release the lines the other hold still forbids.
#
# EVERY POST IS DONE, OR POSTED AGAIN WITH THE SAME ID. A post that meets
# Unreachable or a 5xx is not done: a follower line raises DeliveryPending so the
# cursor does not move, and a notice leaves its state as it was, so the next pass
# builds the same id from that state again. A 4xx is logged as dropped and counts
# as done: it would not get better on a retry, and retrying would stop every
# later line. The ids are built from state (the cursor's key, a record id, the
# hold's start, the retry's due time), never from the moment of the attempt, so a
# repeat is idempotent at the server (E6).
#
# TEST SEAMS, hidden from --help and set by agent-daemons.test.py only: --binary
# (a stub server in place of the pinned opencode), --clock (a file holding the
# epoch now() reports), --loop-secs, --pass-secs, --model-secs, --session-check-secs.

OPENCODE_SWITCHES = ("OPENCODE_DISABLE_CLAUDE_CODE_SKILLS", "OPENCODE_DISABLE_MODELS_FETCH",
                     "OPENCODE_DISABLE_FREE_MODELS", "OPENCODE_DISABLE_PROJECT_CONFIG",
                     "OPENCODE_DISABLE_AUTOUPDATE")
# A --follow job goes into message ids, so it is held to this as well as to jobs().
FOLLOW_JOB = re.compile(r"[a-z0-9][a-z0-9-]*")
STAMP_FORMAT = "%Y%m%dT%H%M%S"
INFO_SECS = 60.0              # step 6: GET /api/info answers 200 within this (spike 2b)
MODEL_SECS = 30.0             # step 6a: the model readings settle within this (R2)
MODEL_POLL_SECS = 0.5
SESSION_CHECK_SECS = 30.0     # step 8: `fleet session-check`
LOOP_SECS = 0.5               # the bridge loop's cadence
PASS_SECS = 5.0               # the compaction watch, the holds and the spend pass
SKILLS_SECS = 300.0           # the skills tree is rendered again this often
RETRY_SECS = 900              # FLEET-PROVIDER-RETRY's interval
STOP_SECS = 20.0              # SIGTERM to the server, then SIGKILL after this
BACKOFF_MAX_SECS = 30.0
CLIENT_SECS = 10.0            # one request to the agent's own server
SEEN_KEEP = 50                # compaction ids bridge.json keeps
MESSAGES = 50                 # the messages one pass reads
FIRST_RUN_MESSAGES = 200      # the messages the first pass marks seen
HOLD_TYPES = ("provider.auth", "provider.quota")    # M11, R5
SUBAGENTS = True              # every install charter is offered as a subagent (decision 4)

BOOT = ("You are {name}, started by your service on the opencode harness. Your charter is your "
        "system prompt and is already loaded; its source file is {charter}, and there is no other "
        "charter file. If you had an earlier conversation, it was resumed. A tool call the restart "
        "cut off shows as an error saying it was cancelled or interrupted: run it again if it is "
        "still needed. Before anything else, load the agent skill. Every path a skill gives you is "
        "absolute: use it exactly as written, never a $HOME-relative form of it, because your "
        "shell's HOME is not your agent home. Your scheduler and chat watcher lines ({jobs}) reach "
        "you as messages by themselves: there is no follower to arm and no Monitor tool here. Never "
        "start opencode yourself: fleet scripts reach your own server. Then carry on with the duties "
        "your charter names.")
COMPACTED = ("FLEET-COMPACTED ({reason}): your context was compacted. Your charter is your system "
             "prompt and is still loaded (its source file is {charter}). Load the agent skill again. "
             "Then look under <recent-context> in the checkpoint: a line there that asked you to act "
             "was folded into the summary, and it is still yours to handle now.")
COMPACTION_FAILED = ("FLEET-COMPACTION-FAILED ({reason}): {message}. Your context was not compacted "
                     "and the session continues as before; if this repeats, tell the person you "
                     "answer to.")
# Broken before "meanwhile" on purpose: SPEND_RESUMED_TEXT ends in the same
# words, and agent-daemons-spend.test.py's control WORD mutates that constant
# by its last source line (those words, a closing quote and a parenthesis),
# which must occur once in this file or the control cannot be built and that
# file ends NO VERDICT. Never quote that line here either.
PROVIDER_RETRY = ("FLEET-PROVIDER-RETRY: the provider refused your last turn ({type}: {message}); lines "
                  "received meanwhile follow.")


def opencode_lib():
    """(fleetlib.opencode, fleetlib.opencode_home), imported on first use: no other
    mode needs them. Through importlib, never an `import fleetlib.<module>`
    statement: one in this function binds `fleetlib` as a LOCAL name for its
    whole body, and the fleetlib() call before it then raises UnboundLocalError
    on every opencode start (agent-daemons.test.py's control OCL)."""
    fleetlib()
    return importlib.import_module("fleetlib.opencode"), importlib.import_module("fleetlib.opencode_home")


def clock_now(clock_file) -> float:
    """Epoch seconds: the one now() of the supervisor and of opencode-facts. Every
    reader formats it in UTC (utc_iso, the spend functions). `clock_file` is the
    test seam: while that file holds a number, it is the time."""
    if clock_file:
        try:
            with open(clock_file) as f:
                return float(f.read())
        except (OSError, ValueError):
            pass
    return time.time()


def model_variant(ref):
    """A Model.Ref's variant, or None for none. Absent, null and "default" all
    mean no variant: "default" is how opencode reads back a session made with no
    variant (R8). The one test of it: steps 6a and 7 and every reading printed
    (model_text) go through here."""
    v = ref.get("variant") if isinstance(ref, dict) else None
    return None if v in (None, "default") else v


def model_text(ref, variant=True) -> str:
    """A Model.Ref as `<provider>/<id>`, with `#<variant>` for a real variant
    only (`variant` False for the default model, which carries none); `none`
    for no reading."""
    if not isinstance(ref, dict) or not ref.get("providerID") or not ref.get("id"):
        return "none"
    v = model_variant(ref) if variant else None
    return f"{ref['providerID']}/{ref['id']}" + (f"#{v}" if v else "")


def model_matches(ref, pin, variant=True) -> bool:
    """Step 6a's comparison: the pinned provider and id, and the pinned variant
    (`variant` False for the default model, which carries none). The variant is
    always compared: with none pinned, a reading of none in any of its forms
    matches and a real variant does not; with one pinned, only that one does."""
    return (isinstance(ref, dict) and ref.get("providerID") == pin["providerID"]
            and ref.get("id") == pin["id"]
            and (not variant or model_variant(ref) == model_variant(pin)))


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _date_key(v) -> bool:
    try:
        return isinstance(v, str) and datetime.date.fromisoformat(v).isoformat() == v
    except ValueError:
        return False


def bridge_problem(state):
    """Why `state`, bridge.json parsed, is no bridge state the supervisor can run
    from, or None. Such a file stops the start with exit 2 and is never replaced:
    it holds the spend ledger, which an empty one would zero (3.12). `hold` and
    `last_retry` may be absent (read as null); `seen_compactions` and `spend` may
    be absent (a first run, a new ledger)."""
    if not isinstance(state, dict):
        return "not a JSON object"
    h = state.get("hold")
    if h is not None and not (isinstance(h, dict) and isinstance(h.get("type"), str)
                              and isinstance(h.get("message"), str) and _number(h.get("since"))):
        return "hold is neither null nor {type, message, since}"
    if state.get("last_retry") is not None and not _number(state["last_retry"]):
        return "last_retry is neither null nor a number"
    seen = state.get("seen_compactions", [])
    if not (isinstance(seen, list) and all(isinstance(x, str) for x in seen)):
        return "seen_compactions is not a list of ids"
    if "spend" not in state:
        return None
    sp = state["spend"]
    if not isinstance(sp, dict):
        return "spend is not an object"
    for k in ("counting_since", "total_dollars"):
        if not _number(sp.get(k)):
            return f"spend.{k} is not a number"
    lim = sp.get("limit_dollars")
    if not (isinstance(lim, dict) and all(w in SPEND_WINDOWS and (v is None or _number(v))
                                          for w, v in lim.items())):
        return "spend.limit_dollars is not {window: dollars or null}"
    days = sp.get("dollars_by_day")
    if not (isinstance(days, dict) and all(_date_key(d) and _number(v) for d, v in days.items())):
        return "spend.dollars_by_day is not {YYYY-MM-DD: dollars}"
    ses = sp.get("sessions")
    if not (isinstance(ses, dict) and all(isinstance(e, dict) and _number(e.get("dollars"))
                                          and _date_key(e.get("last_seen")) for e in ses.values())):
        return "spend.sessions is not {id: {dollars, last_seen}}"
    held = sp.get("held")
    if held is not None and not (isinstance(held, dict) and isinstance(held.get("limits"), list)
                                 and held["limits"] and all(w in SPEND_WINDOWS for w in held["limits"])
                                 and _number(held.get("since")) and isinstance(held.get("announced"), bool)):
        return "spend.held is neither null nor {limits, since, announced}"
    return None


def read_bridge(path):
    """(bridge state, None); (None, None) when there is no file; (None, why) when
    the file is there and is no bridge state (bridge_problem)."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return None, None
    except (OSError, UnicodeDecodeError) as e:
        return None, getattr(e, "strerror", None) or str(e)
    try:
        state = json.loads(text)
    except ValueError as e:
        return None, str(e)
    why = bridge_problem(state)
    return (None, why) if why else (state, None)


class DeliveryPending(Exception):
    """A post the server did not take: Unreachable, or a 5xx. The follower's cursor
    does not move, and the line is posted again, with the same id, after the
    bridge's backoff."""


class DeliveringFollower(Follower):
    """A Follower whose emit() posts the line into the agent's opencode session
    instead of printing it (design 3.3). The bridge builds one per --follow job
    with cmd_follow's arguments and drives it (poll_log, check_unit). emit() returns
    only once the post is done, and the caller saves the cursor after emit(), so
    the cursor never passes a line the server has not taken."""

    def __init__(self, bridge, job, *args, **kw):
        super().__init__(*args, **kw)
        self.bridge = bridge
        self.job = job

    def emit(self, line: str, key=None) -> None:
        b = self.bridge
        if key is None:
            # A line the follower makes itself (DAEMON-BACKLOG, -FOLLOW, -ALERT, -OK):
            # no position in the log, so no gen and no offset in its metadata.
            born, gen, offset = self.cur["born"], None, None
            msg_id = f"msg_fleet_{b.stamp}_{self.job}_{born}_t{time.time_ns()}"
        else:
            born, gen, offset = key
            msg_id = f"msg_fleet_{b.stamp}_{self.job}_{born}_{gen}_{offset}"
        meta = {"fleet": {"job": self.job, "born": born, "gen": gen, "offset": offset}}
        if not b.deliver("synthetic", msg_id, line, self.job, b.post_resume("line"), meta):
            raise DeliveryPending(msg_id)
        b.posted = True


def secret_set(password: str, values) -> tuple:
    """What is redacted, by the supervisor and by opencode-facts alike (design 3.3
    step 5, 3.9): the server password, its Basic-auth form, and every credential
    value of 8 characters or more (a provider error can echo the key, T15 F5). A
    shorter value is left alone: it would garble every line that happens to
    contain it. Longest first, so a secret that contains another is replaced
    whole; then by text, so the order is the same on every call."""
    basic = base64.b64encode(f"opencode:{password}".encode()).decode()
    long_values = {v for v in values if len(v) >= 8}
    return tuple(sorted({password, basic} | long_values, key=lambda s: (-len(s), s)))


def replace_secrets(text: str, secrets) -> str:
    """`text` with each of `secrets` (secret_set(), in its order) replaced by <redacted>."""
    for s in secrets:
        text = text.replace(s, "<redacted>")
    return text


class Supervisor:
    """`agent-daemons.py opencode <agent>`: start steps 1-8, then the bridge loop."""

    def __init__(self, a):
        self.a = a
        self.agent = a.agent
        self.O, self.H = opencode_lib()
        self.started = int(self.now())        # BOOT's id names the supervisor's start
        self.server = None
        self.relay = None
        self.stopping = None
        self.secrets = ()
        self.state = None
        self.stamp = None
        self.sid = None
        self.boot = None
        self.posted = False
        self.followers = []
        self.follow_locks = []

    # -- plumbing -------------------------------------------------------------

    def now(self) -> float:
        return clock_now(self.a.clock)

    def redact(self, text: str) -> str:
        """Every secret replaced with <redacted>, then every CR and LF written as
        \\r and \\n by opencode_home.one_line(), the renderer's own lines' function,
        so a line cannot become two journal lines and a name holding a newline
        cannot forge one (design 3.3 step 5). The secrets go first, so a secret
        holding a newline is still found whole. Before step 2 there are no
        secrets yet and only the escaping applies."""
        return self.H.one_line(replace_secrets(text, self.secrets))

    def log(self, line: str) -> None:
        print(self.redact(line), flush=True)

    def fail(self, code: int, line: str):
        """One line naming the cause, the server stopped if one runs, then exit."""
        print(self.redact(line), file=sys.stderr, flush=True)
        self.shutdown(code)

    def shutdown(self, code: int):
        srv = self.server
        if srv is not None and srv.poll() is None:
            srv.send_signal(signal.SIGTERM)
            try:
                srv.wait(STOP_SECS)
            except subprocess.TimeoutExpired:
                srv.kill()
                srv.wait()
        if self.relay is not None:
            self.relay.join(timeout=2)
        sys.exit(code)

    def alive(self) -> None:
        """Between two steps, and in every wait: a stop asked for, or a dead server."""
        if self.stopping:
            self.log(f"OPENCODE-STOP signal {self.stopping}: stopping the server")
            self.shutdown(0)
        if self.server is not None and self.server.poll() is not None:
            self.log(f"OPENCODE-SERVER exited with {self.server.returncode}; the unit restarts the supervisor")
            self.shutdown(1)

    def sleep(self, secs: float) -> None:
        end = time.monotonic() + secs
        while True:
            self.alive()
            left = end - time.monotonic()
            if left <= 0:
                return
            time.sleep(min(left, 0.1))

    def _signal(self, signum, _frame) -> None:
        self.stopping = signum

    # -- start ------------------------------------------------------------------

    def config(self) -> None:
        """The refusals made before step 1, from the environment and the command
        line alone: the backend, the unit's identity, the port, the model, the
        spend limits, the --follow jobs (design 3.3)."""
        O, H, a, env = self.O, self.H, self.a, os.environ
        no = "OPENCODE-CONFIG "
        if svc().backend() == "launchd":
            self.fail(2, no + "the opencode harness runs on Linux only in this release")
        if not fleetlib().paths.AGENT_NAME.fullmatch(self.agent):
            self.fail(2, no + f"{self.agent!r} is not an agent name")
        self.home = os.path.join(root(), self.agent)
        want = os.path.join(self.home, ".claude")
        have = env.get("CLAUDE_CONFIG_DIR")
        if not have or os.path.realpath(os.path.expanduser(have)) != os.path.realpath(want):
            self.fail(2, no + f"CLAUDE_CONFIG_DIR={have!r} is not {want}: this unit is not {self.agent}'s")
        try:
            self.port = O._port(env.get("FLEET_OPENCODE_PORT"), "the unit's environment")
        except fleetlib().EnvironmentFault as e:
            self.fail(2, no + str(e))
        self.model = env.get("FLEET_OPENCODE_MODEL") or ""
        if not H.MODEL.fullmatch(self.model):
            self.fail(2, no + f"FLEET_OPENCODE_MODEL={self.model!r} is not <provider>/<model id>")
        self.variant = env.get("FLEET_OPENCODE_VARIANT") or None
        if self.variant is not None and not H.VARIANT.fullmatch(self.variant):
            self.fail(2, no + f"FLEET_OPENCODE_VARIANT={self.variant!r} is not lowercase letters")
        provider, model_id = self.model.split("/", 1)
        self.pin = {"providerID": provider, "id": model_id}
        if self.variant:
            self.pin["variant"] = self.variant
        self.pin_text = model_text(self.pin)
        try:
            self.limits = parse_spend_limits(env.get("FLEET_OPENCODE_SPEND_LIMITS"))
        except ValueError as e:
            self.fail(2, no + f"FLEET_OPENCODE_SPEND_LIMITS: {e}")
        js = jobs()
        for job in a.follow:
            if job not in js or not FOLLOW_JOB.fullmatch(job):
                self.fail(2, no + f"--follow {job!r} is not a daemon job (one of {', '.join(js)})")
        if len(set(a.follow)) != len(a.follow):
            self.fail(2, no + f"a --follow job is named twice: {' '.join(a.follow)}")
        self.paths = O.paths(self.home)

    def lock_and_state(self) -> None:
        """Step 1: the supervisor lock, the pid file, bridge.json into memory."""
        p = self.paths
        os.makedirs(p.root, mode=0o700, exist_ok=True)
        self.lock = os.open(p.lock, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.fail(2, f"OPENCODE-CONFIG another supervisor holds {p.lock}")
        replace_file(str(p.supervisor_pid), f"{os.getpid()}\n".encode(), mode=0o600)
        state, why = read_bridge(p.bridge_state)
        if why:
            self.fail(2, f"OPENCODE-CONFIG {p.bridge_state}: unreadable: {why}")
        self.state = state if state is not None else {"hold": None, "last_retry": None}
        self.state.setdefault("hold", None)
        self.state.setdefault("last_retry", None)

    def credentials(self) -> None:
        """Step 2: the credential file's variables, as systemd loaded them into this
        process (EnvironmentFile=), and the server password."""
        O, H, p = self.O, self.H, self.paths
        no = "OPENCODE-CONFIG "
        try:
            st = os.stat(p.credential_file)
        except FileNotFoundError:
            self.fail(2, no + f"the credential file {p.credential_file} is missing")
        if st.st_mode & 0o077:
            self.fail(2, no + f"the credential file {p.credential_file} has mode "
                              f"{stat.S_IMODE(st.st_mode):o}; it must be 600, and a key another uid may have "
                              f"read is replaced at the provider, not only chmodded")
        try:
            names = H.credential_names(p.credential_file)
        except H.RenderRefused as e:
            self.fail(2, no + str(e))
        if not names:
            self.fail(2, no + f"the credential file {p.credential_file} names no variable")
        missing = [n for n in names if n not in os.environ]
        if missing:
            self.fail(2, no + f"the credential file {p.credential_file} names {', '.join(missing)}, which "
                              f"this unit did not load: its EnvironmentFile= must name that file")
        self.credential_env = {n: os.environ[n] for n in names}
        try:
            fd = os.open(p.password_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_urlsafe(32))
            self.log(f"OPENCODE-PASSWORD created {p.password_file}")
        try:
            st = os.stat(p.password_file)
        except OSError:
            st = None                   # gone or unreadable: read_password() names that fault, exit 3
        if st is not None and st.st_mode & 0o077:
            self.fail(2, no + f"the password file {p.password_file} has mode "
                              f"{stat.S_IMODE(st.st_mode):o}; another uid may have read the password: delete "
                              f"the file and start the unit again, and the supervisor writes a new one (a chmod "
                              f"600 would keep the old password in force)")
        try:
            password = O.read_password(self.home)
        except fleetlib().FleetError as e:
            self.fail(e.exit_code, f"OPENCODE-ENVIRONMENT {e}")
        self.password = password
        self.secrets = secret_set(password, self.credential_env.values())

    def render(self) -> None:
        """Step 3, and the binary: every fault of the host is exit 3, every refusal 2.
        The agent's checkout and the overlay are render()'s inputs, read here: a
        home with no single checkout is a bad project directory, a refusal."""
        O, H = self.O, self.H
        no = "OPENCODE-CONFIG "
        try:
            self.project = str(fleetlib().paths.home_project(self.home))
        except fleetlib().EnvironmentFault as e:
            self.fail(2, no + str(e))
        self.charter = os.path.join(self.project, ".claude", "agents", f"{self.agent}.md")
        overlay, path = None, os.environ.get("FLEET_OPENCODE_CONFIG_OVERLAY")
        if path:
            try:
                with open(path, encoding="utf-8") as f:
                    overlay = json.load(f)
            except (OSError, ValueError) as e:
                self.fail(2, no + f"FLEET_OPENCODE_CONFIG_OVERLAY {path}: {e}")
        try:
            self.login_path = H.read_login_path()
            changed = H.render(self.home, self.agent, FLEET, os.path.relpath(self.project, self.home), self.model,
                               self.port, variant=self.variant, overlay=overlay, subagents=SUBAGENTS,
                               login_path=self.login_path)
            self.binary = self.a.binary or str(O.binary(FLEET))
        except H.RenderRefused as e:
            self.fail(2, no + str(e))
        except fleetlib().EnvironmentFault as e:
            self.fail(3, f"OPENCODE-ENVIRONMENT {e}")
        self.log("OPENCODE-RENDER " + (f"changed: {', '.join(changed)}" if changed else "nothing changed"))

    def take_followers(self) -> None:
        """Each --follow job's follow lock, held for the supervisor's whole life,
        and its cursor loaded, as cmd_follow and Follower.run do."""
        js = jobs()
        for job in self.a.follow:
            log = log_path(self.agent, job)
            lock = take_follow_lock(log)
            if lock is None:
                self.fail(1, f"OPENCODE-BRIDGE another follower already delivers {log}; the unit tries again")
            self.follow_locks.append(lock)
            f = DeliveringFollower(self, job, log, unit_name(job, self.agent), js[job]["include"], None,
                                   priority_default(), 20, 60.0, 0.5, max_secs=0,
                                   label=f"follow {self.agent} {job}")
            f.load()
            f.cur.pop("was_active", None)
            self.followers.append(f)

    def start_server(self) -> None:
        """Steps 4-5: the runtime directories, the environment built from nothing,
        and the server in this process group (a unit stop reaches it)."""
        p = self.paths
        for d in (p.tmp, p.pty, p.xdg_config, p.xdg_data, p.xdg_state, p.xdg_cache):
            os.makedirs(d, mode=0o700, exist_ok=True)
            if stat.S_IMODE(os.stat(d).st_mode) != 0o700:
                os.chmod(d, 0o700)
        env = dict(self.credential_env)
        env.update({"PATH": self.login_path, "LANG": os.environ.get("LANG") or "C.UTF-8", "HOME": self.home,
                    "XDG_CONFIG_HOME": str(p.xdg_config), "XDG_DATA_HOME": str(p.xdg_data),
                    "XDG_STATE_HOME": str(p.xdg_state), "XDG_CACHE_HOME": str(p.xdg_cache),
                    "TMPDIR": str(p.tmp), "OPENCODE_PTY_SOCKET_DIR": str(p.pty),
                    "OPENCODE_PASSWORD": self.password, "FLEET_OPENCODE_SHELL_ENV": str(p.shell_env),
                    # The empty catalog render() wrote: the only models the server
                    # knows are the ones the config declares (design 3.3 step 4, R10).
                    "OPENCODE_MODELS_PATH": str(p.catalog_file)})
        env.update(dict.fromkeys(OPENCODE_SWITCHES, "1"))
        signal.signal(signal.SIGTERM, self._signal)
        signal.signal(signal.SIGINT, self._signal)
        try:
            self.server = subprocess.Popen([self.binary, "serve", "--hostname", "127.0.0.1", "--port",
                                            str(self.port)], cwd=self.project, env=env,
                                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                           stderr=subprocess.STDOUT)
        except OSError as e:
            self.fail(3, f"OPENCODE-ENVIRONMENT cannot start {self.binary}: {e.strerror}")
        self.relay = threading.Thread(target=self._relay, daemon=True)
        self.relay.start()
        self.client = self.O.Client(f"http://127.0.0.1:{self.port}", self.password, timeout=CLIENT_SECS)

    def _relay(self) -> None:
        """The server's output, line by line, with every secret redacted and CR and LF escaped."""
        for raw in iter(self.server.stdout.readline, b""):
            self.log("opencode: " + raw.decode("utf-8", "replace").rstrip("\n"))

    def wait_ready(self) -> None:
        """Step 6: GET /api/info answers, and its version against the pin."""
        O = self.O
        end = time.monotonic() + INFO_SECS
        while True:
            self.alive()
            try:
                info = self.client.info()
                break
            except (O.Unreachable, O.ApiError):
                if time.monotonic() >= end:
                    self.log(f"OPENCODE-START the server did not answer GET /api/info in {INFO_SECS:g} s")
                    self.shutdown(1)
                self.sleep(0.2)
        running = info.get("version") if isinstance(info, dict) else None
        try:
            pinned = O.pinned_version(FLEET)
        except fleetlib().EnvironmentFault as e:
            self.log(f"OPENCODE-VERSION running {running}, pinned unknown: {e}")
        else:
            if running != pinned:
                self.log(f"OPENCODE-VERSION running {running}, pinned {pinned}")

    def check_model(self) -> None:
        """Step 6a: both readings settle on the pin, polled to a deadline (R2): a
        null, a 404, Unreachable and a fallback id are readings to wait past."""
        O = self.O
        model_deadline = time.monotonic() + self.a.model_secs
        while True:
            self.alive()
            try:
                default = self.client.default_model(directory=self.project)
            except (O.Unreachable, O.ApiError):
                default = None
            try:
                agent = (self.client.agent_info(self.agent, directory=self.project) or {}).get("model")
            except (O.Unreachable, O.ApiError, AttributeError):
                agent = None
            if model_matches(default, self.pin, variant=False) and model_matches(agent, self.pin):
                return
            if time.monotonic() >= model_deadline:
                self.fail(2, f"OPENCODE-MODEL refused: default {model_text(default, False)}, agent "
                             f"{model_text(agent)}, pinned {self.pin_text}")
            self.sleep(MODEL_POLL_SECS)

    def resolve_session(self) -> None:
        """Step 7: the session id from session_file, or a new one written there
        first; the session made (idempotent) and moved onto the pin."""
        sf = self.paths.session_file
        try:
            with open(sf) as f:
                sid = f.read().strip()
        except FileNotFoundError:
            sid = None
        if sid is None:
            stamp = datetime.datetime.fromtimestamp(self.now(), datetime.timezone.utc).strftime(STAMP_FORMAT)
            sid = f"ses_fleet_{self.agent}_{stamp}"
            replace_file(str(sf), (sid + "\n").encode(), mode=0o600)
        m = re.fullmatch(rf"ses_fleet_{re.escape(self.agent)}_([0-9]{{8}}T[0-9]{{6}})", sid)
        if not m:
            self.fail(2, f"OPENCODE-CONFIG {sf} holds {sid!r}, not ses_fleet_{self.agent}_<stamp>: "
                         f"delete it for a fresh session")
        self.sid, self.stamp = sid, m.group(1)
        self.client.ensure_session(sid, self.agent, self.project, self.a.name, self.pin)
        now_model = (self.client.get_session(sid) or {}).get("model")
        if not model_matches(now_model, self.pin):
            self.client.set_session_model(sid, self.pin)
            self.log(f"OPENCODE-MODEL session moved {model_text(now_model)} -> {self.pin_text}")
            now_model = (self.client.get_session(sid) or {}).get("model")
            if not model_matches(now_model, self.pin):
                self.fail(2, f"OPENCODE-MODEL refused: session {model_text(now_model)} after moving it "
                             f"to {self.pin_text}")

    def start_ledger(self) -> None:
        """Step 7a: the ledger (new when bridge.json has none), the unit's limits,
        one reading pass and the limits evaluated as the bridge evaluates them."""
        now = self.now()
        if "spend" not in self.state:
            self.state["spend"] = new_ledger(now, self.limits)
        self.state["spend"]["limit_dollars"] = dict(self.limits)
        self.spend_reading(now)
        self.spend_evaluate(at_start=True)
        self.write_state()
        self.log(spend_limits_line(self.state["spend"], now))

    def boot_message(self) -> None:
        """Step 8's text: BOOT, and `fleet session-check`'s notice after a blank line."""
        text = BOOT.format(name=self.a.name, charter=self.charter, jobs=", ".join(self.a.follow) or "none")
        exe = os.path.join(FLEET, "bin", "fleet")
        env = {k: v for k, v in os.environ.items()
               if k not in self.credential_env and not k.startswith("OPENCODE_")}
        why = None
        try:
            r = subprocess.run([exe, "session-check", "--project", self.project], stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=self.a.session_check_secs, env=env)
        except subprocess.TimeoutExpired:
            why = f"timed out after {self.a.session_check_secs:g} s"
        except OSError as e:
            why = f"cannot run {exe}: {e.strerror}"
        else:
            if r.returncode:
                tail = r.stderr.strip().splitlines()[-1:] or [""]
                why = f"exit {r.returncode}" + (f": {tail[0]}" if tail[0] else "")
            elif r.stdout.strip():
                text += "\n\n" + r.stdout.strip()
        if why:
            self.log(f"OPENCODE-SESSION-CHECK failed: {why}")
        self.boot = (f"msg_fleet_{self.stamp}_boot_{self.started}", text)

    def run(self) -> None:
        self.config()
        self.lock_and_state()
        self.credentials()
        self.render()
        self.take_followers()             # step 3's end: exit 1 when another follower runs
        self.start_server()
        # From here a server runs: whatever ends the supervisor stops it first.
        try:
            self.wait_ready()
            self.check_model()
            self.resolve_session()
            self.start_ledger()
            self.boot_message()
            self.loop()
        except SystemExit:
            raise
        except BaseException as e:
            self.fail(1, f"OPENCODE-START {type(e).__name__}: {e}")

    # -- the bridge ---------------------------------------------------------------

    def held(self) -> bool:
        return self.state["hold"] is not None or self.state["spend"]["held"] is not None

    def post_resume(self, post: str) -> bool:
        """Design 3.3's table: the `resume` of every post, from the two holds."""
        provider = self.state["hold"] is not None
        spend = self.state["spend"]["held"] is not None
        if post == "boot":
            return not spend
        if post == "retry":
            return True
        if post == "spend":
            return not provider
        return not (provider or spend)      # a follower line, a compaction notice

    def deliver(self, kind, msg_id, text, description, resume, metadata=None) -> bool:
        """Post one item. True when it is done: accepted, or refused with a 4xx
        (logged as dropped); False when it must be posted again (Unreachable, 5xx)."""
        O = self.O
        try:
            self.client.post(self.sid, kind, msg_id, text, description=description, metadata=metadata,
                             delivery="steer", resume=resume)
            return True
        except O.Unreachable:
            return False
        except O.ApiError as e:
            if not 400 <= e.status < 500:
                return False
            body = e.body if isinstance(e.body, str) else json.dumps(e.body)
            self.log(f"OPENCODE-BRIDGE dropped {msg_id}: {e.status} {body[:200]}")
            return True

    def write_state(self) -> None:
        replace_file(str(self.paths.bridge_state), (json.dumps(self.state, indent=2) + "\n").encode(),
                     mode=0o600)

    def loop(self) -> None:
        now = time.monotonic()
        next_pass, next_skills = now, now + SKILLS_SECS
        next_check = now + min(60.0, FIRST_CHECK_SECS)
        backoff = 0.0
        while True:
            self.alive()
            delay = self.a.loop_secs
            try:
                next_pass, next_check, next_skills = self.iterate(next_pass, next_check, next_skills)
                backoff = 0.0
            except DeliveryPending:
                backoff = min(max(1.0, backoff * 2), BACKOFF_MAX_SECS)
                delay = backoff
            except Exception as e:
                self.log(f"OPENCODE-BRIDGE {type(e).__name__}: {e}")
                backoff = min(max(1.0, backoff * 2), BACKOFF_MAX_SECS)
                delay = backoff
            self.sleep(delay)

    def iterate(self, next_pass, next_check, next_skills):
        """One loop iteration: BOOT until it is done, then the followers, the unit
        checks, the 5 s pass (also after a batch of posts) and the skills tree."""
        if self.boot is not None:
            msg_id, text = self.boot
            if not self.deliver("prompt", msg_id, text, None, self.post_resume("boot")):
                raise DeliveryPending(msg_id)
            self.boot = None
        pending = False
        for f in self.followers:
            try:
                f.poll_log()
            except DeliveryPending:
                pending = True
        mono = time.monotonic()
        if mono >= next_check:
            for f in self.followers:
                try:
                    f.check_unit(time.time())
                except DeliveryPending:
                    pending = True
            next_check = mono + 60.0
        if mono >= next_pass or self.posted:
            self.posted = False
            self.state_pass()
            next_pass = time.monotonic() + self.a.pass_secs
        if mono >= next_skills:
            p = self.paths
            changed = self.H.render_skills([os.path.join(self.home, ".claude", "skills"),
                                            os.path.join(self.project, ".claude", "skills")], p.skills)
            if changed:
                self.log(f"OPENCODE-RENDER changed: {', '.join(changed)}")
            next_skills = mono + SKILLS_SECS
        if pending:
            raise DeliveryPending("a follower line")
        return next_pass, next_check, next_skills

    def state_pass(self) -> None:
        """The 5 s pass: the messages (the provider hold, the compaction watch),
        the spend reading and the limits, the provider retry; bridge.json written
        once when anything changed. Each notice reads the holds as this pass left
        them, so a hold entered now already holds the notice posted after it."""
        O = self.O
        now = self.now()
        changed = False
        first = "seen_compactions" not in self.state
        try:
            msgs = self.client.messages(self.sid, FIRST_RUN_MESSAGES if first else MESSAGES)
        except (O.Unreachable, O.ApiError) as e:
            self.log(f"OPENCODE-BRIDGE messages: {e}")
            msgs = None
        if msgs is not None:
            if not isinstance(msgs, list):
                raise TypeError(f"GET /api/session/{self.sid}/message answered {type(msgs).__name__}, not a list")
            changed |= self.provider_hold(msgs, now)
        changed |= self.spend_reading(now)
        changed |= self.spend_evaluate(at_start=False)
        if msgs is not None:
            changed |= self.compactions(msgs, first)
        changed |= self.provider_retry(now)
        if changed:
            self.write_state()

    def provider_hold(self, msgs, now) -> bool:
        """The newest idle message: a provider refusal enters the provider hold, a
        success clears it (and never the spend hold)."""
        idle = next((m for m in msgs if isinstance(m, dict) and m.get("type") == "idle"), None)
        if idle is None:
            return False
        err = idle.get("error") if isinstance(idle.get("error"), dict) else {}
        if (idle.get("outcome") == "failed" and err.get("type") in HOLD_TYPES and self.state["hold"] is None
                and self.sid not in self.client.active()):
            # Stored redacted as the log lines are: bridge.json, FLEET-PROVIDER-RETRY's
            # text and opencode-facts' problem all read this copy (design 3.3).
            self.state["hold"] = {"type": err["type"], "message": self.redact(str(err.get("message", ""))),
                                  "since": int(now)}
            self.log(f"OPENCODE-HOLD {err['type']}: {err.get('message', '')}")
            return True
        if idle.get("outcome") == "succeeded" and self.state["hold"] is not None:
            self.state["hold"] = None
            self.state["last_retry"] = None
            self.log("OPENCODE-HOLD cleared: the newest turn succeeded")
            return True
        return False

    def provider_retry(self, now) -> bool:
        """FLEET-PROVIDER-RETRY at the first pass at or after its due time, while
        the provider hold is set and the spend hold is not."""
        hold = self.state["hold"]
        if hold is None or self.state["spend"]["held"] is not None:
            return False
        due = int((self.state["last_retry"] or hold["since"]) + RETRY_SECS)
        if now < due:
            return False
        text = PROVIDER_RETRY.format(type=hold["type"], message=hold["message"])
        if not self.deliver("synthetic", f"msg_fleet_{self.stamp}_providerretry_{due}", text, "provider",
                            self.post_resume("retry")):
            return False
        self.state["last_retry"] = int(now)
        return True

    def compactions(self, msgs, first) -> bool:
        """The compaction watch: one notice per finished compaction record not seen
        yet. A first run (no seen_compactions key: the key's absence is its only
        mark) marks every finished record seen and posts nothing."""
        finished = [m for m in reversed(msgs) if isinstance(m, dict) and m.get("type") == "compaction"
                    and m.get("status") in ("completed", "failed") and isinstance(m.get("id"), str)]
        if first:
            self.state["seen_compactions"] = [m["id"] for m in finished][-SEEN_KEEP:]
            return True
        seen = self.state["seen_compactions"]
        changed = False
        for rec in finished:
            rid = rec["id"]
            if rid in seen:
                continue
            reason = rec.get("reason", "")
            if rec["status"] == "completed":
                text = COMPACTED.format(reason=reason, charter=self.charter)
            else:
                error = rec.get("error") if isinstance(rec.get("error"), dict) else {}
                text = COMPACTION_FAILED.format(reason=reason, message=error.get("message", ""))
            msg_id = f"msg_fleet_{self.stamp}_compaction_{rid.removeprefix('msg_')}"
            if self.deliver("synthetic", msg_id, text, "compaction", self.post_resume("line")):
                seen.append(rid)
                del seen[:-SEEN_KEEP]
                changed = True
        return changed

    def spend_reading(self, now) -> bool:
        """One reading pass (3.12): the newest 50 sessions, then the root by id; a
        read that raises is left out of this pass and the other still counts."""
        O = self.O
        try:
            listed = [(s["id"], s["cost"]) for s in self.client.sessions() or []
                      if isinstance(s, dict) and isinstance(s.get("id"), str) and _number(s.get("cost"))]
        except (O.Unreachable, O.ApiError):
            listed = None
        try:
            cost = (self.client.get_session(self.sid) or {}).get("cost")
            root_reading = (self.sid, cost) if _number(cost) else None
        except (O.Unreachable, O.ApiError):
            root_reading = None
        return spend_pass(self.state["spend"], listed, root_reading, now)

    def spend_evaluate(self, at_start: bool) -> bool:
        """The limits against the ledger, at start (step 7a) and after every pass:
        enter the spend hold (one OPENCODE-SPEND-HOLD line per reached window),
        rewrite its windows, lift it, and announce it. At start nothing is posted:
        a hold no longer reached is cleared with a line, and the announcement
        waits for the bridge's first pass, after BOOT."""
        sp = self.state["spend"]
        now = self.now()
        reached = reached_windows(sp, now)
        held = sp["held"]
        changed = False
        if held is None:
            if reached:
                sp["held"] = {"limits": reached, "since": int(now), "announced": False}
                for w in reached:
                    self.log(spend_hold_line(w, sp, now))
                changed = True
        elif reached:
            if held["limits"] != reached:
                held["limits"] = reached
                changed = True
        elif at_start:
            sp["held"] = None
            self.log(SPEND_RESUMED_AT_START_LINE)
            changed = True
        elif self.deliver("synthetic", f"msg_fleet_{self.stamp}_spendresume_{held['since']}",
                          SPEND_RESUMED_TEXT, "spend", self.post_resume("spend")):
            sp["held"] = None
            self.log(spend_resumed_line(held["limits"]))
            changed = True
        held = sp["held"]
        if not at_start and held is not None and not held["announced"]:
            if self.deliver("synthetic", f"msg_fleet_{self.stamp}_spendlimit_{held['since']}",
                            spend_limit_text(held["limits"], sp, now), "spend", self.post_resume("spend")):
                held["announced"] = True
                changed = True
        return changed


def cmd_opencode(a) -> None:
    Supervisor(a).run()


def opencode_facts(agent: str, now: float):
    """(the opencode-facts object, exit code, the secrets its printed text is
    redacted of): design 3.9. Reads the agent's unit, its server, its
    bridge.json and its credential file; writes nothing."""
    O, H = opencode_lib()
    lib = fleetlib()
    S = svc()
    if not lib.paths.AGENT_NAME.fullmatch(agent):
        refuse(f"opencode-facts: {agent!r} is not an agent name")
    try:
        harness = S.harness(agent)
    except lib.Refused as e:
        refuse(f"opencode-facts: {e}")
    unit = S.unit("session", agent)
    if harness != "opencode":
        refuse(f"opencode-facts: {agent} does not run on the opencode harness ({unit} runs {harness}, "
               f"or is not loaded)")
    defn, scope = None, None
    for scope in ("system", "user"):
        defn = S.definition(unit, scope)
        if defn is not None and defn["source"] == "loaded":
            break
    env = defn["env"]
    home = os.path.join(root(), agent)
    p = O.paths(home)
    problems = []
    variant = env.get("FLEET_OPENCODE_VARIANT") or None
    pin = None
    model = env.get("FLEET_OPENCODE_MODEL") or ""
    if H.MODEL.fullmatch(model):
        pin = {"providerID": model.split("/", 1)[0], "id": model.split("/", 1)[1]}
        if variant:
            pin["variant"] = variant
    facts = {"agent": agent, "harness": "opencode", "url": None,
             "unit_active": S.status(unit, scope)["active"], "answers": False, "version": None,
             "pinned": None, "session": None, "busy": None,
             "model": {"pinned": model_text(pin) if pin else model or None, "default": None, "agent": None,
                       "session": None},
             "last_outcome": None, "last_error": None, "hold": None, "pending_asks": None,
             "last_compaction": None, "estimated_cost_dollars": None, "spend": None, "tokens_total": None,
             "database_bytes": 0, "problem": None}
    if facts["unit_active"] != "active":
        problems.append(f"{unit} is {facts['unit_active']}")
    # The database file plus its write-ahead log, which holds every change not
    # yet written back into the file and can be several times its size (design
    # 3.9). Either may be absent; with neither, the reading is 0.
    for part in (p.database, f"{p.database}-wal"):
        try:
            facts["database_bytes"] += os.path.getsize(part)
        except OSError:
            pass
    try:
        facts["pinned"] = O.pinned_version(FLEET)
    except lib.EnvironmentFault as e:
        problems.append(str(e))
    state, why = read_bridge(p.bridge_state)
    if why:
        problems.append(f"{p.bridge_state}: unreadable: {why}")
    state = state or {}
    hold = state.get("hold")
    facts["hold"] = hold
    if hold:
        problems.append(f"provider hold {hold['type']}: {hold['message']}")
    sp = state.get("spend")
    if sp is not None:
        win = spend_windows(sp, now)
        held = sp["held"]
        facts["estimated_cost_dollars"] = round(sp["total_dollars"], 4)
        facts["spend"] = {"counting_since": utc_iso(sp["counting_since"]),
                          **{f"{w}_dollars": round(win[w], 4) for w in ("daily", "weekly", "monthly")},
                          "limit_dollars": sp["limit_dollars"],
                          "held": None if held is None else {"limits": held["limits"],
                                                             "since": utc_iso(held["since"])}}
        for w in held["limits"] if held else ():
            problems.append(f"spend limit reached: {w} ${spend_dollars(win[w])} of "
                            f"${spend_dollars(sp['limit_dollars'][w])}")
    try:
        port = O._port(env.get("FLEET_OPENCODE_PORT"), unit)
        password = O.read_password(home)
    except lib.EnvironmentFault as e:
        problems.append(str(e))
        port = password = None
    # The secrets the printed text is redacted of (design 3.9): secret_set(), as
    # the supervisor builds it, with each value read from the credential file.
    # `values` None: the file cannot be read, and the provider's own message is
    # then left out where it is shown (last_error, the failed-turn problem).
    secrets, values = (), ()
    if password:
        try:
            values = [v for _, v in H.credential_pairs(p.credential_file)]
        except H.RenderRefused:
            values = None
        secrets = secret_set(password, values or ())
    if port and password:
        facts["url"] = f"http://127.0.0.1:{port}"
        c = O.Client(facts["url"], password, timeout=CLIENT_SECS)
        failed = (O.Unreachable, O.ApiError)
        try:
            info = c.info()
            facts["answers"] = True
            facts["version"] = info.get("version") if isinstance(info, dict) else None
        except failed as e:
            problems.append(f"no answer from {facts['url']}: {e}")
        if facts["answers"]:
            sid = None
            try:
                with open(p.session_file) as f:
                    sid = f.read().strip() or None
            except OSError:
                pass
            facts["session"] = sid
            try:
                project = str(lib.paths.home_project(home))
            except lib.EnvironmentFault as e:
                project = None
                problems.append(str(e))
            readings = {}
            if project:
                try:
                    readings["default"] = c.default_model(directory=project)
                except failed:
                    readings["default"] = None
                try:
                    readings["agent"] = (c.agent_info(agent, directory=project) or {}).get("model")
                except (*failed, AttributeError):
                    readings["agent"] = None
            root_session = None
            if sid:
                try:
                    facts["busy"] = sid in c.active()
                except failed:
                    pass
                try:
                    root_session = c.get_session(sid) or {}
                    readings["session"] = root_session.get("model")
                except failed:
                    readings["session"] = None
                try:
                    msgs = c.messages(sid, MESSAGES) or []
                except failed:
                    msgs = []
                idle = next((m for m in msgs if isinstance(m, dict) and m.get("type") == "idle"), None)
                if idle:
                    facts["last_outcome"] = idle.get("outcome")
                    facts["last_error"] = idle.get("error")
                    err = idle.get("error") if isinstance(idle.get("error"), dict) else {}
                    kind = err.get("type")
                    if values is None and facts["last_error"] is not None:
                        facts["last_error"] = {"type": kind if isinstance(kind, str) else None}
                    # A failed last turn (design 3.9): a provider refusal of the key, or any
                    # other provider error, such as a rate-limit 429 or a 5xx that opencode
                    # gave up retrying, which ends the turn with no hold (R12). Under a
                    # provider hold, the hold's own problem says it.
                    if (idle.get("outcome") == "failed" and isinstance(kind, str) and kind.startswith("provider.")
                            and not hold):
                        message = err.get("message", "")
                        problems.append(f"the last turn failed: {kind}" if values is None
                                        else f"the provider refused the key: {message}" if kind == "provider.auth"
                                        else f"the last turn failed: {kind}: {message}")
                rec = next((m for m in msgs if isinstance(m, dict) and m.get("type") == "compaction"
                            and m.get("status") in ("completed", "failed")), None)
                if rec:
                    created = (rec.get("time") or {}).get("created")
                    facts["last_compaction"] = {"status": rec["status"], "reason": rec.get("reason"),
                                                "at": utc_iso(created / 1000) if _number(created) else None}
            family = session_family(c, sid, root_session, failed) if sid else []
            for k, v in readings.items():
                facts["model"][k] = model_text(v, variant=k != "default")
            if pin:
                off = [f"{k} {facts['model'][k]}" for k, v in readings.items()
                       if not model_matches(v, pin, variant=k != "default")]
                try:
                    start = int(os.stat(p.supervisor_pid).st_mtime)
                except OSError:
                    start = None
                if start is not None:
                    off += subagents_off_pin(family, sid, pin, start)
                if off:
                    problems.append(f"model readings differ from the pin {model_text(pin)}: {', '.join(off)}")
            if project:
                try:
                    facts["pending_asks"] = len(c.pending_asks(project))
                except failed:
                    pass
            if sid:
                facts["tokens_total"] = session_tokens(family)
    facts["problem"] = "; ".join(problems) or None
    return facts, 0 if facts["answers"] else 1, secrets


def session_family(c, sid, root_session, failed):
    """The root session `sid` and every descendant of it among the newest 50
    sessions (sessions()), root first, each once: the one family tokens_total
    adds up and the subagent readings compare (design 3.9). The root as read by
    id (`root_session`) stands in for its listed copy; a root that is in
    neither is left out."""
    try:
        listed = {s["id"]: s for s in c.sessions() or [] if isinstance(s, dict) and isinstance(s.get("id"), str)}
    except failed:
        listed = {}
    if root_session:
        listed[sid] = root_session
    ids, grew = [sid], True
    while grew:
        grew = False
        for s in listed.values():
            if s.get("parentID") in ids and s["id"] not in ids:
                ids.append(s["id"])
                grew = True
    return [listed[i] for i in ids if i in listed]


def subagents_off_pin(family, sid, pin, start):
    """`subagent <id> <model>` for each member of `family` but the root whose
    `time.updated` (epoch ms) is at or after `start` (epoch s, the supervisor's
    start) and whose model is not the pin, variant included (design 3.9, R10:
    a child given the pinned model without its variant runs with none). The
    start bound keeps out the children of an earlier pin, which a pin change
    leaves on their old model; a child with no `time.updated` is not read."""
    off = []
    for s in family:
        t = s.get("time") if isinstance(s.get("time"), dict) else {}
        updated = t.get("updated")
        if s.get("id") == sid or not _number(updated):
            continue
        if updated / 1000 >= start and not model_matches(s.get("model"), pin):
            off.append(f"subagent {s['id']} {model_text(s.get('model'))}")
    return off


def session_tokens(family):
    """The tokens of a session family (session_family()): a liveness reading,
    not an account."""
    total = dict.fromkeys(("input", "output", "reasoning", "cache_read", "cache_write"), 0)
    for s in family:
        t = s.get("tokens") if isinstance(s.get("tokens"), dict) else {}
        cache = t.get("cache") if isinstance(t.get("cache"), dict) else {}
        for k, v in (("input", t.get("input")), ("output", t.get("output")), ("reasoning", t.get("reasoning")),
                     ("cache_read", cache.get("read")), ("cache_write", cache.get("write"))):
            total[k] += v if _number(v) else 0
    return total


def cmd_opencode_facts(a) -> None:
    facts, code, secrets = opencode_facts(a.agent, clock_now(a.clock))
    # The whole text, just before it is printed (design 3.9): last_error and
    # problem carry the provider's own message, and that can echo the key. JSON
    # writes a quote, a backslash, a control or a non-ASCII character escaped, so
    # each secret is looked for as JSON writes it.
    print(replace_secrets(json.dumps(facts, indent=2), [json.dumps(s)[1:-1] for s in secrets]))
    sys.exit(code)


# ---------------------------------------------------------------------------


def run(argv) -> None:
    if argv and argv[0] == "exec":
        cmd_exec(argv[1:])          # before anything that could import fleetlib
        return
    if argv and argv[0] in ("--install", "--uninstall"):
        if argv[0] == "--install":
            if len(argv) < 2:
                refuse("usage: agent-daemons.py --install <agent> [<agent>...]")
            cmd_install(argv[1:])
        else:
            cmd_uninstall(argv[1:])
        return
    p = argparse.ArgumentParser(prog="agent-daemons.py", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("follow", help="print undelivered daemon log lines (run under a Monitor)")
    f.add_argument("agent")
    f.add_argument("job", help="sched, or a working transport's watch.job (slack-watch)")
    f.add_argument("--include", help="print only lines matching this regex (default for a "
                                     "watch job: its transport's follow_include; '' = no filter)")
    f.add_argument("--exclude", help="never print lines matching this regex")
    f.add_argument("--priority", help="lines a condensed backlog keeps first (default: "
                                      "SCHED due, SCHED alert, '<PREFIX> DM ' of each working "
                                      "transport, DAEMON-)")
    f.add_argument("--replay-max", type=int, default=20,
                   help="most lines printed from one backlog (default: %(default)s)")
    f.add_argument("--check-secs", type=float, default=60.0)
    f.add_argument("--poll-secs", type=float, default=0.5)
    f.add_argument("--max-secs", type=float, default=MAX_SECS_DEFAULT,
                   help="exit on its own after this long, before the Monitor's "
                        "30-minute kill (0 = never)")
    f.add_argument("--log", help=argparse.SUPPRESS)
    f.add_argument("--unit", help=argparse.SUPPRESS)
    f.add_argument("--once", action="store_true", help=argparse.SUPPRESS)
    f.set_defaults(fn=cmd_follow)
    r = sub.add_parser("rotate", help="ExecStartPre: move an oversized log to <log>.1")
    r.add_argument("log")
    r.add_argument("--max-bytes", type=int, default=MAX_LOG_BYTES)
    r.set_defaults(fn=cmd_rotate)
    sub.add_parser("exec", help="launchd's stand-in for ExecStartPre and EnvironmentFile: "
                                "exec --log <log> [--env-file <f>] -- <argv>...")
    j = sub.add_parser("jobs", help="print the job table (runs without host settings)")
    j.add_argument("--json", action="store_true", help="as JSON: the table `fleet` reads")
    j.set_defaults(fn=cmd_jobs)
    s = sub.add_parser("status", help="each job's unit, state and pid for one agent; "
                                      "exit 1 when a configured job is down")
    s.add_argument("agent")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_status)
    h = sub.add_parser("refresh", help="restart units whose code/config changed or that are a day old")
    h.add_argument("--max-age-hours", type=float, default=24.0)
    h.add_argument("--dry-run", action="store_true",
                   help="print every unit's decision; restart nothing, write nothing")
    h.set_defaults(fn=cmd_refresh)
    u = sub.add_parser("render-units", help="render the unit files from this tree's templates")
    u.add_argument("--units", required=True, choices=("refresh", "all"),
                   help="refresh: the refresh job; all: that, and the job units (systemd: "
                        "the scheduler template and one watch template per working "
                        "transport; launchd: every installed job instance's plist)")
    u.add_argument("--out", help="directory to write into (created when absent)")
    u.add_argument("--host-config", help="the host settings file every unit names as FLEET_HOST_CONFIG "
                                         "(default: the one this render reads); it need not exist yet")
    u.add_argument("--list", action="store_true", help="print the unit file names; write nothing")
    u.set_defaults(fn=cmd_render)
    o = sub.add_parser("opencode", help="the session supervisor of an agent on the opencode harness "
                                        "(its session unit's ExecStart)")
    o.add_argument("agent")
    o.add_argument("--name", required=True, help="the agent's display name, as BOOT names it")
    o.add_argument("--follow", action="append", default=[], metavar="JOB",
                   help="a daemon job whose log lines are posted into the session (repeatable)")
    # The test seams (the section comment above cmd_opencode); nothing in production sets them.
    o.add_argument("--binary", help=argparse.SUPPRESS)
    o.add_argument("--clock", help=argparse.SUPPRESS)
    o.add_argument("--loop-secs", type=float, default=LOOP_SECS, help=argparse.SUPPRESS)
    o.add_argument("--pass-secs", type=float, default=PASS_SECS, help=argparse.SUPPRESS)
    o.add_argument("--model-secs", type=float, default=MODEL_SECS, help=argparse.SUPPRESS)
    o.add_argument("--session-check-secs", type=float, default=SESSION_CHECK_SECS, help=argparse.SUPPRESS)
    o.set_defaults(fn=cmd_opencode)
    of = sub.add_parser("opencode-facts", help="one JSON object: an opencode agent's liveness, version, "
                                               "model, holds and spend")
    of.add_argument("agent")
    of.add_argument("--clock", help=argparse.SUPPRESS)
    of.set_defaults(fn=cmd_opencode_facts)
    a = p.parse_args(argv)
    a.fn(a)


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    try:
        run(argv)
    except Fault as e:
        print(f"agent-daemons.py: {e}", file=sys.stderr, flush=True)
        sys.exit(3)
    except Exception as e:
        lib = sys.modules.get("fleetlib")
        if lib is not None and isinstance(e, lib.FleetError):
            print(f"agent-daemons.py: {e}", file=sys.stderr, flush=True)
            sys.exit(e.exit_code)
        raise


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Shut every agent of the host down with its work canned, then power the
machine off. The procedure is SKILL.md's; this header is what the code must keep.

    shutdown.py start --requester <chat id> --post-to <address> [--deadline-minutes N]
    shutdown.py status [--wait SECS]
    shutdown.py leave --can <dir>
    shutdown.py stop [--dry-run]
    shutdown.py ask
    shutdown.py power-off [--wait SECS] [--dry-run] [--anyway-by <chat id>]
    shutdown.py cancel --by <chat id>
    shutdown.py back

EXIT CODES. An answer always has its result line first on stdout.

    0  done, or a shutdown is open and within its deadline
    1  the answer is no: ALREADY-OPEN, NOT-VERIFIED, NONE; `back`: OPEN
    2  refusing: <why>, on stderr; nothing was changed
    3  NO VERDICT: <why>, on stderr: the environment is wrong, or a crash
    4  time is up with an agent not out: DEADLINE (status), NOT-ALL-OUT
       (power-off); nothing was powered off
    5  PERSON: no agent can do this here; the line holds the command a person runs

EXIT 1 WITH NO RESULT LINE IS A CRASH: Python exits 1 when this file does not
even parse. main() maps every exception to 3; do not narrow it, or a crash reads
as an answer.

THE RECORD is <claims_dir>/fleet-shutdown/open.json, one for the host. claim.py
(chat-transport) resolves the directory, holds the lock and writes the temporary
file, so there is one copy of each. What holds it up:

  * THE LAST AGENT TO FINISH STAYS UP (`last_saved`), and only it: `leave` moves
    the name to its caller, and `stop` refuses that caller. With nobody missing it
    powers the machine off; at the deadline with somebody missing it is the one
    that asks the person. Were every saved agent to stop, a hung last one would
    leave nobody to notice.
  * ONE AGENT GETS `LAST`: `leave` reads, decides and writes under one lock.
    Without it two agents leaving together each see the other still on, and
    nobody is last: the machine stays up with every agent gone.
  * PAST THE DEADLINE NOTHING POWERS OFF BY ITSELF. `ask` records the question and
    whom it names; `power-off --anyway-by` records who said yes, and covers only
    the agents that question named, so one started since is not lost to an answer
    about another.
  * ONLY A FLEET ADMIN'S CHAT ID opens, overrides or cancels (`fleet_admins` in the
    manifest). An empty list refuses: nobody named is nobody allowed.
  * WHO IS UP IS READ FROM THE SERVICE MANAGER, NEVER TYPED (live_agents), again
    at every `leave` and `power-off`, so an agent started after the shutdown
    opened counts. A manager that cannot answer is NO VERDICT: an agent missed
    here is one the power-off kills.
  * THE RECORD CARRIES ITS BOOT'S ID (fleetlib boot_id, not the boot time, which
    a clock step moves). One from another boot is not open, whatever it says.
  * EVERY WRITE IS A TEMPORARY FILE, THEN os.replace(): an agent killed while
    writing leaves the record as it was, and asking again gives the same answer.
  * THE CALLER IS THE HOME CLAUDE_CONFIG_DIR NAMES, never an argument, so no
    agent can mark another as saved.
  * POWER-OFF NEEDS EVERY OTHER SAVED SESSION DOWN, checked under the lock right
    before the command: an agent posts its line, then stops, and must not be
    killed between the two.
"""

import argparse
import contextlib
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

FLEET_ROOT = Path(os.path.realpath(__file__)).parents[3]
sys.path.insert(0, str(FLEET_ROOT / "lib"))

from fleetlib import EnvironmentFault, FleetError, Refused, manifest, paths, services  # noqa: E402

SKILL = "fleet-shutdown"
RECORD = "open.json"
CAN_PY = FLEET_ROOT / ".claude/skills/canning/can.py"
CLAIM_PY = FLEET_ROOT / ".claude/skills/chat-transport/claim.py"
CAN_NAME = re.compile(r"([0-9]{8}T[0-9]{4}Z)-fleet-shutdown")
ON, SAVED = "on", "saved"
POLL_SECS = 2
COMMAND_SECS = 120
PERSON_POWER_OFF = {"systemd": "sudo systemctl poweroff", "launchd": "sudo shutdown -h now"}


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def now():
    return datetime.now(timezone.utc)


def names(agents):
    return ", ".join(sorted(agents)) or "nobody"


# ------------------------------------------------------------------ the record

def claim_module():
    spec = importlib.util.spec_from_file_location("fleet_claim", CLAIM_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def state_dir():
    claim = claim_module()
    d = Path(claim.require_dir(claim.configured_dir())) / SKILL
    d.mkdir(mode=0o700, exist_ok=True)
    return d


def locked(d):
    return claim_module()._DirLock(str(d))


def load(d):
    try:
        rec = json.loads((d / RECORD).read_text(encoding="utf-8"))
        rec["id"], rec["boot"], rec["opened_by"], rec["requester"], rec["post_to"], rec["last_saved"]
        datetime.fromisoformat(rec["deadline"])
        if any(e["state"] not in (ON, SAVED) for e in rec["agents"].values()):
            raise ValueError("an agent in no known state")
        return rec
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise EnvironmentFault(f"{d / RECORD} is not a shutdown record ({type(e).__name__}: {e}); "
                               "read it, then move it away by hand") from None


def save(d, rec):
    tmp = claim_module()._write_tmp(str(d), RECORD, caller(), json.dumps(rec, indent=1).encode())
    os.replace(tmp, d / RECORD)


def close(d, rec, outcome):
    """End the record: one line in closed.jsonl, then the record and any temporary
    file a killed writer left go. Called under the lock."""
    with open(d / "closed.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({**rec, "outcome": outcome, "closed_by": caller(), "closed_at": iso(now())}) + "\n")
    (d / RECORD).unlink()
    for tmp in d.glob(f".{RECORD}.*.tmp"):
        tmp.unlink(missing_ok=True)


def boot():
    b = services.boot_id()
    if not b:
        raise EnvironmentFault("this boot's id cannot be read, so an open shutdown cannot be told from one "
                               "a reboot ended")
    return b


def is_open(rec):
    return rec is not None and rec["boot"] == boot()


def open_record(d):
    rec = load(d)
    if not is_open(rec):
        raise Refused("no fleet shutdown is open")
    return rec


# ------------------------------------------------------------------ the agents

def caller():
    return paths.agent_home().name


def session(agent):
    """(unit, scope, active) of the agent's session unit: the scope it runs in,
    else the first that has it, else None."""
    unit, found, active = services.unit("session", agent), None, "inactive"
    for scope in ("system", "user"):
        st = services.status(unit, scope)
        if st["active"] in ("", "unknown"):
            raise EnvironmentFault(f"whether {agent} runs is unknown: the {scope} service manager says "
                                   f"{st['error'] or 'nothing'} about {unit}")
        if st["active"] not in ("inactive", "failed"):
            return unit, scope, st["active"]
        if found is None and st["load"] != "not-found":
            found, active = scope, st["active"]
    return unit, found, active


def live_agents():
    """{agent: (unit, scope)} of every agent home whose session unit is not down."""
    out = {}
    for home in sorted(Path(os.path.expanduser(paths.host()["agents_root"])).iterdir()):
        if paths.AGENT_NAME.fullmatch(home.name) and (home / ".claude").is_dir():
            unit, scope, active = session(home.name)
            if active not in ("inactive", "failed"):
                out[home.name] = (unit, scope)
    return out


def add_live(rec):
    """Put every live agent the record does not know on it; the live agents."""
    live = live_agents()
    for agent in live:
        rec["agents"].setdefault(agent, {"state": ON})
    return live


def given_up(rec):
    """The agents still not saved that a person said to power off without."""
    return [a for a in (rec["override"] or {}).get("without", []) if rec["agents"][a]["state"] == ON]


def missing(rec):
    """Every other agent not saved."""
    return sorted(a for a, e in rec["agents"].items() if e["state"] == ON and a not in given_up(rec))


def late(rec):
    """Whether the deadline has passed with an agent not saved."""
    return bool(missing(rec)) and now() > datetime.fromisoformat(rec["deadline"])


def asked(rec, me):
    """Whether this agent has already asked about exactly the agents now missing.
    Another's question does not count: its answer may reach only the agent that asked."""
    q = rec["question"]
    return bool(q) and (q["asked_by"], q["missing"]) == (me, missing(rec))


def next_step(rec, me):
    if rec["agents"].get(me, {}).get("state") != SAVED:
        return "SKILL.md section 3"
    if rec["last_saved"] != me:
        return "shutdown.py stop"
    if not missing(rec):
        return "shutdown.py power-off --dry-run, post its message, then shutdown.py power-off"
    if late(rec) and not asked(rec, me):
        return "shutdown.py ask, and post its message"
    return "shutdown.py status --wait 540: you finished last, so you stay up for the others"


# ------------------------------------------------------------------ commands

def command(key, unit=""):
    """The argv of the install's service.<key>, or None when agents have none."""
    path = paths.skill_context(SKILL) / "config.json"
    try:
        value = json.loads(path.read_text(encoding="utf-8"))["service"][key]
        return [w.replace("<unit>", unit) for w in shlex.split(value)] or None
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise EnvironmentFault(f"{path}: service.{key} cannot be read as a command "
                               f"({type(e).__name__}: {e})") from None


def run(argv):
    """Run it; why it failed, or None. In a session of its own, so a sudo that
    wants a password fails at once instead of waiting at the agent's terminal."""
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=COMMAND_SECS, start_new_session=True)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"{type(e).__name__}: {e}"
    return None if p.returncode == 0 else f"exit {p.returncode}: {(p.stderr or p.stdout).strip()[-300:]}"


def person(what, why, by_hand):
    return f"PERSON: {what}: {why}. A person runs: {by_hand}"


def admin(flag, value):
    """The name of the fleet admin whose chat id is `value`. It guards against a
    mistake, not against an agent that passes an id nobody asked with."""
    admins = manifest.settings(manifest.load(paths.install_root()))["fleet_admins"]
    if not admins:
        raise Refused('nobody may ask for this: `fleet_admins` in the install\'s .claude/fleet.json is empty; '
                      'name each person there, {"name": ..., "id": "<transport>:<user id>"}')
    for x in admins:
        if x["id"] == value:
            return x["name"]
    raise Refused(f"{flag} {value} is not a fleet admin (`fleet_admins`: {', '.join(x['name'] for x in admins)})")


# ------------------------------------------------------------------ modes

def cmd_start(a):
    who = admin("--requester", a.requester)
    d, me = state_dir(), caller()
    if not re.fullmatch(r"[^\s:]+(:[^\s:]+){1,3}", a.post_to):
        raise Refused(f"--post-to {a.post_to!r} is not a chat address")
    if not 1 <= a.deadline_minutes <= 1440:
        raise Refused("--deadline-minutes is 1 to 1440")
    with locked(d):
        rec = load(d)
        if is_open(rec):
            return 1, [f"ALREADY-OPEN {rec['id']}, opened by {rec['opened_by']} for {rec['requester']}"]
        t = now()
        new = {"id": f"{t:%Y%m%dT%H%MZ}", "boot": boot(), "opened_at": iso(t), "opened_by": me,
               "requester": a.requester, "post_to": a.post_to,
               "deadline": iso(t + timedelta(minutes=a.deadline_minutes)),
               "agents": {me: {"state": ON}}, "last_saved": None, "question": None, "override": None,
               "powering_off_at": None}
        live = add_live(new)
        if rec:
            close(d, rec, "ended by a reboot")
        save(d, new)
    others = [x for x in new["agents"] if x != me]
    out = [f"OPENED {new['id']}, deadline {new['deadline']}", f"other agents: {names(others)}"]
    if others:
        out.append(f"announce: Fleet shutdown {new['id']}, asked for by {who} ({a.requester}). {names(others)}: load "
                   f"/fleet-shutdown and follow its section 3 now. If its status does not show this shutdown "
                   f"open, ignore this message.")
    if any(scope == "system" for _, scope in live.values()) and command("stop_command") is None:
        out.append("note: agents cannot stop their sessions here; each stays up, saved, and a person stops it")
    if command("power_off_command") is None:
        out.append("note: agents cannot power this machine off; the last one names the command a person runs")
    lost = [x for x, (unit, scope) in live.items() if unit not in services.enabled(unit, scope)]
    if lost:
        out.append(f"note: the session unit of {names(lost)} is not enabled, so no boot starts it")
    return 0, out


def cmd_status(a):
    d = state_dir()
    try:
        me = caller()
    except EnvironmentFault:
        me = None  # a person's shell
    until = time.monotonic() + a.wait
    while True:
        rec = load(d)
        if not is_open(rec):
            return 1, ["NONE: no fleet shutdown is open"]
        add_live(rec)
        passed, entry = late(rec), rec["agents"].get(me, {})
        released = entry.get("state") == SAVED and rec["last_saved"] != me
        if (not missing(rec) or released or (passed and not asked(rec, me))
                or time.monotonic() >= until):
            break
        time.sleep(POLL_SECS)
    return 4 if passed else 0, [
        f"{'DEADLINE' if passed else 'OPEN'} {rec['id']}, opened by {rec['opened_by']} for {rec['requester']}, "
        f"deadline {rec['deadline']}",
        f"not saved: {names(missing(rec))}",
        *([f"power off anyway, without {names(given_up(rec))}: said by {rec['override']['said_by']}"]
          if given_up(rec) else []),
        *(f"{x}: {e['state']}, its session is {session(x)[2]}" for x, e in sorted(rec["agents"].items())),
        *([f"the power-off command ran at {rec['powering_off_at']}"] if rec["powering_off_at"] else []),
        *([f"next: {next_step(rec, me)}"] if me else [])]


def can_py(*args):
    p = subprocess.run([sys.executable, str(CAN_PY), *args], stdin=subprocess.DEVNULL,
                       capture_output=True, text=True)
    if p.returncode in (0, 1) and p.stdout:
        return p.returncode, p.stdout.splitlines()
    raise (Refused if p.returncode == 2 else EnvironmentFault)(f"can.py {args[0]}: {p.stderr.strip()[-300:]}")


def shutdown_cans():
    """The caller's open agent-level cans named for a fleet shutdown."""
    cans = [line.removeprefix("CAN ").split(" | ") for line in can_py("list")[1] if line.startswith("CAN ")]
    return [c[0] for c in cans if c[1] == "agent" and CAN_NAME.fullmatch(os.path.basename(c[0]))]


def cmd_leave(a):
    d, me, can = state_dir(), caller(), os.path.realpath(a.can)
    code, lines = can_py("verify", a.can)
    if code:
        return 1, [f"NOT-VERIFIED {can}", *lines[1:]]
    if can not in map(os.path.realpath, shutdown_cans()):
        raise Refused(f"{can} is not an agent-level can made with the slug {SKILL}")
    with locked(d):
        rec = open_record(d)
        if CAN_NAME.fullmatch(os.path.basename(can)).group(1) < rec["id"]:
            raise Refused(f"{can} is older than this shutdown ({rec['id']}): can what you did since")
        live = add_live(rec)
        entry = rec["agents"].setdefault(me, {"state": ON})
        if entry["state"] == ON:
            entry["state"], rec["last_saved"] = SAVED, me
        entry.update(can=can, at=iso(now()))
        save(d, rec)
    others = missing(rec) or [x for x in [rec["last_saved"]] if x != me]
    if not others:
        return 0, ["LAST", f"next: {next_step(rec, me)}"]
    stops = live.get(me, ("", "user"))[1] == "user" or command("stop_command") is not None
    n = len(others)
    return 0, [f"LEFT {n}: {names(others)}",
               f"post to: {rec['post_to']}",
               f"message: {me.capitalize()} is saved and "
               f"{'shutting down' if stops else 'stays up, idle, until the power is off'}. "
               f"{n} agent{'' if n == 1 else 's'} left: {names(x.capitalize() for x in others)}.",
               "next: post the message, then: shutdown.py status --wait 540, and do what its next: line says"]


def cmd_stop(a):
    d, me = state_dir(), caller()
    rec = open_record(d)
    if rec["agents"].get(me, {}).get("state") != SAVED:
        raise Refused(f"{me} is not saved yet: leave first")
    if rec["last_saved"] == me:
        raise Refused(f"{me} finished last, so it stays up: shutdown.py status --wait 540")
    unit, scope, active = session(me)
    if active in ("inactive", "failed"):
        return 0, [f"NOT-RUNNING {unit}"]
    by_hand = services.hint("stop", unit, scope)
    argv = None if scope == "user" else command("stop_command", unit)
    if scope == "system" and argv is None:
        return 5, [person(f"cannot stop {unit}", "no service.stop_command", by_hand)]
    if a.dry_run:
        return 0, [f"WOULD-RUN {shlex.join(argv) if argv else by_hand}"]
    if argv:
        why = run(argv)
    else:
        try:
            why = services.stop(unit, scope=scope)
        except EnvironmentFault as e:
            why = str(e)
    if why:
        return 5, [person(f"cannot stop {unit}", why, by_hand)]
    return 0, [f"STOPPING {unit}"]


def cmd_ask(a):
    d, me = state_dir(), caller()
    with locked(d):
        rec = open_record(d)
        add_live(rec)
        if rec["last_saved"] != me:
            raise Refused(f"only the agent that finished last asks: {rec['last_saved'] or 'nobody is saved yet'}")
        if not late(rec):
            raise Refused(f"nothing to ask: not saved: {names(missing(rec))}, deadline {rec['deadline']}")
        rec["question"] = {"asked_by": me, "asked_at": iso(now()), "missing": missing(rec)}
        save(d, rec)
    who = names(x.capitalize() for x in missing(rec))
    return 0, [f"ASK {names(missing(rec))}",
               f"post to: {rec['post_to']}, addressed to {rec['requester']}",
               f"message: Not saved by the deadline: {who}. The machine stays on until you answer. Say \"power off "
               f"anyway\" to turn it off now and lose what {who} did not save, or \"cancel\" to keep it on and "
               "bring the others back.",
               "next: post the message, then: shutdown.py status --wait 540, and do what its next: line says"]


def cmd_power_off(a):
    d, me, argv = state_dir(), caller(), command("power_off_command")
    by_hand = PERSON_POWER_OFF[services.backend()]
    until = time.monotonic() + a.wait
    who = a.anyway_by and admin("--anyway-by", a.anyway_by)

    def saved():
        lost = given_up(rec)
        return (f"Not saved: {names(x.capitalize() for x in lost)}, and I go on without as "
                f"{rec['override']['name']} said; everyone else is saved") if lost else "Everyone is saved"

    def cannot(why):
        return 5, [person("cannot power the machine off", why, by_hand), f"post to: {rec['post_to']}",
                   f"message: I'm the last agent. {saved()}. I cannot power the machine off. Please run: {by_hand}"]
    while True:
        with locked(d):
            rec = open_record(d)
            live = add_live(rec)
            if rec["last_saved"] != me:
                raise Refused(f"{me} is not the agent that finished last")
            if a.anyway_by and missing(rec):
                named = (rec["question"] or {}).get("missing", [])
                if not late(rec) or not set(missing(rec)) <= set(named):
                    raise Refused(f"no question past the deadline named {names(missing(rec))} (it named "
                                  f"{names(named)}): shutdown.py ask first")
                rec["override"] = {"said_by": a.anyway_by, "name": who, "recorded_by": me, "recorded_at": iso(now()),
                                   "without": sorted(given_up(rec) + missing(rec))}
                if not a.dry_run:
                    save(d, rec)
            unsaved = missing(rec)
            up = [x for x in live if x != me and x not in given_up(rec)]
            if not unsaved and argv is None:
                return cannot("no service.power_off_command")
            if not unsaved and not up:
                if a.dry_run:
                    return 0, [f"WOULD-RUN {shlex.join(argv)}", f"post to: {rec['post_to']}",
                               f"message: I'm the last agent. {saved()}. I'm powering off the machine now. "
                               "When my session disconnects, the power is off.",
                               "next: post the message, then the same command without --dry-run"]
                rec["powering_off_at"] = iso(now())
                save(d, rec)
                why = run(argv)
                if why is None:
                    return 0, ["POWERING-OFF: end the turn and keep the session; the machine ends it"]
                rec["powering_off_at"] = None
                save(d, rec)
                return cannot(why)
        if time.monotonic() >= until:
            return 4, [f"NOT-ALL-OUT after {a.wait} s; nothing was powered off",
                       f"not saved: {names(unsaved)}", f"still running: {names(up)}",
                       f"next: {next_step(rec, me)}"]
        time.sleep(POLL_SECS)


def cmd_cancel(a):
    admin("--by", a.by)
    d, me = state_dir(), caller()
    with locked(d):
        rec = load(d)
        if not is_open(rec):
            return 1, ["NONE: no fleet shutdown is open"]
        gone = {x: session(x) for x, e in sorted(rec["agents"].items()) if e["state"] == SAVED and x != me}
        close(d, rec, f"cancelled by {a.by}")
    out = [f"CANCELLED {rec['id']}"]
    if rec["powering_off_at"]:
        out.append(f"the power-off command already ran at {rec['powering_off_at']}: the machine may still go off")
    return 0, out + [f"{x} is {active}; start it: {services.hint('start', unit, scope or 'system')}"
                     for x, (unit, scope, active) in gone.items()]


def cmd_back(a):
    d, me, out = state_dir(), caller(), []
    with locked(d):
        rec = load(d)
        if rec and not is_open(rec):
            close(d, rec, "ended by a reboot")
            out, rec = [f"CLOSED {rec['id']}: the machine has booted since"], None
    if rec:
        return 1, [f"OPEN {rec['id']}: a fleet shutdown is under way; take no work and restore nothing",
                   f"next: {next_step(rec, me)}"]
    return 0, (out or ["NONE: no fleet shutdown is open"]) + [f"RESTORE {c}" for c in shutdown_cans()]


# ------------------------------------------------------------------ CLI

def parser():
    p = argparse.ArgumentParser(prog="shutdown.py", description="Shut the fleet down (see the header).")
    sub = p.add_subparsers(dest="mode", required=True)

    def mode(name, fn):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        return s
    s = mode("start", cmd_start)
    s.add_argument("--requester", required=True, help="the chat id of the person who asked")
    s.add_argument("--post-to", required=True, help="the address every agent posts its line to")
    s.add_argument("--deadline-minutes", type=int, default=15)
    mode("status", cmd_status).add_argument("--wait", type=int, default=0, metavar="SECS",
                                            help="return when there is something for you to do, or after SECS")
    mode("leave", cmd_leave).add_argument("--can", required=True, help="your agent-level can")
    mode("stop", cmd_stop).add_argument("--dry-run", action="store_true")
    mode("ask", cmd_ask)
    s = mode("power-off", cmd_power_off)
    s.add_argument("--anyway-by", metavar="CHAT-ID",
                   help="who answered `ask` with: power off anyway, without the agents it named")
    s.add_argument("--wait", type=int, default=300, metavar="SECS", help="how long the other sessions may take to end")
    s.add_argument("--dry-run", action="store_true")
    mode("cancel", cmd_cancel).add_argument("--by", required=True, metavar="CHAT-ID", help="who said to cancel")
    mode("back", cmd_back)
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

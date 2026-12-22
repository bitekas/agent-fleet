"""One host-wide record a skill keeps for every agent, and what such a skill needs beside it.

A skill that acts for the whole host, as fleet-shutdown does, keeps ONE open
record, <claims_dir>/<skill>/open.json, and one line per ended record in
closed.jsonl beside it. A script holds locked(d) around every read that a write
follows, and gives load() the check that knows its record's fields.

What holds it up:

  * ONE LOCK, ONE CLAIMS DIRECTORY, ONE TEMPORARY-FILE WRITER: claim.py's
    (chat-transport). A second copy of any of them is a second lock, and two agents
    that hold different locks both win.
  * EVERY WRITE IS A TEMPORARY FILE, THEN os.replace(): an agent killed while
    writing leaves the record as it was, and asking again gives the same answer.
  * THE CALLER IS THE HOME CLAUDE_CONFIG_DIR NAMES, never an argument, so no agent
    can write as another.
  * A RECORD THAT CANNOT BE READ IS NO VERDICT, never "nothing is open".
  * ONLY A FLEET ADMIN'S CHAT ID PASSES admin() (`fleet_admins` in the manifest). An
    empty list refuses: nobody named is nobody allowed.
"""

import importlib.util
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from . import EnvironmentFault, Refused, manifest, paths, services

RECORD = "open.json"
CLOSED = "closed.jsonl"
COMMAND_SECS = 120


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def now():
    return datetime.now(timezone.utc)


def caller():
    """The name of the agent running this."""
    return paths.agent_home().name


# ------------------------------------------------------------------ the record

def claim_module():
    spec = importlib.util.spec_from_file_location(
        "fleet_claim", paths.fleet_root() / ".claude/skills/chat-transport/claim.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def state_dir(skill):
    """The skill's own directory in the claims directory, made when it is not there."""
    claim = claim_module()
    d = Path(claim.require_dir(claim.configured_dir())) / skill
    d.mkdir(mode=0o700, exist_ok=True)
    return d


def locked(d):
    return claim_module()._DirLock(str(d))


def load(d, check):
    """The open record, or None. `check(rec)` reads every field the skill relies on;
    a ValueError, KeyError, TypeError or AttributeError out of it says the file is
    not such a record."""
    try:
        rec = json.loads((d / RECORD).read_text(encoding="utf-8"))
        check(rec)
        return rec
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise EnvironmentFault(f"{d / RECORD} is not a {d.name} record ({type(e).__name__}: {e}); "
                               "read it, then move it away by hand") from None


def save(d, rec):
    tmp = claim_module()._write_tmp(str(d), RECORD, caller(), json.dumps(rec, indent=1).encode())
    os.replace(tmp, d / RECORD)


def close(d, rec, outcome):
    """End the record: one line in closed.jsonl, then the record and any temporary
    file a killed writer left go. Called under the lock."""
    with open(d / CLOSED, "a", encoding="utf-8") as f:
        f.write(json.dumps({**rec, "outcome": outcome, "closed_by": caller(), "closed_at": iso(now())}) + "\n")
    (d / RECORD).unlink()
    for tmp in d.glob(f".{RECORD}.*.tmp"):
        tmp.unlink(missing_ok=True)


def boot():
    """This boot's id, which a record carries so that one from another boot is told apart."""
    b = services.boot_id()
    if not b:
        raise EnvironmentFault("this boot's id cannot be read, so an open record cannot be told from one "
                               "a reboot ended")
    return b


# ------------------------------------------------------------ people and commands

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


def run(argv):
    """Run it; why it failed, or None. In a session of its own, so a sudo that
    wants a password fails at once instead of waiting at the agent's terminal."""
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=COMMAND_SECS, start_new_session=True)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"{type(e).__name__}: {e}"
    return None if p.returncode == 0 else f"exit {p.returncode}: {(p.stderr or p.stdout).strip()[-300:]}"


def person(what, why, command_line):
    """The line for what no agent can do here."""
    return f"PERSON: {what}: {why}. A person runs: {command_line}"


def by_hand(verb, units):
    """The command line a person runs to `verb` every (unit, scope) of `units`."""
    if services.backend() == "launchd":
        return "; ".join(services.hint(verb, unit, scope) for unit, scope in units)
    return "; ".join(services.hint(verb, " ".join(u for u, s in units if s == scope), scope)
                     for scope in dict.fromkeys(s for _, s in units))

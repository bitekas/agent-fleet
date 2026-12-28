#!/usr/bin/env python3
"""Is this person working now, and until when? One answer for every agent.

    availability.py check <person> [--at <ISO with zone>]
    availability.py worked <person> --from <ISO with zone> --until <ISO with zone>
    availability.py validate
    availability.py absence add <person> --from <d> --until <d|open> --kind <kind> --source <address> [--note <text>]
    availability.py absence end <id> --at <d|now> --source <address>
    availability.py absence remove <id> --source <address>
    availability.py absence list [<person>]
    availability.py presence set <person> --question <address>
    availability.py presence clear <person> --source <address>

What each mode prints, line by line, is SKILL.md's "The script" section: the
contract an agent reads. This header holds what the CODE must keep true, and why,
so a later edit that looks like a simplification can see what it would break.

EXIT CODES. 0 an answer (WORKING, VALID, ADDED, MARKED ...); 1 OFF, and only ever
with its `OFF ` line; 2 refusing, nothing written; 3 NO VERDICT, nothing judged.
EVERY unexpected exception is mapped to 3 in main(): Python's own status for an
uncaught exception is 1, which is this script's OFF, and an OFF read from a crash
makes an agent can a task on a person who is at work. main() also refuses to emit
a 1 whose lines are not OFF lines, and a result line that cannot be written is a
3. Do not narrow main()'s catch. Exit 1 with no OFF line can still come from a
script that does not run at all (a SyntaxError in a mid-merge copy), which is why
SKILL.md tells every caller to read it as 3. Every line goes to stdout.

ONE FUNCTION DECIDES WHOSE HOURS APPLY: resolve_person(). A name or a chat id
that matches no row is a person on the install's default hours (`default_hours`),
keyed by what was given; a later ruling about default hours is an edit there and
nowhere else. A name matches a row when their slugs are equal, so two spellings
with one slug are one person and case-insensitive equality is the special case of
it; a chat id matches a row that lists it, exactly.

A PERSON HAS A SET OF KEYS (Person.keys, from key_of()): a row person's name slug
first, then one chat_key() per chat id in their row; a default-hours person the
one key of what was given. Marks and absences are WRITTEN under the first key and
FOUND under any of them. That is what makes a row added later replace the default
hours with nothing to migrate even for a person first known by a chat id: the
row lists that chat id, so the mark and absences keyed by it are still theirs.
NO TWO PEOPLE THE SCRIPT TELLS APART MAY HAVE KEYS THAT DIFFER ONLY IN CASE: a
key names a mark file, and a case-insensitive filesystem (macOS by default)
opens one person's mark for the other. So a chat id is one person whatever its
case (transports issue ids that never differ only in case) and its key is
lowercased; its `:` becomes `.`, which no transport ([a-z][a-z0-9-]*) and no
name's key holds, so a chat id's key is never another chat id's or a name's;
and every other character outside [a-z0-9.-] is escaped, not folded the way
slug() folds `/`, `_` and a leading `-`, which made `telegram:-100123` and
`telegram:100123` one key. A name's key is casefolded NFKC, so it is lowercase
too.

A USER ID TYPED WITHOUT ITS TRANSPORT IS NO VERDICT (World.typed_person). A
value with no `:` is a name, so `U0ABC` for the chat id `slack:U0ABC` matched no
row, answered from the default hours while the person's row lists the chat id,
and keyed a mark or an absence apart from it. Every mode refuses, as a 3 naming
the chat id to pass, a typed value with no `:` equal in any case to the user id
of a chat id in the hours table, or, matching no row, fitting the user-id shape
(`ids.user`) of a transport the install enables. The shapes are the descriptors'
own and case-sensitive, so a name is refused only when it looks exactly like an
id (`UNKNOWN1` against slack's). Only TYPED values are checked: a stored entry or
mark written under such a value still resolves, so it can be listed and removed.

A DEFECT BLOCKS ONLY WHAT IT COULD CONCERN. The hours table and the absences
file are read into good items, bad items and structural faults (read_table,
read_absences). A structural fault (no readable file, no table, no header or
separator, not {"absences": [...]}) is a 3 for every lookup. A bad row is a 3
only for a lookup it could concern (World.person): a name with its Person key,
a chat id equal to a whole id of its Chat ids cell, or anyone when it has no
Person. A bad entry is a 3 only for the person it names (World.absences_of), or
anyone when it names nobody readable. Every other lookup answers: one person's typo is not a fleet
outage. Writes keep a bad entry exactly as read (write_absences), and `remove
<id>` deletes one, the writer's repair; a tombstone of it would stay malformed.

THE TIME MODEL. A row's ranges are wall-clock times in its zone. Each range on
each working local date maps to the UTC interval [resolve(start), resolve(end)),
where resolve(wall) is the FIRST instant at which the local clock reads at least
`wall`: a wall time that occurs twice (the hour repeated when clocks go back) is
its first occurrence, and one that never occurs (the hour skipped when clocks go
forward) is the moment the clock jumps past it. So a range wholly inside a skipped
hour is empty, and nobody re-enters their hours in a repeated one. Intervals that
touch or overlap are one span. No offset is ever computed by hand: an offset taken
at one instant and applied to another is right until the next daylight-saving
change, and availability.test.py's DST cases are the measurement that catches it.

THE SEARCH. `until` is searched 366 days ahead of the instant judged (HORIZON). A
span reaching past the horizon has no end: that is the person whose hours never
end (`mon-sun`, `00:00-24:00`), printed `open`. Every week with a single minute off
ends its spans within seven days, so no ordinary person comes near the horizon.

PRECEDENCE of the OFF reasons: an absence, then outside hours, then a mark. A mark
can only turn a WORKING into an OFF, so a mark never keeps a person "reachable"
outside the hours their row states, even when their row was written after it.

MARKS: `<claims_dir>/presence/<slug>.json`, any agent writes them, through this
script only. Every presence write (set and clear) holds an flock on
`presence/.lock` for its whole read-decide-write, and the mark is published by an
O_EXCL temp file, fsynced, then os.replace(). The LOCK is what keeps the first of
two simultaneous sets: os.replace() alone lets both setters read "no mark" and
both write, and the second overwrites the first's set_by, which is the agent whose
hourly reminder must still reach the person. The TEMP-THEN-REPLACE is what keeps
a reader (check takes no lock) from ever seeing a torn file. THE CLOCK of a
presence write is read INSIDE that lock, never before it: a writer that waited
on the lock with an earlier reading judges a mark written while it waited as
"not yet live" (its since is after the reading), so a second set overwrote the
first setter and a clear missed a standing mark. Every presence write
also deletes the marks that are past their `ends` (sweep_expired), so the next
working day starts unmarked and the directory does not grow. A mark with no
`ends` (set while the person's hours never ended) lives only while their CURRENT
hours, row or default, still never end; once those hours have an end it has
lapsed exactly like a mark past its `ends`. Without that, a person who stated
bounded hours after being marked stayed OFF at every hour of every day until an
agent happened to clear them. The directory is a
child of the claims directory, which claim.py's prune never recurses into: it
deletes only regular files at the top level whose names are claim names.

THE CLAIMS DIRECTORY is resolved by chat-transport's claim.py (configured_dir,
then require_dir), loaded from this fleet tree, and never by reading host.json
here. claim.py's own takes and prunes, and slack-communication's
installation/check, resolve it through those same two functions, so all three
name one directory by construction. A second parser is a second answer: claim.py
normalises the path lexically, so for a claims_dir of `<link>/../claims` it names
the directory beside the link, while the unnormalised path reaches the one beside
the link's TARGET; an expansion claim.py does not make (`$VAR`) names a third.
Marks written in a directory nobody else resolves are outside the prune's rule
that spares them and outside every check of the directory, with nothing red.
claim.py's Fault keeps its message and is this script's 3; a claim.py that does
not load is a 3 too, never a fall-back to reading host.json here. Removing the
delegation reds ClaimsDir.test_resolves_the_directory_claim_py_resolves.

THE ABSENCES FILE: written only by the agent named in `absences.writer`, under an
exclusive flock of `<file>.lock` for the whole read-modify-write, through a temp
file then os.replace(). EVERY WRITE IS KEYED BY ITS SOURCE, the address of the
post that asked for it, because the writer re-reads its channel after downtime
and replays every post it finds, in any order, any number of times:
  - `add` is UNCHANGED when an entry of this person (by any of their keys) has
    the same source and was added with the same --from, --until and --kind, AS
    TYPED, whether that entry is live, ended or removed. The typed strings are
    kept on the entry (`from_as_typed`, `until_as_typed`; `kind` is never
    changed): the stored instants are not the key, because `end` changes
    `until`, and a date re-resolved in the person's CURRENT zone moves when their
    row changes zone or a person with no row gains one, which made an identical
    replay a new absence and revived an ended one. The person is in the key
    because one post may announce several people; the arguments are, because a
    post EDITED to new dates or kind keeps its address and is a new absence (the
    writer removes the old entry with the same source).
  - `end` from a source already in the entry's `ended_by` (every end's source,
    in order) is UNCHANGED, so a replayed stale end never undoes a later
    correction; an end from a new source applies, and is appended.
  - `remove` keeps the entry as a TOMBSTONE (`removed_at`, `removed_by`) that
    check and list ignore and that a replayed add still matches; a second remove
    is UNCHANGED.
Each write drops entries 30 days after they stop mattering: a tombstone 30 days
after its removal, any other entry 30 days after its `until`; an open one never.
That is also how long a replay of their posts stays UNCHANGED.

Stdlib only, plus the fleet's own lib/ (fleetlib) for the install context, the
host settings and the caller's name. Run from any working directory.
"""
from __future__ import annotations

import argparse
import contextlib
import errno
import fcntl
import importlib.util
import json
import os
import re
import secrets
import stat
import sys
import time
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time as wall_time, timedelta, timezone
from pathlib import Path
from typing import Optional

# realpath, never abspath: through an agent's personal skill link abspath names
# the link, and three parents above the link is not the fleet tree.
HERE = Path(os.path.realpath(__file__)).parent
FLEET_ROOT = HERE.parents[2]
SKILL = "availability"
# chat-transport's claim helper, a sibling skill in the same fleet tree: the ONE
# resolver of the claims directory (see THE CLAIMS DIRECTORY in the header).
CLAIM_PY = HERE.parent / "chat-transport" / "claim.py"
EXAMPLE_CONFIG = HERE / "config.example.json"

UTC = timezone.utc
HORIZON = timedelta(days=366)
DROP_AFTER = timedelta(days=30)
LOCK_WAIT_SECS = 30.0
MAX_MARK_BYTES = 64 * 1024
DEFAULT_SUFFIX = " [default hours]"
KINDS = ("vacation", "sick", "holiday", "time-off", "other")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
HEADER = ("Person", "Chat ids", "Time zone", "Days", "Hours")
ENTRY_KEYS = ("id", "person", "kind", "from", "until", "source", "note")
# Written on every entry; read as absent = never ended, never removed.
ENTRY_HISTORY = {"ended_by": [], "removed_at": None, "removed_by": None}
# Written on every entry by `add`: its --from and --until exactly as typed, the
# replay key with the source, the person and the kind (see the header). Read as
# absent = the stored `from`, and the stored `until` or `open`.
TYPED = ("from_as_typed", "until_as_typed")
MARK_KEYS = ("person", "since", "set_by", "question", "ends")

# The chat-transport address grammar (/chat-transport "Address grammar"), shape
# only: `session`, <transport>:<channel|dm>:<conversation>[:<thread>], and the
# two legacy one-colon forms. The ids are not checked against a descriptor here.
ADDRESS = re.compile(r"session|[a-z][a-z0-9-]*:(?:channel|dm):[^\s:]+(?::[^\s:]+)?|(?:slack|dm):[^\s:]+")
CHAT_ID = re.compile(r"[a-z][a-z0-9-]*:[^\s,:|]+")
RANGE = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])-(?:([01][0-9]|2[0-3]):([0-5][0-9])|(24):00)")
DATE_ONLY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
LOCAL_MINUTE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}")
FENCE = re.compile(r"(`{3,}|~{3,})")
TEMP_NAME = re.compile(r"\..+\.[0-9]+\.[0-9a-f]{12}\.tmp")


class Answer(Exception):
    """An outcome that is not a result line: a refusal (2) or no verdict (3).
    `person` is the person the line is about, when one was resolved."""
    code = 3

    def __init__(self, *messages, person=None):
        super().__init__(*messages)
        self.messages = list(messages)
        self.person = person


class Refused(Answer):
    code = 2


class Fault(Answer):
    code = 3


@contextlib.contextmanager
def about(person):
    """Tag a refusal or fault raised inside with the person it is about, so its
    line carries that person's ` [default hours]` suffix."""
    try:
        yield
    except Answer as e:
        if e.person is None:
            e.person = person
        raise


# --- fleetlib -------------------------------------------------------------------

def fleetlib():
    """The fleet's lib/, imported late so that a broken lib is a 3, never a
    traceback's 1."""
    lib = str(FLEET_ROOT / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    import fleetlib as fl  # noqa: PLC0415
    from fleetlib import configkeys, expand, paths  # noqa: F401,PLC0415
    return fl


def caller():
    """The calling agent's name: its home directory's name (/agent section 3)."""
    fl = fleetlib()
    try:
        return fl.paths.agent_home().name
    except fl.FleetError as e:
        raise Fault(f"the calling agent cannot be named: {e}")


def claim_module():
    """chat-transport's claim.py, loaded from this fleet tree."""
    try:
        spec = importlib.util.spec_from_file_location("fleet_claim", CLAIM_PY)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception as e:  # noqa: BLE001 - any load failure is the same 3
        raise Fault(f"claim.py does not load from {CLAIM_PY} ({type(e).__name__}: {e})")
    return mod


def claims_dir():
    """The host-wide claims directory, as claim.py resolves it: `claims_dir` from
    the host settings, which must already exist (`fleet install` creates it; a
    mis-pointed path that resolved into a fresh directory would split the marks
    into two places). claim.py's Fault becomes this script's, message kept."""
    claim = claim_module()
    try:
        return Path(claim.require_dir(claim.configured_dir()))
    except claim.Fault as e:
        raise Fault(str(e))


# --- time ------------------------------------------------------------------------

def clock():
    """The real clock, to the second. The one seam the tests patch: a presence
    write reads it again INSIDE its lock (see THE CLOCK in the header)."""
    return datetime.now(UTC).replace(microsecond=0)


def iso(t):
    """ISO 8601 UTC, minute precision unless the instant carries seconds."""
    if t is None:
        return None
    t = t.astimezone(UTC)
    return t.strftime("%Y-%m-%dT%H:%MZ" if not (t.second or t.microsecond) else "%Y-%m-%dT%H:%M:%SZ")


def parse_iso(text):
    """An ISO 8601 time WITH a zone, as an aware UTC datetime; ValueError else."""
    if not isinstance(text, str):
        raise ValueError(f"{text!r} is not a time")
    t = datetime.fromisoformat(text)
    if t.tzinfo is None:
        raise ValueError(f"{text!r} carries no zone")
    return t.astimezone(UTC)


def resolve_wall(wall, tz):
    """The first instant at which the clock in `tz` reads at least `wall` (naive).

    An existing wall time: its instant; one that occurs twice: the earlier.
    One that never occurs (inside a skipped hour): the moment the clock jumps
    past it, found by bisection between the two readings PEP 495 offers.
    """
    a = wall.replace(tzinfo=tz, fold=0).astimezone(UTC)
    b = wall.replace(tzinfo=tz, fold=1).astimezone(UTC)
    lo, hi = (a, b) if a <= b else (b, a)
    if lo.astimezone(tz).replace(tzinfo=None) == wall:
        return lo
    lo_s, hi_s = int(lo.timestamp()), int(hi.timestamp())
    while hi_s - lo_s > 1:
        mid = (lo_s + hi_s) // 2
        if datetime.fromtimestamp(mid, tz).replace(tzinfo=None) >= wall:
            hi_s = mid
        else:
            lo_s = mid
    return datetime.fromtimestamp(hi_s, UTC)


# --- hours -----------------------------------------------------------------------

@dataclass(frozen=True)
class Hours:
    zone: str
    tz: object
    days: frozenset
    ranges: tuple  # ((start minute, end minute), ...); end < start runs past midnight; 1440 is 24:00


def parse_zone(text):
    from zoneinfo import ZoneInfo  # noqa: PLC0415
    text = (text or "").strip()
    if not text:
        raise ValueError("no time zone")
    try:
        return text, ZoneInfo(text)
    except Exception:  # noqa: BLE001 - ZoneInfoNotFoundError, ValueError, IsADirectoryError ...
        raise ValueError(f"time zone {text!r} is not an IANA zone this machine knows")


def parse_days(text):
    """`mon-fri`, `sun-thu` (a range wraps the week), `mon,wed,fri`, or a comma list
    mixing days and ranges."""
    out = set()
    items = [p.strip().lower() for p in (text or "").split(",")]
    if not any(items):
        raise ValueError("no days")
    for item in items:
        a, sep, b = item.partition("-")
        if a not in DAYS or (sep and b not in DAYS):
            raise ValueError(f"days {text!r}: {item!r} is not a day (mon..sun) or a range of two")
        i, j = DAYS.index(a), DAYS.index(b) if sep else DAYS.index(a)
        while True:
            out.add(i)
            if i == j:
                break
            i = (i + 1) % 7
    return frozenset(out)


def parse_ranges(text):
    """`HH:MM-HH:MM`, comma-separated. 24:00 only as an end; an end equal to its
    start is refused, because it reads as both an empty range and a whole day."""
    out = []
    items = [p.strip() for p in (text or "").split(",")]
    if not any(items):
        raise ValueError("no hours")
    for item in items:
        m = RANGE.fullmatch(item)
        if not m:
            raise ValueError(f"hours {text!r}: {item!r} is not HH:MM-HH:MM (24:00 only as an end)")
        start = int(m.group(1)) * 60 + int(m.group(2))
        end = 1440 if m.group(5) else int(m.group(3)) * 60 + int(m.group(4))
        if end == start:
            raise ValueError(f"hours {text!r}: {item!r} ends where it starts, which is ambiguous "
                             f"(an empty range or a whole day); a whole day is 00:00-24:00")
        out.append((start, end))
    return tuple(out)


def parse_hours(zone, days, hours, where, findings):
    """An Hours, or None with one finding per faulty field appended."""
    got = {}
    for name, fn, value in (("zone", parse_zone, zone), ("days", parse_days, days),
                            ("ranges", parse_ranges, hours)):
        try:
            got[name] = fn(value)
        except ValueError as e:
            findings.append(f"{where}: {e}")
    if len(got) < 3:
        return None
    return Hours(got["zone"][0], got["zone"][1], got["days"], got["ranges"])


def spans(hours, lo, hi):
    """The working spans, merged, that intersect [lo - 2 days, hi + 1 day]."""
    tz = hours.tz
    d = lo.astimezone(tz).date() - timedelta(days=2)
    last = hi.astimezone(tz).date() + timedelta(days=1)
    out = []
    while d <= last:
        if d.weekday() in hours.days:
            base = datetime.combine(d, wall_time())
            for s, e in hours.ranges:
                start = resolve_wall(base + timedelta(minutes=s), tz)
                end_base = base if e > s else base + timedelta(days=1)
                end = resolve_wall(end_base + timedelta(minutes=e), tz)
                if end > start:
                    out.append((start, end))
        d += timedelta(days=1)
    out.sort()
    merged = []
    for s, e in out:
        if merged and s <= merged[-1][1]:
            if e > merged[-1][1]:
                merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))
    return merged


def hours_endless(hours, t):
    """Whether `hours` never end from `t`: the span holding `t` reaches the horizon."""
    span = span_at(spans(hours, t, t + HORIZON), t)
    return span is not None and span[1] >= t + HORIZON


def span_at(sp, t):
    for s, e in sp:
        if s <= t < e:
            return (s, e)
    return None


# --- people ----------------------------------------------------------------------

def slug(name):
    """A person's key: NFKC, casefolded, every run of other than letters and
    digits one hyphen, no hyphen at either end. `Ada Example` -> `ada-example`."""
    s = unicodedata.normalize("NFKC", name or "").casefold()
    return re.sub(r"[\W_]+", "-", s).strip("-")


def chat_key(chat_id):
    """A chat id's key (see the header): lowercased, the transport's `:` made `.`,
    and every other character outside [a-z0-9.-] written as `_` and its UTF-8
    bytes in hex, so ids that differ in sign or punctuation never share a key, no
    key differs from another only in case, and no key can name a path.
    `slack:U0ABC` -> `slack.u0abc`."""
    transport, user = chat_id.lower().split(":", 1)
    return transport + "." + re.sub(r"[^a-z0-9.-]", lambda m: "_" + m.group().encode("utf-8").hex(), user)


def key_of(text):
    """The key of whatever names a person in a stored entry or mark: a chat id (it
    holds `:`) or a name. The one place the two key forms are told apart."""
    return chat_key(text) if ":" in text else slug(text)


@dataclass(frozen=True)
class Row:
    person: str
    key: str
    chat_ids: tuple
    hours: Hours
    line: int


@dataclass(frozen=True)
class Person:
    name: str
    key: str  # the key marks and absences are written under: keys[0]
    hours: Hours
    default: bool
    keys: tuple  # every key their marks and absences are found under
    chat_ids: tuple = ()  # the chat ids they are known by


def row_person(r):
    return Person(r.person, r.key, r.hours, False, tuple(dict.fromkeys((r.key, *map(chat_key, r.chat_ids)))),
                  r.chat_ids)


def resolve_person(arg, rows, default_hours):
    """THE ONE PLACE that decides which hours apply to a person (see the header).

    An argument holding `:` is a chat id, matched by key (case ignored) against
    every row's Chat ids; anything else is a name, matched by slug. Either, matching no row,
    is a person on the default hours keyed by what was given."""
    arg = (arg or "").strip()
    if ":" in arg:
        if not CHAT_ID.fullmatch(arg):
            raise Refused(f"{arg!r} is not a chat id (<transport>:<user id>) and a name cannot hold ':'")
        key = chat_key(arg)
        hits = [r for r in rows if key in map(chat_key, r.chat_ids)]
        what = f"the chat id {arg}"
    else:
        key = slug(arg)
        if not key:
            raise Refused(f"{arg!r} is not a person: it has no letter or digit to key them by")
        hits = [r for r in rows if r.key == key]
        what = f"the name {arg!r}"
    if len(hits) > 1:
        raise Refused(f"{what} matches {len(hits)} rows of the hours table "
                      f"(lines {', '.join(str(r.line) for r in hits)})")
    if hits:
        return row_person(hits[0])
    if len(key.encode("utf-8")) > 120:
        raise Refused(f"{arg[:40]!r}... is too long to key a person by")
    return Person(arg, key, default_hours, True, (key,), (arg,) if ":" in arg else ())


# --- the three data sources ------------------------------------------------------

@dataclass
class Config:
    path: Path
    hours_file: Path
    absences_file: Path
    writer: str
    default_hours: Hours
    announcements: str


def read_config():
    """(Config or None, findings)."""
    fl = fleetlib()
    try:
        path = fl.paths.skill_context(SKILL) / "config.json"
    except fl.FleetError as e:
        return None, [f"no install context for {SKILL}: {e}"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, [f"no {path}: copy config.example.json there and fill it in (installation/INSTRUCTION.md)"]
    except (OSError, ValueError) as e:
        return None, [f"{path} cannot be read as JSON ({type(e).__name__}: {e})"]
    if not isinstance(data, dict):
        return None, [f"{path} is not a JSON object"]
    findings = []
    try:
        example = json.loads(EXAMPLE_CONFIG.read_text(encoding="utf-8"))
        missing, unknown = fl.configkeys.compare(example, data)
    except (OSError, ValueError, fl.FleetError) as e:
        return None, [f"{EXAMPLE_CONFIG} cannot be read as the key set ({type(e).__name__}: {e})"]
    findings += [f"{path} has no `{k}`" for k in missing]
    findings += [f"{path} has `{k}`, which config.example.json does not" for k in unknown]
    if findings:
        return None, findings

    def get(*keys):
        v = data
        for k in keys:
            v = v[k]
        return v

    def file_key(*keys):
        raw = get(*keys)
        where = ".".join(keys)
        if not isinstance(raw, str) or not raw:
            findings.append(f"{path}: `{where}` is not a path")
            return None
        p = Path(fl.expand.value(raw))
        if not p.is_absolute():
            findings.append(f"{path}: `{where}` is {raw!r}, which is not an absolute path after expansion")
            return None
        return p

    hours_file = file_key("hours", "file")
    absences_file = file_key("absences", "file")
    writer = get("absences", "writer")
    if not isinstance(writer, str) or not fl.paths.AGENT_NAME.fullmatch(writer):
        findings.append(f"{path}: `absences.writer` is {writer!r}, which is not an agent name")
    dh = get("default_hours")
    default = parse_hours(dh.get("time_zone"), dh.get("days"), dh.get("hours"),
                          f"{path}: `default_hours`", findings) \
        if all(isinstance(dh.get(k), str) for k in ("time_zone", "days", "hours")) else None
    if default is None and not any("`default_hours`" in f for f in findings):
        findings.append(f"{path}: `default_hours` needs the strings time_zone, days and hours")
    address = get("announcements", "address")
    if not isinstance(address, str) or not ADDRESS.fullmatch(address):
        findings.append(f"{path}: `announcements.address` is {address!r}, which is not an address "
                        f"(/chat-transport)")
    if findings:
        return None, findings
    return Config(path, hours_file, absences_file, writer, default, address), []


def cells(line):
    s = line.strip()
    if len(s) < 2 or not (s.startswith("|") and s.endswith("|")):
        return None
    return tuple(c.strip() for c in s[1:-1].split("|"))


@dataclass(frozen=True)
class BadRow:
    """A table row that does not parse, and what it could concern: lookups of a
    name with its Person key, and of a chat id equal to a whole id of its Chat
    ids cell. key None (no Person to read) concerns every lookup."""
    key: Optional[str]
    chat_ids: tuple  # the Chat ids cell split on commas, whole ids only
    findings: tuple


def split_ids(cell):
    """The ids of a Chat ids cell, whole and in order; `-` or empty is none."""
    if not cell or cell == "-":
        return ()
    return tuple(dict.fromkeys(x.strip() for x in cell.split(",")))


def read_table(path):
    """(rows, bad rows, structural findings): the first table outside a code
    block (fenced, or indented four spaces) whose header is exactly HEADER; it
    runs to the first blank line. A structural finding (no readable file, no
    table, no separator) concerns everyone; a bad row only its own person."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return [], [], [f"no hours file {path}: create it with the table header (installation/INSTRUCTION.md)"]
    except (OSError, UnicodeDecodeError) as e:
        return [], [], [f"the hours file {path} cannot be read ({type(e).__name__}: {e})"]
    lines = text.splitlines()
    fence, at = None, None
    for i, line in enumerate(lines):
        m = FENCE.match(line.strip())
        if m:
            mark = m.group(1)
            if fence is None:
                fence = mark
            elif mark[0] == fence[0] and len(mark) >= len(fence):
                fence = None
            continue
        # Four leading spaces or a tab make an indented code block, not a table.
        if fence is None and not line.startswith(("    ", "\t")) and cells(line) == HEADER:
            at = i
            break
    if at is None:
        return [], [], [f"{path}: no table whose header is exactly | {' | '.join(HEADER)} |"]
    sep = cells(lines[at + 1]) if at + 1 < len(lines) else None
    if sep is None or len(sep) != len(HEADER) or not all(re.fullmatch(r":?-{3,}:?", c) for c in sep):
        return [], [], [f"{path}:{at + 2}: the line under the table header is not its |---| separator"]
    rows, bad = [], []
    i = at + 2
    while i < len(lines) and lines[i].strip():
        where = f"{path}:{i + 1}"
        c = cells(lines[i])
        if c is None or len(c) != len(HEADER):
            c = c or ()
            bad.append(BadRow(slug(c[0]) or None if c else None, split_ids(c[1] if len(c) > 1 else ""),
                              (f"{where}: not a table row of {len(HEADER)} cells between pipes",)))
            i += 1
            continue
        person, ids, zone, days, hours = c
        findings = []
        if not person or not slug(person):
            findings.append(f"{where}: no Person")
        elif ":" in person:
            findings.append(f"{where}: Person {person!r} holds ':', which reads as a chat id")
        chat = split_ids(ids)
        bad_ids = [x for x in chat if not CHAT_ID.fullmatch(x)]
        if bad_ids:
            findings.append(f"{where}: Chat ids {bad_ids!r} are not <transport>:<user id>")
        h = parse_hours(zone, days, hours, where, findings)
        if findings:
            bad.append(BadRow(slug(person) or None, chat, tuple(findings)))
        else:
            rows.append(Row(person, slug(person), chat, h, i + 1))
        i += 1
    return rows, bad, []


def table_consistency(rows):
    """Findings that make a person unresolvable without making the table unreadable:
    two rows with one key, one chat id in two rows. check refuses that person (2)."""
    findings = []
    seen, ids = {}, {}
    for r in rows:
        if r.key in seen:
            findings.append(f"hours table lines {seen[r.key]} and {r.line} are one person "
                            f"(key {r.key!r}); merge them")
        seen.setdefault(r.key, r.line)
        for c in r.chat_ids:
            if chat_key(c) in ids:
                findings.append(f"hours table lines {ids[chat_key(c)]} and {r.line} share the chat id {c}")
            ids.setdefault(chat_key(c), r.line)
    return findings


@dataclass(frozen=True)
class Absence:
    id: str
    key: str
    kind: str
    start: datetime
    end: Optional[datetime]
    raw: dict
    ended_by: tuple = ()
    removed_at: Optional[datetime] = None

    def added_as(self):
        """The add that wrote it: source, --from and --until as typed, --kind."""
        return self.raw["source"], self.raw["from_as_typed"], self.raw["until_as_typed"], self.kind


@dataclass(frozen=True)
class BadEntry:
    """An absence entry that does not parse, kept exactly as it is. It concerns
    the person it names (key), or everyone when no person can be read (key None);
    `id` is its id when readable, so `absence remove <id>` can delete it."""
    id: Optional[str]
    key: Optional[str]
    findings: tuple
    raw: object


def person_key(value):
    """The key of a stored `person` value, or None when it is not a name or a chat id."""
    if not isinstance(value, str) or (":" in value and not CHAT_ID.fullmatch(value)):
        return None
    return key_of(value) or None


def read_absences(path):
    """(entries in file order, each an Absence or a BadEntry; structural findings).
    A structural finding (no readable file, not {"absences": [...]}) concerns
    everyone; a bad entry only the person it names."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [], [f"no absences file {path}: create it holding {{\"absences\": []}} "
                    f"(installation/INSTRUCTION.md)"]
    except (OSError, ValueError) as e:
        return [], [f"the absences file {path} cannot be read as JSON ({type(e).__name__}: {e})"]
    if not isinstance(data, dict) or set(data) != {"absences"} or not isinstance(data["absences"], list):
        return [], [f"{path} is not {{\"absences\": [...]}}"]
    out, ids = [], set()
    for n, raw in enumerate(data["absences"]):
        where = f"{path}: absence {n + 1}"
        e = raw if isinstance(raw, dict) else {}
        rid = e.get("id") if isinstance(e.get("id"), str) and e.get("id") else None
        findings = []

        def bad():
            out.append(BadEntry(rid, person_key(e.get("person")), tuple(findings), raw))
        if not isinstance(raw, dict):
            findings.append(f"{where} is not an object")
            bad()
            continue
        optional = {**ENTRY_HISTORY, TYPED[0]: e.get("from"),
                    TYPED[1]: "open" if e.get("until") is None else e.get("until")}
        if not set(ENTRY_KEYS) <= set(e) <= set(ENTRY_KEYS) | set(optional):
            findings.append(f"{where} has keys {sorted(e)}, not {sorted(ENTRY_KEYS)} "
                            f"(and optionally {sorted(optional)})")
            bad()
            continue
        e = {**e, **{k: v for k, v in optional.items() if k not in e}}  # its own order, defaults after
        if not isinstance(e["ended_by"], list) or not all(isinstance(x, str) and ADDRESS.fullmatch(x)
                                                          for x in e["ended_by"]):
            findings.append(f"{where}: ended_by is not a list of addresses")
        removed_at = None
        if (e["removed_at"] is None) != (e["removed_by"] is None):
            findings.append(f"{where}: removed_at and removed_by are not both set or both null")
        elif e["removed_at"] is not None:
            try:
                removed_at = parse_iso(e["removed_at"])
            except ValueError as x:
                findings.append(f"{where}: removed_at: {x}")
            if not isinstance(e["removed_by"], str) or not ADDRESS.fullmatch(e["removed_by"]):
                findings.append(f"{where}: removed_by {e['removed_by']!r} is not an address")
        if rid is None or rid in ids:
            findings.append(f"{where}: id {e['id']!r} is empty, not a string or not unique")
        if person_key(e["person"]) is None:
            findings.append(f"{where}: person {e['person']!r} is not a name or a chat id")
        if e["kind"] not in KINDS:
            findings.append(f"{where}: kind {e['kind']!r} is not one of {', '.join(KINDS)}")
        if not isinstance(e["source"], str) or not ADDRESS.fullmatch(e["source"]):
            findings.append(f"{where}: source {e['source']!r} is not an address")
        if not isinstance(e["note"], str):
            findings.append(f"{where}: note is not a string")
        start = end = None
        try:
            start = parse_iso(e["from"])
        except ValueError as x:
            findings.append(f"{where}: from: {x}")
        if e["until"] is not None:
            try:
                end = parse_iso(e["until"])
            except ValueError as x:
                findings.append(f"{where}: until: {x}")
            else:
                if start is not None and end <= start:
                    findings.append(f"{where}: until is not after from")
        for k in TYPED:
            if not isinstance(e[k], str) or not e[k]:
                findings.append(f"{where}: {k} {e[k]!r} is not the typed argument")
        if rid is not None:
            ids.add(rid)
        if findings:
            bad()
        else:
            out.append(Absence(e["id"], key_of(e["person"]), e["kind"], start, end, e,
                               tuple(e["ended_by"]), removed_at))
    return out, []  # in file order: a write keeps every entry where it was


@dataclass(frozen=True)
class Mark:
    person: str
    since: datetime
    set_by: str
    question: str
    ends: Optional[datetime]
    raw: dict

    def live(self, t, endless):
        """Set at or before `t` and not past its end. A mark with no end (set on a
        person whose hours never ended) lives only while `endless`: while the
        person's CURRENT hours still never end. Once they have an end, it lapses
        like a mark past its end."""
        return self.since <= t and (t < self.ends if self.ends is not None else endless)


def read_mark(path):
    """The mark at `path`, or None. O_NOFOLLOW and S_ISREG: a link or a FIFO named
    like a mark is not one, and opening a FIFO would block."""
    fl = fleetlib()
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise Fault(f"the mark {path} cannot be opened ({errno.errorcode.get(e.errno, e.errno)}: "
                    f"{e.strerror}); a link there is not a mark")
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Fault(f"the mark {path} is not a regular file")
        raw = os.read(fd, MAX_MARK_BYTES)
    finally:
        os.close(fd)
    try:
        m = json.loads(raw.decode("utf-8"))
        if not isinstance(m, dict) or set(m) != set(MARK_KEYS):
            raise ValueError(f"keys are not {list(MARK_KEYS)}")
        if not isinstance(m["person"], str) or not key_of(m["person"]):
            raise ValueError("person is not a name or a chat id")
        if not isinstance(m["set_by"], str) or not fl.paths.AGENT_NAME.fullmatch(m["set_by"]):
            raise ValueError("set_by is not an agent name")
        if not isinstance(m["question"], str) or not ADDRESS.fullmatch(m["question"]):
            raise ValueError("question is not an address")
        since = parse_iso(m["since"])
        ends = None if m["ends"] is None else parse_iso(m["ends"])
    except (ValueError, UnicodeDecodeError) as e:
        raise Fault(f"the mark {path} is malformed ({e}); remove it after reading it")
    return Mark(m["person"], since, m["set_by"], m["question"], ends, m)


# --- writing ---------------------------------------------------------------------

@contextlib.contextmanager
def locked(path):
    """An exclusive flock on `path` (created 0600), waited for LOCK_WAIT_SECS at
    most, then a fault: a hung writer must not hang every agent behind it."""
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    except OSError as e:
        raise Fault(f"the lock {path} cannot be opened ({e.strerror})")
    try:
        deadline = time.monotonic() + LOCK_WAIT_SECS
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise Fault(f"the lock {path} is held for more than {LOCK_WAIT_SECS:.0f}s by "
                                f"another process")
                time.sleep(0.02)
        yield
    finally:
        os.close(fd)


def write_all(fd, data):
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]


def write_atomic(final, data, mode=0o600):
    """`data` into a fresh O_EXCL temp file beside `final`, fsynced, then
    os.replace(): a reader sees the old file whole or the new one whole."""
    tmp = final.parent / f".{final.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    except OSError as e:
        raise Fault(f"{final.parent} cannot be written ({e.strerror})")
    try:
        try:
            write_all(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, final)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(", ", ": "))


# --- the world one invocation reads ----------------------------------------------

class World:
    def __init__(self, now):
        self.now = now
        cfg, findings = read_config()
        if findings:
            raise Fault(*findings)
        self.config = cfg
        self.rows, self.bad_rows, structural = read_table(cfg.hours_file)
        if structural:
            raise Fault(*structural)
        self._entries = None

    def entries(self):
        """Every entry of the absences file, in file order; a structural fault is a 3."""
        if self._entries is None:
            got, structural = read_absences(self.config.absences_file)
            if structural:
                raise Fault(*structural)
            self._entries = got
        return self._entries

    def absences_of(self, p):
        """`p`'s standing absences, by start (tombstones are for replays only). A
        malformed entry naming `p`, or naming nobody readable, is a 3 for them."""
        blocking = [b for b in self.entries() if isinstance(b, BadEntry) and (b.key is None or b.key in p.keys)]
        if blocking:
            raise Fault(*[f for b in blocking for f in b.findings])
        return sorted((a for a in self.entries() if isinstance(a, Absence) and a.removed_at is None
                       and a.key in p.keys), key=lambda a: (a.start, a.id))

    def person(self, arg):
        """resolve_person(), unless a row that does not parse could be this
        person's: then a 3 naming it, and every other lookup still answers."""
        p = resolve_person(arg, self.rows, self.config.default_hours)
        name_key = slug(p.name) if ":" not in p.name else None
        blocking = [b for b in self.bad_rows
                    if b.key is None or (name_key and b.key == name_key) or not {c.lower() for c in p.chat_ids}.isdisjoint(x.lower() for x in b.chat_ids)]
        if blocking:
            raise Fault(*[f for b in blocking for f in b.findings])
        return p

    def typed_person(self, arg):
        """person() for a value typed on the command line, refusing a user id
        typed without its transport (see the header)."""
        v = (arg or "").strip()
        bare = bool(v) and ":" not in v
        if bare:
            ids = list(dict.fromkeys(c for r in (*self.rows, *self.bad_rows) for c in r.chat_ids
                                     if ":" in c and c.split(":", 1)[1].lower() == v.lower()))
            if ids:
                raise Fault(f"{v!r} is the user id of {' and '.join(ids)} in the hours table, not a name: "
                            f"pass {' or '.join(ids)}")
        p = self.person(arg)
        if bare and p.default:
            shaped = [t for t, rx in enabled_user_ids().items() if rx.fullmatch(v)]
            if shaped:
                raise Fault(f"{v!r} matches no row and has the shape of a {' and '.join(shaped)} user id, "
                            f"not a name: pass {' or '.join(f'{t}:{v}' for t in shaped)}")
        return p

    def require_writer(self):
        me = caller()
        if me != self.config.writer:
            raise Refused(f"only {self.config.writer} writes the absences file (`absences.writer`); "
                          f"this is {me}")


def enabled_user_ids():
    """{transport: its descriptor's ids.user, compiled} for each transport the
    install's manifest enables (`transports.enabled`)."""
    fl = fleetlib()
    from fleetlib import manifest, transports  # noqa: PLC0415
    try:
        enabled = manifest.load(fl.paths.install_root())["transports"]["enabled"]
        return {d["name"]: re.compile(d["ids"]["user"]) for d in transports.all() if d["name"] in enabled}
    except (fl.FleetError, re.error) as e:
        raise Fault(f"the user-id shapes of the install's transports cannot be read: {e}")


def mine(person, absences):
    return [a for a in absences if a.key in person.keys]


def marks_of(pdir, person):
    """The person's marks under each of their keys (None where there is none)."""
    return [read_mark(pdir / f"{k}.json") for k in person.keys]


def covering(absences, t):
    for a in absences:
        if a.start <= t and (a.end is None or t < a.end):
            return a
    return None


def working_until(span, absences, t):
    """Where a WORKING person's span ends: its end, or the next absence's start,
    whichever is first; None (`open`) when neither comes within the horizon."""
    limit = t + HORIZON
    cands = [span[1]] if span[1] < limit else []
    cands += [a.start for a in absences if t < a.start < limit]
    return min(cands) if cands else None


def back_at(sp, absences, t):
    """The first instant from `t` inside a span and outside every absence, within
    the horizon; None (`unknown`) when there is none."""
    limit = t + HORIZON
    for s, e in sp:
        if e <= t:
            continue
        c = max(s, t)
        while c < e:
            if c >= limit:
                return None
            a = covering(absences, c)
            if a is None:
                return c
            if a.end is None:
                return None
            c = a.end
    return None


@dataclass
class Verdict:
    working: bool
    until: Optional[datetime]
    reason: str = ""
    absence: Optional[Absence] = None


def evaluate(person, absences, marks, t):
    """The verdict at `t`: absence, then outside hours, then a live mark (the
    first live one among the person's marks, in key order)."""
    own = mine(person, absences)
    sp = spans(person.hours, t, t + HORIZON)
    a = covering(own, t)
    if a is not None:
        return Verdict(False, back_at(sp, own, t), f"absence {a.id} {a.kind}", a)
    span = span_at(sp, t)
    if span is None:
        return Verdict(False, back_at(sp, own, t), "outside hours")
    endless = span[1] >= t + HORIZON
    mark = next((m for m in marks if m is not None and m.live(t, endless)), None)
    if mark is not None:
        return Verdict(False, mark.ends, f"marked offline since {iso(mark.since)}, set by {mark.set_by}")
    return Verdict(True, working_until(span, own, t))


def line_of(person, v):
    if v.working:
        return f"WORKING {person.name} until {iso(v.until) or 'open'}"
    return f"OFF {person.name} until {iso(v.until) or 'unknown'} ({v.reason})"


# --- modes -----------------------------------------------------------------------

class Result:
    def __init__(self, code, lines):
        self.code = code
        self.lines = lines  # [(text, person or None)]


def presence_dir(create):
    """`<claims_dir>/presence`, mode 700, created on the first write; None when it
    does not exist and `create` is False. A link or a file there is a fault."""
    p = claims_dir() / "presence"
    try:
        st = os.lstat(p)
    except FileNotFoundError:
        if not create:
            return None
        with contextlib.suppress(FileExistsError):
            os.mkdir(p, 0o700)
            os.chmod(p, 0o700)
        st = os.lstat(p)
    if not stat.S_ISDIR(st.st_mode):
        raise Fault(f"{p} is not a directory; remove what is there")
    return p


def sweep_expired(pdir, now, person_of):
    """Delete every well-formed mark that has lapsed: past its `ends`, or with no
    end while its person's current hours (resolved by `person_of`) have one; and
    every temp file of this script older than an hour (a writer killed between
    its write and its replace). A file that is not a mark, or a mark whose person
    cannot be resolved now, is left for check to report when that person is
    asked about."""
    for name in os.listdir(pdir):
        p = pdir / name
        if TEMP_NAME.fullmatch(name):
            with contextlib.suppress(OSError):
                st = os.lstat(p)
                if stat.S_ISREG(st.st_mode) and time.time() - st.st_mtime > 3600:
                    os.unlink(p)
            continue
        if not name.endswith(".json") or name.startswith("."):
            continue
        try:
            m = read_mark(p)
        except Fault:
            continue
        if m is None:
            continue
        if m.ends is None:
            try:
                lapsed = not hours_endless(person_of(m.person).hours, now)
            except Answer:
                continue
        else:
            lapsed = now >= m.ends
        if lapsed:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(p)


def mode_check(args, now):
    try:
        t = now if args.at is None else parse_iso(args.at)
    except ValueError as e:
        raise Refused(f"bad --at: {e}; give ISO 8601 with a zone, e.g. 2027-01-04T09:00Z")
    w = World(now)
    p = w.typed_person(args.person)
    with about(p):
        absences = w.absences_of(p)
        pdir = presence_dir(create=False)
        marks = marks_of(pdir, p) if pdir else []
        v = evaluate(p, absences, marks, t)
    return Result(0 if v.working else 1, [(line_of(p, v), p)])


def mode_worked(args, now):
    """The parts of a time that lay inside the person's hours and outside their
    absences, by their hours as they stand now. Marks do not count: a mark says that
    a person did not answer, not that they were off. Absences leave the file
    DROP_AFTER after they end, so a time that reaches further back is no verdict."""
    try:
        t0, t1 = parse_iso(args.start), parse_iso(args.until)
    except ValueError as e:
        raise Refused(f"bad --from or --until: {e}; give ISO 8601 with a zone, e.g. 2027-01-04T09:00Z")
    if t1 <= t0:
        raise Refused(f"--until {args.until} is not after --from {args.start}")
    w = World(now)
    p = w.typed_person(args.person)
    with about(p):
        if t0 < now - DROP_AFTER:
            raise Fault(f"--from {args.start} is more than {DROP_AFTER.days} days ago, and absences that ended "
                        f"before then are no longer in the file")
        absences, out = w.absences_of(p), []
        for s, e in spans(p.hours, t0, t1):
            at, e = max(s, t0), min(e, t1)
            for a in absences:
                if at < min(a.start, e):
                    out.append((at, min(a.start, e)))
                at = max(at, a.end or t1)
            if at < e:
                out.append((at, e))
    return Result(0, [(f"WORKED {iso(a)} until {iso(b)}", p) for a, b in out] or [("NONE", p)])


def mode_validate(args, now):
    findings = []
    cfg, f = read_config()
    findings += f
    if cfg is not None:
        rows, bad, structural = read_table(cfg.hours_file)
        findings += structural + [f for b in bad for f in b.findings] + table_consistency(rows)
        entries, structural = read_absences(cfg.absences_file)
        findings += structural + [f for b in entries if isinstance(b, BadEntry) for f in b.findings]
    try:
        pdir = presence_dir(create=False)
        for name in sorted(os.listdir(pdir)) if pdir else []:
            if name.endswith(".json") and not name.startswith("."):
                try:
                    read_mark(pdir / name)
                except Fault as e:
                    findings += e.messages
    except Fault as e:
        findings += e.messages
    if findings:
        return Result(3, [(f"NO VERDICT: {f}", None) for f in findings])
    return Result(0, [("VALID", None)])


def check_address(value, flag):
    if not ADDRESS.fullmatch(value or ""):
        raise Refused(f"{flag} {value!r} is not an address (/chat-transport \"Address grammar\")")


def moment(text, tz, flag, last_day=False):
    """A `<d>`: YYYY-MM-DD (the start of that day in `tz`, or with `last_day` the
    start of the day after it), YYYY-MM-DDTHH:MM (a wall time in `tz`), or ISO 8601
    with a zone."""
    try:
        if DATE_ONLY.fullmatch(text):
            d = date.fromisoformat(text) + timedelta(days=1 if last_day else 0)
            return resolve_wall(datetime.combine(d, wall_time()), tz)
        if LOCAL_MINUTE.fullmatch(text):
            return resolve_wall(datetime.strptime(text, "%Y-%m-%dT%H:%M"), tz)
        return parse_iso(text)
    except ValueError as e:
        raise Refused(f"bad {flag} {text!r} ({e}): give YYYY-MM-DD, YYYY-MM-DDTHH:MM or ISO 8601 with a zone")


def stale(a, now):
    """Whether entry `a` stopped mattering more than DROP_AFTER ago (see the header)."""
    if a.removed_at is not None:
        return a.removed_at < now - DROP_AFTER
    return a.end is not None and a.end < now - DROP_AFTER


def write_absences(path, entries, now):
    """`entries` (Absence, BadEntry, or a new entry's dict), in order, the stale
    ones dropped. A BadEntry is written back exactly as it was read: only its
    writer, through `absence remove <id>`, takes it out."""
    keep = [e if isinstance(e, dict) else e.raw for e in entries if not (isinstance(e, Absence) and stale(e, now))]
    try:
        mode = stat.S_IMODE(os.stat(path).st_mode)
    except OSError:
        mode = 0o644
    write_atomic(path, (json.dumps({"absences": keep}, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
                 mode)


def mode_absence_add(args, now):
    w = World(now)
    w.require_writer()
    p = w.typed_person(args.person)
    with about(p):
        if args.kind not in KINDS:
            raise Refused(f"--kind {args.kind!r} is not one of {', '.join(KINDS)}")
        check_address(args.source, "--source")
        start = moment(args.start, p.hours.tz, "--from")
        end = None if args.until == "open" else moment(args.until, p.hours.tz, "--until", last_day=True)
        if end is not None and end <= start:
            raise Refused(f"--until {args.until} is not after --from {args.start}")
        path = w.config.absences_file
        w.entries()  # a missing file is named as one, not as a lock that cannot be opened
        with locked(Path(f"{path}.lock")):
            entries, structural = read_absences(path)
            if structural:
                raise Fault(*structural)
            blocking = [b for b in entries if isinstance(b, BadEntry) and (b.key is None or b.key in p.keys)]
            if blocking:
                raise Fault(*[f for b in blocking for f in b.findings])
            asked = (args.source, args.start, args.until, args.kind)
            for a in entries:
                if isinstance(a, Absence) and a.key in p.keys and a.added_as() == asked:
                    return Result(0, [(f"UNCHANGED {a.id}", p)])
            base = f"{p.key}-{start.astimezone(p.hours.tz).date().isoformat()}"
            taken = {a.id for a in entries}
            new_id, n = base, 2
            while new_id in taken:
                new_id, n = f"{base}-{n}", n + 1
            entry = {"id": new_id, "person": p.name, "kind": args.kind, "from": iso(start),
                     "until": iso(end), "source": args.source, "note": args.note,
                     TYPED[0]: args.start, TYPED[1]: args.until,
                     **ENTRY_HISTORY}
            write_absences(path, entries + [entry], now)
    return Result(0, [(f"ADDED {dumps(entry)}", p)])


def mode_absence_change(args, now):
    """`end` and `remove`."""
    w = World(now)
    w.require_writer()
    check_address(args.source, "--source")
    path = w.config.absences_file
    w.entries()  # a missing file is named as one, not as a lock that cannot be opened
    with locked(Path(f"{path}.lock")):
        absences, structural = read_absences(path)
        if structural:
            raise Fault(*structural)
        if not any(a.id == args.id for a in absences):
            raise Refused(f"no absence {args.id} in {path}")
        broken = [b for b in absences if isinstance(b, BadEntry) and b.id == args.id]
        if args.change == "remove" and broken:
            # The writer's sanctioned repair: a malformed entry is deleted outright
            # (a tombstone of it would still be malformed, and still block).
            write_absences(path, [a for a in absences if a not in broken], now)
            return Result(0, [(f"REMOVED {dumps(b.raw)}", None) for b in broken])
        if broken:
            raise Fault(*[f for b in broken for f in b.findings],
                        f"`absence remove {args.id}` deletes it; then add the absence again")
        hit = next(a for a in absences if a.id == args.id)
        if args.change == "remove":
            try:
                p = w.person(hit.raw["person"])
            except Answer:
                p = None  # only the line's suffix needs the person; the removal does not
            at = absences.index(hit)
            if hit.removed_at is not None:
                return Result(0, [(f"UNCHANGED {hit.id}", p)])
            entry = {**hit.raw, "removed_at": iso(now), "removed_by": args.source}
            write_absences(path, absences[:at] + [entry] + absences[at + 1:], now)
            return Result(0, [(f"REMOVED {dumps(entry)}", p)])
        p = w.person(hit.raw["person"])
        with about(p):
            at = absences.index(hit)
            if args.source in hit.ended_by:
                return Result(0, [(f"UNCHANGED {hit.id}", p)])
            if hit.removed_at is not None:
                raise Refused(f"absence {hit.id} was removed (by {hit.raw['removed_by']}); there is "
                              f"nothing to end")
            t = now if args.at == "now" else moment(args.at, p.hours.tz, "--at")
            if t <= hit.start:
                raise Refused(f"--at {args.at} is not after the absence's start {iso(hit.start)}; "
                              f"`absence remove {hit.id}` deletes it")
            entry = {**hit.raw, "until": iso(t), "ended_by": [*hit.ended_by, args.source]}
            write_absences(path, absences[:at] + [entry] + absences[at + 1:], now)
            return Result(0, [(f"ENDED {dumps(entry)}", p)])


def absence_line(a, p):
    tz = p.hours.tz

    def local(t):
        return t.astimezone(tz).isoformat(timespec="minutes")
    note = f" note: {a.raw['note']}" if a.raw["note"] else ""
    return (f"ABSENCE {a.id} {a.kind} {p.name} from {local(a.start)} until "
            f"{local(a.end) if a.end else 'open'} ({p.hours.zone}) source: {a.raw['source']}{note}", p)


def mode_absence_list(args, now):
    """One person's current and future absences, or everyone's. Everyone's lists
    every readable entry and then one NO VERDICT line per entry it could not
    read or place, and exits 3 when there is any: the list is then incomplete."""
    w = World(now)
    if args.person is not None:
        who = w.typed_person(args.person)
        with about(who):
            lines = [absence_line(a, who) for a in w.absences_of(who) if a.end is None or a.end > now]
        return Result(0, lines or [("NONE", who)])
    lines, unread = [], []
    standing = sorted((a for a in w.entries() if isinstance(a, Absence) and a.removed_at is None
                       and (a.end is None or a.end > now)), key=lambda a: (a.start, a.id))
    for a in standing:
        try:
            lines.append(absence_line(a, w.person(a.raw["person"])))
        except Answer as e:
            unread += [f"absence {a.id}: {m}" for m in e.messages]
    unread += [f for b in w.entries() if isinstance(b, BadEntry) for f in b.findings]
    if unread:
        return Result(3, lines + [(f"NO VERDICT: {m}", None) for m in unread])
    return Result(0, lines or [("NONE", None)])


def mode_presence_set(args, now):
    w = World(now)
    p = w.typed_person(args.person)
    with about(p):
        check_address(args.question, "--question")
        me = caller()
        absences = w.absences_of(p)
        pdir = presence_dir(create=True)
        path = pdir / f"{p.key}.json"
        with locked(pdir / ".lock"):
            now = clock()
            sweep_expired(pdir, now, w.person)
            v = evaluate(p, absences, marks_of(pdir, p), now)
            if v.absence is not None:
                return Result(0, [(f"SKIPPED {p.name}: {v.reason}", p)])
            if not v.working and v.reason == "outside hours":
                return Result(0, [(f"SKIPPED {p.name}: outside their hours", p)])
            if not v.working:
                return Result(0, [(f"UNCHANGED {p.name}", p)])
            mark = {"person": p.name, "since": iso(now), "set_by": me, "question": args.question,
                    "ends": iso(v.until)}
            write_atomic(path, (dumps(mark) + "\n").encode("utf-8"))
    return Result(0, [(f"MARKED {dumps(mark)}", p)])


def mode_presence_clear(args, now):
    w = World(now)
    p = w.typed_person(args.person)
    with about(p):
        check_address(args.source, "--source")
        pdir = presence_dir(create=False)
        if pdir is None:
            return Result(0, [(f"UNCHANGED {p.name}", p)])
        with locked(pdir / ".lock"):
            now = clock()
            sweep_expired(pdir, now, w.person)
            gone = []
            endless = hours_endless(p.hours, now)
            for k in p.keys:
                m = read_mark(pdir / f"{k}.json")
                if m is not None and m.live(now, endless):
                    os.unlink(pdir / f"{k}.json")
                    gone.append(m)
            if not gone:
                return Result(0, [(f"UNCHANGED {p.name}", p)])
    return Result(0, [(f"CLEARED {dumps(m.raw)}", p) for m in gone])


# --- the command line -------------------------------------------------------------

class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refused(f"{message} (usage: {' '.join(self.format_usage().split())})")


def parser():
    p = Parser(prog="availability.py", description="Is this person working, and until when? (SKILL.md)")
    sub = p.add_subparsers(dest="mode", required=True)
    c = sub.add_parser("check")
    c.add_argument("person")
    c.add_argument("--at")
    c.set_defaults(fn=mode_check)
    k = sub.add_parser("worked")
    k.add_argument("person")
    k.add_argument("--from", dest="start", required=True)
    k.add_argument("--until", required=True)
    k.set_defaults(fn=mode_worked)
    sub.add_parser("validate").set_defaults(fn=mode_validate)

    ab = sub.add_parser("absence").add_subparsers(dest="change", required=True)
    add = ab.add_parser("add")
    add.add_argument("person")
    add.add_argument("--from", dest="start", required=True)
    add.add_argument("--until", required=True)
    add.add_argument("--kind", required=True)
    add.add_argument("--source", required=True)
    add.add_argument("--note", default="")
    add.set_defaults(fn=mode_absence_add)
    end = ab.add_parser("end")
    end.add_argument("id")
    end.add_argument("--at", required=True)
    end.add_argument("--source", required=True)
    end.set_defaults(fn=mode_absence_change)
    rm = ab.add_parser("remove")
    rm.add_argument("id")
    rm.add_argument("--source", required=True)
    rm.set_defaults(fn=mode_absence_change)
    ls = ab.add_parser("list")
    ls.add_argument("person", nargs="?")
    ls.set_defaults(fn=mode_absence_list)

    pr = sub.add_parser("presence").add_subparsers(dest="change", required=True)
    st = pr.add_parser("set")
    st.add_argument("person")
    st.add_argument("--question", required=True)
    st.set_defaults(fn=mode_presence_set)
    cl = pr.add_parser("clear")
    cl.add_argument("person")
    cl.add_argument("--source", required=True)
    cl.set_defaults(fn=mode_presence_clear)
    return p


def main(argv=None):
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        args = parser().parse_args(argv)
        res = args.fn(args, clock())
    except SystemExit as e:
        if e.code in (0, None):  # --help
            raise
        res = Result(3, [(f"NO VERDICT: availability.py exited {e.code!r} on its own", None)])
    except Answer as e:
        prefix = "refusing: " if e.code == 2 else "NO VERDICT: "
        res = Result(e.code, [(prefix + m, e.person) for m in (e.messages or ["(no reason given)"])])
    except BaseException as e:  # noqa: BLE001 - see the header: a crash must never read as OFF
        res = Result(3, [(f"NO VERDICT: availability.py crashed ({type(e).__name__}: {e})", None)])
    if res.code == 1 and not (res.lines and all(t.startswith("OFF ") for t, _ in res.lines)):
        res = Result(3, [(f"NO VERDICT: availability.py produced exit 1 without an OFF line "
                          f"({[t for t, _ in res.lines]!r})", None)])
    try:
        for text, who in res.lines:
            print(text + (DEFAULT_SUFFIX if who is not None and who.default else ""))
        sys.stdout.flush()
    except Exception:  # noqa: BLE001 - an unwritten OFF must not exit 1
        with contextlib.suppress(Exception):
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 3
    return res.code


if __name__ == "__main__":
    sys.exit(main())

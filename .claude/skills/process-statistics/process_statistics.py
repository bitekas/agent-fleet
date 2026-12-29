#!/usr/bin/env python3
"""How long each step of a ticket took, measured as it happens. Python 3 standard library plus fleetlib.

    process_statistics.py create [--from BACKUP]
    process_statistics.py record STEP (--in FOLDER [--engineer ID ...] ... | --ticket CODE) [--received]
    process_statistics.py record question --in FOLDER --person CHAT-ID --message ADDRESS
    process_statistics.py record answer --question N (--message ADDRESS | --dropped)
    process_statistics.py record withdraw (--step N | --question N) --reason TEXT
    process_statistics.py show TICKET
    process_statistics.py fill [--apply] [--accept-smaller CODE ...]

STEP is plan-started, plan-ready, plan-declined, plan-accepted, or the same four for code. Test runs
are recorded by record_test.sh, never by hand. SKILL.md says who records what, how every number is
calculated and what it does not mean. This header holds what the code must keep true.

  * EVERY STEP THAT HAPPENED IS SAVED, whatever came before it. A refusal would lose the one true time
    there was. What does not fit is a gap: replay() leaves that time out of the sums and names it.
    The one exception is a folder whose name belongs to other work (refuse_used()): its hours would land on
    the wrong ticket, and at the start of the work a new folder costs nothing.
  * ONE CLOCK PER SUBJECT. replay() is the only place that turns steps into hours and rounds. The plan
    and the code have a clock each, because building often starts while the plan is still in review.
  * THE LINE OF STEPS HAS NO SILENT GAP. in_order() cuts the time from the first record to the last at every
    change, so each moment stands in it once: under what was measured then, or as "not measured".
  * HOURS ARE ADDED UP OVER THE ASSIGNMENTS of a ticket, also when they ran side by side. Inside one
    assignment, time side by side counts once per agent (hours(), and the keys statistics() gives it).
  * LINES AND TOKENS COUNT ONCE. What falls to several assignments or tickets is divided. What cannot be known (a landed
    branch, a log that is gone) is empty and named, never 0. Lines are counted with the step, because the folder is gone soon.
  * WORK THAT BEGAN BEFORE IT WAS RECORDED HAS NO NUMBERS. Half a ticket's hours look like a quick ticket. fill() writes
    only where the ticket's first saved step is a start, and attach() gives no ticket to a folder with older records.
  * THE CLOCK IS READ INSIDE `BEGIN IMMEDIATE`, so the order of the rows is the order of the times. With an
    ordinary BEGIN, SQLite refuses some of several writers and their steps are lost.
  * ONLY `create` MAKES A DATABASE. Everything else opens it with mode=rw. A database made on the way would
    hide that the old one is gone, and with it every hour measured so far.
  * NOTION'S OWN FIELDS ARE NEVER WRITTEN, and the statistics fields never lose: no empty value over a value,
    no smaller number over a larger one, no model or kind of test less (loss()), unless --accept-smaller names
    the ticket. An empty, new or restored database therefore cannot erase anything.
  * NOTHING IS WORKED OUT INSIDE A WRITE. The sums take seconds in a grown database, and a recorder waits
    BUSY_SECS at most: its step would be lost.
  * THE COPY OF NOTION IS ALL OR NOTHING: one transaction, after the last page was read.
  * request_wording HOLDS A PERSON'S OWN WORDS. No output and no error text of this script carries it, and
    of an agent's log nothing is kept but the model, the effort, the numbers of tokens and the id of who ran a
    recorded step. To find that one, the shell commands in the log and their times are read.

Exit codes: 0 done; 1 a finding, which the line names; 2 refused, nothing written; 3 no verdict or an
environment fault.
"""

import argparse
import collections
import functools
import itertools
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(os.path.realpath(__file__)).parent
sys.dont_write_bytecode = True      # the fleet checkout stays as it was checked out
sys.path.insert(0, str(HERE.parent / "task-tracker"))
import task_tracker as tt  # noqa: E402  (it puts fleetlib on the path)
from fleetlib import EnvironmentFault, FleetError, Refused, configkeys, hostrecord, paths, transports  # noqa: E402

SKILL = "process-statistics"
AVAILABILITY = HERE.parent / "availability" / "availability.py"
BUSY_SECS = 5
RECORDER_SECS = 5       # a call from a test's script stops itself after this
LOOKING_SECS = 10       # for the folder's commit; a step is saved without it after that
CALL_SECS = 600         # a call without a result ran no longer than this: its subagent died in it
NAMED_DAYS = 3          # so long fill looks in the logs for the subagent that recorded a step
COUNTED_DAYS = 35       # so long after its last step an assignment that was never finished has its tokens counted anew
LARGEST = 1024 * 1024   # a new file over this is no source file
# What counts as code. A new file with any other ending never goes into Git here: it may be a key or a note.
SOURCE_ENDINGS = frozenset(".astro .bash .c .cc .cjs .clj .cpp .cs .css .dart .ex .exs .go .gradle .graphql .h .hpp .html .java .js .jsx .kt "
                 ".kts .less .lua .m .mjs .mm .php .pl .proto .ps1 .py .r .rb .rs .rules .sass .scala .scss .sh .sql .svelte .swift .tf "
                 ".ts .tsx .vue .zsh".split())
UTC = timezone.utc
STAMP = "%Y-%m-%d %H:%M:%S"
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

CLOCKS = ("plan", "code")
STEPS = ("started", "ready", "received", "declined", "accepted")
KIND = {("plan", "work"): "plan writing", ("plan", "review"): "plan review",
        ("code", "work"): "implementation", ("code", "review"): "code review"}

# What the branch changed from a step to the next one of its clock, and from the first step to this one.
LINES = ("lines_added", "lines_removed", "test_lines_added", "test_lines_removed")
BRANCH_LINES = tuple(f"branch_{f}" for f in LINES)
TOKENS = {"new_input_tokens": "input_tokens", "cache_written_tokens": "cache_creation_input_tokens",
          "cache_read_tokens": "cache_read_input_tokens", "output_tokens": "output_tokens"}   # ours -> the log's name

# Every stored field. A field that is new in a later version is added in place by complete().
TABLES = {
    "tickets": ["notion_page_id TEXT PRIMARY KEY", "code TEXT", "name TEXT", "status TEXT", "version TEXT", "owner TEXT",
                "blocked TEXT", "rank REAL", "readiness TEXT", "complexity TEXT", "effort TEXT", "impact TEXT",
                "requested_by TEXT", "approved_by TEXT", "acceptance_tester TEXT", "request_wording TEXT",
                "request_link TEXT", "product_roadmap TEXT", "merged_at TEXT", "merged_to TEXT", "copied_at TEXT"],
    "assignment_tickets": ["assignment TEXT", "ticket_code TEXT"],
    "ticket_statistics": ["ticket_code TEXT PRIMARY KEY", "plan_writing_hours REAL", "plan_review_hours REAL",
                          "plan_review_rounds INTEGER", "implementation_hours REAL", "code_review_hours REAL",
                          "code_review_rounds INTEGER", "test_queue_hours REAL", "test_running_hours REAL",
                          "tests_by_phase TEXT", "steps_in_order TEXT", "lines_of_code_changed INTEGER",
                          "tokens_used INTEGER", "waiting_for_people_hours REAL",
                          "waiting_for_people_working_hours REAL", "measurement_notes TEXT"],
    "steps": ["step_id INTEGER PRIMARY KEY", "assignment TEXT", "step TEXT", "happened_at TEXT", "agent TEXT",
              "withdrawn_reason TEXT", "recorded_by_subagent_id TEXT", "git_commit TEXT", "git_base_commit TEXT",
              *(f"{f} INTEGER" for f in (*LINES, *BRANCH_LINES))],
    "step_tokens": ["step_id INTEGER", "subagent_id TEXT", "role TEXT", *(f"{f} INTEGER" for f in TOKENS), "counted_at TEXT"],
    "test_runs": ["test_run_id TEXT PRIMARY KEY", "assignment TEXT", "phase TEXT", "joined_queue_at TEXT",
                  "started_at TEXT", "ended_at TEXT", "agent TEXT"],
    "questions": ["question_id INTEGER PRIMARY KEY", "assignment TEXT", "person_chat_id TEXT", "question_address TEXT",
                  "answer_address TEXT", "asked_at TEXT", "wait_ended_at TEXT", "working_time_during_wait TEXT",
                  "agent TEXT", "withdrawn_reason TEXT"],
    "engagements": ["assignment TEXT", "agent TEXT", "subagent_id TEXT", "model TEXT", "reasoning_effort TEXT"],
}
INDEXED = ("assignment_tickets (assignment)", "assignment_tickets (ticket_code)", "steps (assignment)", "test_runs (assignment)",
           "questions (assignment)", "engagements (assignment)", "step_tokens (step_id)", "step_tokens (subagent_id)")
# column of `tickets` -> the field of /task-tracker it is a copy of. The others stand in copied_fields.
COPIED = {"code": "code", "name": "short_description", "status": "status", "version": "target_version", "owner": "owner",
          "complexity": "complexity", "effort": "effort", "impact": "impact", "requested_by": "requested_by",
          "approved_by": "approved_by", "acceptance_tester": "acceptance_tester", "request_wording": "request_wording",
          "request_link": "request_link", "merged_at": "merged_at", "merged_to": "merged_to"}
ELSEWHERE = "Not counted: tests on other machines (iOS, CI)."
NO_END = " (no end recorded)"
ASKED = "waiting for a person"      # never who: everybody who reads the tracker would see how fast a colleague answers
MANY = 8        # parts in a row without a step; more of them are told as one
MOMENT = timedelta(seconds=30)      # the line of steps is written to the minute, and this rounds to none


def now():
    return datetime.now(UTC).replace(microsecond=0)


def stamp(t):
    return t.strftime(STAMP)


def moment(text):
    return datetime.strptime(text, STAMP).replace(tzinfo=UTC)


def short(t, day=True):
    """A time for a reader: no seconds when there are none, no date when it was just said."""
    return t.strftime(("%Y-%m-%d " if day else "") + ("%H:%M:%S" if t.second else "%H:%M"))


# ------------------------------------------------------------------ the install and its database

def owner(folder):
    """The home of the agent in whose home the folder lies, or None."""
    root = Path(os.path.realpath(os.path.expanduser(paths.host()["agents_root"])))
    here = Path(os.path.realpath(os.path.expanduser(folder)))
    return root / here.relative_to(root).parts[0] if root in here.parents else None


def home_of(folder):
    """The home of the agent that runs this, or of the one whose folder it is: a check started
    as a service unit has no CLAUDE_CONFIG_DIR."""
    try:
        return paths.agent_home()
    except EnvironmentFault:
        if owner(folder):
            return owner(folder)
        raise


def agent_of(folder):
    try:
        return home_of(folder).name
    except EnvironmentFault:
        return None


def settle_install(folder):
    """Make every lookup below use the agent's own install and not the folder's branch: a worktree cut
    before this skill was configured has no config.json, and its work counts all the same."""
    if not os.environ.get("FLEET_CONTEXT_ROOT"):
        try:
            root = paths.home_project(home_of(folder))
        except EnvironmentFault:
            root = paths.install_root(folder)
        os.environ["FLEET_CONTEXT_ROOT"] = str(root)


def config():
    path = paths.skill_context(SKILL) / "config.json"
    if not path.exists():
        raise Refused(f"no {path}: process statistics are not installed here (installation/INSTRUCTION.md)")
    return tt.read_json(path)


def config_findings(cfg, tracker):
    """What is wrong in config.json by itself or beside the tracker's."""
    if not isinstance(cfg, dict):
        return ["it is not a JSON object"]
    missing, unknown = configkeys.compare(tt.read_json(HERE / "config.example.json"), cfg)
    found = [f"{k} is missing" for k in missing] + [f"{k} is no key of this skill" for k in unknown]
    if found:
        return found
    if type(cfg["report_after_days"]) not in (int, float) or cfg["report_after_days"] <= 0:
        found.append("report_after_days is not a number of days above 0")
    for n, p in enumerate(cfg["test_phases"] if isinstance(cfg["test_phases"], list) else [None], 1):
        try:
            re.compile(p["pattern"])
            if not p["phase"].strip() or set(p) != {"pattern", "phase"}:
                raise ValueError
        except (TypeError, KeyError, AttributeError, ValueError, re.error):
            found.append(f"test_phases entry {n} is not {{\"pattern\": a regular expression, \"phase\": a name}}")
    branches = (cfg.get("lines_of_code") or {"long_lived_branches": ["-"]})["long_lived_branches"]
    if not isinstance(branches, list) or not branches or not all(isinstance(b, str) and b.strip() for b in branches):
        found.append("lines_of_code.long_lived_branches is not a list of names like origin/main")
    for name in ("tests", "not_counted"):
        try:
            for pattern in (cfg.get("lines_of_code") or {name: []})[name]:
                re.compile(pattern)
        except (TypeError, re.error):
            found.append(f"lines_of_code.{name} is not a list of regular expressions")
    own = [n for f, n in (cfg.get("copied_fields") or {}).items() if not f.startswith("_") and n is not None]
    if not all(isinstance(n, str) and n.strip() for n in own):
        found.append("copied_fields gives a name that is neither a text nor null")
    ours = tt.statistics_names(tracker).values()
    found += [f"{n!r} is a statistics field and also copied from the tracker: it would be written over"
              for n in ours if n in [*tt.mapped(tracker).values(), *own]]
    return found


def tracker_config():
    cfg = tt.config()
    if (cfg.get("tracker") or {}).get("kind") != "notion":
        raise Refused("the install's task tracker is not Notion, so its database has no id to name this one by, and "
                      "nothing can be copied from it: process statistics need a Notion tracker")
    return cfg


def database_path():
    """One file per install: two installs on one host share the folder, and both can have a ticket 7F1."""
    claim = hostrecord.claim_module()
    try:
        d = claim.require_dir(claim.configured_dir())
    except claim.Fault as e:
        raise EnvironmentFault(str(e)) from None
    return Path(d) / SKILL / f"{tt.an_id(tracker_config()['notion']['database_id'])}.sqlite3"


def connect(path, mode="rw"):
    db = sqlite3.connect(f"file:{urllib.parse.quote(str(path))}?mode={mode}", uri=True, timeout=BUSY_SECS,
                         isolation_level=None)
    db.row_factory = sqlite3.Row
    return db


def complete(db):
    """The tables, and in a database of an earlier version every field it lacks."""
    for table, fields in TABLES.items():
        db.execute(f"CREATE TABLE IF NOT EXISTS {table} ({', '.join(fields)}) STRICT")
        have = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
        for f in fields:
            if f.split()[0] not in have:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {f}")
    for what in INDEXED:
        db.execute(f"CREATE INDEX IF NOT EXISTS {index(what)} ON {what}")


def index(what):
    return re.sub(r"(\w+) \((\w+)\)", r"\1_by_\2", what)


def lacking(db):
    return {index(w) for w in INDEXED} - {r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'index'")} or any({f.split()[0] for f in fields} - {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
               for table, fields in TABLES.items())


def open_database():
    path = database_path()
    if not path.exists():
        raise EnvironmentFault(f"there is no database {path}, so nothing was recorded. If there was one, put the last "
                               f"backup back: `create --from <agent home>/state/{SKILL}/<weekday>.sqlite3`. If there "
                               "never was, `create` makes it (installation/INSTRUCTION.md)")
    db = connect(path)
    db.execute("PRAGMA synchronous=NORMAL")
    if lacking(db):
        with writing(db):
            complete(db)
    return db


class writing:
    """`BEGIN IMMEDIATE` ... COMMIT: the writers queue at BEGIN, before any of them has read the clock."""

    def __init__(self, db):
        self.db = db

    def __enter__(self):
        self.db.execute("BEGIN IMMEDIATE")

    def __exit__(self, kind, *_):
        self.db.execute("COMMIT" if kind is None else "ROLLBACK")


def sound(db):
    """Why SQLite's own check does not pass, or None."""
    try:
        said = [r[0] for r in db.execute("PRAGMA integrity_check(3)")]
    except sqlite3.DatabaseError as e:
        said = [str(e)]
    return None if said == ["ok"] else "; ".join(said)


def copy_database(db, target):
    """`db` whole into `target`, which a reader sees as it was or as it is now."""
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    tmp.unlink(missing_ok=True)
    os.close(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    out = connect(tmp)
    try:
        db.backup(out)
        out.execute("PRAGMA journal_mode=DELETE")       # so that a backup is one file
    finally:
        out.close()
    os.replace(tmp, target)


def create(args):
    path = database_path()
    if args.source is None:
        if path.exists():
            raise Refused(f"{path} is there already. `create --from <backup>` moves it aside and puts a backup in its place")
        source = None
    else:
        if not Path(args.source).is_file():
            raise Refused(f"no file {args.source}")
        source = connect(os.path.realpath(args.source), "ro")
        bad = sound(source) or ("it is no database of this skill" if source.execute(
            "SELECT count(*) FROM sqlite_master WHERE name IN ('steps', 'test_runs', 'tickets')").fetchone()[0] != 3 else None)
        if bad:
            raise Refused(f"{args.source} is not put in place: {bad}")
    folder = hostrecord.state_dir(SKILL)
    # Each of the three by itself: a -wal that lost its database would be read into whatever file comes to lie beside it.
    aside = path.with_name(f"{path.stem}.until-{now():%Y%m%dT%H%M%SZ}.sqlite3")
    old = [end for end in ("", "-wal", "-shm") if os.path.lexists(f"{path}{end}")]
    for end in old:
        os.rename(f"{path}{end}", f"{aside}{end}")
    if old:
        print("moved aside: " + ", ".join(f"{aside}{end}" for end in old))
    if source is not None:
        copy_database(source, path)
    else:
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    db = connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    with writing(db):
        complete(db)
    steps = db.execute("SELECT count(*) FROM steps").fetchone()[0]
    print(f"CREATED {path} in {folder}" + (f" from {args.source}, with {steps} steps" if source else ""))


# ------------------------------------------------------------------ assignments

TICKETS = re.compile(r"^tickets:[ \t]*(.*?)[ \t]*$", re.M | re.I)
CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,19}")


def codes(text):
    """The ticket codes of a `tickets:` line: [] for "none", None when it cannot be read."""
    if text.lower() == "none":
        return []
    out = [c.strip().upper() for c in text.split(",")]
    return list(dict.fromkeys(out)) if all(CODE.fullmatch(c) for c in out) else None


def workspace(folder):
    """(the worktree's root or None, the text of its workspace.md or None). `folder` may lie inside it."""
    here = Path(os.path.realpath(os.path.expanduser(folder)))
    for d in (here, *here.parents) if here.is_dir() else ():
        if (d / "workspace.md").is_file():
            return d, (d / "workspace.md").read_text(encoding="utf-8", errors="replace")
        if os.path.lexists(d / ".git"):
            return (d if (d / ".git").is_file() else None), None    # a main checkout belongs to no assignment
    return None, None


def name_of(folder):
    """What the work in a folder is called: `ada/dark-mode`. Two agents may each have a folder `tests`. The agent is
    the one the folder lies with and never the one who records, because an expert works in other agents' folders."""
    home = owner(folder)
    return (f"{home.name}/" if home else "") + Path(os.path.realpath(os.path.expanduser(folder))).name


def finished(db, assignment):
    return db.execute("SELECT 1 FROM steps WHERE assignment = ? AND step = 'code accepted' AND withdrawn_reason IS NULL",
                      (assignment,)).fetchone() is not None


def refuse_used(db, name, wanted):
    """Stop the start of a ticket in a folder whose name was used before, whichever agent it was: one name is one work.
    Going on with the same work is not a start. A folder with test runs and no ticket was not used yet."""
    have = tickets_of(db, name)
    if steps_of(db, name) and (wanted is None or sorted(wanted) == have or not have and not finished(db, name)):
        return
    folder = name.split("/")[-1]
    for table in ("steps WHERE withdrawn_reason IS NULL", "questions WHERE withdrawn_reason IS NULL", "assignment_tickets"):
        for other in [r[0] for r in db.execute(f"SELECT DISTINCT assignment FROM {table} ORDER BY 1") if r[0].split("/")[-1] == folder]:
            if other != name or wanted is not None and sorted(wanted) != have:
                raise used(db, name, other)


def used(db, name, other):
    return Refused(f"{name}: This folder name was already used for {', '.join(tickets_of(db, other)) or 'other work'}. "
                   "Please make a new folder.")


def tickets_of(db, assignment):
    return [r[0] for r in db.execute("SELECT DISTINCT ticket_code FROM assignment_tickets WHERE assignment = ? ORDER BY 1",
                                     (assignment,))]


def begun_before(db, assignment):
    """Whether the first record of this assignment is something else than a start: its work was under way already."""
    first = db.execute("SELECT step FROM (SELECT step, happened_at AS t FROM steps WHERE assignment = :a AND withdrawn_reason IS NULL UNION ALL "
                       "SELECT '', joined_queue_at FROM test_runs WHERE assignment = :a) ORDER BY t, step DESC LIMIT 1", {"a": assignment}).fetchone()
    return first is not None and not first[0].endswith("started")


def attach(db, assignment, wanted):
    """Save which tickets the assignment is for; what that moved or why it was not done, in words, or None."""
    have = tickets_of(db, assignment)
    if sorted(wanted) == have:
        return None
    if not have and begun_before(db, assignment):
        return ("The work in this folder began before it was recorded, so it counts for no ticket. If something new begins, "
                "make a new folder for it")
    rows = sum(db.execute(f"SELECT count(*) FROM {t} WHERE assignment = ?", (assignment,)).fetchone()[0]
               for t in ("steps", "test_runs", "questions"))
    db.execute("DELETE FROM assignment_tickets WHERE assignment = ?", (assignment,))
    db.executemany("INSERT INTO assignment_tickets (assignment, ticket_code) VALUES (?, ?)", [(assignment, c) for c in wanted])
    if have and rows:
        return f"{rows} steps, runs and questions moved from {', '.join(have)} to {', '.join(wanted) or 'no ticket'}"
    return None


def named(db, target, starting=False):
    """(assignment or None for `tickets: none`, sentences to say) for one --in or --ticket of a
    command given by hand."""
    flag, value = target
    if flag == "ticket":
        wanted = codes(value)
        if not wanted:
            raise Refused(f"--ticket {value!r} is no ticket code")
        name, said = wanted[0], []
        if len(wanted) > 1:
            raise Refused("--ticket takes one code; a folder with a `tickets:` line can be for several")
    else:
        root, text = workspace(value)
        name = name_of(root or value)
        if root is None and not any(db.execute(f"SELECT 1 FROM {table} WHERE assignment = ?", (name,)).fetchone()
                                    for table in ("steps", "test_runs", "questions", "assignment_tickets")):
            raise Refused(f"no assignment: {value} is not a worktree, and none was recorded under that name. Without a "
                          "worktree, use --ticket CODE")
        line = TICKETS.search(text or "")
        wanted = codes(line.group(1)) if line else None
        if wanted == []:
            moved = None if finished(db, name) else attach(db, name, [])
            return None, [f"{name}: its workspace.md says `tickets: none`, so nothing was recorded.", *([moved + "."] if moved else [])]
        if text is not None and not line:       # it was taken out; an unreadable line and a folder that is gone change nothing
            wanted = []
        if starting:
            refuse_used(db, name, wanted)
        if wanted is not None and sorted(wanted) != tickets_of(db, name) != [] and finished(db, name):
            raise used(db, name, name)          # the hours of a finished ticket never move to the next
        said = [f"The `tickets:` line of its workspace.md cannot be read: {line.group(1)!r}."] if line and wanted is None else []
    if wanted is not None:
        moved = attach(db, name, wanted)
        said += [moved + "."] if moved else []
    if not wanted and not tickets_of(db, name):
        said.append("It is for no ticket. If its work is new, add a line like `tickets: 7F3` to the workspace.md of its folder. "
                    "Work that had begun before it was recorded counts for none: `tickets: none`.")
    return name, said


def label(db, assignment):
    return f"{assignment} ({', '.join(tickets_of(db, assignment)) or 'no ticket'})"


# ------------------------------------------------------------------ the two clocks

class Entry:
    """One entry of the line of steps, in_order(). Two of them are never equal, also when all they hold is."""

    def __init__(self, start, end, words, kind="step", step=None):
        self.start, self.end, self.words = start, end, words            # no end: still open
        self.step, self.last, self.amounts = step, None, ""     # the steps it begins and ends with; its tokens and lines in words
        self.kind = kind        # "step" of a clock, "run" of a test, its "wait" for a place, or "person" who was asked


class Clock:
    """One subject's clock: nobody (None), the engineer ("work") or the expert ("review") has it since `since`."""

    def __init__(self, subject):
        self.subject, self.state, self.since, self.implied = subject, None, None, False
        self.handed, self.rounds, self.stretches, self.gaps = set(), 0, [], []
        self.declined, self.begun, self.entries = False, None, []   # sent back; when the changes began; for in_order()
        self.now = self.step = self.begun_step = None       # the ids of the step that is being replayed, of `since` and of `begun`

    def close(self, at):
        kind = KIND[self.subject, self.state]
        if at < self.since:
            self.gaps.append(f"the {kind} at round {max(self.rounds, 1)} ends before it starts")
        else:
            self.stretches.append((kind, self.since, at))
            self.entries += self.running(at)
            self.entries[-1].last = self.now
            if self.begun:
                self.entries[-2].last = self.begun_step

    def running(self, at=None):
        """What is running now as Entries, up to `at` or still open. After a declined verdict it is the feedback until the
        changes begin; when nobody recorded that they did, the two stand together."""
        if self.state == "review":
            return [Entry(self.since, at, "review", step=self.step)]
        work = "planning" if self.subject == "plan" else "implementing changes" if self.rounds else "implementation"
        if not self.declined:
            return [Entry(self.since, at, work, step=self.step)]
        if self.unbegun():
            return [Entry(self.since, at, f"feedback and {work}", step=self.step)]
        return [Entry(self.since, self.begun, "feedback", step=self.step), Entry(self.begun, at, work, step=self.begun_step)]

    def set(self, state, at, implied=False, declined=False):
        self.state, self.since, self.implied, self.handed = state, at, implied, set()
        self.declined, self.begun, self.step = declined, None, self.now

    def unbegun(self):
        return self.declined and self.begun is None

    def move(self, step, at):
        if step == "started":
            if self.state == "work" and not self.implied:
                if self.unbegun():      # the work counts from the verdict on; this parts the feedback from the changes
                    self.begun, self.begun_step = max(at, self.since), self.now
                return
            if self.state == "review":
                self.gaps.append(f"the verdict of round {self.rounds} is missing")
            self.set("work", at)
        elif step in ("ready", "received"):
            if self.state == "review" and step not in self.handed:
                self.handed.add(step)       # the other half of one hand-over; the earlier one counts
                return
            if self.state == "work":
                if self.unbegun():
                    self.gaps.append(f"the start of the changes after round {self.rounds} is missing")
                self.close(at)
            elif self.state == "review":
                self.gaps.append(f"the verdict of round {self.rounds} is missing")
            else:
                self.gaps.append(f"the start before round {self.rounds + 1} is missing")
            self.rounds += 1
            self.set("review", at)
            self.handed = {step}
        else:
            if self.state == "review":
                self.close(at)
            else:
                self.rounds += 1            # a verdict without a hand-over is a round too
                self.gaps.append(f"the hand-over of round {self.rounds} is missing")
            self.set("work" if step == "declined" else None, at, declined=step == "declined")


def replay(rows):
    """{subject: its Clock} after these steps, in the order they were saved."""
    clocks = {c: Clock(c) for c in CLOCKS}
    for r in rows:
        subject, step = r["step"].split()
        at = moment(r["happened_at"])
        for clock in clocks.values():
            clock.now = r["step_id"]
        clocks[subject].move(step, at)
        # An accepted plan starts the code, but only when nobody has the code: during a code review it
        # would cut that review in two. The start is implied, so one recorded later takes its place, and it is
        # never listed as open.
        if (subject, step) == ("plan", "accepted") and clocks["code"].state is None:
            clocks["code"].set("work", at, implied=True)
    return clocks


def spans(rows):
    """Every span of the two clocks of these steps as an Entry, the open ones too."""
    return [e for c in replay(rows).values() for e in c.entries + (c.running() if c.state and not c.implied else [])]


def steps_of(db, assignment):
    return db.execute("SELECT * FROM steps WHERE assignment = ? AND withdrawn_reason IS NULL ORDER BY step_id",
                      (assignment,)).fetchall()


def where(clock):
    """Where a clock stands, in words."""
    if clock.state is None:
        return f"no round of the {clock.subject} is open" if not clock.rounds else f"{clock.subject} accepted, round {clock.rounds}"
    if clock.state == "review":
        return f"{clock.subject} handed over, round {clock.rounds}"
    return f"{KIND[clock.subject, 'work']} is running since {short(clock.since)} UTC"


# ------------------------------------------------------------------ record

def grouped(pairs):
    """[(target, [engineer ids])] of --in, --ticket and --engineer in the order they were typed: an engineer
    belongs to the folders named since the last one, and a second engineer right after it to the same folders."""
    out, group, fresh = [], [], True
    for flag, value in pairs:
        if flag == "engineer":
            if not group:
                raise Refused("--engineer stands before the first --in: name the folder first")
            if not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", value):
                raise Refused(f"--engineer {value!r} is no subagent id")
            for t in group:
                t[1].append(value)
            fresh = False
        else:
            if not fresh:
                group, fresh = [], True
            group.append(((flag, value), []))
            out.append(group[-1])
    if not out:
        raise Refused("no assignment: name it with --in FOLDER, or with --ticket CODE where there is no folder")
    if len({t[0] for t, _ in out}) > 1:
        raise Refused("--in and --ticket in one command: --ticket is only for work without a folder")
    return out


def git(root, *argv, until, given=None, **env):
    """What Git says in the worktree `root`. It has until then, takes no lock and writes under no person's name."""
    names = {f"GIT_{who}_{what}": SKILL for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}
    return os.fsdecode(subprocess.run(["git", "-C", str(root), *argv], input=given, capture_output=True, check=True,
                                      env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", **names, **env},
                                      timeout=until - time.monotonic()).stdout).strip()


def snapshot(root, until):
    """The commit that holds the worktree as it is now, with what nobody has committed or added yet; None when Git
    cannot say. It is built in an index of its own and no branch names it: nothing in the worktree changes, no push
    carries it, and Git drops it after two weeks. The lines of a step are the difference between two of these, and
    later nobody can tell what a worktree looked like. Of the files Git does not know it takes only code, up to LARGEST."""
    with tempfile.TemporaryDirectory() as t:
        ask = functools.partial(git, root, until=until, GIT_INDEX_FILE=f"{t}/index")
        try:
            head, tree, folder = ask("rev-parse", "HEAD", "HEAD^{tree}", "--absolute-git-dir").split("\n")
            shutil.copy(f"{folder}/index", f"{t}/index")
            ask("add", "--update", "--", ":/")
            new = [f for f in ask("ls-files", "--others", "--exclude-standard", "-z").split("\0")
                   if Path(f).suffix.lower() in SOURCE_ENDINGS and (root / f).is_file() and (root / f).stat().st_size <= LARGEST]
            ask("update-index", "--add", "-z", "--stdin", given=b"".join(os.fsencode(f) + b"\0" for f in new))
            now_there = ask("write-tree")
            return head if now_there == tree else ask("commit-tree", now_there, "-p", head, "-m", "the worktree at a recorded step")
        except (OSError, subprocess.SubprocessError):
            return None


def base(root, until, commit="HEAD"):
    """The newest commit that the worktree's branch has in common with a long-lived branch of config.json; None when Git
    cannot say. What the branch itself changed is the difference from here. Once it has landed, everything it changed is
    in common, so this is saved with the step."""
    try:
        branches = (config().get("lines_of_code") or {}).get("long_lived_branches") or []
        known = branches and git(root, "for-each-ref", "--format=%(refname)", *(f"refs/remotes/{b}" for b in branches), until=until).split()
        return git(root, "merge-base", commit, *known, until=until) if known else None
    except (OSError, subprocess.SubprocessError, FleetError):
        return None


def record_step(args):
    subject, step = args.what.split("-")
    if args.received:
        if step != "ready":
            raise Refused(f"--received belongs to a hand-over ({subject}-ready), not to {args.what}")
        step = "received"
    targets = grouped(args.pairs)
    # Before the write begins, and never for long: a step without its commit is still a step.
    until = time.monotonic() + LOOKING_SECS
    roots = {value: workspace(value)[0] for (flag, value), _ in targets if flag == "in"}
    git_says = {value: (snapshot(root, until), base(root, until)) for value, root in roots.items() if root}
    db = open_database()
    agent, said, engineers, done = agent_of(os.getcwd()), [], [], {}
    with writing(db):
        at = now()
        for target, ids in targets:
            assignment, extra = named(db, target, step == "started")
            if assignment is None:
                said.append(" ".join(extra))
                continue
            if assignment in done.values():
                continue            # the same folder named twice
            done[target] = assignment
            before = replay(steps_of(db, assignment))[subject]
            name = label(db, assignment)
            if step == "started" and before.state == "work" and not before.implied and not before.unbegun():
                last = [r for r in steps_of(db, assignment) if r["step"].startswith(subject)][-1]
                line = [f"{name}: nothing to record, {where(before)}."]
                if last["step"].endswith("started") and last["agent"] != agent:
                    line.append(f"{last['agent']} started it. If you took over, all is well. If you work beside {last['agent']}, "
                                "take a folder of your own: only then do your hours add up.")
                said.append(" ".join(line + extra))
                continue
            row = db.execute("INSERT INTO steps (assignment, step, happened_at, agent, git_commit, git_base_commit) "
                             "VALUES (?, ?, ?, ?, ?, ?)", (assignment, f"{subject} {step}", stamp(at), agent, *git_says.get(target[1], (None, None)))).lastrowid
            after = replay(steps_of(db, assignment))[subject]
            line = [f"{name}: {subject} {step}, round {after.rounds or 1}, {short(at)} UTC (step {row})."]
            line += [g[0].upper() + g[1:] + "." for g in after.gaps[len(before.gaps):]]
            if step in ("ready", "received") and len(after.handed) == 2:
                other = "received" if step == "ready" else "ready"
                line.append(f"The hand-over was {other} at {short(after.since)} UTC, and that time counts.")
            if ids:
                engineers.append((assignment, ids))
            elif step in ("declined", "accepted") and not db.execute(
                    "SELECT 1 FROM engagements WHERE assignment = ? AND model IS NOT NULL", (assignment,)).fetchone():
                line.append("Its model is unknown: name the engineer with --engineer at the next verdict.")
            said.append(" ".join(line + extra))
    print("\n".join(said), flush=True)      # the step is saved, whatever follows
    for flag, value in done:
        if roots.get(value):
            try:
                count_lines(db, done[flag, value], roots[value], time.monotonic() + LOOKING_SECS)
            except Exception:       # noqa: BLE001 - an error here would read as if the step were lost; fill counts again and says why
                pass
    for assignment, ids in engineers:
        for i in ids:
            try:
                print(f"{assignment}: {engage(db, assignment, i)}")
            except sqlite3.Error as e:
                raise EnvironmentFault(f"the step above IS saved, so do not record it again. Its engineer {i} is not ({type(e).__name__}: "
                                       f"{e}): name them with --engineer at the next verdict") from None


def engage(db, assignment, engineer):
    """Save which models and efforts the engineer ran on, read from its log now; the answer in words."""
    found = {}
    root = Path(os.path.realpath(os.path.expanduser(paths.host()["agents_root"])))
    for log in sorted(root.glob(f"*/.claude/projects/*/*/subagents/agent-{engineer}.jsonl")):
        for pair in models(log):
            found[(log.relative_to(root).parts[0], *pair)] = None
    with writing(db):
        known = db.execute("SELECT * FROM engagements WHERE assignment = ? AND subagent_id = ? AND model IS NOT NULL",
                           (assignment, engineer)).fetchall()
        if found or not known:
            db.execute("DELETE FROM engagements WHERE assignment = ? AND subagent_id = ?", (assignment, engineer))
            db.executemany("INSERT INTO engagements (assignment, agent, subagent_id, model, reasoning_effort) VALUES (?, ?, ?, ?, ?)",
                           [(assignment, home, engineer, model, effort) for home, model, effort in found]
                           or [(assignment, None, engineer, None, None)])
    if found:
        return f"engineer {engineer}: " + "; ".join(f"{m}, effort {e or 'not in its log'}" for _, m, e in found)
    if known:
        return f"engineer {engineer}: its log is gone, and what was read before stays"
    return (f"engineer {engineer}: no log with a model was found under any agent's home, so model and effort stay empty. "
            "Is the id right?")


def models(log):
    """The (model, effort) pairs of the requests in one log, in order. Nothing else of it is kept."""
    found = {}
    try:
        with open(log, "rb") as f:
            for line in f:
                if b'"assistant"' not in line:
                    continue
                try:
                    r = json.loads(line)
                    model, effort = (r["message"]["model"], r.get("effort")) if r["type"] == "assistant" else (None, None)
                except (ValueError, KeyError, TypeError):
                    continue        # a line cut off or filled with zero bytes by a crash
                if isinstance(model, str) and model != "<synthetic>":
                    found[model, effort if isinstance(effort, str) else None] = None
    except OSError:
        return []
    return [(m, e) for m, e in found if e or not any(e2 for m2, e2 in found if m2 == m)]


def chat_id(value, flag, kind):
    """(transport, ids) of a person's chat id or a message's address, or Refused."""
    parts = value.split(":")
    shape = {"person": "<transport>:<user id>", "message": "<transport>:channel|dm:<conversation>:<message>"}[kind]
    if len(parts) != (2 if kind == "person" else 4) or (kind == "message" and parts[1] not in ("channel", "dm")):
        raise Refused(f"{flag} {value!r} is not {shape} (/chat-transport)")
    ids = transports.get(parts[0])["ids"]
    for text, name in [(parts[1], "user")] if kind == "person" else [(parts[2], "conversation"), (parts[3], "message")]:
        if not re.fullmatch(ids[name], text):
            raise Refused(f"{flag}: {text!r} is not a {name} id of {parts[0]}")
    return parts


def sent_at(address, at):
    """When the message was sent, where its id is that time; else `at`, the moment of the command. A wait
    ends when the person wrote, not when an agent noticed."""
    m = re.fullmatch(r"(\d{9,10})\.\d{6}", address[3])
    return min(datetime.fromtimestamp(int(m.group(1)), UTC), at) if m else at


def record_question(args):
    targets = grouped(args.pairs)
    if len(targets) > 1 or targets[0][1]:
        raise Refused("a question belongs to one assignment: give one --in, and no --engineer")
    chat_id(args.person, "--person", "person")
    address = chat_id(args.message, "--message", "message")
    db = open_database()
    with writing(db):
        assignment, said = named(db, targets[0][0])
        if assignment is not None:
            asked = sent_at(address, now())
            old = db.execute("SELECT question_id FROM questions WHERE assignment = ? AND person_chat_id = ? AND "
                             "question_address = ? AND withdrawn_reason IS NULL", (assignment, args.person, args.message)).fetchone()
            number = old[0] if old else db.execute(
                "INSERT INTO questions (assignment, person_chat_id, question_address, asked_at, agent) VALUES (?, ?, ?, ?, ?)",
                (assignment, args.person, args.message, stamp(asked), agent_of(os.getcwd()))).lastrowid
            said.insert(0, f"{label(db, assignment)}: question {number}, asked {short(asked)} UTC"
                        + (", is there already." if old else ".") + f" The answer: `record answer --question {number}`.")
    print(" ".join(said))


def record_answer(args):
    address = None if args.dropped else chat_id(args.message, "--message", "message")
    db = open_database()
    with writing(db):
        q = db.execute("SELECT * FROM questions WHERE question_id = ? AND withdrawn_reason IS NULL", (args.question,)).fetchone()
        if q is None:
            raise Refused(f"there is no question {args.question}, or it was withdrawn")
        first = q["wait_ended_at"] is None
        if first:
            ended = now() if address is None else sent_at(address, now())
            db.execute("UPDATE questions SET answer_address = ?, wait_ended_at = ? WHERE question_id = ?",
                       (args.message, stamp(ended), args.question))
    if not first and q["working_time_during_wait"] is not None:
        print(f"question {args.question} ended at {q['wait_ended_at']} UTC already; nothing was changed")
        return
    ended = ended if first else moment(q["wait_ended_at"])
    worked, why = working_time(q["person_chat_id"], moment(q["asked_at"]), ended)
    with writing(db):
        db.execute("UPDATE questions SET working_time_during_wait = ? WHERE question_id = ?", (worked, args.question))
    print(f"{label(db, q['assignment'])}: question {args.question} was open from {short(moment(q['asked_at']))} to "
          f"{short(ended)} UTC. In that person's working hours: {worked if worked is not None else 'not known, ' + why}")


def availability(*argv):
    """(exit code, lines) of /availability's script, or (None, [why it did not answer])."""
    try:
        p = subprocess.run([sys.executable, str(AVAILABILITY), *argv], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return None, [f"availability.py did not answer ({type(e).__name__})"]
    return p.returncode, p.stdout.strip().splitlines() or [p.stderr.strip()[-200:] or "availability.py said nothing"]


def working_time(person, start, end):
    """(the parts of the wait inside the person's working hours as text, None), or (None, why it is not known)."""
    if end <= start:
        return ("none", None) if end == start else (None, "the wait ends before it starts")
    code, lines = availability("worked", person, "--from", start.isoformat(), "--until", end.isoformat())
    spans = [re.match(r"WORKED (\S+) until (\S+)", x) for x in lines]
    if code != 0 or not (all(spans) or lines[0].startswith("NONE")):
        return None, lines[0]
    return "; ".join(span_text(*(datetime.fromisoformat(g) for g in s.groups())) for s in spans if s) or "none", None


def span_text(a, b):
    return f"{short(a)} to {short(b, day=a.date() != b.date())}"


def spans_of(text):
    """span_text(), read back."""
    out = []
    for part in text.split("; ") if text != "none" else []:
        a, b = part.split(" to ")
        both = [x if len(x) > 8 else f"{a[:10]} {x}" for x in (a, b)]
        out.append(tuple(moment(x if x.count(":") == 2 else x + ":00") for x in both))
    return out


def record_withdraw(args):
    if not args.reason.strip():
        raise Refused("--reason is empty: say in a few words why the row does not count")
    table, key, n = ("steps", "step_id", args.step) if args.step is not None else ("questions", "question_id", args.question)
    db = open_database()
    with writing(db):
        r = db.execute(f"SELECT * FROM {table} WHERE {key} = ?", (n,)).fetchone()
        if r is None or r["withdrawn_reason"] is not None:
            raise Refused(f"there is no {table[:-1]} {n}" if r is None else f"{table[:-1]} {n} was withdrawn already")
        had = {(e.step, e.last) for e in spans(steps_of(db, r["assignment"]))}
        db.execute(f"UPDATE {table} SET withdrawn_reason = ? WHERE {key} = ?", (args.reason.strip(), n))
        # A verdict that was never given here named an engineer who never worked here.
        if table == "steps" and not any(s["step"].endswith(("declined", "accepted")) for s in steps_of(db, r["assignment"])):
            db.execute("DELETE FROM engagements WHERE assignment = ?", (r["assignment"],))
        if table == "steps":
            left = steps_of(db, r["assignment"])
            # Only the spans that are others now are counted anew: when the folder is gone, nobody can count the rest again.
            for step, _ in had - {(e.step, e.last) for e in spans(left)}:
                db.execute(f"UPDATE steps SET {', '.join(f'{f} = NULL' for f in LINES)} WHERE step_id = ?", (step,))
            # The tokens are read again in the night. Until then, and when a log is gone, its own stand with the step before.
            db.execute("UPDATE step_tokens SET step_id = ? WHERE step_id = ?", (max([s["step_id"] for s in left if s["step_id"] < n], default=n), n))
            db.execute("UPDATE step_tokens SET counted_at = '' WHERE step_id IN (SELECT step_id FROM steps WHERE assignment = ?)", (r["assignment"],))
        clocks = replay(steps_of(db, r["assignment"]))
        name = label(db, r["assignment"])
    print(f"{name}: {table[:-1]} {n} no longer counts. " + "; ".join(where(c) for c in clocks.values()) + ".")


def record_test(args):
    """One call of record_test.sh: `joined`, `started`, `gave-up` or `ended`. The calls of a run arrive in any order,
    and any of them can be lost: the first one says when it joined, because that time is the run's number."""
    m = re.fullmatch(r"(\d{9,10})-\d+", args.number)
    if not m:
        raise Refused(f"--run {args.number!r} is no run number")
    at = stamp(datetime.fromtimestamp(args.at, UTC))
    root, text = workspace(args.folder)
    line = TICKETS.search(text or "")
    wanted = codes(line.group(1)) if line else None
    if wanted == []:
        return
    if text is not None and not line:
        wanted = []
    phase = None
    if args.command:
        phase = next((p["phase"] for p in config()["test_phases"] if re.search(p["pattern"], args.command)), "other")
    db = open_database()
    with writing(db):
        assignment = name_of(root) if text is not None else None
        if wanted and not tickets_of(db, assignment):       # a test's call never moves hours: nobody sees its answer
            attach(db, assignment, wanted)
        elif assignment and wanted is not None and sorted(wanted) != tickets_of(db, assignment):
            assignment = None       # the folder is used for something else now, and the ticket it was used for keeps its hours
        db.execute("INSERT INTO test_runs (test_run_id, assignment, phase, joined_queue_at, started_at, ended_at, agent) "
                   "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (test_run_id) DO UPDATE SET "
                   "assignment = COALESCE(assignment, excluded.assignment), phase = COALESCE(phase, excluded.phase), "
                   "agent = COALESCE(agent, excluded.agent), ended_at = COALESCE(ended_at, excluded.ended_at), "
                   # The last start counts: a run waits in a lane first, and may wait again for the next lock.
                   "started_at = COALESCE(MAX(started_at, excluded.started_at), started_at, excluded.started_at)",
                   (args.number, assignment, phase, stamp(datetime.fromtimestamp(int(m.group(1)), UTC)),
                    at if args.event in ("started", "gave-up") else None, at if args.event == "ended" else None,
                    agent_of(args.folder)))


# ------------------------------------------------------------------ the numbers of one ticket

def hours(groups):
    """The hours of {key: [(start, end)]}: inside a key, time side by side counts once; the keys are added up.
    None when nothing was measured, which is not 0."""
    if not any(groups.values()):
        return None
    return round(sum(map(covered, groups.values()), timedelta()).total_seconds() / 3600, 2)


def covered(stretches):
    """The time that these cover, side by side counted once."""
    total, until = timedelta(), None
    for a, b in sorted(stretches):
        a = a if until is None else max(a, until)
        if b > a:
            total += b - a
        until = b if until is None else max(until, b)
    return total


def entries_of_run(phase, joined, started, ended):
    """One test run as Entries: the wait for its place, and the run."""
    waits = f"waiting for the {phase} resource"
    if ended is None:       # where it ended nobody knows, so it covers no time
        return ([Entry(joined, joined, waits + NO_END, "wait")] if started is None else
                [Entry(joined, started, waits, "wait")] * (started - joined >= MOMENT) + [Entry(started, started, phase + NO_END, "run")])
    if started is None or joined < started == ended:    # stopped in the queue, or it gave up
        return [Entry(joined, ended, waits, "wait")]
    if started - joined < MOMENT:       # that is no wait, and its seconds are not "not measured" either
        return [Entry(joined, ended, phase, "run")]
    return [Entry(joined, started, waits, "wait"), Entry(started, ended, phase, "run")]


def in_order(entries, marks):
    """One assignment's steps in the order they happened: `planning 15m - review 5m - ...`, short enough to be read also
    on a day with sixty checks. `marks` are the times of all records: the line reaches from the first to the last.

    A step of a clock is never cut by what ran beside it: tests and waits stand in its brackets, each kind once with the
    time it covered. Where no clock ran they are parts of their own; there tests side by side are one part, from the first
    start to the last end, a wait is only named while no test ran, and more than MANY such parts in a row become one.
    What is still open stands once, at the end, without a length: a length up to now would be another one every night."""
    entries = sorted(entries, key=lambda e: e.start)
    times = sorted({t for e in entries for t in (e.start, e.end) if t} | {*marks[:1], *marks[-1:]})
    line, opened = [], []       # [start, end, the entries it is made of], and the same for what only open steps cover

    def beside(a, b):
        return [e for e in entries if e.kind != "step" and e.end and e.start < b and e.end > a]

    def part(a, b):
        then = [e for e in entries if e.start < b and (e.end is None or e.end > a) or e.start == e.end == a == b]
        here = [e for e in [e for e in then if e.kind == "step"] or then if e.end]
        if then and not here:
            opened.append([a, b, beside(a, b)])
            return
        if any(e.kind == "run" for e in here):
            here = [e for e in here if e.kind != "wait"]
        others = [e for e in here if e.kind != "run"]
        if line and (here == line[-1][2] or others == [e for e in line[-1][2] if e.kind != "run"]
                     and any(e.kind == "run" and e in line[-1][2] for e in here)):
            line[-1][1] = b
            line[-1][2] += [e for e in here if e not in line[-1][2]]
        else:
            line.append([a, b, here])
    for t, following in zip(times, [*times[1:], None]):
        if any(e.start == e.end == t for e in entries):
            part(t, t)
        if following:
            part(t, following)
    listed = {e for a, b, here in line if b - a >= MOMENT for e in here}
    parts = []
    for a, b, here in line:
        if b - a >= MOMENT or not listed.issuperset(here):      # else it is seconds between two parts, which name it all
            listed.update(here)
            parts.append((a, b, here))
    out, last = [], {id(e): n for n, (_, _, here) in enumerate(parts) for e in here}
    ends = {id(here): n for n, (_, _, here) in enumerate(parts)}
    for steps, some in itertools.groupby(parts, key=lambda p: any(e.kind == "step" for e in p[2])):
        some = list(some)
        if not steps and len(some) > MANY:
            gaps = sum((b - a for a, b, here in some if not here), timedelta())
            within = kinds(some) + [f"not measured {length(gaps)}"] * bool(gaps)
            out.append(f"tests and waiting {length(some[-1][1] - some[0][0])} (in it: {', '.join(within)})")
            continue
        for a, b, here in some:
            within = kinds([(a, b, beside(a, b))]) if steps else []
            out.append((" + ".join(dict.fromkeys(e.words for e in here)) or "not measured")
                       + ("" if a == b and any(e.words.endswith(NO_END) for e in here) else f" {length(b - a)}")
                       + "".join(f", {e.words + ': ' if len(here) > 1 else ''}{e.amounts}" for e in here
                                 if e.amounts and last[id(e)] == ends[id(here)])
                       + (f" (in it: {', '.join(within)})" if within else ""))
    still, within = [e for e in entries if e.end is None], kinds(opened)
    if still:
        out.append(" + ".join(f"{e.words} (open since {e.start:%Y-%m-%d %H:%M} UTC" + (
            f"; in it: {', '.join(within)})" if within and e == next((e for e in still if e.kind == "step"), None) else ")") for e in still))
    return " - ".join(out)


def kinds(parts):
    """What each kind of entry in these [start, end, entries] covers there, each kind once, in the order they began."""
    found = {}
    for a, b, here in parts:
        for e in here:
            found.setdefault(e.words, []).append((max(a, e.start), min(b, e.end)))
    return [words + (f" {len(spans)} times" * (len(spans) > 1) if words.endswith(NO_END) else f" {length(covered(spans))}")
            for words, spans in found.items()]


def length(t):
    h, m = divmod(int(t.total_seconds() / 60 + 0.5), 60)
    return " ".join([f"{h}h"] * (h > 0) + [f"{m}m"] * (m > 0)) or "<1m"


class Measured:
    """What was recorded for the assignments of one ticket, collected by the functions below."""

    def __init__(self):
        self.stretches = {}         # what was measured -> {(assignment, agent): [(start, end)]}
        self.rounds = dict.fromkeys(CLOCKS, 0)
        self.gaps, self.open, self.entries = [], [], []         # `entries` are those of one assignment, for in_order()
        self.shared = {}            # the kind of test -> the tickets its assignments are for
        self.count = collections.Counter()

    def add(self, what, assignment, agent, start, end):
        self.stretches.setdefault(what, {}).setdefault((assignment, agent), []).append((start, end))

    def hours(self, what):
        return hours(self.stretches.get(what, {}))


def add_clocks(measured, assignment, rows, prefix):
    for clock in replay(rows).values():
        measured.entries += clock.entries + (clock.running() if clock.state and not clock.implied else [])
        measured.rounds[clock.subject] += clock.rounds
        # The clock says nothing about who works beside whom, so its hours belong to the assignment as a whole.
        for kind, start, end in clock.stretches:
            measured.add(kind, assignment, None, start, end)
        measured.gaps += [f"{prefix}{clock.subject}: {gap}." for gap in clock.gaps]
        if clock.state and not clock.implied:
            measured.open.append(KIND[clock.subject, clock.state])


def add_test_runs(measured, assignment, runs, tickets):
    for run in runs:
        measured.count["runs"] += 1
        joined, started, ended = (run[k] and moment(run[k]) for k in ("joined_queue_at", "started_at", "ended_at"))
        phase = run["phase"] or "other"
        if ended is None:
            measured.count["runs without an end"] += 1
            measured.entries += entries_of_run(phase, joined, started, None)
            continue
        if not joined <= (started or ended) <= ended:
            measured.count["runs that end too early"] += 1
            continue
        measured.entries += entries_of_run(phase, joined, started, ended)
        measured.shared.setdefault(phase, set()).update(tickets)
        for what in ("", f" of {phase}"):       # stopped in the queue: it all was queue, and it ran 0 hours
            measured.add("queue" + what, assignment, run["agent"], joined, started or ended)
            measured.add("running" + what, assignment, run["agent"], started or ended, ended)


def add_questions(measured, assignment, questions):
    for question in questions:
        measured.count["questions"] += 1
        asked, answered = moment(question["asked_at"]), question["wait_ended_at"] and moment(question["wait_ended_at"])
        if answered is None:
            measured.open.append("a question")
            measured.entries.append(Entry(asked, None, ASKED, "person"))
            continue
        if answered < asked:
            measured.count["questions that end too early"] += 1
            continue
        measured.add("waiting", assignment, question["agent"], asked, answered)
        measured.entries.append(Entry(asked, answered, ASKED, "person"))
        if question["working_time_during_wait"] is None:
            measured.count["questions without working hours"] += 1
            continue
        for start, end in spans_of(question["working_time_during_wait"]) or [(asked, asked)]:
            measured.add("waiting in working hours", assignment, question["agent"], start, end)


def tokens_of(db, assignment):
    """[(step, subagent, role, its four numbers)] of an assignment; the numbers are None when the log is gone."""
    return [(r["step_id"], r["subagent_id"], r["role"], None if r["output_tokens"] is None else [r[f] for f in TOKENS]) for r in db.execute(
        "SELECT step_tokens.* FROM step_tokens JOIN steps USING (step_id) WHERE assignment = ? AND withdrawn_reason IS NULL", (assignment,))]


def amounts(entries, rows, tokens):
    """Give each span its tokens and lines in words: `40M tokens, 412 lines added, 95 removed`."""
    lines = {r["step_id"]: r for r in rows}
    for entry in entries:
        if entry.kind != "step" or entry.end is None:
            continue
        spent = sum(sum(numbers) for step, _, _, numbers in tokens if step == entry.step and numbers)
        entry.amounts = ", ".join([f"{short_number(spent)} tokens"] * (spent > 0) + in_lines(
            lines[entry.step]["lines_added"], lines[entry.step]["lines_removed"]) * (lines[entry.step]["lines_added"] is not None))


def in_lines(added, removed):
    line = lambda n: f"{n} line{'' if n == 1 else 's'}"  # noqa: E731
    return ([f"{line(added)} added"] if added else []) + ([f"{removed if added else line(removed)} removed"] if removed else [])


def short_number(n):
    """812, 40k, 3.1M: readable, and at least two digits of it are right."""
    for size, sign in ((1_000_000, "M"), (1_000, "k")):
        if n >= size * 0.9995:
            return f"{n / size:.1f}".removesuffix(".0") + sign
    return str(n)


def lines_changed(db, assignments):
    """(lines of code added and removed for this ticket, or None; sentences for the notes). It is the difference from
    the first step to the last, and not the sum of the steps: what was written and taken out again is no change. With
    several tickets an assignment gives each an even part."""
    total, notes, unknown, early, late = [0] * 4, [], [], 0, 0
    for assignment, rows, tickets in assignments:
        known = [r for r in rows if r["branch_lines_added"] is not None]
        if not known:
            unknown.append(assignment)
            continue
        early += sum(r["git_commit"] is None for r in rows)
        late += rows[0]["git_commit"] is None
        for n, f in enumerate(BRANCH_LINES):
            total[n] += known[-1][f] / len(tickets)
    if len(unknown) == len(assignments):
        return None, []
    added, removed, tests_added, tests_removed = map(round, total)
    notes.append(f"Lines of code: {added} added, {removed} removed (tests: {tests_added} added, {tests_removed} removed).")
    if unknown:
        notes.append(f"Lines not known for {', '.join(unknown)}.")
    if early:
        notes.append(f"{early} step{' was' if early == 1 else 's were'} saved without a commit, so the lines from there to the next step are "
                     "not known" + (", and the work counts from the last commit before it began." if late else "."))
    return added + removed, notes


def tokens_spent(db, assignments):
    """(tokens of this ticket, all four kinds, or None; sentences for the notes)."""
    sums_by_kind, sides, gone, unnamed, elsewhere = [0] * 4, {}, set(), 0, set()
    for assignment, rows, tickets in assignments:
        tokens = tokens_of(db, assignment)
        for _, subagent, role, numbers in tokens:
            if numbers is None:
                gone.add(subagent)
                continue
            for n, number in enumerate(numbers):
                sums_by_kind[n] += number / len(tickets)
            side = role.removesuffix("'s helper")
            sides[side] = sides.get(side, 0) + sum(numbers) / len(tickets)
            elsewhere |= {r[0] for r in db.execute("SELECT DISTINCT assignment FROM step_tokens JOIN steps USING (step_id) WHERE subagent_id = ? "
                                                   "AND assignment <> ?", (subagent, assignment))}
        unnamed += sum(r["recorded_by_subagent_id"] is None for r in rows)
    notes = []
    if sides:
        written, cached, read, output = (short_number(round(n)) for n in sums_by_kind)
        notes.append(f"Tokens: {written} new input, {cached} written to the cache, {read} read from it, {output} output ("
                     + ", ".join(f"{side} {short_number(round(n))}" for side, n in sorted(sides.items())) + ").")
    if gone:
        notes.append(f"The log of {len(gone)} subagent{'' if len(gone) == 1 else 's'} is gone, so tokens are missing.")
    if unnamed and sides:
        notes.append(f"Nobody is known for {unnamed} step{'' if unnamed == 1 else 's'}, so tokens may be missing.")
    if elsewhere:
        notes.append(f"Tokens used at the same time for {', '.join(sorted(elsewhere))} are divided evenly.")
    return round(sum(sums_by_kind)) if sides else None, notes


def statistics(db, code):
    """The row of ticket_statistics for one ticket, with its models and efforts, out of everything recorded."""
    names = [r[0] for r in db.execute("SELECT DISTINCT assignment FROM assignment_tickets WHERE ticket_code = ? ORDER BY 1", (code,))]
    assignments = [(name, steps_of(db, name), tickets_of(db, name)) for name in names]
    measured, unknown, engineer_models, efforts, lines = Measured(), [], set(), set(), []
    for assignment, rows, tickets in assignments:
        prefix = f"{assignment}: " if len(names) > 1 else ""
        measured.entries = []
        add_clocks(measured, assignment, rows, prefix)
        add_test_runs(measured, assignment, db.execute("SELECT * FROM test_runs WHERE assignment = ? ORDER BY test_run_id", (assignment,)), tickets)
        add_questions(measured, assignment, db.execute("SELECT * FROM questions WHERE assignment = ? AND withdrawn_reason IS NULL", (assignment,)))
        engaged = db.execute("SELECT * FROM engagements WHERE assignment = ?", (assignment,)).fetchall()
        engineer_models |= {e["model"] for e in engaged if e["model"]}
        efforts |= {e["reasoning_effort"] for e in engaged if e["reasoning_effort"]}
        if any(s["step"].endswith(("declined", "accepted")) for s in rows) and (
                not engaged or not all(e["model"] and e["reasoning_effort"] for e in engaged)):
            unknown.append(assignment)
        amounts(measured.entries, rows, tokens_of(db, assignment))
        marks = sorted(moment(r["happened_at"]) for r in rows)
        line = in_order(measured.entries, marks)
        if line:
            lines.append((min([*marks[:1], *(e.start for e in measured.entries)]), prefix + line))
    by_phase = [f"{phase}: {measured.hours(f'queue of {phase}'):.2f} h in queue, {measured.hours(f'running of {phase}'):.2f} h running"
                + (f", shared with {', '.join(sorted(tickets - {code}))}" if tickets - {code} else "")
                for phase, tickets in sorted(measured.shared.items())]
    merged = [r[0] for r in db.execute("SELECT merged_at FROM tickets WHERE upper(code) = ? AND merged_at IS NOT NULL", (code,))]
    changed, about_lines = lines_changed(db, assignments)
    spent, about_tokens = tokens_spent(db, assignments)
    divided = sorted({ticket for _, _, tickets in assignments for ticket in tickets} - {code})
    if divided and (changed is not None or spent is not None):
        about_tokens.append(f"Lines and tokens are divided evenly with {', '.join(divided)}.")
    return {
        "ticket_code": code,
        "plan_writing_hours": measured.hours("plan writing"), "plan_review_hours": measured.hours("plan review"),
        "plan_review_rounds": measured.rounds["plan"] or None,
        "implementation_hours": measured.hours("implementation"), "code_review_hours": measured.hours("code review"),
        "code_review_rounds": measured.rounds["code"] or None,
        "test_queue_hours": measured.hours("queue"), "test_running_hours": measured.hours("running"),
        "waiting_for_people_hours": measured.hours("waiting"),
        "waiting_for_people_working_hours": measured.hours("waiting in working hours"),
        "tests_by_phase": "\n".join([*by_phase, ELSEWHERE]) if names else None,
        "steps_in_order": "\n".join([line for _, line in sorted(lines)] + [
            f"merge: {day}, the time is not measured" for day in merged[:1]]) if lines else None,
        "lines_of_code_changed": changed, "tokens_used": spent,
        "measurement_notes": " ".join([*notes_about(measured, len(names), unknown, {"lines of code": changed, "tokens": spent}),
                                       *about_lines, *about_tokens]) if names else None,
        "engineer_models": sorted(engineer_models), "engineer_reasoning_effort": sorted(efforts, key=effort_rank),
    }


def notes_about(measured, assignments, unknown, others):
    """What is missing, in sentences, after how many assignments all is measured over."""
    count = measured.count

    def of_all(what, every):
        return f"{count[what]} of {count[every]} {every[:-1] if count[every] == 1 else every}"
    notes = [f"Measured over {assignments} assignment{'' if assignments == 1 else 's'}.", *measured.gaps]
    if count["runs without an end"]:
        notes.append(of_all("runs without an end", "runs").replace(" run", " test run") + (
            " has no end." if count["runs without an end"] == 1 else " have no end."))
    if count["runs that end too early"]:
        notes.append(of_all("runs that end too early", "runs").replace(" run", " test run") + " ended before it started and is not counted.")
    if count["questions that end too early"]:
        notes.append(of_all("questions that end too early", "questions") + " ended before it was asked and is not counted.")
    if count["questions without working hours"]:
        notes.append("The working hours are not known for " + of_all("questions without working hours", "questions") + ".")
    if unknown:
        notes.append(f"Model or effort unknown for {', '.join(unknown)}.")
    if measured.open:
        notes.append(f"Still open: {', '.join(dict.fromkeys(measured.open))}.")
    unrecorded = [name for what, name in [(k, k) for k in KIND.values()] + [("queue", "tests"), ("waiting", "questions")]
              if measured.hours(what) is None and name not in measured.open and not (what == "waiting" and "a question" in measured.open)]
    unrecorded += [name for name, number in others.items() if number is None]
    if unrecorded:
        notes.append(f"Nothing recorded for: {', '.join(unrecorded)}.")
    return notes


def effort_rank(e):
    order = ("low", "medium", "high", "xhigh", "max")
    return (order.index(e) if e in order else len(order), e)


def from_the_start(db, code):
    """Whether the ticket's work was recorded from its start: its first saved step is one."""
    first = db.execute("SELECT step FROM steps WHERE withdrawn_reason IS NULL AND assignment IN (SELECT assignment FROM assignment_tickets "
                       "WHERE ticket_code = ?) ORDER BY step_id LIMIT 1", (code,)).fetchone()
    return first is not None and first[0].endswith("started")


def show(args):
    wanted = codes(args.ticket)
    if not wanted or len(wanted) > 1:
        raise Refused(f"{args.ticket!r} is no ticket code")
    db = open_database()
    db.execute("BEGIN")
    s = statistics(db, wanted[0])
    if s["measurement_notes"] is None:
        print(f"{wanted[0]}: nothing recorded")
        return
    for f in tt.STATISTICS:
        v = ", ".join(s[f]) if isinstance(s[f], list) else f"{s[f]:.2f}" if isinstance(s[f], float) else s[f]
        print(f"{f.replace('_', ' ')}: {'-' if v in (None, '') else v}".replace("\n", "\n    "))
    if not from_the_start(db, wanted[0]):
        print("\nNone of this goes to the tracker: the first saved step is not the start of a plan or of code.")
    for r in db.execute("SELECT DISTINCT assignment FROM assignment_tickets WHERE ticket_code = ? ORDER BY 1", (wanted[0],)):
        print(f"\n{label(db, r[0])}")
        for x in steps_of(db, r[0]):
            print(f"  step {x['step_id']}  {x['happened_at']}  {x['step']}  {x['agent'] or '-'}")
        for q in db.execute("SELECT * FROM questions WHERE assignment = ? AND withdrawn_reason IS NULL", (r[0],)):
            print(f"  question {q['question_id']}  {q['asked_at']}  until {q['wait_ended_at'] or 'open'}  {q['agent'] or '-'}")


def shell_calls(log):
    """{id: [when, until when, the command]} of every shell call in one log, None as long as it has no result."""
    calls = {}
    with log.open("rb") as f:
        for line in f:
            if b'"tool_use"' not in line and b'"tool_result"' not in line:
                continue
            try:
                r = json.loads(line)
                when, content = datetime.fromisoformat(r["timestamp"]), r["message"]["content"]
            except (ValueError, KeyError, TypeError):
                continue
            for part in content if isinstance(content, list) else ():
                if part.get("name") == "Bash":      # a brief that quotes the command is none
                    calls[part.get("id")] = [when, None, str((part.get("input") or {}).get("command"))]
                elif part.get("type") == "tool_result" and part.get("tool_use_id") in calls:
                    calls[part["tool_use_id"]][1] = when
    return calls


def name_recorders(db):
    """Save which subagent recorded each step of the last days, found by the shell call that was running then and names the
    step and its folder. No variable says it to the command itself, and its log does not yet: a call may start seconds before
    its own line is written. The main sessions' logs are asked too, and where two fit, or a main session, the field stays empty."""
    rows = db.execute("SELECT * FROM steps WHERE recorded_by_subagent_id IS NULL AND agent IS NOT NULL AND happened_at > ?",
                      (stamp(now() - timedelta(days=NAMED_DAYS)),)).fetchall()
    root, found = Path(os.path.realpath(os.path.expanduser(paths.host()["agents_root"]))), {}
    for agent in {r["agent"] for r in rows}:
        mine = [r for r in rows if r["agent"] == agent]
        first = min(moment(r["happened_at"]) for r in mine).timestamp()
        for log in root.glob(f"{agent}/.claude/projects/*/**/*.jsonl"):
            try:
                calls = shell_calls(log).values() if log.stat().st_mtime >= first else ()
            except OSError:
                continue
            for r in mine:
                at, (subject, step) = moment(r["happened_at"]), r["step"].split()
                words = [r["assignment"].split("/")[-1], *([f"{subject}-ready", "--received"] if step == "received" else [f"{subject}-{step}"])]
                for begun, ended, command in calls:
                    if begun < at + timedelta(seconds=1) and (ended or begun + timedelta(seconds=CALL_SECS)) >= at and all(w in command for w in words):
                        found.setdefault(r["step_id"], set()).add(log)
    with writing(db):
        db.executemany("UPDATE steps SET recorded_by_subagent_id = ? WHERE step_id = ?", [
            (log.stem.removeprefix("agent-"), step) for step, logs in found.items() if len(logs) == 1 for log in logs
            if log.parent.name == "subagents"])


# ------------------------------------------------------------------ lines of code

def folder_of(assignment):
    """The worktree of an assignment, or None when it is gone."""
    home, _, name = assignment.rpartition("/")
    folder = Path(os.path.realpath(os.path.expanduser(paths.host()["agents_root"]))) / home / "workspaces" / name
    return folder if home and (folder / ".git").exists() else None


def count_lines(db, assignment, root, until):
    """Save what the branch changed in every span that has ended, and up to every step, where that is not known yet. It is
    asked with every step, because the folder is gone soon after the last one. A step whose commit is its own base says
    nothing: the branch has either nothing of its own or landed."""
    counted = config().get("lines_of_code")
    rows = steps_of(db, assignment)
    known = {r["step_id"]: r for r in rows if r["git_commit"] and r["git_base_commit"]}
    if not counted or not known:
        return
    found = []

    def save(names, step, numbers):
        found.append((f"UPDATE steps SET {', '.join(f'{f} = ?' for f in names)} WHERE step_id = ?", (*numbers, step)))
    try:
        for span in spans(rows):
            first, last = known.get(span.step), known.get(span.last)
            if first and last and first["lines_added"] is None and last["git_commit"] != last["git_base_commit"]:
                save(LINES, first["step_id"], lines_between(root, first["git_commit"], last, counted, until))
        own = [r for r in known.values() if r["git_commit"] != r["git_base_commit"]]
        if all(r["branch_lines_added"] is not None for r in own):
            own = []        # nothing to find out, so nothing to ask Git
        # Where the work began. A first step without a commit is from before they were saved: the last one before it then.
        begin, before, kept = rows[0]["git_commit"], None, [0] * 4      # `before`: the last step, with its numbers
        begin = begin or own and git(root, "rev-list", "-1", "--first-parent", f"--before={rows[0]['happened_at']} +0000",
                             next(iter(known.values()))["git_commit"], until=until)
        for r in own:
            if before and landed(root, before[0], r, until):
                # What it had then is in the base now, so this and every later step count from there, on top of it.
                begin, kept = before[0]["git_commit"], before[1]
            numbers = [r[f] for f in BRANCH_LINES]
            if None in numbers:
                numbers = [a + b for a, b in zip(kept, lines_between(root, begin, r, counted, until))]
                save(BRANCH_LINES, r["step_id"], numbers)
            before = r, numbers
    except (OSError, ValueError, subprocess.SubprocessError):
        pass        # what is missing is asked for again with the next step and in the night
    if found:
        with writing(db):
            for statement, values in found:
                db.execute(statement, values)


def contains(root, commit, other, until):
    return git(root, "merge-base", commit, other, until=until) == other


def landed(root, before, later_step, until):
    """Whether what the branch had at the step `before` is on a long-lived branch by now: its commits are, or, when they
    were squashed, rebased or only made after that step, merging that step there would change nothing."""
    base_commit = later_step["git_base_commit"]
    if base_commit == before["git_base_commit"]:
        return False
    name, parents = git(root, "log", "-1", "--format=%cn%x09%P", before["git_commit"], until=until).split("\t")
    head = parents.split()[0] if name == SKILL else before["git_commit"]
    if head != before["git_base_commit"] and contains(root, base_commit, head, until):
        return True
    try:
        tree = git(root, "merge-tree", "--write-tree", "--no-messages", base_commit, before["git_commit"], until=until)
    except subprocess.CalledProcessError as e:
        if e.returncode != 1:
            raise
        return False        # both changed the same lines
    return tree == git(root, "rev-parse", base_commit + "^{tree}", until=until)


def merged(root, start, other, until, *since):
    """The commit `start` with what `other` brings. Where both changed the same lines, those of `start` stay."""
    try:
        tree = git(root, "merge-tree", "--write-tree", "--no-messages", "-X", "ours", *since, start, other, until=until)
    except subprocess.CalledProcessError as e:
        if e.returncode != 1:
            raise
        tree = os.fsdecode(e.stdout)        # one side deleted what the other changed: the tree stands in the first line all the same
    return git(root, "commit-tree", tree.split()[0], "-p", start, "-m", "what came in from elsewhere", until=until)


def lines_between(root, start, last, counted, until):
    """What the branch itself changed from the commit `start` to the step `last`, as LINES. What came in from elsewhere is
    merged into the start first, so the difference does not hold it: the long-lived branch, however it came in, and of
    every other branch that was merged what it brought. Lines that both had changed are the branch's own as it left them."""
    base_commit, end = last["git_base_commit"], last["git_commit"]
    for line in git(root, "rev-list", "--reverse", "--first-parent", "--merges", "--parents", f"{start}..{end}", until=until).splitlines():
        _, own, *others = line.split()
        for other in others:
            if not contains(root, base_commit, other, until) and not contains(root, start, other, until):
                start = merged(root, start, other, until, f"--merge-base={git(root, 'merge-base', own, other, until=until)}")
    if not contains(root, start, base_commit, until):
        start = merged(root, start, base_commit, until)
    numbers, parts = [0] * 4, iter(git(root, "diff", "--numstat", "-z", "-M", start, end, until=until).split("\0"))
    for part in parts:
        if not part:
            continue
        added, removed, path = part.split("\t")
        if not path:                            # it was moved: the old name and the new one follow
            _, path = next(parts), next(parts)
        if added == "-" or Path(path).suffix.lower() not in SOURCE_ENDINGS or any(re.search(p, path) for p in counted["not_counted"]):
            continue
        place = 2 if any(re.search(p, path) for p in counted["tests"]) else 0
        numbers[place] += int(added)
        numbers[place + 1] += int(removed)
    return numbers


# ------------------------------------------------------------------ tokens

def answers(log):
    """{message id: (when, its four numbers of tokens)}. An answer stands in the log once per part. It belongs where its first
    part stands: the last one is often the call that records the next step."""
    found = {}
    with log.open("rb") as f:
        for line in f:
            if b'"usage"' not in line:
                continue
            try:
                r = json.loads(line)
                usage, message, when = r["message"]["usage"], r["message"]["id"], datetime.fromisoformat(r["timestamp"])
                found[message] = found.get(message, (when,))[0], [int(usage.get(n) or 0) for n in TOKENS.values()]
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
    return found


def people_of(db, every):
    """{subagent: {assignment: "engineer" or "expert"}}, from who recorded which step and who was named as the engineer."""
    people = {}
    for assignment, rows in every.items():
        for r in db.execute("SELECT DISTINCT subagent_id FROM engagements WHERE assignment = ?", (assignment,)):
            people.setdefault(r[0], {})[assignment] = "engineer"
        for r in rows:
            if r["recorded_by_subagent_id"]:
                people.setdefault(r["recorded_by_subagent_id"], {}).setdefault(
                    assignment, "engineer" if r["step"].endswith(("started", "ready")) else "expert")
    return people


def with_helpers(person, folder, people, since):
    """[(subagent, its log, whether it is a helper)] of a person and of everybody it started since then, whom those started
    too. Who has a part in a ticket himself is nobody's helper. A log that is not there is None."""
    started = {}
    for meta in folder.glob("agent-*.meta.json"):
        try:
            if meta.stat().st_mtime >= since.timestamp():
                started.setdefault(json.loads(meta.read_text(encoding="utf-8")).get("parentAgentId"), []).append(
                    meta.name.removeprefix("agent-").removesuffix(".meta.json"))
        except (OSError, ValueError, AttributeError):
            continue
    team = [person]
    for one in team:        # it grows while it is read
        team += [s for s in started.get(one, []) if s not in people and s not in team]
    logs = [(s, folder / f"agent-{s}.jsonl", s != person) for s in team]
    return [(s, log if log.exists() else None, helper) for s, log, helper in logs]


def span_at(when, rows, entries, side):
    """The step whose span an answer at this time belongs to, or None outside the work. It belongs to one span only: an
    engineer's to the work, an expert's to the review, and to what runs beside it when there is none. In a gap between two
    spans it is the last step before it."""
    there = [e for e in entries if e.start <= when and (e.end is None or when < e.end)]
    if there:
        return max(there, key=lambda e: ((e.words == "review") == (side == "expert"), e.start)).step
    before = [r["step_id"] for r in rows if moment(r["happened_at"]) <= when]
    return before[-1] if before and when < moment(rows[-1]["happened_at"]) else None


def count_tokens(db):
    """Save what each subagent used in each span. Who has a part in an assignment that is not finished and counted is read, for
    all his assignments. An answer counts once, by its id. When it falls into several assignments of one subagent, each
    gets an even part. Whose log is gone keeps what was read before, or gets a row without numbers, which the notes name."""
    every = {r[0]: steps_of(db, r[0]) for r in db.execute("SELECT DISTINCT assignment FROM steps WHERE withdrawn_reason IS NULL").fetchall()}
    counted = {r[0]: r[1] for r in db.execute("SELECT assignment, MIN(counted_at) FROM step_tokens JOIN steps USING (step_id) GROUP BY 1")}
    limit, at = stamp(now() - timedelta(days=COUNTED_DAYS)), stamp(now())
    todo = {a for a, rows in every.items() if rows[-1]["happened_at"] >= limit and not (
        all(c.state is None for c in replay(rows).values()) and counted.get(a, "") > rows[-1]["happened_at"])}
    people = people_of(db, every)
    logs = {log.stem.removeprefix("agent-"): log for log in Path(os.path.realpath(os.path.expanduser(
        paths.host()["agents_root"]))).glob("*/.claude/projects/*/*/subagents/agent-*.jsonl")}
    entries, seen, used_per_step, gone = {a: spans(rows) for a, rows in every.items()}, set(), {}, []
    for person, sides in people.items():
        if not todo.intersection(sides):
            continue
        since = min(moment(every[a][0]["happened_at"]) for a in sides)
        team = with_helpers(person, logs[person].parent, people, since) if person in logs else [(person, None, False)]
        for subagent, log, helper in team:
            role = {a: side + "'s helper" * helper for a, side in sides.items()}
            if log is None:
                gone += [(a, subagent, role[a]) for a in sides]
                continue
            for a in sides:         # the finished ones too: their part gets smaller when a new one had some of it
                used_per_step[a, subagent, role[a]] = {}
            for message, (when, numbers) in answers(log).items():
                if message in seen:
                    continue            # a copy of a conversation holds the answers it began with
                seen.add(message)
                places = {a: step for a, side in sides.items() if (step := span_at(when, every[a], entries[a], side))}
                for a, step in places.items():
                    sums = used_per_step[a, subagent, role[a]].setdefault(step, [0] * len(TOKENS))
                    for n, number in enumerate(numbers):
                        sums[n] += number / len(places)
    insert = f"INSERT INTO step_tokens (step_id, subagent_id, role, {', '.join(TOKENS)}, counted_at) VALUES ({', '.join('?' * (4 + len(TOKENS)))})"
    mine = "subagent_id = ? AND step_id IN (SELECT step_id FROM steps WHERE assignment = ?)"
    with writing(db):
        for (a, subagent, role), sums in used_per_step.items():
            db.execute(f"DELETE FROM step_tokens WHERE {mine}", (subagent, a))
            db.executemany(insert, [(step, subagent, role, *map(round, numbers), at) for step, numbers in sums.items()])
        for a, subagent, role in gone:
            if not db.execute(f"UPDATE step_tokens SET counted_at = ? WHERE {mine}", (at, subagent, a)).rowcount:
                db.execute(insert, (every[a][0]["step_id"], subagent, role, *[None] * len(TOKENS), at))


# ------------------------------------------------------------------ the nightly run

def plain(prop, titles):
    """A field of a Notion page as a text, a number or None."""
    kind = prop["type"]
    v = prop.get(kind)
    if kind in ("title", "rich_text"):
        return "".join(t["plain_text"] for t in v) or None
    if kind in ("select", "status"):
        return v["name"] if v else None
    if kind == "multi_select":
        return ", ".join(o["name"] for o in v) or None
    if kind == "people":
        return ", ".join(p.get("name") or p["id"] for p in v) or None
    if kind == "date":
        return v["start"][:10] if v else None
    if kind == "relation":
        if prop.get("has_more"):
            raise Unreadable("it links to more pages than Notion returns with a ticket")
        return ", ".join(titles(r["id"]) for r in v) or None
    if kind in ("number", "url", "email", "phone_number"):
        return v
    raise KeyError(kind)


class Unreadable(Exception):
    """One field of one ticket that cannot be read now, and keeps its last value."""


def read_tracker(cfg, tracker):
    """(the schema, [(page, {column: value})], what could not be read) of every ticket."""
    _, source = tt.database(tracker["notion"]["database_id"])
    names = {c: tt.mapped(tracker).get(f) for c, f in COPIED.items()}
    names.update({c: n for c, n in (cfg.get("copied_fields") or {}).items() if not c.startswith("_")})
    names = {c: n for c, n in names.items() if n not in (None, tt.BODY)}
    said = [f"the tracker has no field {n!r} any more ({c}): the last values stay"
            for c, n in names.items() if n not in source["properties"]]
    names = {c: n for c, n in names.items() if n in source["properties"]}
    if "code" not in names:
        raise tt.Finding("nothing was copied: " + "; ".join(said))
    seen = {}

    def title(page):
        if page not in seen:
            try:
                p = tt.call("GET", f"/v1/pages/{page}")["properties"].values()
                seen[page] = "".join(t["plain_text"] for q in p if q["type"] == "title" for t in q["title"])
            except EnvironmentFault as e:
                if getattr(e, "status", None) not in (403, 404):
                    raise
                seen[page] = None
        if seen[page] is None:
            raise Unreadable("a page it links to is not shared with the integration")
        return seen[page]
    rows = []
    # A page carries only the fields that are asked for by name, and asking for one the tracker lacks is an error.
    asked = "&".join(f"filter_properties={urllib.parse.quote(n)}" for n in sorted(
        {*names.values(), *(n for n in tt.statistics_names(tracker).values() if n in source["properties"])}))
    for page in tt.pages("POST", f"/v1/data_sources/{source['id']}/query?{asked}", {"page_size": 100, "archive_status": "all"}):
        got = {}
        for c, n in names.items():
            try:
                got[c] = plain(page["properties"][n], title)
            except (Unreadable, KeyError) as e:
                why = str(e) if isinstance(e, Unreadable) else "it is of a type this script cannot read"
                said.append(f"{n!r} keeps its last value on {page['id']}: {why}")
        rows.append((page, got))
    return source, rows, said


def copy_tickets(db, rows):
    """Write the copy, and let the measured rows follow a code that was changed in the tracker."""
    said, at = [], stamp(now())
    known = {r["notion_page_id"]: r["code"] for r in db.execute("SELECT notion_page_id, code FROM tickets")}
    live = {page["id"] for page, _ in rows}
    by_code = {(c or "").upper(): p for p, c in known.items() if c and p not in live}   # gone, or made anew under another id
    changed = {}
    for page, got in rows:
        if page["id"] not in known:
            old = by_code.pop((got.get("code") or "").upper(), None)
            if old:
                db.execute("UPDATE tickets SET notion_page_id = ? WHERE notion_page_id = ?", (page["id"], old))
                known[page["id"]] = known.pop(old)
        before, after = (known.get(page["id"]) or "").upper(), (got.get("code") or "").upper()
        if before and after and before != after:
            changed[before] = after
        got = {**got, "copied_at": at}
        db.execute(f"INSERT INTO tickets (notion_page_id, {', '.join(got)}) VALUES (?{', ?' * len(got)}) "
                   f"ON CONFLICT (notion_page_id) DO UPDATE SET {', '.join(f'{c} = excluded.{c}' for c in got)}",
                   (page["id"], *(float(v) if c == "rank" and v is not None else v for c, v in got.items())))
    if changed:
        said += [f"{a} is now {b}: what was recorded for it moved along" for a, b in changed.items()]
        for table in ("assignment_tickets", "ticket_statistics"):
            # In one statement, so that two codes that were swapped do not end up as one.
            db.execute(f"UPDATE {table} SET ticket_code = '=' || ticket_code WHERE ticket_code IN ({', '.join('?' * len(changed))})",
                       list(changed))
            db.executemany(f"UPDATE OR REPLACE {table} SET ticket_code = ? WHERE ticket_code = '=' || ?",
                           [(b, a) for a, b in changed.items()])
    said += [f"{c or 'a ticket without a code'} is no longer in the tracker: its last values stay"
             for p, c in known.items() if p not in live]
    return said


def summed(db):
    """{code: its statistics} for every ticket with something recorded. All are empty where the work began before it was
    recorded. It reads one state of the database and holds up no writer: with many runs this takes seconds."""
    db.execute("BEGIN")
    try:
        return worked_out(db)
    finally:
        db.execute("COMMIT")


def worked_out(db):
    every = {r[0] for r in db.execute("SELECT ticket_code FROM assignment_tickets UNION SELECT ticket_code FROM ticket_statistics")}
    recorded = {}
    for code in sorted(every):
        recorded[code] = {**(statistics(db, code) if from_the_start(db, code) else dict.fromkeys(tt.STATISTICS)), "ticket_code": code}
    return recorded


def save(db, recorded):
    # By name: a field that complete() added later stands last in the file, wherever TABLES has it.
    names = [f.split()[0] for f in TABLES["ticket_statistics"]]
    db.executemany(f"INSERT OR REPLACE INTO ticket_statistics ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
                   [[s[f] for f in names] for s in recorded.values()])


def in_notion(prop):
    """The value a statistics field has in the tracker now."""
    v = prop.get(prop["type"])
    if prop["type"] == "multi_select":
        return sorted(o["name"] for o in v)
    return v if prop["type"] == "number" else "".join(t["plain_text"] for t in v)


def for_notion(kind, v):
    if kind == "multi_select":
        return {kind: [{"name": x} for x in v or []]}
    return {kind: v} if kind == "number" else tt.value({"type": kind}, None, v or "")


def empty(v):
    return v is None or v == "" or v == []


def loss(have, want, may_shrink=False):
    """What writing `want` over `have` would lose, in words, or None. In a text it is a kind of test and its hours; the
    line of steps and the notes are worked out anew each time, and stay or go with the rest of their ticket. Lines and
    tokens may shrink: a review has code taken out again, and tokens are shared with a ticket that came later."""
    if empty(have):
        return None
    if empty(want):
        return "become empty"
    if may_shrink:
        return None
    if isinstance(have, list):
        gone = sorted(set(have) - set(want))
        return f"lose {', '.join(gone)}" if gone else None
    if isinstance(have, str):
        before, after = ({k: (float(q), float(r)) for k, q, r in re.findall(r"^(.+?): ([\d.]+) h in queue, ([\d.]+) h running", t, re.M)}
                         for t in (have, want))
        gone = [k for k, h in before.items() if k not in after or any(a < b for a, b in zip(after[k], h))]
        return f"lose hours of {', '.join(gone)}" if gone else None
    return f"go from {have:g} to {want:g}" if want < have else None


def fill(args):
    tracker = tracker_config()
    cfg = config()
    wrong = tt.config_findings(tracker) + config_findings(cfg, tracker)
    if wrong:
        raise Refused("config.json: " + "; ".join(wrong))
    accepted = [c for text in args.accept_smaller for c in codes(text) or [text]]
    db = open_database()
    bad = sound(db)
    if bad:
        raise EnvironmentFault(f"SQLite's own check of the database does not pass, so nothing was read, written or backed up: {bad}. "
                               f"Put the last good copy back with `create --from` ({paths.agent_home() / 'state' / SKILL})")
    source, rows, said = read_tracker(cfg, tracker)
    with writing(db):
        said += copy_tickets(db, rows)
    name_recorders(db)
    for assignment in [r[0] for r in db.execute("SELECT DISTINCT assignment FROM steps WHERE withdrawn_reason IS NULL")]:
        folder = folder_of(assignment)
        if folder:
            count_lines(db, assignment, folder, time.monotonic() + LOOKING_SECS)
    count_tokens(db)
    recorded = summed(db)
    with writing(db):
        save(db, recorded)
    late = [code for code, s in recorded.items() if s["measurement_notes"] is None]
    print(f"COPIED {len(rows)} tickets. {len(recorded) - len(late)} tickets have numbers"
          + (f". No numbers, because their first saved step is not a start: {', '.join(late)}" if late else ""))
    if args.apply:
        backup = paths.agent_home() / "state" / SKILL / f"{DAYS[now().weekday()]}.sqlite3"
        backup.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        copy_database(db, backup)
        print(f"BACKED UP to {backup}")
    names = tt.statistics_names(tracker)
    if names:
        absent, wrong = tt.statistics_findings(tracker, source)
        if absent or wrong:
            raise tt.Finding("nothing was written in the tracker: " + "; ".join(([
                f"it has no field {', '.join(repr(names[f]) for f in absent)} (`task_tracker.py setup` adds them)"] if absent else []) + wrong))
        said += write_back(db, args.apply, names, rows, recorded, accepted)
    else:
        print("the tracker's config names no statistics_fields, so the numbers stay in the database")
    print("\n".join([f"LIST {s}" for s in said] + [f"FORGOTTEN {s}" for s in forgotten(db, cfg)]))


def write_back(db, apply, names, rows, recorded, accepted):
    """Put the numbers on the tickets, only what differs; what was left alone, and why."""
    said, pages, wrote = [], {}, 0
    for page, got in rows:
        if got.get("code"):
            pages.setdefault(got["code"].upper(), []).append(page)
    nothing = dict.fromkeys(tt.STATISTICS)
    for code in sorted({*recorded, *pages}):
        here = pages.get(code, [])
        if len(here) != 1:
            if code in recorded and recorded[code]["measurement_notes"]:
                said.append(f"{code}: " + ("the tracker does not know this code" if not here else
                                           f"{len(here)} tickets have this code, so none was written"))
            continue
        want, props = recorded.get(code, nothing), here[0]["properties"]
        have = {f: in_notion(props[n]) for f, n in names.items()}
        lost = [f"{names[f]} would {what}" for f in names if (what := loss(have[f], want[f], f in tt.MAY_SHRINK))]
        if lost and code not in accepted:
            said.append(f"{code} was left alone: {'; '.join(lost)}. If that is right: fill --apply --accept-smaller {code}")
            continue
        change = {n: for_notion(tt.STATISTICS[f][0], want[f]) for f, n in names.items() if not (
            empty(want[f]) and empty(have[f]) or (sorted(want[f]) if isinstance(want[f], list) else want[f]) == have[f])}
        if not change:
            continue
        wrote += 1
        if not apply:
            print(f"WOULD WRITE {code}: {', '.join(change)}")
            continue
        try:
            tt.call("PATCH", f"/v1/pages/{here[0]['id']}", {"properties": change})
        except EnvironmentFault as e:
            if getattr(e, "status", None) not in (400, 404, 409):
                raise
            said.append(f"{code} was not written: {e}")
            continue
        print(f"WROTE {code}: {', '.join(change)}")
    if apply:   # a ticket whose rows moved away and whose numbers were let go is done
        with writing(db):
            db.executemany("DELETE FROM ticket_statistics WHERE ticket_code = ? AND measurement_notes IS NULL",
                           [(c,) for c in accepted])
    print(f"{wrote} tickets {'written' if apply else 'would be written'}"
          + ("" if apply else ". NOTHING WAS WRITTEN in the tracker. Run it again with --apply to do this."))
    return said


def forgotten(db, cfg):
    """What looks like a step nobody recorded, one line each, the agent first."""
    limit = now() - timedelta(days=cfg["report_after_days"])
    out = []
    done = set()
    for r in db.execute("SELECT DISTINCT assignment FROM steps WHERE withdrawn_reason IS NULL ORDER BY 1").fetchall():
        a, rows = r[0], steps_of(db, r[0])
        clocks, agent = replay(rows), rows[-1]["agent"] or "-"
        if any(s["step"] == "code accepted" for s in rows):
            done |= set(tickets_of(db, a))
        for c in clocks.values():
            if c.state and not c.implied and c.since < limit:
                out.append(f"{agent}: {label(db, a)}: {KIND[c.subject, c.state]} open since {short(c.since)} UTC")
        if not tickets_of(db, a) and not begun_before(db, a) and moment(rows[-1]["happened_at"]) >= limit:
            out.append(f"{agent}: {a} has steps and no ticket: if its work is new, add `tickets:` to its workspace.md")
    for q in db.execute("SELECT * FROM questions WHERE wait_ended_at IS NULL AND withdrawn_reason IS NULL AND asked_at < ?",
                        (stamp(limit),)):
        out.append(f"{q['agent'] or '-'}: question {q['question_id']} ({label(db, q['assignment'])}) open since {q['asked_at']} UTC")
    # Only a ticket that was recorded from its start: every other one had begun before, or nobody can tell.
    for r in db.execute("SELECT code, owner, merged_at FROM tickets WHERE code IS NOT NULL AND merged_at IS NOT NULL ORDER BY 1").fetchall():
        if r["code"].upper() not in done and from_the_start(db, r["code"].upper()):
            out.append(f"{r['owner'] or '-'}: {r['code']} was merged on {r['merged_at']} with no accepted code recorded")
    return sorted(out)


# ------------------------------------------------------------------ the command line

class Ordered(argparse.Action):
    """--in, --ticket and --engineer into one list, in the order they were typed (grouped())."""

    def __call__(self, parser, namespace, value, option=None):
        namespace.pairs = [*(getattr(namespace, "pairs", None) or []), (self.dest, value)]


def parser():
    ap = argparse.ArgumentParser(description="How long each step of a ticket took.")
    sub = ap.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("create")
    s.add_argument("--from", dest="source", metavar="BACKUP")
    s.set_defaults(run=create)
    s = sub.add_parser("show")
    s.add_argument("ticket")
    s.set_defaults(run=show)
    s = sub.add_parser("fill")
    s.add_argument("--apply", action="store_true")
    s.add_argument("--accept-smaller", nargs="+", default=[], metavar="CODE")
    s.set_defaults(run=fill)
    rec = sub.add_parser("record").add_subparsers(dest="what", required=True)
    for name in [f"{c}-{s}" for c in CLOCKS for s in STEPS if s != "received"] + ["question"]:
        s = rec.add_parser(name)
        s.add_argument("--in", dest="in", action=Ordered, metavar="FOLDER")
        s.add_argument("--ticket", action=Ordered, metavar="CODE")
        s.add_argument("--engineer", action=Ordered, metavar="ID")
        s.set_defaults(run=record_question if name == "question" else record_step, pairs=[])
        if name == "question":
            s.add_argument("--person", required=True, metavar="CHAT-ID")
            s.add_argument("--message", required=True, metavar="ADDRESS")
        else:
            s.add_argument("--received", action="store_true")
    s = rec.add_parser("answer")
    s.add_argument("--question", type=int, required=True, metavar="N")
    how = s.add_mutually_exclusive_group(required=True)
    how.add_argument("--message", metavar="ADDRESS")
    how.add_argument("--dropped", action="store_true")
    s.set_defaults(run=record_answer)
    s = rec.add_parser("withdraw")
    which = s.add_mutually_exclusive_group(required=True)
    which.add_argument("--step", type=int, metavar="N")
    which.add_argument("--question", type=int, metavar="N")
    s.add_argument("--reason", required=True)
    s.set_defaults(run=record_withdraw)
    s = rec.add_parser("test", help="record_test.sh calls this")
    s.add_argument("event", choices=("joined", "started", "gave-up", "ended"))
    s.add_argument("--run", dest="number", required=True)
    s.add_argument("--at", type=int, required=True)
    s.add_argument("--in", dest="folder", required=True)
    s.add_argument("--command", default="")
    s.set_defaults(run=record_test)
    return ap


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if getattr(args, "what", None) == "test":
            signal.setitimer(signal.ITIMER_REAL, RECORDER_SECS)     # its default action ends this process, whatever hangs
        settle_install(getattr(args, "folder", None) or os.getcwd())
        args.run(args)
    except FleetError as e:
        print({1: "FINDING", 2: "REFUSED"}.get(e.exit_code, "NO VERDICT") + f": {e}", file=sys.stderr)
        return e.exit_code
    except sqlite3.Error as e:
        print(f"NO VERDICT: the database did not take this ({type(e).__name__}: {e}). Nothing of this command was saved: "
              "run it again now, because the time of a step is the time of the command", file=sys.stderr)
        return EnvironmentFault.exit_code
    except (LookupError, TypeError, AttributeError, ValueError) as e:
        # Only the kind of error: its text can hold a value of a ticket, and one of them is a person's own words.
        print(f"NO VERDICT: an answer or a stored value has a shape nobody expected ({type(e).__name__})", file=sys.stderr)
        return EnvironmentFault.exit_code
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    return 0


if __name__ == "__main__":
    sys.exit(main())

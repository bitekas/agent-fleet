#!/usr/bin/env python3
"""How long each step of a ticket took, measured as it happens. Python 3 standard library plus fleetlib, and PyMySQL
where the numbers are in MySQL.

    process_statistics.py create [--from BACKUP]
    process_statistics.py move (--to mysql --connection FILE | --to sqlite)
    process_statistics.py record STEP (--in FOLDER [--engineer ID ...] [--findings N] ... | --ticket CODE ...) [--received]
    process_statistics.py record question --in FOLDER (--person CHAT-ID --message ADDRESS | --agent NAME [--message ADDRESS])
    process_statistics.py record answer --question N [--message ADDRESS | --dropped]
    process_statistics.py record waits-for CODE (--in FOLDER | --ticket CODE)
    process_statistics.py record wait-over CODE (--in FOLDER | --ticket CODE)
    process_statistics.py record errand LINE [--number N] [--helper ID]
    process_statistics.py record errand-done N [--at TIME]
    process_statistics.py record withdraw (--step N | --question N | --wait N | --errand N) --reason TEXT
    process_statistics.py record release VERSION --live-at (DAY | TIME) --commit COMMIT [--link ADDRESS]
    process_statistics.py record folder-tickets --from FILE [--dry-run]
    process_statistics.py show TICKET
    process_statistics.py fill [--apply] [--accept-smaller CODE ...]
    process_statistics.py backup
    process_statistics.py measure [--dry-run]
    process_statistics.py page-settings [--give]

STEP is plan-started, plan-ready, plan-declined, plan-accepted, or the same four for code, or tests-started,
tests-ready, security-review-started, security-review-ready. Test runs are recorded by record_test.sh, never by hand. SKILL.md
says who records what, how every number is calculated and what it does not mean. This header holds what the
code must keep true.

  * EVERY STEP THAT HAPPENED IS SAVED, whatever came before it. A refusal would lose the one true time
    there was. What does not fit is a gap: replay() leaves that time out of the sums and names it.
    The one exception is a folder whose name belongs to other work (refuse_used()): its hours would land on
    the wrong ticket, and at the start of the work a new folder costs nothing.
  * ONE CLOCK PER SUBJECT. replay() is the only place that turns steps into hours and rounds. The plan
    and the code have a clock each, because building often starts while the plan is still in review.
  * A SECURITY REVIEW AND THE WRITING OF TESTS HAVE NO CLOCK. pieces() is the only place that reads their steps. They
    change no hours, no rounds and no lines of the plan and the code, and a security reviewer's tokens never count as
    anybody else's (span_at()).
  * AN OLD NAME IS KNOWN IN ONE PLACE. A security review was an attack once. Such a row stays as it was saved, CALLED gives it its name of
    today when it is read, and nothing behind that knows two names. The old commands go on working, and save the new name.
  * AN OLDER VERSION GOES ON WORKING ON WHAT A LATER ONE HAS STORED: it skips what it does not know, a step with
    known_steps() and a question to nobody in add_questions(), and nothing it does not know is lost.
  * THE LINE OF STEPS HAS NO SILENT GAP. in_order() cuts the time from the first record to the last at every
    change, so each moment stands in it once: under what was measured then, or as "not measured".
  * HOURS ARE ADDED UP OVER THE ASSIGNMENTS of a ticket, also when they ran side by side. Inside one
    assignment, time side by side counts once per agent (hours(), and the keys statistics() gives it).
  * LINES AND TOKENS COUNT ONCE. What falls to several assignments or tickets is divided. What cannot be known (a landed
    branch, a log that is gone) is empty and named, never 0. Lines are counted with the step, because the folder is gone soon.
  * WORK THAT BEGAN BEFORE IT WAS RECORDED HAS NO NUMBERS. Half a ticket's hours look like a quick ticket. fill() writes
    only where the ticket's first saved step is a start, and attach() gives no ticket to a folder with older records.
  * WHERE IT IS SAVED IS store.py's AFFAIR, and no SQL stands here. What every database keeps is written there. For this
    program it means: THE CLOCK IS READ INSIDE `store.writing()`, NOTHING IS WORKED OUT THERE (a recorder waits no longer than
    store.BUSY_SECS), and only `create` and `move` make a database.
  * A STEP IS NOT LOST WITH THE DATABASE. When it cannot be had, record_step() keeps what it read in a file, and says so and
    exits 0, or the agent would record it again. bring_in() saves it later, once, with the time it happened. A test call is kept
    first and saved then, because nobody sees its answer and its process may be ended at any moment. Where nobody ever
    made a database, nothing is kept: files that wait for one would hide that there is none.
  * NOTION'S OWN FIELDS ARE NEVER WRITTEN, and the statistics fields never lose: no empty value over a value,
    no smaller number over a larger one, no model or kind of test less (loss()), unless --accept-smaller names
    the ticket. An empty, new or restored database therefore cannot erase anything.
  * THE COPY OF NOTION IS ALL OR NOTHING: one transaction, after the last page was read.
  * A GOOD BACKUP IS NEVER LOST TO A BAD ONE. back_up() is only called with a database that passed its own check
    (undamaged()), and it deletes old copies after the new one is there: only files with the name it gives, never another.
  * A LOOK AT THE MACHINES CANNOT BE REPEATED. measure() saves each row as soon as its machine has answered, or keeps it in a
    file as a step is kept, and only then brings in what waits. Its clock ends it after MEASURING_SECS, whatever hangs: a timer
    starts no second run beside one that never ends. machines.py says how a look works.
  * WHAT IS COPIED FOR A PAGE HAS NO PART IN THE TRACKER'S FIELDS, and its working hours and folder tickets never give a ticket
    numbers there. Each source is copied for itself (copy_sources()): one that fails is named and the others go on, and only
    what was read in full moves its time in `copies`. A page would show anything else as 0.
  * A PAGE GETS A COPY AND NO WAY IN (hand_to_the_page()): whoever takes it over can change nothing and fill up nothing.
  * request_wording HOLDS A PERSON'S OWN WORDS. No output and no error text of this script carries it, and
    of an agent's log nothing is kept but the model, the effort, the numbers of tokens, the id of who ran a
    recorded step, when an agent worked and in which folder, and when its account was used up. To find these, the
    shell commands, the paths and the times in the log are read. sources.py says what each reader takes.

Exit codes: 0 done; 1 a finding, which the line names; 2 refused, nothing written; 3 no verdict or an
environment fault.
"""

import argparse
import collections
import contextlib
import fcntl
import functools
import hashlib
import ipaddress
import itertools
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(os.path.realpath(__file__)).parent
sys.dont_write_bytecode = True      # the fleet checkout stays as it was checked out
sys.path.insert(0, str(HERE.parent / "task-tracker"))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "availability"))
import availability as working_hours  # noqa: E402
import machines  # noqa: E402
import store  # noqa: E402
import task_tracker as tt  # noqa: E402  (it puts fleetlib on the path)
import sources  # noqa: E402
import waiting  # noqa: E402
from fleetlib import EnvironmentFault, FleetError, Refused, configkeys, hostrecord, paths, services, transports  # noqa: E402
from sources import STAMP, UTC, stamp  # noqa: E402
from store import BRANCH_LINES, LINES  # noqa: E402

SKILL = "process-statistics"
AVAILABILITY = HERE.parent / "availability" / "availability.py"
RECORDER_SECS = 5       # a call from a test's script stops itself after this
MEASURING_SECS = 90     # and a look at the machines after this
LOOKING_SECS = 10       # for the folder's commit; a step is saved without it after that
CALL_SECS = 600         # a call without a result ran no longer than this: its subagent died in it
NAMED_DAYS = 3          # so long fill looks in the logs for the subagent that recorded a step
COUNTED_DAYS = 35       # so long after its last step an assignment that was never finished has its tokens counted anew
LARGEST = 1024 * 1024   # a new file over this is no source file
# What counts as code. A new file with any other ending never goes into Git here: it may be a key or a note.
SOURCE_ENDINGS = frozenset(".astro .bash .c .cc .cjs .clj .cpp .cs .css .dart .ex .exs .go .gradle .graphql .h .hpp .html .java .js .jsx .kt "
                 ".kts .less .lua .m .mjs .mm .php .pl .proto .ps1 .py .r .rb .rs .rules .sass .scala .scss .sh .sql .svelte .swift .tf "
                 ".ts .tsx .vue .zsh".split())
HOUR = "%Y-%m-%dT%H"    # a backup's name, in UTC, before its ending
KEPT_HOURS, KEPT_DAYS = 24, 14      # the newest backups that stay, and the newest days whose first one stays
COPY_WAITS_SECS = 1800  # the nightly run waits so long for an hourly copy that is still running
GIT_SECS = 600          # for one answer of Git about the history of a whole branch
LOOKED_BACK_DAYS = 14   # so far back the deploys are asked for again: one that was red can turn green later
SAVED_AT_ONCE = 50      # summaries in one write; each needs a question to the tracker
SUMMARY_CHARACTERS = 500
NAMED_FOLDERS = 5       # of the folders without a ticket the nightly list names so many of each agent, those with the most hours
LATE_HOURS = 3          # where the hourly backup is installed, a newest one of this age is named every night
TIMER, COPY_TIMER = "process-statistics-backup.timer", "process-statistics-copy.timer"
COPY_LATE_HOURS = 2     # where the hourly copy is installed, one that is older has stopped
PAGE_NUMBERS, PAGE_SETTINGS = "statistics.sqlite3", "settings.json"      # in folder_of_the_page()

CLOCKS = ("plan", "code")
STEPS = ("started", "ready", "received", "declined", "accepted")
KIND = {("plan", "work"): "plan writing", ("plan", "review"): "plan review",
        ("code", "work"): "implementation", ("code", "review"): "code review"}
CLOCKED = {f"{c} {s}" for c in CLOCKS for s in STEPS}
SECURITY = "security review"
PIECES = {"tests": "writing tests", SECURITY: SECURITY}     # work beside the clocks, and what the line of steps calls it
KNOWN = CLOCKED | {f"{p} {s}" for p in PIECES for s in ("started", "ready")}
OLD_NAMES = {f"attack {s}": f"{SECURITY} {s}" for s in ("started", "ready")}
CALLED = {s: s for s in KNOWN} | OLD_NAMES      # a step as it is saved -> its name today
STARTS = ("plan started", "code started", "tests started")  # a security review comes after the work
FINDINGS = {"plan declined": 1, "code declined": 1, f"{SECURITY} ready": 0}     # who says a number of findings, and the least there can be
REVIEWER, OLD_SIDES = "security reviewer", {"attacker": "security reviewer"}    # whose tokens they are, and what such a row was saved with

TOKENS = dict(zip(store.TOKENS, ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")))   # ours -> the log's name

OTHER_PHASE = "other"           # of a test whose command fits no pattern of test_phases
OWN_FIELDS = ("copied_fields", "finder_of_a_bug")      # the blocks of config.json with fields that only this install's tracker has
# column of `tickets` -> the field of /task-tracker it is a copy of. The others stand in OWN_FIELDS.
COPIED = {"code": "code", "name": "short_description", "status": "status", "version": "target_version", "owner": "owner",
          "complexity": "complexity", "effort": "effort", "impact": "impact", "requested_by": "requested_by",
          "approved_by": "approved_by", "acceptance_tester": "acceptance_tester", "request_wording": "request_wording",
          "request_link": "request_link", "merged_at": "merged_at", "merged_to": "merged_to"}
ELSEWHERE = "Not counted: tests on other machines (iOS, CI)."
NO_END = " (no end recorded)"
ASKED = "waiting for a person"      # never who: everybody who reads the tracker would see how fast a colleague answers
ASKED_AGENT = "waiting for another agent"
MANY = 8        # parts in a row without a step; more of them are told as one
MOMENT = timedelta(seconds=30)      # the line of steps is written to the minute, and this rounds to none


def now():
    return datetime.now(UTC).replace(microsecond=0)


def moment(text):
    return datetime.strptime(text, STAMP).replace(tzinfo=UTC)


def short(t, day=True):
    """A time for a reader: no seconds when there are none, no date when it was just said."""
    return t.strftime(("%Y-%m-%d " if day else "") + ("%H:%M:%S" if t.second else "%H:%M"))


# ------------------------------------------------------------------ the install and its database

def agents_root():
    """The folder in which every agent has its home."""
    return Path(os.path.realpath(os.path.expanduser(paths.host()["agents_root"])))


def owner(folder):
    """The home of the agent in whose home the folder lies, or None."""
    root = agents_root()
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
    if "machines" in cfg:
        found += machines.findings(cfg["machines"])
    if not found:
        found += source_findings(cfg) + page_findings(cfg)
    own = [n for block in OWN_FIELDS for f, n in (cfg.get(block) or {}).items() if not f.startswith("_") and n is not None]
    if not all(isinstance(n, str) and n.strip() for n in own):
        found.append(f"{' or '.join(OWN_FIELDS)} gives a name that is neither a text nor null")
    if not found:
        testing = ((cfg.get("page") or {}).get("waiting_for_a_tester") or {"statuses": []})["statuses"]
        found += [f"page.waiting_for_a_tester names {t!r}, which the config.json of task-tracker does not have among the statuses of a ticket that isn't finished" for t in testing if t not in tt.steps(tracker)["to do"]]
    ours = tt.statistics_names(tracker).values()
    found += [f"{n!r} is a statistics field and also copied from the tracker: it would be written over"
              for n in ours if n in [*tt.mapped(tracker).values(), *own]]
    return found


def source_findings(cfg):
    """What is wrong in what the hourly copy needs to know."""
    found = []

    def patterns(name, some, groups=0):
        try:
            if not isinstance(some, list):
                raise TypeError
            if any(re.compile(p).groups < groups for p in some):
                found.append(f"{name} has no group for the name")
        except (TypeError, re.error):
            found.append(f"{name} is not " + ("a regular expression" if groups else "a list of regular expressions"))
    work, deployed = cfg.get("landed_work"), cfg.get("server_releases")
    for name, block in (("landed_work", work), ("server_releases", deployed)):
        if block and not re.fullmatch(r"[\w.-]+/[\w./-]+", str(block["branch"])):
            found.append(f"{name}.branch is not a name like origin/main")
    if work:
        try:
            wrong = [k for k in work["kinds"] if set(k) != {"pattern", "kind"} or k["kind"] not in sources.KINDS]
            patterns("landed_work.kinds", [k["pattern"] for k in work["kinds"]])
        except (TypeError, KeyError):
            wrong = [work["kinds"]]
        if wrong:
            found.append(f"landed_work.kinds is not a list of {{\"pattern\": a regular expression, \"kind\": one of {', '.join(sources.KINDS)}}}")
        if work["agent_in_first_line"] is not None:
            patterns("landed_work.agent_in_first_line", [work["agent_in_first_line"]], groups=1)
    if deployed:
        patterns("server_releases.files", deployed["files"])
        found += [f"server_releases.{k} is not a text" for k in ("workflow", "job", "version_file", "version", "name") if not isinstance(deployed[k], str) or not deployed[k].strip()]
    return found


def page_findings(cfg):
    """What is wrong in what a page needs to know."""
    page, found = cfg.get("page"), []
    if not page:
        return found

    def texts(some):
        return isinstance(some, list) and all(isinstance(t, str) and t.strip() for t in some)
    for key in ("bug_code_pattern", "dropped_name_pattern"):
        try:
            re.compile(page[key])
        except (TypeError, re.error):
            found.append(f"page.{key} is not a regular expression")
    if not texts((page.get("waiting_for_a_tester") or {"statuses": []})["statuses"]):
        found.append("page.waiting_for_a_tester.statuses is not a list of names")
    found += [f"page.{k} is not a list of names" for k in ("planted_mistakes", "reviewing_agent_kinds", "attacking_agent_kinds") if not texts(page[k])]
    found += [f"page.kinds_of_tests.{k} is not a list of names" for k, some in page["kinds_of_tests"].items() if not texts(some)]
    if not found:
        phases = [OTHER_PHASE, *(p["phase"] for p in cfg["test_phases"])]
        named = [p for some in (*page["kinds_of_tests"].values(), page["planted_mistakes"]) for p in some]
        found += [f"page names {p!r}, which is no phase of test_phases" for p in dict.fromkeys(named) if p not in phases]
        found += [f"page.kinds_of_tests names {p!r} twice" for p, n in collections.Counter(p for some in page["kinds_of_tests"].values() for p in some).items() if n > 1]
    for key, parts in (("ticket_link", ("{notion_page_id}",)), ("message_link", ("{channel}", "{digits}"))):
        link = page[key]
        if not isinstance(link, str) or not link.startswith("https://") or sorted(re.findall(r"\{[^{}]*\}", link)) != sorted(parts):
            found.append(f"page.{key} is not an address that begins with https:// and holds {' and '.join(parts)}")
    try:
        names = [entry["name"].lower() for entry in page["may_open"]]
        good = len({*names}) == len(names) and all(names) and all({*entry} == {"name", "devices"} and [*map(ipaddress.ip_address, entry["devices"])]
                                                                  and texts(entry["devices"]) for entry in page["may_open"])
    except (TypeError, KeyError, AttributeError, ValueError):
        good = False
    if not good:
        found.append('page.may_open is not a list of {"name": a name that no other entry has, "devices": [the addresses of his devices]}')
    return found


def tracker_config():
    cfg = tt.config()
    if (cfg.get("tracker") or {}).get("kind") != "notion":
        raise Refused("the install's task tracker is not Notion, so its database has no id to name this one by, and "
                      "nothing can be copied from it: process statistics need a Notion tracker")
    return cfg


def data_file():
    """The path by which the store knows this install's database, whichever it is. One per install: two on one host share the
    folder, and both can have a ticket 7F1."""
    claim = hostrecord.claim_module()
    try:
        d = claim.require_dir(claim.configured_dir())
    except claim.Fault as e:
        raise EnvironmentFault(str(e)) from None
    return str(Path(d) / SKILL / f"{tt.an_id(tracker_config()['notion']['database_id'])}.sqlite3")


def database():
    return store.chosen(data_file())


def open_database(answer_secs=None):
    where = database()
    try:
        return store.open_store(where, answer_secs)
    except store.NoDatabase:
        raise EnvironmentFault(f"there is no database {store.in_words(where)}, so nothing was recorded. If there was one, put the last "
                               f"backup back: `create --from <agent home>/state/{SKILL}/<the newest>.sqlite3`. If there "
                               "never was, `create` makes it (installation/INSTRUCTION.md)") from None


def create(args):
    where, source = database(), None
    if args.source is None:
        if store.is_there(where):
            raise Refused(f"{store.in_words(where)} is there already. `create --from <backup>` moves it aside and puts a backup in its place")
    else:
        if not Path(args.source).is_file():
            raise Refused(f"no file {args.source}")
        source = store.connect(os.path.realpath(args.source), "ro")
        bad = source.damage() or (None if source.is_of_this_skill() else "it is no database of this skill")
        if bad:
            raise Refused(f"{args.source} is not put in place: {bad}")
    hostrecord.state_dir(SKILL)     # makes the folder
    db, old = store.put(where, source, until_now())
    if old:
        print("moved aside: " + ", ".join(old))
    print(f"CREATED {store.in_words(where)}" + (f" from {args.source}, with {db.count_rows('steps')} steps" if source else ""))


def until_now():
    return f"until-{now():%Y%m%dT%H%M%SZ}"


def move(args):
    """Go on in the other database, with everything that is in this one."""
    if (args.connection is None) != (args.to == "sqlite"):
        raise Refused("--to mysql needs --connection FILE, which holds the server's socket and the user; --to sqlite takes none")
    file, now_in = data_file(), database()
    if now_in["kind"] == args.to:
        raise Refused(f"it is there already: {store.in_words(now_in)}")
    to = store.connection(args.connection, file) if args.connection else {"kind": "sqlite", "file": file}
    new, files = store.move(open_database(store.WHOLE_SECS), to, until_now())
    print(f"MOVED {new.count_rows('steps')} steps and everything else from {store.in_words(now_in)} to {store.in_words(to)}, which is in use from now on. "
          + (f"What was there before is kept: {', '.join(files)}. " if files else "")
          + ("Move back with `move --to sqlite`, also before an older version of this program runs here: it knows no MySQL." if args.connection else
             "MySQL still has its rows, and nobody reads them."))


# ------------------------------------------------------------------ assignments

TICKETS = re.compile(r"^tickets:[ \t]*(.*?)[ \t]*$", re.M | re.I)
CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,19}")
FOLDER_NAME = r"\w[\w.-]*"      # what copy_working_times() finds in a log as the name of a folder; one of another form never has hours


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
    return any(r["step"] == "code accepted" for r in db.steps_of(assignment))


def refuse_used(db, name, wanted):
    """Stop the start of a ticket in a folder whose name was used before, whichever agent it was: one name is one work.
    Going on with the same work is not a start. A folder with test runs and no ticket was not used yet."""
    have = db.tickets_of(name)
    if db.steps_of(name) and (wanted is None or sorted(wanted) == have or not have and not finished(db, name)):
        return
    for other in db.assignments_in_folders_named(name.split("/")[-1]):
        if other != name or wanted is not None and sorted(wanted) != have:
            raise used(db, name, other)


def used(db, name, other):
    return Refused(f"{name}: This folder name was already used for {', '.join(db.tickets_of(other)) or 'other work'}. "
                   "Please make a new folder.")


def first_record(db, assignment):
    """The step an assignment begins with, "" for a test run, and None for nothing."""
    records = [(r["happened_at"], r["step"]) for r in known_steps(db.steps_of(assignment))] + [(r["joined_queue_at"], "") for r in db.test_runs_of(assignment)]
    began = min((at for at, _ in records), default=None)
    return max((step for at, step in records if at == began), default=None)


def begun_before(db, assignment):
    """Whether the first record of this assignment is something else than a start: its work was under way already."""
    return first_record(db, assignment) not in (None, *STARTS)


def attach(db, assignment, wanted):
    """Save which tickets the assignment is for; what that moved or why it was not done, in words, or None."""
    have = db.tickets_of(assignment)
    if sorted(wanted) == have:
        return None
    if not have and begun_before(db, assignment):
        return ("A test ran in this folder before its first step" if first_record(db, assignment) == "" else "The work in this folder began before it was recorded"
                ) + ", so it counts for no ticket. If something new begins, make a new folder for it"
    rows = db.count_records(assignment)
    db.set_tickets(assignment, wanted)
    if have and rows:
        return f"{rows} steps, runs and questions moved from {', '.join(have)} to {', '.join(wanted) or 'no ticket'}"
    return None


def seen(target):
    """What one --in or --ticket of a command given by hand says by itself, before the database is asked."""
    flag, value = target
    if flag == "ticket":
        wanted = codes(value)
        if not wanted:
            raise Refused(f"--ticket {value!r} is no ticket code")
        if len(wanted) > 1:
            raise Refused("--ticket takes one code; a folder with a `tickets:` line can be for several")
        return {"flag": flag, "folder": value, "root": None, "assignment": wanted[0], "tickets_line": None, "tickets": wanted}
    root, text = workspace(value)
    line = TICKETS.search(text or "")
    # A line that was taken out means no ticket; an unreadable one and a folder that is gone change nothing.
    wanted = codes(line.group(1)) if line else None if text is None else []
    return {"flag": flag, "folder": value, "root": root and str(root), "assignment": name_of(root or value),
            "tickets_line": line and line.group(1), "tickets": wanted}


NO_TICKET = ("It is for no ticket. If its work is new, add a line like `tickets: 7F3` to the workspace.md of its folder. "
             "Work that had begun before it was recorded counts for none: `tickets: none`.")
ON_PURPOSE = "It is for no ticket, as the workspace.md of its folder says, so it is saved and counts for none."


def named(db, work, starting=False):
    """(assignment, sentences to say) for what seen() found."""
    name, wanted, line, said = work["assignment"], work["tickets"], work["tickets_line"], []
    on_purpose = line is not None and wanted == []      # `tickets: none`, and not only no line
    if work["flag"] == "in":
        if not work["root"] and not db.count_records(name) and not db.tickets_of(name):
            raise Refused(f"no assignment: {work['folder']} is not a worktree, and none was recorded under that name. Without a "
                          "worktree, use --ticket CODE")
        if starting:
            refuse_used(db, name, wanted)
        if wanted is not None and sorted(wanted) != db.tickets_of(name) != [] and finished(db, name):
            raise used(db, name, name)          # the hours of a finished ticket never move to the next
        said = [f"The `tickets:` line of its workspace.md cannot be read: {line!r}."] if line is not None and wanted is None else []
    if wanted is not None:
        moved = attach(db, name, wanted)
        said += [moved + "."] if moved else []
    if on_purpose and name not in db.folder_tickets():
        db.set_folder_tickets({name: []})       # so that nobody is asked about it, also when the folder is gone: forgotten()
    if not wanted and not db.tickets_of(name):
        said.append(ON_PURPOSE if on_purpose else NO_TICKET)
    return name, said


def where_a_security_review_belongs(said, number):
    """The same sentences for a step of a security review. A reviewer who names his own folder needs another one, and no line in this."""
    return [s if s not in (NO_TICKET, ON_PURPOSE) else "It is for no ticket. A security review names the folder it reviews: where that is another one, take this back (`record withdraw "
            f"--step {number} --reason \"wrong folder\"`) and record it there." for s in said]


def label(db, assignment):
    return f"{assignment} ({', '.join(db.tickets_of(assignment)) or 'no ticket'})"


# ------------------------------------------------------------------ the two clocks

class Entry:
    """One entry of the line of steps, in_order(). Two of them are never equal, also when all they hold is."""

    def __init__(self, start, end, words, kind="step", step=None):
        self.start, self.end, self.words = start, end, words            # no end: still open
        self.step, self.last, self.amounts = step, None, ""     # the steps it begins and ends with; its tokens and lines in words
        # "step" of a clock, "piece" of work beside them, "run" of a test, its "wait" for a place, or "person" or "agent" who was asked
        self.kind = kind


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

    def goes_on(self):
        """Whether a start would say nothing new."""
        return self.state == "work" and not self.implied and not self.unbegun()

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


class Piece:
    """Work beside the clocks, from "started" to "ready": a security review, or tests as work of their own. No rounds and no verdict."""

    def __init__(self, subject):
        self.subject, self.since, self.step, self.entries, self.gaps = subject, None, None, [], []

    def move(self, step, at, number):
        if step == "started":
            if not self.goes_on():
                self.since, self.step = at, number
            return
        if self.since is None:
            self.gaps.append(f"the start before {short(at)} UTC is missing")
        elif at < self.since:
            self.gaps.append(f"the end at {short(at)} UTC is before its start")
        else:
            self.entries += self.running(at)
        self.since = None

    def goes_on(self):
        return self.since is not None

    def running(self, at=None):
        return [Entry(self.since, at, PIECES[self.subject], "piece", self.step)] if self.goes_on() else []


def clocked(rows):
    """Those of these steps that belong to a clock."""
    return [r for r in rows if r["step"] in CLOCKED]


def known_steps(rows):
    """Those of these steps that this version knows, each with its name of today. A later one may have stored others."""
    return [{**r, "step": CALLED[r["step"]]} for r in rows if r["step"] in CALLED]


def parts(step):
    """(subject, what happened) of a step: ("security review", "started")."""
    return tuple(step.rsplit(" ", 1))


def typed(step):
    """Every command that saves this step, the one of today first."""
    return [name.replace(" ", "-") for name in (step, *(old for old, new in OLD_NAMES.items() if new == step))]


def side_of(role):
    """Whose tokens these are, without a word for the helpers."""
    side = (role or "").removesuffix("'s helper")
    return OLD_SIDES.get(side, side)


def replay(rows):
    """{subject: its Clock} after these steps, in the order they were saved."""
    clocks = {c: Clock(c) for c in CLOCKS}
    for r in clocked(rows):
        subject, step = parts(r["step"])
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


def pieces(rows):
    """{"tests" or "security review": its Piece} after these steps, in the order they were saved."""
    found = {p: Piece(p) for p in PIECES}
    for r in known_steps(rows):
        subject, step = parts(r["step"])
        if subject in found:
            found[subject].move(step, moment(r["happened_at"]), r["step_id"])
    return found


def spans(rows):
    """Every span of the two clocks of these steps as an Entry, the open ones too."""
    return [e for c in replay(rows).values() for e in c.entries + (c.running() if c.state and not c.implied else [])]


def where(clock):
    """Where a clock or a piece stands, in words."""
    if isinstance(clock, Piece):
        return f"{PIECES[clock.subject]} is running since {short(clock.since)} UTC"
    if clock.state is None:
        return f"no round of the {clock.subject} is open" if not clock.rounds else f"{clock.subject} accepted, round {clock.rounds}"
    if clock.state == "review":
        return f"{clock.subject} handed over, round {clock.rounds}"
    return f"{KIND[clock.subject, 'work']} is running since {short(clock.since)} UTC"


# ------------------------------------------------------------------ record

def grouped(pairs):
    """[{target, engineers, findings}] of --in, --ticket, --engineer and --findings in the order they were typed: an engineer
    belongs to the folders named since the last one, and a second engineer right after it to the same folders. A number of
    findings belongs to one folder, the last one: behind two it would count twice."""
    out, group, fresh = [], [], True
    for flag, value in pairs:
        if flag == "engineer":
            if not group:
                raise Refused("--engineer stands before the first --in: name the folder first")
            if not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", value):
                raise Refused(f"--engineer {value!r} is no subagent id")
            for t in group:
                t["engineers"].append(value)
            fresh = False
        elif flag == "findings":
            if not group:
                raise Refused("--findings stands before the first --in: name the folder first")
            if not re.fullmatch(r"[0-9]{1,4}", value):
                raise Refused(f"--findings {value!r} is no number of findings")
            if group[-1]["findings"] is not None or any(t["findings"] is None for t in group[:-1]):
                raise Refused("--findings belongs to the one folder right before it. Give each folder one number of its own: one number for two would "
                              "count twice")
            group[-1]["findings"] = int(value)
        else:
            if not fresh:
                group, fresh = [], True
            group.append({"target": (flag, value), "engineers": [], "findings": None})
            out.append(group[-1])
    if not out:
        raise Refused("no assignment: name it with --in FOLDER, or with --ticket CODE where there is no folder")
    if len({t["target"][0] for t in out}) > 1:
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
    now_called = CALLED[args.what.replace("-", " ")]
    subject, step = parts(now_called)
    if args.received:
        if step != "ready":
            raise Refused(f"--received belongs to a hand-over ({subject}-ready), not to {args.what}")
        step = "received"
    targets = grouped(args.pairs)
    facts = {"kind": "step", "step": f"{subject} {step}", "happened_at": None, "agent": agent_of(os.getcwd()), "work": []}
    if any(t["findings"] == 0 for t in targets) and FINDINGS[facts["step"]] > 0:
        raise Refused(f"--findings 0 is no reason to decline: where nothing has to change, record {subject}-accepted")
    # Before the write begins, and never for long: a step without its commit is still a step.
    until = time.monotonic() + LOOKING_SECS
    for t in targets:
        work = seen(t.pop("target"))
        root = work["root"] and Path(work["root"])
        facts["work"].append({**work, **t, "git_commit": root and snapshot(root, until), "git_base_commit": root and base(root, until)})
    try:
        db = open_database()
        for line in bring_in(db):
            print(line)
        save_step(db, facts, now)
        if typed(now_called)[0] != args.what:
            print(f"`record {args.what}` is called `record {typed(now_called)[0]}` now.")
    except store.failures() as e:
        facts["happened_at"] = facts["happened_at"] or stamp(now())     # its turn never came
        file = keep(facts, e)
        print(f"KEPT: {subject} {step}, {short(moment(facts['happened_at']))} UTC, for {', '.join(w['assignment'] for w in facts['work'])}. The database cannot take it now "
              f"({store.said(e)}), so it waits in {file}. Do not record it again: the next recorded step, the next look at the machines or the nightly run brings it in.")


def keep(facts, error):
    try:
        return waiting.keep(data_file(), facts)
    except OSError as e:
        raise EnvironmentFault(f"the database did not take this ({store.said(error)}), and it could not be kept in a file either "
                               f"({type(e).__name__}). Nothing was saved: run it again") from None


def bring_in(db):
    """Save what was recorded while the database was away, the oldest first, each in a turn of its own. A file goes only after
    that. One that is not taken is put out of the way and named, so it never holds up the others. Returns sentences about the
    steps and about what was not taken."""
    said = []
    for file in waiting.files(data_file()):
        try:
            facts = waiting.facts_in(file)
            {"step": save_step, "test run": save_test_run, "measurement": save_measurement}[facts["kind"]](db, facts)
            waiting.done(file)
            said += [f"BROUGHT IN: {facts['step']}, {facts['happened_at']} UTC."] if facts["kind"] == "step" else []
        except Exception as e:      # noqa: BLE001 - whatever a file holds, it stops no recorder
            failed = isinstance(e, store.failures())
            if failed and store.is_away(e):
                raise
            if file.exists():       # otherwise somebody else is bringing them in too
                said.append(f"NOT TAKEN: {waiting.refuse(file)}: {store.said(e) if failed else e if isinstance(e, FleetError) else type(e).__name__}")
    return said


def save_step(db, facts, clock=None):
    """Save one recorded step for all its folders, or nothing of it. `clock` is asked inside the turn; without one the step has
    waited, and its time is the one in the facts."""
    as_kept, facts["step"] = facts["step"], CALLED.get(facts["step"], facts["step"])     # one that waited may have its old name, and be saved with it
    subject, step = parts(facts["step"])
    agent, said, done, saved = facts["agent"], [], [], []
    with store.writing(db):
        if clock:
            facts["happened_at"] = stamp(clock())       # so that it is the same step when it has to be kept after all
        at = moment(facts["happened_at"])
        for work in facts["work"]:
            if clock is None and any(db.has_step(assignment=work["assignment"], step=name, happened_at=facts["happened_at"], agent=agent)
                                     for name in (as_kept, facts["step"])):
                done.append(work)       # its answer or its file's end was lost, not the step
                saved.append(work)
                continue
            assignment, extra = named(db, work, facts["step"] in STARTS)
            if assignment in [w["assignment"] for w in done]:
                continue            # the same folder named twice
            done.append(work)
            read = pieces if subject in PIECES else replay
            before = read(db.steps_of(assignment))[subject]
            name = label(db, assignment)
            if step == "started" and before.goes_on():
                last = [r for r in known_steps(db.steps_of(assignment)) if r["step"].startswith(subject)][-1]
                line = [f"{name}: nothing to record, {where(before)}."]
                if subject in CLOCKS and last["step"].endswith("started") and last["agent"] != agent:
                    line.append(f"{last['agent']} started it. If you took over, all is well. If you work beside {last['agent']}, "
                                "take a folder of your own: only then do your hours add up.")
                said.append(" ".join(line + (where_a_security_review_belongs(extra, before.step) if subject == SECURITY else extra)))
                continue
            saved.append(work)
            findings = work.get("findings")         # a step that waited may come from a version that asked for none
            row = db.add_step(assignment=assignment, step=facts["step"], happened_at=facts["happened_at"], agent=agent, git_commit=work["git_commit"],
                              git_base_commit=work["git_base_commit"], findings=findings)
            after = read(db.steps_of(assignment))[subject]
            line = [f"{name}: " + ", ".join([facts["step"], *([f"round {after.rounds or 1}"] if subject in CLOCKS else []),
                                             *([in_findings(findings)] if findings is not None else []), f"{short(at)} UTC (step {row})."])]
            line += [g[0].upper() + g[1:] + "." for g in after.gaps[len(before.gaps):]]
            if findings is None and facts["step"] in FINDINGS:
                line.append(f"How many findings there are is not saved. To add it now: `record withdraw --step {row} --reason \"no number\"`, then this "
                            "command again with --findings N.")
            if subject in CLOCKS and step in ("ready", "received") and len(after.handed) == 2:
                other = "received" if step == "ready" else "ready"
                line.append(f"The hand-over was {other} at {short(after.since)} UTC, and that time counts.")
            if not work["engineers"] and step in ("declined", "accepted") and not any(e["model"] for e in db.engagements_of(assignment)):
                line.append("Its model is unknown: name the engineer with --engineer at the next verdict.")
            said.append(" ".join(line + (where_a_security_review_belongs(extra, row) if subject == SECURITY else extra)))
    if clock:
        print("\n".join(said), flush=True)      # the step is saved, whatever follows
    for work in done:
        if work["root"]:
            try:
                count_lines(db, work["assignment"], Path(work["root"]), time.monotonic() + LOOKING_SECS)
            except Exception:       # noqa: BLE001 - an error here would read as if the step were lost; fill counts again and says why
                pass
    for work in saved:
        for i in work["engineers"]:
            try:
                engaged = f"{work['assignment']}: {engage(db, work['assignment'], i)}"
                if clock:
                    print(engaged)
            except store.failures() as e:
                if clock is None:
                    raise       # its file stays, and the step itself is not saved twice
                raise EnvironmentFault(f"the step above IS saved, so do not record it again. Its engineer {i} is not ({store.said(e)}): "
                                       "name them with --engineer at the next verdict") from None


def in_findings(n):
    return f"{n} finding{'' if n == 1 else 's'}"


def engage(db, assignment, engineer):
    """Save which models and efforts the engineer ran on, read from its log now; the answer in words."""
    found = {}
    root = agents_root()
    for log in sorted(root.glob(f"*/.claude/projects/*/*/subagents/agent-{engineer}.jsonl")):
        for pair in models(log):
            found[(log.relative_to(root).parts[0], *pair)] = None
    with store.writing(db):
        known = [e for e in db.engagements_of(assignment) if e["subagent_id"] == engineer and e["model"]]
        if found or not known:
            db.set_engagements(assignment, engineer, [*found] or [(None, None, None)])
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
                except sources.ODD_LINE:
                    continue        # also a line cut off or filled with zero bytes by a crash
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


def agents():
    """The names of the agents that have a home on this host."""
    return sorted(d.name for d in agents_root().iterdir() if paths.AGENT_NAME.fullmatch(d.name) and (d / ".claude").is_dir())


def record_question(args):
    targets = grouped(args.pairs)
    if len(targets) > 1 or targets[0]["engineers"]:
        raise Refused("a question belongs to one assignment: give one --in, and no --engineer")
    if args.agent is None:
        chat_id(args.person, "--person", "person")
        if args.message is None:
            raise Refused("a question to a person needs --message: the wait begins when the message was sent")
    elif args.agent not in agents():
        raise Refused(f"--agent {args.agent!r} has no home on this host. There are: {', '.join(agents())}")
    address = None if args.message is None else chat_id(args.message, "--message", "message")
    work = seen(targets[0]["target"])
    db = open_database()
    with store.writing(db):
        assignment, said = named(db, work)
        asked = sent_at(address, now()) if address else now()
        # Without a message nothing tells two questions apart, and while one is open the work stands still for it already.
        old = [q for q in db.questions_of(assignment) if (q["person_chat_id"], q["asked_agent"], q["question_address"]) == (
            args.person, args.agent, args.message) and (address or q["wait_ended_at"] is None)]
        asked = moment(old[0]["asked_at"]) if old else asked
        number = old[0]["question_id"] if old else db.add_question(
            assignment=assignment, person_chat_id=args.person, asked_agent=args.agent, question_address=args.message, asked_at=stamp(asked),
            agent=agent_of(os.getcwd()))
        said.insert(0, f"{label(db, assignment)}: question {number}, asked {short(asked)} UTC"
                    + (", is there already." if old else ".") + f" The answer: `record answer --question {number}`.")
    print(" ".join(said))


def record_answer(args):
    address = None if args.message is None else chat_id(args.message, "--message", "message")
    db = open_database()
    with store.writing(db):
        q = db.question(args.question)
        if q is None or q["withdrawn_reason"] is not None:
            raise Refused(f"there is no question {args.question}, or it was withdrawn")
        if not address and not args.dropped and q["asked_agent"] is None:
            raise Refused("a person's answer needs --message, because the wait ends when the person wrote, or --dropped when it is no longer needed")
        # Where the copy ended a question, because its row in blockers.md was gone, it only knew the hour. The answer itself is better.
        first = q["wait_ended_at"] is None or address is not None and q["answer_address"] is None and q["last_seen_in_blockers_at"] is not None
        if first:
            ended = sent_at(address, now()) if address else now()
            db.change_question(args.question, answer_address=args.message, wait_ended_at=stamp(ended), working_time_during_wait=None)
    if not first and (q["working_time_during_wait"] is not None or q["asked_agent"] is not None):
        print(f"question {args.question} ended at {q['wait_ended_at']} UTC already; nothing was changed")
        return
    ended = ended if first else moment(q["wait_ended_at"])
    if q["asked_agent"] is not None:        # an agent has no working hours, so all of the wait counts
        print(f"{label(db, q['assignment'])}: question {args.question} was open from {short(moment(q['asked_at']))} to {short(ended)} UTC.")
        return
    worked, why = working_time(q["person_chat_id"], moment(q["asked_at"]), ended)
    with store.writing(db):
        db.change_question(args.question, working_time_during_wait=worked)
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
    if person is None:
        return None, "no person was asked"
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
    db = open_database()
    if args.wait is not None or args.errand is not None:
        return withdraw_wait(db, args.wait, args.reason.strip()) if args.wait is not None else withdraw_errand(db, args.errand, args.reason.strip())
    kind, n, look, change = ("step", args.step, db.step, db.change_step) if args.step is not None else (
        "question", args.question, db.question, db.change_question)
    with store.writing(db):
        r = look(n)
        if r is None or r["withdrawn_reason"] is not None:
            raise Refused(f"there is no {kind} {n}" if r is None else f"{kind} {n} was withdrawn already")
        had = {(e.step, e.last) for e in spans(db.steps_of(r["assignment"]))}
        change(n, withdrawn_reason=args.reason.strip())
        left = db.steps_of(r["assignment"])
        if kind == "step":
            # A verdict that was never given here named an engineer who never worked here.
            if not any(s["step"].endswith(("declined", "accepted")) for s in left):
                db.drop_engagements(r["assignment"])
            # Only the spans that are others now are counted anew: when the folder is gone, nobody can count the rest again.
            for step, _ in had - {(e.step, e.last) for e in spans(left)}:
                db.change_step(step, **dict.fromkeys(LINES))
            # The tokens are read again in the night. Until then, and when a log is gone, its own stand with the step before. Those of
            # a security review that was none stay where they are and count for nothing, because they are nobody else's.
            if parts(CALLED.get(r["step"], r["step"]))[0] != SECURITY:
                db.move_tokens(n, max([s["step_id"] for s in clocked(left) if s["step_id"] < n], default=n))
            db.forget_when_tokens_were_counted(r["assignment"])
        clocks = [*replay(left).values(), *(p for p in pieces(left).values() if p.goes_on())]
        name = label(db, r["assignment"])
    print(f"{name}: {kind} {n} no longer counts. " + "; ".join(where(c) for c in clocks) + ".")


def waiting_and_awaited(args):
    """(the codes of the tickets that wait, the code they wait for), from the command line. It only looks: a wait says nothing about a folder."""
    targets, awaited = grouped(args.pairs), codes(args.awaited)
    if len(targets) > 1:
        raise Refused("a wait belongs to one assignment: give one --in")
    if not awaited or len(awaited) > 1:
        raise Refused(f"{args.awaited!r} is no ticket code")
    work = seen(targets[0]["target"])
    tickets = open_database().tickets_of_all_assignments().get(work["assignment"]) if work["tickets"] is None else work["tickets"]
    if not tickets:
        raise Refused(f"{work['assignment']} is for no ticket, so none can wait: `--ticket CODE` names one without a folder")
    return tickets, awaited[0]


def why_over(rows, words):
    """Why nobody works on a ticket any more, by the tracker's copy, or None. `rows`: the pages with its code."""
    dropped = (config().get("page") or {}).get("dropped_name_pattern")
    if all(r["merged_at"] or r["status"] in (*words["merged"], *words["released"]) for r in rows):
        return "finished"
    return "dropped" if dropped and all(re.search(dropped, r["name"] or "") for r in rows) else None


def open_waits(db, words):
    """The waits that nothing has ended: no command, and neither of the two tickets is finished."""
    return [w for w in db.waits() if w["ended_at"] is None and not any(
        (rows := db.tickets_with_code(w[f"{which}_ticket_code"])) and why_over(rows, words) == "finished" for which in ("waiting", "awaited"))]


def record_wait(args):
    """The tickets of this folder wait for another one. Nobody else can say that, and its end comes by itself."""
    waiting, awaited = waiting_and_awaited(args)
    words, db = tt.steps(tracker_config()), open_database()
    if awaited in waiting:
        raise Refused(f"{awaited} cannot wait for itself")
    with store.writing(db):
        rows = db.tickets_with_code(awaited)
        if not rows:
            raise Refused(f"the copy of the tracker has no {awaited}. A new ticket is in it within the hour")
        if over := why_over(rows, words):
            raise Refused(f"{awaited} is {over}, so nothing has to wait for it")
        left = [c for c in waiting if not why_over(db.tickets_with_code(c) or [dict.fromkeys(("merged_at", "status", "name"))], words)]
        if not left:
            raise Refused(f"{' and '.join(waiting)} {'is' if len(waiting) == 1 else 'are'} finished or dropped, so nothing waits any more")
        there, behind, ahead = open_waits(db, words), set(), {awaited}
        while ahead - behind:       # what the other one waits for, and what that waits for
            behind |= ahead
            ahead = {w["awaited_ticket_code"] for w in there if w["waiting_ticket_code"] in ahead}
        if circle := behind.intersection(left):
            raise Refused(f"{awaited} waits for {' and '.join(sorted(circle))} already, so both would wait for ever")
        new = [c for c in left if not any((w["waiting_ticket_code"], w["awaited_ticket_code"]) == (c, awaited) for w in there)]
        if not new:
            raise Refused(f"{' and '.join(left)} {'waits' if len(left) == 1 else 'wait'} for {awaited} already")
        at, agent = stamp(now()), agent_of(os.getcwd())
        said = [f"{c} waits for {awaited}: wait {db.add_wait(waiting_ticket_code=c, awaited_ticket_code=awaited, began_at=at, agent=agent)}." for c in new]
    print(" ".join(said) + f" It ends by itself when {awaited} is finished. If it ends before that: `record wait-over {awaited}` with the same folder.")


def record_wait_over(args):
    waiting, awaited = waiting_and_awaited(args)
    words, db = tt.steps(tracker_config()), open_database()
    with store.writing(db):
        ended = [w for w in open_waits(db, words) if w["awaited_ticket_code"] == awaited and w["waiting_ticket_code"] in waiting]
        if not ended:
            raise Refused(f"{' and '.join(waiting)}: no wait for {awaited} is open")
        at = stamp(now())
        for w in ended:
            db.change_wait(w["wait_id"], ended_at=at)
    print(" ".join(f"{w['waiting_ticket_code']} waited for {awaited} from {short(moment(w['began_at']))} to {short(moment(at))} UTC." for w in ended))


def withdraw_wait(db, number, reason):
    with store.writing(db):
        w = db.wait(number)
        if w is None or w["withdrawn_reason"] is not None:
            raise Refused(f"there is no wait {number}" if w is None else f"wait {number} was withdrawn already")
        db.change_wait(number, withdrawn_reason=reason)
    print(f"{w['waiting_ticket_code']} waits for {w['awaited_ticket_code']}: wait {number} no longer counts.")


# ------------------------------------------------------------------ errands: work without a ticket, with a line for the page

ERRAND = re.compile(r"^errand:[ \t]*(.*?)[ \t]*$", re.M | re.I)
SHORTEST_LINE, LONGEST_LINE = 8, 80
NEVER_IN_A_LINE = (("an address or a path", r"[/\\]|\bwww\."), ("an address or the name of a file", r"[^\W\d_][\w-]*\.[^\W\d_]{2,}"), ("an `@`", "@"), ("a number of 6 digits or more", r"\d(?:[ .,-]?\d){5}"),
                   ("only the words of the form that nobody filled in", r"^<.*>$"))
ON_THE_PAGE = "The line is on the page: no names of people, nothing on how something can be broken, nothing from a report about a person."
ERRAND_HOURS = 3        # what an agent does itself and never ends counts for so long: nine of ten errands from a chat are over by then


def checked_line(text, people):
    """The line that says on the page what an errand is about, or Refused with the rule it breaks. `people`: their names. Whoever shows such a
    line asks here first, because it is the only text of an agent that an errand brings to the page."""
    line, words = text.strip(), {w for name in people for w in re.findall(r"[^\W\d_]{2,}", unicodedata.normalize("NFKC", name))}
    plain = unicodedata.normalize("NFKC", line)
    if not SHORTEST_LINE <= len(line) <= LONGEST_LINE:
        raise Refused(f"the line has {len(line)} characters, and it can have {SHORTEST_LINE} to {LONGEST_LINE}")
    if not line.isprintable():
        raise Refused("the line holds a character that nobody can see")
    for what, pattern in NEVER_IN_A_LINE:
        if re.search(pattern, plain):
            raise Refused(f"the line holds {what}")
    if named := {w.lower() for w in re.findall(r"[^\W\d_]+", plain)} & {w.lower() for w in words}:
        raise Refused(f"the line holds the name of a person: {', '.join(sorted(named))}")
    return line


def names_of_people():
    return {person.person for person in people()}


def own_errand(db, number, agent):
    """This errand, of this agent and still counted, or Refused."""
    e = db.errand(number)
    if e is None or e["withdrawn_reason"] is not None:
        raise Refused(f"there is no errand {number}" if e is None else f"errand {number} was withdrawn")
    if e["agent"] != agent:
        raise Refused(f"errand {number} is {e['agent']}'s")
    if e["assignment"]:
        raise Refused(f"errand {number} is the folder {e['assignment']}: its line stands in the workspace.md there")
    return e


def record_errand(args):
    """What an agent does without a ticket and without a folder: it does it itself, or a helper of it. Nobody else can say that. Said again
    while it is open, it is the same errand: whoever hears that nothing was saved runs the command again, and a slow server may have saved it."""
    agent, line = agent_of(os.getcwd()), None if args.line is None else checked_line(args.line, names_of_people())
    if not agent:
        raise Refused("nobody knows whose errand this is: record it from the agent's own home")
    if line is None and (args.number is None or args.helper is None):
        raise Refused("an errand needs its line: `record errand \"what it is about\"`")
    if args.helper is not None and not (re.fullmatch(r"[\w-]{1,80}", args.helper) and any((agents_root() / agent).glob(f".claude/projects/*/*/subagents/agent-{args.helper}.jsonl"))):
        raise Refused(f"{agent} has no helper {args.helper!r}: the id is the one that starting it gave back")
    db = open_database()
    with store.writing(db):
        if args.helper is not None and (folders := db.folders_of_helper(args.helper)):
            raise Refused(f"{args.helper} worked in {' and '.join(folders)}, so that folder is the errand: write `errand: ...` into the workspace.md there")
        same = None if args.helper is None else db.errand_of("subagent_id", args.helper)
        number, helper, done, again = args.number, args.helper, False, False
        if number is not None:
            e = own_errand(db, number, agent)
            if args.helper is not None and e["ended_at"]:
                raise Refused(f"errand {number} is done, so no helper goes on with it")
            if same and same["errand_id"] != number:
                db.change_errand(same["errand_id"], withdrawn_reason=f"errand {number} took its place")
            db.change_errand(number, line=line or e["line"], subagent_id=helper or e["subagent_id"])
            helper, done = helper or e["subagent_id"], e["ended_at"]
        elif same:
            number = same["errand_id"]
            db.change_errand(number, line=line)
        elif helper is None and (e := db.errand_of("line", line)) and (e["agent"], e["assignment"], e["subagent_id"], e["ended_at"]) == (agent, None, None, None) \
                and now() - moment(e["began_at"]) < timedelta(hours=ERRAND_HOURS):
            number, again = e["errand_id"], True
        else:
            number = db.add_errand(agent=agent, line=line, subagent_id=helper, began_at=stamp(now()))
    print(f"Errand {number} is {'there already' if again else 'recorded'}. " + ("It is over when its helper is. " if helper else "" if done else f"When it is done: `record errand-done {number}`. If it gets a folder: `record withdraw --errand {number} "
                                              "--reason \"it has a folder\"`, and a line `errand: ...` in the workspace.md there. ") + ON_THE_PAGE)


def record_errand_done(args):
    agent, at = agent_of(os.getcwd()), None
    if args.at is not None:
        try:
            at = datetime.fromisoformat(args.at)
        except ValueError:
            at = None
        if at is None or at.tzinfo is None:
            raise Refused(f"--at {args.at!r} is no time with its zone like 2027-01-28T16:20Z")
        at = stamp(at.astimezone(UTC))
    db = open_database()
    with store.writing(db):
        e, last = own_errand(db, args.number, agent), stamp(now())
        if e["subagent_id"]:
            raise Refused(f"errand {args.number} is over when its helper is, and nobody has to say that")
        if e["ended_at"] and at is None:
            raise Refused(f"errand {args.number} was done at {e['ended_at']} UTC. `--at` with another time corrects that")
        at = at or last
        if not e["began_at"] <= at <= last:
            raise Refused(f"--at {args.at} is {'still to come' if at > last else 'before it began, at ' + e['began_at'] + ' UTC'}")
        db.change_errand(args.number, ended_at=at)
    took = moment(at) - moment(e["began_at"])
    print(f"Errand {args.number} was done at {at} UTC, after {int(took.total_seconds()) // 60} minutes."
          + (f" If it was over before that: `record errand-done {args.number} --at TIME`." if args.at is None and took > timedelta(hours=ERRAND_HOURS) else ""))


def withdraw_errand(db, number, reason):
    """Anybody may, because a line that must not be on the page has to go from there."""
    with store.writing(db):
        e = db.errand(number)
        if e is None or e["withdrawn_reason"] is not None:
            raise Refused(f"there is no errand {number}" if e is None else f"errand {number} was withdrawn already")
        db.change_errand(number, withdrawn_reason=reason)
    print(f"Errand {number} no longer counts, and the page is without its line within the hour." + (f" While `errand:` stands in the workspace.md of {e['assignment']}, the next copy saves it again." if e["assignment"] else ""))


def record_release(args):
    """The day or the time on which a version was out in the stores, with the commit it was built from. Nobody else knows that day. Said
    again with another one, it corrects it, and the tickets that had gone live with the old one are asked for anew by the next copy."""
    if not sources.NAME.fullmatch(args.version):
        raise Refused(f"{args.version!r} is no version")
    try:
        at = args.live_at if re.fullmatch(r"\d{4}-\d\d-\d\d", args.live_at) and datetime.fromisoformat(args.live_at) else None
        if at is None:
            when = datetime.fromisoformat(args.live_at)
            if when.tzinfo is None:
                raise ValueError
            at = stamp(when.astimezone(UTC))
    except ValueError:
        raise Refused(f"--live-at {args.live_at!r} is neither a day like 2027-01-28 nor a time with its zone like 2027-01-28T16:20Z") from None
    if at > stamp(now()):
        raise Refused(f"--live-at {args.live_at} is still to come")
    if args.link and not re.fullmatch(r"https://[^\s\"'<>]{1,290}", args.link):
        raise Refused("--link is no address that begins with https://")
    try:
        commit = asking(paths.install_root())("rev-parse", "--verify", "--quiet", "--end-of-options", f"{args.commit}^{{commit}}")
    except (OSError, subprocess.SubprocessError):
        raise Refused(f"--commit {args.commit!r} is no commit of {paths.install_root()}. Fetch first when it is new") from None
    db = open_database()
    with store.writing(db):
        old = next((r for r in db.releases() if r["git_commit"] == commit), None)
        if old and old["version"] not in (None, args.version):
            raise Refused(f"the release of commit {commit[:9]} is there as {old['version']}, not as {args.version}")
        other = [r for r in db.releases() if r["version"] == args.version and r["stores_live_at"] and r["git_commit"] != commit]
        db.save_store_release(commit, {"version": args.version, "stores_live_at": at, **({"link": args.link} if args.link else {})}, args.version)
        if old and old["stores_live_at"] not in (None, at):
            db.forget_live(args.version, old["stores_live_at"])
    print(f"{args.version}: out in the stores since {at}{' UTC' if len(at) > 10 else ''}, commit {commit[:9]}"
          + (f". Before it stood there as {old['stores_live_at']}" if old and old["stores_live_at"] not in (None, at) else "")
          + (f". This version was in the stores before, from another commit ({', '.join(r['git_commit'][:9] for r in other)}): both stay" if other else ""))


def record_folder_tickets(args):
    """Which tickets past work was for, from a file that somebody filled in: {"ada/dark-mode": ["7F3"], "ada/tools": [], "ben/x": null},
    [] for no ticket and null where nobody has looked yet. For the page alone. Every mistake is named, and with one of them nothing is saved.
    A folder that is gone and under whose name nothing is recorded is taken too: copy_working_times() counts the hours of a deleted folder
    only when the database knows its name, and reads a log that has ended once. Nothing else shows a typing mistake there, so these names
    are printed."""
    def once(pairs):
        twice = [name for name, n in collections.Counter(name for name, _ in pairs).items() if n > 1]
        wrong.extend(f"{name}: it stands there twice" for name in twice)
        return dict(pairs)
    wrong = []
    try:
        said = json.loads(Path(args.file).read_text(encoding="utf-8"), object_pairs_hook=once)
    except (OSError, ValueError) as e:
        raise Refused(f"{args.file} cannot be read ({type(e).__name__})") from None
    if not isinstance(said, dict):
        raise Refused(f"{args.file} does not hold one object")
    db = open_database()
    with store.reading(db):
        known, in_tracker = db.folders(), {(r["code"] or "").upper() for r in db.tickets()}
        copied = {r["copied_table"]: r["complete_until"] for r in db.copies()}.get("working_times")
        wanted, gone, homes = {}, [], agents()
        for folder, some in said.items():
            root = folder_of(folder)
            agent, _, name = folder.partition("/")
            if folder not in known and (agent not in homes or not re.fullmatch(FOLDER_NAME, name, re.A) or name.endswith(".")):
                wrong.append(f"{folder}: that is no `<agent>/<folder>` of an agent with a home here")
            elif folder not in known and not (agents_root() / agent / "workspaces" / name).is_dir():
                gone.append(folder)
            if some is None:
                continue
            if not isinstance(some, list) or not all(isinstance(c, str) and CODE.fullmatch(c) for c in some):
                wrong.append(f"{folder}: neither a list of ticket codes, nor [], nor null")
                continue
            wanted[folder] = mine = list(dict.fromkeys(c.upper() for c in some))
            wrong += [f"{folder}: the tracker has no ticket {c}" for c in mine if c not in in_tracker]
            line = TICKETS.search(workspace(root)[1] or "") if root else None
            place, there = next(((place, there) for place, there in (
                ("a step or a test was recorded for", db.tickets_of(folder)), ("its workspace.md says", codes(line[1]) if line else None)) if there), (None, mine))
            if sorted(there) != sorted(mine):
                wrong.append(f"{folder}: the file says {', '.join(mine) or 'no ticket'}, but {place} {', '.join(there)}, and that counts")
    if wrong:
        raise tt.Finding("\n".join([f"{len(wrong)} mistakes in {args.file}, so nothing was saved:", *wrong]))
    if not args.dry_run:
        with store.writing(db):
            db.set_folder_tickets(wanted)
    print(f"{'WOULD SAVE' if args.dry_run else 'SAVED'}: {sum(map(bool, wanted.values()))} folders with tickets, {sum(not c for c in wanted.values())} for no ticket. "
          f"{len(said) - len(wanted)} are still open")
    if gone:
        print(f"{len(gone)} of these names have no folder any more and nothing recorded under them. A typing mistake looks the same, so read them:")
    for folder in gone:
        print(f"  {folder}: " + ("still open, so its hours will count for the folder named before it. [] keeps them apart" if folder not in wanted else
                                 ", ".join(wanted[folder]) or "for no ticket"))
    if gone and copied:
        print(f"The hours were copied before, last at {copied} UTC. A log that has not grown since is not read again, so its hours stay where they are")


def record_test(args):
    """One call of record_test.sh: `joined`, `started`, `gave-up` or `ended`. The calls of a run arrive in any order,
    and any of them can be lost: the first one says when it joined, because that time is the run's number."""
    m = re.fullmatch(r"(\d{9,10})-\d+", args.number)
    if not m:
        raise Refused(f"--run {args.number!r} is no run number")
    at = stamp(datetime.fromtimestamp(args.at, UTC))
    root, text = workspace(args.folder)
    line = TICKETS.search(text or "")
    wanted = codes(line.group(1)) if line else None if text is None else []
    phase = None
    if args.command:
        phase = next((p["phase"] for p in config()["test_phases"] if re.search(p["pattern"], args.command)), OTHER_PHASE)
    # The result comes in the environment, where an older version of this program beside a script that still runs overlooks it. As an
    # option that one does not know, it would cost the run its end.
    result = os.environ.get("PROCESS_STATISTICS_RESULT", "") if args.event == "ended" else ""
    facts = {"kind": "test run", "happened_at": at, "agent": agent_of(args.folder), "test_run_id": args.number, "event": args.event, "phase": phase,
             "exit_code": int(result) if re.fullmatch(r"[0-9]{1,3}", result) else None, "command_fingerprint": fingerprint(args.command),
             "joined_queue_at": stamp(datetime.fromtimestamp(int(m.group(1)), UTC)), "assignment": name_of(root) if text is not None else None, "tickets": wanted}
    if not store.is_set_up(data_file()):
        open_database()         # and says so
    # The file comes first and goes when the database has it. Whatever hangs or ends this process in between, also its own
    # clock, the call is not lost, and nobody has to work out how long it may still wait.
    try:
        file = waiting.keep(data_file(), facts)
    except OSError:
        file = None         # a full disk, and the database can be on another one
    try:
        save_test_run(open_database(), facts)
    except store.failures() as e:
        if file and store.is_away(e):
            return
        if file:
            waiting.done(file)
        raise
    if file:
        waiting.done(file)


def fingerprint(command):
    """What tells whether two runs ran the same command, and not which one."""
    return hashlib.sha256(command.encode("utf-8", "surrogateescape")).hexdigest()[:16] if command else None


def result_of(exit_code):
    """What a run's saved number says. With 75 a script says that nothing ran, so nothing was judged."""
    return "no result" if exit_code in (None, 75) else "red" if exit_code else "green"


def save_test_run(db, facts):
    """One call of record_test.sh. A second time it changes nothing."""
    assignment, wanted, event = facts["assignment"], facts["tickets"], facts["event"]
    with store.writing(db):
        if wanted and not db.tickets_of(assignment):       # a test's call never moves hours: nobody sees its answer
            attach(db, assignment, wanted)
        elif assignment and wanted is not None and sorted(wanted) != db.tickets_of(assignment):
            assignment = None       # the folder is used for something else now, and the ticket it was used for keeps its hours
        db.note_test_run(facts["test_run_id"], assignment=assignment, phase=facts["phase"], joined_queue_at=facts["joined_queue_at"],
                         started_at=facts["happened_at"] if event in ("started", "gave-up") else None,
                         ended_at=facts["happened_at"] if event == "ended" else None, agent=facts["agent"],
                         exit_code=facts.get("exit_code"), command_fingerprint=facts.get("command_fingerprint"))     # an older version kept neither


# ------------------------------------------------------------------ the machines

def measure(args):
    """One look at every machine of the config. A timer calls this every 5 minutes."""
    cfg = config()
    wrong = config_findings(cfg, tracker_config())
    if wrong:
        raise Refused("config.json: " + "; ".join(wrong))
    if "machines" not in cfg:
        raise Refused("config.json names no machines, so there is nothing to measure (installation/INSTRUCTION.md, section 6)")
    db, away, before = None, None, []
    try:
        db = open_database()
        before = measured_since(db, timedelta(seconds=machines.LONGEST_SECS))
    except store.failures() as e:
        away = e
    for row in machines.look_at(cfg["machines"], stamp(now())):
        if not args.dry_run and not away:
            try:
                save_measurement(db, row)
            except store.failures() as e:
                away = e        # and the other rows do not try: each could wait some seconds for an answer
        if not args.dry_run and away:
            keep({"kind": "measurement", **row}, away)
        print(machines.in_words(row, before), flush=True)       # its own clock may end this process at any moment
    if args.dry_run:
        print("NOTHING WAS SAVED")
        return
    if not away:
        try:
            for line in bring_in(db):
                print(line)
        except store.failures() as e:       # it went away just now, and what waits still waits
            away = e
    if away:
        print(f"The database cannot be had now ({store.said(away)}). What it did not take waits in {waiting.folder_of(data_file())} for a later run")


def save_measurement(db, facts):
    with store.writing(db):
        db.add_measurements([{f: v for f, v in facts.items() if f != "kind"}])


def measured_since(db, ago):
    return db.measurements(stamp(now() - ago), stamp(now() + timedelta(seconds=1)))


def measuring_stopped(cfg, rows):
    """Whether this install measures its machines and has no row of the last minutes: nothing else would say so."""
    newest = max((r["measured_at"] for r in rows), default="")
    if "machines" not in cfg or newest > stamp(now() - timedelta(seconds=machines.LONGEST_SECS)):
        return []
    return [f"measuring the machines has stopped: the newest row is {f'of {newest} UTC' if newest else 'older than a day, or there is none'}"]


def machines_without_numbers(cfg, rows):
    """The machines that did not answer once in these rows of a day."""
    out = []
    for name in [m["name"] for m in cfg.get("machines", [])]:
        reasons = [r["not_measured_because"] for r in rows if r["machine"] == name]
        if None not in reasons:
            out.append(f"{name} has no numbers of the last day: " + (", ".join(sorted({*reasons})) or "nobody looked"))
    return out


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


def add_pieces(measured, rows, prefix):
    for piece in pieces(rows).values():
        measured.entries += piece.entries + piece.running()
        measured.gaps += [f"{prefix}{PIECES[piece.subject]}: {gap}." for gap in piece.gaps]
        if piece.goes_on():
            measured.open.append(PIECES[piece.subject])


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
        asked, answered = moment(question["asked_at"]), question["wait_ended_at"] and moment(question["wait_ended_at"])
        if question["person_chat_id"] is None:
            if question["asked_agent"] is None:
                continue        # a later version asked somebody else
            # The hours of the questions are those of people, so a wait for an agent stands in the line of steps only.
            if answered is None:
                measured.open.append("a question to an agent")
            if answered is None or answered >= asked:
                measured.entries.append(Entry(asked, answered, ASKED_AGENT, "agent"))
            else:
                measured.gaps.append(f"{ASKED_AGENT}: the end at {short(answered)} UTC is before its start.")
            continue
        measured.count["questions"] += 1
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
    """[(step, subagent, role, its four numbers)] of an assignment, one for each model; the numbers are None when the log is gone."""
    return [(r["step_id"], r["subagent_id"], r["role"], None if r["output_tokens"] is None else [r[f] for f in TOKENS]) for r in db.tokens_of(assignment)]


def amounts(entries, rows, tokens):
    """Give each span its tokens and lines in words: `40M tokens, 412 lines added, 95 removed`."""
    lines = {r["step_id"]: r for r in rows}
    for entry in entries:
        if entry.kind not in ("step", "piece") or entry.end is None:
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
    several tickets an assignment gives each an even part. One with nothing but a security review or tests has no lines to know of."""
    total, notes, unknown, early, late = [0] * 4, [], [], 0, 0
    assignments = [(assignment, clocked(rows), tickets) for assignment, rows, tickets in assignments if clocked(rows) or not rows]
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
            side = side_of(role)
            sides[side] = sides.get(side, 0) + sum(numbers) / len(tickets)
            elsewhere |= {*db.assignments_of_subagent(subagent)} - {assignment}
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
    names = db.assignments_of_ticket(code)
    assignments = [(name, known_steps(db.steps_of(name)), db.tickets_of(name)) for name in names]
    measured, unknown, engineer_models, efforts, lines = Measured(), [], set(), set(), []
    for assignment, rows, tickets in assignments:
        prefix = f"{assignment}: " if len(names) > 1 else ""
        measured.entries = []
        add_clocks(measured, assignment, rows, prefix)
        add_pieces(measured, rows, prefix)
        add_test_runs(measured, assignment, db.test_runs_of(assignment), tickets)
        add_questions(measured, assignment, db.questions_of(assignment))
        engaged = db.engagements_of(assignment)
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
    merged = [r["merged_at"] for r in db.tickets_with_code(code) if r["merged_at"] is not None]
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
            f"merge: {short(moment(at))} UTC" if len(at) > 10 else f"merge: {at}, the time is not measured" for at in merged[:1]]) if lines else None,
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
    rows = [r for assignment in db.assignments_of_ticket(code) for r in known_steps(db.steps_of(assignment))]
    return bool(rows) and min(rows, key=lambda r: r["step_id"])["step"] in STARTS


def show(args):
    wanted = codes(args.ticket)
    if not wanted or len(wanted) > 1:
        raise Refused(f"{args.ticket!r} is no ticket code")
    db = open_database()
    with store.reading(db):
        show_ticket(db, wanted[0])


def show_ticket(db, code):
    s = statistics(db, code)
    if s["measurement_notes"] is None:
        print(f"{code}: nothing recorded")
        return
    for f in tt.STATISTICS:
        v = ", ".join(s[f]) if isinstance(s[f], list) else f"{s[f]:.2f}" if isinstance(s[f], float) else s[f]
        print(f"{f.replace('_', ' ')}: {'-' if v in (None, '') else v}".replace("\n", "\n    "))
    if not from_the_start(db, code):
        print("\nNone of this goes to the tracker: the first saved step is not the start of a plan, of code or of its tests.")
    for assignment in db.assignments_of_ticket(code):
        print(f"\n{label(db, assignment)}")
        for x in db.steps_of(assignment):
            print(f"  step {x['step_id']}  {x['happened_at']}  {CALLED.get(x['step'], x['step'])}  {x['agent'] or '-'}"
                  + (f"  {in_findings(x['findings'])}" if x["findings"] is not None else ""))
        for q in db.questions_of(assignment):
            print(f"  question {q['question_id']}  {q['asked_at']}  until {q['wait_ended_at'] or 'open'}  {q['agent'] or '-'}"
                  + (f"  to {q['asked_agent']}" if q["asked_agent"] is not None else ""))
        results = collections.Counter(result_of(r["exit_code"]) for r in db.test_runs_of(assignment))
        if results:
            print("  test runs: " + ", ".join(f"{results[k]} {k}" for k in ("green", "red", "no result") if results[k]))


def shell_calls(log, since=None):
    """{id: [when, until when, the command]} of every shell call in one log since then, None as long as it has no result."""
    calls = {}
    for line in sources.lines_of(log, since):
        if b'"tool_use"' not in line and b'"tool_result"' not in line:
            continue
        try:
            r = json.loads(line)
            when, content = datetime.fromisoformat(r["timestamp"]), r["message"]["content"]
            for part in content if isinstance(content, list) else ():
                if part.get("name") == "Bash":      # a brief that quotes the command is none
                    calls[part.get("id")] = [when, None, str((part.get("input") or {}).get("command"))]
                elif part.get("type") == "tool_result" and part.get("tool_use_id") in calls:
                    calls[part["tool_use_id"]][1] = when
        except sources.ODD_LINE:
            continue
    return calls


def name_recorders(db):
    """Save which subagent recorded each step of the last days, found by the shell call that was running then and names the
    step and its folder. No variable says it to the command itself, and its log does not yet: a call may start seconds before
    its own line is written. The main sessions' logs are asked too, and where two fit, or a main session, the field stays empty."""
    rows = known_steps(db.steps_without_recorder(stamp(now() - timedelta(days=NAMED_DAYS))))
    root, found = agents_root(), {}
    for agent in {r["agent"] for r in rows}:
        mine = [r for r in rows if r["agent"] == agent]
        first = min(moment(r["happened_at"]) for r in mine)
        for log in root.glob(f"{agent}/.claude/projects/*/**/*.jsonl"):
            try:
                # A call that runs longer in the foreground than an hour is none: the harness ends it long before.
                calls = shell_calls(log, first - timedelta(hours=1)).values() if log.stat().st_mtime >= first.timestamp() else ()
            except OSError:
                continue
            for r in mine:
                at, (subject, step) = moment(r["happened_at"]), parts(r["step"])
                folder, commands = r["assignment"].split("/")[-1], [f"{subject}-ready"] if step == "received" else typed(r["step"])
                for begun, ended, command in calls:
                    if begun < at + timedelta(seconds=1) and (ended or begun + timedelta(seconds=CALL_SECS)) >= at and (
                            folder in command and any(c in command for c in commands) and (step != "received" or "--received" in command)):
                        found.setdefault(r["step_id"], set()).add(log)
    with store.writing(db):
        for step, logs in found.items():
            if len(logs) == 1 and [*logs][0].parent.name == "subagents":
                db.change_step(step, recorded_by_subagent_id=[*logs][0].stem.removeprefix("agent-"))


# ------------------------------------------------------------------ lines of code

def folder_of(assignment):
    """The worktree of an assignment, or None when it is gone."""
    home, _, name = assignment.rpartition("/")
    folder = agents_root() / home / "workspaces" / name
    return folder if home and (folder / ".git").exists() else None


def count_lines(db, assignment, root, until):
    """Save what the branch changed in every span that has ended, and up to every step, where that is not known yet. It is
    asked with every step, because the folder is gone soon after the last one. A step whose commit is its own base says
    nothing: the branch has either nothing of its own or landed."""
    counted = config().get("lines_of_code")
    rows = clocked(db.steps_of(assignment))
    known = {r["step_id"]: r for r in rows if r["git_commit"] and r["git_base_commit"]}
    if not counted or not known:
        return
    found = []

    def save(names, step, numbers):
        found.append((step, dict(zip(names, numbers))))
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
        with store.writing(db):
            for step, numbers in found:
                db.change_step(step, **numbers)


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
    """{message id: (when, its four numbers of tokens, its model)}. An answer stands in the log once per part. It belongs
    where its first part stands: the last one is often the call that records the next step."""
    found = {}
    with log.open("rb") as f:
        for line in f:
            if b'"usage"' not in line:
                continue
            try:
                r = json.loads(line)
                usage, message, when = r["message"]["usage"], r["message"]["id"], datetime.fromisoformat(r["timestamp"])
                model = r["message"].get("model")
                if model == "<synthetic>":
                    continue            # the harness wrote it, and nobody answered
                found[message] = (found.get(message, (when,))[0], [int(usage.get(n) or 0) for n in TOKENS.values()],
                                  model if isinstance(model, str) else "not in its log")       # and not None, or it is counted again every hour
            except sources.ODD_LINE:
                continue
    return found


def people_of(db, every):
    """{subagent: {assignment: "engineer", "expert" or "security reviewer"}}, from who recorded which step and who was named as the engineer. Who
    also had another part there is no security reviewer."""
    people = {}
    for assignment, rows in every.items():
        for e in db.engagements_of(assignment):
            people.setdefault(e["subagent_id"], {})[assignment] = "engineer"
        for r in sorted(rows, key=in_security_review):
            if r["recorded_by_subagent_id"]:
                people.setdefault(r["recorded_by_subagent_id"], {}).setdefault(
                    assignment, REVIEWER if in_security_review(r) else "engineer" if r["step"].endswith(("started", "ready")) else "expert")
    return people


def in_security_review(row):
    return parts(row["step"])[0] == SECURITY


def without_tests_of_others(rows, person):
    """These steps as this person's tokens see them. Tests are written by whoever recorded that they began, and by his helpers; where
    nobody knows who did, by everybody."""
    kept, whose, going = [], None, False
    for r in rows:
        if r["step"] == "tests started" and not going:
            whose, going = r["recorded_by_subagent_id"], True
        if not r["step"].startswith("tests") or whose in (None, person):
            kept.append(r)
        going = going and r["step"] != "tests ready"
    return kept


def with_helpers(person, folder, people, since):
    """[(subagent, its log, whether it is a helper)] of a person and of everybody it started since then, whom those started
    too. Who has a part in a ticket himself is nobody's helper. A log that is not there is None."""
    started = {}
    for meta in folder.glob("agent-*.meta.json"):
        try:
            if meta.stat().st_mtime >= since.timestamp():
                started.setdefault(json.loads(meta.read_text(encoding="utf-8")).get("parentAgentId"), []).append(
                    meta.name.removeprefix("agent-").removesuffix(".meta.json"))
        except (OSError, *sources.ODD_LINE):
            continue
    team = [person]
    for one in team:        # it grows while it is read
        team += [s for s in started.get(one, []) if s not in people and s not in team]
    logs = [(s, folder / f"agent-{s}.jsonl", s != person) for s in team]
    return [(s, log if log.exists() else None, helper) for s, log, helper in logs]


def span_at(when, rows, entries, side):
    """The step whose span an answer at this time belongs to, or None outside the work. It belongs to one span only: an
    engineer's to the tests it writes or else to the work, an expert's to the review, and to what runs beside it when there is none. An
    security reviewer's belong to that review, and nobody else's do. In a gap between two spans it is the last step before it. `rows` are his,
    without_tests_of_others()."""
    of_security = side == REVIEWER
    rows = [r for r in rows if in_security_review(r) == of_security]
    there = [e for e in entries if (e.words == PIECES[SECURITY]) == of_security and e.start <= when and (e.end is None or when < e.end)]
    if there:
        order = [PIECES["tests"], "", "review"] if side == "expert" else ["review", "", PIECES["tests"]]     # the last one first
        return max(there, key=lambda e: (order.index(e.words if e.words in order else ""), e.start)).step
    before = [r["step_id"] for r in rows if moment(r["happened_at"]) <= when]
    return before[-1] if before and when < moment(rows[-1]["happened_at"]) else None


def count_tokens(db):
    """Save what each subagent used in each span. Who has a part in an assignment that is not finished and counted is read, for
    all his assignments. An answer counts once, by its id. When it falls into several assignments of one subagent, each
    gets an even part. Whose log is gone keeps what was read before, or gets a row without numbers, which the notes name.
    Numbers from before the model was kept are counted once more, as long as their log is there."""
    every = {a: rows for a in db.assignments() if (rows := known_steps(db.steps_of(a)))}
    counted = db.tokens_counted_at()
    limit, at = stamp(now() - timedelta(days=COUNTED_DAYS)), stamp(now())
    logs = sources.subagent_logs(agents_root())
    without_model = {a for a, subagent in db.counted_without_a_model() if subagent in logs}
    todo = {a for a, rows in every.items() if rows[-1]["happened_at"] >= limit and (a in without_model or not (
        all(c.state is None for c in replay(rows).values()) and not any(p.goes_on() for p in pieces(rows).values())
        and counted.get(a, "") > rows[-1]["happened_at"]))}
    people = people_of(db, every)
    seen, used_per_step, gone = set(), {}, []
    for person, sides in people.items():
        if not todo.intersection(sides):
            continue
        since = min(moment(every[a][0]["happened_at"]) for a in sides)
        his = {a: without_tests_of_others(every[a], person) for a in sides}
        entries = {a: spans(rows) + [e for p in pieces(rows).values() for e in p.entries + p.running()] for a, rows in his.items()}
        team = with_helpers(person, logs[person].parent, people, since) if person in logs else [(person, None, False)]
        for subagent, log, helper in team:
            role = {a: side + "'s helper" * helper for a, side in sides.items()}
            if log is None:
                gone += [(a, subagent, role[a]) for a in sides]
                continue
            for a in sides:         # the finished ones too: their part gets smaller when a new one had some of it
                used_per_step[a, subagent, role[a]] = {}
            for message, (when, numbers, model) in answers(log).items():
                if message in seen:
                    continue            # a copy of a conversation holds the answers it began with
                seen.add(message)
                places = {a: step for a, side in sides.items() if (step := span_at(when, his[a], entries[a], side))}
                for a, step in places.items():
                    sums = used_per_step[a, subagent, role[a]].setdefault((step, model), [0] * len(TOKENS))
                    for n, number in enumerate(numbers):
                        sums[n] += number / len(places)
    with store.writing(db):
        for (a, subagent, role), sums in used_per_step.items():
            db.set_tokens(a, subagent, role, {place: [*map(round, numbers)] for place, numbers in sums.items()}, at)
        for a, subagent, role in gone:
            db.keep_tokens_of_a_lost_log(a, subagent, role, every[a][0]["step_id"], at)


# ------------------------------------------------------------------ what only the page shows, copied every hour

def asking(root):
    """Git in this repository, with time enough for the history of a whole branch."""
    def ask(*argv, **more):
        return git(root, *argv, until=time.monotonic() + GIT_SECS, **more)
    return ask


def copy_sources(db, cfg, tracker, rows, begun):
    """Ask every source for what is new, and say of each table up to when it is complete. A source that does not answer is named
    and keeps its last values, and the others go on. What is complete is written last and at once: whoever sees it move finds the
    rows of this copy there. Returns sentences."""
    def tried(when_it_fails, copy, *more):
        """What it says, or None when it failed. What others write can raise anything, and it stands there again in an hour: only a database
        that is away ends the copy."""
        try:
            return copy(db, *more) or []
        except Exception as e:      # noqa: BLE001
            of_the_database = isinstance(e, store.failures())
            if of_the_database and store.is_away(e):
                raise
            said.append(f"{when_it_fails}: {store.said(e) if of_the_database else e if isinstance(e, FleetError) else type(e).__name__}")
    before = {r["copied_table"]: r["complete_until"] for r in db.copies()}
    said, complete = [], {"tickets": begun}
    for table, copy in (("tickets", copy_pages), ("releases", copy_releases), ("landed_lines", copy_landed_lines), ("account_switches", copy_switches),
                        ("standstills", copy_standstills), ("working_times", copy_working_times), ("questions", copy_questions), ("step_tokens", count_tokens)):
        at = stamp(now())
        some = tried(f"`{table}` is not complete", copy, *(() if copy is count_tokens else (cfg, before.get(table), tracker, rows)))
        if some is None:
            complete.pop(table, None)
        elif some is not NOT_ASKED:
            complete.setdefault(table, at)
            said += some
    tried("the lines of the folders without a ticket are not known", lambda db: said.extend(copy_errand_lines(db)))
    tried("the working hours of the waits are not known", add_working_hours)
    tried("nobody could say which tickets went live", save_live, cfg, tracker)
    tried("nobody could say which test runs are gone", note_gone)
    with store.writing(db):
        for table, at in complete.items():
            db.set_copied(table, at)
    return said


NOT_ASKED = object()        # a source that this install does not have; its table then says nothing about completeness


def copy_pages(db, cfg, before, tracker, rows):
    """When each ticket was asked for, and the first paragraph of its page. A page is read again only when it changed since the
    last copy: each one is a question of its own."""
    known = {r["notion_page_id"]: r for r in db.tickets()}
    asked, todo = {}, []
    for page, got in rows:
        made, link = sources.utc(page["created_time"]), re.search(r"/p(\d{10})\d{6}(?!\d)", got.get("request_link") or "")
        first = min(made, stamp(datetime.fromtimestamp(int(link[1]), UTC))) if link else made
        if known[page["id"]]["asked_at"] != first:
            asked[page["id"]] = {"asked_at": first}
        if known[page["id"]]["summary"] is None or before is None or sources.utc(page["last_edited_time"]) >= stamp(moment(before) - timedelta(minutes=5)):
            todo.append(page["id"])
    with store.writing(db):
        db.save_tickets(asked)
    for n in range(0, len(todo), SAVED_AT_ONCE):
        found = {page: {"summary": first_paragraph(page)} for page in todo[n:n + SAVED_AT_ONCE]}
        with store.writing(db):
            db.save_tickets({page: fields for page, fields in found.items() if fields["summary"] is not None})


def first_paragraph(page):
    """The first paragraph of a ticket's page that has words, "" for a page without one, None when it cannot be read."""
    try:
        blocks = tt.call("GET", f"/v1/blocks/{page}/children?page_size=50")["results"]
    except EnvironmentFault as e:
        if getattr(e, "status", None) not in (403, 404):
            raise
        return None
    words = ("".join(t["plain_text"] for t in b["paragraph"]["rich_text"]).strip() for b in blocks if b["type"] == "paragraph")
    return next(filter(None, words), "")[:SUMMARY_CHARACTERS]


def copy_releases(db, cfg, before, tracker, rows):
    """The deploys of the live server. The stores' days are recorded by hand: `record release`."""
    deployed = cfg.get("server_releases")
    if not deployed:
        return NOT_ASKED
    root = paths.install_root()
    ask = asking(root)
    sources.fetched(ask, deployed["branch"])
    known = {r["git_commit"] for r in db.releases() if r["server_live_at"]}
    since = before and f"{moment(before) - timedelta(days=LOOKED_BACK_DAYS):%Y-%m-%d}"
    found = sources.server_releases(root, ask, deployed, known, since)
    with store.writing(db):
        db.add_releases(found)


def copy_landed_lines(db, cfg, before, tracker, rows):
    """The lines of every commit that is on the main branch, and which work each commit was made in."""
    work = cfg.get("landed_work")
    if not work:
        return NOT_ASKED
    ask = asking(paths.install_root())
    codes_known = {r["code"].upper() for r in db.tickets() if r["code"]}
    for some in sources.landed_lines(ask, sources.fetched(ask, work["branch"]), db.landed_commits(), agents(), codes_known, work["kinds"],
                                     work["agent_in_first_line"]):
        with store.writing(db):
            db.add_landed_lines(some)
    limit = stamp(now() - timedelta(days=COUNTED_DAYS))
    loose, owners, without_clone = db.commits_without_work(limit), {}, {}
    # The first piece of work that has a commit keeps it: a branch that was cut from another one runs through its commits too. Every step
    # is asked for in its own folder: an agent can work in more than one repository.
    for step in db.steps_with_commits(limit) if loose else ():
        agent = step["assignment"].partition("/")[0]
        if agent not in loose.values():
            continue
        try:
            own = asking(folder_of(step["assignment"]) or paths.home_project(agents_root() / agent))
            for commit in sources.own_commits(own, step["git_commit"], step["git_base_commit"]):
                if loose.get(commit) == agent:
                    owners.setdefault(commit, step["assignment"])
        except EnvironmentFault as e:
            without_clone[agent] = e
        except subprocess.CalledProcessError:
            continue            # Git dropped this commit, or it is of another repository: nothing on the main branch holds it
    with store.writing(db):
        db.tie_commits(owners)
    return [f"{agent}: where its folder is gone, nobody can say in which work a commit was made: {e}" for agent, e in without_clone.items()]


def copy_switches(db, cfg, before, tracker, rows):
    """From the ledger that /agent-revive's settings name."""
    settings = paths.skill_context("agent-revive") / "config.json"
    ledger = (tt.read_json(settings).get("accounts") or {}).get("handover_ledger_file") if settings.exists() else None
    if not ledger:
        return NOT_ASKED
    found, unread = sources.account_switches(Path(os.path.expandvars(os.path.expanduser(ledger))), agents(), stamp(now() - timedelta(days=1)))
    with store.writing(db):
        db.add_account_switches(found)
    return [f"{unread} rows that are new in the ledger of account switches have a time that cannot be read, so they are not counted"] if unread else []


def copy_standstills(db, cfg, before, tracker, rows):
    """From the agents' own logs. An agent that keeps none is not named anywhere, and page_settings() says since when each does."""
    said, known = [], db.all_rows("standstills")
    for agent in agents():
        logs = sources.main_logs(agents_root(), agent)
        since = before and moment(before) - timedelta(days=1)       # so that what it cannot read is named in the night too
        for s in sorted((s for s in known if s["agent"] == agent), key=lambda s: s["account_used_up_at"], reverse=True):
            if since and moment(s["account_used_up_at"]) <= since and (s["went_on_at"] is None or moment(s["went_on_at"]) >= since):
                since = moment(s["account_used_up_at"])     # from inside it would seem to begin later
        found, unknown = sources.standstills([log for log in logs if since is None or log.stat().st_mtime >= since.timestamp()], since)
        with store.writing(db):
            db.save_standstills([{"agent": agent, "account_used_up_at": stamp(a), "went_on_at": b and stamp(b)} for a, b in found])
        if unknown:
            said.append(f"{agent}: {unknown} answers say that the account is used up in words this program does not know, so they are not counted")
    return said


def copy_working_times(db, cfg, before, tracker, rows):
    """When every subagent worked and in which folder, since the first recorded step, and which tickets those folders are for. A log
    that has grown is read again as a whole and its rows are replaced, so that nothing has to be remembered between two copies.
    Where a log is gone, its rows stay. One that is there and cannot be read is named by every copy: its hours are missing."""
    began = db.first_recorded()["steps"]
    if not began:
        return NOT_ASKED
    root, known = agents_root(), db.folders()
    spelled = {str(root), os.path.expanduser(paths.host()["agents_root"]).rstrip("/")}
    folders = re.compile(rf"(?:{'|'.join(map(re.escape, spelled))})/([\w-]+)/workspaces/({FOLDER_NAME})", re.A)
    unread = collections.defaultdict(list)

    @functools.lru_cache(None)
    def is_folder(name):
        return name in known or (root / name.replace("/", "/workspaces/")).is_dir()
    logs = sources.subagent_logs(root)
    whose = {subagent: log.relative_to(root).parts[0] for subagent, log in logs.items()}
    unsaid = [subagent for subagent in db.helpers_without_an_agent() if subagent in whose]
    for n in range(0, len(unsaid), SAVED_AT_ONCE):      # hours from before that was saved: the place of the log says it, and none is read again
        with store.writing(db):
            db.save_whose_helpers({subagent: whose[subagent] for subagent in unsaid[n:n + SAVED_AT_ONCE]})
    for subagent, log in logs.items():
        try:
            if before and log.stat().st_mtime < (moment(before) - timedelta(minutes=5)).timestamp() and os.access(log, os.R_OK):
                continue
            found = sources.working_times(log, moment(began), folders, is_folder)
        except FileNotFoundError:
            continue            # it was packed away
        except OSError:
            unread[whose[subagent]].append(subagent)
            continue
        kind = sources.kind_of_agent(log)
        with store.writing(db):
            db.replace_working_times(subagent, [{"assignment": folder, "subagent_id": subagent, "agent_kind": kind, "began_at": stamp(a), "ended_at": stamp(b), "agent": whose[subagent]}
                                                for folder, a, b in found])
    return [f"{agent}: {len(some)} logs of its subagents cannot be read, so their hours are missing: {', '.join(sorted(some)[:3])}{' and others' if len(some) > 3 else ''}. "
            "`touch` each of them when it can be read again" for agent, some in sorted(unread.items())] + copy_folder_tickets(db)


def copy_folder_tickets(db):
    """The tickets of the folders in which nobody recorded a step for one, from the line `tickets:` of their workspace.md. A line
    that names codes counts for as long as the folder is there, so a line that is corrected is followed. `none` only fills an empty
    place, and anything else changes nothing: what somebody said by hand stays. Returns the lines that cannot be read."""
    said, wanted, have = [], {}, db.folder_tickets()
    in_tracker = {(r["code"] or "").upper() for r in db.tickets()}
    for folder in sorted(db.folders() - db.assignments_with_a_ticket()):
        root = folder_of(folder)
        line = TICKETS.search(workspace(root)[1] or "") if root else None
        there = codes(line[1]) if line else None
        if line and there is None:
            said.append(f"{folder.partition('/')[0]}: the `tickets:` line of {folder} cannot be read: {line[1][:60]!r}")
        elif there == [] and folder not in have:
            wanted[folder] = []
        elif there and sorted(there) != sorted(have.get(folder, [])) and (not have.get(folder) or in_tracker.issuperset(there)):
            wanted[folder] = there      # a code that the tracker does not know never replaces one: it may have been changed there
    with store.writing(db):
        db.set_folder_tickets(wanted)
    return said


def copy_errand_lines(db):
    """The line `errand:` in the workspace.md of each folder that is there and has no ticket. A new one replaces the old one, a line that was
    taken out goes, and one that is refused changes nothing. Returns those, with the rule and never with their text."""
    said, tickets, have, names = [], db.tickets_of_all_assignments(), {e["assignment"]: e for e in db.errands() if e["assignment"]}, None
    for folder in sorted(f for f in db.folders() if not tickets.get(f)):
        root = folder_of(folder)
        text = workspace(root)[1] if root else None
        if text is None:
            continue
        found, old = ERRAND.search(text), have.get(folder)
        line = found[1] if found and found[1].lower() != "none" else ""
        if line and not (old and old["line"] == line):
            names = names_of_people() if names is None else names
            try:
                line = checked_line(line, names)
            except Refused as e:
                said.append(f"{folder.partition('/')[0]}: the line `errand:` in the workspace.md of {folder} is not saved: {e}")
                continue
        if line == (old["line"] if old else ""):
            continue
        with store.writing(db):
            if not old:
                db.add_errand(agent=folder.partition("/")[0], line=line, assignment=folder)
            else:
                db.change_errand(old["errand_id"], **({"line": line} if line else {"withdrawn_reason": "its line was taken out"}))
    return said


def people():
    """[each person in the table of /availability], with their names and chat ids."""
    settings, wrong = working_hours.read_config()
    if settings is None:
        raise FleetError(wrong[0])
    rows, bad, wrong = working_hours.read_table(settings.hours_file)
    if wrong or bad:
        raise FleetError(wrong[0] if wrong else bad[0].findings[0])
    return rows


def copy_questions(db, cfg, before, tracker, rows):
    """The questions that nobody recorded, from the rows of the agents' blockers.md: a row that names a ticket and one person or agent
    is one, and of two in one row nobody can tell which one waits. It began when the copy first saw it, or when its message was sent if that
    was since the last copy and at most an hour ago: the address alone may be an old thread's, and the last copy that read every list may
    be long ago. It ended when the row is gone, at most an hour after it was last seen. What somebody recorded always counts
    more: an open question of that agent, ticket and person takes the row along, and a row that outlives its answer opens nothing."""
    at, wrong, others = now(), [], []
    in_tracker = {r["code"].upper() for r in db.tickets() if r["code"]}
    whom = {name: ("asked_agent", name) for name in agents()}
    whom.update({p.person.lower(): ("person_chat_id", p.chat_ids[0]) for p in people() if p.chat_ids})
    same_person = {chat: ("person_chat_id", p.chat_ids[0]) for p in people() for chat in p.chat_ids}
    for agent in agents():
        file = agents_root() / agent / "blockers/blockers.md"
        every = [q for q in db.all_rows("questions") if q["agent"] == agent]
        try:
            standing, uncounted = sources.waiting_for(file, in_tracker, whom)
        except (OSError, ValueError, FleetError) as e:
            if not isinstance(e, FileNotFoundError) or any(q["last_seen_in_blockers_at"] and not q["wait_ended_at"] for q in every):
                wrong.append(str(e) if isinstance(e, FleetError) else f"{file} cannot be read ({type(e).__name__})")
            continue
        why = collections.Counter(uncounted)
        others += [f"{agent} {len(uncounted)} ({', '.join(f'{n} with {reason}' for reason, n in sorted(why.items()))})"] if why else []
        with store.writing(db):
            every = [q for q in db.all_rows("questions") if q["agent"] == agent]
            tickets, seen = db.tickets_of_all_assignments(), set()
            for (code, person), asked in standing.items():
                same = [q for q in every if code in tickets.get(q["assignment"], ()) and person == (
                    ("asked_agent", q["asked_agent"]) if q["asked_agent"] else same_person.get(q["person_chat_id"], ("person_chat_id", q["person_chat_id"])))]
                mine = [q for q in same if not q["wait_ended_at"] and not q["withdrawn_reason"]] or [
                    q for q in same if before and (q["last_seen_in_blockers_at"] or q["wait_ended_at"] or "") >= before]
                for q in mine:
                    db.change_question(q["question_id"], last_seen_in_blockers_at=stamp(at))
                    seen.add(q["question_id"])
                if not mine:
                    # No command can give this name to work: a step recorded with `--ticket` would take the question along otherwise.
                    name = f"blockers.md {code}"
                    db.add_question(**{person[0]: person[1]}, assignment=name, agent=agent, last_seen_in_blockers_at=stamp(at),
                                    asked_at=asked if before and asked and max(before, stamp(at - timedelta(hours=1))) < asked <= stamp(at) else stamp(at))
                    db.set_folder_tickets({name: [code]})
            for q in every:
                if q["last_seen_in_blockers_at"] and not q["wait_ended_at"] and not q["withdrawn_reason"] and q["question_id"] not in seen:
                    ended = min(stamp(at), stamp(moment(q["last_seen_in_blockers_at"]) + timedelta(hours=1)))
                    db.change_question(q["question_id"], wait_ended_at=ended, working_time_during_wait=None)
    if others:
        print(f"Rows of the agents' blockers.md that count for no ticket: {', '.join(others)}")
    if wrong:
        raise FleetError("; ".join(wrong))


def add_working_hours(db):
    """Which part of every wait lay in that person's working hours: of an open question up to now, and once more of one that has ended
    when /availability could not say it then. It asks before it writes, and an answer that somebody records meanwhile stays."""
    for q in db.questions_without_working_hours(stamp(now() - timedelta(days=COUNTED_DAYS))):
        worked, _ = working_time(q["person_chat_id"], moment(q["asked_at"]), moment(q["wait_ended_at"]) if q["wait_ended_at"] else now())
        with store.writing(db):
            if worked is not None and db.question(q["question_id"])["wait_ended_at"] == q["wait_ended_at"]:
                db.change_question(q["question_id"], working_time_during_wait=worked)


def save_live(db, cfg, tracker):
    """When each finished ticket reached people: with the first release that holds its last commit with implementation, because a note or a
    test after the release would move the day. Only a ticket without any goes by its last commit. One that changed only the server
    is live with the server's release, every other one with the stores'. The version has to be the ticket's own: where nobody knows
    the day of a version, the day of the next one would be wrong. A day that nobody can know stays empty."""
    deployed, kinds, releases = cfg.get("server_releases"), (cfg.get("landed_work") or {}).get("kinds"), db.releases()
    words = tt.steps(tracker)
    todo = [t for t in db.tickets() if t["code"] and t["live_at"] is None and t["status"] in (*words["merged"], *words["released"])]
    in_stores = sorted((r for r in releases if r["stores_live_at"]), key=lambda r: r["stores_live_at"])
    if not todo or not releases:
        return
    ask, tickets, commits_of = asking(paths.install_root()), db.tickets_of_all_assignments(), {}
    for r in sorted(db.all_rows("landed_lines", ("git_commit", "committed_at", "assignment", "ticket_codes", "kind")), key=lambda r: r["committed_at"]):
        for code in r["ticket_codes"].split(", ") if r["ticket_codes"] else tickets.get(r["assignment"], ()):
            of_this = commits_of.setdefault(code, {})       # {commit: whether it holds implementation}, the last one last
            of_this[r["git_commit"]] = of_this.get(r["git_commit"], False) or r["kind"] == sources.KINDS[0]
    with_server = first_with(ask, sorted((r for r in releases if r["server_live_at"]), key=lambda r: r["server_live_at"]))
    with_stores = first_with(ask, in_stores)
    live = {}
    for t in todo:
        commits = commits_of.get(t["code"].upper(), {})
        same = [r for r in in_stores if r["version"] == t["version"]]
        if commits:
            last = ([c for c, implements in commits.items() if implements] or [*commits])[-1]
            if deployed and kinds is not None and only_server(ask, commits, deployed["files"], kinds):
                n, release = with_server.get(last, (0, None))
                at = release["server_live_at"] if n else None       # what the first known release holds may have been live before
            else:
                _, release = with_stores.get(last, (0, None))
                at = release["stores_live_at"] if release and release["version"] == t["version"] else None
        elif t["merged_at"]:
            at = next((r["stores_live_at"] for r in same if r["stores_live_at"][:10] >= t["merged_at"][:10]), None)
        else:
            at = same[0]["stores_live_at"] if len(same) == 1 and t["status"] in words["released"] else None
        if at:
            live[t["notion_page_id"]] = at
    with store.writing(db):
        db.set_live(live)


def first_with(ask, releases):
    """{commit: (the place of the first of these releases that holds it, the release)}"""
    found, before = {}, []
    for n, release in enumerate(releases):
        try:
            commits = ask("rev-list", release["git_commit"], *before).split()
        except subprocess.CalledProcessError:
            continue            # its commit is no longer in this repository
        found.update(dict.fromkeys(commits, (n, release)))
        before.append(f"^{release['git_commit']}")
    return found


def only_server(ask, commits, patterns, kinds):
    """Whether these commits changed nothing of the app: all files that count as implementation are the server's."""
    files = {f.lstrip("\n") for f in ask("log", "--no-walk", "--stdin", "-z", "--name-only", "--format=", given="\n".join(commits).encode()).split("\0")} - {""}
    code = [f for f in files if next((k["kind"] for k in kinds if re.search(k["pattern"], f)), sources.KINDS[0]) == sources.KINDS[0]]
    return all(any(re.search(p, f) for p in patterns) for f in code)


def note_gone(db):
    """Note that the process of a run is gone and nobody saved its end. The run's number holds the time it joined and its process. A
    process that began later has the number of the old one and is another. Where looking fails, nothing is noted."""
    gone = []
    for run in db.runs_without_an_end():
        joined, process = map(int, run["test_run_id"].split("-"))
        began = services.proc_start(process)
        if began is None:
            try:
                os.kill(process, 0)
                continue
            except ProcessLookupError:
                pass
            except (OSError, OverflowError):
                continue
        elif began <= joined + 2:
            continue
        gone.append(run["test_run_id"])
    with store.writing(db):
        db.note_gone(gone, stamp(now()))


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
    if kind == "date":          # a day, or a time with its zone
        return None if not v else v["start"] if len(v["start"]) == 10 else sources.utc(v["start"])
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
    names.update({c: n for block in OWN_FIELDS for c, n in (cfg.get(block) or {}).items() if not c.startswith("_")})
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
                if c == "found_by" and got[c]:
                    got[c] = got[c].lower()
            except (Unreadable, KeyError) as e:
                why = str(e) if isinstance(e, Unreadable) else "it is of a type this script cannot read"
                said.append(f"{n!r} keeps its last value on {page['id']}: {why}")
        rows.append((page, got))
    return source, rows, said


def copy_tickets(db, rows):
    """Write the copy, and let the measured rows follow a code that was changed in the tracker."""
    said, at = [], stamp(now())
    known = {r["notion_page_id"]: r["code"] for r in db.tickets()}
    live = {page["id"] for page, _ in rows}
    by_code = {(c or "").upper(): p for p, c in known.items() if c and p not in live}   # gone, or made anew under another id
    changed, copies = {}, {}
    for page, got in rows:
        if page["id"] not in known:
            old = by_code.pop((got.get("code") or "").upper(), None)
            if old:
                db.ticket_has_new_page(old, page["id"])
                known[page["id"]] = known.pop(old)
        before, after = (known.get(page["id"]) or "").upper(), (got.get("code") or "").upper()
        if before and after and before != after:
            changed[before] = after
        copies[page["id"]] = {**{c: float(v) if c == "rank" and v is not None else v for c, v in got.items()}, "copied_at": at}
    db.save_tickets(copies)
    db.save_statuses({page["id"]: got.get("status") for page, got in rows}, at)     # the tracker knows only today's
    if changed:
        said += [f"{a} is now {b}: what was recorded for it moved along" for a, b in changed.items()]
        db.rename_codes(changed)
    said += [f"{c or 'a ticket without a code'} is no longer in the tracker: its last values stay"
             for p, c in known.items() if p not in live]
    return said


def summed(db):
    """{code: its statistics} for every ticket with something recorded. All are empty where the work began before it was
    recorded. It reads one state of the database and holds up no writer: with many runs this takes seconds."""
    with store.reading(db):
        return worked_out(db)


def worked_out(db):
    recorded = {}
    for code in db.ticket_codes():
        recorded[code] = {**(statistics(db, code) if from_the_start(db, code) else dict.fromkeys(tt.STATISTICS)), "ticket_code": code}
    return recorded


def save(db, recorded):
    """All but the engineers' models and efforts: these have rows of their own (engage())."""
    db.save_statistics({f: v for f, v in s.items() if f not in ("engineer_models", "engineer_reasoning_effort")} for s in recorded.values())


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


def undamaged():
    """The database, when its own check of itself passes. One whose list of tables is damaged cannot even be opened."""
    try:
        db = open_database(store.WHOLE_SECS)
        bad = db.damage()
    except store.failures() as e:
        if not store.is_damaged(e):
            raise
        bad = store.said(e)
    if bad:
        raise EnvironmentFault(f"the database's own check of itself does not pass, so nothing was read, written or backed up: {bad}. "
                               f"Put the last good copy back with `create --from` ({backups()[0]})")
    return db


def backups():
    """The folder of the backups, and the hour of each one that is there, the oldest first. Other files are nobody's business here,
    and neither is an hour still to come, from a clock that was wrong: such files would count as the newest and cost every real one."""
    folder = paths.agent_home() / "state" / SKILL
    return folder, sorted(p.stem for p in folder.glob("*.sqlite3")
                          if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d", p.stem) and p.stem <= f"{now():{HOUR}}")


def outlived(hours):
    """The backups that may go, of these."""
    first = {}
    for hour in sorted(hours):
        first.setdefault(hour[:10], hour)
    return set(hours) - set(sorted(hours)[-KEPT_HOURS:]) - set(sorted(first.values())[-KEPT_DAYS:])


def back_up(db):
    folder, _ = backups()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    file = folder / f"{now():{HOUR}}.sqlite3"
    db.backup(file)
    for hour in outlived(backups()[1]):
        (folder / f"{hour}.sqlite3").unlink(missing_ok=True)
    print(f"BACKED UP to {file}")
    hand_to_the_page(file)


def folder_of_the_page():
    """All that a page of these statistics is given: PAGE_NUMBERS and PAGE_SETTINGS. It stands beside the database and is made together with
    the page, so an install without one has no page. The folders above it are closed to everybody else, so what is in it can be readable."""
    return Path(data_file()).with_suffix(".page")


def hand_to_the_page(kept):
    """A page reads a copy of the newest backup and has no way to the database: whoever took it over could read that copy, and change
    or fill up nothing. A backup counts as made also when this fails."""
    folder = folder_of_the_page()
    if not folder.is_dir():
        return
    try:
        with contextlib.closing(store.open_to_read({"kind": "sqlite", "file": str(kept)})) as db:
            db.backup(folder / PAGE_NUMBERS, 0o644)
    except (OSError, *store.failures()) as e:
        print(f"THE PAGE KEEPS THE NUMBERS IT HAD: {folder} did not get the new ones: {store.said(e)}")


def page_behind():
    """Whether a page is here and has old numbers. It says so itself, but only to somebody who opens it."""
    folder = folder_of_the_page()
    if not folder.is_dir():
        return []
    file = folder / PAGE_NUMBERS
    came = datetime.fromtimestamp(file.stat().st_mtime, timezone.utc) if file.exists() else None
    if came and came > now() - timedelta(hours=LATE_HOURS):
        return []
    return [f"the page {f'got its last numbers at {stamp(came)} UTC' if came else 'has no numbers'}, and each backup should bring it new ones: `process_statistics.py backup` says why it does not"]


def backup(args):
    back_up(undamaged())


def backups_stopped():
    """Whether the hourly backup is installed here and makes none any more: nothing else would say so."""
    folder, hours = backups()
    if not (services.unit_dir() / TIMER).exists() or hours and hours[-1] > f"{now() - timedelta(hours=LATE_HOURS):{HOUR}}":
        return []
    return [f"the hourly backup has stopped: the newest in {folder} is {hours[-1] + ' UTC' if hours else 'none at all'}. "
            f"`systemctl --user status {TIMER.replace('timer', 'service')}` says why"]


def copies_stopped(db):
    """Whether the hourly copy is installed here and makes none any more. The page itself says up to when its numbers are."""
    newest = max((r["complete_until"] for r in db.copies()), default="")
    if not (services.unit_dir() / COPY_TIMER).exists() or newest > stamp(now() - timedelta(hours=COPY_LATE_HOURS)):
        return []
    return [f"the hourly copy has stopped: the newest is {f'of {newest} UTC' if newest else 'none at all'}. "
            f"`systemctl --user status {COPY_TIMER.replace('timer', 'service')}` says why"]


# ------------------------------------------------------------------ what the page cannot see for itself

def kept_settings():
    """The settings that the page has now, or {}."""
    try:
        return json.loads((folder_of_the_page() / PAGE_SETTINGS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def settings_of_the_page(cfg, tracker):
    """What a page needs beside the rows. It may run where it can read neither these settings nor the agents' logs."""
    page, words, everybody = {k: v for k, v in cfg["page"].items() if not k.startswith("_")}, tt.steps(tracker), people()
    zone = working_hours.read_config()[0].default_hours.zone
    return {**page, "time_zone": zone, "zone_name": zone.rpartition("/")[2].replace("_", " "),
            "agents": {name: name.capitalize() if name.isalpha() else name for name in agents()},
            "people": {chat: person.person for person in everybody for chat in person.chat_ids},
            "finished_statuses": [*words["merged"], *words["released"]], "released_statuses": words["released"],
            "may_open": {entry["name"].lower(): entry["devices"] for entry in page["may_open"]}}


def logs_begin():
    """{agent: since when its own logs say when its account was used up}. Old logs are packed away, and what was read from them
    stays: the first day that was ever known counts."""
    known, found = kept_settings().get("logs_begin") or {}, {}
    for agent in agents():
        begins = [stamp(at) for log in sources.main_logs(agents_root(), agent) if (at := sources.begins_at(log))] + ([known[agent]] if agent in known else [])
        if begins:
            found[agent] = min(begins)
    return found


def page_settings(args):
    """Print them as JSON. --give also puts them where the page finds them, and from then on `check` says when they have changed."""
    cfg, tracker = config(), tracker_config()
    if found := config_findings(cfg, tracker):
        raise Refused("config.json: " + "; ".join(found))
    if "page" not in cfg:
        raise Refused("config.json has no `page`: config.example.json says what belongs there")
    text = json.dumps({**settings_of_the_page(cfg, tracker), "logs_begin": logs_begin()}, indent=2, ensure_ascii=False)
    if args.give:
        if not folder_of_the_page().is_dir():
            raise Refused(f"there is no page here: {folder_of_the_page()} is made together with it")
        store.write_whole(folder_of_the_page() / PAGE_SETTINGS, text, 0o644)
    print(text)


def page_changed(cfg, tracker):
    """Whether the page has other settings than config.json and the other skills say now. An install that never gave it any has no page.
    When the first logs begin is no setting, and reading that takes longer than a check may."""
    has = kept_settings()
    has.pop("logs_begin", None)
    if not has or "page" not in cfg:
        return []
    try:
        now_there = settings_of_the_page(cfg, tracker)
    except FleetError:
        return []       # the table of working hours cannot be read, and the check of /availability says so
    other = sorted(k for k in {*has, *now_there} if has.get(k) != now_there.get(k))
    return [f"the page has other settings than this install: {', '.join(other)}. `process_statistics.py page-settings --give` gives it the new ones"] if other else []


def fill(args):
    tracker = tracker_config()
    cfg = config()
    wrong = tt.config_findings(tracker) + config_findings(cfg, tracker)
    if wrong:
        raise Refused("config.json: " + "; ".join(wrong))
    accepted = [c for text in args.accept_smaller for c in codes(text) or [text]]
    alone = copying_alone(args.apply)
    if not alone:
        print("another copy is running, so this one did nothing")
        return
    with alone:
        fill_alone(args, cfg, tracker, accepted)


def copying_alone(waits):
    """The file that one copy holds as long as it runs, or None when another one has it. Two at once would read every source twice and
    save every new row twice. The nightly run waits, because it only comes once a day."""
    file = open(Path(data_file()).with_suffix(".copying"), "a", encoding="utf-8")
    until = time.monotonic() + (COPY_WAITS_SECS if waits else 0)
    while True:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return file
        except BlockingIOError:
            if time.monotonic() < until:
                time.sleep(2)
                continue
            file.close()
            if waits:
                raise EnvironmentFault(f"another copy has been running for more than {COPY_WAITS_SECS // 60} minutes, so nothing was done") from None
            return None


def fill_alone(args, cfg, tracker, accepted):
    db = undamaged()
    waited = bring_in(db)
    begun = stamp(now())
    source, rows, said = read_tracker(cfg, tracker)
    looks = measured_since(db, timedelta(days=1))       # after the tracker, which can take minutes: they would count as missed looks
    said += backups_stopped() + copies_stopped(db) + page_behind() + (measuring_stopped(cfg, looks) or machines_without_numbers(cfg, looks)) + waited + [f"{file} waited and was not taken. What it holds is not recorded" for file in waiting.files(data_file(), waiting.REFUSED)]
    with store.writing(db):
        said += copy_tickets(db, rows)
    name_recorders(db)
    for assignment in db.assignments():
        folder = folder_of(assignment)
        if folder:
            count_lines(db, assignment, folder, time.monotonic() + LOOKING_SECS)
    said += copy_sources(db, cfg, tracker, rows, begun)
    recorded = summed(db)
    with store.writing(db):
        save(db, recorded)
    late = [code for code, s in recorded.items() if s["measurement_notes"] is None]
    print(f"COPIED {len(rows)} tickets. {len(recorded) - len(late)} tickets have numbers"
          + (f". No numbers, because their first saved step is not a start: {', '.join(late)}" if late else ""))
    if args.apply:
        back_up(db)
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
        with store.writing(db):
            db.drop_empty_statistics(accepted)
    print(f"{wrote} tickets {'written' if apply else 'would be written'}"
          + ("" if apply else ". NOTHING WAS WRITTEN in the tracker. Run it again with --apply to do this."))
    return said


def forgotten(db, cfg):
    """What looks like a step nobody recorded, one line each, the agent first. Of a folder that is for no ticket on purpose only an open
    question to a person is named: nobody promised a verdict there."""
    limit = now() - timedelta(days=cfg["report_after_days"])
    out, tickets = [], db.tickets_of_all_assignments()
    done = set()
    for a in db.assignments():
        rows = known_steps(db.steps_of(a))
        if not rows or tickets.get(a) == []:
            continue
        clocks, agent = replay(rows), rows[-1]["agent"] or "-"
        if any(s["step"] == "code accepted" for s in rows):
            done |= {*db.tickets_of(a)}
        for c in clocks.values():
            if c.state and not c.implied and c.since < limit:
                out.append(f"{agent}: {label(db, a)}: {KIND[c.subject, c.state]} open since {short(c.since)} UTC")
        for p in pieces(rows).values():
            if p.goes_on() and p.since < limit:     # whoever began it ends it, whatever others recorded there since
                began = next(r["agent"] for r in rows if r["step_id"] == p.step)
                out.append(f"{began or '-'}: {label(db, a)}: {PIECES[p.subject]} open since {short(p.since)} UTC")
        if not db.tickets_of(a) and not begun_before(db, a) and moment(rows[-1]["happened_at"]) >= limit:
            out.append(f"{agent}: {a} has steps and no ticket: if its work is new, add `tickets:` to its workspace.md")
    for q in db.open_questions(stamp(limit)):
        if q["last_seen_in_blockers_at"] or q["asked_agent"] and tickets.get(q["assignment"]) == []:
            continue            # the first: the agent has it on its list, and the copy ends it when the row is gone
        out.append(f"{q['agent'] or '-'}: question {q['question_id']} ({label(db, q['assignment'])}) open since {q['asked_at']} UTC")
    words = tt.steps(tracker_config())
    for w in open_waits(db, words):
        awaited, waiting = (db.tickets_with_code(w[f"{which}_ticket_code"]) for which in ("awaited", "waiting"))
        if awaited and why_over(awaited, words) and not (waiting and why_over(waiting, words)):
            a, b = w["waiting_ticket_code"], w["awaited_ticket_code"]
            out.append(f"{w['agent'] or '-'}: {a} waits for {b}, which was dropped: `record wait-over {b} --ticket {a}`")
    # An errand that its agent did itself and never ended is asked for once, on the day it was forgotten.
    for e in db.errands():
        over = e["began_at"] and moment(e["began_at"]) + timedelta(hours=ERRAND_HOURS)
        if e["subagent_id"]:
            there = [f for f in db.folders_of_helper(e["subagent_id"]) if folder_of(f)]
            if there:
                out.append(f"{e['agent'] or '-'}: the helper of errand {e['errand_id']} worked in {' and '.join(there)}, so that folder is the errand: write `errand: ...` into the workspace.md there, unless "
                           f"it has a ticket, and `record withdraw --errand {e['errand_id']} --reason \"it has a folder\"`")
        elif not e["assignment"] and not e["ended_at"] and timedelta() <= now() - over < timedelta(days=1):
            out.append(f"{e['agent'] or '-'}: errand {e['errand_id']} has no end: `record errand-done {e['errand_id']} --at TIME`")
    # Hours in folders of which nobody has said the ticket. For a new folder the line in workspace.md is all it takes.
    unsaid = collections.defaultdict(collections.Counter)
    for folder, began, ended in db.every("working_times", "assignment", "began_at", "ended_at"):
        if folder and folder not in tickets and began >= stamp(limit):
            unsaid[folder.partition("/")[0]][folder] += (moment(ended) - moment(began)).total_seconds() / 3600
    for agent, folders in unsaid.items():
        if sum(folders.values()) >= 1:
            out.append(f"{agent}: {sum(folders.values()):.0f} hours of work since {short(limit)} UTC are in folders that name no ticket: "
                       + ", ".join(f"{folder} {hours:.1f}" for folder, hours in folders.most_common(NAMED_FOLDERS)) + ". Add `tickets:` to their workspace.md, also `tickets: none`")
    # Somebody has to say in the tracker that a ticket is released, and the page goes by it.
    out_there = {r["version"] for r in db.releases() if r["stores_live_at"]}
    still = collections.defaultdict(list)
    for r in db.tickets():
        if r["code"] and r["status"] in words["merged"] and (r["live_at"] or not r["merged_at"] and r["version"] in out_there):
            still[r["owner"] or "-"].append(r["code"])
    out += [f"{agent}: live, and the status does not say so, {len(them)} in all: {', '.join(sorted(them))}" for agent, them in still.items()]
    # Only a ticket that was recorded from its start: every other one had begun before, or nobody can tell.
    for r in sorted((r for r in db.tickets() if r["code"] is not None and r["merged_at"] is not None), key=lambda r: r["code"]):
        if r["code"].upper() not in done and from_the_start(db, r["code"].upper()):
            out.append(f"{r['owner'] or '-'}: {r['code']} was merged on {r['merged_at'][:10]} with no accepted code recorded")
    return sorted(out)


# ------------------------------------------------------------------ the command line

class Ordered(argparse.Action):
    """--in, --ticket, --engineer and --findings into one list, in the order they were typed (grouped())."""

    def __call__(self, parser, namespace, value, option=None):
        namespace.pairs = [*(getattr(namespace, "pairs", None) or []), (self.dest, value)]


def parser():
    ap = argparse.ArgumentParser(description="How long each step of a ticket took.")
    sub = ap.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("create")
    s.add_argument("--from", dest="source", metavar="BACKUP")
    s.set_defaults(run=create)
    s = sub.add_parser("move")
    s.add_argument("--to", choices=("sqlite", "mysql"), required=True)
    s.add_argument("--connection", metavar="FILE")
    s.set_defaults(run=move)
    s = sub.add_parser("show")
    s.add_argument("ticket")
    s.set_defaults(run=show)
    s = sub.add_parser("fill")
    s.add_argument("--apply", action="store_true")
    s.add_argument("--accept-smaller", nargs="+", default=[], metavar="CODE")
    s.set_defaults(run=fill)
    sub.add_parser("backup").set_defaults(run=backup)
    s = sub.add_parser("page-settings", help="what a page of these statistics needs beside the database, as JSON")
    s.add_argument("--give", action="store_true", help="and put them where the page finds them")
    s.set_defaults(run=page_settings)
    s = sub.add_parser("measure")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(run=measure)
    rec = sub.add_parser("record").add_subparsers(dest="what", required=True)
    for name in [*(c for step in sorted(KNOWN) if parts(step)[1] != "received" for c in typed(step)), "question"]:
        step = CALLED.get(name.replace("-", " "))
        s = rec.add_parser(name)
        s.add_argument("--in", dest="in", action=Ordered, metavar="FOLDER")
        s.add_argument("--ticket", action=Ordered, metavar="CODE")
        s.set_defaults(run=record_question if name == "question" else record_step, pairs=[], received=False)
        if not step or parts(step)[0] in CLOCKS:
            s.add_argument("--engineer", action=Ordered, metavar="ID")
        if step in FINDINGS:
            s.add_argument("--findings", action=Ordered, metavar="N")
        if name == "question":
            who = s.add_mutually_exclusive_group(required=True)
            who.add_argument("--person", metavar="CHAT-ID")
            who.add_argument("--agent", metavar="NAME")
            s.add_argument("--message", metavar="ADDRESS")
        elif parts(step)[0] in CLOCKS:
            s.add_argument("--received", action="store_true")
    s = rec.add_parser("answer")
    s.add_argument("--question", type=int, required=True, metavar="N")
    how = s.add_mutually_exclusive_group()
    how.add_argument("--message", metavar="ADDRESS")
    how.add_argument("--dropped", action="store_true")
    s.set_defaults(run=record_answer)
    s = rec.add_parser("withdraw")
    which = s.add_mutually_exclusive_group(required=True)
    which.add_argument("--step", type=int, metavar="N")
    which.add_argument("--question", type=int, metavar="N")
    which.add_argument("--wait", type=int, metavar="N")
    which.add_argument("--errand", type=int, metavar="N")
    s.add_argument("--reason", required=True)
    s.set_defaults(run=record_withdraw)
    for name, run, what in (("waits-for", record_wait, "the tickets of a folder wait for another ticket, until that one is finished"), ("wait-over", record_wait_over, "they wait no longer, although it is not finished")):
        s = rec.add_parser(name, help=what)
        s.add_argument("awaited", metavar="CODE")
        s.add_argument("--in", dest="in", action=Ordered, metavar="FOLDER")
        s.add_argument("--ticket", action=Ordered, metavar="CODE")
        s.set_defaults(run=run, pairs=[])
    s = rec.add_parser("errand", help="work without a ticket and without a folder, with a line for the page")
    s.add_argument("line", nargs="?", metavar="LINE", help=f"what it is about, {SHORTEST_LINE} to {LONGEST_LINE} characters")
    s.add_argument("--number", type=int, metavar="N", help="of an errand that is recorded: another line, or a helper who goes on with it")
    s.add_argument("--helper", metavar="ID", help="the subagent that does it and works in no folder")
    s.set_defaults(run=record_errand)
    s = rec.add_parser("errand-done", help="the agent itself is done with it")
    s.add_argument("number", type=int, metavar="N")
    s.add_argument("--at", metavar="TIME", help="2027-01-28T16:20Z, when it was over before now")
    s.set_defaults(run=record_errand_done)
    s = rec.add_parser("release", help="the day on which a version was out in the stores")
    s.add_argument("version")
    s.add_argument("--live-at", required=True, metavar="DAY|TIME", help="2027-01-28, or 2027-01-28T16:20Z")
    s.add_argument("--commit", required=True, help="the commit it was built from")
    s.add_argument("--link", help="where people read about it")
    s.set_defaults(run=record_release)
    s = rec.add_parser("folder-tickets", help="which tickets past work was for, from a file; for the page alone")
    s.add_argument("--from", dest="file", required=True, metavar="FILE")
    s.add_argument("--dry-run", action="store_true", help="only look for mistakes")
    s.set_defaults(run=record_folder_tickets)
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
        limit = RECORDER_SECS if getattr(args, "what", None) == "test" else MEASURING_SECS if args.mode == "measure" else 0
        signal.setitimer(signal.ITIMER_REAL, limit)     # its default action ends this process, whatever hangs; 0 is no clock
        settle_install(getattr(args, "folder", None) or os.getcwd())
        args.run(args)
    except store.failures() as e:       # before FleetError, because a server that is not there is one of those too
        print(f"NO VERDICT: the database did not take this ({store.said(e)}). Nothing of this command was saved: run it again now", file=sys.stderr)
        return EnvironmentFault.exit_code
    except FleetError as e:
        print({1: "FINDING", 2: "REFUSED"}.get(e.exit_code, "NO VERDICT") + f": {e}", file=sys.stderr)
        return e.exit_code
    except (LookupError, TypeError, AttributeError, ValueError) as e:
        # Only the kind of error: its text can hold a value of a ticket, and one of them is a person's own words.
        print(f"NO VERDICT: an answer or a stored value has a shape nobody expected ({type(e).__name__})", file=sys.stderr)
        return EnvironmentFault.exit_code
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    return 0


if __name__ == "__main__":
    sys.exit(main())

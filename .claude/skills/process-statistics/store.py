"""Where process_statistics.py keeps what it recorded. The program asks for steps, tickets and test runs by the names below and
gets lists and dicts with the stored field names. No SQL, cursor or row type passes in either direction, so which database
stands behind this is a detail: store_sqlite.py holds what only SQLite has, store_mysql.py what only MySQL has.

WHICH ONE IT IS STANDS BESIDE THE DATA. The caller knows the path of one SQLite file. That file is the database, unless
`<its name>.database.json` lies beside it and names a MySQL server's socket and a user. A value in some config.json would be
one per checkout, and two agents would write into two databases. Only move() writes that file, so nobody points it at an
empty database by hand and loses the hours measured so far.

WHAT EVERY DATABASE HERE KEEPS (store.test.py checks each one, on the database itself):

  * WRITERS QUEUE BEFORE ANY OF THEM READS THE CLOCK, so the order of the numbers is the order of the times, and a writer that
    waited sees what the one before it saved. The clock is the caller's, inside `writing()`: this module reads none.
  * A WRITE IS ALL OR NOTHING, also when its process is killed in the middle. It holds nobody up then.
  * A READER SEES ONE STATE inside `reading()` and holds up no writer.
  * AFTER ITS TURN CAME A WRITER LOOKS WHERE THE DATABASE IS NOW. While it waited, move() or put() may have put another in its
    place, and what it saved in the old one would be lost.
  * A WRITER WAITS BUSY_SECS AT MOST, for each of the two when it met a move. Then one of failures() is raised and nothing of it is saved. So nothing is worked out
    inside a write.
  * ONLY make() MAKES A DATABASE. open_store() of a missing one raises NoDatabase, or Trouble where something still says
    that there was one. A database made on the way would hide that the old one is gone, and with it every hour measured so far.
  * A FIELD OF A LATER VERSION IS ADDED IN PLACE. No row changes, and the version before goes on writing.
  * A TEXT COMES BACK EXACTLY: capitals, accents, spaces at its end, any length. None is not "". Texts that differ in anything
    are different, and they are sorted as Python sorts them. What does not fit is refused, never cut.
  * AN ERROR'S TEXT, by said(), CARRIES NO STORED VALUE: `request_wording` holds a person's own words.
  * A BACKUP IS ONE SQLITE FILE, whatever it was made from, and put() takes it into either.
  * A COPY HAS EVERY ROW WITH ITS NUMBER, is read back and compared, and is refused when it would lose a field.

Because writers queue, "insert or change" is a look and a write inside `writing()`, the same in every database.
"""
import contextlib
import json
import os
import re
from pathlib import Path

import store_mysql
import store_sqlite

BUSY_SECS = 5
WHOLE_SECS = 600        # for the answer to a statement about a whole table, which can have a million rows

# What the branch changed from a step to the next one of its clock, and from the first step to this one.
LINES = ("lines_added", "lines_removed", "test_lines_added", "test_lines_removed")
BRANCH_LINES = tuple(f"branch_{f}" for f in LINES)
TOKENS = ("new_input_tokens", "cache_written_tokens", "cache_read_tokens", "output_tokens")

# Every stored field. A field that is new in a later version is added in place.
TABLES = {
    "tickets": ["notion_page_id TEXT PRIMARY KEY", "code TEXT", "name TEXT", "status TEXT", "version TEXT", "owner TEXT",
                "blocked TEXT", "rank REAL", "readiness TEXT", "complexity TEXT", "effort TEXT", "impact TEXT",
                "requested_by TEXT", "approved_by TEXT", "acceptance_tester TEXT", "request_wording TEXT",
                "request_link TEXT", "product_roadmap TEXT", "merged_at TEXT", "merged_to TEXT", "copied_at TEXT",
                "asked_at TEXT", "found_by TEXT", "live_at TEXT", "summary TEXT"],
    "assignment_tickets": ["assignment TEXT", "ticket_code TEXT"],
    "folder_tickets": ["assignment TEXT", "ticket_code TEXT"],      # said later or by `tickets: none`, never for the tracker's numbers; an empty code: for no ticket
    "ticket_statistics": ["ticket_code TEXT PRIMARY KEY", "plan_writing_hours REAL", "plan_review_hours REAL",
                          "plan_review_rounds INTEGER", "implementation_hours REAL", "code_review_hours REAL",
                          "code_review_rounds INTEGER", "test_queue_hours REAL", "test_running_hours REAL",
                          "tests_by_phase TEXT", "steps_in_order TEXT", "lines_of_code_changed INTEGER",
                          "tokens_used INTEGER", "waiting_for_people_hours REAL",
                          "waiting_for_people_working_hours REAL", "measurement_notes TEXT"],
    "steps": ["step_id INTEGER PRIMARY KEY", "assignment TEXT", "step TEXT", "happened_at TEXT", "agent TEXT",
              "withdrawn_reason TEXT", "recorded_by_subagent_id TEXT", "git_commit TEXT", "git_base_commit TEXT",
              *(f"{f} INTEGER" for f in (*LINES, *BRANCH_LINES)), "findings INTEGER"],
    "step_tokens": ["step_id INTEGER", "subagent_id TEXT", "role TEXT", *(f"{f} INTEGER" for f in TOKENS), "counted_at TEXT", "model TEXT"],
    "test_runs": ["test_run_id TEXT PRIMARY KEY", "assignment TEXT", "phase TEXT", "joined_queue_at TEXT",
                  "started_at TEXT", "ended_at TEXT", "agent TEXT", "exit_code INTEGER", "command_fingerprint TEXT", "found_gone_at TEXT"],
    "questions": ["question_id INTEGER PRIMARY KEY", "assignment TEXT", "person_chat_id TEXT", "question_address TEXT",
                  "answer_address TEXT", "asked_at TEXT", "wait_ended_at TEXT", "working_time_during_wait TEXT",
                  "agent TEXT", "withdrawn_reason TEXT", "asked_agent TEXT", "last_seen_in_blockers_at TEXT"],
    "ticket_waits": ["wait_id INTEGER PRIMARY KEY", "waiting_ticket_code TEXT", "awaited_ticket_code TEXT", "began_at TEXT", "ended_at TEXT",
                     "agent TEXT", "withdrawn_reason TEXT"],        # one ticket waits for another one: no question, because nobody is asked
    "ticket_statuses": ["notion_page_id TEXT", "status TEXT", "first_seen_at TEXT"],    # each time the hourly copy found another one than before
    # Work without a ticket that has a line for the page. It is one of three: its folder, its helper, or the agent itself, and only the last has an end here.
    "errands": ["errand_id INTEGER PRIMARY KEY", "agent TEXT", "line TEXT", "assignment TEXT", "subagent_id TEXT", "began_at TEXT", "ended_at TEXT",
                "withdrawn_reason TEXT"],
    "engagements": ["assignment TEXT", "agent TEXT", "subagent_id TEXT", "model TEXT", "reasoning_effort TEXT"],
    "machine_measurements": ["machine TEXT", "measured_at TEXT", "not_measured_because TEXT", "seconds_since_start INTEGER",
                             "processor_core_count INTEGER", "processor_busy_seconds_counter REAL", "processor_total_seconds_counter REAL",
                             "memory_total_bytes INTEGER", "memory_used_bytes INTEGER", "storage_total_bytes INTEGER", "storage_used_bytes INTEGER"],
    "releases": ["name TEXT", "version TEXT", "git_commit TEXT", "server_live_at TEXT", "stores_live_at TEXT", "link TEXT"],
    "landed_lines": ["git_commit TEXT", "committed_at TEXT", "agent TEXT", "assignment TEXT", "ticket_codes TEXT", "kind TEXT",
                     "lines_added INTEGER", "lines_removed INTEGER"],
    "account_switches": ["agent TEXT", "switched_at TEXT"],
    "standstills": ["agent TEXT", "account_used_up_at TEXT", "went_on_at TEXT"],
    "working_times": ["assignment TEXT", "subagent_id TEXT", "agent_kind TEXT", "began_at TEXT", "ended_at TEXT", "agent TEXT"],     # the agent: in whose home the log lies
    "copies": ["copied_table TEXT", "complete_until TEXT"],
}
INDEXED = {f"{table}_by_{field}": (table, field) for table, field in (
    ("assignment_tickets", "assignment"), ("assignment_tickets", "ticket_code"), ("steps", "assignment"), ("test_runs", "assignment"),
    ("questions", "assignment"), ("engagements", "assignment"), ("step_tokens", "step_id"), ("step_tokens", "subagent_id"),
    ("machine_measurements", "measured_at"), ("working_times", "assignment"), ("working_times", "subagent_id"),
    ("errands", "assignment"), ("errands", "subagent_id"))}
BEHIND = {"sqlite": store_sqlite, "mysql": store_mysql}


class NoDatabase(Exception):
    """There is none, and it is not made on the way."""


class Trouble(Exception):
    """What this module itself cannot do, in words."""


def failures():
    """The errors a database raises, for an `except`."""
    return store_sqlite.ERROR, store_mysql.Error, store_mysql.Unreachable, Trouble


def said(error):
    """What went wrong, in words that carry no stored value."""
    return f"{type(error).__name__}: {error}" if isinstance(error, store_sqlite.ERROR) else str(error)


def is_away(error):
    """Whether the database is not to be had now, so the same is worth trying later. If not, it was this statement."""
    return not (isinstance(error, store_sqlite.REFUSED) or getattr(error, "refused", False))


def is_damaged(error):
    """Whether it says that the file itself is broken, so that trying again changes nothing."""
    return getattr(error, "sqlite_errorcode", 0) & 0xFF in store_sqlite.DAMAGED


# ------------------------------------------------------------------ which database

def choice_of(file):
    return Path(file).with_suffix(".database.json")


def chosen(file):
    """The database that belongs to the SQLite file of this path, as open_store() takes it."""
    return connection(choice_of(file), file) if os.path.lexists(choice_of(file)) else {"kind": "sqlite", "file": str(file)}


def is_set_up(file):
    """Whether there ever was one, without asking it."""
    return os.path.lexists(file) or os.path.lexists(choice_of(file))


def connection(path, file):
    """The MySQL database for the data of `file`, on the server that the three fields in the file at `path` name. Its own name
    comes from `file`, so two installs can share a server. Anything else in there is refused: it may be meant for later versions."""
    try:
        fields = json.loads(Path(path).read_text(encoding="utf-8"))
        right = {*fields} == {"kind", "socket", "user"} and fields["kind"] == "mysql" and os.path.isabs(fields["socket"]) and re.fullmatch(r"\w+", fields["user"])
    except (OSError, ValueError, TypeError, RecursionError) as e:
        raise Trouble(f"{path} cannot be read ({type(e).__name__}), and it says which database is in use") from None
    if not right:
        raise Trouble(f'{path} names no database this version knows: it holds {{"kind": "mysql", "socket": "/...", "user": "..."}} and nothing else')
    return {**fields, "database": "process_statistics_" + re.sub(r"\W+", "_", Path(file).stem, flags=re.A), "file": str(file)}


def choose(where):
    """From now on `where` is the one in use."""
    if where["kind"] == "sqlite":
        choice_of(where["file"]).unlink(missing_ok=True)
    else:
        write_whole(choice_of(where["file"]), json.dumps({f: where[f] for f in ("kind", "socket", "user")}))


def write_whole(path, text, mode=0o600):
    """A file that is there whole or not at all, also after a power cut."""
    tmp = Path(path).with_name(f".{Path(path).name}.{os.getpid()}.tmp")
    tmp.unlink(missing_ok=True)
    try:
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)     # there only when it failed


def in_words(where):
    return where["file"] if where["kind"] == "sqlite" else f"{where['database']} in MySQL at {where['socket']}"


# ------------------------------------------------------------------ opening, making and moving one

def connect(path, mode="rw"):
    """A SQLite file as it is: nothing is made, added or looked at."""
    return Store(store_sqlite.Database(path, BUSY_SECS, mode))


def is_there(where):
    found = BEHIND[where["kind"]].connect(where, BUSY_SECS)
    if found is not None:
        found.close()
    return found is not None


def found_at(where, answer_secs):
    found = BEHIND[where["kind"]].connect(where, BUSY_SECS, answer_secs)
    if found is None:
        if is_set_up(where["file"]):
            raise Trouble(f"there is no database {in_words(where)} any more: put its last backup back with `create --from`")
        raise NoDatabase()
    return found


def open_store(where, answer_secs=None):
    """The database at `where`, from chosen(), with every field of this version. Work on whole tables gives WHOLE_SECS, and a
    recorder nothing: then a server that hangs is given up soon."""
    db = complete(Store(found_at(where, answer_secs)))
    db.where, db.answer_secs = where, answer_secs
    return db


def open_to_read(where, answer_secs=None):
    """The same database for somebody who only looks, and may be let in for nothing else: no field is added, and a write is refused.
    An older database is refused too, because a missing field would read as if nobody had recorded it."""
    found = found_at(where, answer_secs)
    try:
        found.only_read()
        if missing := found.lacks(TABLES, {}):
            raise Trouble(f"{in_words(where)} has no {', '.join(missing)} yet. The next command that saves something adds it")
    except BaseException:
        found.close()
        raise
    return Store(found)


def make(where):
    """A new, empty database."""
    db = complete(Store(BEHIND[where["kind"]].make(where, BUSY_SECS, WHOLE_SECS)))
    db.where = where
    return db


def complete(db):
    if db.database.lacks(TABLES, INDEXED):
        with writing(db):
            db.database.complete(TABLES, INDEXED)
    return db


def aside_of(where, name):
    """The file for what was at `where`. The kind is in its name: in one move both can put something aside."""
    return str(Path(where["file"]).with_name(f"{Path(where['file']).stem}.{name}{'.mysql' if where['kind'] == 'mysql' else ''}.sqlite3"))


def put(where, source, name):
    """Everything in `source` becomes the database at `where`, or an empty one when that is None. What was there is kept in files
    with `name` in their names. Returns the database and those files. If the copy fails, what was there is in use as before."""
    aside, files = aside_of(where, name), []
    if where["kind"] == "sqlite":
        with store_sqlite.whole_file(where["file"], "WAL", lambda: files.extend(store_sqlite.set_aside(where, aside))) as new:
            if source is not None:
                source.write_into(new)
            complete(Store(new))
        db = Store(store_sqlite.connect(where, BUSY_SECS))
        db.where = where
        return db, files
    db = make(where)
    if source is not None:
        db.where = None         # so that a write goes there although it may not be the one in use yet
        with writing(db):       # one turn for both, so no step falls between the file and the new rows
            if any(db.count_rows(table) for table in TABLES):
                files = [aside]
            with store_sqlite.whole_file(aside) if files else contextlib.nullcontext() as old:
                if files:
                    db.write_into(old)
                copy(source, db)        # inside, so that a copy that fails leaves no file
        db.where = where
    return db, files


def move(db, where, name):
    """Everything in `db` into the other database at `where`, which is in use from then on. Writers wait and go on there. Of the
    old one a SQLite file gets another name, so that a program that knows of no choice says it is missing and does not
    write into it; MySQL's rows stay where they are, and nobody reads them."""
    old = db.where
    if where["kind"] == "mysql":
        make(where).close()         # its tables first, because they take a server some seconds, and nobody has to wait for them
    with writing(db):
        new, files = put(where, db, name)
        choose(where)
        if old["kind"] == "sqlite":
            files += store_sqlite.set_aside(old, aside_of(old, name))
    return new, files


def copy(source, target):
    """The rows of `source` instead of those in `target`, inside a turn of `target`."""
    fields = {table: source.database.fields(table) for table in source.database.tables()}
    unknown = [table for table in fields if table not in TABLES] + [f"{table}.{f}" for table in fields if table in TABLES for f in fields[table] - {*names(table)}]
    if unknown:
        raise Trouble(f"nothing was copied, because this version does not know {', '.join(sorted(unknown))} and would lose it. A newer version of this program made it: use that one")
    for table in TABLES:
        there = fields.get(table)
        rows = source.all_rows(table, [f for f in names(table) if f in there]) if there else []
        target.replace_rows(table, rows)
        if in_order(target.all_rows(table)) != in_order({**dict.fromkeys(names(table)), **r} for r in rows):
            raise Trouble(f"nothing was copied: {table} did not come back as it was given")


def in_order(rows):
    return sorted(json.dumps(r, sort_keys=True) for r in rows)


class writing:
    """`with writing(db):` is one write, this writer's turn."""

    def __init__(self, db):
        self.db = db

    def __enter__(self):
        while True:
            self.db.database.begin_write()
            self.db.busy = True
            try:
                if self.db.is_in_use():
                    return
            except failures():
                self.give_up()
                raise
            self.give_up()
            self.db.open_again()

    def __exit__(self, kind, *_):
        if kind is not None:
            self.give_up()
            return
        try:
            self.db.database.commit()
            self.db.busy = False
        except failures():
            self.give_up()
            raise

    def give_up(self):
        self.db.busy = False
        with contextlib.suppress(*failures()):      # the error that is on its way says more
            self.db.database.rollback()


class reading(writing):
    """`with reading(db):` every look inside sees the same state."""

    def __enter__(self):
        self.db.database.begin_read()
        self.db.busy = True


def names(table):
    return [f.split()[0] for f in TABLES[table]]


def known(table, fields):
    unknown = {*fields} - {*names(table)}
    if unknown:
        raise KeyError(f"{table} has no field {', '.join(sorted(unknown))}")


def quoted(fields, after=""):
    return ", ".join(f'"{f}"{after}' for f in fields)


def places(some):
    return ", ".join("?" * len(some))


class Store:
    """An open database. What changes something is called inside `writing()`."""

    def __init__(self, database):
        self.database, self.where, self.busy = database, None, False       # where: None for a file that nobody else writes; busy: inside writing() or reading()
        self.answer_secs = None

    def _execute(self, statement, values=()):
        return self.database.execute(statement, values)

    def close(self):
        self.database.close()

    def is_in_use(self):
        """Whether this is still the database that belongs to its file's path."""
        return self.where is None or chosen(self.where["file"]) == self.where and self.database.is_current()

    def open_again(self):
        """Go on with the one that is in use now."""
        try:
            now = open_store(chosen(self.where["file"]), self.answer_secs)
        except NoDatabase:
            raise Trouble("the database was taken away while this waited for its turn") from None
        self.close()
        self.database, self.where = now.database, now.where

    THEIRS = "subagent_id = ? AND step_id IN (SELECT step_id FROM steps WHERE assignment = ?)"

    # ---------------------------------------------------------- the forms that nearly everything below is made of

    def _read(self, table, rest="", *values, only=None):
        """Rows as dicts. The table's name stands before each field: SQLite takes a quoted name it does not know for a text."""
        fields = ", ".join(f'{table}."{f}"' for f in only or names(table))
        return [dict(r) for r in self._execute(f"SELECT {fields} FROM {table} {rest}", values)]

    def _change(self, table, key, value, fields):
        known(table, fields)
        self._execute(f"UPDATE {table} SET {quoted(fields, ' = ?')} WHERE {key} = ?", [*fields.values(), value])

    def _add(self, table, fields):
        """One row with the next number, which is returned."""
        known(table, fields)
        return self._execute(f"INSERT INTO {table} ({quoted(fields)}) VALUES ({places(fields)})", [*fields.values()]).lastrowid

    def insert_rows(self, table, rows):
        """Add these rows. A field that a row does not name is None."""
        fields, rows = names(table), list(rows)
        known(table, {f for r in rows for f in r})
        if rows:
            self.database.executemany(f"INSERT INTO {table} ({quoted(fields)}) VALUES ({places(fields)})", [[r.get(f) for f in fields] for r in rows])

    def all_rows(self, table, only=None):
        return self._read(table, only=only)

    def replace_rows(self, table, rows):
        self._execute(f"DELETE FROM {table}")
        self.insert_rows(table, rows)

    def count_rows(self, table):
        return self._names(f"SELECT count(*) FROM {table}")[0]

    def _names(self, statement, *values):
        """The first field of every row."""
        return [next(iter(dict(r).values())) for r in self._execute(statement, values)]

    # ---------------------------------------------------------- work and its tickets

    def assignments(self):
        """Every assignment with a step that counts."""
        return self._names("SELECT DISTINCT assignment FROM steps WHERE withdrawn_reason IS NULL ORDER BY 1")

    def assignments_in_folders_named(self, folder):
        """Every assignment in a folder of this name, whichever agent's, that has a step or a question that counts or a
        ticket, in this order. Test runs alone are no use of a name."""
        found = {}
        for table in ("steps WHERE withdrawn_reason IS NULL", "questions WHERE withdrawn_reason IS NULL", "assignment_tickets"):
            found.update(dict.fromkeys(self._names(f"SELECT DISTINCT assignment FROM {table} ORDER BY 1")))
        return [a for a in found if a.split("/")[-1] == folder]

    def folders(self):
        """Every name under which anything was recorded: steps, test runs, questions, tickets or hours of work."""
        return {a for t in ("steps", "test_runs", "questions", "assignment_tickets", "folder_tickets", "working_times")
                for a in self._names(f"SELECT DISTINCT assignment FROM {t} WHERE assignment IS NOT NULL")}

    def assignments_with_a_ticket(self):
        return {*self._names("SELECT DISTINCT assignment FROM assignment_tickets")}

    def assignments_of_ticket(self, code):
        return self._names("SELECT DISTINCT assignment FROM assignment_tickets WHERE ticket_code = ? ORDER BY 1", code)

    def tickets_of(self, assignment):
        return self._names("SELECT DISTINCT ticket_code FROM assignment_tickets WHERE assignment = ? ORDER BY 1", assignment)

    def set_tickets(self, assignment, codes):
        self._execute("DELETE FROM assignment_tickets WHERE assignment = ?", (assignment,))
        self.insert_rows("assignment_tickets", [{"assignment": assignment, "ticket_code": c} for c in codes])

    def count_records(self, assignment):
        """How many steps, test runs and questions it has, the withdrawn ones too."""
        return sum(self._names(f"SELECT count(*) FROM {t} WHERE assignment = ?", assignment)[0] for t in ("steps", "test_runs", "questions"))

    def ticket_codes(self):
        """Every ticket that has work or numbers."""
        return sorted({*self._names("SELECT ticket_code FROM assignment_tickets"), *self._names("SELECT ticket_code FROM ticket_statistics")})

    # ---------------------------------------------------------- steps

    def steps_of(self, assignment):
        """The ones that count, in their order."""
        return self._read("steps", "WHERE assignment = ? AND withdrawn_reason IS NULL ORDER BY step_id", assignment)

    def step(self, number):
        """That step, also a withdrawn one, or None."""
        return next(iter(self._read("steps", "WHERE step_id = ?", number)), None)

    def has_step(self, **fields):
        """Whether a step with exactly these values is there, also a withdrawn one."""
        return any({f: r[f] for f in fields} == fields for r in self._read("steps", "WHERE assignment = ?", fields["assignment"]))

    def add_step(self, **fields):
        """Its number: larger than every one before it."""
        return self._add("steps", fields)

    def change_step(self, number, **fields):
        self._change("steps", "step_id", number, fields)

    def steps_without_recorder(self, since):
        """The steps after `since` of which only the agent is known, not which of its subagents saved them."""
        return self._read("steps", "WHERE recorded_by_subagent_id IS NULL AND agent IS NOT NULL AND happened_at > ? ORDER BY step_id", since)

    # ---------------------------------------------------------- the engineers

    def engagements_of(self, assignment):
        return self._read("engagements", "WHERE assignment = ?", assignment)

    def set_engagements(self, assignment, subagent, found):
        """What this engineer ran on there: [(agent, model, effort)]."""
        self._execute("DELETE FROM engagements WHERE assignment = ? AND subagent_id = ?", (assignment, subagent))
        self.insert_rows("engagements", [{"assignment": assignment, "agent": agent, "subagent_id": subagent, "model": model,
                                          "reasoning_effort": effort} for agent, model, effort in found])

    def drop_engagements(self, assignment):
        self._execute("DELETE FROM engagements WHERE assignment = ?", (assignment,))

    # ---------------------------------------------------------- questions to people and to other agents

    def questions_of(self, assignment):
        """The ones that count, in their order."""
        return self._read("questions", "WHERE assignment = ? AND withdrawn_reason IS NULL ORDER BY question_id", assignment)

    def question(self, number):
        """That question, also a withdrawn one, or None."""
        return next(iter(self._read("questions", "WHERE question_id = ?", number)), None)

    def add_question(self, **fields):
        return self._add("questions", fields)

    def change_question(self, number, **fields):
        self._change("questions", "question_id", number, fields)

    def questions_without_working_hours(self, since):
        """The ones to a person that are open, and those that ended since then and whose working hours are not known."""
        return self._read("questions", "WHERE person_chat_id IS NOT NULL AND withdrawn_reason IS NULL AND (wait_ended_at IS NULL "
                          "OR working_time_during_wait IS NULL AND wait_ended_at >= ?) ORDER BY question_id", since)

    def open_questions(self, before):
        """Asked before then and not answered."""
        return self._read("questions", "WHERE wait_ended_at IS NULL AND withdrawn_reason IS NULL AND asked_at < ? ORDER BY question_id", before)

    # ---------------------------------------------------------- tickets that wait for another one, and their status in the tracker

    def waits(self):
        """The ones that count, in their order."""
        return self._read("ticket_waits", "WHERE withdrawn_reason IS NULL ORDER BY wait_id")

    def wait(self, number):
        """That one, also a withdrawn one, or None."""
        return next(iter(self._read("ticket_waits", "WHERE wait_id = ?", number)), None)

    def add_wait(self, **fields):
        return self._add("ticket_waits", fields)

    def change_wait(self, number, **fields):
        self._change("ticket_waits", "wait_id", number, fields)

    def statuses(self):
        """{page: [(since when, status), ...]}, in their order."""
        found = {}
        for r in self._read("ticket_statuses", "ORDER BY first_seen_at"):
            found.setdefault(r["notion_page_id"], []).append((r["first_seen_at"], r["status"]))
        return found

    def save_statuses(self, now, at):
        """{page: its status}, as the copy of this time found them. A page gets a row only when it had another one before."""
        before = {page: found[-1][1] for page, found in self.statuses().items()}
        self.insert_rows("ticket_statuses", [{"notion_page_id": page, "status": status, "first_seen_at": at} for page, status in now.items() if page not in before or before[page] != status])

    # ---------------------------------------------------------- errands

    def errands(self):
        """The ones that count, in their order."""
        return self._read("errands", "WHERE withdrawn_reason IS NULL ORDER BY errand_id")

    def errand(self, number):
        """That one, also a withdrawn one, or None."""
        return next(iter(self._read("errands", "WHERE errand_id = ?", number)), None)

    def errand_of(self, field, name):
        """The newest that counts for this folder (`assignment`), helper (`subagent_id`) or `line`, or None. The page asks one by one, because a year has a hundred
        thousand of them and it needs each only once."""
        known("errands", [field])
        return next(iter(self._read("errands", f"WHERE {field} = ? AND withdrawn_reason IS NULL ORDER BY errand_id DESC LIMIT 1", name)), None)

    def own_errands(self):
        """The numbers of those that count and that an agent did itself."""
        return self._names("SELECT errand_id FROM errands WHERE withdrawn_reason IS NULL AND assignment IS NULL AND subagent_id IS NULL ORDER BY 1")

    def add_errand(self, **fields):
        return self._add("errands", fields)

    def change_errand(self, number, **fields):
        self._change("errands", "errand_id", number, fields)

    # ---------------------------------------------------------- test runs

    def test_runs_of(self, assignment):
        return self._read("test_runs", "WHERE assignment = ? ORDER BY test_run_id", assignment)

    def note_test_run(self, test_run_id, **fields):
        """What one call says of a run. The calls arrive in any order and any of them can be lost, so the first value of a field
        stays. Of the starts the last one counts: a run waits in a lane first, and may wait again for the next lock."""
        have = next(iter(self._read("test_runs", "WHERE test_run_id = ?", test_run_id)), None)
        if have is None:
            self.insert_rows("test_runs", [{"test_run_id": test_run_id, **fields}])
            return
        new = {f: v for f, v in fields.items() if v is not None and (have[f] is None or f == "started_at" and v > have[f])}
        if new:
            self._change("test_runs", "test_run_id", test_run_id, new)

    # ---------------------------------------------------------- tokens

    def tokens_of(self, assignment):
        """A row for each of its steps, subagents and models. The numbers are None where the log was gone."""
        return self._read("step_tokens", "JOIN steps USING (step_id) WHERE assignment = ? AND withdrawn_reason IS NULL ORDER BY step_id", assignment)

    def set_tokens(self, assignment, subagent, role, per_step, at):
        """What this subagent used there, {(step, model): its four numbers}, instead of what was known before."""
        self._execute(f"DELETE FROM step_tokens WHERE {self.THEIRS}", (subagent, assignment))
        self._add_tokens(per_step, subagent, role, at)

    def keep_tokens_of_a_lost_log(self, assignment, subagent, role, step, at):
        """What was read of it before stays. If nothing was, a row without numbers says that something is missing."""
        if self._names(f"SELECT count(*) FROM step_tokens WHERE {self.THEIRS}", subagent, assignment)[0]:
            self._execute(f"UPDATE step_tokens SET counted_at = ? WHERE {self.THEIRS}", (at, subagent, assignment))
        else:
            self._add_tokens({(step, None): [None] * len(TOKENS)}, subagent, role, at)

    def _add_tokens(self, per_step, subagent, role, at):
        self.insert_rows("step_tokens", [{"step_id": step, "subagent_id": subagent, "role": role, **dict(zip(TOKENS, numbers)), "counted_at": at, "model": model}
                                         for (step, model), numbers in per_step.items()])

    def move_tokens(self, step, to):
        self._change("step_tokens", "step_id", step, {"step_id": to})

    def forget_when_tokens_were_counted(self, assignment):
        """So that they are counted anew."""
        self._execute("UPDATE step_tokens SET counted_at = '' WHERE step_id IN (SELECT step_id FROM steps WHERE assignment = ?)", (assignment,))

    def tokens_counted_at(self):
        """{assignment: when the oldest of its rows was counted}"""
        rows = [tuple(dict(r).values()) for r in self._execute(
            "SELECT assignment, MIN(counted_at) AS counted FROM step_tokens JOIN steps USING (step_id) GROUP BY assignment")]
        return dict(rows)

    def counted_without_a_model(self):
        """{(assignment, subagent)} of the numbers from before the model was kept."""
        return {(r["assignment"], r["subagent_id"]) for r in map(dict, self._execute(
            "SELECT DISTINCT assignment, subagent_id FROM step_tokens JOIN steps USING (step_id) WHERE output_tokens IS NOT NULL AND model IS NULL"))}

    def assignments_of_subagent(self, subagent):
        """Where it used tokens."""
        return self._names("SELECT DISTINCT assignment FROM step_tokens JOIN steps USING (step_id) WHERE subagent_id = ? ORDER BY 1", subagent)

    # ---------------------------------------------------------- the copy of the tracker

    def tickets(self):
        return self.all_rows("tickets")

    def tickets_with_code(self, code):
        """`code` in capitals."""
        return self._read("tickets", "WHERE upper(code) = ?", code)

    def ticket_on_page(self, page):
        return next(iter(self._read("tickets", "WHERE notion_page_id = ?", page)), None)

    def save_tickets(self, pages):
        """{page id: {field: value}}. A page that is known keeps what is not given here, also a field of a later version."""
        have = {*self._names("SELECT notion_page_id FROM tickets")}
        self.insert_rows("tickets", [{"notion_page_id": page, **fields} for page, fields in pages.items() if page not in have])
        for page, fields in pages.items():
            if page in have:
                self._change("tickets", "notion_page_id", page, fields)

    def ticket_has_new_page(self, page, new):
        for table in ("tickets", "ticket_statuses"):
            self._change(table, "notion_page_id", page, {"notion_page_id": new})

    def rename_codes(self, changed):
        """{old code: new code}, all at once: each has a name of its own in between, so two codes that were swapped stay two."""
        plain = (("assignment_tickets", "ticket_code"), ("folder_tickets", "ticket_code"), ("ticket_waits", "waiting_ticket_code"), ("ticket_waits", "awaited_ticket_code"))
        for table, field in (*plain, ("ticket_statistics", "ticket_code")):
            for old in changed:
                self._change(table, field, old, {field: f"={old}"})
        for old, new in changed.items():
            for table, field in plain:
                self._change(table, field, f"={old}", {field: new})
            if self._names("SELECT count(*) FROM ticket_statistics WHERE ticket_code = ?", f"={old}")[0]:
                self._drop_statistics([new])
                self._change("ticket_statistics", "ticket_code", f"={old}", {"ticket_code": new})
        lists = {some for old in changed for some in self._names("SELECT DISTINCT ticket_codes FROM landed_lines WHERE instr(ticket_codes, ?) > 0", old)}
        for some in lists:
            self._change("landed_lines", "ticket_codes", some, {"ticket_codes": f"={some}"})
        for some in lists:
            self._change("landed_lines", "ticket_codes", f"={some}", {"ticket_codes": ", ".join(changed.get(c, c) for c in some.split(", "))})

    # ---------------------------------------------------------- the numbers of the tickets

    def save_statistics(self, rows):
        rows = list(rows)
        self._drop_statistics([r["ticket_code"] for r in rows])
        self.insert_rows("ticket_statistics", rows)

    def _drop_statistics(self, codes):
        if codes:
            self._execute(f"DELETE FROM ticket_statistics WHERE ticket_code IN ({places(codes)})", codes)

    def drop_empty_statistics(self, codes):
        """Those of these tickets for which nothing is recorded any more."""
        for code in codes:
            self._execute("DELETE FROM ticket_statistics WHERE ticket_code = ? AND measurement_notes IS NULL", (code,))

    # ---------------------------------------------------------- the machines

    def add_measurements(self, rows):
        """Those of these rows that are not there yet, and how many they were: a machine has one row for each time."""
        new = {(r["machine"], r["measured_at"]): r for r in rows}
        if new:
            times = [at for _, at in new]
            for r in self._read("machine_measurements", "WHERE measured_at BETWEEN ? AND ?", min(times), max(times), only=("machine", "measured_at")):
                new.pop((r["machine"], r["measured_at"]), None)
        self.insert_rows("machine_measurements", new.values())
        return len(new)

    def measurements(self, start, end):
        """From `start` on and before `end`, the oldest first. machines.py makes a graph of them."""
        return self._read("machine_measurements", "WHERE measured_at >= ? AND measured_at < ? ORDER BY measured_at", start, end)

    # ---------------------------------------------------------- what the hourly copy reads elsewhere

    def set_copied(self, table, until):
        """Everything of this table from before `until` is there now. Called when its source was read in full."""
        self._execute("DELETE FROM copies WHERE copied_table = ?", (table,))
        self.insert_rows("copies", [{"copied_table": table, "complete_until": until}])

    def add_releases(self, rows):
        """Those whose commit has no row yet. One that is there gets what it does not say yet, and nothing it says changes."""
        have = {r["git_commit"]: r for r in self.all_rows("releases")}
        for row in rows:
            there = have.get(row["git_commit"])
            if there is None:
                self.insert_rows("releases", [row])
                have[row["git_commit"]] = {**dict.fromkeys(names("releases")), **row}
            elif new := {f: v for f, v in row.items() if v is not None and there[f] is None}:
                self._change("releases", "git_commit", row["git_commit"], new)

    def folder_tickets(self):
        """{folder: [its tickets]} as it was said later, [] for one that is for no ticket."""
        return self._tickets_in("folder_tickets")

    def set_folder_tickets(self, said):
        """{folder: [its tickets]}, in place of what was said of these folders before."""
        for folder, codes in said.items():
            self._execute("DELETE FROM folder_tickets WHERE assignment = ?", (folder,))
            self.insert_rows("folder_tickets", [{"assignment": folder, "ticket_code": c} for c in codes or [""]])

    def save_store_release(self, commit, fields, name):
        """What somebody says of the release from this commit goes before what stands there; a new one gets the name."""
        if any(r["git_commit"] == commit for r in self.all_rows("releases")):
            self._change("releases", "git_commit", commit, fields)
        else:
            self.insert_rows("releases", [{"git_commit": commit, "name": name, **fields}])

    def forget_live(self, version, at):
        """The day on which this version went live was wrong, so the next copy finds the right one for its tickets."""
        self._execute("UPDATE tickets SET live_at = NULL WHERE version = ? AND live_at = ?", (version, at))

    def set_live(self, live):
        """{page id: when its ticket went live, or None}"""
        for page, at in live.items():
            self._change("tickets", "notion_page_id", page, {"live_at": at})

    def landed_commits(self):
        return {*self._names("SELECT DISTINCT git_commit FROM landed_lines")}

    def commits_without_work(self, since):
        """{commit: the agent who made it} of those that an agent landed since then and no assignment is known for."""
        return {r["git_commit"]: r["agent"] for r in self._read("landed_lines", "WHERE assignment IS NULL AND agent IS NOT NULL AND committed_at >= ?", since)}

    def steps_with_commits(self, since):
        """The steps since then that saved where their branch was, the oldest first, each pair of commits once."""
        found = {}
        for r in self._read("steps", "WHERE happened_at >= ? AND git_commit <> git_base_commit AND withdrawn_reason IS NULL ORDER BY happened_at, step_id", since):
            found.setdefault((r["assignment"], r["git_commit"], r["git_base_commit"]), r)
        return [*found.values()]

    def add_landed_lines(self, rows):
        self.insert_rows("landed_lines", rows)

    def tie_commits(self, found):
        """{commit: the assignment it was made in}"""
        for commit, assignment in found.items():
            self._change("landed_lines", "git_commit", commit, {"assignment": assignment})

    def add_account_switches(self, rows):
        have = {(r["agent"], r["switched_at"]) for r in self.all_rows("account_switches")}
        self.insert_rows("account_switches", [r for r in rows if (r["agent"], r["switched_at"]) not in have])

    def save_standstills(self, rows):
        """Those that are not there yet, and the end of one that was still going on."""
        for row in rows:
            self._execute("DELETE FROM standstills WHERE agent = ? AND account_used_up_at = ?", (row["agent"], row["account_used_up_at"]))
        self.insert_rows("standstills", rows)

    def replace_working_times(self, subagent, rows):
        """All of its rows, because its log was read as a whole."""
        self._execute("DELETE FROM working_times WHERE subagent_id = ?", (subagent,))
        self.insert_rows("working_times", rows)

    def helpers_without_an_agent(self):
        """Whose hours were saved before their agent was."""
        return self._names("SELECT DISTINCT subagent_id FROM working_times WHERE agent IS NULL")

    def save_whose_helpers(self, agents):
        """{subagent: the agent in whose home its log lies}"""
        for subagent, agent in agents.items():
            self._change("working_times", "subagent_id", subagent, {"agent": agent})

    def folders_of_helper(self, subagent):
        return self._names("SELECT DISTINCT assignment FROM working_times WHERE subagent_id = ? AND assignment IS NOT NULL ORDER BY 1", subagent)

    def runs_without_an_end(self):
        """Those of which nobody saved an end, and nobody has seen that their process is gone."""
        return self._read("test_runs", "WHERE ended_at IS NULL AND found_gone_at IS NULL")

    def note_gone(self, test_run_ids, at):
        """The processes of these runs are gone. A run whose end arrived in between keeps it alone."""
        for n in test_run_ids:
            self._execute("UPDATE test_runs SET found_gone_at = ? WHERE test_run_id = ? AND ended_at IS NULL AND found_gone_at IS NULL", (at, n))

    # ---------------------------------------------------------- what the page asks

    WHOLE = {"steps": "WHERE withdrawn_reason IS NULL ORDER BY step_id", "questions": "WHERE withdrawn_reason IS NULL ORDER BY question_id",
             "test_runs": "ORDER BY test_run_id"}

    def every(self, table, *fields):
        """These fields of all rows of a table, one row after another as plain tuples. The page works everything out from whole tables,
        and the large ones have millions of rows: as dicts, or asked for week by week, each page would take minutes. Nothing else can be
        asked of this store until the last row is read or the generator is closed.
        Of the steps and questions those that count, in their order; test runs in the order in which they joined the queue, because their number begins
        with that time. Any other order would be a sort of the whole table, which fills the server's temporary storage."""
        known(table, fields)
        return self.database.stream(f"SELECT {quoted(fields)} FROM {table} {self.WHOLE.get(table, '')}")

    def questions(self):
        """The ones that count, the oldest first."""
        return self._read("questions", "WHERE withdrawn_reason IS NULL ORDER BY asked_at, question_id")

    def tickets_of_all_assignments(self):
        """{assignment: [its tickets]}, [] for one that is for no ticket. One that is not in it: nobody has said so yet. What a
        step or a test saved comes first, and what was said later about the folder only where that has nothing. For the page
        and for whom the nightly list asks: the numbers in the tracker go by tickets_of() and assignments_of_ticket(), and only by what was recorded."""
        return self.folder_tickets() | self._tickets_in("assignment_tickets")

    def _tickets_in(self, table):
        found = {}
        for r in self._read(table, "ORDER BY assignment, ticket_code"):
            found.setdefault(r["assignment"], []).extend([r["ticket_code"]] if r["ticket_code"] else [])
        return found

    def releases(self):
        return sorted(self.all_rows("releases"), key=lambda r: min(filter(None, (r["server_live_at"], r["stores_live_at"])), default=""))

    def working_times_of(self, assignment):
        return self._read("working_times", "WHERE assignment = ? ORDER BY began_at, subagent_id", assignment)

    def account_switches(self):
        return self._read("account_switches", "ORDER BY switched_at, agent")

    def standstills(self):
        return self._read("standstills", "ORDER BY account_used_up_at, agent")

    def copies(self):
        """Up to when each table that the hourly copy fills is complete."""
        return self._read("copies", "ORDER BY copied_table")

    def first_recorded(self):
        """{what: when the first of it was recorded, or None}. What came before is not known, which is not 0."""
        tokens = "step_tokens JOIN steps ON steps.step_id = step_tokens.step_id WHERE withdrawn_reason IS NULL AND"
        return {what: self._names(f"SELECT MIN({field}) FROM {of}")[0] for what, field, of in (
            ("steps", "happened_at", "steps WHERE withdrawn_reason IS NULL"), ("tokens", "happened_at", f"{tokens} output_tokens IS NOT NULL"),
            ("token_models", "happened_at", f"{tokens} model IS NOT NULL"), ("test_runs", "joined_queue_at", "test_runs"),
            ("test_results", "joined_queue_at", "test_runs WHERE exit_code IS NOT NULL"),
            ("findings", "happened_at", "steps WHERE findings IS NOT NULL AND withdrawn_reason IS NULL"),
            ("questions", "asked_at", "questions WHERE withdrawn_reason IS NULL"), ("working_times", "began_at", "working_times"),
            ("machine_measurements", "measured_at", "machine_measurements"), ("tickets", "asked_at", "tickets"),
            ("landed_lines", "committed_at", "landed_lines"), ("server_releases", "server_live_at", "releases"),
            ("store_releases", "stores_live_at", "releases"), ("account_switches", "switched_at", "account_switches"))}

    # ---------------------------------------------------------- upkeep

    def damage(self):
        """What the database's own check finds, in words, or None."""
        return self.database.damage([*TABLES])

    def is_of_this_skill(self):
        return self.database.tables().issuperset(("steps", "test_runs", "tickets")) and not self.database.runs_by_itself()

    def backup(self, target, mode=0o600):
        """Everything into one SQLite file, which a reader sees as it was or as it is now."""
        with store_sqlite.whole_file(target, mode=mode) as file:
            self.write_into(file)

    def write_into(self, file):
        if isinstance(self.database, store_sqlite.Database):
            self.database.backup(file)      # its own way, which also takes what this version does not know
            return
        with contextlib.nullcontext() if self.busy else reading(self):
            new = Store(file)
            with writing(new):
                file.complete(TABLES, INDEXED)
                copy(self, new)

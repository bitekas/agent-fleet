"""Where process_statistics.py keeps what it recorded. The program asks for steps, tickets and test runs by the names below and
gets lists and dicts with the stored field names. No SQL, cursor or row type passes in either direction, so which database
stands behind this is a detail: store_sqlite.py holds what only SQLite has.

WHAT EVERY DATABASE HERE KEEPS (store.test.py checks each one, on the database itself):

  * WRITERS QUEUE BEFORE ANY OF THEM READS THE CLOCK, so the order of the numbers is the order of the times, and a writer that
    waited sees what the one before it saved. The clock is the caller's, inside `writing()`: this module reads none.
  * A WRITE IS ALL OR NOTHING, also when its process is killed in the middle. It holds nobody up then.
  * A READER SEES ONE STATE inside `reading()` and holds up no writer.
  * A WRITER WAITS BUSY_SECS AT MOST. Then one of failures() is raised and nothing of it is saved. So nothing is worked out
    inside a write: a recorder that waits longer loses its step.
  * ONLY make() MAKES A DATABASE. open_store() of a missing one raises NoDatabase. A database made on the way would hide that
    the old one is gone, and with it every hour measured so far.
  * A FIELD OF A LATER VERSION IS ADDED IN PLACE. No row changes, and the version before goes on writing.
  * A TEXT COMES BACK EXACTLY: capitals, accents, spaces at its end, any length. None is not "". Texts that differ in anything
    are different, and they are sorted as Python sorts them. What does not fit is refused, never cut.
  * AN ERROR'S TEXT, by said(), CARRIES NO STORED VALUE: `request_wording` holds a person's own words.
  * A BACKUP IS ONE SQLITE FILE, and make() takes it.

Because writers queue, "insert or change" is a look and a write inside `writing()`, the same in every database.
"""
import contextlib

import store_sqlite

BUSY_SECS = 5

# What the branch changed from a step to the next one of its clock, and from the first step to this one.
LINES = ("lines_added", "lines_removed", "test_lines_added", "test_lines_removed")
BRANCH_LINES = tuple(f"branch_{f}" for f in LINES)
TOKENS = ("new_input_tokens", "cache_written_tokens", "cache_read_tokens", "output_tokens")

# Every stored field. A field that is new in a later version is added in place.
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


class NoDatabase(Exception):
    """There is none, and it is not made on the way."""


def failures():
    """The errors a database raises, for an `except`."""
    return (store_sqlite.ERROR,)


def said(error):
    """What went wrong, in words that carry no stored value."""
    return f"{type(error).__name__}: {error}"


def connect(path, mode="rw"):
    """A SQLite file as it is: nothing is made, added or looked at."""
    return Store(store_sqlite.Database(path, BUSY_SECS, mode))


def is_there(where):
    return store_sqlite.is_there(where)


def open_store(where):
    """The database at `where`, {"kind": "sqlite", "file": path}, with every field of this version."""
    if not is_there(where):
        raise NoDatabase()
    return complete(Store(store_sqlite.connect(where, BUSY_SECS)))


def make(where, source=None):
    """A new database: empty, or with everything that is in `source`."""
    return complete(Store(store_sqlite.make(where, BUSY_SECS, source)))


def complete(db):
    if db.database.lacks(TABLES, INDEXED):
        with writing(db):
            db.database.complete(TABLES, INDEXED)
    return db


def set_aside(where, name):
    """Take what is there out of use under another name, and give the new paths."""
    return store_sqlite.set_aside(where, name)


class writing:
    """`with writing(db):` is one write, this writer's turn."""

    def __init__(self, db):
        self.db = db

    def __enter__(self):
        self.db.database.begin_write()

    def __exit__(self, kind, *_):
        if kind is None:
            self.db.database.commit()
            return
        with contextlib.suppress(*failures()):      # the error that is on its way says more
            self.db.database.rollback()


class reading(writing):
    """`with reading(db):` every look inside sees the same state."""

    def __enter__(self):
        self.db.database.begin_read()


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
        self.database = database
        self._execute, self.close = database.execute, database.close

    THEIRS = "subagent_id = ? AND step_id IN (SELECT step_id FROM steps WHERE assignment = ?)"

    # ---------------------------------------------------------- the forms that nearly everything below is made of

    def _read(self, table, rest="", *values):
        """Rows as dicts. The table's name stands before each field: SQLite takes a quoted name it does not know for a text."""
        fields = ", ".join(f'{table}."{f}"' for f in names(table))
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

    def all_rows(self, table):
        return self._read(table)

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

    # ---------------------------------------------------------- questions to people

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

    def open_questions(self, before):
        """Asked before then and not answered."""
        return self._read("questions", "WHERE wait_ended_at IS NULL AND withdrawn_reason IS NULL AND asked_at < ? ORDER BY question_id", before)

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
        """A row for each of its steps and subagents. The numbers are None where the log was gone."""
        return self._read("step_tokens", "JOIN steps USING (step_id) WHERE assignment = ? AND withdrawn_reason IS NULL ORDER BY step_id", assignment)

    def set_tokens(self, assignment, subagent, role, per_step, at):
        """What this subagent used there, {step: its four numbers}, instead of what was known before."""
        self._execute(f"DELETE FROM step_tokens WHERE {self.THEIRS}", (subagent, assignment))
        self._add_tokens(per_step, subagent, role, at)

    def keep_tokens_of_a_lost_log(self, assignment, subagent, role, step, at):
        """What was read of it before stays. If nothing was, a row without numbers says that something is missing."""
        if self._names(f"SELECT count(*) FROM step_tokens WHERE {self.THEIRS}", subagent, assignment)[0]:
            self._execute(f"UPDATE step_tokens SET counted_at = ? WHERE {self.THEIRS}", (at, subagent, assignment))
        else:
            self._add_tokens({step: [None] * len(TOKENS)}, subagent, role, at)

    def _add_tokens(self, per_step, subagent, role, at):
        self.insert_rows("step_tokens", [{"step_id": step, "subagent_id": subagent, "role": role, **dict(zip(TOKENS, numbers)), "counted_at": at}
                                         for step, numbers in per_step.items()])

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

    def assignments_of_subagent(self, subagent):
        """Where it used tokens."""
        return self._names("SELECT DISTINCT assignment FROM step_tokens JOIN steps USING (step_id) WHERE subagent_id = ? ORDER BY 1", subagent)

    # ---------------------------------------------------------- the copy of the tracker

    def tickets(self):
        return self.all_rows("tickets")

    def tickets_with_code(self, code):
        """`code` in capitals."""
        return self._read("tickets", "WHERE upper(code) = ?", code)

    def save_tickets(self, pages):
        """{page id: {field: value}}. A page that is known keeps what is not given here, also a field of a later version."""
        have = {*self._names("SELECT notion_page_id FROM tickets")}
        self.insert_rows("tickets", [{"notion_page_id": page, **fields} for page, fields in pages.items() if page not in have])
        for page, fields in pages.items():
            if page in have:
                self._change("tickets", "notion_page_id", page, fields)

    def ticket_has_new_page(self, page, new):
        self._change("tickets", "notion_page_id", page, {"notion_page_id": new})

    def rename_codes(self, changed):
        """{old code: new code}, all at once: each has a name of its own in between, so two codes that were swapped stay two."""
        for table in ("assignment_tickets", "ticket_statistics"):
            for old in changed:
                self._change(table, "ticket_code", old, {"ticket_code": f"={old}"})
        for old, new in changed.items():
            self._change("assignment_tickets", "ticket_code", f"={old}", {"ticket_code": new})
            if self._names("SELECT count(*) FROM ticket_statistics WHERE ticket_code = ?", f"={old}")[0]:
                self._drop_statistics([new])
                self._change("ticket_statistics", "ticket_code", f"={old}", {"ticket_code": new})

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

    # ---------------------------------------------------------- upkeep

    def damage(self):
        """What the database's own check finds, in words, or None."""
        return self.database.damage()

    def is_of_this_skill(self):
        return self.database.holds("steps", "test_runs", "tickets")

    def backup(self, target):
        """Everything into one SQLite file, which a reader sees as it was or as it is now."""
        self.database.backup(target)

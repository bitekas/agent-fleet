#!/usr/bin/env python3
"""Regression guard for process_statistics.py and installation/check.

HERMETIC. Every case builds its own host in a temporary folder: agents' homes, an install, a claims directory and a
real SQLite file. Notion is the fake server of task_tracker.test.py, whose header says where its shapes come from.
All names, codes, ids and times are invented.

EVERY RULE HAS A CASE THAT FAILS WITHOUT IT. Where a case could pass for another reason, its control stands beside it
and must show the wrong result: an ordinary BEGIN that loses steps, a plain copy of a backup beside an old -wal. When
such a control passes, the case above it measures nothing.

THE CLOCK is process_statistics.now(), which the cases set. availability.py runs as its own process through a small
wrapper that sets its clock too, because it refuses a time that is long past, and every date here will be.

record_test.sh and what the queue scripts do with it are in record_test.test.py.

Run: python3 .claude/skills/process-statistics/process_statistics.test.py [-k <name>]
"""
import contextlib
import importlib.util
import io
import itertools
import json
import os
import runpy
import shutil
import sqlite3
import subprocess
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(os.path.realpath(__file__)).parent
sys.path.insert(0, str(HERE))
import process_statistics as ps  # noqa: E402
import task_tracker as tt  # noqa: E402
from fleetlib import _testkit  # noqa: E402

_spec = importlib.util.spec_from_file_location("task_tracker_test", HERE.parent / "task-tracker" / "task_tracker.test.py")
fake = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fake)

CHECK = str(HERE / "installation" / "check")
DB_ID = "aaaaaaaa-0000-4000-8000-000000000001"
PERSON = "slack:UEXAMPLEADA"
CHANNEL = "slack:channel:CEXAMPLE1"
ENGINEER, SECOND = "a0000000000000001", "a0000000000000002"
WORDS = "THE-REQUEST-IN-SOMEBODYS-OWN-WORDS"
AVAILABLE = """import importlib.util, sys
from datetime import datetime
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("availability_at", %r)
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)
m.clock = lambda: datetime.fromisoformat(%r)
sys.exit(m.main())
"""


def at(text, day=11):
    """10:30 or 10:00:05 on Monday 2027-01-11."""
    return datetime.fromisoformat(f"2027-01-{day}T{text}").replace(tzinfo=timezone.utc)


def message(t):
    return f"{CHANNEL}:{int(t.timestamp())}.000100"


class Case(_testkit.IsolatedTest):
    def setUp(self):
        super().setUp()
        self.agents, self.claims = self.tmp / "agents", self.tmp / "claims"
        self.claims.mkdir(mode=0o700)
        os.environ["FLEET_HOST_CONFIG"] = str(_testkit.write_json(self.tmp / "host.json", {
            "schema": 1, "agents_root": str(self.agents), "fleet_checkout": str(_testkit.REPO), "claims_dir": str(self.claims)}))
        os.environ["FLEET_TRANSPORTS_DIR"] = str(_testkit.FIXTURE_TRANSPORTS)
        skills = _testkit.MINIMAL["skills"] + ["notion-workspace", "task-tracker", "availability", "process-statistics"]
        self.install = _testkit.make_install(self.agents / "ada" / "install", {**_testkit.MINIMAL, "skills": skills})
        self.tracker = _testkit.read_json(_testkit.FIXTURE_INSTALL / ".claude/skills/task-tracker/config.json")
        self.tracker["statistics_fields"] = dict(fake.MEASURED)
        self.cfg = {"report_after_days": 3, "copied_fields": {"blocked": "Waiting on", "rank": "Rank", "readiness": "Ready",
                                                              "product_roadmap": "Roadmap"},
                    "test_phases": [{"pattern": "end-to-end", "phase": "end-to-end"}, {"pattern": "probe", "phase": "probes"}]}
        self.save()
        self.be("ada")
        self.time = at("09:00")
        self.addCleanup(setattr, ps, "now", ps.now)
        ps.now = lambda: self.time
        self.do("create")
        self.path = self.claims / "process-statistics" / f"{DB_ID}.sqlite3"

    def save(self):
        for skill, cfg in (("task-tracker", self.tracker), ("process-statistics", self.cfg)):
            _testkit.write_json(self.install / ".claude/skills" / skill / "config.json", cfg)

    def be(self, agent):
        """Run the next commands as this agent."""
        (self.agents / agent / ".claude").mkdir(parents=True, exist_ok=True)
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.agents / agent / ".claude")
        os.environ["FLEET_CONTEXT_ROOT"] = str(self.install)

    def folder(self, name, tickets="7F3", agent="ada"):
        d = self.agents / agent / "workspaces" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / ".git").write_text("gitdir: elsewhere\n")
        (d / "workspace.md").write_text(f"# workspace: {name}\n" + (f"tickets: {tickets}\n" if tickets else ""))
        return str(d)

    def do(self, *argv, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                got = ps.main([str(a) for a in argv])
            except SystemExit as e:
                got = e.code
        text = out.getvalue() + err.getvalue()
        self.assertEqual(got, code, text)
        self.assertNotIn(WORDS, text)
        return text

    def step(self, when, step, folder, *more):
        """`step("10:00", "plan received", folder)` as the command says it."""
        self.time = at(when) if isinstance(when, str) else when
        subject, what = step.split()
        named = f"{subject}-{'ready' if what == 'received' else what}"
        return self.do("record", named, "--in", folder, *(["--received"] if what == "received" else []), *more)

    def steps(self, folder, *lines):
        """Each line `10:00 plan started`. Returns the last answer."""
        for line in lines:
            said = self.step(*line.split(" ", 1), folder)
        return said

    def run_of_test(self, folder, joined, started=None, ended=None, command="end-to-end", n=1):
        """One test run by the calls that record_test.sh makes."""
        run = f"{int(at(joined).timestamp())}-{n}"
        for event, when in (("joined", joined), ("started", started), ("ended", ended)):
            if when:
                self.call(event, run, when, folder, command)
        return run

    def call(self, event, run, when, folder, command="end-to-end"):
        self.do("record", "test", event, "--run", run, "--at", int(at(when).timestamp()), "--in", folder, "--command", command)

    def worktree(self, name="dark-mode"):
        """A folder with a real Git worktree, one commit and a second branch's main checkout behind it."""
        main = self.agents / "ada" / "main"
        if not main.is_dir():
            main.mkdir(parents=True)
            self.git(main, "init", "-q", "-b", "main")
            (main / ".gitignore").write_text("secret.txt\n")
            (main / "kept.py").write_text("one\ntwo\n")
            self.git(main, "add", ".")
            self.git(main, "commit", "-q", "-m", "first")
        d = self.agents / "ada" / "workspaces" / name
        self.git(main, "worktree", "add", "-q", "-b", name, str(d))
        (d / "workspace.md").write_text("tickets: 7F3\n")
        self.git(d, "add", "workspace.md")
        self.git(d, "commit", "-q", "-m", "workspace")
        return d

    def git(self, folder, *argv):
        return subprocess.run(["git", "-c", "user.name=ada", "-c", "user.email=ada@example.com", "-C", str(folder), *argv],
                              check=True, capture_output=True, text=True).stdout.strip()

    def log_of(self, subagent, *parts, when, session="session-1"):
        """A subagent's log, or without one the main session's, with these pieces of messages, each as the harness writes it."""
        p = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects" / "p"
        log = p / session / "subagents" / f"agent-{subagent}.jsonl" if subagent else p / f"{session}.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a") as f:
            for n, part in enumerate(parts):
                f.write(json.dumps({"type": "assistant", "timestamp": f"{when:%Y-%m-%dT%H:%M:%S}.{when.microsecond // 1000:03}Z", "message": {"content": [part]}}) + "\n")
        os.utime(log, (when.timestamp(),) * 2)
        return log

    def db(self):
        db = ps.connect(self.path)
        self.addCleanup(db.close)
        return db

    def rows(self, sql, *args):
        return [tuple(r) for r in self.db().execute(sql, args)]

    def of(self, code="7F3"):
        return ps.statistics(self.db(), code)

    def hours(self, *fields, code="7F3"):
        s = self.of(code)
        return tuple(s[f] for f in fields)


class Clocks(Case):
    PLAN = ("plan_writing_hours", "plan_review_hours", "plan_review_rounds")
    BUILD = ("implementation_hours", "code_review_hours", "code_review_rounds")

    def test_the_worked_example(self):
        d = self.folder("dark-mode")
        self.steps(d, "10:00 plan started", "11:30 plan ready", "12:00 plan declined", "12:02 plan started",
                   "12:30 code started", "12:45 plan ready", "13:00 plan accepted", "17:00 code ready", "17:40 code declined",
                   "17:41 code started", "18:10 code ready",
                   "18:30 code accepted")
        self.assertEqual(self.hours(*self.PLAN, *self.BUILD), (2.25, 0.75, 2, 5.00, 1.00, 2))
        self.assertNotIn("missing", self.of()["measurement_notes"])

    def test_code_begun_during_the_plan_review_counts_from_its_own_start(self):
        self.steps(self.folder("a"), "10:00 code started", "13:00 plan accepted", "14:00 code ready")
        self.assertEqual(self.hours("implementation_hours"), (4.00,))

    def test_an_accepted_plan_starts_the_code_that_nobody_started(self):
        self.steps(self.folder("a"), "13:00 plan accepted", "13:30 plan accepted", "14:00 code ready")
        self.assertEqual(self.hours("implementation_hours"), (1.00,))

    def test_a_later_start_of_the_code_takes_the_place_of_the_implied_one(self):
        self.steps(self.folder("a"), "13:00 plan accepted", "14:00 code started", "17:00 code ready")
        self.assertEqual(self.hours("implementation_hours"), (3.00,))

    def test_a_plan_accepted_during_a_code_review_does_not_cut_it(self):
        self.steps(self.folder("a"), "09:00 code started", "10:00 code ready", "10:20 plan ready", "10:30 plan accepted",
                   "10:45 code accepted")
        s = self.of()
        self.assertEqual((s["implementation_hours"], s["code_review_hours"], s["code_review_rounds"]), (1.00, 0.75, 1))
        self.assertNotIn("code:", s["measurement_notes"])

    def test_going_back_to_the_plan_leaves_the_code_stretch_whole(self):
        self.steps(self.folder("a"), "10:00 code started", "11:00 plan started", "11:30 plan ready", "12:00 plan declined",
                   "12:10 plan ready", "12:20 plan accepted", "15:00 code ready")
        self.assertEqual(self.hours("implementation_hours", "plan_review_rounds"), (5.00, 2))

    def test_a_change_after_the_acceptance_counts_and_the_time_between_does_not(self):
        self.steps(self.folder("a"), "10:00 code started", "11:00 code ready", "11:30 code accepted", "16:00 code started",
                   "17:00 code ready", "17:15 code accepted")
        self.assertEqual(self.hours(*self.BUILD), (2.00, 0.75, 2))

    def test_the_two_halves_of_a_hand_over_are_one_round_from_the_earlier_one(self):
        for n, lines in enumerate((["10:00:05 plan received", "10:00:10 plan ready"], ["10:00:05 plan ready", "10:00:10 plan received"],
                                   ["10:00:05 plan received"], ["10:00:05 plan ready"])):
            with self.subTest(lines):
                said = self.steps(self.folder(f"a{n}", f"7F{n}"), "09:00:05 plan started", *lines)
                if len(lines) == 2:
                    self.assertIn("2027-01-11 10:00:05 UTC, and that time counts", said)
                self.steps(self.folder(f"a{n}", f"7F{n}"), "11:00:05 plan accepted")
                self.assertEqual(self.hours(*self.PLAN, code=f"7F{n}"), (1.00, 1.00, 1))

    def test_a_second_hand_over_of_one_kind_is_a_round_with_a_gap(self):
        for n, second in enumerate(("received", "ready")):
            first = ["10:00 plan ready", "10:01 plan received"]
            said = self.steps(self.folder(f"a{n}", f"7F{n}"), "09:00 plan started", *first, f"15:01 plan {second}")
            self.assertIn("The verdict of round 1 is missing.", said)
            self.steps(self.folder(f"a{n}", f"7F{n}"), "15:30 plan accepted")
            s = self.of(f"7F{n}")
            self.assertEqual((s["plan_review_hours"], s["plan_review_rounds"]), (0.48, 2))
            self.assertIn("plan: the verdict of round 1 is missing.", s["measurement_notes"])

    def test_every_step_is_saved_after_every_other(self):
        every = [f"{c} {s}" for c in ps.CLOCKS for s in ps.STEPS]
        for n, (first, second) in enumerate(itertools.product(every, every)):
            with self.subTest(f"{first}, {second}"):
                d = self.folder(f"p{n}", f"8F{n}")
                self.step("10:00", first, d)
                self.step("11:00", second, d)
                repeat = second.endswith("started") and first == second
                self.assertEqual(self.rows("SELECT step FROM steps WHERE assignment = ? ORDER BY step_id", f"ada/p{n}"),
                                 [(first,)] if repeat else [(first,), (second,)])

    def test_a_repeated_start_changes_nothing_and_says_since_when(self):
        d = self.folder("a")
        self.steps(d, "10:00 code started")
        said = self.steps(d, "12:00 code started")
        self.assertIn("nothing to record, implementation is running since 2027-01-11 10:00 UTC", said)
        self.assertNotIn("folder of your own", said)
        self.be("ben")
        self.assertIn("take a folder of your own", self.steps(d, "13:00 code started"))
        self.steps(d, "14:00 code ready")
        self.assertEqual(self.hours("implementation_hours"), (4.00,))

    def test_the_start_of_the_changes_is_saved_once_and_changes_no_hours(self):
        for n, subject in enumerate(ps.CLOCKS):
            with self.subTest(subject):
                d = self.folder(f"a{n}", f"7F{n}")
                self.steps(d, f"10:00 {subject} started", f"11:00 {subject} ready", f"11:30 {subject} declined")
                self.assertIn(f"{subject} started, round 1, 2027-01-11 11:40 UTC", self.steps(d, f"11:40 {subject} started"))
                self.assertIn("nothing to record", self.steps(d, f"11:50 {subject} started"))
                self.steps(d, f"12:30 {subject} ready", f"12:45 {subject} accepted")
                self.assertEqual(self.rows("SELECT happened_at FROM steps WHERE assignment = ? AND step = ?", f"ada/a{n}", f"{subject} started"),
                                 [("2027-01-11 10:00:00",), ("2027-01-11 11:40:00",)])
                self.assertEqual(self.hours(*(self.PLAN, self.BUILD)[n], code=f"7F{n}"), (2.00, 0.75, 2))

    def test_a_clock_set_back_is_not_counted_and_is_named(self):
        self.steps(self.folder("a"), "10:00 code started", "09:00 code ready", "10:00 code accepted")
        s = self.of()
        self.assertEqual((s["implementation_hours"], s["code_review_hours"]), (None, 1.00))
        self.assertIn("ends before it starts", s["measurement_notes"])

    def test_a_verdict_without_a_hand_over_is_a_round_and_a_gap(self):
        self.steps(self.folder("a"), "10:00 code started", "12:00 code accepted")
        s = self.of()
        self.assertEqual((s["implementation_hours"], s["code_review_hours"], s["code_review_rounds"]), (None, None, 1))
        self.assertIn("the hand-over of round 1 is missing", s["measurement_notes"])

    def test_a_withdrawn_step_no_longer_counts(self):
        d = self.folder("a")
        self.steps(d, "10:00 code started", "11:00 code ready", "12:00 code ready")
        self.assertEqual(self.of()["code_review_rounds"], 2)
        self.do("record", "withdraw", "--step", 3, "--reason", "sent twice")
        self.steps(d, "13:00 code accepted")
        self.assertEqual(self.hours(*self.BUILD), (1.00, 2.00, 1))
        self.assertEqual(self.rows("SELECT withdrawn_reason FROM steps WHERE step_id = 3"), [("sent twice",)])
        self.do("record", "withdraw", "--step", 3, "--reason", "again", code=2)


class Assignments(Case):
    def test_assignments_of_one_ticket_add_up(self):
        """Two engineers side by side for the same 2 hours are 4 hours, in every field. With hours taken once per
        ticket, as before, each of them would be 2.00."""
        for name in ("left", "right"):
            d = self.folder(name)
            self.steps(d, "10:00 plan started", "12:00 plan ready", "14:00 plan accepted")
            self.steps(d, "10:00 code started", "12:00 code ready", "14:00 code accepted")
            self.run_of_test(d, "10:00", "12:00", "14:00", n=int(name == "left"))
            self.do("record", "question", "--in", d, "--person", PERSON, "--message", message(at("10:00")))
        for q in (1, 2):
            self.db().execute("UPDATE questions SET wait_ended_at = '2027-01-11 12:00:00', working_time_during_wait = "
                              "'2027-01-11 10:00 to 12:00' WHERE question_id = ?", (q,))
        s = self.of()
        for f in [f for f in ps.tt.STATISTICS if f.endswith("hours")]:
            self.assertEqual(s[f], 4.00, f)
        self.assertEqual((s["plan_review_rounds"], s["code_review_rounds"]), (2, 2))
        self.assertIn("end-to-end: 4.00 h in queue, 4.00 h running", s["tests_by_phase"])
        self.assertTrue(s["measurement_notes"].startswith("Measured over 2 assignments."))
        # The old rule, so that this case is seen to tell the two apart.
        every = [(at("10:00"), at("12:00"))] * 2
        self.assertEqual((ps.hours({"left": every[:1], "right": every[1:]}), ps.hours({"the ticket": every})), (4.00, 2.00))

    def test_inside_one_assignment_time_side_by_side_counts_once_per_agent(self):
        d = self.folder("a")
        for n in range(8):
            self.run_of_test(d, "10:00", "11:00", "11:30", n=n + 1)
        self.assertEqual(self.hours("test_queue_hours", "test_running_hours"), (1.00, 0.50))
        self.be("ben")      # a second agent tests the same assignment in the same hour
        self.run_of_test(d, "10:00", "11:00", "11:30", n=9)
        self.assertEqual(self.hours("test_queue_hours", "test_running_hours"), (2.00, 1.00))

    def test_one_assignment_for_twelve_tickets_counts_whole_on_each(self):
        many = [f"7B{n}" for n in range(1, 13)]
        self.steps(self.folder("fixes", ", ".join(many)), "10:00 code started", "13:00 code ready")
        self.assertEqual(self.rows("SELECT count(*) FROM steps"), [(2,)])
        self.assertEqual({self.of(c)["implementation_hours"] for c in many}, {3.00})

    def test_one_command_for_several_folders_gives_each_its_engineer(self):
        a, b, c = self.folder("a"), self.folder("b"), self.folder("c", "7B12")
        self.log("ada", ENGINEER, [("example-model-5", "max")])
        self.log("ada", SECOND, [("example-model-4", "low")])
        said = self.do("record", "code-accepted", "--in", a, "--in", b, "--engineer", ENGINEER, "--engineer", SECOND, "--in", c)
        self.assertEqual(self.rows("SELECT assignment FROM steps ORDER BY 1"), [("ada/a",), ("ada/b",), ("ada/c",)])
        self.assertEqual(self.rows("SELECT assignment, subagent_id FROM engagements ORDER BY 1, 2"),
                         [("ada/a", ENGINEER), ("ada/a", SECOND), ("ada/b", ENGINEER), ("ada/b", SECOND)])
        line = next(x for x in said.splitlines() if x.startswith("ada/c (7B12)"))
        self.assertIn("model is unknown", line)
        self.assertNotIn("model is unknown", next(x for x in said.splitlines() if x.startswith("ada/a (7F3)")))
        self.assertIn("Model or effort unknown for ada/c", self.of("7B12")["measurement_notes"])

    def log(self, agent, engineer, pairs, junk=()):
        d = self.agents / agent / ".claude/projects/p/s/subagents"
        d.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps({"type": "assistant", "effort": e, "message": {"model": m, "content": [
            {"type": "text", "text": "private talk"}, {"type": "tool_use", "input": {"model": "not-this-one"}}]}}) for m, e in pairs]
        (d / f"agent-{engineer}.jsonl").write_text("\n".join([*junk, json.dumps({"type": "user", "message": {}}), *lines]) + "\n")

    def test_a_folder_that_joins_others_adds_its_rounds_and_hours(self):
        for name in ("a", "b", "joined"):
            self.steps(self.folder(name), "10:00 code started", "11:00 code ready", "11:30 code accepted")
        self.assertEqual(self.hours("implementation_hours", "code_review_hours", "code_review_rounds"), (3.00, 1.50, 3))

    def test_a_corrected_line_moves_everything_and_says_so(self):
        d = self.folder("a")
        self.steps(d, "10:00 code started", "12:00 code ready")
        self.run_of_test(d, "10:00", "10:30", "11:00")
        self.folder("a", "7B12")
        self.run_of_test(d, "11:00", "11:30", "12:00")      # nobody sees a test's answer, so it moves nothing
        self.assertEqual(self.rows("SELECT * FROM assignment_tickets"), [("ada/a", "7F3")])
        said = self.steps(d, "13:00 code accepted")
        self.assertIn("4 steps, runs and questions moved from 7F3 to 7B12", said)
        self.assertIsNone(self.of("7F3")["measurement_notes"])
        self.assertEqual(self.hours("implementation_hours", "test_queue_hours", code="7B12"), (2.00, 1.00))
        shutil.rmtree(d)
        self.steps(d, "14:00 code started")
        self.assertEqual(self.rows("SELECT * FROM assignment_tickets"), [("ada/a", "7B12")], "the folder is gone, the ticket stays")

    def test_a_line_added_to_a_folder_with_older_records_gives_no_ticket(self):
        d = self.folder("before", tickets=None)
        self.run_of_test(d, "09:00", "09:00", "09:10")
        self.folder("before")
        said = self.steps(d, "10:00 code started")
        self.assertIn("before (no ticket)", said)
        self.assertIn("began before it was recorded, so it counts for no ticket", said)
        self.assertNotIn("add a line", said)
        self.run_of_test(d, "10:10", "10:10", "10:20", n=2)
        self.assertEqual(self.rows("SELECT * FROM assignment_tickets"), [])
        self.assertNotIn("add `tickets:`", "".join(ps.forgotten(self.db(), self.cfg)))
        self.step("11:00", "code started", d, "--new-assignment")
        self.assertEqual(self.rows("SELECT * FROM assignment_tickets"), [("ada/before 2", "7F3")], "new work in the same folder counts")
        # The control: the same line, late, in a folder whose first record is a start.
        d = self.folder("new", tickets=None)
        self.steps(d, "10:00 code started")
        self.run_of_test(d, "10:00", "10:00", "10:20", n=3)
        self.assertIn("new has steps and no ticket: if its work is new, add `tickets:`", "".join(ps.forgotten(self.db(), self.cfg)))
        self.folder("new", "7F4")
        self.steps(d, "11:00 code ready")
        self.assertEqual(self.hours("implementation_hours", "test_running_hours", code="7F4"), (1.00, 0.33))

    def test_a_folder_used_again_starts_a_new_assignment(self):
        d = self.folder("a")
        self.steps(d, "10:00 code started", "12:00 code ready", "12:30 code accepted")
        self.folder("a", "7B12")
        said = self.step("13:00", "code started", d, "--new-assignment")
        self.assertIn("a 2 (7B12)", said)
        self.assertNotIn("moved", said)
        self.steps(d, "14:00 code ready")
        self.run_of_test(d, "14:00", "14:15", "14:30")
        self.assertEqual(self.hours("implementation_hours", "test_queue_hours"), (2.00, None))
        self.assertEqual(self.hours("implementation_hours", "test_queue_hours", code="7B12"), (1.00, 0.25))

    def test_two_agents_with_folders_of_one_name_have_an_assignment_each(self):
        ada, ben = self.folder("tests", "7F1"), self.folder("tests", "7F2", agent="ben")
        self.steps(ada, "10:00 code started")
        self.be("ben")
        self.assertIn("ben/tests (7F2): code started", self.steps(ben, "10:30 code started"))
        self.be("ada")      # the expert of both works for ada: the folder says whose work it is, not who records
        self.steps(ben, "11:00 code received")
        self.steps(ada, "12:00 code ready")
        self.run_of_test(ben, "11:00", "11:00", "11:15")
        self.assertEqual(self.rows("SELECT * FROM assignment_tickets ORDER BY 1"), [("ada/tests", "7F1"), ("ben/tests", "7F2")])
        self.assertEqual((self.hours("implementation_hours", "test_running_hours", code="7F1"), self.hours("implementation_hours", "test_running_hours", code="7F2")),
                         ((2.00, None), (0.50, 0.25)))
        shutil.rmtree(ben)
        self.assertIn("ben/tests (7F2): code accepted", self.steps(ben, "13:00 code accepted"), "a folder that is gone is still its agent's")

    def test_a_finished_ticket_keeps_its_hours_when_the_folder_goes_on_with_another(self):
        d = self.folder("a")
        self.steps(d, "10:00 code started", "12:00 code ready", "12:30 code accepted")
        self.assertIn("ada/a (7F3): code ready, round 2", self.steps(d, "12:40 code ready"), "the same line is the same work")
        self.folder("a", "7B12")
        self.run_of_test(d, "13:00", "13:00", "13:15")      # a test comes first, and nobody sees its answer
        said = self.steps(d, "13:00 code started")
        self.assertIn("ada/a 2 (7B12)", said)
        self.assertNotIn("moved", said)
        self.steps(d, "14:00 code ready", "14:30 code accepted")
        both = [("ada/a", "7F3"), ("ada/a 2", "7B12")]
        self.folder("a", "none")
        self.assertNotIn("moved", self.steps(d, "14:40 code ready"))
        self.assertEqual(self.rows("SELECT * FROM assignment_tickets ORDER BY 1"), both)
        self.folder("a", None)
        self.steps(d, "15:00 code started")
        self.db().execute("DELETE FROM steps WHERE assignment = 'ada/a 3'")
        self.run_of_test(d, "15:10", "15:10", "15:20", n=2)
        self.assertEqual(self.rows("SELECT assignment FROM test_runs ORDER BY joined_queue_at"), [("ada/a 2",), ("ada/a 3",)])
        self.db().execute("DELETE FROM test_runs WHERE assignment = 'ada/a 3'")
        said = self.steps(d, "15:30 code started")
        self.assertIn("ada/a 3 (no ticket)", said)
        self.assertIn("The code of ada/a 2 (7B12) was accepted, so what is recorded there stays, and this is new work.", said)
        self.assertEqual(self.rows("SELECT * FROM assignment_tickets ORDER BY 1"), both)
        self.assertEqual(self.hours("implementation_hours", "test_running_hours"), (2.00, None))
        self.assertEqual(self.hours("implementation_hours", "test_running_hours", code="7B12"), (1.00, 0.25))

    def test_none_records_nothing_and_an_unread_line_loses_nothing(self):
        d = self.folder("a", "none")
        self.assertIn("nothing was recorded", self.steps(d, "10:00 code started"))
        self.run_of_test(d, "10:00", "10:30", "11:00")
        self.assertEqual(self.rows("SELECT count(*) FROM steps") + self.rows("SELECT count(*) FROM test_runs"), [(0,), (0,)])
        d = self.folder("b", "7F3 and the other one")
        said = self.steps(d, "10:00 code started")
        self.assertIn("cannot be read", said)
        self.assertIn("It is for no ticket. If its work is new", said)
        self.assertEqual(self.rows("SELECT assignment, step FROM steps"), [("ada/b", "code started")])

    def test_a_wrong_line_can_be_taken_back(self):
        for n, (now, answer) in enumerate((("none", "nothing was recorded. 2 steps, runs and questions moved from 7F3 to no ticket"),
                                           (None, "2 steps, runs and questions moved from 7F3 to no ticket. It is for no ticket."))):
            with self.subTest(now):
                d = self.folder(f"a{n}")
                self.steps(d, "10:00 code started", "11:00 code ready")
                self.folder(f"a{n}", now)
                self.assertIn(answer, self.steps(d, "11:30 code accepted"))
                self.assertEqual(self.rows("SELECT * FROM assignment_tickets"), [])
                self.assertIsNone(self.of()["measurement_notes"])
                self.folder(f"a{n}", "7F4")         # and put on the right one
                self.steps(d, "12:00 code started")
                self.assertEqual(self.rows("SELECT ticket_code FROM assignment_tickets"), [("7F4",)])
                self.db().execute("DELETE FROM assignment_tickets")

    def test_what_is_no_assignment_is_refused(self):
        main = self.agents / "ada" / "main-checkout"
        (main / ".git").mkdir(parents=True)
        for argv in (["--in", main], ["--in", self.tmp / "never"], [], ["--ticket", "a b"], ["--ticket", "7F3", "--in", main],
                     ["--engineer", ENGINEER, "--in", main]):
            with self.subTest(argv):
                self.assertIn("REFUSED", self.do("record", "code-started", *argv, code=2))
        self.do("record", "code-stopped", "--ticket", "7F3", code=2)
        self.assertEqual(self.rows("SELECT count(*) FROM steps"), [(0,)])

    def test_work_without_a_folder_is_named_by_its_ticket(self):
        self.time = at("10:00")
        self.do("record", "code-started", "--ticket", "7f3")
        self.time = at("11:00")
        self.do("record", "code-ready", "--ticket", "7F3")
        self.assertEqual(self.hours("implementation_hours"), (1.00,))

    def test_a_call_from_inside_the_worktree_is_its_folder(self):
        d = self.folder("a")
        (Path(d) / "deep" / "er").mkdir(parents=True)
        self.steps(d + "/deep/er", "10:00 code started")
        self.assertEqual(self.rows("SELECT assignment FROM steps"), [("ada/a",)])


class Engagements(Assignments):
    """Reads the logs; the other cases of Assignments do not run twice."""

    def test_model_and_effort_come_from_the_engineers_own_log(self):
        d = self.folder("a")
        self.log("ben", ENGINEER, [("example-model-5", "max"), ("<synthetic>", None), ("example-model-5", "high"), ("example-model-5", None)],
                 junk=["\0" * 40, '{"type": "assistant", "message": "cut o'])
        said = self.step("10:00", "code accepted", d, "--engineer", ENGINEER)
        self.assertNotIn("private talk", said)
        self.assertEqual(self.rows("SELECT * FROM engagements"), [("ada/a", "ben", ENGINEER, "example-model-5", "max"),
                                                                  ("ada/a", "ben", ENGINEER, "example-model-5", "high")])
        s = self.of()
        self.assertEqual((s["engineer_models"], s["engineer_reasoning_effort"]), (["example-model-5"], ["high", "max"]))
        # Read again later, when the log is packed away: what is known stays.
        shutil.rmtree(self.agents / "ben" / ".claude/projects")
        self.assertIn("stays", self.step("11:00", "code accepted", d, "--engineer", ENGINEER))
        self.assertEqual(self.rows("SELECT count(*) FROM engagements"), [(2,)])

    def test_a_log_that_is_not_there_never_costs_the_verdict(self):
        self.log("ada", SECOND, [("example-model-5", None)])
        d = self.folder("a")
        self.assertIn("no log with a model", self.step("10:00", "code accepted", d, "--engineer", ENGINEER))
        self.assertIn("effort not in its log", self.step("11:00", "code accepted", self.folder("b"), "--engineer", SECOND))
        self.assertEqual(self.rows("SELECT step FROM steps"), [("code accepted",)] * 2)
        self.assertEqual(self.rows("SELECT * FROM engagements"), [("ada/a", None, ENGINEER, None, None),
                                                                  ("ada/b", "ada", SECOND, "example-model-5", None)])
        self.assertIn("Model or effort unknown for ada/a, ada/b.", self.of()["measurement_notes"])

    def test_an_engineer_that_cannot_be_saved_does_not_make_the_verdict_a_lost_one(self):
        d = self.folder("dark-mode")
        self.steps(d, "10:00 code started", "11:00 code ready")
        with contextlib.closing(self.db()) as db:
            db.execute("CREATE TRIGGER full BEFORE INSERT ON engagements BEGIN SELECT RAISE(ABORT, 'no room'); END")
        self.time = at("11:10")
        said = self.do("record", "code-accepted", "--in", d, "--engineer", ENGINEER, code=3)
        self.assertIn("the step above IS saved, so do not record it again", said)
        self.assertNotIn("Nothing of this command was saved", said)
        self.assertEqual(self.rows("SELECT step FROM steps"), [("code started",), ("code ready",), ("code accepted",)])

    def test_the_verdict_is_saved_before_the_log_is_read(self):
        def broken(log):
            raise ValueError("a log nobody expected")
        self.log("ada", ENGINEER, [("example-model-5", "max")])
        self.addCleanup(setattr, ps, "models", ps.models)
        ps.models = broken
        self.time = at("10:00")
        self.do("record", "code-accepted", "--in", self.folder("a"), "--engineer", ENGINEER, code=3)
        self.assertEqual(self.rows("SELECT step FROM steps"), [("code accepted",)])

    def test_a_withdrawn_verdict_takes_its_engineer_with_it(self):
        self.log("ada", ENGINEER, [("example-model-5", "max")])
        self.step("10:00", "code accepted", self.folder("a"), "--engineer", ENGINEER)
        self.do("record", "withdraw", "--step", 1, "--reason", "wrong assignment")
        self.assertEqual(self.rows("SELECT * FROM engagements"), [])


for _name in [n for n in dir(Assignments) if n.startswith("test_")]:
    setattr(Engagements, _name, None)


class InOrder(Case):
    """The line `steps_in_order`."""
    ASKED = ("planning 15m - review 5m - implementation 2h - review 5m - feedback 1m - implementing changes 20m - review 5m - "
             "waiting for the e2e resource 30m - e2e 2h")
    BUILT = ("10:00 plan started", "10:15 plan ready", "10:20 plan accepted", "12:20 code ready", "12:25 code declined",
             "12:26 code started", "12:46 code ready", "12:51 code accepted")

    def setUp(self):
        super().setUp()
        self.cfg["test_phases"] = [{"pattern": "end-to-end", "phase": "e2e"}, {"pattern": "lint", "phase": "lint"},
                                   {"pattern": "types", "phase": "typecheck"}]
        self.save()
        self.d = self.folder("dark-mode")

    def line(self, code="7F3"):
        return self.of(code)["steps_in_order"]

    def test_the_example_as_it_was_asked_for(self):
        self.steps(self.d, *self.BUILT)
        self.run_of_test(self.d, "12:51", "13:21", "15:21")
        self.assertEqual(self.line(), self.ASKED)
        self.assertNotIn("missing", self.of()["measurement_notes"])

    def test_a_start_of_the_changes_that_nobody_recorded_is_named_and_not_guessed(self):
        self.steps(self.d, "10:00 plan started", "11:00 plan ready", "11:10 plan declined", "11:31 plan ready", "11:40 plan accepted",
                   "12:40 code ready", "12:50 code declined", "13:20 code ready", "13:30 code accepted")
        self.assertEqual(self.line(), "planning 1h - review 10m - feedback and planning 21m - review 9m - implementation 1h - review 10m - "
                                      "feedback and implementing changes 30m - review 10m")
        for subject in ps.CLOCKS:
            self.assertIn(f"{subject}: the start of the changes after round 1 is missing.", self.of()["measurement_notes"])

    def test_tests_side_by_side_are_one_part_and_the_longer_one_counts(self):
        for n, (joined, ended, said) in enumerate((("11:30", "11:35", "e2e + lint 2h"), ("10:30", "12:00", "lint + e2e 2h 30m"),
                                                   ("12:30", "13:20", "e2e + lint 2h 20m"), ("13:00", "13:10", "e2e 2h - lint 10m"))):
            with self.subTest(said):
                d = self.folder(f"a{n}", f"8F{n}")
                self.run_of_test(d, "11:00", "11:00", "13:00", n=2 * n + 1)
                self.run_of_test(d, joined, joined, ended, command="lint", n=2 * n + 2)
                self.assertEqual(self.line(f"8F{n}"), said)

    def test_a_step_is_not_cut_by_what_ran_beside_it(self):
        self.steps(self.d, "10:00 code started", "13:00 code ready", "13:30 code accepted")
        self.run_of_test(self.d, "10:30", "11:00", "11:20")
        self.run_of_test(self.d, "12:50", "12:50", "13:10", command="lint", n=2)
        self.assertEqual(self.line(), "implementation 3h (in it: waiting for the e2e resource 30m, e2e 20m, lint 10m) - review 30m (in it: lint 10m)")
        self.assertEqual(self.hours("implementation_hours", "code_review_hours"), (3.00, 0.50))

    def test_a_day_with_sixty_checks_can_still_be_read(self):
        """The same checks beside the work, and after it: eight at once, and one after the other with minutes between them."""
        def checks(d, first):
            for n in range(60):
                start = first + timedelta(minutes=n * 7 if n >= 8 else 0)
                self.time = start
                self.run_of_test(d, start.strftime("%H:%M"), (start + timedelta(minutes=1 + n % 3)).strftime("%H:%M"),
                                 (start + timedelta(minutes=4 + n % 3)).strftime("%H:%M"), command=("end-to-end", "lint", "types")[n % 3], n=100 * first.hour + n)
        self.steps(self.d, "10:00 code started")
        checks(self.d, at("10:10"))
        self.steps(self.d, "18:00 code ready", "18:10 code accepted")
        self.assertEqual(self.line(), "implementation 8h (in it: waiting for the e2e resource 18m, waiting for the lint resource 36m, "
                                      "waiting for the typecheck resource 57m, e2e 54m, lint 54m, typecheck 57m) - review 10m")
        other = self.folder("after", "7F4")
        self.steps(other, "09:00 code started", "10:00 code ready", "10:05 code accepted")
        checks(other, at("10:05"))
        self.assertEqual(self.line("7F4"), "implementation 1h - review 5m - tests and waiting 6h 59m (in it: waiting for the e2e resource 18m, "
                                           "waiting for the lint resource 35m, waiting for the typecheck resource 55m, "
                                           "e2e 54m, lint 54m, typecheck 57m, not measured 2h 32m)")
        # Its control: one part less than that many is told part by part.
        few = self.folder("few", "7F5")
        for n in range(4):
            self.run_of_test(few, f"1{n}:00", f"1{n}:00", f"1{n}:10", n=9000 + n)
        self.assertEqual(self.line("7F5"), "e2e 10m - not measured 50m - e2e 10m - not measured 50m - e2e 10m - not measured 50m - e2e 10m")

    def test_time_that_no_step_covers_is_named(self):
        self.steps(self.d, "10:00 plan started", "10:15 plan ready", "10:20 plan accepted", "11:00 code started", "12:00 code ready",
                   "12:05 code accepted")
        self.run_of_test(self.d, "12:45", "12:45", "13:00")
        self.assertEqual(self.line(), "planning 15m - review 5m - not measured 40m - implementation 1h - review 5m - not measured 40m - e2e 15m")
        # Two records and no measured step between them; and the time before the first one that could be measured.
        self.steps(self.folder("b", "7F4"), "10:00 code started", "12:00 code accepted")
        self.assertEqual(self.line("7F4"), "not measured 2h")
        self.steps(self.folder("c", "7F5"), "10:00 code started", "12:00 code accepted", "13:00 code started", "14:00 code ready")
        self.assertEqual(self.line("7F5"), "not measured 3h - implementing changes 1h - review (open since 2027-01-11 14:00 UTC)")

    def test_a_step_that_is_still_open_has_no_length(self):
        self.steps(self.d, "10:00 plan started", "10:15 plan ready", "10:20 plan accepted")
        self.assertEqual(self.line(), "planning 15m - review 5m", "an accepted plan starts the code, but nobody said so")
        self.steps(self.d, "10:20 code started")
        self.run_of_test(self.d, "11:00", "11:00", "11:30")
        self.assertEqual(self.line(), "planning 15m - review 5m - implementation (open since 2027-01-11 10:20 UTC; in it: e2e 30m)")

    def test_an_open_step_stands_there_once(self):
        self.steps(self.d, "10:00 code started", "11:00 code ready", "11:04 code received")
        self.run_of_test(self.d, "11:10", "11:10", "11:30")
        open_now = "implementation 1h - review (open since 2027-01-11 11:00 UTC; in it: e2e 20m)"
        self.assertEqual(self.line(), open_now)
        self.time = at("11:04", 20)
        self.assertEqual(self.line(), open_now, "nine days later it says the same")

    def test_two_assignments_have_a_line_each_with_the_name_in_front(self):
        other = self.folder("a-second")
        self.steps(self.d, "10:00 code started", "12:00 code ready", "12:10 code accepted")
        self.steps(other, "10:30 code started", "11:30 code ready", "12:10 code accepted")
        self.assertEqual(self.line(), "ada/dark-mode: implementation 2h - review 10m\nada/a-second: implementation 1h - review 40m")
        self.assertEqual(self.hours("implementation_hours", "code_review_hours"), (3.00, 0.83), "the hours are added up as before")

    def test_a_run_without_an_end_covers_no_time(self):
        self.steps(self.d, "10:00 code started")
        self.run_of_test(self.d, "10:30", "11:00", None)
        self.run_of_test(self.d, "12:00", None, None, command="lint", n=2)
        self.steps(self.d, "13:00 code ready", "13:10 code accepted")
        self.assertEqual(self.line(), "implementation 3h (in it: waiting for the e2e resource 30m, e2e (no end recorded), "
                                      "waiting for the lint resource (no end recorded)) - review 10m")

    def test_a_run_that_gave_up_or_was_stopped_in_the_queue_never_ran(self):
        self.run_of_test(self.d, "10:00", "11:00", "11:00")
        self.run_of_test(self.d, "11:00", None, "11:20", command="lint", n=2)
        self.assertEqual(self.line(), "waiting for the e2e resource 1h - waiting for the lint resource 20m")

    def test_seconds_are_no_wait_and_no_gap_and_a_short_step_is_still_listed(self):
        self.run_of_test(self.d, "10:00:00", "10:00:02", "10:05:00")
        self.run_of_test(self.d, "10:05:04", "10:05:05", "10:05:20", command="lint", n=2)
        self.run_of_test(self.d, "10:05:25", "10:05:54", "10:08:25", command="types", n=3)
        self.assertEqual(self.line(), "e2e 5m - lint <1m - typecheck 3m")
        d = self.folder("b", "7F4")
        self.steps(d, "10:00:00 code started")
        self.run_of_test(d, "10:10:00", "10:10:00", "10:12:00", command="types", n=4)
        self.run_of_test(d, "10:12:03", "10:12:03", "10:13:03", command="lint", n=5)
        self.steps(d, "10:20:03 code ready", "10:20:03 code accepted")
        self.assertEqual(self.line("7F4"), "implementation 20m (in it: typecheck 2m, lint 1m) - review <1m")

    def test_what_is_open_has_a_start_to_the_minute_and_is_not_called_unrecorded(self):
        self.steps(self.d, "10:00:42 code started")
        self.assertEqual(self.line(), "implementation (open since 2027-01-11 10:00 UTC)")
        self.assertIn("Still open: implementation. Nothing recorded for: plan writing, plan review, code review, tests, questions.",
                      self.of()["measurement_notes"])

    def test_runs_side_by_side_are_named_once_and_hide_the_waits_beside_them(self):
        for n in (1, 2, 3):
            self.run_of_test(self.d, "10:00", f"10:{n}0", "11:00", n=n)
        self.assertEqual(self.line(), "waiting for the e2e resource 10m - e2e 50m")

    def test_nothing_recorded_has_no_line(self):
        self.assertIsNone(self.line())
        self.steps(self.d, "10:00 code accepted")
        self.assertIsNone(self.line())


class Tests(Case):
    def test_calls_in_any_order_make_the_same_row(self):
        d = self.folder("a")
        run = f"{int(at('15:00').timestamp())}-4242"
        calls = [("joined", "15:00"), ("started", "15:05"), ("started", "15:20"), ("ended", "16:05")]
        want = [("ada/a", "end-to-end", "2027-01-11 15:00:00", "2027-01-11 15:20:00", "2027-01-11 16:05:00", "ada")]
        for order in itertools.permutations(calls):
            self.db().execute("DELETE FROM test_runs")
            for event, when in order:
                self.call(event, run, when, d)
            self.assertEqual(self.rows("SELECT assignment, phase, joined_queue_at, started_at, ended_at, agent FROM test_runs"),
                             want, order)
        self.assertEqual(self.hours("test_queue_hours", "test_running_hours"), (0.33, 0.75))

    def test_giving_up_is_queue_also_when_the_start_arrives_after_it(self):
        d, run = self.folder("a"), f"{int(at('15:00').timestamp())}-1"
        for event, when in (("joined", "15:00"), ("gave-up", "17:00"), ("started", "15:30"), ("ended", "17:00")):
            self.call(event, run, when, d)
        self.assertEqual(self.hours("test_queue_hours", "test_running_hours"), (2.00, 0.00))

    def test_a_run_stopped_in_the_queue_was_queued_and_never_ran(self):
        self.run_of_test(self.folder("a"), "15:00", None, "15:45")
        self.assertEqual(self.hours("test_queue_hours", "test_running_hours"), (0.75, 0.00))

    def test_a_lost_end_is_not_counted_and_is_named(self):
        d = self.folder("a")
        for n in range(13):
            self.run_of_test(d, "15:00", "15:00", "16:00", n=n + 1)
        self.run_of_test(d, "15:00", "17:00", n=14)
        s = self.of()
        self.assertEqual((s["test_queue_hours"], s["test_running_hours"]), (0.00, 1.00))
        self.assertIn("1 of 14 test runs has no end.", s["measurement_notes"])

    def test_a_run_that_ends_before_it_starts_is_not_counted(self):
        self.run_of_test(self.folder("a"), "15:00", "16:00", "15:30")
        s = self.of()
        self.assertEqual(s["test_queue_hours"], None)
        self.assertIn("ended before it started", s["measurement_notes"])

    def test_the_kind_comes_from_the_command_and_the_command_is_not_stored(self):
        d = self.folder("a", "7F3, 7B12")
        self.run_of_test(d, "10:00", "10:20", "11:05", "bash run end-to-end --secret-looking-word")
        self.run_of_test(d, "10:00", "10:00", "10:35", "probe one", n=2)
        self.run_of_test(d, "10:00", "10:00", "10:30", "something else", n=3)
        self.assertEqual(self.of()["tests_by_phase"].splitlines(), [
            "end-to-end: 0.33 h in queue, 0.75 h running, shared with 7B12", "other: 0.00 h in queue, 0.50 h running, shared with 7B12",
            "probes: 0.00 h in queue, 0.58 h running, shared with 7B12", "Not counted: tests on other machines (iOS, CI)."])
        self.assertNotIn(b"secret-looking", b"".join(p.read_bytes() for p in self.path.parent.iterdir()))

    def test_a_service_unit_has_no_agent_and_the_folder_says_whose_it_is(self):
        d = self.folder("a", agent="ada")
        del os.environ["CLAUDE_CONFIG_DIR"], os.environ["FLEET_CONTEXT_ROOT"]
        self.run_of_test(d, "10:00", "10:20", "11:05")
        self.assertEqual(self.rows("SELECT assignment, agent FROM test_runs"), [("ada/a", "ada")])

    def test_a_run_outside_every_worktree_is_kept_without_an_assignment(self):
        self.run_of_test(str(self.tmp), "10:00", "10:20", "11:05")
        self.assertEqual(self.rows("SELECT assignment, agent FROM test_runs"), [(None, "ada")])
        # The next script further in runs in the worktree: from there on the run has one.
        self.call("started", self.rows("SELECT test_run_id FROM test_runs")[0][0], "10:25", self.folder("a"))
        self.assertEqual(self.rows("SELECT assignment FROM test_runs"), [("ada/a",)])


class Questions(Case):
    def setUp(self):
        super().setUp()
        context = self.install / ".claude/skills/availability"
        hours, absences = self.tmp / "hours.md", self.tmp / "absences.json"
        hours.write_text("| Person | Chat ids | Time zone | Days | Hours |\n|---|---|---|---|---|\n"
                         f"| Grace Example | {PERSON} | America/Toronto | mon-fri | 09:00-17:00 |\n")
        _testkit.write_json(absences, {"absences": []})
        _testkit.write_json(context / "config.json", {
            "hours": {"file": str(hours)}, "absences": {"file": str(absences), "writer": "ada"},
            "default_hours": {"time_zone": "UTC", "days": "mon-fri", "hours": "09:00-17:00"},
            "announcements": {"address": "slack:channel:CEXAMPLEOFF"}})
        self.table = hours
        wrapper = self.tmp / "availability_at.py"
        wrapper.write_text(AVAILABLE % (str(ps.AVAILABILITY), at("00:00", 20).isoformat()))
        self.addCleanup(setattr, ps, "AVAILABILITY", ps.AVAILABILITY)
        ps.AVAILABILITY = wrapper
        self.d = self.folder("a")

    def ask(self, asked, answered, recorded=None, person=PERSON):
        self.time = asked + timedelta(minutes=5)
        said = self.do("record", "question", "--in", self.d, "--person", person, "--message", message(asked))
        number = int(said.split("question ")[1].split(",")[0])
        self.time = recorded or answered + timedelta(minutes=11)
        return self.do("record", "answer", "--question", number, *(["--message", message(answered)] if answered else ["--dropped"]))

    def test_the_wait_is_from_message_to_message_and_the_part_in_working_hours_apart(self):
        said = self.ask(at("11:00"), at("15:30"))       # 9:00 in New York is 14:00 UTC
        self.assertIn("In that person's working hours: 2027-01-11 14:00 to 15:30", said)
        self.assertEqual(self.rows("SELECT asked_at, wait_ended_at, working_time_during_wait, agent FROM questions"),
                         [("2027-01-11 11:00:00", "2027-01-11 15:30:00", "2027-01-11 14:00 to 15:30", "ada")])
        self.assertEqual(self.hours("waiting_for_people_hours", "waiting_for_people_working_hours"), (4.50, 1.50))

    def test_two_questions_of_one_assignment_at_once_count_once(self):
        self.ask(at("14:00"), at("16:00"))
        self.ask(at("15:00"), at("17:00"))
        self.assertEqual(self.hours("waiting_for_people_hours", "waiting_for_people_working_hours"), (3.00, 3.00))

    def test_a_night_and_a_weekend_are_waiting_and_not_working_hours(self):
        self.ask(at("21:00", 15), at("15:00", 18))      # Friday 16:00 to Monday 10:00 in New York
        self.assertEqual(self.hours("waiting_for_people_hours", "waiting_for_people_working_hours"), (66.00, 2.00))
        self.assertEqual(self.rows("SELECT working_time_during_wait FROM questions"),
                         [("2027-01-15 21:00 to 22:00; 2027-01-18 14:00 to 15:00",)])

    def test_a_wait_in_the_night_has_no_working_hours_and_that_is_a_real_nought(self):
        self.ask(at("01:00"), at("02:00"))
        self.assertEqual(self.hours("waiting_for_people_hours", "waiting_for_people_working_hours"), (1.00, 0.00))
        self.assertNotIn("working hours are not known", self.of()["measurement_notes"])

    def test_hours_that_nobody_knows_stay_empty_with_the_reason(self):
        self.table.write_text("no table here\n")
        self.assertIn("not known, NO VERDICT", self.ask(at("11:00"), at("15:30")))
        s = self.of()
        self.assertEqual((s["waiting_for_people_hours"], s["waiting_for_people_working_hours"]), (4.50, None))
        self.assertIn("The working hours are not known for 1 of 1 question.", s["measurement_notes"])

    def test_a_dropped_question_ends_at_the_command(self):
        self.ask(at("11:00"), None, recorded=at("12:00"))
        self.assertEqual(self.rows("SELECT answer_address, wait_ended_at FROM questions"), [(None, "2027-01-11 12:00:00")])

    def test_an_id_that_is_no_time_counts_from_the_command(self):
        address = ["discord", "channel", "123456789012345678", "123456789012345679"]
        self.assertEqual(ps.sent_at(address, at("10:00")), at("10:00"))
        self.assertEqual(ps.sent_at(message(at("11:00")).split(":"), at("10:00")), at("10:00"), "a message from the future")

    def test_the_line_of_steps_has_the_wait_and_never_who_was_asked(self):
        self.steps(self.d, "10:00 code started")
        self.ask(at("11:00"), at("15:30"))
        stranger = "slack:UEXAMPLEBEN"
        self.ask(at("16:00"), at("17:00"), person=stranger)
        self.time = at("18:05")
        self.do("record", "question", "--in", self.d, "--person", PERSON, "--message", message(at("18:00")))
        self.steps(self.d, "20:00 code ready")
        said = self.do("show", "7F3")
        self.assertIn("implementation 10h (in it: waiting for a person 5h 30m) - waiting for a person (open since 2027-01-11 18:00 UTC) + "
                      "review (open since 2027-01-11 20:00 UTC)", said)
        for who in ("Grace", PERSON, stranger, "UEXAMPLE"):     # everybody who reads the tracker would see how fast somebody answers
            self.assertNotIn(who, said)

    def test_what_is_open_withdrawn_or_repeated(self):
        self.time = at("11:00")
        ask = ("record", "question", "--in", self.d, "--person", PERSON, "--message", message(at("11:00")))
        self.do(*ask)
        self.assertIn("is there already", self.do(*ask))
        self.assertIn("Still open: a question.", self.of()["measurement_notes"])
        self.assertNotIn("questions", self.of()["measurement_notes"], "what is open was recorded")
        self.do("record", "withdraw", "--question", 1, "--reason", "wrong assignment")
        self.assertNotIn("question.", self.of()["measurement_notes"])
        self.do("record", "answer", "--question", 1, "--dropped", code=2)
        for bad in (["--person", "UEXAMPLEADA", "--message", message(at("11:00"))], ["--person", PERSON, "--message", CHANNEL]):
            self.do("record", "question", "--in", self.d, *bad, code=2)


class Database(Case):
    WORKER = ("import sys, time\nsys.path.insert(0, %r)\nimport process_statistics as ps\n"
              "real = ps.now\nps.now = lambda: (time.sleep(0.002), real())[1]\n"
              "if sys.argv[2] == 'plain':\n"
              "    def enter(self):\n        self.db.execute('BEGIN')\n        self.db.execute('SELECT count(*) FROM steps').fetchone()\n"
              "    ps.writing.__enter__ = enter\n"
              "lost = sum(ps.main(['record', 'code-ready', '--in', sys.argv[1]]) != 0 for _ in range(50))\n"
              "sys.exit(0 if lost == 0 else 9)\n") % str(HERE)

    def eight(self, how):
        self.db().execute("DELETE FROM steps")
        running = [subprocess.Popen([sys.executable, "-B", "-c", self.WORKER, self.folder(f"w{n}", f"9F{n}"), how],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for n in range(8)]
        ends = [p.wait(timeout=240) for p in running]
        return self.rows("SELECT count(*) FROM steps")[0][0], ends

    def test_eight_writers_at_once_lose_nothing(self):
        count, ends = self.eight("immediate")
        self.assertEqual((count, set(ends)), (400, {0}))
        order = self.rows("SELECT happened_at FROM steps ORDER BY step_id")
        self.assertEqual(order, sorted(order), "the clock is read when it is a writer's turn")
        count, ends = self.eight("plain")
        self.assertLess(count, 400, "the control: with an ordinary BEGIN some steps are lost")

    def test_the_clock_is_read_when_it_is_this_writers_turn(self):
        def now():
            with contextlib.closing(sqlite3.connect(self.path, timeout=0)) as other:
                with self.assertRaises(sqlite3.OperationalError, msg="the clock was read before the database was held"):
                    other.execute("BEGIN IMMEDIATE")
            asked.append(1)
            return self.time
        d, ps.now, asked = self.folder("a"), now, []
        self.do("record", "code-started", "--in", d)
        self.do("record", "question", "--in", d, "--person", PERSON, "--message", message(at("08:00")))
        self.do("record", "answer", "--question", 1, "--dropped")
        self.assertEqual(len(asked), 3)

    def test_only_create_makes_a_file(self):
        with self.assertRaises(sqlite3.OperationalError):       # the second guard, for a file that goes after the first looked
            ps.connect(self.tmp / "none.sqlite3").execute("SELECT 1 FROM steps")
        self.assertFalse((self.tmp / "none.sqlite3").exists())
        self.path.unlink()
        said = self.do("record", "code-started", "--ticket", "7F3", code=3)
        self.assertIn("create --from", said)
        self.do("show", "7F3", code=3)
        self.assertFalse(self.path.exists())
        self.do("create")
        self.assertEqual((self.path.stat().st_mode & 0o777, self.path.parent.stat().st_mode & 0o777), (0o600, 0o700))
        self.assertIn("is there already", self.do("create", code=2))

    def test_two_installs_have_two_files(self):
        self.do("record", "code-started", "--ticket", "7F1")
        self.tracker["notion"]["database_id"] = "bbbbbbbb-0000-4000-8000-000000000001"
        self.save()
        self.do("create")
        self.assertIn("7F1: nothing recorded", self.do("show", "7F1"))
        self.assertEqual(len(list(self.path.parent.glob("*.sqlite3"))), 2)

    def test_a_tracker_that_is_not_notion(self):
        del self.tracker["notion"], self.tracker["statistics_fields"]
        self.tracker["tracker"]["kind"], self.tracker["other"] = "other", {"fields_command": None}
        self.path.unlink()
        self.save()
        self.assertIn("is not Notion", self.do("create", code=2))
        self.assertEqual(list(self.path.parent.glob("*.sqlite3")), [])

    def test_a_restore_beside_an_old_wal_is_exactly_the_backup(self):
        self.do("record", "code-started", "--ticket", "7F3")
        backup = self.tmp / "monday.sqlite3"
        ps.copy_database(self.db(), backup)
        holder = self.db()      # keeps the -wal in place, as a crash would
        holder.execute("SELECT count(*) FROM steps").fetchone()
        for _ in range(30):
            self.do("record", "code-ready", "--ticket", "7F3")
        self.assertGreater(os.path.getsize(f"{self.path}-wal"), 0)
        self.assertIn("with 1 steps", self.do("create", "--from", backup))
        self.assertEqual(self.rows("SELECT step FROM steps"), [("code started",)])
        aside = next(self.path.parent.glob("*.until-*.sqlite3"))
        self.assertEqual(sqlite3.connect(aside).execute("SELECT count(*) FROM steps").fetchone(), (31,), "the old rows are not lost")

    def test_a_wal_that_lost_its_database_is_moved_aside_too(self):
        self.do("record", "code-started", "--ticket", "7F3")
        backup = self.tmp / "monday.sqlite3"
        ps.copy_database(self.db(), backup)
        for how, steps in ((["--from", backup], 1), ([], 0)):
            with self.subTest(how):
                holder = self.db()
                holder.execute("SELECT count(*) FROM steps").fetchone()
                for _ in range(30):
                    self.do("record", "code-ready", "--ticket", "7F3")
                self.path.unlink()
                self.assertTrue(os.path.getsize(f"{self.path}-wal"), "the control: it is there without its database")
                self.time += timedelta(minutes=1)
                self.assertIn("moved aside: ", self.do("create", *how))
                self.assertEqual(self.rows("SELECT count(*) FROM steps"), [(steps,)])
                self.assertTrue(list(self.path.parent.glob("*.until-*-wal")), "and is not lost")

    def test_the_control_of_the_restore(self):
        """A plain copy of the backup over the file, with the old -wal left beside it, shows other rows."""
        here = self.tmp / "plain"
        here.mkdir()
        db = ps.connect(here / "x.sqlite3", "rwc")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE steps (n)")
        db.execute("INSERT INTO steps VALUES (1)")
        ps.copy_database(db, here / "backup.sqlite3")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.executemany("INSERT INTO steps VALUES (?)", [(n,) for n in range(30)])
        shutil.copy(here / "x.sqlite3-wal", here / "kept")
        db.close()
        shutil.copy(here / "backup.sqlite3", here / "x.sqlite3")
        shutil.copy(here / "kept", here / "x.sqlite3-wal")
        try:
            rows = ps.connect(here / "x.sqlite3").execute("SELECT count(*) FROM steps").fetchone()[0]
        except sqlite3.DatabaseError:
            rows = "damaged"
        self.assertNotEqual(rows, 1)

    def test_a_damaged_or_foreign_backup_is_not_put_in_place(self):
        self.do("record", "code-started", "--ticket", "7F3")
        damaged, foreign = self.tmp / "damaged", self.tmp / "foreign"
        damaged.write_bytes(b"SQLite format 3\0" + b"\0" * 5000)
        sqlite3.connect(foreign).execute("CREATE TABLE other (x)")
        for f in (damaged, foreign, self.tmp / "none"):
            self.do("create", "--from", f, code=2)
        self.assertEqual(self.rows("SELECT count(*) FROM steps"), [(1,)])

    def test_a_field_of_a_later_version_is_added_in_place(self):
        self.do("record", "code-started", "--ticket", "7F3")
        self.addCleanup(ps.TABLES.__setitem__, "steps", ps.TABLES["steps"])
        ps.TABLES["steps"] = [*ps.TABLES["steps"], "later TEXT"]
        self.do("record", "code-ready", "--ticket", "7F3")
        self.assertEqual(self.rows("SELECT step, later FROM steps"), [("code started", None), ("code ready", None)])

    # The tables as the first version that recorded anything made them (its CREATE statements, not taken from TABLES).
    FIRST = """
        CREATE TABLE tickets (notion_page_id TEXT PRIMARY KEY, code TEXT, name TEXT, status TEXT, version TEXT, owner TEXT, blocked TEXT, rank REAL,
            readiness TEXT, complexity TEXT, effort TEXT, impact TEXT, requested_by TEXT, approved_by TEXT, acceptance_tester TEXT,
            request_wording TEXT, request_link TEXT, product_roadmap TEXT, merged_at TEXT, merged_to TEXT, copied_at TEXT) STRICT;
        CREATE TABLE assignment_tickets (assignment TEXT, ticket_code TEXT) STRICT;
        CREATE TABLE ticket_statistics (ticket_code TEXT PRIMARY KEY, plan_writing_hours REAL, plan_review_hours REAL, plan_review_rounds INTEGER,
            implementation_hours REAL, code_review_hours REAL, code_review_rounds INTEGER, test_queue_hours REAL, test_running_hours REAL,
            tests_by_phase TEXT, waiting_for_people_hours REAL, waiting_for_people_working_hours REAL, measurement_notes TEXT) STRICT;
        CREATE TABLE steps (step_id INTEGER PRIMARY KEY, assignment TEXT, step TEXT, happened_at TEXT, agent TEXT, withdrawn_reason TEXT) STRICT;
        CREATE TABLE test_runs (test_run_id TEXT PRIMARY KEY, assignment TEXT, phase TEXT, joined_queue_at TEXT, started_at TEXT, ended_at TEXT,
            agent TEXT) STRICT;
        CREATE TABLE questions (question_id INTEGER PRIMARY KEY, assignment TEXT, person_chat_id TEXT, question_address TEXT, answer_address TEXT,
            asked_at TEXT, wait_ended_at TEXT, working_time_during_wait TEXT, agent TEXT, withdrawn_reason TEXT) STRICT;
        CREATE TABLE engagements (assignment TEXT, agent TEXT, subagent_id TEXT, model TEXT, reasoning_effort TEXT) STRICT;
        INSERT INTO tickets (notion_page_id, code, name) VALUES ('p1', '7F3', 'Dark mode');
        INSERT INTO assignment_tickets VALUES ('ada/dark-mode', '7F3');
        INSERT INTO ticket_statistics VALUES ('7F3', NULL, NULL, NULL, 2.0, NULL, 1, 0.5, 2.0, 'kinds', 1.0, 0.5, 'notes');
        INSERT INTO steps VALUES (1, 'ada/dark-mode', 'code started', '2027-01-11 10:00:00', 'ada', NULL), (2, 'ada/dark-mode', 'code ready', '2027-01-11 12:00:00', 'ada', NULL);
        INSERT INTO test_runs VALUES ('1799668800-1', 'ada/dark-mode', 'probes', '2027-01-11 12:00:00', '2027-01-11 12:30:00', '2027-01-11 14:30:00', 'ada');
        INSERT INTO questions VALUES (1, 'ada/dark-mode', 'slack:UEXAMPLEADA', 'q', 'a', '2027-01-11 10:00:00', '2027-01-11 11:00:00', 'none', 'ada', NULL);
        INSERT INTO engagements VALUES ('ada/dark-mode', 'ada', 'a0000000000000001', 'example-model-5', 'max');"""

    def test_a_database_of_the_first_version_keeps_every_row(self):
        """The two versions also write into one file by turns while a host changes over."""
        first = self.tmp / "first.sqlite3"
        old = sqlite3.connect(first)
        old.executescript("PRAGMA journal_mode=WAL;" + self.FIRST)
        tables = [r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY 1")]
        self.assertEqual(tables, sorted(ps.TABLES))
        fields = {t: [r[1] for r in old.execute(f"PRAGMA table_info({t})")] for t in tables}
        everything = lambda db: {t: [tuple(r) for r in db.execute(f"SELECT {', '.join(fields[t])} FROM {t} ORDER BY 1")] for t in tables}  # noqa: E731
        before = everything(old)
        self.assertTrue(all(before.values()))
        indexes = lambda db: {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'index' AND name LIKE '%_by_%'")}  # noqa: E731
        self.assertEqual(indexes(old), set())
        for end in ("", "-wal", "-shm"):
            Path(f"{self.path}{end}").unlink(missing_ok=True)
        old.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        shutil.copyfile(first, self.path)
        old.close()
        self.assertIn("implementation 2h (in it: waiting for a person 1h) - review (open since", self.do("show", "7F3"))
        self.assertEqual(everything(self.db()), before, "the new version opened it")
        self.assertEqual(indexes(self.db()), {"assignment_tickets_by_assignment", "assignment_tickets_by_ticket_code", "steps_by_assignment",
                                              "test_runs_by_assignment", "questions_by_assignment", "engagements_by_assignment"})
        self.db().execute("DROP INDEX steps_by_assignment")
        self.do("show", "7F3")
        self.assertIn("steps_by_assignment", indexes(self.db()), "it comes back by itself, with every field in place")
        self.steps(self.folder("dark-mode"), "15:00 code declined")
        with ps.writing(db := self.db()):
            ps.save(db, ps.worked_out(db))
        after = everything(self.db())
        self.assertEqual(after["steps"][:2], before["steps"])
        self.assertEqual({t: after[t] for t in tables if t not in ("steps", "ticket_statistics")},
                         {t: before[t] for t in tables if t not in ("steps", "ticket_statistics")})
        self.assertEqual(self.rows("SELECT ticket_code, code_review_rounds, waiting_for_people_working_hours, steps_in_order FROM ticket_statistics"),
                         [("7F3", 1, 0.0, self.of()["steps_in_order"])])
        # The first version's own INSERT of a step, now that the field is there.
        self.db().execute("INSERT INTO steps (assignment, step, happened_at, agent) VALUES ('ada/dark-mode', 'code started', '2027-01-11 15:01:00', 'ada')")
        self.db().execute("INSERT INTO test_runs VALUES ('1799679660-2', 'ada/dark-mode', 'probes', '2027-01-11 15:01:00', NULL, NULL, 'ada')")
        self.assertEqual(self.rows("SELECT count(*) FROM steps"), [(4,)])

    def test_the_stored_fields_are_the_68_of_the_design(self):
        have = {t: [r[1] for r in self.db().execute(f"PRAGMA table_info({t})")] for t in ps.TABLES}
        self.assertEqual({t: len(f) for t, f in have.items()}, {
            "tickets": 21, "assignment_tickets": 2, "ticket_statistics": 14, "steps": 9, "test_runs": 7, "questions": 10, "engagements": 5})
        self.assertEqual([r[0] for r in self.db().execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY 1")],
                         sorted(ps.TABLES))


class WhoAndWhere(Case):
    """What every step saves beside its time, because nobody can find it out later."""

    def saved(self):
        with contextlib.closing(self.db()) as db:
            return [(r["recorded_by_subagent_id"], r["git_commit"], r["git_base_commit"]) for r in db.execute("SELECT * FROM steps ORDER BY step_id")]

    def test_a_step_saves_the_folder_with_everything_uncommitted_and_changes_nothing_in_it(self):
        d = self.worktree()
        (d / "kept.py").write_text("one\ntwo\nthree\n")          # changed
        (d / "staged.py").write_text("staged\n")
        self.git(d, "add", "staged.py")                             # added, then changed again
        (d / "staged.py").write_text("staged\nand more\n")
        (d / "new file.py").write_text("new\n")                    # unknown to Git
        (d / "secret.txt").write_text("ignored\n")
        (d / "key.pem").write_text("a key somebody left here\n")
        (d / "notes").write_text("and a note\n")
        (d / "recorded.js").write_bytes(b"0" * (ps.LARGEST + 1))
        before = [self.git(d, *q) for q in (("status", "--porcelain"), ("diff", "--cached"), ("rev-parse", "HEAD"), ("stash", "list"))]
        self.step("10:00", "code started", str(d))
        self.assertEqual([self.git(d, *q) for q in (("status", "--porcelain"), ("diff", "--cached"), ("rev-parse", "HEAD"), ("stash", "list"))], before)
        commit = self.saved()[0][1]
        self.assertEqual(self.git(d, "show", f"{commit}:kept.py"), "one\ntwo\nthree")
        self.assertEqual(self.git(d, "show", f"{commit}:staged.py"), "staged\nand more")
        self.assertEqual(self.git(d, "ls-tree", "-r", "--name-only", commit).split("\n"),
                         [".gitignore", "kept.py", "new file.py", "staged.py", "workspace.md"])
        self.assertEqual(self.git(d, "rev-parse", f"{commit}^"), before[2])

    def test_a_clean_folder_saves_its_own_commit(self):
        d = self.worktree()
        self.step("10:00", "code started", str(d))
        self.assertEqual(self.saved(), [(None, self.git(d, "rev-parse", "HEAD"), None)])     # no branch named, no base

    def test_a_step_saves_where_its_branch_left_the_nearest_long_lived_one(self):
        d, main = self.worktree(), self.agents / "ada" / "main"
        self.cfg["lines_of_code"] = {"long_lived_branches": ["origin/main", "origin/release"]}
        self.save()

        def there(branch, commit):
            self.git(main, "update-ref", f"refs/remotes/origin/{branch}", commit)
        first = self.git(main, "rev-parse", "HEAD")
        there("main", first)
        self.step("10:00", "code started", str(d))
        # The branch takes in a release candidate, which main does not have: that one is nearer now.
        self.git(main, "commit", "-q", "--allow-empty", "-m", "a fix for the release")
        release = self.git(main, "rev-parse", "HEAD")
        there("release/rc-1", release)
        self.git(d, "merge", "-q", "--no-edit", release)
        self.step("10:01", "code ready", str(d))
        # It lands, and what was saved before stays what it was.
        there("main", self.git(d, "rev-parse", "HEAD"))
        self.step("10:02", "code accepted", str(d))
        self.assertEqual([b for _, _, b in self.saved()], [first, release, self.git(d, "rev-parse", "HEAD")])

    def test_a_base_that_git_cannot_say_does_not_cost_the_commit(self):
        d = self.worktree()
        self.cfg["lines_of_code"] = {"long_lived_branches": ["origin/main"]}
        self.save()
        other = self.git(d, "commit-tree", self.git(d, "rev-parse", "HEAD^{tree}"), "-m", "another history")
        self.git(d, "update-ref", "refs/remotes/origin/main", other)
        self.step("10:00", "code started", str(d))
        (self.install / ".claude/skills/process-statistics/config.json").write_text("{")
        self.step("10:01", "code ready", str(d))
        self.assertEqual(self.saved(), [(None, self.git(d, "rev-parse", "HEAD"), None)] * 2)

    def test_a_folder_git_cannot_read_still_gets_its_step(self):
        self.step("10:00", "code started", self.folder("dark-mode"))
        self.assertEqual(self.saved(), [(None, None, None)])

    def test_a_step_gets_the_subagent_whose_shell_call_ran_then(self):
        call = {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "step.sh record code-started --in x/dark-mode"}}
        done = {"type": "tool_result", "tool_use_id": "t1"}
        ready = {**call, "id": "t9", "input": {"command": "step.sh record code-ready --in x/dark-mode"}}
        THIRD, FOURTH = "a0000000000000003", "a0000000000000004"
        d = self.folder("dark-mode")
        self.steps(d, "10:00 code started", "11:00 code ready", "11:05 code received", "12:00 code declined", "12:30 code started",
                   "13:00 code ready", "14:00 code received", "15:00 code declined")
        self.log_of(ENGINEER, call, when=at("10:00:00.300")); self.log_of(ENGINEER, done, when=at("10:00:02"))
        self.log_of(SECOND, call, when=at("09:00")); self.log_of(SECOND, done, when=at("09:01"))        # the same, an hour before
        self.log_of(THIRD, {**call, "name": "Agent"}, when=at("09:59"))                                 # its brief quotes it
        self.log_of(FOURTH, call, when=at("09:40"))                                                     # died in it
        # 11:00 and 14:00: another one names the step but not the folder. 11:05: the other half of the hand-over.
        self.log_of(ENGINEER, ready, when=at("10:59:58"))
        self.log_of(THIRD, {**ready, "input": {"command": "grep -r code-ready ."}}, when=at("10:59:00"))
        self.log_of(SECOND, {**ready, "id": "t2", "input": {"command": "step.sh record code-ready --received --in x/dark-mode"}}, when=at("11:04:59"))
        # 12:00: a main session, while another one names the step. 12:30: two that nobody can tell apart. 13:00: a main session alone.
        self.log_of(None, {**call, "input": {"command": "step.sh record code-declined --in x/dark-mode"}}, when=at("12:00"))
        self.log_of(FOURTH, {**call, "id": "t4", "input": {"command": "grep code-declined x/dark-mode"}}, when=at("12:00"))
        for i in (ENGINEER, SECOND):
            self.log_of(i, {**call, "id": "t3"}, when=at("12:30"))
        self.log_of(None, {**ready, "id": "t5"}, when=at("13:00"))
        self.log_of(THIRD, {**ready, "id": "t6", "input": {"command": "grep -r 'code-ready --received' ."}}, when=at("14:00"))
        self.log_of(THIRD, {**ready, "id": "t7", "input": {"command": "step.sh record code-declined --in y/other"}}, when=at("15:00"))
        with contextlib.closing(ps.connect(self.path)) as db:
            ps.name_recorders(db)
        self.assertEqual([who for who, _, _ in self.saved()], [ENGINEER, ENGINEER, SECOND, *[None] * 5])

    def test_a_step_never_waits_long_for_its_commit(self):
        self.addCleanup(setattr, ps, "LOOKING_SECS", ps.LOOKING_SECS)
        ps.LOOKING_SECS = 0
        self.step("10:00", "code started", str(self.worktree()))
        self.assertEqual(self.saved(), [(None, None, None)])


class Fill(Case):
    def setUp(self):
        super().setUp()
        self.server = fake.Notion()
        t = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        was = tt.API, tt._token, tt._sleep
        self.addCleanup(lambda: (setattr(tt, "API", was[0]), setattr(tt, "_token", was[1]), setattr(tt, "_sleep", was[2])))
        tt.API, tt._token, tt._sleep = f"http://127.0.0.1:{self.server.server_port}", fake.TOKEN, lambda s: None
        names = {**tt.mapped(self.tracker), **tt.statistics_names(self.tracker)}
        self.names = {f: n for f, n in names.items() if n != tt.BODY}
        self.roadmap = self.server.add_db("Roadmap", {"Entry": {"title": {}}})
        self.entry = self.server.add_row(self.roadmap, "Settings", field="Entry")
        self.tasks = self.server.add_db("Tasks", {
            **{n: tt.new_property(self.tracker, f) for f, n in self.names.items()},
            "Waiting on": {"people": {}}, "Rank": {"number": {}}, "Ready": {"select": {}}, "Roadmap": {"relation": {}}})
        self.tracker["notion"]["database_id"] = self.tasks
        self.save()
        self.do("create")
        self.path = self.claims / "process-statistics" / f"{self.tasks}.sqlite3"

    def ticket(self, code, **values):
        row = self.server.add_row(self.tasks, code)
        self.server.fill(self.server.rows[row], values)
        return row

    def on(self, row, field):
        return ps.in_notion(self.server.rows[row]["properties"][self.names[field]])

    def fill(self, *argv, code=0):
        self.server.requests.clear()
        return self.do("fill", *argv, code=code)

    def writes(self):
        return [p.rsplit("/", 1)[1] for m, p in self.server.writes if m == "PATCH"]

    def built(self, code="7F3", name="a", hours=3):
        self.steps(self.folder(name, code), "10:00 code started", f"{10 + hours}:00 code ready", f"{10 + hours}:30 code accepted")

    def test_the_nightly_run_finds_out_who_recorded(self):
        self.built()
        self.log_of(ENGINEER, {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "step.sh record code-started --in a"}}, when=at("10:00"))
        self.fill()
        self.assertEqual(self.rows("SELECT recorded_by_subagent_id FROM steps"), [(ENGINEER,), (None,), (None,)])

    def test_the_copy_holds_what_the_ticket_says(self):
        self.ticket("7F3", **{
            "Short description": {"rich_text": [{"text": {"content": "Dark mode"}}]}, "Status": {"select": {"name": "merged"}},
            "Target version": {"select": {"name": "2.7"}}, "Owner": {"select": {"name": "Ada"}}, "Waiting on": {"people": [{"id": "u", "name": "Grace Example"}]},
            "Rank": {"number": 4}, "Ready": {"select": {"name": "1 Built"}}, "Effort": {"select": {"name": "low"}},
            "Merged at": {"date": {"start": "2027-01-12"}}, "Request link": {"url": "https://acme.example/1"},
            "Request wording": {"rich_text": [{"text": {"content": WORDS}}]}, "Roadmap": {"relation": [{"id": self.entry}]}})
        self.time = at("02:00", 12)
        self.fill()
        db = self.db()
        row = dict(db.execute("SELECT * FROM tickets").fetchone())
        del row["notion_page_id"]
        self.assertEqual({k: v for k, v in row.items() if v is not None}, {
            "code": "7F3", "name": "Dark mode", "status": "merged", "version": "2.7", "owner": "Ada", "blocked": "Grace Example", "rank": 4.0,
            "readiness": "1 Built", "effort": "low", "merged_at": "2027-01-12", "request_link": "https://acme.example/1",
            "request_wording": WORDS, "product_roadmap": "Settings", "copied_at": "2027-01-12 02:00:00"})
        self.do("show", "7F3")      # do() asserts of every output that the words are not in it

    def test_a_dry_run_writes_nothing_and_apply_writes_only_what_was_recorded(self):
        others = [self.ticket(f"7B{n}") for n in range(1, 8)]
        mine = self.ticket("7F3")
        self.built()
        out = self.fill()
        self.assertIn("WOULD WRITE 7F3", out)
        self.assertEqual(self.server.writes, [])
        out = self.fill("--apply")
        self.assertEqual(self.writes(), [mine])
        self.assertEqual((self.on(mine, "implementation_hours"), self.on(mine, "code_review_hours"), self.on(mine, "code_review_rounds")),
                         (3.0, 0.5, 1))
        self.assertIsNone(self.on(mine, "plan_review_hours"))
        self.assertIn("Nothing recorded for: plan writing, plan review, tests, questions.", self.on(mine, "measurement_notes"))
        self.assertEqual(self.on(others[0], "measurement_notes"), "")
        self.fill("--apply")
        self.assertEqual(self.server.writes, [], "a second run writes nothing")

    def test_only_the_statistics_fields_are_ever_named_in_a_write(self):
        row = self.ticket("7F3", Status={"select": {"name": "merged"}})
        self.built()
        sent, real = [], tt.call
        self.addCleanup(setattr, tt, "call", real)
        tt.call = lambda method, path, body=None: (sent.append(body) if method == "PATCH" else None, real(method, path, body))[1]
        self.db().execute("INSERT INTO tickets (notion_page_id, code, status) VALUES (?, '7F3', 'changed here by mistake')", (row,))
        self.fill("--apply")
        self.assertTrue(sent)
        self.assertLessEqual({n for b in sent for n in b["properties"]}, set(fake.MEASURED.values()))
        self.assertEqual(self.rows("SELECT status FROM tickets"), [("merged",)], "the tracker stays the original")

    def test_a_long_line_of_steps_is_split_between_two_steps_and_the_merge_has_its_day(self):
        self.ticket("7F3", **{"Merged at": {"date": {"start": "2027-01-12"}}})
        d = self.folder("a")
        self.steps(d, "00:00 code started")
        for n in range(30):
            self.step(at("00:20") + timedelta(minutes=40 * n), "code ready", d)
            self.step(at("00:40") + timedelta(minutes=40 * n), "code declined", d)
        self.fill("--apply")
        row = next(r for r in self.server.rows.values() if "Steps in order" in r["properties"])
        parts = [x["plain_text"] for x in row["properties"]["Steps in order"]["rich_text"]]
        whole = "".join(parts)
        self.assertEqual(whole, self.of()["steps_in_order"])
        steps, merge = whole.split("\n")
        self.assertEqual((len(steps.split(" - ")), merge), (61, "merge: 2027-01-12, the time is not measured"))
        self.assertGreater(len(parts), 1)
        self.assertLessEqual(max(map(len, parts)), 2000)
        self.assertTrue(all(x.endswith((" - ", "\n")) for x in parts[:-1]), parts)
        self.fill("--apply")
        self.assertEqual(self.writes(), [], "what was read back is what was written")

    def test_a_ticket_whose_work_began_before_it_was_recorded_gets_no_numbers(self):
        for code in ("7F3", "7F4", "7F5", "7F6"):
            self.ticket(code)
        self.steps(self.folder("a"), "10:00 code ready", "10:30 code declined", "10:31 code started", "11:00 code ready", "11:30 code accepted")
        wrong = self.folder("b", "7F4")
        self.steps(wrong, "09:50 code ready")
        self.do("record", "withdraw", "--step", self.rows("SELECT max(step_id) FROM steps")[0][0], "--reason", "typed in the wrong folder")
        self.steps(wrong, "10:00 plan started", "10:30 plan ready", "11:00 plan accepted")
        self.run_of_test(self.folder("c", "7F5"), "10:00", "10:00", "10:30")
        d = self.folder("d", "7F6")
        self.run_of_test(d, "09:00", "09:00", "09:30", n=2)      # the line stood there, so a check before the start is no older work
        self.steps(d, "10:00 code started", "11:00 code ready")
        self.assertIn("2 tickets have numbers. No numbers, because their first saved step is not a start: 7F3, 7F5", self.fill("--apply"))
        have = {c: self.on(next(p for p, r in self.server.rows.items() if "Code" in r["properties"] and ps.plain(r["properties"]["Code"], None) == c),
                           "measurement_notes") for c in ("7F3", "7F4", "7F5", "7F6")}
        self.assertEqual([c for c, v in have.items() if v], ["7F4", "7F6"])
        self.assertEqual(self.rows("SELECT ticket_code FROM ticket_statistics WHERE steps_in_order IS NOT NULL OR implementation_hours IS NOT NULL "
                                   "OR measurement_notes IS NOT NULL ORDER BY 1"), [("7F4",), ("7F6",)])
        said = self.do("show", "7F3")       # what was recorded can still be read
        self.assertIn("implementation hours: 0.50", said)
        self.assertIn("None of this goes to the tracker", said)
        self.assertNotIn("None of this", self.do("show", "7F4"))
        # A second folder that does begin with a start changes nothing: the ticket's first saved step stays what it is.
        self.steps(self.folder("e"), "12:00 code started", "13:00 code ready")
        self.assertIn("not a start: 7F3, 7F5", self.fill())

    def test_nothing_is_emptied_or_made_smaller(self):
        rows = {c: self.ticket(c) for c in ("7F3", "7F4", "7F5")}
        for c in rows:
            self.built(c, f"w{c}")
        self.fill("--apply")
        before = json.dumps([self.server.rows[r]["properties"] for r in rows.values()])
        for how in ("empty", "older"):
            with self.subTest(how):
                self.do("create", "--from", next((self.agents / "ada/state/process-statistics").glob("*.sqlite3")))
                self.db().execute("DELETE FROM steps" + (" WHERE step = 'code accepted'" if how == "older" else ""))
                if how == "empty":
                    self.db().execute("DELETE FROM assignment_tickets")
                    self.db().execute("DELETE FROM ticket_statistics")
                out = self.fill("--apply")
                self.assertEqual(self.server.writes, [])
                self.assertEqual(json.dumps([self.server.rows[r]["properties"] for r in rows.values()]), before)
                for c in rows:
                    self.assertIn(f"{c} was left alone: ", out)
        self.assertIn("Code review hours would become empty", out)
        self.fill("--apply", "--accept-smaller", "7F3", "7F4")
        self.assertEqual(sorted(self.writes()), sorted([rows["7F3"], rows["7F4"]]))
        self.assertIsNone(self.on(rows["7F3"], "code_review_hours"))
        self.assertEqual(self.on(rows["7F5"], "code_review_hours"), 0.5)

    def test_a_model_or_a_kind_of_test_is_not_lost_either(self):
        for have, want, said in (
                (["a", "b"], ["a"], "lose b"), (["a"], ["a", "b"], None), ([], ["a"], None), (["a"], [], "become empty"),
                ("e2e: 1.00 h in queue, 2.00 h running\nlint: 0.10 h in queue, 0.20 h running", "e2e: 9.00 h in queue, 9.00 h running", "lose hours of lint"),
                ("e2e: 1.00 h in queue, 2.00 h running", "e2e: 1.00 h in queue, 1.99 h running", "lose hours of e2e"),
                ("e2e: 1.00 h in queue, 2.00 h running", "e2e: 1.00 h in queue, 2.10 h running, shared with 7F4\nlint: 0.10 h in queue, 0.20 h running", None),
                ("planning 1h - review (open since 2027-01-11 11:00 UTC)", "planning 1h - review 5m", None), (2.5, 2.0, "go from 2.5 to 2"), (2.0, 2.5, None)):
            with self.subTest(have=have, want=want):
                self.assertEqual(ps.loss(have, want), said)
        row = self.ticket("7F3")
        self.built()
        self.db().executemany("INSERT INTO engagements VALUES ('ada/a', 'ada', ?, ?, 'high')", [(ENGINEER, "example-model-5"), (SECOND, "example-model-4")])
        self.fill("--apply")
        self.assertEqual(self.on(row, "engineer_models"), ["example-model-4", "example-model-5"])
        self.db().execute("DELETE FROM engagements WHERE subagent_id = ?", (SECOND,))
        self.assertIn("7F3 was left alone: Engineer models would lose example-model-4", self.fill("--apply"))
        self.assertEqual(self.server.writes, [])

    def test_a_step_is_saved_while_the_sums_are_worked_out(self):
        self.ticket("7F3")
        self.built()
        was, tried = ps.statistics, []

        def meanwhile(*a):
            other = ps.connect(self.path)
            other.execute("PRAGMA busy_timeout = 50")
            with ps.writing(other):
                other.execute("INSERT INTO steps (assignment, step, happened_at) VALUES ('b', 'code started', '2027-01-11 15:00:00')")
            other.close()
            tried.append(1)
            return was(*a)
        self.addCleanup(setattr, ps, "statistics", was)
        ps.statistics = meanwhile
        self.fill("--apply")
        self.assertEqual((tried, self.rows("SELECT count(*) FROM steps WHERE assignment = 'b'")), ([1], [(1,)]))
        self.assertEqual(self.rows("SELECT implementation_hours FROM ticket_statistics"), [(3.0,)])

    def test_a_ticket_whose_work_moved_away_can_be_let_go(self):
        old, new = self.ticket("7F3"), self.ticket("7B12")
        self.steps(self.folder("a"), "10:00 code started", "13:00 code ready")
        self.fill("--apply")
        self.steps(self.folder("a", "7B12"), "15:00 code started")
        self.assertIn("7F3 was left alone", self.fill("--apply"))
        self.assertEqual(self.writes(), [new])
        self.fill("--apply", "--accept-smaller", "7F3")
        self.assertEqual((self.on(old, "implementation_hours"), self.on(old, "tests_by_phase")), (None, ""))
        self.assertNotIn("7F3", self.fill("--apply"))
        self.assertEqual(self.server.writes, [])

    def test_the_notes_are_never_empty_when_the_last_gap_closes(self):
        row, d = self.ticket("7F3"), self.folder("a")
        self.steps(d, "10:00 plan started", "11:00 plan ready", "12:00 plan ready", "13:00 plan accepted")
        self.fill("--apply")
        self.assertIn("missing", self.on(row, "measurement_notes"))
        self.do("record", "withdraw", "--step", 3, "--reason", "twice")
        self.time = at("14:00")
        self.fill("--apply", "--accept-smaller", "7F3")
        self.assertTrue(self.on(row, "measurement_notes").startswith("Measured over 1 assignment."))
        self.assertNotIn("missing", self.on(row, "measurement_notes"))
        self.assertEqual(self.on(row, "tests_by_phase"), "Not counted: tests on other machines (iOS, CI).")

    def test_the_copy_is_all_or_nothing(self):
        rows = [self.ticket(f"7F{n}") for n in range(1, 6)]
        self.fill()
        before = self.rows("SELECT * FROM tickets ORDER BY 1")
        self.server.fill(self.server.rows[rows[0]], {"Status": {"select": {"name": "merged"}}})
        seen = []

        def cut():
            seen.append(1)
            return (500, {"message": "cut short"}, {}) if len(seen) == 3 else None
        self.server.on["POST /v1/data_sources"] = cut
        self.time = at("23:00")
        self.fill("--apply", code=3)
        self.assertEqual(self.rows("SELECT * FROM tickets ORDER BY 1"), before)

    def test_a_changed_code_takes_its_rows_along_and_two_swapped_codes_stay_apart(self):
        a, b = self.ticket("7F3"), self.ticket("7F4")
        self.built("7F3", "a", 3)
        self.built("7F4", "b", 5)
        self.fill("--apply")
        for row, code in ((a, "7F4"), (b, "7F3")):
            self.server.fill(self.server.rows[row], {"Code": {"title": [{"text": {"content": code}}]}})
        out = self.fill("--apply")
        self.assertIn("7F3 is now 7F4", out)
        self.assertEqual(self.server.writes, [], "the hours stayed with their tickets, so there is nothing to write")
        self.assertEqual(self.rows("SELECT ticket_code FROM assignment_tickets ORDER BY assignment"), [("7F4",), ("7F3",)])

    def test_what_is_gone_or_renamed_keeps_its_last_values_and_is_listed(self):
        row = self.ticket("7F3", Ready={"select": {"name": "1 Built"}})
        self.ticket("7F4")
        self.fill()
        props = self.server.dbs[self.tasks]["source"]["properties"]
        props["Readiness now"] = {**props.pop("Ready"), "name": "Readiness now"}
        self.server.rows[row]["properties"].pop("Ready")
        del self.server.rows[list(self.server.rows)[-1]]
        out = self.fill()
        self.assertIn("the tracker has no field 'Ready' any more", out)
        self.assertNotIn("'Ready' keeps", out, "said once, and not for every ticket")
        self.assertIn("7F4 is no longer in the tracker", out)
        self.assertEqual(self.rows("SELECT code, readiness FROM tickets ORDER BY 1"), [("7F3", "1 Built"), ("7F4", None)])

    def test_a_ticket_made_anew_under_the_same_code_is_the_same_ticket(self):
        old = self.ticket("7F3")
        self.fill()
        del self.server.rows[old]
        new = self.ticket("7F3")
        self.assertNotIn("no longer", self.fill())
        self.assertEqual(self.rows("SELECT notion_page_id FROM tickets"), [(new,)])

    def test_a_linked_page_that_is_not_shared_costs_only_its_own_title(self):
        self.ticket("7F3", Roadmap={"relation": [{"id": "not-shared"}]})
        out = self.fill()
        self.assertIn("'Roadmap' keeps its last value", out)
        self.assertEqual(self.rows("SELECT code, product_roadmap FROM tickets"), [("7F3", None)])

    def test_a_list_of_links_that_notion_cut_short_is_not_copied(self):
        row = self.ticket("7F3", Roadmap={"relation": [{"id": self.entry}]})
        self.fill()
        have = self.rows("SELECT product_roadmap FROM tickets")
        self.assertTrue(have[0][0])
        self.server.rows[row]["properties"]["Roadmap"] = {"type": "relation", "relation": [], "has_more": True}
        self.assertIn("'Roadmap' keeps its last value on " + row + ": it links to more pages than Notion returns", self.fill())
        self.assertEqual(self.rows("SELECT product_roadmap FROM tickets"), have)

    def test_a_code_that_two_tickets_have_or_none_has_is_listed_and_not_written(self):
        self.ticket("7F3")
        self.ticket("7f3")
        self.built()
        self.built("9F9", "b")
        out = self.fill("--apply")
        self.assertIn("7F3: 2 tickets have this code", out)
        self.assertIn("9F9: the tracker does not know this code", out)
        self.assertEqual(self.server.writes, [])

    def test_a_field_that_is_named_twice_or_missing_stops_it_before_the_first_write(self):
        self.ticket("7F3")
        self.built()
        self.cfg["copied_fields"]["rank"] = "Plan review rounds"
        self.save()
        self.assertIn("it would be written over", self.fill("--apply", code=2))
        self.assertEqual(self.server.requests, [])
        self.cfg["copied_fields"]["rank"] = "Rank"
        self.save()
        props = self.server.dbs[self.tasks]["source"]["properties"]
        kept = props.pop("Plan review hours")
        self.assertIn("has no field 'Plan review hours'", self.fill("--apply", code=1))
        props["Plan review hours"] = {**kept, "type": "rich_text", "rich_text": {}}
        self.assertIn("is a rich_text field, not number", self.fill("--apply", code=1))
        self.assertEqual(self.server.writes, [])

    def test_one_ticket_the_tracker_turns_away_does_not_stop_the_others(self):
        first, second = self.ticket("7F3"), self.ticket("7F4")
        self.built("7F3", "a")
        self.built("7F4", "b")
        self.server.on[f"PATCH /v1/pages/{first}"] = lambda: (400, {"message": "no"}, {})
        self.assertIn("7F3 was not written", self.fill("--apply"))
        self.assertEqual(self.on(second, "implementation_hours"), 3.0)

    def test_seven_backups_and_a_damaged_database_never_replaces_one(self):
        self.ticket("7F3")
        self.built()
        home = self.agents / "ada/state/process-statistics"
        for day in range(11, 19):
            self.time = at("02:00", day)
            self.fill("--apply")
        self.assertEqual(sorted(p.name for p in home.iterdir()), sorted(f"{d}.sqlite3" for d in ps.DAYS))
        good = (home / "monday.sqlite3").read_bytes()
        self.assertEqual(sqlite3.connect(home / "monday.sqlite3").execute("SELECT count(*) FROM steps").fetchone(), (3,))
        db = self.db()
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        size = os.path.getsize(self.path)
        with open(self.path, "r+b") as f:
            f.seek(4096 * 2)
            f.write(b"\xff" * (size - 4096 * 2))
        self.time = at("02:00", 18)
        self.fill("--apply", code=3)
        self.assertEqual((home / "monday.sqlite3").read_bytes(), good)
        self.assertEqual(self.server.requests, [])

    def test_the_morning_list_names_the_agent_and_what_is_missing(self):
        self.ticket("7F3", **{"Merged at": {"date": {"start": "2027-01-12"}}, "Owner": {"select": {"name": "Ada"}}})
        # Both had begun before anything was recorded: one has no steps at all, of the other the end was seen.
        self.ticket("7F4", **{"Merged at": {"date": {"start": "2027-01-12"}}})
        self.ticket("7F6", **{"Merged at": {"date": {"start": "2027-01-12"}}})
        self.steps(self.folder("a"), "10:00 code started")
        self.steps(self.folder("b", None), "10:00 plan started")
        self.steps(self.folder("late", "7F6"), "10:00 code ready", "10:10 code declined", "10:20 code ready")
        self.steps(self.folder("done", "7F9"), "10:00 code ready", "10:30 code accepted", "10:40 plan accepted")
        self.steps(self.folder("before", None), "10:00 code ready", "10:10 code accepted")
        self.do("record", "question", "--in", self.folder("a"), "--person", PERSON, "--message", message(at("10:00")))
        self.time = at("12:00", 12)
        self.run_of_test(str(self.tmp), "20:00", "20:10", "20:20")
        self.run_of_test(self.folder("other", None), "20:00", "20:10", "20:20", n=2)
        early = self.fill()
        self.assertNotIn("open since", early, "the control: two days are not three")
        self.assertIn("FORGOTTEN ada: ada/b has steps and no ticket: if its work is new, add `tickets:`", early)
        self.time = at("12:00", 15)
        out = self.fill()
        for line in ("ada: ada/a (7F3): implementation open since 2027-01-11 10:00 UTC", "ada: ada/b (no ticket): plan writing open since",
                     "ada: question 1 (ada/a (7F3)) open since", "Ada: 7F3 was merged on 2027-01-12 with no accepted code recorded"):
            self.assertIn(f"FORGOTTEN {line}", out)
        self.assertNotIn("b has steps and no ticket", out, "nobody is asked about it for ever")
        for said in (early, out):       # nothing asks anybody to put work from before on a ticket
            for quiet in ("7F4", "before", "other", "test runs", "7F6 was merged", "accepted code recorded for"):
                self.assertNotIn(quiet, "\n".join(x for x in said.splitlines() if x.startswith("FORGOTTEN")))
        self.assertNotIn("done", out, "a start that only follows from an accepted plan is not open")

    def test_without_names_in_the_tracker_the_numbers_stay_here(self):
        del self.tracker["statistics_fields"]
        self.save()
        self.ticket("7F3")
        self.built()
        self.assertIn("the numbers stay in the database", self.fill("--apply"))
        self.assertEqual(self.server.writes, [])
        self.assertEqual(self.rows("SELECT implementation_hours FROM ticket_statistics"), [(3.0,)])


class Install(Case):
    def check(self):
        out, was = io.StringIO(), sys.argv
        sys.argv = [CHECK]
        try:
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as e:
                runpy.run_path(CHECK, run_name="__main__")
        finally:
            sys.argv = was
        self.assertEqual(out.getvalue().count("\n"), 1, out.getvalue())
        return e.exception.code, out.getvalue().strip()

    def test_the_check_tells_installed_from_broken_from_absent(self):
        self.assertEqual(self.check()[0], 0, self.check()[1])
        self.assertIn("were NOT read", self.check()[1])
        for change, says in ((lambda c: c.update(report_after_days=0), "report_after_days"),
                             (lambda c: c["test_phases"].append({"pattern": "(", "phase": "x"}), "test_phases entry 3"),
                             (lambda c: c["copied_fields"].update(rank="Measurement notes"), "written over"),
                             (lambda c: c.update(lines_of_code={"long_lived_branches": []}), "lines_of_code.long_lived_branches"),
                             (lambda c: c.pop("test_phases"), "test_phases is missing")):
            was = json.loads(json.dumps(self.cfg))
            change(self.cfg)
            self.save()
            code, line = self.check()
            self.assertEqual(code, 1)
            self.assertIn(says, line)
            self.cfg = was
        self.save()
        self.path.unlink()
        code, line = self.check()
        self.assertEqual(code, 2)
        self.assertIn("no database", line)
        (self.install / ".claude/skills/process-statistics/config.json").unlink()
        self.assertEqual(self.check()[0], 2)

    def test_the_example_config_is_whole(self):
        example = _testkit.read_json(HERE / "config.example.json")
        self.assertEqual(ps.config_findings(example, self.tracker), [])


if __name__ == "__main__":
    unittest.main()

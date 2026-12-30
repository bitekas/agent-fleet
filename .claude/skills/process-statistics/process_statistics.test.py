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
import hashlib
import importlib.util
import io
import itertools
import json
import os
import plistlib
import re
import runpy
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(os.path.realpath(__file__)).parent
sys.path.insert(0, str(HERE))
import process_statistics as ps  # noqa: E402
import store  # noqa: E402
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


def connect(path, mode="rw"):
    """The store on this file, with SQL for the cases that look into it by themselves."""
    db = store.connect(path, mode)
    raw = db.database.db
    db.execute, db.executemany, db.executescript = raw.execute, raw.executemany, raw.executescript
    return db


def at(text, day=11):
    """10:30 or 10:00:05 on Monday 2027-01-11."""
    return datetime.fromisoformat(f"2027-01-{day:02}T{text}").replace(tzinfo=timezone.utc)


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

    def working_hours(self, *rows):
        """The table that /availability reads, with these people, and its script on a clock that is never too late."""
        context = self.install / ".claude/skills/availability"
        self.table, absences = self.tmp / "hours.md", self.tmp / "absences.json"
        self.table.write_text("| Person | Chat ids | Time zone | Days | Hours |\n|---|---|---|---|---|\n" + "".join(f"| {r} |\n" for r in rows))
        _testkit.write_json(absences, {"absences": []})
        _testkit.write_json(context / "config.json", {
            "hours": {"file": str(self.table)}, "absences": {"file": str(absences), "writer": "ada"},
            "default_hours": {"time_zone": "UTC", "days": "mon-fri", "hours": "09:00-17:00"},
            "announcements": {"address": "slack:channel:CEXAMPLEOFF"}})
        wrapper = self.tmp / "availability_at.py"
        wrapper.write_text(AVAILABLE % (str(ps.AVAILABILITY), at("00:00", 20).isoformat()))
        self.addCleanup(setattr, ps, "AVAILABILITY", ps.AVAILABILITY)
        ps.AVAILABILITY = wrapper

    def step(self, when, step, folder, *more):
        """`step("10:00", "plan received", folder)` as the command says it."""
        self.time = at(when) if isinstance(when, str) else when
        subject, what = step.rsplit(" ", 1)
        named = f"{subject.replace(' ', '-')}-{'ready' if what == 'received' else what}"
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

    def repository(self):
        """The worktree of ada/dark-mode, whose lines count, cut from a branch that is on the server."""
        self.cfg["lines_of_code"] = {"long_lived_branches": ["origin/main", "origin/release"], "tests": ["(^|/)tests/"],
                                     "not_counted": ["\\.generated\\."]}
        self.save()
        self.d, self.main = self.worktree(), self.agents / "ada" / "main"
        self.origin("main")
        return self.d

    def origin(self, branch, commit="main"):
        self.git(self.main, "update-ref", f"refs/remotes/origin/{branch}", self.git(self.main, "rev-parse", commit))

    def write(self, name, lines, folder=None, commit=True):
        """A file with so many lines, each its own."""
        f = (folder or self.d) / name
        f.parent.mkdir(exist_ok=True)
        f.write_text("".join(f"{name} {n}\n" for n in range(lines)))
        if commit:
            self.git(folder or self.d, "add", "--", name)
            self.git(folder or self.d, "commit", "-q", "-m", name)

    def answer(self, subagent, when, number, *, agent="ada", session="session-1", parent=None, n=[0], id=None, lines=1, model=None):
        """One answer in a subagent's log that used `number` tokens of each kind, or 1, 10, 100 and 1000 times it."""
        folder = self.agents / agent / ".claude/projects/p" / session / "subagents"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"agent-{subagent}.meta.json").write_text(json.dumps({"agentType": "engineer", **({"parentAgentId": parent} if parent else {})}))
        os.utime(folder / f"agent-{subagent}.meta.json", (at(when).timestamp(),) * 2)
        n[0] += 1
        with (folder / f"agent-{subagent}.jsonl").open("a") as f:
            for _ in range(lines):
                f.write(json.dumps({"type": "assistant", "timestamp": f"2027-01-11T{when}:30.500Z", "message": {
                    "id": id or f"msg_{n[0]}", "content": [{"type": "text", "text": "private talk"}], **({"model": model} if model else {}),
                    "usage": {"input_tokens": number, "cache_creation_input_tokens": number * 10, "cache_read_input_tokens": number * 100,
                              "output_tokens": number * 1000, "service_tier": "standard"}}}) + "\n")
        return folder / f"agent-{subagent}.jsonl"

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
        db = connect(self.path)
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
        every = [f"{c} {s}" for c in ps.CLOCKS for s in ps.STEPS] + [f"{p} {s}" for p in ps.PIECES for s in ("started", "ready")]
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
        self.run_of_test(d, "11:00", "11:30", "12:00")      # nobody sees a test's answer, so it moves nothing and is for nobody
        self.assertEqual(self.rows("SELECT * FROM assignment_tickets"), [("ada/a", "7F3")])
        said = self.steps(d, "13:00 code accepted")
        self.assertIn("3 steps, runs and questions moved from 7F3 to 7B12", said)
        self.assertIsNone(self.of("7F3")["measurement_notes"])
        self.assertEqual(self.hours("implementation_hours", "test_queue_hours", code="7B12"), (2.00, 0.50))
        shutil.rmtree(d)
        self.steps(d, "14:00 code started")
        self.assertEqual(self.rows("SELECT * FROM assignment_tickets"), [("ada/a", "7B12")], "the folder is gone, the ticket stays")

    def test_a_line_added_to_a_folder_with_older_records_gives_no_ticket(self):
        d = self.folder("before", tickets=None)
        self.run_of_test(d, "09:00", "09:00", "09:10")
        self.folder("before")
        said = self.steps(d, "10:00 code started")
        self.assertIn("before (no ticket)", said)
        self.assertIn("A test ran in this folder before its first step, so it counts for no ticket", said)
        self.assertNotIn("add a line", said)
        self.run_of_test(d, "10:10", "10:10", "10:20", n=2)
        self.assertEqual(self.rows("SELECT * FROM assignment_tickets"), [])
        self.assertNotIn("add `tickets:`", "".join(ps.forgotten(self.db(), self.cfg)))
        self.assertIn("make a new folder for it", said)
        # The control: the same line, late, in a folder whose first record is a start.
        d = self.folder("new", tickets=None)
        self.steps(d, "10:00 code started")
        self.run_of_test(d, "10:00", "10:00", "10:20", n=3)
        self.assertIn("new has steps and no ticket: if its work is new, add `tickets:`", "".join(ps.forgotten(self.db(), self.cfg)))
        self.folder("new", "7F4")
        self.steps(d, "11:00 code ready")
        self.assertEqual(self.hours("implementation_hours", "test_running_hours", code="7F4"), (1.00, 0.33))

    USED = "This folder name was already used for {}. Please make a new folder."

    def refused(self, when, step, folder, *tickets):
        """The step is an error that names these tickets, and nothing at all was saved."""
        before = [self.rows(f"SELECT * FROM {table}") for table in store.TABLES]
        self.time = at(when)
        said = self.do("record", step, "--in", folder, code=2)
        self.assertIn(self.USED.format(", ".join(tickets) or "other work"), said)
        self.assertEqual([self.rows(f"SELECT * FROM {table}") for table in store.TABLES], before)

    def test_a_folder_name_is_for_one_work_whichever_agent_used_it(self):
        ada, ben = self.folder("dark-mode", "7F1"), self.folder("dark-mode", "7F2", agent="ben")
        self.steps(ada, "10:00 plan started")
        self.be("ben")
        self.refused("10:30", "plan-started", ben, "7F1")
        self.refused("10:30", "code-started", ben, "7F1")
        self.time = at("10:30")
        self.do("record", "code-started", "--in", self.folder("light-mode", "7F2", agent="ben"), "--in", ben, code=2)
        self.assertEqual(self.rows("SELECT assignment FROM steps"), [("ada/dark-mode",)], "one refused folder stops the whole command")
        self.run_of_test(ben, "11:00", "11:00", "11:15")        # the engineer goes on with his work, and so do his tests
        self.assertEqual(self.rows("SELECT assignment, ended_at IS NOT NULL FROM test_runs"), [("ben/dark-mode", 1)])
        self.refused("11:30", "plan-started", ben, "7F1")
        # Without a folder there is no name to be used twice.
        self.do("record", "plan-started", "--ticket", "7F2")
        self.do("record", "plan-started", "--ticket", "7F2")
        self.be("ada")
        self.assertIn("round 1", self.steps(ada, "12:00 plan ready"), "the first one goes on")

    def test_the_same_agent_needs_a_new_folder_for_the_next_ticket_too(self):
        d = self.folder("a")
        self.steps(d, "10:00 plan started", "11:00 plan ready", "11:10 plan declined")
        self.folder("a", "7B12")                                # in the middle of the work
        self.refused("11:20", "plan-started", d, "7F3")
        for other in ("7F3, 7B12", "none"):
            self.folder("a", other)
            self.refused("11:20", "plan-started", d, "7F3")
        self.folder("a")                                        # the same work goes on after a "no"
        self.assertIn("plan started", self.steps(d, "11:20 plan started"))
        self.steps(d, "12:00 plan ready", "12:10 plan accepted", "12:20 code started", "13:00 code ready", "13:30 code accepted")
        self.assertIn("code started, round 1", self.steps(d, "15:00 code started"), "and after the last yes")
        self.steps(d, "15:30 code ready", "15:40 code accepted")
        self.folder("a", "7B12")                                # after a finished ticket
        self.refused("16:00", "plan-started", d, "7F3")
        self.refused("16:00", "code-ready", d, "7F3")
        self.folder("a", None)
        self.refused("16:00", "code-started", d, "7F3")
        self.folder("a", "7B12")
        self.do("record", "question", "--in", d, "--person", PERSON, "--message", message(at("16:00")), code=2)
        self.run_of_test(d, "16:00", "16:00", "16:30")          # its time is not the finished ticket's
        self.assertEqual(self.rows("SELECT assignment FROM test_runs"), [(None,)])
        self.assertEqual(self.hours("implementation_hours", "test_running_hours"), (1.17, None))
        self.folder("a", "none")                                # an errand in it neither: its hours would be the finished ticket's
        self.refused("16:40", "code-started", d, "7F3")
        self.refused("16:40", "code-ready", d, "7F3")
        self.run_of_test(d, "16:41", "16:41", "16:42")
        self.assertEqual(self.rows("SELECT assignment FROM test_runs"), [(None,)] * 2)
        self.assertEqual(self.rows("SELECT * FROM assignment_tickets"), [("ada/a", "7F3")])

    def test_a_folder_with_test_runs_and_no_ticket_is_not_used(self):
        self.run_of_test(self.folder("a", None), "09:00", "09:00", "09:30")
        self.be("ben")
        d = self.folder("a", "7F2", agent="ben")
        self.assertIn("ben/a (7F2): code started", self.steps(d, "10:00 code started"))
        self.be("ada")
        self.run_of_test(self.folder("b", "7F4"), "09:00", "09:00", "09:30")       # with its ticket it is, for everybody else
        self.assertIn("ada/b (7F4)", self.steps(self.folder("b", "7F4"), "10:00 code started"))
        self.run_of_test(self.folder("c", "7F5"), "09:00", "09:00", "09:30")
        self.be("ben")
        self.refused("10:00", "code-started", self.folder("c", "7F5", agent="ben"), "7F5")

    def test_a_withdrawn_step_does_not_use_a_name(self):
        self.steps(self.folder("a", None), "10:00 plan started")
        self.do("record", "withdraw", "--step", 1, "--reason", "wrong folder")
        self.be("ben")
        self.assertIn("ben/a (7F2)", self.steps(self.folder("a", "7F2", agent="ben"), "11:00 plan started"))

    def test_a_folder_gets_its_forgotten_ticket_with_the_start_said_again(self):
        d = self.folder("a", None)
        self.assertIn("add a line like", self.steps(d, "10:00 plan started"))
        self.folder("a")
        self.assertIn("ada/a (7F3)", self.steps(d, "10:05 plan started"))
        self.folder("b", None)
        d = self.folder("b", None)
        self.steps(d, "10:00 code started", "11:00 code ready", "11:30 code accepted")
        self.folder("b", "7F4")
        self.refused("12:00", "code-started", d)

    def test_rows_from_before_this_rule_stay_and_their_work_goes_on(self):
        ada, ben = self.folder("tests", "7F1"), self.folder("tests", "7F2", agent="ben")
        self.db().executescript("INSERT INTO steps (assignment, step, happened_at, agent) VALUES ('ada/tests', 'code started', '2027-01-11 10:00:00', 'ada'), "
                                "('ben/tests', 'code started', '2027-01-11 10:30:00', 'ben');"
                                "INSERT INTO assignment_tickets VALUES ('ada/tests', '7F1'), ('ben/tests', '7F2')")
        self.be("ada")      # the expert of both works for ada: the folder says whose work it is, not who records
        self.assertIn("ben/tests (7F2): code received", self.steps(ben, "11:00 code received"))
        self.assertIn("ben/tests (7F2): code started", self.steps(ben, "11:10 code declined", "11:15 code started"))
        self.steps(ada, "12:00 code ready")
        self.run_of_test(ben, "11:00", "11:00", "11:15")
        self.assertEqual(self.rows("SELECT * FROM assignment_tickets ORDER BY 1"), [("ada/tests", "7F1"), ("ben/tests", "7F2")])
        self.assertEqual((self.hours("implementation_hours", "test_running_hours", code="7F1"), self.hours("test_running_hours", code="7F2")),
                         ((2.00, None), (0.25,)))
        self.be("cy")
        self.refused("12:00", "code-started", self.folder("tests", "7F4", agent="cy"), "7F1")
        self.be("ada")
        shutil.rmtree(ben)
        self.assertIn("ben/tests (7F2): code accepted", self.steps(ben, "13:00 code accepted"), "a folder that is gone is still its agent's")

    def test_an_errand_is_saved_and_counts_for_no_ticket(self):
        self.steps(self.folder("b", "7F3"), "09:00 code started", "10:00 code ready", "10:10 code accepted")
        before = self.of()
        d = self.folder("a", "none")
        for step in ("10:00 code started", "11:10 code ready", "11:20 security review started"):
            said = self.steps(d, step)
            self.assertRegex(said, r"^ada/a \(no ticket\): (code|security)")
            self.assertEqual(("counts for none" in said, "names the folder it reviews" in said, "add a line" in said), ("code" in step, "review" in step, False), said)
        self.assertIn("ada/a (no ticket): question 1, asked", self.do("record", "question", "--in", d, "--agent", "ada"))
        self.run_of_test(d, "10:00", "10:30", "11:00")
        self.assertEqual(self.rows("SELECT assignment, step FROM steps WHERE assignment = 'ada/a'"), [("ada/a", s) for s in ("code started", "code ready", "security review started")])
        self.assertEqual(self.rows("SELECT assignment, ended_at FROM test_runs") + self.rows("SELECT assignment FROM questions"), [("ada/a", "2027-01-11 11:00:00"), ("ada/a",)])
        self.assertEqual((self.rows("SELECT * FROM assignment_tickets"), self.rows("SELECT * FROM folder_tickets")), ([("ada/b", "7F3")], [("ada/a", "")]))
        self.assertEqual(self.of(), before)

    def test_an_errand_that_becomes_a_ticket(self):
        """With its start it takes everything along. Where a test ran before the start, the ticket would begin with that."""
        for name, first, answer in (("a", (), "ada/a (7F4): code ready, round 1"), ("b", ("08:00", "08:00", "08:10"), "A test ran in this folder before its first step, so it counts for no ticket.")):
            d = self.folder(name, "none")
            if first:
                self.run_of_test(d, *first)
            self.steps(d, "10:00 code started")
            self.run_of_test(d, "10:10", "10:10", "10:40", n=2)
            self.folder(name, "7F4")
            said = self.steps(d, "11:00 code ready")
            self.assertIn(answer, said)
            self.assertNotIn("began before it was recorded", said)
        self.assertEqual(self.rows("SELECT * FROM assignment_tickets"), [("ada/a", "7F4")])
        self.assertEqual(self.hours("implementation_hours", "test_running_hours", code="7F4"), (1.0, 0.5))
        self.assertTrue(ps.from_the_start(self.db(), "7F4"))

    def test_what_was_said_of_a_folder_by_hand_stays(self):
        self.db().execute("INSERT INTO folder_tickets VALUES ('ada/a', '7F9')")
        self.steps(self.folder("a", "none"), "10:00 code started")
        self.assertEqual(self.rows("SELECT * FROM folder_tickets"), [("ada/a", "7F9")])

    def test_an_unread_line_loses_nothing(self):
        d = self.folder("b", "7F3 and the other one")
        said = self.steps(d, "10:00 code started")
        self.assertIn("cannot be read", said)
        self.assertIn("It is for no ticket. If its work is new", said)
        self.assertEqual(self.rows("SELECT assignment, step FROM steps"), [("ada/b", "code started")])

    def test_a_wrong_line_can_be_taken_back(self):
        for n, (now, answer) in enumerate((("none", "2 steps, runs and questions moved from 7F3 to no ticket. It is for no ticket, as the workspace.md of its folder says"),
                                           (None, "2 steps, runs and questions moved from 7F3 to no ticket. It is for no ticket."))):
            with self.subTest(now):
                d = self.folder(f"a{n}")
                self.steps(d, "10:00 code started", "11:00 code ready")
                self.folder(f"a{n}", now)
                self.assertIn(answer, self.steps(d, "11:30 code accepted"))
                self.assertEqual(self.rows("SELECT * FROM assignment_tickets"), [])
                self.assertIsNone(self.of()["measurement_notes"])
                self.folder(f"a{n}", "7F4")         # and put on the right one
                self.steps(d, "12:00 code ready")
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

    def used(self, *numbers):
        """Give the assignment's steps these (tokens, lines added, lines removed), one after the other."""
        for step, (tokens, added, removed) in enumerate(numbers, 1):
            self.db().execute("UPDATE steps SET lines_added = ?, lines_removed = ? WHERE step_id = ?", (added, removed, step))
            self.db().execute("INSERT INTO step_tokens VALUES (?, 'a1', 'engineer', 0, 0, ?, 0, NULL, NULL)", (step, tokens))

    def test_each_step_has_its_tokens_and_lines(self):
        self.steps(self.d, "10:00 plan started", "10:08 plan ready", "10:25 plan accepted", "12:25 code ready")
        self.used((3_100_000, 0, 0), (14_200_000, None, None), (40_000_000, 412, 95))
        self.assertEqual(self.line(), "planning 8m, 3.1M tokens - review 17m, 14.2M tokens - implementation 2h, 40M tokens, 412 lines added, "
                                      "95 removed - review (open since 2027-01-11 12:25 UTC)")

    def test_a_step_that_stands_there_twice_has_its_amounts_once_and_named(self):
        self.steps(self.d, "10:00 plan started", "11:00 plan ready", "11:30 code started", "12:00 plan accepted", "13:00 code ready",
                   "13:10 code accepted")
        self.run_of_test(self.d, "12:10", "12:10", "12:20")
        self.used((0, 1, 0), (999, 0, 1), (999_600, 0, 95), (0, 0, 0), (999_499, 0, 0))
        self.assertEqual(self.line(), "planning 1h, 1 line added - review 30m - review + implementation 30m, review: 999 tokens, 1 line removed - "
                                      "implementation 1h, 1M tokens, 95 lines removed (in it: e2e 10m) - review 10m, 999.5k tokens")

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
        self.assertIn("Still open: implementation. Nothing recorded for: plan writing, plan review, code review, tests, questions, lines of code, tokens.",
                      self.of()["measurement_notes"])

    def test_runs_side_by_side_are_named_once_and_hide_the_waits_beside_them(self):
        for n in (1, 2, 3):
            self.run_of_test(self.d, "10:00", f"10:{n}0", "11:00", n=n)
        self.assertEqual(self.line(), "waiting for the e2e resource 10m - e2e 50m")

    def test_nothing_recorded_has_no_line(self):
        self.assertIsNone(self.line())
        self.steps(self.d, "10:00 code accepted")
        self.assertIsNone(self.line())


class Pieces(Case):
    """A security review and tests as work of their own, how many findings there were, and a wait for another agent."""
    WORK = ("10:00 code started", "12:00 code ready", "14:00 code accepted")

    def test_a_security_review_and_tests_stand_in_the_line_and_change_no_other_number(self):
        def others(code):
            s = {k: v for k, v in self.of(code).items() if k not in ("ticket_code", "steps_in_order")}
            return {**s, "measurement_notes": re.sub(r"ada/a\d", "ada/its-folder", s["measurement_notes"])}
        self.steps(self.folder("a1", "7F1"), *self.WORK)
        self.assertEqual((others("7F1")["implementation_hours"], others("7F1")["code_review_rounds"]), (2, 1))
        for n, (more, line) in enumerate((
                (("12:20 security review started", "13:00 security review ready"), "implementation 2h - review 2h (in it: security review 40m)"),
                (("10:30 tests started", "11:00 tests ready", "12:20 security review started", "12:40 security review ready", "13:00 security review started", "13:30 security review ready"),
                 "implementation 2h (in it: writing tests 30m) - review 2h (in it: security review 50m)"),
                (("11:30 security review started", "12:30 security review ready"), "implementation 2h (in it: security review 30m) - review 2h (in it: security review 30m)"),
                (("08:00 tests started", "09:30 tests ready"), "writing tests 1h 30m - not measured 30m - implementation 2h - review 2h"),
                (("15:00 security review started", "15:30 security review ready"), "implementation 2h - review 2h - not measured 1h - security review 30m")), 2):
            with self.subTest(more):
                self.steps(self.folder(f"a{n}", f"7F{n}"), *sorted((*self.WORK, *more)))
                self.assertEqual(self.of(f"7F{n}")["steps_in_order"], line)
                self.assertEqual(others(f"7F{n}"), others("7F1"))
                self.assertTrue(ps.from_the_start(self.db(), f"7F{n}"))

    def test_the_old_commands_go_on_working_and_save_the_new_names(self):
        d = self.folder("a")
        for old, more, new in (("attack-started", (), "security review started"), ("attack-ready", ("--findings", 2), "security review ready")):
            self.assertIn(f"`record {old}` is called `record {new.replace(' ', '-')}` now.", self.do("record", old, "--in", d, *more))
            self.assertEqual(self.rows("SELECT step FROM steps ORDER BY step_id DESC LIMIT 1"), [(new,)])
        self.assertNotIn("is called", self.do("record", "security-review-started", "--in", d) + self.do("record", "code-ready", "--in", d, "--received"))
        self.do("record", "attack-ready", "--in", d, "--received", code=2)
        self.do("record", "attack-accepted", "--in", d, code=2)

    def test_an_end_without_a_start_is_saved_and_named(self):
        for n, (when, line) in enumerate((("13:00", "implementation 2h - review 2h"), ("15:00", "implementation 2h - review 2h - not measured 1h"))):
            for what, words in (("security review", "security review"), ("tests", "writing tests")):
                with self.subTest(when, what=what):
                    d, code = self.folder(f"{what[:5]}{n}", f"{n + 1}{what[:5]}"), f"{n + 1}{what[:5]}".upper()
                    for step in sorted((*self.WORK, f"{when} {what} ready")):
                        said = self.steps(d, step)
                        self.assertEqual("The start before 2027-01-11 " + when in said, what in step, said)
                    s = self.of(code)
                    self.assertEqual((s["steps_in_order"], s["implementation_hours"], s["code_review_hours"]), (line, 2, 2))
                    self.assertIn(f"{words}: the start before 2027-01-11 {when} UTC is missing.", s["measurement_notes"])

    def test_an_end_before_its_start_is_saved_and_named_and_covers_no_time(self):
        for what, words in (("security review", "security review"), ("tests", "writing tests")):
            with self.subTest(what):
                d, code = self.folder(what[:5], f"7{what[:5]}"), f"7{what[:5]}".upper()
                self.steps(d, "10:00 code started", "12:00 code ready", f"12:40 {what} started")
                self.assertIn("The end at 2027-01-11 12:20 UTC is before its start.", self.steps(d, f"12:20 {what} ready"))     # the host's clock went back
                self.steps(d, "14:00 code accepted")
                self.assertEqual(self.rows("SELECT count(*) FROM steps WHERE step = ?", f"{what} ready"), [(1,)])
                s = self.of(code)
                self.assertEqual((s["steps_in_order"], s["implementation_hours"], s["code_review_hours"]), ("implementation 2h - review 2h", 2, 2))
                self.assertIn(f"{words}: the end at 2027-01-11 12:20 UTC is before its start.", s["measurement_notes"])

    def test_one_runs_at_a_time_and_a_second_start_changes_nothing(self):
        d = self.folder("a")
        self.steps(d, "10:00 code started", "12:00 code ready", "12:20 security review started")
        s = self.of()
        self.assertEqual(s["steps_in_order"], "implementation 2h - review (open since 2027-01-11 12:00 UTC) + security review (open since 2027-01-11 12:20 UTC)")
        self.assertIn("Still open: code review, security review.", s["measurement_notes"])
        self.be("ben")
        said = self.steps(d, "12:30 security review started")
        self.assertIn("ada/a (7F3): nothing to record, security review is running since 2027-01-11 12:20 UTC.", said)
        self.assertNotIn("folder of your own", said, "a security reviewer names the folder he reviews")
        self.assertIn("ada/a (7F3): tests started, 2027-01-11 12:40 UTC (step 4).", self.steps(d, "12:40 tests started"))
        self.assertIn("ada/a (7F3): tests ready, 2027-01-11 12:50 UTC (step 5).", self.steps(d, "12:50 tests ready"))
        self.assertIn("ada/a (7F3): security review ready, 2027-01-11 13:00 UTC (step 6). How many findings", self.steps(d, "13:00 security review ready"))
        self.assertIn("ada/a: step 6 no longer counts. ".replace("ada/a", "ada/a (7F3)"), said := self.do("record", "withdraw", "--step", 6, "--reason", "too early"))
        self.assertIn("code handed over, round 1; security review is running since 2027-01-11 12:20 UTC.", said)
        # An end between two starts is taken back: it is one review, and it runs since the first of them.
        for when, what in (("13:10", "security review ready"), ("13:20", "security review started")):
            self.steps(d, f"{when} {what}")
        self.assertIn("security review is running since 2027-01-11 12:20 UTC.", self.do("record", "withdraw", "--step", 7, "--reason", "too early"))
        self.steps(d, "13:40 security review ready", "14:00 code accepted")
        self.assertIn("review 2h (in it: security review 1h 20m, writing tests 10m)", self.of()["steps_in_order"])
        for wrong in (["--received"], ["--engineer", ENGINEER]):
            self.do("record", "security-review-ready", "--in", d, *wrong, code=2)
        self.do("record", "security-review-accepted", "--in", d, code=2)

    def test_a_security_reviewer_in_his_own_folder_is_sent_to_the_one_he_reviews(self):
        d, own = self.folder("dark-mode"), self.folder("my-review", None)
        self.steps(d, "10:00 code started", "12:00 code ready")
        self.be("ben")
        for when, what, number in (("12:10", "started", 3), ("12:15", "started", 3), ("12:20", "ready", 4)):       # the second is not saved
            said = self.steps(own, f"{when} security review {what}")
            self.assertIn("It is for no ticket. A security review names the folder it reviews: where that is another one, take this back (`record withdraw "
                          f"--step {number} --reason \"wrong folder\"`) and record it there.", said)
            self.assertNotIn("add a line", said)
        for number in (4, 3):
            self.do("record", "withdraw", "--step", number, "--reason", "wrong folder")
        self.assertNotIn("no ticket", self.steps(d, "12:30 security review started", "13:00 security review ready", "14:00 code accepted"))
        self.assertEqual(self.of()["steps_in_order"], "implementation 2h - review 2h (in it: security review 30m)")
        self.assertIn("add a line like", self.steps(own, "15:00 tests started"), "tests can begin a work, so their folder may need the line")

    def test_tests_are_a_start_and_a_security_review_is_none(self):
        self.steps(self.folder("a", "7F1"), "09:00 tests started", "09:30 tests ready", "10:00 code started")
        self.steps(self.folder("b", "7F2"), "09:00 security review started", "09:30 security review ready", "10:00 code started")
        self.assertEqual([ps.from_the_start(self.db(), code) for code in ("7F1", "7F2")], [True, False])
        self.assertIn("the first saved step is not the start of a plan, of code or of its tests.", self.do("show", "7F2"))
        self.assertNotIn("None of this goes to the tracker", self.do("show", "7F1"))
        # A ticket that comes later: the security review says that the work had begun before.
        for name, what, answer in (("c", "security review", "began before it was recorded"), ("d", "tests", "(7F4)")):
            self.steps(self.folder(name, None), f"09:00 {what} started")
            self.assertIn(answer, self.steps(self.folder(name, "7F4"), f"09:10 {what} ready"))
        # Ben worked in a folder of this name. Whoever reviews ada's cannot choose another one, and whoever writes tests can.
        self.steps(self.folder("e", "7F5", agent="ben"), "09:00 code started")
        self.assertIn("(7F6): security review started", self.steps(self.folder("e", "7F6"), "09:10 security review started"))
        self.steps(self.folder("f", "7F5", agent="ben"), "09:00 code started")
        self.assertIn("already used for 7F5", self.do("record", "tests-started", "--in", self.folder("f", "7F6"), code=2))

    def test_a_folder_with_nothing_but_tests_has_no_lines_to_miss(self):
        self.steps(str(self.repository()), "10:00 code started")
        self.write("a.py", 5)
        self.steps(str(self.d), "11:00 code ready")
        self.steps(self.folder("its-tests"), "11:10 tests started", "11:30 tests ready")
        s = self.of()
        self.assertEqual(s["lines_of_code_changed"], 5)
        self.assertNotIn("Lines not known", s["measurement_notes"])
        self.assertIn("Measured over 2 assignments.", s["measurement_notes"])
        self.steps(self.folder("no-git"), "11:40 code started")
        self.assertIn("Lines not known for ada/no-git.", self.of()["measurement_notes"], "the control: work on the code without lines is named")
        self.run_of_test(self.folder("one-run"), "11:50", "11:50", "11:55")
        self.assertIn("Lines not known for ada/no-git, ada/one-run.", self.of()["measurement_notes"], "nobody said what was done there")

    def test_the_number_of_findings_belongs_to_the_one_folder_right_before_it(self):
        a, b = self.folder("a", "7F1"), self.folder("b", "7F2")
        self.log_of(ENGINEER, {"type": "text"}, when=at("09:00"))

        def found(*what, step="code-declined", code=0):
            """What was said, and [(folder, number)] of what this command saved."""
            n = self.rows("SELECT count(*) FROM steps")[0][0]
            said = self.do("record", step, *what, code=code)
            return said, self.rows("SELECT assignment, findings FROM steps WHERE step_id > ? ORDER BY step_id", n)
        said, rows = found("--in", a, "--findings", 5)
        self.assertIn("ada/a (7F1): code declined, round 1, 5 findings, 2027-01-11 09:00 UTC (step 1).", said)
        self.assertNotIn("is not saved", said)
        self.assertEqual(rows, [("ada/a", 5)])
        for what, want in (
                (["--in", a, "--engineer", ENGINEER, "--findings", 1, "--in", b, "--engineer", SECOND, "--findings", 2], [("ada/a", 1), ("ada/b", 2)]),
                (["--in", a, "--findings", 3, "--in", b, "--findings", 4, "--engineer", ENGINEER], [("ada/a", 3), ("ada/b", 4)]),
                (["--in", a, "--engineer", ENGINEER, "--in", b, "--engineer", SECOND, "--findings", 2], [("ada/a", None), ("ada/b", 2)]),
                (["--in", a, "--findings", 3, "--in", b], [("ada/a", 3), ("ada/b", None)])):
            with self.subTest(what):
                said, rows = found(*what)
                self.assertEqual(rows, want)
                self.assertEqual(said.count("How many findings there are is not saved"), sum(n is None for _, n in want))
        self.assertIn("1 finding,", found("--in", a, "--findings", 1)[0])
        self.assertEqual(self.rows("SELECT DISTINCT subagent_id FROM engagements WHERE assignment = 'ada/b' ORDER BY 1"), [(ENGINEER,), (SECOND,)])
        for what in (["--in", a, "--in", b, "--findings", 5], ["--in", a, "--in", b, "--engineer", ENGINEER, "--findings", 5], ["--findings", 5, "--in", a],
                     ["--in", a, "--findings", 3, "--findings", 4], ["--in", a, "--findings", 0], ["--in", a, "--findings", "-1"],
                     ["--in", a, "--findings", "many"], ["--in", a, "--findings", "12345"], ["--in", a, "--findings", "\u0663"]):
            with self.subTest(what):
                self.assertEqual(found(*what, code=2)[1], [])
        said, rows = found("--in", a, "--findings", 0, step="security-review-ready")
        self.assertEqual(rows, [("ada/a", 0)])
        self.assertIn("security review ready, 0 findings, ", said, "none is a number too, and the reviewer sees that it is saved")
        self.assertIn("0 findings", self.do("show", "7F1"))
        for step in ("plan-accepted", "code-accepted", "code-ready", "tests-ready", "security-review-started"):
            found("--in", a, "--findings", 1, step=step, code=2)

    def test_a_forgotten_number_is_added_the_way_the_answer_says(self):
        d = self.folder("a")
        self.steps(d, "10:00 code started", "11:00 code ready")
        said = self.step("11:30", "code declined", d)
        self.assertIn('`record withdraw --step 3 --reason "no number"`, then this command again with --findings N.', said)
        self.do("record", "withdraw", "--step", 3, "--reason", "no number")
        self.step("11:30", "code declined", d, "--findings", 2)
        s = self.of()
        self.assertEqual((s["code_review_rounds"], s["code_review_hours"]), (1, 0.5))
        self.assertIn("code declined  ada  2 findings", self.do("show", "7F3"))

    def test_a_wait_for_an_agent_is_in_the_line_and_in_no_hours(self):
        self.be("ben")
        self.be("ada")
        d = self.folder("a")
        self.steps(d, "10:00 code started")
        ask, answer = ("record", "question", "--in", d, "--agent", "ben"), ("record", "answer", "--question")

        def do(when, *what, code=0):
            self.time = at(when)
            return self.do(*what, code=code)
        self.assertIn("ada/a (7F3): question 1, asked 2027-01-11 11:00 UTC. The answer: `record answer --question 1`.", do("11:00", *ask))
        self.assertIn("question 1, asked 2027-01-11 11:00 UTC, is there already.", do("11:10", *ask))
        self.assertIn("Still open: implementation, a question to an agent.", self.of()["measurement_notes"])
        self.assertIn("ada/a (7F3): question 1 was open from 2027-01-11 11:00 to 2027-01-11 11:20 UTC.\n", do("11:20", *answer, 1))
        self.assertIn("ended at 2027-01-11 11:20:00 UTC already", do("11:25", *answer, 1))
        # The same agent once more, now with the addresses of the messages, whose times count.
        self.assertIn("question 2, asked 2027-01-11 11:30 UTC", do("11:35", *ask, "--message", message(at("11:30"))))
        self.assertIn("question 2, asked 2027-01-11 11:30 UTC, is there already", do("11:36", *ask, "--message", message(at("11:30"))))
        self.assertIn("to 2027-01-11 11:45 UTC", do("11:59", *answer, 2, "--message", message(at("11:45"))))
        self.assertIn("question 3", do("12:00", *ask))
        do("12:05", *answer, 3, "--dropped")
        self.assertEqual(self.rows("SELECT person_chat_id, asked_agent, working_time_during_wait, asked_at, wait_ended_at FROM questions"), [
            (None, "ben", None, f"2027-01-11 {a}:00", f"2027-01-11 {b}:00") for a, b in (("11:00", "11:20"), ("11:30", "11:45"), ("12:00", "12:05"))])
        self.steps(d, "13:00 code ready", "13:30 code accepted")
        s = self.of()
        self.assertEqual(s["steps_in_order"], "implementation 3h (in it: waiting for another agent 40m) - review 30m")
        self.assertEqual((s["waiting_for_people_hours"], s["waiting_for_people_working_hours"]), (None, None))
        self.assertIn("Nothing recorded for: plan writing, plan review, tests, questions,", s["measurement_notes"], "nobody asked a person")
        self.assertIn("until 2027-01-11 11:20:00  ada  to ben", self.do("show", "7F3"))
        do("14:00", *ask, "--message", message(at("14:00")))
        do("14:30", *answer, 4, "--message", message(at("13:50")))
        self.assertIn("waiting for another agent: the end at 2027-01-11 13:50 UTC is before its start.", self.of()["measurement_notes"])

    def test_who_can_be_asked_and_what_a_person_needs(self):
        self.be("ben")
        self.be("ada")
        (self.agents / "no-home").mkdir()
        d = self.folder("a")
        self.steps(d, "10:00 code started")
        for who in ("carl", "no-home", "Ben", "", "../agents/ben"):
            self.assertIn("There are: ada, ben", self.do("record", "question", "--in", d, "--agent", who, code=2))
        person = ("--person", PERSON)
        self.assertIn("needs --message", self.do("record", "question", "--in", d, *person, code=2))
        self.do("record", "question", "--in", d, *person, "--agent", "ben", "--message", message(at("10:00")), code=2)
        self.do("record", "question", "--in", d, "--message", message(at("10:00")), code=2)
        for who in (person, ("--agent", "ben")):        # an empty variable is no address, and never "without one"
            self.assertIn("--message ''", self.do("record", "question", "--in", d, *who, "--message", "", code=2))
        self.assertEqual(self.rows("SELECT count(*) FROM questions"), [(0,)])
        self.do("record", "question", "--in", d, *person, "--message", message(at("10:00")))
        self.assertIn("a person's answer needs --message", self.do("record", "answer", "--question", 1, code=2))
        self.do("record", "answer", "--question", 1, "--dropped", "--message", message(at("10:10")), code=2)
        self.do("record", "question", "--in", d, "--agent", "ben")
        for number in (1, 2):
            self.do("record", "answer", "--question", number, "--message", "", code=2)
        self.assertEqual(self.rows("SELECT wait_ended_at FROM questions"), [(None,)] * 2)


class Tests(Case):
    def test_calls_in_any_order_make_the_same_row(self):
        d = self.folder("a")
        run = f"{int(at('15:00').timestamp())}-4242"
        calls = [("joined", "15:00"), ("started", "15:05"), ("started", "15:20"), ("ended", "16:05")]
        want = [("ada/a", "end-to-end", "2027-01-11 15:00:00", "2027-01-11 15:20:00", "2027-01-11 16:05:00", "ada", 0)]
        self.addCleanup(os.environ.pop, "PROCESS_STATISTICS_RESULT", None)
        os.environ["PROCESS_STATISTICS_RESULT"] = "0"
        for order in itertools.permutations(calls):
            self.db().execute("DELETE FROM test_runs")
            for event, when in order:
                self.call(event, run, when, d)
            self.assertEqual(self.rows("SELECT assignment, phase, joined_queue_at, started_at, ended_at, agent, exit_code FROM test_runs"),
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

    def test_two_runs_of_the_same_command_have_one_fingerprint(self):
        d, commands = self.folder("a"), ("probe one", "probe two", "probe one", "", "probe \udcff")       # the last has a byte that is no text
        for n, command in enumerate(commands, 1):
            self.run_of_test(d, f"{n + 9}:00", f"{n + 9}:00", f"{n + 9}:30", command, n=n)
        one, two, again, none, no_text = [r[0] for r in self.rows("SELECT command_fingerprint FROM test_runs ORDER BY test_run_id")]
        self.assertEqual((one, again, none), (hashlib.sha256(b"probe one").hexdigest()[:16], one, None))
        self.assertEqual(no_text, hashlib.sha256(b"probe \xff").hexdigest()[:16])
        self.assertNotEqual(one, two)
        self.assertEqual(len(two), 16)

    def test_a_run_in_which_nothing_ran_is_neither_green_nor_red(self):
        self.assertEqual([ps.result_of(n) for n in (0, 1, 2, 75, 137, None)], ["green", "red", "red", "no result", "red", "no result"])

    def test_only_the_end_carries_a_result_and_only_a_number_is_one(self):
        d, run = self.folder("a"), f"{int(at('10:00').timestamp())}-1"
        self.addCleanup(os.environ.pop, "PROCESS_STATISTICS_RESULT", None)
        for n, (result, want) in enumerate((("0", 0), ("1", 1), ("75", 75), ("", None), ("x", None), ("-1", None), ("9" * 30, None), ("\u0663", None))):
            os.environ["PROCESS_STATISTICS_RESULT"] = result
            run = f"{int(at('10:00').timestamp())}-{n}"
            for event in ("joined", "started"):
                self.call(event, run, "10:00", d)
            self.assertEqual(self.rows("SELECT exit_code FROM test_runs WHERE test_run_id = ?", run), [(None,)])
            self.call("ended", run, "10:10", d)
            self.assertEqual(self.rows("SELECT exit_code FROM test_runs WHERE test_run_id = ?", run), [(want,)], result)
        self.assertIn("  test runs: 1 green, 1 red, 6 no result\n", self.do("show", "7F3") + self.steps(d, "11:00 code started") + self.do("show", "7F3"))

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
        self.working_hours(f"Grace Example | {PERSON} | America/Toronto | mon-fri | 09:00-17:00")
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
              "    def enter(self):\n        self.db.database.execute('BEGIN')\n        self.db.database.execute('SELECT count(*) FROM steps').fetchone()\n"
              "    ps.store.writing.__enter__ = enter\n"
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
            connect(self.tmp / "none.sqlite3").execute("SELECT 1 FROM steps")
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
        self.db().backup(backup)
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
        self.db().backup(backup)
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
        db = connect(here / "x.sqlite3", "rwc")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE steps (n)")
        db.execute("INSERT INTO steps VALUES (1)")
        db.backup(here / "backup.sqlite3")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.executemany("INSERT INTO steps VALUES (?)", [(n,) for n in range(30)])
        shutil.copy(here / "x.sqlite3-wal", here / "kept")
        db.close()
        shutil.copy(here / "backup.sqlite3", here / "x.sqlite3")
        shutil.copy(here / "kept", here / "x.sqlite3-wal")
        try:
            rows = connect(here / "x.sqlite3").execute("SELECT count(*) FROM steps").fetchone()[0]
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
        self.addCleanup(store.TABLES.__setitem__, "steps", store.TABLES["steps"])
        store.TABLES["steps"] = [*store.TABLES["steps"], "later TEXT"]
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
        self.assertEqual({*store.TABLES} - {*tables}, {"step_tokens", "machine_measurements", "folder_tickets", "releases", "landed_lines", "account_switches", "standstills", "working_times", "copies", "ticket_waits", "ticket_statuses", "errands"})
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
                                              "test_runs_by_assignment", "questions_by_assignment", "engagements_by_assignment",
                                              "step_tokens_by_step_id", "step_tokens_by_subagent_id", "machine_measurements_by_measured_at",
                                              "working_times_by_assignment", "working_times_by_subagent_id", "errands_by_assignment", "errands_by_subagent_id"})
        self.db().execute("DROP INDEX steps_by_assignment")
        self.do("show", "7F3")
        self.assertIn("steps_by_assignment", indexes(self.db()), "it comes back by itself, with every field in place")
        self.steps(self.folder("dark-mode"), "15:00 code declined")
        with store.writing(db := self.db()):
            ps.save(db, ps.worked_out(db))
        after = everything(self.db())
        self.assertEqual(after["steps"][:2], before["steps"])
        self.assertEqual([self.rows(f"SELECT DISTINCT {f} FROM {t} WHERE {t}.{key} < 3") for t, key, f in (
            ("steps", "step_id", "findings"), ("test_runs", "rowid", "exit_code"), ("test_runs", "rowid", "command_fingerprint"),
            ("questions", "question_id", "asked_agent"))], [[(None,)]] * 4)
        self.assertEqual({t: after[t] for t in tables if t not in ("steps", "ticket_statistics")},
                         {t: before[t] for t in tables if t not in ("steps", "ticket_statistics")})
        self.assertEqual(self.rows("SELECT ticket_code, code_review_rounds, waiting_for_people_working_hours, steps_in_order FROM ticket_statistics"),
                         [("7F3", 1, 0.0, self.of()["steps_in_order"])])
        # An older version's own INSERTs, which name their fields, now that there are more.
        self.db().execute("INSERT INTO steps (assignment, step, happened_at, agent) VALUES ('ada/dark-mode', 'code started', '2027-01-11 15:01:00', 'ada')")
        self.db().execute("INSERT INTO test_runs (test_run_id, assignment, phase, joined_queue_at, started_at, ended_at, agent) "
                          "VALUES ('1799679660-2', 'ada/dark-mode', 'probes', '2027-01-11 15:01:00', NULL, NULL, 'ada')")
        self.assertEqual(self.rows("SELECT count(*) FROM steps"), [(4,)])

    def test_the_stored_fields_are_the_146_of_the_design(self):
        have = {t: [r[1] for r in self.db().execute(f"PRAGMA table_info({t})")] for t in store.TABLES}
        self.assertEqual({t: len(f) for t, f in have.items()}, {
            "tickets": 25, "assignment_tickets": 2, "folder_tickets": 2, "ticket_statistics": 16, "steps": 18, "step_tokens": 9, "test_runs": 10, "questions": 12, "engagements": 5,
            "machine_measurements": 11, "releases": 6, "landed_lines": 8, "account_switches": 2, "standstills": 3, "working_times": 6, "copies": 2, "ticket_waits": 7, "ticket_statuses": 3, "errands": 8})
        self.assertEqual([r[0] for r in self.db().execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY 1")],
                         sorted(store.TABLES))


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
        with contextlib.closing(connect(self.path)) as db:
            ps.name_recorders(db)
        self.assertEqual([who for who, _, _ in self.saved()], [ENGINEER, ENGINEER, SECOND, *[None] * 5])

    def test_a_security_review_gets_its_reviewer(self):
        self.steps(self.folder("dark-mode"), "10:00 security review started", "11:00 security review ready")
        for i, (who, what, when) in enumerate(((ENGINEER, "security-review-started", "10:00"), (SECOND, "security-review-ready", "11:00"))):
            self.log_of(who, {"type": "tool_use", "id": f"t{i}", "name": "Bash", "input": {"command": f"step.sh record {what} --in x/dark-mode"}}, when=at(when))
        with contextlib.closing(connect(self.path)) as db:
            ps.name_recorders(db)
        self.assertEqual([who for who, _, _ in self.saved()], [ENGINEER, SECOND])

    def test_the_reviewer_is_found_by_the_old_command_too(self):
        for n, (typed, saved) in enumerate(((a, b) for a in ("attack", "security-review") for b in ("attack", "security review"))):
            with self.subTest(typed, saved=saved):
                self.db().execute("DELETE FROM steps")
                self.steps(self.folder(f"work-{n}"), "10:00 security review started")
                self.db().execute("UPDATE steps SET step = ?", (f"{saved} started",))
                self.log_of(ENGINEER, {"type": "tool_use", "id": f"t{n}", "name": "Bash", "input": {"command": f"step.sh record {typed}-started --in x/work-{n}"}}, when=at("10:00"))
                with contextlib.closing(connect(self.path)) as db:
                    ps.name_recorders(db)
                self.assertEqual([who for who, _, _ in self.saved()], [ENGINEER])

    def test_a_step_never_waits_long_for_its_commit(self):
        self.addCleanup(setattr, ps, "LOOKING_SECS", ps.LOOKING_SECS)
        ps.LOOKING_SECS = 0
        self.step("10:00", "code started", str(self.worktree()))
        self.assertEqual(self.saved(), [(None, None, None)])


class Lines(Case):
    """What a branch itself changed, in a real repository."""

    def setUp(self):
        super().setUp()
        self.d = self.repository()

    def elsewhere(self, name, lines, branch="main"):
        """Somebody else lands on a long-lived branch."""
        if self.git(self.main, "branch", "--show-current") != branch:
            self.git(self.main, "checkout", "-q", "-B", branch, f"refs/remotes/origin/{branch if branch != 'main' else 'main'}"
                     if branch == "main" else self.git(self.main, "rev-list", "--max-parents=0", "main"))
        self.write(name, lines, self.main)
        self.origin(branch if branch == "main" else f"release/{branch}", branch)

    def spans(self):
        return self.rows(f"SELECT {', '.join(ps.LINES)} FROM steps ORDER BY step_id")

    def branch(self):
        return self.rows(f"SELECT {', '.join(ps.BRANCH_LINES)} FROM steps ORDER BY step_id")

    def test_code_counts_and_tests_stand_apart(self):
        self.steps(self.d, "10:00 code started")
        self.write("a.py", 412)
        self.write("tests/a.py", 230)
        self.write("README.md", 50)
        self.write("package-lock.json", 5000)
        self.write("marks.generated.ts", 700)
        (self.d / "logo.ts").write_bytes(b"\0\1" * 50)           # no text, whatever its name says
        (self.d / "kept.py").write_text("two\n")                 # one line fewer, not committed
        self.write("new.py", 3, commit=False)
        self.steps(self.d, "12:00 code ready")
        self.assertEqual(self.spans(), [(415, 1, 230, 0), (None,) * 4])
        self.assertEqual(self.branch(), [(0, 0, 0, 0), (415, 1, 230, 0)])
        self.assertEqual(self.hours("lines_of_code_changed"), (416,))
        self.assertIn("Lines of code: 415 added, 1 removed (tests: 230 added, 0 removed).", self.of()["measurement_notes"])
        self.assertIn("implementation 2h, 415 lines added, 1 removed - ", self.of()["steps_in_order"])

    def test_the_ticket_has_the_difference_and_not_the_sum_of_the_steps(self):
        self.steps(self.d, "10:00 code started")
        self.write("a.py", 100)
        self.steps(self.d, "11:00 code ready")
        self.write("b.py", 5)                                   # the engineer goes on during the review
        self.steps(self.d, "11:30 code declined", "11:31 code started")
        self.git(self.d, "mv", "b.py", "tests.py")              # moved, not written anew
        self.write("a.py", 40)
        self.steps(self.d, "12:00 code ready", "12:10 code accepted")
        self.assertEqual(self.spans(), [(100, 0, 0, 0), (5, 0, 0, 0), (0, 0, 0, 0), (0, 60, 0, 0), (0, 0, 0, 0), (None,) * 4])
        self.assertEqual(self.branch()[-1], (45, 0, 0, 0))
        self.assertEqual(self.hours("lines_of_code_changed"), (45,))

    def test_what_came_in_from_elsewhere_is_not_counted(self):
        self.elsewhere("early.py", 1000)
        self.steps(self.d, "10:00 plan started")
        self.git(self.d, "merge", "-q", "--no-edit", "origin/main")
        self.steps(self.d, "10:30 plan ready", "10:40 plan accepted")
        self.write("a.py", 10)
        self.steps(self.d, "11:00 code ready")
        self.elsewhere("late.py", 200)
        self.elsewhere("fix.py", 30, branch="rc-1")             # main does not have it, and it does not have main
        self.git(self.main, "checkout", "-q", "-b", "unfinished", self.git(self.d, "rev-parse", "HEAD"))
        self.write("theirs.py", 70, self.main)                  # another branch that is on no long-lived one
        self.git(self.d, "merge", "-q", "--no-edit", "origin/release/rc-1")
        self.git(self.d, "merge", "-q", "--no-edit", "origin/main")
        self.git(self.d, "merge", "-q", "--no-edit", "--no-ff", "unfinished")
        self.write("b.py", 5)
        self.steps(self.d, "12:00 code declined")
        self.assertEqual(self.spans(), [(0, 0, 0, 0), (0, 0, 0, 0), (10, 0, 0, 0), (5, 0, 0, 0), (None,) * 4])
        self.assertEqual(self.branch()[-1], (15, 0, 0, 0))
        # The control: without the bases it would be everything.
        self.assertEqual(self.git(self.d, "diff", "--shortstat", self.rows("SELECT git_commit FROM steps")[0][0], "HEAD", "--", "*.py").split(",")[1],
                         " 1315 insertions(+)")

    def test_a_branch_moved_forward_with_nothing_of_its_own_says_nothing(self):
        self.git(self.d, "reset", "-q", "--hard", "main")
        self.write("workspace.md", 1, commit=False)
        (self.d / "workspace.md").write_text("tickets: 7F3\n")
        self.steps(self.d, "10:00 code started")
        self.elsewhere("theirs.py", 100)
        self.git(self.d, "merge", "-q", "--ff-only", "origin/main")
        self.steps(self.d, "11:00 code ready")
        self.assertEqual(self.branch(), [(None,) * 4] * 2)
        self.assertEqual(self.hours("lines_of_code_changed"), (None,))
        self.write("a.py", 10)
        self.steps(self.d, "12:00 code declined")
        self.assertEqual((self.spans()[1], self.branch()[2]), ((10, 0, 0, 0), (10, 0, 0, 0)))

    def test_after_the_landing_the_last_numbers_stay_and_a_later_change_is_added(self):
        self.steps(self.d, "10:00 code started")
        self.write("a.py", 100)
        self.steps(self.d, "11:00 code ready", "11:10 code accepted")
        self.elsewhere("theirs.py", 500)
        self.git(self.d, "merge", "-q", "--no-edit", "origin/main")
        self.origin("main", self.git(self.d, "rev-parse", "HEAD"))
        self.steps(self.d, "12:00 code started")
        self.assertEqual(self.branch()[-1], (None,) * 4)
        self.assertEqual(self.hours("lines_of_code_changed"), (100,))
        self.write("a.py", 90)
        self.steps(self.d, "13:00 code ready")
        self.steps(self.d, "13:10 code declined")
        self.write("a.py", 95)
        self.steps(self.d, "13:20 code started", "14:00 code ready")
        self.assertEqual((self.spans()[3], self.branch()[4:]), ((0, 10, 0, 0), [(100, 10, 0, 0)] * 2 + [(100, 5, 0, 0)] * 2),
                         "every later step keeps what had landed, and not only the first")

    def test_two_landings_add_up_however_they_came(self):
        for way in ("merged", "squashed", "rebased"):
            for committed in (True, False):
                name = f"{way}-{committed}"
                with self.subTest(name):
                    d = self.worktree(name)
                    self.git(d, "reset", "-q", "--hard", "origin/main")
                    self.steps(d, "10:00 code started")
                    for n, lines in enumerate((20, 7), 1):
                        self.write(f"{name}-{n}.py", lines, d, commit=committed)
                        self.steps(d, f"1{n}:00 code ready", f"1{n}:10 code accepted")
                        self.land(d, way)
                        self.steps(d, f"1{n}:20 code started")
                    self.write(f"{name}-1.py", 15, d)                       # five of the first twenty go again
                    self.steps(d, "13:00 code ready", "13:10 code declined", "13:20 code started")
                    numbers = self.rows("SELECT branch_lines_added, branch_lines_removed FROM steps WHERE assignment = ? ORDER BY step_id", f"ada/{name}")
                    self.assertEqual(numbers[1:3] + numbers[4:6] + numbers[7:], [(20, 0)] * 2 + [(27, 0)] * 2 + [(27, 5)] * 3)

    def land(self, folder, way):
        """Put everything the branch has on main, beside somebody else's work, and the branch on top of it."""
        self.git(folder, "add", "-A", ":!workspace.md")
        self.git(folder, "commit", "-q", "--allow-empty", "-m", "all of it")
        self.elsewhere(f"theirs-{time.monotonic_ns()}.py", 50)
        if way == "rebased":
            self.git(folder, "rebase", "-q", "main")
            self.git(self.main, "merge", "-q", "--ff-only", folder.name)
        else:
            self.git(self.main, "merge", "-q", *(["--squash"] if way == "squashed" else ["--no-edit"]), folder.name)
            if way == "squashed":
                self.git(self.main, "commit", "-qm", "squashed")
        self.origin("main")
        self.git(folder, "merge", "-q", "--no-edit", "main")

    def test_a_merge_of_main_is_no_landing(self):
        for committed in (True, False):
            with self.subTest(committed=committed):
                d = self.worktree(f"a-{committed}")
                self.git(d, "reset", "-q", "--hard", "origin/main")
                self.steps(d, "10:00 code started")
                self.write("a.py", 10, d, commit=committed)
                self.steps(d, "11:00 code ready")
                self.git(d, "add", "a.py")
                self.git(d, "commit", "-q", "--allow-empty", "-m", "a")
                self.elsewhere(f"theirs-{committed}.py", 50)
                self.git(d, "merge", "-q", "--no-edit", "origin/main")
                self.write("a.py", 4, d)
                self.steps(d, "12:00 code declined")
                self.assertEqual(self.branch()[-1], (4, 0, 0, 0))

    def test_what_was_not_in_the_landing_counts_as_taken_out(self):
        self.steps(self.d, "10:00 code started")
        self.write("a.py", 10)
        self.write("b.py", 3, commit=False)
        self.steps(self.d, "11:00 code ready")
        (self.d / "b.py").unlink()
        self.git(self.main, "merge", "-q", "--no-edit", "dark-mode")
        self.origin("main")
        self.elsewhere("theirs.py", 50)
        self.git(self.d, "merge", "-q", "origin/main")
        self.write("c.py", 2)
        self.steps(self.d, "12:00 code started")
        self.assertEqual(self.branch()[-1], (12 + 3, 3, 0, 0))

    def test_what_is_known_is_not_asked_again(self):
        self.steps(self.d, "10:00 code started")
        for name in ("a.py", "b.py"):
            self.write(name, 10)
            self.steps(self.d, "11:00 code ready")
            self.elsewhere(f"their-{name}", 50)
            self.git(self.d, "merge", "-q", "--no-edit", "origin/main")
        with mock.patch.object(ps, "git", side_effect=AssertionError("Git was asked")), contextlib.closing(connect(self.path)) as db:
            ps.count_lines(db, "ada/dark-mode", self.d, time.monotonic() + 10)

    def test_a_step_said_only_after_the_landing_is_not_known(self):
        self.steps(self.d, "10:00 code started")
        self.write("a.py", 100)
        self.origin("main", self.git(self.d, "rev-parse", "HEAD"))
        self.steps(self.d, "11:00 code ready")
        self.assertEqual((self.spans()[0], self.branch()[-1]), ((None,) * 4, (None,) * 4))
        self.assertIn("implementation 1h - ", self.of()["steps_in_order"])

    def test_lines_that_both_sides_changed_are_the_branchs_own(self):
        self.steps(self.d, "10:00 code started")
        (self.d / "kept.py").write_text("ours\ntwo\n")
        self.git(self.d, "commit", "-qam", "ours")
        self.steps(self.d, "11:00 code ready")
        (self.main / "kept.py").write_text("theirs\ntwo\n")
        self.git(self.main, "rm", "-q", ".gitignore")
        self.git(self.main, "commit", "-qam", "theirs")
        self.origin("main")
        with self.assertRaises(subprocess.CalledProcessError):
            self.git(self.d, "merge", "-q", "--no-edit", "origin/main")
        (self.d / "kept.py").write_text("ours\ntwo\n")
        self.git(self.d, "commit", "-qam", "merged")
        self.steps(self.d, "12:00 code declined")
        self.assertEqual((self.spans()[1], self.branch()[-1]), ((0, 0, 0, 0), (1, 1, 0, 0)), "the merge changed nothing of ours")
        (self.d / "kept.py").write_text("final\ntwo\n")
        self.steps(self.d, "13:00 code started")
        self.assertEqual(self.branch()[-1], (1, 1, 0, 0), "and it was no landing either")

    def test_a_file_that_one_side_deleted_does_not_stop_the_count(self):
        self.steps(self.d, "10:00 code started")
        (self.d / "kept.py").write_text("one\ntwo\nthree\n")
        self.git(self.d, "commit", "-qam", "ours")
        self.steps(self.d, "11:00 code ready")
        self.git(self.main, "rm", "-q", "kept.py")
        self.git(self.main, "commit", "-qm", "theirs")
        self.origin("main")
        with self.assertRaises(subprocess.CalledProcessError):
            self.git(self.d, "merge", "-q", "--no-edit", "origin/main")
        self.git(self.d, "add", "kept.py")
        self.git(self.d, "commit", "-qm", "merged, and kept")
        self.steps(self.d, "12:00 code declined")
        self.assertEqual(self.spans()[1], (0, 0, 0, 0))

    def git_at(self, when, *argv):
        with mock.patch.dict(os.environ, GIT_COMMITTER_DATE=f"2027-01-11T{when}:00Z", GIT_AUTHOR_DATE=f"2027-01-11T{when}:00Z"):
            self.git(self.d, *argv)

    def test_steps_from_before_the_commits_were_saved_are_named(self):
        self.git_at("09:00", "commit", "-q", "--amend", "--no-edit")
        (self.d / "theirs.py").write_text("of the branch that this one was cut from\n")
        self.git(self.d, "add", ".")
        self.git_at("09:30", "commit", "-qm", "theirs")
        self.steps(self.d, "10:00 code started")
        self.write("a.py", 10, commit=False)
        self.git(self.d, "add", ".")
        self.git_at("10:30", "commit", "-qm", "ours")
        self.steps(self.d, "11:00 code ready")
        self.db().execute("UPDATE steps SET git_commit = NULL, git_base_commit = NULL")
        self.db().execute(f"UPDATE steps SET {', '.join(f'{f} = NULL' for f in (*ps.LINES, *ps.BRANCH_LINES))}")
        self.write("b.py", 5, commit=False)
        self.git(self.d, "add", ".")
        self.git_at("11:15", "commit", "-qm", "ours too")
        self.steps(self.d, "11:30 code accepted")
        self.assertEqual((self.spans(), self.branch()[-1]), ([(None,) * 4] * 3, (15, 0, 0, 0)))
        self.assertIn("2 steps were saved without a commit, so the lines from there to the next step are not known, and the "
                      "work counts from the last commit before it began.", self.of()["measurement_notes"])

    def test_the_night_counts_what_a_step_could_not_and_a_folder_that_is_gone_keeps_its_lines(self):
        self.addCleanup(setattr, ps, "count_lines", ps.count_lines)
        count = ps.count_lines
        ps.count_lines = lambda *_: 1 / 0
        self.steps(self.d, "10:00 code started")
        self.write("a.py", 10)
        self.assertIn("code ready", self.steps(self.d, "11:00 code ready"), "whatever fails there, the step is saved and its answer is a yes")
        self.assertEqual(self.branch(), [(None,) * 4] * 2)
        ps.count_lines = count
        with contextlib.closing(connect(self.path)) as db:
            count(db, "ada/dark-mode", ps.folder_of("ada/dark-mode"), time.monotonic() + 10)
        self.assertEqual((self.spans()[0], self.branch()[1]), ((10, 0, 0, 0),) * 2)
        self.git(self.main, "worktree", "remove", "--force", str(self.d))
        self.assertIsNone(ps.folder_of("ada/dark-mode"))
        self.steps(self.d, "12:00 code accepted")
        self.assertEqual(self.hours("lines_of_code_changed"), (10,))

    def test_a_withdrawn_step_leaves_its_lines_to_the_step_before(self):
        self.steps(self.d, "10:00 code started")
        self.write("a.py", 10)
        self.steps(self.d, "11:00 code ready")
        self.write("b.py", 5)
        self.steps(self.d, "12:00 code ready")
        self.do("record", "withdraw", "--step", 2, "--reason", "too early")
        self.steps(self.d, "13:00 code accepted")
        self.assertEqual(self.rows("SELECT lines_added FROM steps WHERE withdrawn_reason IS NULL"), [(15,), (0,), (None,)])

    def test_a_step_withdrawn_when_the_folder_is_gone_costs_only_its_own_lines(self):
        self.steps(self.d, "10:00 code started")
        self.write("a.py", 10)
        self.steps(self.d, "11:00 code ready", "11:05 code declined")
        self.write("b.py", 5)
        self.steps(self.d, "12:00 code ready", "12:01 plan ready", "12:10 code ready", "12:30 code accepted")
        had = self.spans()
        self.assertEqual([r[0] for r in had], [10, 0, 5, None, None, 0, None])
        self.git(self.main, "worktree", "remove", "--force", str(self.d))
        self.do("record", "withdraw", "--step", 5, "--reason", "the plan was not meant")
        self.assertEqual(self.spans(), had)
        self.do("record", "withdraw", "--step", 6, "--reason", "said twice")
        self.assertEqual([r[0] for r in self.spans()], [10, 0, 5, None, None, None, None])
        self.assertEqual(self.hours("lines_of_code_changed"), (15,))

    def test_assignments_add_up_and_tickets_share(self):
        for n, lines in enumerate((30, 12)):
            d = self.worktree(f"part-{n}")
            (d / "workspace.md").write_text("tickets: 7F3, 7F4\n" if n else "tickets: 7F3\n")
            self.steps(d, "10:00 code started")
            self.write(f"{n}.py", lines, d)
            self.steps(d, "11:00 code ready")
        self.assertEqual((self.hours("lines_of_code_changed"), self.hours("lines_of_code_changed", code="7F4")), ((36,), (6,)))
        self.assertIn("Lines and tokens are divided evenly with 7F4.", self.of()["measurement_notes"])
        self.steps(self.folder("no-git"), "10:00 code started")
        notes = self.of()["measurement_notes"]
        self.assertIn("Lines not known for ada/no-git.", notes)
        self.assertNotIn("without a commit", notes)
        self.db().execute("UPDATE steps SET git_commit = NULL, lines_added = NULL, branch_lines_added = NULL WHERE step_id = 2")
        self.steps(self.agents / "ada/workspaces/part-0", "12:00 code accepted")
        self.assertIn("1 step was saved without a commit, so the lines from there to the next step are not known.", self.of()["measurement_notes"])


class Tokens(Case):
    HELPER, HELPERS_HELPER, EXPERT = "a0000000000000003", "a0000000000000004", "a0000000000000005"

    def recorded(self, folder, *steps):
        """Steps with who recorded them: `10:00 code started`, ENGINEER."""
        for line, who in steps:
            self.steps(folder, line)
            self.db().execute("UPDATE steps SET recorded_by_subagent_id = ? WHERE step_id = (SELECT max(step_id) FROM steps)", (who,))

    def count(self, when="20:00"):
        self.time = at(when)
        with contextlib.closing(connect(self.path)) as db:
            ps.count_tokens(db)

    def output(self, assignment=None):
        """{(step, who, role): thousands of tokens of output}, after the other three kinds were seen to be in step with it."""
        rows = self.rows("SELECT step, subagent_id, role, new_input_tokens, cache_written_tokens, cache_read_tokens, output_tokens, assignment "
                         "FROM step_tokens JOIN steps USING (step_id)")
        for *_, new, written, read, output, _a in rows:
            if output is not None and output % 1000 == 0:
                self.assertEqual((new * 1000, written * 100, read * 10), (output,) * 3)
        return {r[:3]: None if r[6] is None else r[6] / 1000 for r in rows if assignment in (None, r[7])}

    def test_every_answer_counts_once_in_the_span_it_belongs_to(self):
        d = self.folder("dark-mode")
        self.recorded(d, ("10:00 plan started", ENGINEER), ("11:00 plan ready", ENGINEER), ("11:05 plan received", self.EXPERT),
                      ("11:30 plan declined", self.EXPERT), ("11:40 plan started", ENGINEER), ("12:00 plan ready", ENGINEER),
                      ("12:10 plan accepted", self.EXPERT), ("12:20 code started", ENGINEER), ("13:00 code ready", ENGINEER),
                      ("13:30 code accepted", self.EXPERT))
        for when, number in (("09:59", 999), ("10:00", 1), ("10:30", 2), ("11:10", 4), ("11:35", 8), ("11:50", 16), ("12:15", 32), ("12:30", 64),
                             ("13:30", 999)):
            self.answer(ENGINEER, when, number, lines=3)
        for when, number in (("09:00", 999), ("10:10", 1), ("11:10", 2), ("12:05", 4), ("12:40", 8), ("13:10", 16), ("14:00", 999)):
            self.answer(self.EXPERT, when, number)
        self.answer(self.HELPER, "10:40", 100, parent=ENGINEER)
        self.answer(self.HELPERS_HELPER, "12:45", 200, parent=self.HELPER)
        self.answer("a0000000000000006", "13:10", 300, parent=self.EXPERT)
        self.answer(self.EXPERT, "13:20", 32, parent=ENGINEER)          # started by the engineer, and nobody's helper
        self.answer("a0000000000000007", "12:45", 5000)                 # somebody else in the same session
        self.count()
        e, x = "engineer", "expert"
        self.assertEqual(self.output(), {
            ("plan started", ENGINEER, e): 3 + 0, ("plan ready", ENGINEER, e): 4, ("plan declined", ENGINEER, e): 8,
            ("plan accepted", ENGINEER, e): 32, ("code started", ENGINEER, e): 64, ("plan started", self.EXPERT, x): 1,
            ("plan ready", self.EXPERT, x): 4, ("code started", self.EXPERT, x): 8, ("code ready", self.EXPERT, x): 48,
            ("plan started", self.HELPER, "engineer's helper"): 100, ("code started", self.HELPERS_HELPER, "engineer's helper"): 200,
            ("code ready", "a0000000000000006", "expert's helper"): 300,
        } | {("plan started", ENGINEER, e): 16, ("plan ready", self.EXPERT, x): 4})
        everything = self.rows("SELECT sum(output_tokens) FROM step_tokens")[0][0]
        self.assertEqual(everything, (127 + 63 + 600) * 1000)
        self.assertEqual(self.hours("tokens_used"), ((127 + 63 + 600) * 1111,))
        self.assertIn("Tokens: 790 new input, 7.9k written to the cache, 79k read from it, 790k output (engineer 474.4k, expert 403.3k).",
                      self.of()["measurement_notes"])
        self.assertIn(" - not measured 10m - implementation 40m, 302.2k tokens - review 30m, 386.6k tokens", self.of()["steps_in_order"])

    def models(self):
        return {(step, model): output // 1000 for step, model, output in self.rows(
            "SELECT step, model, output_tokens FROM step_tokens JOIN steps USING (step_id) WHERE output_tokens IS NOT NULL")}

    def test_two_models_in_one_step_are_two_rows_and_one_sum(self):
        self.recorded(self.folder("dark-mode"), ("10:00 code started", ENGINEER), ("12:00 code ready", ENGINEER), ("12:30 code accepted", self.EXPERT))
        for when, number, model in (("10:10", 1, "example-model-5"), ("10:20", 2, "example-small-2"), ("10:30", 4, "example-model-5"), ("10:40", 0, "<synthetic>")):
            self.answer(ENGINEER, when, number, model=model)
        self.count()
        self.assertEqual(self.models(), {("code started", "example-model-5"): 5, ("code started", "example-small-2"): 2})
        self.assertEqual(self.hours("tokens_used"), (7 * 1111,))

    def test_a_line_that_nobody_can_take_apart_costs_only_itself(self):
        """Such a line stays in its log, so whoever stops at it stops there every hour."""
        self.recorded(self.folder("dark-mode"), ("10:00 code started", ENGINEER), ("12:00 code ready", ENGINEER), ("12:30 code accepted", self.EXPERT))
        log = self.answer(ENGINEER, "10:10", 1, model="example-model-5")
        with log.open("a") as f:
            f.write('{"type": "assistant", "timestamp": "2027-01-11T10:11:00.000Z", "message": {"id": "deep", "usage": {}, "content": [{"type": "tool_use", "x": ' + "[" * 200_000 + "]" * 200_000 + "}]}}\n")
            f.write('{"type": "assistant", "timestamp": "2027-01-11T10:12:00.000Z", "message": {"id": "endless", "usage": {"input_tokens": 1e999}, "content": ["tool_use", {"type": "tool_use"}]}}\n')
        self.answer(ENGINEER, "10:20", 2, model="example-model-5")
        self.count()
        self.assertEqual(self.models(), {("code started", "example-model-5"): 3})
        self.assertEqual((ps.models(log), ps.shell_calls(log)), ([("example-model-5", None)], {}))

    def test_numbers_from_before_the_model_was_kept_are_counted_once_more(self):
        """But only while the log is there, and only once: it would read every log again each hour."""
        d = self.folder("dark-mode")
        self.recorded(d, ("10:00 code started", ENGINEER), ("12:00 code ready", ENGINEER), ("12:30 code accepted", self.EXPERT))
        log = self.answer(ENGINEER, "10:10", 1, model="example-model-5")
        self.count()
        self.db().execute("UPDATE step_tokens SET model = NULL")        # as the version before left it
        self.count("20:10")
        self.assertEqual(self.models(), {("code started", "example-model-5"): 1})
        with mock.patch.object(ps, "answers", side_effect=AssertionError("read again")):
            self.count("20:20")
            self.db().execute("UPDATE step_tokens SET model = NULL")
            log.unlink()
            self.count("20:30")
        self.assertEqual(self.models(), {("code started", None): 1}, "what was counted stays")

    def test_a_security_reviewers_tokens_go_to_that_review_and_nobody_elses_do(self):
        REVIEWER, d = "a0000000000000008", self.folder("dark-mode")
        self.recorded(d, ("10:00 code started", ENGINEER), ("11:00 tests started", ENGINEER), ("11:30 tests ready", ENGINEER),
                      ("12:00 code ready", ENGINEER), ("12:20 security review started", REVIEWER), ("13:00 security review ready", REVIEWER),
                      ("13:20 security review started", REVIEWER), ("13:40 security review ready", REVIEWER), ("14:00 code accepted", self.EXPERT))
        for who, when, number in (
                (ENGINEER, "10:30", 1), (ENGINEER, "11:10", 2), (ENGINEER, "12:30", 4), (self.EXPERT, "11:15", 8), (self.EXPERT, "12:30", 16),
                (REVIEWER, "12:10", 999), (REVIEWER, "12:30", 32), (REVIEWER, "13:10", 64), (REVIEWER, "13:50", 512)):
            self.answer(who, when, number, parent=ENGINEER if who == REVIEWER else None)       # started by the engineer, and nobody's helper
        self.answer(self.HELPER, "12:40", 128, parent=REVIEWER)
        self.count()
        e, x = "engineer", "expert"
        self.assertEqual(self.output(), {
            ("code started", ENGINEER, e): 1, ("tests started", ENGINEER, e): 2, ("code ready", ENGINEER, e): 4, ("code started", self.EXPERT, x): 8,
            ("code ready", self.EXPERT, x): 16, ("security review started", REVIEWER, "security reviewer"): 32, ("security review ready", REVIEWER, "security reviewer"): 64,
            ("security review started", self.HELPER, "security reviewer's helper"): 128})
        s = self.of()
        self.assertEqual(s["tokens_used"], (1 + 2 + 4 + 8 + 16 + 32 + 64 + 128) * 1111)
        self.assertIn("(engineer 7.8k, expert 26.7k, security reviewer 248.9k).", s["measurement_notes"])
        self.assertEqual(s["steps_in_order"], "implementation 2h, 10k tokens (in it: writing tests 30m) - review 2h, 22.2k tokens (in it: security review 1h)")
        # A security review that comes after the end: the finished work is read again, and it stands there with its tokens.
        self.count("20:01")
        self.recorded(d, ("21:00 security review started", REVIEWER), ("21:30 security review ready", REVIEWER))
        self.answer(REVIEWER, "21:10", 256)
        self.answer(ENGINEER, "21:10", 999)         # the work was over
        self.count("22:00")
        self.assertIn(" - not measured 7h - security review 30m, 284.4k tokens", self.of()["steps_in_order"])
        self.assertEqual(self.of()["tokens_used"], (255 + 256 + 512) * 1111, "between two of them it is the first one's, as with everybody's work")
        # Taken back, it was none, and what it cost is nobody else's.
        for step in (10, 11):
            self.do("record", "withdraw", "--step", step, "--reason", "wrong folder")
        self.assertEqual(self.of()["tokens_used"], (255 + 512) * 1111)
        self.count("23:00")
        self.assertEqual(self.of()["tokens_used"], 255 * 1111)

    def test_what_was_saved_under_the_old_names_gives_the_same_answers(self):
        REVIEWER, d = "a0000000000000008", self.folder("dark-mode")
        self.recorded(d, ("10:00 code started", ENGINEER), ("12:00 code ready", ENGINEER), ("12:20 security review started", REVIEWER), ("13:00 security review ready", REVIEWER),
                      ("13:20 security review started", REVIEWER), ("14:00 code accepted", self.EXPERT))
        for who, when, number, parent in ((ENGINEER, "10:30", 1, None), (self.EXPERT, "12:30", 2, None), (REVIEWER, "12:30", 4, None), (self.HELPER, "12:40", 8, REVIEWER)):
            self.answer(who, when, number, parent=parent)
        self.count()
        before = sqlite3.connect(":memory:")
        self.addCleanup(before.close)
        self.db().database.db.backup(before)

        def answers():
            told = [self.of(), self.do("show", "7F3")]
            log = self.do("record", "withdraw", "--step", 3, "--reason", "too early")
            told += [log, self.of()]
            self.count("21:00")
            return [*told, self.of(), self.output()]
        new = answers()
        self.assertIn("(engineer 1.1k, expert 2.2k, security reviewer 13.3k)", new[0]["measurement_notes"])
        for which in ("step_id > 0", "step_id = 3"):         # all of the past, and one that began before the update and ended after it
            with self.subTest(which):
                changed = self.db()
                before.backup(changed.database.db)
                changed.execute(f"UPDATE steps SET step = replace(step, 'security review', 'attack') WHERE {which}")
                changed.execute(f"UPDATE step_tokens SET role = replace(role, 'security reviewer', 'attacker') WHERE {which}")
                self.assertEqual(self.rows("SELECT count(*) FROM steps WHERE step LIKE 'attack%'"), [(1 if "=" in which else 3,)])
                self.assertEqual(self.rows("SELECT count(*) FROM step_tokens WHERE role LIKE 'attacker%'"), [(2,)])
                got = answers()
                self.assertEqual({(s.replace("attack", "security review"), *who): n for (s, *who), n in got.pop().items()}, {(s, *who): n for (s, *who), n in new[-1].items()})
                self.assertEqual(got, new[:-1])

    def test_tests_that_somebody_else_writes_take_no_tokens_of_the_engineer(self):
        TESTER, e = "a0000000000000009", "engineer"
        for n, (began, ended, engineers, testers) in enumerate((
                (TESTER, TESTER, {"code started": 1 + 2 + 4}, {"tests started": 16 + 128, "code started": 32}),
                (TESTER, ENGINEER, {"code started": 1 + 2 + 4}, {"tests started": 16 + 128, "code started": 32}),     # his, whoever says that they are through
                (None, TESTER, {"code started": 1 + 4, "tests started": 2}, {"tests started": 16 + 128, "code started": 32}))):     # nobody knows whose
            with self.subTest(n):
                # An answer is divided among all folders so far, which have the same hours: each has what one alone would have.
                d = self.folder(f"a{n}", f"7F{n}")
                self.recorded(d, ("10:00 code started", ENGINEER), ("11:00 tests started", began), ("12:00 tests ready", ended), ("13:00 code ready", ENGINEER),
                              ("13:30 code accepted", self.EXPERT))
                for who, when, number in ((ENGINEER, "10:30", 1), (ENGINEER, "11:30", 2), (ENGINEER, "12:30", 4), (TESTER, "11:30", 16), (TESTER, "12:30", 32)):
                    self.answer(who, when, number, id=f"{n}-{who}-{when}")
                self.answer(self.HELPER, "11:40", 128, parent=TESTER, id=f"{n}-helper")
                self.count()
                got = self.output(f"ada/a{n}")
                self.assertEqual({s: v for (s, who, _), v in got.items() if who == ENGINEER}, engineers)
                self.assertEqual({s: sum(v for (t, who, _), v in got.items() if t == s and who in (TESTER, self.HELPER)) for s in testers}, testers)

    def test_the_gap_after_somebody_elses_tests_is_not_theirs(self):
        TESTER, d = "a0000000000000009", self.folder("dark-mode")
        self.recorded(d, ("10:00 plan started", ENGINEER), ("10:20 plan ready", ENGINEER), ("10:30 plan accepted", self.EXPERT), ("10:40 tests started", TESTER),
                      ("11:00 tests ready", TESTER), ("12:00 code started", ENGINEER), ("13:00 code ready", ENGINEER), ("13:30 code accepted", self.EXPERT))
        self.answer(ENGINEER, "11:30", 1)
        self.answer(TESTER, "11:30", 2)
        self.count()
        self.assertEqual({k[:2]: v for k, v in self.output().items() if v is not None}, {("plan accepted", ENGINEER): 1, ("tests ready", TESTER): 2})
        # The end is taken back after somebody else began again: they are still the tests of the first. The next ones are his own.
        self.recorded(d, ("14:00 tests started", TESTER), ("14:10 tests ready", TESTER), ("14:20 tests started", ENGINEER))
        self.do("record", "withdraw", "--step", 10, "--reason", "too early")
        self.recorded(d, ("15:00 tests ready", TESTER), ("15:10 tests started", ENGINEER), ("15:30 tests ready", ENGINEER))
        self.answer(ENGINEER, "14:30", 4)
        self.answer(TESTER, "14:30", 8)
        self.answer(ENGINEER, "15:20", 16)
        self.count()
        self.assertEqual({k[:2]: v for k, v in self.output().items() if v is not None}, {
            ("plan accepted", ENGINEER): 1, ("tests ready", TESTER): 2, ("code accepted", ENGINEER): 4, ("tests started", TESTER): 8, ("tests started", ENGINEER): 16})

    def test_a_security_review_that_goes_on_after_the_nightly_count_is_counted_again(self):
        REVIEWER, d = "a0000000000000008", self.folder("dark-mode")
        self.recorded(d, ("10:00 code started", ENGINEER), ("11:00 code ready", ENGINEER), ("11:30 code accepted", self.EXPERT), ("12:00 security review started", REVIEWER))
        self.answer(REVIEWER, "12:10", 1)
        self.count("13:00")
        self.answer(REVIEWER, "13:10", 2)
        self.count("14:00")
        self.assertEqual(self.output(), {("security review started", REVIEWER, "security reviewer"): 3, ("code started", ENGINEER, "engineer"): None,
                                         ("code started", self.EXPERT, "expert"): None})

    def test_who_also_had_another_part_is_no_security_reviewer(self):
        d = self.folder("dark-mode")
        self.recorded(d, ("10:00 code started", ENGINEER), ("11:00 security review started", self.EXPERT), ("11:10 security review ready", self.EXPERT),
                      ("12:00 code ready", ENGINEER), ("13:00 code accepted", self.EXPERT))
        self.answer(self.EXPERT, "11:05", 1)
        self.answer(self.EXPERT, "12:30", 2)
        self.count()
        self.assertEqual(self.output(), {("code started", self.EXPERT, "expert"): 1, ("code ready", self.EXPERT, "expert"): 2,
                                         ("code started", ENGINEER, "engineer"): None})

    def test_an_engineer_who_goes_on_during_the_review_stands_there_beside_the_expert(self):
        d = self.folder("dark-mode")
        self.recorded(d, ("10:00 plan started", ENGINEER), ("11:00 plan ready", ENGINEER), ("11:30 code started", ENGINEER), ("12:00 plan accepted", self.EXPERT))
        for who in (ENGINEER, self.EXPERT):
            self.answer(who, "11:10", 1)        # only the review runs
            self.answer(who, "11:40", 2)        # both do
        self.count()
        self.assertEqual(self.output(), {("plan ready", ENGINEER, "engineer"): 1, ("code started", ENGINEER, "engineer"): 2,
                                         ("plan ready", self.EXPERT, "expert"): 3})

    def test_what_falls_into_two_assignments_is_divided_and_named(self):
        a, b = self.folder("a"), self.folder("b", "7F4, 7F5")
        self.recorded(a, ("10:00 code started", ENGINEER))
        self.recorded(b, ("11:00 code started", ENGINEER))
        self.recorded(a, ("12:00 code ready", ENGINEER), ("12:30 code accepted", self.EXPERT))
        for when, number in (("10:30", 2), ("11:30", 4), ("12:40", 8)):
            self.answer(ENGINEER, when, number)
        self.count()
        self.assertEqual((self.output("ada/a"), self.output("ada/b")), (
            {("code started", ENGINEER, "engineer"): 4, ("code started", self.EXPERT, "expert"): None}, {("code started", ENGINEER, "engineer"): 10}))
        self.assertEqual([self.hours("tokens_used", code=c)[0] for c in ("7F3", "7F4", "7F5")], [4444, 5555, 5555])
        self.assertIn("Tokens used at the same time for ada/b are divided evenly.", self.of()["measurement_notes"])
        self.assertIn("Lines and tokens are divided evenly with 7F5.", self.of("7F4")["measurement_notes"])
        # The next night a is finished, and what is used then for both is still divided.
        self.answer(ENGINEER, "11:45", 6)
        self.count("21:00")
        self.assertEqual((self.output("ada/a")["code started", ENGINEER, "engineer"], self.output("ada/b")["code started", ENGINEER, "engineer"]), (7, 13))

    def test_a_finished_assignment_gives_its_part_to_one_that_is_known_later(self):
        a, b = self.folder("a"), self.folder("b", "7F4")
        self.recorded(a, ("10:00 code started", ENGINEER))
        self.recorded(b, ("10:30 code started", None))
        self.recorded(a, ("11:00 code ready", ENGINEER), ("11:10 code accepted", None))
        for when in ("10:10", "10:40"):
            self.answer(ENGINEER, when, 4)
        self.count()
        self.assertEqual([self.hours("tokens_used", code=c)[0] for c in ("7F3", "7F4")], [8888, None])
        self.recorded(b, ("12:00 code ready", None))        # only now does anybody say who built it
        self.db().execute("INSERT INTO engagements VALUES ('ada/b', 'ada', ?, 'example-model', 'high')", (ENGINEER,))
        self.count("21:00")
        self.assertEqual([self.hours("tokens_used", code=c)[0] for c in ("7F3", "7F4")], [6666, 2222])

    def test_a_log_that_is_gone_is_named_and_never_nothing(self):
        d = self.folder("dark-mode")
        self.recorded(d, ("10:00 code started", ENGINEER), ("11:00 code ready", ENGINEER), ("11:10 code declined", None))
        log, helper = self.answer(ENGINEER, "10:30", 5), self.answer(self.HELPER, "10:40", 7, parent=ENGINEER)
        self.answer(SECOND, "09:00", 7, parent=ENGINEER).unlink()       # a helper of earlier work
        helper.unlink()
        self.count()
        self.assertEqual(self.output(), {("code started", ENGINEER, "engineer"): 5, ("code started", self.HELPER, "engineer's helper"): None})
        notes = self.of()["measurement_notes"]
        self.assertIn("The log of 1 subagent is gone, so tokens are missing.", notes)
        self.assertIn("Nobody is known for 1 step, so tokens may be missing.", notes)
        log.unlink()
        self.recorded(d, ("11:20 code started", ENGINEER), ("12:00 code ready", ENGINEER))
        self.count()
        self.assertEqual(self.output()["code started", ENGINEER, "engineer"], 5, "what was read before stays")
        self.steps(self.folder("other", "7F4"), "10:00 code started")
        self.count()
        self.assertEqual(self.hours("tokens_used", code="7F4"), (None,))
        self.assertIn("lines of code, tokens.", self.of("7F4")["measurement_notes"])

    def test_a_finished_assignment_is_read_once_more_and_then_never_again(self):
        d = self.folder("dark-mode")
        self.recorded(d, ("10:00 code started", ENGINEER))
        self.answer(ENGINEER, "10:30", 1)
        self.count("10:45")
        self.answer(ENGINEER, "10:50", 2)
        self.recorded(d, ("11:00 code ready", ENGINEER), ("11:30 code accepted", ENGINEER))
        self.count("11:31")
        self.assertEqual(self.output(), {("code started", ENGINEER, "engineer"): 3})
        self.addCleanup(setattr, ps, "answers", ps.answers)
        ps.answers = lambda log: self.fail(f"{log} was read again")
        self.count()
        ps.answers = self._cleanups[-1][1][2]
        self.recorded(d, ("12:00 code started", ENGINEER))              # it goes on, so it is read again
        self.answer(ENGINEER, "12:10", 4)
        self.count()
        self.assertEqual(self.rows("SELECT sum(output_tokens) FROM step_tokens"), [(7000,)])
        self.do("record", "withdraw", "--step", 2, "--reason", "too early")
        self.count()
        self.assertEqual(self.rows("SELECT sum(output_tokens) FROM step_tokens"), [(7000,)])

    def test_an_answer_belongs_where_it_began(self):
        self.recorded(self.folder("dark-mode"), ("10:00 code started", ENGINEER), ("11:00 code ready", ENGINEER))
        self.answer(ENGINEER, "10:59", 1, id="msg_call")            # it records the step, so its last part is later
        self.answer(ENGINEER, "11:01", 2, id="msg_call")
        self.count()
        self.assertEqual(self.output(), {("code started", ENGINEER, "engineer"): 2})

    def test_the_tokens_of_a_withdrawn_step_go_to_the_one_before(self):
        d = self.folder("dark-mode")
        self.recorded(d, ("10:00 code started", ENGINEER), ("11:00 code ready", ENGINEER), ("11:05 code ready", ENGINEER),
                      ("11:30 code accepted", self.EXPERT))
        self.answer(self.EXPERT, "11:10", 3)
        self.count()
        self.assertEqual([r[0] for r in self.rows("SELECT step_id FROM step_tokens WHERE output_tokens IS NOT NULL")], [3])
        self.do("record", "withdraw", "--step", 3, "--reason", "said twice")
        self.count()
        self.assertEqual([r[0] for r in self.rows("SELECT step_id FROM step_tokens WHERE output_tokens IS NOT NULL")], [2])
        self.assertEqual(self.hours("tokens_used"), (3333,))
        for log in self.agents.rglob("agent-*.jsonl"):
            log.unlink()
        self.do("record", "withdraw", "--step", 2, "--reason", "wrong folder")
        self.assertEqual(self.hours("tokens_used"), (3333,), "what was read is not lost with the log")
        self.count("21:00")
        self.assertEqual(self.hours("tokens_used"), (3333,))

    def test_a_withdrawal_makes_a_finished_assignment_be_read_again(self):
        self.recorded(self.folder("dark-mode"), ("10:00 code started", ENGINEER), ("11:00 code ready", ENGINEER),
                      ("11:10 code accepted", self.EXPERT), ("12:00 code accepted", self.EXPERT))
        self.answer(self.EXPERT, "11:05", 3)
        self.answer(self.EXPERT, "11:40", 5)
        self.count()
        self.assertEqual(self.hours("tokens_used"), (8888,))
        self.do("record", "withdraw", "--step", 4, "--reason", "said twice")
        self.count("21:00")
        self.assertEqual(self.hours("tokens_used"), (3333,), "what came after the true end is not the ticket's")

    def test_a_copied_conversation_counts_only_what_is_new_in_it(self):
        self.recorded(self.folder("dark-mode"), ("10:00 code started", ENGINEER))
        self.answer(ENGINEER, "10:30", 1, id="msg_first")
        self.answer(self.HELPER, "10:30", 1, id="msg_first", parent=ENGINEER)
        self.answer(self.HELPER, "10:40", 2, parent=ENGINEER)
        self.count()
        self.assertEqual(self.output(), {("code started", ENGINEER, "engineer"): 1, ("code started", self.HELPER, "engineer's helper"): 2})

    def test_the_engineer_of_a_verdict_is_found_without_a_step_of_his_own(self):
        d = self.folder("dark-mode")
        self.recorded(d, ("10:00 code started", None), ("11:00 code ready", None))
        self.db().execute("INSERT INTO engagements VALUES ('ada/dark-mode', 'ada', ?, 'example-model', 'high')", (SECOND,))
        self.answer(SECOND, "10:30", 3)
        self.count()
        self.assertEqual(self.output(), {("code started", SECOND, "engineer"): 3})


class WithTracker(Case):
    """An install whose tracker is the fake one."""

    def setUp(self):
        super().setUp()
        os.environ.pop("XDG_CONFIG_HOME", None)     # a timer of the machine's own user is not this install's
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

    def test_what_a_later_version_has_stored_is_skipped_and_stays(self):
        """Two works with the same steps, and in one of them steps, fields and a table that only a later version knows."""
        later = [(0, "tests planned", "09:00"), (90, "audit started", "11:05"), (91, "code paused", "11:06"), (92, "end to end tests started", "11:07")]

        def store_later(folder, *steps):
            with contextlib.closing(connect(self.path)) as db:
                db.executemany("INSERT INTO steps (step_id, assignment, step, happened_at, agent, weight, recorded_by_subagent_id) VALUES (?, ?, ?, ?, 'ada', 7, ?)",
                               [(n, folder, step, f"{at(when):%Y-%m-%d %H:%M:%S}", ENGINEER if n else None) for n, step, when in steps])
        for code, name in (("7F4", "without"), ("7F3", "with")):
            self.ticket(code)
            d = self.folder(name, code)
            self.steps(d, "10:00 code started", "11:00 code ready")
            if name == "with":
                with contextlib.closing(connect(self.path)) as db:
                    db.execute("ALTER TABLE steps ADD COLUMN weight INTEGER")
                    db.execute("CREATE TABLE of_a_later_version (name TEXT) STRICT")
                    db.execute("ALTER TABLE questions ADD COLUMN asked_team TEXT")
                    db.executemany("INSERT INTO questions (assignment, asked_team, asked_at, wait_ended_at, agent) VALUES ('ada/with', 'night', ?, ?, 'ada')",
                                   [("2027-01-11 11:10:00", "2027-01-11 11:20:00"), ("2027-01-11 11:30:00", None)])
                store_later("ada/with", *later)
            self.steps(d, "12:00 code declined", "13:00 code ready", "14:00 code accepted")
        store_later("ada/with", (190, "audit accepted", "15:00"))
        later.append((190, "audit accepted", "15:00"))
        store_later("ada/only", (191, "audit accepted", "10:00"))
        self.time = at("16:00")
        self.answer(ENGINEER, "11:06", 1)       # who recorded only what this version does not know has no part in it
        self.fill("--apply")
        self.assertEqual(len(self.writes()), 2)
        kept = store.open_store(ps.database())
        self.addCleanup(kept.close)
        mine, plain = ({k: v.replace("ada/without", "ada/with") if isinstance(v, str) else v
                        for k, v in ps.statistics(kept, code).items() if k != "ticket_code"} for code in ("7F3", "7F4"))
        self.assertEqual(mine, plain)
        self.assertEqual((plain["code_review_rounds"], plain["implementation_hours"]), (2, 2))
        shown = self.do("show", "7F3")
        self.assertTrue(all(step in shown for _, step, _ in later), shown)
        self.assertNotIn("None of this goes to the tracker", shown)
        self.assertIn("no person was asked", self.do("record", "answer", "--question", 2, "--dropped"))
        self.assertEqual(self.rows("SELECT asked_team, wait_ended_at FROM questions WHERE question_id = 2"), [("night", "2027-01-11 16:00:00")])
        only = self.folder("only", "7F5")
        self.assertIn("(7F5)", self.step("15:00", "code started", only))        # the first step that this version knows is a start
        store_later("ada/only", (290, "code paused", "15:01"))
        self.be("ben")
        self.assertIn("ada started it", self.step("15:02", "code started", only))
        self.be("ada")
        with store.writing(kept):
            kept.set_tokens("ada/with", SECOND, "expert", {(93, "m1"): [1, 2, 3, 4]}, "2027-01-11 16:00:00")
        self.do("record", "withdraw", "--step", 93, "--reason", "it was none")
        self.assertEqual(self.rows("SELECT step_id FROM step_tokens"), [(7,)], "its tokens stand with the last step that this version knows")
        self.assertEqual(self.rows("SELECT step_id, step, weight FROM steps WHERE weight IS NOT NULL AND assignment = 'ada/with' ORDER BY step_id"),
                         [(n, step, 7) for n, step, _ in later])

    def test_the_lines_begin_at_the_first_step_this_version_knows(self):
        d = str(self.repository())
        self.write("a.py", 3)
        self.step("10:00", "code started", d)
        with contextlib.closing(connect(self.path)) as db:
            db.execute("INSERT INTO steps (step_id, assignment, step, happened_at, agent, git_commit, git_base_commit) "
                       "SELECT 0, assignment, 'tests planned', '2027-01-11 09:00:00', agent, git_base_commit, git_base_commit || '' FROM steps")
        self.write("b.py", 5)
        self.step("11:00", "code ready", d)
        self.assertEqual(self.rows("SELECT step_id, branch_lines_added, lines_added FROM steps ORDER BY step_id"), [(0, None, None), (1, 0, 5), (2, 5, None)])

    def fill(self, *argv, code=0):
        self.server.requests.clear()
        return self.do("fill", *argv, code=code)

    def writes(self):
        return [p.rsplit("/", 1)[1] for m, p in self.server.writes if m == "PATCH"]

    def built(self, code="7F3", name="a", hours=3):
        self.steps(self.folder(name, code), "10:00 code started", f"{10 + hours}:00 code ready", f"{10 + hours}:30 code accepted")


class Fill(WithTracker):
    def test_what_waited_for_the_database_comes_in_first_and_what_was_not_taken_is_named_every_night(self):
        self.ticket("7F3")
        folder = self.path.with_suffix(".waiting")
        with mock.patch.object(store, "BUSY_SECS", 0.1), contextlib.closing(connect(self.path)) as db:
            db.execute("BEGIN IMMEDIATE")
            self.do("record", "code-started", "--in", self.folder("a"))
            (folder / "20270111T000000.000000Z-1.json").write_text("{")
        for n in range(2):
            said = self.fill()
            self.assertEqual("LIST BROUGHT IN: code started" in said, n == 0)
            self.assertIn("20270111T000000.000000Z-1.refused waited and was not taken", said)
        self.assertEqual(self.rows("SELECT step, happened_at FROM steps"), [("code started", "2027-01-11 09:00:00")])

    def test_it_counts_lines_and_tokens_which_may_shrink_and_never_vanish(self):
        row, d = self.ticket("7F3"), self.repository()
        self.addCleanup(setattr, ps, "count_lines", ps.count_lines)
        count, ps.count_lines = ps.count_lines, lambda *_: None         # none of the steps could count
        self.steps(d, "10:00 code started")
        self.write("a.py", 12)
        log = self.answer(ENGINEER, "11:00", 2)
        self.steps(d, "12:00 code ready", "12:30 code accepted")
        self.db().execute("UPDATE steps SET recorded_by_subagent_id = ? WHERE step_id = 1", (ENGINEER,))
        ps.count_lines = count
        self.fill("--apply")
        self.assertEqual([self.on(row, f) for f in ("lines_of_code_changed", "tokens_used")], [12, 2222])
        self.assertIn("implementation 2h, 2.2k tokens, 12 lines added - ", self.on(row, "steps_in_order"))
        self.db().execute("INSERT INTO assignment_tickets VALUES ('ada/dark-mode', '7F4')")
        self.assertNotIn("left alone", self.fill("--apply"))
        self.assertEqual([self.on(row, f) for f in ("lines_of_code_changed", "tokens_used", "implementation_hours")], [6, 1111, 2])
        log.unlink()
        self.db().execute("UPDATE step_tokens SET " + ", ".join(f"{f} = NULL" for f in ps.TOKENS))
        said = self.fill("--apply")
        self.assertIn(f"7F3 was left alone: {self.names['tokens_used']} would become empty.", said)
        self.assertEqual(self.on(row, "tokens_used"), 1111)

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
            "request_wording": WORDS, "product_roadmap": "Settings", "copied_at": "2027-01-12 02:00:00", "asked_at": "2027-01-04 10:20:00", "summary": ""})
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
        self.assertIn("Nothing recorded for: plan writing, plan review, tests, questions, lines of code, tokens.", self.on(mine, "measurement_notes"))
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
        self.steps(wrong, "10:00 plan started", "10:30 plan ready", "11:00 plan accepted")      # the withdrawn step used nothing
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
            other = connect(self.path)
            other.execute("PRAGMA busy_timeout = 50")
            with store.writing(other):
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
        self.steps(self.folder("a", "7B12"), "15:00 code declined")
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

    def copies(self, *names):
        """The folder of the backups, with these files in it."""
        d = self.agents / "ada/state/process-statistics"
        d.mkdir(parents=True, exist_ok=True)
        for name in names:
            (d / name).write_text(name)
        return d

    def a_year(self):
        return [f"{at('08:00') - timedelta(hours=n):%Y-%m-%dT%H}.sqlite3" for n in range(365 * 24)]

    def test_of_a_year_of_hours_the_right_backups_are_left(self):
        others = ["monday.sqlite3", "2026-05-05.sqlite3", "2026-05-05T05.sqlite3.old", "2026-05-05T05-mine.sqlite3", "notes.txt"]
        d = self.copies(*self.a_year(), *others)
        self.time = at("09:30")
        self.assertIn(f"BACKED UP to {d}/2027-01-11T09.sqlite3", self.do("backup"))
        hours = [f"2027-01-10T{h:02}" for h in range(10, 24)] + [f"2027-01-11T{h:02}" for h in range(10)]
        days = [f"2026-12-{n}T00" for n in (29, 30, 31)] + [f"2027-01-{n:02}T00" for n in range(1, 11)]     # the 14th is among the hours
        self.assertEqual(sorted(p.name for p in d.iterdir()), sorted([f"{h}.sqlite3" for h in hours + days] + others))

    def test_a_day_keeps_its_first_backup_whenever_that_was(self):
        d = self.copies("2027-01-08T17.sqlite3", "2027-01-08T18.sqlite3", "2027-01-03T23.sqlite3", *(f"2027-01-10T{h:02}.sqlite3" for h in range(24)))
        self.do("backup")
        self.assertEqual([p.name[8:13] for p in sorted(d.iterdir())], ["03T23", "08T17", *(f"10T{h:02}" for h in range(24)), "11T09"],
                         "10T00 is no longer one of the newest 24, and stays as the first of its day")

    def test_both_commands_make_the_same_backup_and_a_damaged_database_never_replaces_one(self):
        self.ticket("7F3")
        self.built()
        self.time = at("02:00", 12)
        self.fill("--apply")
        d = self.copies()
        file = d / "2027-01-12T02.sqlite3"
        self.assertEqual([p.name for p in d.iterdir()], [file.name])
        with_fill = connect(file, "ro")
        self.addCleanup(with_fill.close)
        rows = {t: with_fill.all_rows(t) for t in store.TABLES}
        self.assertEqual(len(rows["steps"]), 3)
        file.unlink()
        self.do("backup")
        alone = connect(file, "ro")
        self.addCleanup(alone.close)
        self.assertEqual({t: alone.all_rows(t) for t in store.TABLES}, rows)
        self.assertEqual((file.stat().st_mode & 0o777, d.stat().st_mode & 0o777), (0o600, 0o700))
        self.copies(*self.a_year())
        before = {p.name: p.read_bytes() for p in d.iterdir()}
        db = self.db()
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        size = os.path.getsize(self.path)
        with open(self.path, "r+b") as f:
            f.seek(4096 * 2)
            f.write(b"\xff" * (size - 4096 * 2))
        self.assertIn("nothing was read, written or backed up", self.do("backup", code=3))
        self.fill("--apply", code=3)
        self.assertEqual({p.name: p.read_bytes() for p in d.iterdir()}, before)
        self.assertEqual(self.server.requests, [])

    def test_what_a_killed_backup_left_goes_and_one_at_work_is_let_be(self):
        d = self.copies(".2027-01-11T05.sqlite3.77.tmp", ".2027-01-11T05.sqlite3.77.tmp-journal", ".2027-01-11T09.sqlite3.78.tmp", ".mine.tmp")
        for name in (".2027-01-11T05.sqlite3.77.tmp", ".2027-01-11T05.sqlite3.77.tmp-journal", ".mine.tmp"):
            os.utime(d / name, (time.time() - 3700,) * 2)
        self.do("backup")
        self.assertEqual(sorted(p.name for p in d.iterdir()), [".2027-01-11T09.sqlite3.78.tmp", ".mine.tmp", "2027-01-11T09.sqlite3"])

    def test_several_backups_at_once(self):
        d = self.copies(*self.a_year())
        running = [subprocess.Popen([sys.executable, "-B", str(HERE / "process_statistics.py"), "backup"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                   for _ in range(6)]
        self.assertEqual([(p.communicate(timeout=120)[0][:13], p.returncode) for p in running], [("BACKED UP to ", 0)] * 6)
        self.assertEqual([p.name for p in d.iterdir() if p.name.startswith(".")], [])
        for file in d.iterdir():
            if file.read_bytes()[:6] == b"SQLite":
                with contextlib.closing(connect(file, "ro")) as db:
                    self.assertIsNone(db.damage())

    def test_the_night_says_when_the_hourly_backup_has_stopped(self):
        self.copies("2027-01-11T05.sqlite3")
        self.time = at("08:00")
        self.assertNotIn("hourly backup", self.fill(), "where nobody installed the timer, nobody misses it")
        unit = ps.services.unit_dir() / ps.TIMER
        unit.parent.mkdir(parents=True)
        unit.write_text("")
        self.assertIn("LIST the hourly backup has stopped: the newest in", self.fill("--apply"))
        self.assertNotIn("hourly backup", self.fill(), "that run made one itself")
        self.time = at("10:59")
        self.assertNotIn("hourly backup", self.fill())
        self.time = at("11:00")
        self.assertIn("2027-01-11T08 UTC", self.fill())
        (self.copies() / "2027-01-11T05.sqlite3").unlink()
        (self.copies() / "2027-01-11T08.sqlite3").unlink()
        self.assertIn("is none at all", self.fill())
        self.copies("2027-01-11T11.sqlite3")
        self.assertNotIn("hourly backup", self.fill())
        (self.copies("2028-01-11T11.sqlite3", "2027-02-30T05.sqlite3") / "2027-01-11T11.sqlite3").unlink()
        self.assertIn("is none at all", self.fill(), "a clock that was wrong once does not hide it")

    def test_the_night_says_when_measuring_has_stopped_and_who_never_answered(self):
        self.time = at("09:00")
        self.assertNotIn("measur", self.fill(), "where the config names no machines, nobody misses a look")
        self.cfg["machines"] = [{"name": "Server", "storage_path": "/"}, {"name": "Mac", "storage_path": "/Users", "ssh": "ada@mac.example.com"}]
        self.save()
        self.assertIn("LIST measuring the machines has stopped: the newest row is older than a day, or there is none", self.fill())
        row = {"machine": "Server", "not_measured_because": None}
        with store.writing(db := self.db()):
            db.add_measurements([{**row, "measured_at": "2027-01-10 09:05:00"}, {**row, "measured_at": "2027-01-11 09:00:00"},
                                 {"machine": "Mac", "measured_at": "2027-01-11 08:55:00", "not_measured_because": "timed_out"},
                                 {"machine": "Mac", "measured_at": "2027-01-11 09:00:00", "not_measured_because": "unreachable"}])
        out = self.fill()
        self.assertIn("LIST Mac has no numbers of the last day: timed_out, unreachable", out)
        self.assertEqual(out.count("last day"), 1)
        self.time = at("09:11")
        self.assertIn("LIST measuring the machines has stopped: the newest row is of 2027-01-11 09:00:00 UTC", out := self.fill())
        self.assertNotIn("last day", out, "one line is enough")
        self.time = at("09:10:59")
        self.assertNotIn("has stopped", self.fill())
        self.cfg["machines"].append({"name": "New", "storage_path": "/"})
        self.save()
        self.assertIn("LIST New has no numbers of the last day: nobody looked", self.fill())

    def test_a_slow_tracker_is_no_reason_to_miss_a_look(self):
        """It takes 12 minutes to answer, and the timer goes on meanwhile. The control: when the timer does not, that is said."""
        self.cfg["machines"] = [{"name": "Server", "storage_path": "/"}]
        self.save()
        read = ps.read_tracker

        def look(when):
            self.time = at(when)
            with store.writing(db := self.db()):
                db.add_measurements([{"machine": "Server", "measured_at": f"2027-01-11 {when}:00"}])

        def slowly(meanwhile):
            def reading(*what):
                for when in meanwhile:
                    look(when)
                self.time = at("09:12")
                return read(*what)
            return mock.patch.object(ps, "read_tracker", reading)
        look("09:00")
        with slowly([]):
            self.assertIn("measuring the machines has stopped", self.fill())
        self.time = at("09:00")
        with slowly(["09:05", "09:10"]):
            self.assertNotIn("has stopped", self.fill())

    def test_names_from_the_future_cost_no_backup(self):
        """A day of a wrong clock leaves 24 of them."""
        future = [f"2028-03-01T{h:02}.sqlite3" for h in range(24)]
        d = self.copies(*self.a_year(), *future)
        self.time = at("09:30")
        self.do("backup")
        left = sorted(p.name for p in d.iterdir())
        self.assertEqual([n for n in left if n > "2027-01-12"], future)
        self.assertEqual([n[:13] for n in left if n < "2027-01-12"][-24:],
                         [f"2027-01-10T{h:02}" for h in range(10, 24)] + [f"2027-01-11T{h:02}" for h in range(10)])
        self.assertEqual(len(left), 37 + 24)

    def test_the_unit_backs_up_into_the_home_it_names(self):
        """Its own lines, in an environment as bare as systemd's, filled in as the instruction does it."""
        text = (HERE / "installation/process-statistics-backup.service.example").read_text()
        for blank, value in (("<agent-home>", self.agents / "ada"), ("<fleet>", HERE.parents[2])):
            self.assertIn(blank, (HERE / "installation/INSTRUCTION.md").read_text())
            text = text.replace(blank, str(value))
        lines = [x for x in text.splitlines() if not x.startswith("#")]
        [variable] = [x.partition("=")[2] for x in lines if x.startswith("Environment=")]
        [command] = [x.partition("=")[2] for x in lines if x.startswith("ExecStart=")]
        bare = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin", "HOME": str(self.home), **dict([variable.split("=", 1)])}
        host = self.home / ".config/agent-fleet"
        host.mkdir(parents=True)
        shutil.copy(os.environ["FLEET_HOST_CONFIG"], host / "host.json")
        python, *rest = command.split()
        self.assertEqual(python, "/usr/bin/python3")
        self.be("ben")
        done = subprocess.run([sys.executable, *rest], env=bare, cwd=self.home, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout[:13]), (0, "BACKED UP to "), done.stderr)
        self.assertEqual(len(list(self.copies().glob("*.sqlite3"))), 1)
        self.assertTrue((HERE / f"installation/{ps.TIMER}.example").is_file())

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
        # An errand. Nobody promised a verdict there, but a person may still owe an answer.
        self.steps(self.folder("errand", "none"), "10:00 code started", "10:10 security review started")
        self.do("record", "question", "--in", self.folder("errand", "none"), "--agent", "ada")
        self.do("record", "question", "--in", self.folder("errand", "none"), "--person", PERSON, "--message", message(at("10:01")))
        self.be("ben")
        self.steps(self.folder("a"), "10:30 security review started", "10:35 tests started", "10:40 tests ready")
        self.do("record", "question", "--in", self.folder("a"), "--agent", "ada")
        self.be("ada")
        self.steps(self.folder("a"), "10:50 code ready", "10:55 code declined")
        self.time = at("12:00", 12)
        early = self.fill()
        self.assertNotIn("open since", early, "the control: two days are not three")
        self.assertIn("FORGOTTEN ada: ada/b has steps and no ticket: if its work is new, add `tickets:`", early)
        self.time = at("12:00", 15)
        out = self.fill()
        for line in ("ada: ada/a (7F3): implementation open since 2027-01-11 10:55 UTC", "ben: ada/a (7F3): security review open since 2027-01-11 10:30 UTC",
                     "ben: question 4 (ada/a (7F3)) open since", "ada: question 3 (ada/errand (no ticket)) open since", "ada: ada/b (no ticket): plan writing open since",
                     "ada: question 1 (ada/a (7F3)) open since", "Ada: 7F3 was merged on 2027-01-12 with no accepted code recorded"):
            self.assertIn(f"FORGOTTEN {line}", out)
        self.assertNotIn("b has steps and no ticket", out, "nobody is asked about it for ever")
        self.assertEqual((early.count("errand"), out.count("errand")), (0, 1))
        self.assertNotIn("writing tests", out, "they are written")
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


class Waits(WithTracker):
    """One ticket waits for another one."""
    DROPPED = {"rich_text": [{"text": {"content": "Dropped: a menu"}}]}

    def setUp(self):
        super().setUp()
        self.cfg["page"] = {**Copies.PAGE}
        self.save()
        self.page = {code: self.ticket(code) for code in ("6F1", "6F2", "6F3", "6F4")}
        self.page["6F8"] = self.ticket("6F8", **{"Merged at": {"date": {"start": "2027-01-10"}}})
        self.page["6F9"] = self.ticket("6F9", **{"Short description": self.DROPPED})
        self.fill()

    def wait(self, awaited, folder, when="10:00", what="waits-for", code=0, flag="--in"):
        self.time = at(when)
        return self.do("record", what, awaited, flag, folder, code=code)

    def kept(self):
        return self.rows("SELECT wait_id, waiting_ticket_code, awaited_ticket_code, began_at, ended_at, agent FROM ticket_waits WHERE withdrawn_reason IS NULL ORDER BY 1")

    def test_a_folder_waits_and_waits_no_longer(self):
        both = self.folder("two", "6F1, 6F2")
        said = self.wait("6f3", both)
        self.assertIn("6F1 waits for 6F3: wait 1. 6F2 waits for 6F3: wait 2. It ends by itself when 6F3 is finished.", said)
        self.assertEqual(self.kept(), [(1, "6F1", "6F3", "2027-01-11 10:00:00", None, "ada"), (2, "6F2", "6F3", "2027-01-11 10:00:00", None, "ada")])
        self.assertIn("6F1 waited for 6F3 from 2027-01-11 10:00 to 2027-01-11 12:00 UTC.", self.wait("6F3", "6F1", "12:00", "wait-over", flag="--ticket"))
        self.assertIn("6F1 waits for 6F3: wait 3.", self.wait("6F3", both, "13:00"), "the other one waits already, and this one again")
        self.assertEqual([w[4] for w in self.kept()], ["2027-01-11 12:00:00", None, None])
        self.do("record", "withdraw", "--wait", 2, "--reason", "it never did")
        self.assertEqual([w[0] for w in self.kept()], [1, 3])
        self.assertIn("wait 2 was withdrawn already", self.do("record", "withdraw", "--wait", 2, "--reason", "x", code=2))
        self.assertIn("there is no wait 9", self.do("record", "withdraw", "--wait", 9, "--reason", "x", code=2))
        self.assertEqual(self.rows("SELECT * FROM assignment_tickets"), [], "a wait says nothing about a folder")

    def test_what_cannot_be_is_refused(self):
        one = self.folder("one", "6F1")
        self.wait("6F2", one)
        self.wait("6F3", self.folder("two", "6F2"))
        for awaited, folder, why in (("6F1", one, "6F1 cannot wait for itself"), ("6F5", one, "the copy of the tracker has no 6F5"), ("6F8", one, "6F8 is finished"), ("6F9", one, "6F9 is dropped"),
                                     ("6F4", self.folder("none", None), "ada/none is for no ticket"), ("6F4", self.folder("errand", "none"), "ada/errand is for no ticket"), ("6F2", one, "6F1 waits for 6F2 already"),
                                     ("6F1", self.folder("two", "6F2"), "6F1 waits for 6F2 already, so both"), ("6F1", self.folder("three", "6F3"), "6F1 waits for 6F3 already, so both"),
                                     ("6F4", self.folder("done", "6F8"), "6F8 is finished or dropped"), ("6F2, 6F3", one, "is no ticket code"), ("none", one, "is no ticket code")):
            with self.subTest(why):
                self.assertIn(why, self.wait(awaited, folder, code=2))
        self.assertIn("give one --in", self.do("record", "waits-for", "6F4", "--in", one, "--in", self.folder("two", "6F2"), code=2))
        self.assertIn("6F1: no wait for 6F4 is open", self.wait("6F4", one, what="wait-over", code=2))
        self.assertEqual([w[1:3] for w in self.kept()], [("6F1", "6F2"), ("6F2", "6F3")])

    def test_what_is_finished_ends_a_wait(self):
        one, three = self.folder("one", "6F1"), self.folder("three", "6F3")
        self.wait("6F2", one)
        self.wait("6F4", three)
        self.server.fill(self.server.rows[self.page["6F2"]], {"Status": {"select": {"name": "merged"}}})
        self.server.fill(self.server.rows[self.page["6F3"]], {"Merged at": {"date": {"start": "2027-01-11"}}})
        self.wait("6F2", one, "10:30", "waits-for", 2)       # until the next copy
        self.time = at("11:00")
        self.fill()
        for awaited, folder in (("6F2", one), ("6F4", three)):
            self.assertIn("is open", self.wait(awaited, folder, "12:00", "wait-over", 2))

    def test_a_changed_code_and_every_status(self):
        self.wait("6F2", self.folder("one", "6F1"))
        self.server.fill(self.server.rows[self.page["6F2"]], {"Code": {"title": [{"text": {"content": "8F2"}}]}, "Status": {"select": {"name": "merged"}}})
        self.time = at("11:00")
        self.fill()
        self.assertEqual([w[1:3] for w in self.kept()], [("6F1", "8F2")])
        said = self.rows("SELECT status, first_seen_at FROM ticket_statuses WHERE notion_page_id = ? ORDER BY 2", self.page["6F2"])
        self.assertEqual([x[0] for x in said][1:] + [said[1][1]], ["merged", "2027-01-11 11:00:00"])
        self.time = at("12:00")
        self.fill()
        self.assertEqual(self.rows("SELECT count(*) FROM ticket_statuses"), [(7,)], "six pages, and one that changed")

    def test_the_nightly_list_names_a_wait_for_a_dropped_ticket(self):
        self.be("ben")
        self.wait("6F2", self.folder("one", "6F1", "ben"))
        self.wait("6F2", self.folder("three", "6F3", "ben"))
        self.be("ada")
        self.assertNotIn("waits for", self.fill())
        for code in ("6F2", "6F3"):
            self.server.fill(self.server.rows[self.page[code]], {"Short description": self.DROPPED})
        said = self.fill()
        self.assertIn("FORGOTTEN ben: 6F1 waits for 6F2, which was dropped: `record wait-over 6F2 --ticket 6F1`", said)
        self.assertNotIn("6F3 waits for", said, "that one was dropped itself")
        self.wait("6F2", "6F1", what="wait-over", flag="--ticket")
        self.assertNotIn("waits for", self.fill())


class Copies(WithTracker):
    """What `fill` copies for a page alone. What each reader takes from its source is in sources.test.py; here is what the program makes of it."""

    def setUp(self):
        super().setUp()
        self.working_hours(f"Grace Example | {PERSON} | America/Toronto | mon-fri | 09:00-17:00", "Cleo | slack:UEXAMPLECLEO | UTC | mon-fri | 09:00-17:00")
        self.be("ben")
        self.be("ada")
        self.time = at("16:00")

    def copied(self, *argv):
        """The sentences of a run. Nothing may fail unless the case says so."""
        said = self.fill(*argv)
        self.assertNotIn("is not complete", said)
        return said

    def complete(self):
        return dict(self.rows("SELECT copied_table, complete_until FROM copies"))

    def table_of(self, *fields, table, order="1"):
        return self.rows(f"SELECT {', '.join(fields)} FROM {table} ORDER BY {order}")

    # -------------------------------------------------------------- Git and the releases

    KINDS = [{"pattern": "\\.md$", "kind": "documents and plans"}, {"pattern": "^e2e/", "kind": "e2e tests"}, {"pattern": "^tests/", "kind": "unit tests"}]

    def landing(self):
        """The install as a clone of a server's repository, and beside it the clone of another agent."""
        self.origin, self.made = self.tmp / "server", 0
        self.origin.mkdir()
        self.git(self.origin, "init", "-q", "-b", "main")
        self.commit(self.origin, "first", app=1)
        self.git(self.install, "init", "-q", "-b", "main")
        self.git(self.install, "remote", "add", "origin", str(self.origin))
        self.git(self.install, "fetch", "-q", "origin")
        self.git(self.install, "reset", "-q", "origin/main")
        self.cfg["landed_work"] = {"branch": "origin/main", "agent_in_first_line": "^(\\w+): ", "kinds": self.KINDS}
        self.cfg["lines_of_code"] = {"long_lived_branches": ["origin/main"], "tests": [], "not_counted": []}
        self.save()

    def commit(self, folder, subject, author="ada", **files):
        """A commit a minute after the last one that adds so many lines to `<name>.py`."""
        self.made += 1
        for name, lines in files.items():
            path = folder / f"{name.replace('__', '/')}.py"
            path.parent.mkdir(exist_ok=True)
            with path.open("a") as f:
                f.writelines(f"{self.made} {n}\n" for n in range(lines))
            self.git(folder, "add", "--", str(path))
        when = f"{int(at('08:00').timestamp()) + self.made * 60} +0000"
        with mock.patch.dict(os.environ, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when):
            self.git(folder, "-c", f"user.name={author}", "commit", "-q", "--allow-empty", "-m", subject)
        return self.git(folder, "rev-parse", "HEAD")

    def worktree_for(self, name, agent="ada", tickets="7F3"):
        d = self.agents / agent / "workspaces" / name
        self.git(self.install, "fetch", "-q", "origin")
        self.git(self.install, "worktree", "add", "-q", "-b", f"{agent}-{name}", str(d), "origin/main")
        (d / "workspace.md").write_text(f"tickets: {tickets}\n")
        return d

    def land(self, folder):
        """The way of agents: main comes into the branch, and main is moved forward to it."""
        self.git(folder, "fetch", "-q", "origin")
        self.git(folder, "merge", "-q", "-m", "main into the work", "origin/main")
        self.git(folder, "push", "-q", str(self.origin), "HEAD:refs/heads/landing")
        self.git(self.origin, "merge", "-q", "--ff-only", "landing")

    def lines_of_work(self):
        return {subject: assignment for subject, assignment in (
            (self.git(self.origin, "log", "-1", "--format=%s", commit), assignment) for commit, assignment in self.rows("SELECT git_commit, assignment FROM landed_lines"))}

    def test_what_landed_and_in_which_work_it_was_made(self):
        self.landing()
        self.ticket("7F3")
        d = self.worktree_for("dark-mode")
        self.step("10:00", "code started", str(d))
        self.commit(d, "Ada: feat: 7F3", app=3, e2e__a=2)
        self.step("11:00", "code ready", str(d))
        self.commit(self.origin, "Ben: other", author="ben", b=5)
        before = self.git(self.install, "rev-parse", "origin/main")
        self.time = at("12:00")
        self.copied()
        self.assertEqual(self.lines_of_work(), {"first": None, "Ben: other": None}, "what has not landed is not counted yet")
        self.assertEqual(self.git(self.install, "rev-parse", "origin/main"), before, "nobody's own branches move under his hands")
        self.land(d)
        self.git(d, "fetch", "-q", "origin", "main")      # and the branch goes on from there, over the work of others
        self.commit(d, "Ada: fix: 7F3 again", app=1)
        self.step("13:00", "code accepted", str(d))
        self.land(d)
        self.copied()
        self.assertEqual(self.lines_of_work(), {"first": None, "Ben: other": None, "Ada: feat: 7F3": "ada/dark-mode", "Ada: fix: 7F3 again": "ada/dark-mode"})
        self.assertEqual(self.rows("SELECT agent, ticket_codes, kind, lines_added FROM landed_lines WHERE ticket_codes IS NOT NULL ORDER BY committed_at, kind"),
                         [("ada", "7F3", "e2e tests", 2), ("ada", "7F3", "implementation", 3), ("ada", "7F3", "implementation", 1)])

    def test_the_first_piece_of_work_keeps_a_commit_and_another_agents_is_not_taken(self):
        self.landing()
        one = self.worktree_for("one")
        self.step("10:00", "code started", str(one))
        self.commit(one, "Ada: from one", app=1)
        self.commit(one, "Ben: a hand from ben", author="ben", b=1)
        self.commit(one, "without a name", author="Somebody", c=1)
        self.step("11:00", "code ready", str(one))
        two = self.worktree_for("two")
        self.git(two, "merge", "-q", "--ff-only", "ada-one")
        self.commit(two, "Ada: from two", app=1)
        self.step("12:00", "code ready", str(two))
        self.land(two)
        self.copied()
        self.assertEqual(self.lines_of_work(), {"first": None, "Ada: from one": "ada/one", "Ben: a hand from ben": None, "without a name": None, "Ada: from two": "ada/two"})

    def test_work_in_another_repository_takes_nothing_from_an_agents_work_here(self):
        """Every step is asked for in its own folder, and in the agent's clone when that is gone. ben has no clone of his own, and that is
        his alone."""
        self.landing()
        theirs, clone, d = self.tmp / "tools", self.tmp / "tools-clone", self.agents / "ada/workspaces/a-tool"
        theirs.mkdir()
        self.git(theirs, "init", "-q", "-b", "main")
        self.commit(theirs, "tools", z=1)
        self.git(self.tmp, "clone", "-q", str(theirs), str(clone))
        self.git(clone, "worktree", "add", "-q", "-b", "a-tool", str(d), "origin/main")
        (d / "workspace.md").write_text("tickets: 7F4\n")
        self.commit(d, "Ada: a tool", z=2)
        self.step("09:00", "code started", str(d))
        for hour, agent, name in ((10, "ben", "kept"), (11, "ben", "gone"), (12, "ada", "stays"), (13, "ada", "goes")):
            self.be(agent)
            d = self.worktree_for(name, agent)
            self.step(f"{hour}:00", "code started", str(d))
            self.commit(d, f"{agent.capitalize()}: {name}", author=agent, app=1)
            self.step(f"{hour}:30", "code ready", str(d))
            self.land(d)
            if name in ("gone", "goes"):
                self.git(self.install, "worktree", "remove", "--force", str(d))
        self.assertIn("LIST ben: where its folder is gone, nobody can say in which work a commit was made: 0 install manifests", self.copied())
        self.assertEqual(self.lines_of_work(), {"first": None, "Ada: stays": "ada/stays", "Ada: goes": "ada/goes", "Ben: kept": "ben/kept", "Ben: gone": None})

    def releases(self):
        """Deploys of the server, as sources.server_releases() is told of them: {commit: the time of its deploy}."""
        self.cfg["server_releases"] = {"workflow": "w.yml", "branch": "origin/live", "job": "server", "version_file": "version.json", "version": "{major}.{minor}",
                                       "name": "{major}.{minor}.{build}", "files": ["^server/"]}
        self.save()
        self.deployed = {}
        self.git(self.origin, "branch", "live")
        since = []

        def answer(folder, path):
            if "/runs?" in path:
                since.append(path.partition("&created=")[2].partition("&")[0])
                return {"workflow_runs": [{"id": n, "head_sha": c, "html_url": f"https://git.example.com/{n}"} for n, c in enumerate(self.deployed)]}
            commit = [*self.deployed][int(path.split("/jobs?")[0].rsplit("/", 1)[1])]
            return {"jobs": [{"name": "server", "conclusion": "success", "completed_at": self.deployed[commit]}]}
        patch = mock.patch.object(ps.sources, "github", answer)
        patch.start()
        self.addCleanup(patch.stop)
        return since

    def deploy(self, commit, when):
        self.deployed[commit] = f"2027-01-11T{when}:00Z"
        self.git(self.origin, "branch", "-f", "live", commit)

    def live(self):
        return {code: live for code, live in self.rows("SELECT code, live_at FROM tickets WHERE code IS NOT NULL")}

    def test_a_ticket_is_live_with_its_last_implementation_and_no_later_note_moves_the_day(self):
        self.landing()
        self.releases()
        for code in ("7F1", "7F2", "7F3", "7F4"):
            self.ticket(code, **{"Status": {"select": {"name": "merged"}}})
        first = self.commit(self.origin, "before all of them", server__a=1)
        self.commit(self.origin, "Ada: 7F1 is built", server__a=1)
        self.commit(self.origin, "Ada: 7F2 is built, with its tests", server__a=1, e2e__a=1, tests__a=1)        # one kind before it and one behind
        self.commit(self.origin, "Ada: 7F4 is built", server__a=1)
        self.commit(self.origin, "Ada: 7F3 is only a test", e2e__a=1)
        built = self.commit(self.origin, "nothing of theirs", server__a=1)
        noted = self.commit(self.origin, "Ada: 7F1 and 7F3, more tests after the release", e2e__a=1)
        self.commit(self.origin, "Ada: 7F2, a test that is not out", e2e__a=1)
        self.commit(self.origin, "Ada: 7F4 is changed again, and that is not out", server__a=1)
        for commit, when in ((first, "11:00"), (built, "12:00"), (noted, "13:00")):
            self.deploy(commit, when)
        self.time = at("14:00")
        self.copied()
        self.assertEqual(self.live(), {"7F1": "2027-01-11 12:00:00", "7F2": "2027-01-11 12:00:00", "7F3": "2027-01-11 13:00:00", "7F4": None}, "7F3 has nothing else, so its last commit counts")

    def test_a_ticket_is_live_with_the_release_that_holds_its_last_commit(self):
        self.landing()
        since = self.releases()
        for code, status, version in (("7F1", "merged", "1.2"), ("7F2", "merged", "1.2"), ("7F3", "merged", "1.2"), ("7F4", "in progress", "1.2"), ("7F5", "merged", "1.1"), ("7F6", "merged", "1.2")):
            self.ticket(code, **{"Status": {"select": {"name": status}}, "Target version": {"select": {"name": version}}})
        first = self.commit(self.origin, "Ada: 7F6 was in the first one", server__a=1)
        self.commit(self.origin, "Ada: 7F1 begins", server__a=1)
        half = self.commit(self.origin, "Ada: 7F4 is not finished", server__a=1)
        self.commit(self.origin, "Ada: 7F1 ends", server__a=1, e2e__a=1)
        self.commit(self.origin, "Ada: 7F5 of an older version", app=1)
        whole = self.commit(self.origin, "Ada: 7F2 changes the app", server__a=1, app=1)
        self.commit(self.origin, "Ada: 7F3 came later", server__a=1)
        for commit, when in ((first, "11:00"), (half, "12:00"), (whole, "13:00")):
            self.deploy(commit, when)
        self.time = at("14:00")
        self.copied()
        self.assertEqual(self.live(), {"7F1": "2027-01-11 13:00:00", "7F2": None, "7F3": None, "7F4": None, "7F5": None, "7F6": None},
                         "7F6: it may have been live before the first release that is known")
        self.assertEqual(self.table_of("git_commit", "version", "server_live_at", "stores_live_at", table="releases", order="server_live_at"),
                         [(c, None, f"2027-01-11 {w}:00", None) for c, w in ((first, "11:00"), (half, "12:00"), (whole, "13:00"))])
        self.assertEqual(since, [""])
        # The stores: the version has to be the ticket's own, because nobody knows the day of 1.1.
        self.git(self.install, "fetch", "-q", "origin")
        said = self.do("record", "release", "1.2", "--live-at", "2027-01-11", "--commit", whole, "--link", "https://git.example.com/1.2")
        self.assertIn(f"1.2: out in the stores since 2027-01-11, commit {whole[:9]}", said)
        self.copied()
        self.assertEqual({c: self.live()[c] for c in ("7F1", "7F2", "7F3", "7F5")}, {"7F1": "2027-01-11 13:00:00", "7F2": "2027-01-11", "7F3": None, "7F5": None})
        self.assertEqual(since[1], "%3E%3D2026-12-28", "later it asks for two weeks: a red deploy can turn green")
        # Said again with a time, it corrects the day, and the tickets follow. What the server's release holds stays.
        self.assertIn("Before it stood there as 2027-01-11", self.do("record", "release", "1.2", "--live-at", "2027-01-11T08:30-05:00", "--commit", whole))
        self.copied()
        self.assertEqual({c: self.live()[c] for c in ("7F1", "7F2")}, {"7F1": "2027-01-11 13:00:00", "7F2": "2027-01-11 13:30:00"})
        self.assertEqual(self.rows("SELECT version, server_live_at, link FROM releases WHERE stores_live_at IS NOT NULL"), [("1.2", "2027-01-11 13:00:00", "https://git.example.com/1.2")])

    def test_without_a_commit_the_day_of_the_merge_decides_and_then_the_only_release(self):
        self.landing()
        commits = [self.commit(self.origin, f"c{n}", app=1) for n in range(3)]
        self.git(self.install, "fetch", "-q", "origin")
        for code, status, version, day in (("7F1", "merged", "1.2", "2027-01-05"), ("7F2", "merged", "1.2", "2027-01-08"), ("7F3", "merged", "1.2", "2027-01-10"), ("7F4", "released", "1.2", None),
                                           ("7F5", "released", "1.3", None), ("7F6", "merged", "1.3", None), ("7F7", "released", "1.4", None)):
            self.ticket(code, **{"Status": {"select": {"name": status}}, "Target version": {"select": {"name": version}}, "Merged at": {"date": day and {"start": day}}})
        for commit, version, day in zip(commits, ("1.2", "1.2", "1.3"), ("2027-01-06", "2027-01-08", "2027-01-09")):
            self.do("record", "release", version, "--live-at", day, "--commit", commit)
        self.copied()
        self.assertEqual(self.live(), {"7F1": "2027-01-06", "7F2": "2027-01-08", "7F3": None, "7F4": None, "7F5": "2027-01-09", "7F6": None, "7F7": None},
                         "7F4: 1.2 came twice. 7F6: it has a release, and nobody says that the ticket was in it")

    def test_a_release_that_cannot_be_right_is_refused(self):
        self.landing()
        commit = self.commit(self.origin, "c", app=1)
        self.do("record", "release", "1.2", "--live-at", "2027-01-05", "--commit", commit, code=2)      # not fetched
        self.git(self.install, "fetch", "-q", "origin")
        for argv, why in ((["1.2", "--live-at", "2027-01-32"], "neither a day"), (["1.2", "--live-at", "2027-01-05T10:00"], "neither a day"), (["1.2", "--live-at", "2027-01-12"], "still to come"),
                          (["<b>", "--live-at", "2027-01-05"], "no version"), (["1.2", "--live-at", "2027-01-05", "--link", "javascript:x"], "no address")):
            with self.subTest(argv):
                self.assertIn(why, self.do("record", "release", *argv, "--commit", commit, code=2))
        self.assertIn("no commit of", self.do("record", "release", "1.2", "--live-at", "2027-01-05", "--commit=--all", code=2))
        self.assertEqual(self.table_of("version", table="releases"), [])
        self.do("record", "release", "1.2", "--live-at", "2027-01-05", "--commit", commit)
        self.assertIn("is there as 1.2, not as 1.3", self.do("record", "release", "1.3", "--live-at", "2027-01-05", "--commit", commit, code=2))

    # -------------------------------------------------------------- what is copied when, and what fails

    def test_an_install_without_these_settings_is_asked_for_nothing_and_says_nothing(self):
        self.copied()
        self.assertEqual(self.complete(), dict.fromkeys(("tickets", "questions", "standstills", "step_tokens"), "2027-01-11 16:00:00"))

    def test_a_source_that_fails_is_named_and_keeps_its_values_and_the_others_go_on(self):
        self.landing()
        self.releases()
        self.time = at("14:00")
        self.copied()
        have = self.table_of("*", table="landed_lines")
        self.commit(self.origin, "Ada: later", app=1)
        self.time = at("15:00")
        with mock.patch.object(ps.sources, "github", side_effect=ps.sources.NoAnswer("GitHub did not answer (HTTP 502)")), \
                mock.patch.object(ps.sources, "standstills", side_effect=OSError), \
                mock.patch.object(ps, "copy_pages", side_effect=KeyError):
            said = self.fill()
        self.assertIn("LIST `releases` is not complete: GitHub did not answer (HTTP 502)", said)
        self.assertIn("LIST `standstills` is not complete: OSError", said)
        self.assertIn("LIST `tickets` is not complete: KeyError", said)
        self.assertEqual(len(self.table_of("*", table="landed_lines")), len(have) + 1)
        late = {t for t, until in self.complete().items() if until != "2027-01-11 15:00:00"}
        self.assertEqual(late, {"releases", "standstills", "tickets"})
        self.assertEqual(self.complete()["releases"], "2027-01-11 14:00:00", "the page says up to when it is right")

    def test_whatever_a_source_raises_the_others_go_on(self):
        """What somebody else wrote can raise anything, and it stands there again in an hour: the copy would never get past it."""
        self.landing()
        self.ticket("7F3")
        with mock.patch.object(ps.sources, "landed_lines", side_effect=re.error("private")), mock.patch.object(ps, "copy_standstills", side_effect=RecursionError), \
                mock.patch.object(ps, "add_working_hours", side_effect=RuntimeError("private")), \
                mock.patch.object(ps, "save_live", side_effect=KeyError), mock.patch.object(ps, "note_gone", side_effect=ZeroDivisionError):
            said = self.fill()
        for words in ("LIST `landed_lines` is not complete: ", "LIST `standstills` is not complete: RecursionError\n", "LIST the working hours of the waits are not known: RuntimeError\n",
                      "LIST nobody could say which tickets went live: KeyError\n", "LIST nobody could say which test runs are gone: ZeroDivisionError\n"):
            self.assertIn(words, said)
        self.assertNotIn("private", said)
        self.assertEqual(self.complete(), dict.fromkeys(("tickets", "questions", "step_tokens"), "2027-01-11 16:00:00"))

    def test_a_database_that_is_away_ends_the_copy_and_a_row_that_it_refuses_only_its_table(self):
        with mock.patch.object(ps, "copy_standstills", side_effect=sqlite3.OperationalError("disk I/O error")):
            self.assertIn("NO VERDICT: the database did not take this", self.fill(code=3))
        self.assertEqual(self.complete(), {}, "nobody can say what is complete")
        with mock.patch.object(ps, "copy_standstills", side_effect=sqlite3.IntegrityError("UNIQUE constraint failed: standstills.agent")):
            self.assertIn("LIST `standstills` is not complete: IntegrityError: UNIQUE", self.fill())
        self.assertEqual({*self.complete()}, {"tickets", "questions", "step_tokens"})

    def test_what_is_complete_is_said_last_and_at_once(self):
        """The page looks for that moment, and it reads everything when it comes."""
        self.landing()
        self.ticket("7F3")
        self.steps(self.folder("a"), "10:00 code started")
        said, set_copied = [], store.Store.set_copied

        def look(db, table, until):
            other = sqlite3.connect(self.path)
            said.append((other.execute("SELECT count(*) FROM copies").fetchone(), db.count_rows("landed_lines"), db.all_rows("tickets")[0]["asked_at"]))
            other.close()
            set_copied(db, table, until)
        with mock.patch.object(store.Store, "set_copied", look):
            self.copied()
        self.assertEqual({*said}, {((0,), 1, "2027-01-04 10:20:00")})
        self.assertEqual(len(said), len(self.complete()))

    def test_only_one_copy_runs_at_a_time(self):
        import fcntl
        with open(self.path.with_suffix(".copying"), "a") as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            self.assertIn("another copy is running, so this one did nothing", self.fill())
            self.assertEqual(self.server.requests, [])
            with mock.patch.object(ps, "COPY_WAITS_SECS", 0.1), mock.patch.object(ps.time, "sleep"):
                self.assertIn("another copy has been running for more than", self.fill("--apply", code=3))
            waited = []

            def then_it_ends(_):
                waited.append(fcntl.flock(other, fcntl.LOCK_UN))
            with mock.patch.object(ps.time, "sleep", then_it_ends):
                self.assertIn("COPIED 0 tickets", self.fill("--apply"))
            self.assertEqual(len(waited), 1)
        self.assertIn("COPIED 0 tickets", self.fill())

    # -------------------------------------------------------------- the pages of the tickets

    def test_when_a_ticket_was_asked_for_and_what_its_page_says_first(self):
        def text(*words, kind="paragraph"):
            return {"type": kind, kind: {"rich_text": [{"plain_text": w} for w in words]}}
        asked = int(at("09:00", 2).timestamp())
        rows = {"7F1": ([text("a heading", kind="heading_2"), text(" "), text("What ", "it is."), text("more")], f"https://chat.example.com/archives/C1/p{asked}000100?thread_ts=1"),
                "7F2": ([], f"https://chat.example.com/archives/C1/p{int(at('09:00', 9).timestamp())}000100"), "7F3": ([text("x" * 900)], "https://chat.example.com/archives/C1")}
        for code, (blocks, link) in rows.items():
            self.server.rows[self.ticket(code, **{"Request link": {"url": link}})]["blocks"] = blocks
        self.copied()
        self.assertEqual(self.table_of("code", "asked_at", "summary", table="tickets"), [
            ("7F1", "2027-01-02 09:00:00", "What it is."), ("7F2", "2027-01-04 10:20:00", ""), ("7F3", "2027-01-04 10:20:00", "x" * 500)],
            "the request, or the page where that is older")
        # Every page is one more question, so it is read again only when it was changed.
        self.time = at("17:00")
        self.copied()
        self.assertEqual([p for _, p in self.server.requests if "/children" in p], [])
        row = next(r for i, r in self.server.rows.items() if r["db"] == self.tasks and self.server.code(i) == "7F2")
        row.update(blocks=[text("Now it says something.")], last_edited_time="2027-01-11T16:58:00.000Z")
        self.copied()
        self.assertEqual([p.split("/")[3] for _, p in self.server.requests if "/children" in p], [row["id"]])
        self.assertEqual(self.rows("SELECT summary FROM tickets WHERE code = '7F2'"), [("Now it says something.",)])
        self.server.on[f"GET /v1/blocks/{row['id']}"] = lambda: (404, {"message": "gone"}, {})
        self.time = at("16:59")
        self.copied()
        self.assertEqual(self.rows("SELECT summary FROM tickets WHERE code = '7F2'"), [("Now it says something.",)], "what cannot be read changes nothing")

    def test_who_found_a_bug_is_copied_where_the_tracker_has_the_field(self):
        source = self.server.dbs[self.tasks]["source"]["properties"]
        source.update(self.server.props({"Found by": {"select": {}}}))
        self.cfg["finder_of_a_bug"] = {"found_by": "Found by"}
        self.save()
        self.ticket("7B1", **{"Found by": {"select": {"name": "Tester"}}})
        self.ticket("7B2")
        self.copied()
        self.assertEqual(self.table_of("code", "found_by", table="tickets"), [("7B1", "tester"), ("7B2", None)])

    def test_a_merge_with_a_time_is_said_with_it_and_one_with_a_day_without(self):
        for code, day, words in (("7F3", "2027-01-11T09:20:00.000-05:00", "merge: 2027-01-11 14:20 UTC"), ("7F4", "2027-01-11", "merge: 2027-01-11, the time is not measured")):
            self.ticket(code, **{"Merged at": {"date": {"start": day}}})
            self.steps(self.folder(code.lower(), code), "10:00 code started", "11:00 code ready")
            self.time = at("16:00")
            said = self.fill()
            self.assertTrue(self.of(code)["steps_in_order"].endswith(words), self.of(code)["steps_in_order"])
            self.assertIn(f"{code} was merged on 2027-01-11 with no accepted code recorded", said)
        self.assertEqual(self.table_of("code", "merged_at", table="tickets"), [("7F3", "2027-01-11 14:20:00"), ("7F4", "2027-01-11")])

    # -------------------------------------------------------------- the logs

    def worked(self, subagent, folder, *minutes, agent="ada"):
        """A subagent's log that names this folder and has a line at each of these times."""
        log = self.agents / agent / ".claude/projects/p/s/subagents" / f"agent-{subagent}.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.with_name(f"agent-{subagent}.meta.json").write_text('{"agentType": "engineer"}')
        with log.open("a") as f:
            for when in minutes:
                f.write(json.dumps({"type": "assistant", "timestamp": f"2027-01-11T{when}:00.000Z", "message": {
                    "content": [{"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": f"cd {self.agents}/{folder.replace('/', '/workspaces/')}"}}]}}) + "\n")
        os.utime(log, (at(minutes[-1]).timestamp(),) * 2)
        return log

    def test_the_hours_of_a_log_that_grew_are_read_anew_and_those_of_a_lost_one_stay(self):
        self.folder("other", None)
        self.steps(self.folder("a"), "10:00 code started")
        one = self.worked("a1", "ada/a", "09:58", "10:01", "10:04")
        self.worked("a2", "ada/other", "10:00", "10:03")
        self.time = at("10:30")
        self.copied()
        hours = ("subagent_id", "assignment", "agent_kind", "began_at", "ended_at")
        first = ("a1", "ada/a", "engineer", "2027-01-11 10:01:00", "2027-01-11 10:04:00")
        other = ("a2", "ada/other", "engineer", "2027-01-11 10:00:00", "2027-01-11 10:03:00")
        self.assertEqual(self.table_of(*hours, table="working_times", order="1, 4"), [first, other], "nothing from before the first recorded step")
        self.worked("a1", "ada/a", "10:07", "10:40")
        self.time = at("11:00")
        read = []
        with mock.patch.object(ps.sources, "working_times", side_effect=lambda log, *more, real=ps.sources.working_times: read.append(log.stem) or real(log, *more)):
            self.copied()
        self.assertEqual(read, ["agent-a1"], "a log that did not change is not read again")
        self.assertEqual(self.table_of(*hours, table="working_times", order="1, 4"), [first[:4] + ("2027-01-11 10:07:00",), other])
        one.unlink()
        self.time = at("12:00")
        self.copied()
        self.assertEqual(len(self.table_of(*hours, table="working_times")), 2)

    def test_a_log_that_cannot_be_read_is_named_until_it_can_be_and_one_that_is_gone_is_not(self):
        self.steps(self.folder("a"), "10:00 code started")
        closed, there = self.worked("a1", "ada/a", "10:01", "10:04"), {"a1": 1, "a2": 1}
        self.worked("a2", "ada/a", "10:00", "10:03")
        logs = self.agents / "ben/.claude/projects/p/s/subagents"
        logs.mkdir(parents=True)
        (logs / "agent-gone.jsonl").symlink_to(self.tmp / "packed-away.jsonl")
        for n in range(1, 5):
            (logs / f"agent-b{n}.jsonl").symlink_to(f"agent-b{n}.jsonl")        # nobody can look at these, not even root
        may_read = os.geteuid() == 0                                    # root reads the other one in spite of its mode
        closed.chmod(0)
        for hour in ("11:00", "12:00", "13:00"):
            self.time = at(hour)
            said = [line for line in self.copied().splitlines() if "cannot be read" in line]
            of_ada = [] if may_read else ["LIST ada: 1 logs of its subagents cannot be read, so their hours are missing: a1. `touch` each of them when it can be read again"]
            self.assertEqual(said, [*of_ada, "LIST ben: 4 logs of its subagents cannot be read, so their hours are missing: b1, b2, b3 and others. `touch` each of them when it can be read again"], hour)
            self.assertEqual(dict(self.rows("SELECT subagent_id, COUNT(*) FROM working_times GROUP BY 1")), there if may_read else {"a2": 1})
            self.assertEqual(self.complete()["working_times"], f"2027-01-11 {hour}:00", "one log does not hold the others up")
        closed.chmod(0o600)
        os.utime(closed, (at("13:30").timestamp(),) * 2)
        self.time = at("14:00")
        self.assertNotIn("LIST ada", self.copied())
        self.assertEqual(dict(self.rows("SELECT subagent_id, COUNT(*) FROM working_times GROUP BY 1")), there)

    def test_the_tickets_of_a_folder_without_a_step_follow_its_line(self):
        for code in ("7F3", "7F4", "7F5"):
            self.ticket(code)
        self.steps(self.folder("a", "7F5"), "10:00 code started")
        folders = {name: self.folder(name, line) for name, line in (("codes", "7F3, 7f4"), ("none", "none"), ("empty", None), ("broken", "7F3 and more"), ("by-hand", None), ("new-code", "7F3"))}
        for n, name in enumerate([*folders, "gone"]):
            (self.agents / "ada/workspaces" / name).mkdir(exist_ok=True)
            self.worked(f"b{n}", f"ada/{name}", "10:00", "10:03")
        shutil.rmtree(self.agents / "ada/workspaces/gone")
        self.time = at("11:00")
        with store.writing(db := self.db()):
            db.set_folder_tickets({"ada/by-hand": ["7F5"]})
        said = self.copied()
        self.assertIn("LIST ada: the `tickets:` line of ada/broken cannot be read: '7F3 and more'", said)
        everything = {"ada/a": ["7F5"], "ada/codes": ["7F3", "7F4"], "ada/none": [], "ada/by-hand": ["7F5"], "ada/new-code": ["7F3"]}
        self.assertEqual(self.db().tickets_of_all_assignments(), everything)
        # A corrected line is followed. `none` never takes away what was said, and a code that nobody knows neither.
        for name, line in (("codes", "7F4"), ("none", "7F3"), ("by-hand", "none"), ("new-code", "9F9"), ("empty", "9F9")):
            self.folder(name, line)
        self.copied()
        self.assertEqual(self.db().tickets_of_all_assignments(), {**everything, "ada/codes": ["7F4"], "ada/none": ["7F3"], "ada/empty": ["9F9"]})
        self.assertEqual(self.rows("SELECT * FROM assignment_tickets"), [("ada/a", "7F5")], "the numbers in the tracker go by what was recorded alone")

    def test_an_account_that_is_used_up_stands_there_once_however_often_it_is_looked_at(self):
        log = self.agents / "ada/.claude/projects/p/main.jsonl"
        log.parent.mkdir(parents=True)

        def say(when, words=None):
            with log.open("a") as f:
                f.write(json.dumps({"type": "assistant", "timestamp": f"{when:%Y-%m-%dT%H:%M:%S}.000Z", "message": {"model": "m", "content": [{"type": "text", "text": words or "x"}]},
                                    **({"isApiErrorMessage": True, "error": "rate_limit"} if words else {})}) + "\n")
            os.utime(log, (when.timestamp(),) * 2)
        for hour in range(0, 6):
            say(at(f"0{hour}:00", 11), "You've hit your limit")
        rows = lambda: self.table_of("agent", "account_used_up_at", "went_on_at", table="standstills")      # noqa: E731
        self.time = at("06:00")
        self.copied()
        self.assertEqual(rows(), [("ada", "2027-01-11 00:00:00", None)])
        say(at("03:00", 13), "You've hit your limit")
        self.time = at("04:00", 13)
        self.copied()       # the last copy was two days ago, and the standstill began before that
        self.assertEqual(rows(), [("ada", "2027-01-11 00:00:00", None)])
        say(at("05:00", 13))
        say(at("05:30", 13), "Please slow down")
        self.time = at("06:00", 13)
        self.assertIn("LIST ada: 1 answers say that the account is used up in words this program does not know", self.copied())
        self.assertEqual(rows(), [("ada", "2027-01-11 00:00:00", "2027-01-13 05:00:00")])

    def test_the_switches_come_from_the_ledger_that_the_other_skill_names(self):
        ledger = self.tmp / "ledger.md"
        ledger.write_text("| When | Agent | From | To |\n|---|---|---|---|\n| 2027-01-11 10:00Z | ada | one@example.com | two@example.com |\n| 2027-01-11 11 | ben | one@example.com | two@example.com |\n| 2027-01-11 25:61Z | ben | one@example.com | two@example.com |\n")
        _testkit.write_json(self.install / ".claude/skills/agent-revive/config.json", {"accounts": {"handover_ledger_file": str(ledger)}})
        self.assertIn("LIST 2 rows that are new in the ledger of account switches have a time that cannot be read", self.copied())
        self.copied()
        self.assertEqual(self.table_of("*", table="account_switches"), [("ada", "2027-01-11 10:00:00")])

    def test_a_run_whose_process_is_gone_is_noted_and_no_other(self):
        d, ended = self.folder("a"), subprocess.Popen([sys.executable, "-c", ""])
        ended.wait()
        begun = int(time.time())
        runs = {"gone": f"{begun}-{ended.pid}", "its own": f"{begun}-{os.getpid()}", "another one's": f"1000000000-{os.getpid()}"}
        for run in runs.values():
            self.call("joined", run, "10:00", d)
        self.call("joined", f"{begun + 1}-{ended.pid}", "10:00", d)
        self.call("ended", f"{begun + 1}-{ended.pid}", "10:30", d)
        real = ps.services.proc_start
        with mock.patch.object(ps.services, "proc_start", lambda pid: float(begun) if pid == os.getpid() else real(pid)):
            self.copied()
        self.assertEqual({r for r, in self.rows("SELECT test_run_id FROM test_runs WHERE found_gone_at = '2027-01-11 16:00:00'")}, {runs["gone"], runs["another one's"]})

    # -------------------------------------------------------------- questions from blockers.md

    def waits(self, *rows, agent="ada", head="| Expected | From | Why | Where | Requested | Last pinged |\n|---|---|---|---|---|---|\n"):
        file = self.agents / agent / "blockers/blockers.md"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(f"<!--\n  what it is\n-->\n\n{head}" + "".join(f"| {r} | 2027-01-11 | - |\n" for r in rows))
        return file

    def questions(self):
        return self.table_of("question_id", "assignment", "coalesce(person_chat_id, asked_agent)", "substr(asked_at, 6, 11)", "substr(wait_ended_at, 6, 11)",
                             "substr(last_seen_in_blockers_at, 6, 11)", table="questions")

    def at_hour(self, when, day=11):
        self.time = at(when, day)
        return self.copied()

    def test_a_row_is_a_question_from_the_first_copy_that_sees_it_until_the_last(self):
        self.ticket("7F3")
        row = "the price for 7F3 | Grace Example (through ben) | because of 7F9 | slack:channel:C1"
        self.waits(row)
        self.at_hour("09:30")
        self.at_hour("10:30")
        self.waits("the price for 7F3, second try | Grace Example | it stands | slack:channel:C1")
        self.at_hour("11:30")
        self.assertEqual(self.questions(), [(1, "blockers.md 7F3", PERSON, "01-11 09:30", None, "01-11 11:30")], "other words are the same row")
        self.waits()
        self.at_hour("12:10")
        self.assertEqual(self.questions(), [(1, "blockers.md 7F3", PERSON, "01-11 09:30", "01-11 12:10", "01-11 11:30")])
        self.assertEqual(self.db().tickets_of_all_assignments(), {"blockers.md 7F3": ["7F3"]})
        self.assertEqual((self.db().tickets_of("blockers.md 7F3"), self.of("7F3")["waiting_for_people_hours"]), ([], None), "the hours on the ticket are measured, and these are not")
        self.waits(row)
        self.at_hour("13:00")
        self.assertEqual([(q[1], *q[3:5]) for q in self.questions()], [("blockers.md 7F3", "01-11 09:30", "01-11 12:10"), ("blockers.md 7F3", "01-11 13:00", None)],
                         "asked again, it is another one, under the same name")

    def test_hours_without_a_copy_count_against_nobody(self):
        self.ticket("7F3")
        self.waits("x 7F3 | ben | w | here")
        self.at_hour("09:00")
        self.waits()
        self.at_hour("14:00")
        self.assertEqual(self.questions(), [(1, "blockers.md 7F3", "ben", "01-11 09:00", "01-11 10:00", "01-11 09:00")])

    def test_the_time_of_its_message_counts_when_it_is_newer_than_the_last_copy(self):
        self.ticket("7F3")
        self.at_hour("09:10")
        old, new = int(at("09:05").timestamp()), int(at("09:20").timestamp())
        self.waits(f"x 7F3 | Cleo | w | slack:channel:C1:{old}.000100", f"y 7F3 | ben | w | https://chat.example.com/archives/C1/p{new}000100")
        self.at_hour("10:00")
        self.assertEqual({q[2]: q[3] for q in self.questions()}, {"slack:UEXAMPLECLEO": "01-11 10:00", "ben": "01-11 09:20"})

    def test_every_question_on_a_ticket_has_the_same_name(self):
        """The page and the contract know this one name."""
        self.ticket("7F3")
        self.waits("x 7F3 | Cleo | w | here")
        self.at_hour("09:00")
        self.waits("x 7F3 | Cleo | w | here", "y 7F3 | Grace Example | w | here")
        self.waits("z 7F3 | Cleo | w | here", agent="ben")
        self.at_hour("10:00")
        self.assertEqual([q[1:4] for q in self.questions()], [("blockers.md 7F3", "slack:UEXAMPLECLEO", "01-11 09:00"), ("blockers.md 7F3", PERSON, "01-11 10:00"),
                                                              ("blockers.md 7F3", "slack:UEXAMPLECLEO", "01-11 10:00")])
        self.assertEqual(self.db().tickets_of_all_assignments(), {"blockers.md 7F3": ["7F3"]})

    def test_somebody_elses_broken_list_makes_no_question_begin_earlier(self):
        """The last copy that read ALL lists can be hours ago. A row that nobody saw in between was not there then, whatever thread it names."""
        for code in ("7F3", "7F4"):
            self.ticket(code)
        self.waits()
        self.waits(agent="ben")
        self.at_hour("09:00")
        self.waits(agent="ben", head="")
        for hour in ("10:00", "11:00", "12:00"):
            self.time = at(hour)
            self.assertIn("LIST `questions` is not complete", self.fill())
        old, new = (int(at(when).timestamp()) for when in ("11:59", "12:01"))
        self.waits(f"x 7F3 | Cleo | w | slack:channel:C1:{old}.000100", f"y 7F4 | Cleo | w | slack:channel:C1:{new}.000100")
        self.time = at("13:00")
        self.fill()
        self.assertEqual({q[1]: q[3] for q in self.questions()}, {"blockers.md 7F3": "01-11 13:00", "blockers.md 7F4": "01-11 12:01"})

    def test_which_rows_count(self):
        for code in ("7F3", "7F4"):
            self.ticket(code)
        self.waits("x 7F3 | Cleo or Grace Example | w | here", "x 7F3 and 7F4 | Cleo | w | here", "x | Cleo | w | here", "x 7F3 | somebody | w | here", "x 9F9 | Cleo | w | here",
                   "x | Cleo | for 7F4 | here", "x 7F3 | CLEO | 7F4 needs it | here", "again 7F3 | Cleo | w | here")
        said = self.at_hour("09:00")
        self.assertIn("Rows of the agents' blockers.md that count for no ticket: ada 5 (2 with no ticket, 1 with nobody we know, 1 with two people, 1 with two tickets)", said)
        self.assertEqual([q[1:3] for q in self.questions()], [("blockers.md 7F4", "slack:UEXAMPLECLEO"), ("blockers.md 7F3", "slack:UEXAMPLECLEO")])

    def test_what_somebody_recorded_takes_the_row_along(self):
        self.ticket("7F3")
        d = self.folder("a")
        self.time = at("09:10")
        self.do("record", "question", "--in", d, "--person", PERSON, "--message", message(at("09:05")))
        self.at_hour("09:30")
        self.assertEqual(self.questions(), [(1, "ada/a", PERSON, "01-11 09:05", None, None)])
        self.at_hour("10:30")
        self.assertEqual(self.questions()[0][4], None, "one that never had a row is never ended by a copy")
        self.waits("x 7F3 | Grace Example | w | here")
        self.at_hour("11:30")
        self.assertEqual(self.questions(), [(1, "ada/a", PERSON, "01-11 09:05", None, "01-11 11:30")])
        self.time = at("11:50")
        self.do("record", "answer", "--question", 1, "--message", message(at("11:45")))
        for hour in ("12:30", "13:30"):
            self.at_hour(hour)
            self.assertEqual(len(self.questions()), 1, "a row that outlives its answer opens nothing")
        self.waits()
        self.at_hour("14:30")
        self.assertEqual(self.questions()[0][4], "01-11 11:45")
        self.waits("x 7F3 | Grace Example | w | here")
        self.at_hour("15:30")
        self.assertEqual([q[3] for q in self.questions()], ["01-11 09:05", "01-11 15:30"], "a new row after that is a new question")

    def test_an_answer_that_came_between_two_copies_and_one_that_was_withdrawn_open_nothing(self):
        self.ticket("7F3")
        d = self.folder("a")
        self.at_hour("09:00")
        self.time = at("09:10")
        self.do("record", "question", "--in", d, "--person", PERSON, "--message", message(at("09:05")))
        self.do("record", "answer", "--question", 1, "--message", message(at("09:09")))
        self.waits("x 7F3 | Grace Example | w | here", "x 7F3 | Cleo | w | here")
        self.at_hour("10:00")
        self.assertEqual([q[2:5] for q in self.questions()], [(PERSON, "01-11 09:05", "01-11 09:09"), ("slack:UEXAMPLECLEO", "01-11 10:00", None)])
        self.do("record", "withdraw", "--question", 2, "--reason", "it was none")
        self.at_hour("11:00")
        self.at_hour("12:00")
        self.assertEqual(len(self.questions()), 2)

    def test_a_recorded_answer_counts_more_than_the_end_that_the_copy_saw(self):
        self.ticket("7F3")
        self.waits("x 7F3 | Grace Example | w | here")
        self.at_hour("14:00")
        self.waits()
        self.at_hour("15:00")
        self.assertEqual(self.rows("SELECT wait_ended_at, working_time_during_wait FROM questions"), [("2027-01-11 15:00:00", "2027-01-11 14:00 to 15:00")])
        self.assertIn("In that person's working hours: 2027-01-11 14:00 to 14:25", self.do("record", "answer", "--question", 1, "--message", message(at("14:25"))))
        self.at_hour("16:00")
        self.assertEqual(self.rows("SELECT wait_ended_at, working_time_during_wait FROM questions"), [("2027-01-11 14:25:00", "2027-01-11 14:00 to 14:25")])
        self.assertIn("nothing was changed", self.do("record", "answer", "--question", 1, "--message", message(at("14:40"))))

    def test_a_list_that_cannot_be_read_ends_nothing_and_opens_nothing(self):
        for code in ("7F3", "7F4"):
            self.ticket(code)
        self.waits("x 7F3 | Cleo | w | here")
        self.waits(agent="ben")
        self.at_hour("09:00")
        for how, break_it in (("no table", lambda: self.waits("x 7F4 | Cleo | w | here", head="")), ("half a row", lambda: self.waits("x 7F4 | Cleo")), ("gone", lambda: self.waits().unlink()),
                              ("no people", lambda: (self.waits("x 7F4 | Cleo | w | here"), self.table.write_text("no table\n")))):
            with self.subTest(how):
                break_it()
                self.waits("x 7F4 | ada | w | here", agent="ben")
                self.time += timedelta(hours=1)
                self.assertIn("LIST `questions` is not complete", self.fill())
                self.assertEqual([q for q in self.questions() if q[0] == 1], [(1, "blockers.md 7F3", "slack:UEXAMPLECLEO", "01-11 09:00", None, "01-11 09:00")])
                self.assertEqual({q[2] for q in self.questions()}, {"slack:UEXAMPLECLEO", "ada"}, "ben's list goes on")
        self.assertEqual(self.complete()["questions"], "2027-01-11 09:00:00")

    def test_an_agent_without_a_list_is_nothing_to_name_and_a_list_nobody_can_read_is(self):
        self.ticket("7F3")
        self.assertEqual(self.copied().count("blockers"), 0)
        self.waits("x 7F3 | Cleo | w | here", head="")
        self.assertIn("LIST `questions` is not complete", self.fill())

    def test_a_folder_with_the_name_of_the_ticket_can_begin_all_the_same(self):
        self.ticket("7F3")
        self.waits("x 7F3 | Cleo | w | here")
        self.at_hour("09:00")
        self.steps(self.folder("7F3"), "10:00 code started")
        self.time = at("10:05")
        self.do("record", "code-ready", "--ticket", "7F3")
        self.assertEqual(self.db().tickets_of("blockers.md 7F3"), [], "no command takes the question along")

    def test_the_nightly_list_leaves_out_what_still_stands_on_the_agents_own_list(self):
        self.ticket("7F3")
        self.time = at("09:10", 4)
        self.do("record", "question", "--in", self.folder("a"), "--person", PERSON, "--message", message(at("09:05", 4)))
        self.waits("x 7F3 | Cleo | w | here")
        self.at_hour("09:30", 4)
        self.assertEqual([line for line in self.at_hour("09:30").splitlines() if "open since" in line], ["FORGOTTEN ada: question 1 (ada/a (7F3)) open since 2027-01-04 09:05:00 UTC"])
        self.assertEqual(len(self.questions()), 2)

    def test_the_working_hours_of_an_open_question_grow_with_every_copy(self):
        self.ticket("7F3")
        self.time = at("14:10")
        self.do("record", "question", "--in", self.folder("a"), "--person", PERSON, "--message", message(at("13:00")))
        worked = lambda: self.rows("SELECT working_time_during_wait, wait_ended_at FROM questions")      # noqa: E731
        self.at_hour("15:00")
        self.assertEqual(worked(), [("2027-01-11 14:00 to 15:00", None)])
        self.at_hour("16:00")
        self.assertEqual(worked(), [("2027-01-11 14:00 to 16:00", None)])
        hours = self.table.read_text()
        self.table.write_text("no table\n")
        self.time = at("16:30")
        self.assertIn("not known, NO VERDICT", self.do("record", "answer", "--question", 1, "--message", message(at("16:20"))))
        self.assertEqual(worked(), [(None, "2027-01-11 16:20:00")], "the hours up to the last copy are not those of the whole wait")
        self.table.write_text(hours)
        self.at_hour("17:00")
        self.assertEqual(worked(), [("2027-01-11 14:00 to 16:20", "2027-01-11 16:20:00")])
        # Somebody records the answer while the copy asks for the hours up to now. Then the hours of the answer count.
        self.time, found = at("17:30"), ps.working_time
        self.do("record", "question", "--in", self.folder("a"), "--person", PERSON, "--message", message(at("17:10")))

        def meanwhile(*asked):
            got = found(*asked)
            with mock.patch.object(ps, "working_time", found):
                self.do("record", "answer", "--question", 2, "--message", message(at("17:20")))
            return got
        self.time = at("18:00")
        with mock.patch.object(ps, "working_time", meanwhile):
            self.copied()
        self.assertEqual(worked()[1], ("2027-01-11 17:10 to 17:20", "2027-01-11 17:20:00"))

    # -------------------------------------------------------------- the page's settings, the timer, and what the nightly list says about both

    PAGE = {"bug_code_pattern": "^[0-9]+B", "dropped_name_pattern": "^Dropped", "kinds_of_tests": {"e2e": ["end-to-end"], "unit": [], "phones": [], "attacks": ["other"]}, "planted_mistakes": ["probes"],
            "reviewing_agent_kinds": ["technical-expert"], "attacking_agent_kinds": [], "ticket_link": "https://tracker.example.com/{notion_page_id}",
            "message_link": "https://chat.example.com/{channel}/p{digits}", "may_open": [{"name": "Grace@example.com", "devices": ["192.0.2.7", "2001:db8::7"]}]}

    def page(self):
        """The folder of a page that has the numbers of this minute."""
        folder = self.path.with_suffix(".page")
        folder.mkdir(exist_ok=True)
        self.do("backup")
        os.utime(folder / ps.PAGE_NUMBERS, (ps.now().timestamp(),) * 2)
        return folder

    def test_each_backup_brings_the_page_its_numbers(self):
        self.ticket("7F3")
        self.steps(self.folder("a"), "10:00 code started")
        said, folder = self.do("backup"), self.path.with_suffix(".page")
        self.assertEqual((folder.exists(), "PAGE" in said), (False, False), "without a page nobody gets one, and nobody hears of it")
        old_umask = os.umask(0o077)
        self.addCleanup(os.umask, old_umask)
        file = self.page() / ps.PAGE_NUMBERS
        self.assertEqual((file.stat().st_mode & 0o777, sorted(p.name for p in folder.iterdir())), (0o644, [file.name]), "another user can read it")
        reading = store.open_to_read({"kind": "sqlite", "file": str(file)})
        self.addCleanup(reading.close)
        some = reading.every("steps", "step")
        self.assertEqual(next(some), ("code started",))
        self.steps(self.folder("a"), "10:30 code ready")
        self.do("backup")
        self.assertEqual(([*some], [*reading.every("steps", "step")]), ([], [("code started",)]), "who is reading reads the old one to its end")
        with contextlib.closing(store.open_to_read({"kind": "sqlite", "file": str(file)})) as new:
            self.assertEqual([*new.every("steps", "step")], [("code started",), ("code ready",)])

    def test_when_the_page_cannot_be_given_the_numbers_the_backup_counts_and_somebody_is_told(self):
        file, whole = self.page() / ps.PAGE_NUMBERS, store.Store.backup
        before = file.read_bytes()
        self.time = at("17:00")

        def full(db, target, *mode):
            if Path(target).parent == file.parent:
                with mock.patch.object(store.store_sqlite.Database, "backup", side_effect=OSError(28, "No space left on device")):
                    return whole(db, target, *mode)
            return whole(db, target, *mode)
        with mock.patch.object(store.Store, "backup", full):
            said = self.do("backup")
        self.assertIn("2027-01-11T17.sqlite3", said)
        self.assertRegex(said, "THE PAGE KEEPS THE NUMBERS IT HAD: .*No space left on device")
        self.assertEqual((file.read_bytes(), [p.name for p in file.parent.iterdir()]), (before, [file.name]))
        self.assertTrue((self.agents / "ada/state/process-statistics/2027-01-11T17.sqlite3").exists())
        self.assertEqual(Install.check(self)[0], 0, "an hour is not much")
        self.time = at("19:00")
        self.assertIn("the page got its last numbers at 2027-01-11 16:00:00 UTC", Install.check(self)[1])
        self.assertIn("LIST the page got its last numbers at", self.fill())
        file.unlink()
        self.assertIn("the page has no numbers", Install.check(self)[1])

    def settings(self):
        """What the command prints. Behind it can stand a warning of Python's own about a command before it."""
        return json.JSONDecoder().raw_decode(self.do("page-settings"))[0]

    def with_page(self, **other):
        self.cfg["page"] = {**self.PAGE, **other}
        self.save()

    def test_what_the_page_cannot_see_for_itself(self):
        self.assertIn("config.json has no `page`", self.do("page-settings", code=2))
        self.with_page(_comment="a note", waiting_for_a_tester={"statuses": ["With the tester"]})
        self.tracker["status_options"] = {"to do": ["Idea", "With the tester"], "merged": ["In main", "In test"], "released": ["Live"]}
        self.save()
        (self.agents / "agent7/.claude").mkdir(parents=True)
        self.log_of(None, {}, when=at("09:00", 5), session="later")
        self.log_of(None, {}, when=at("09:00", 3), session="first")
        self.log_of(ENGINEER, {}, when=at("09:00", 1))      # a subagent's says nothing about the agent
        settings = self.settings()
        self.assertEqual(settings, {
            **self.PAGE, "waiting_for_a_tester": {"statuses": ["With the tester"]}, "time_zone": "UTC", "zone_name": "UTC", "agents": {"ada": "Ada", "ben": "Ben", "agent7": "agent7"}, "logs_begin": {"ada": "2027-01-03 09:00:00"},
            "people": {PERSON: "Grace Example", "slack:UEXAMPLECLEO": "Cleo"}, "finished_statuses": ["In main", "In test", "Live"], "released_statuses": ["Live"],
            "may_open": {"grace@example.com": ["192.0.2.7", "2001:db8::7"]}})
        import statistics_example as example
        shape = {k: sorted(v) if k == "kinds_of_tests" else type(v) for k, v in settings.items()}
        self.assertEqual(shape, {k: sorted(v) if k == "kinds_of_tests" else type(v) for k, v in example.SETTINGS.items()}, "the page is built against the example")
        self.assertIn("there is no page here", self.do("page-settings", "--give", code=2))

    def test_the_first_day_that_was_ever_known_stays_when_the_log_is_packed_away(self):
        self.with_page()
        folder = self.page()
        first = self.log_of(None, {}, when=at("09:00", 3), session="first")
        self.log_of(None, {}, when=at("09:00", 5), session="later")
        self.do("page-settings", "--give")
        first.unlink()
        said = self.do("page-settings", "--give")
        self.assertEqual(sorted(f.name for f in folder.iterdir()), ["settings.json", "statistics.sqlite3"], "nothing half made is left")
        file = folder / ps.PAGE_SETTINGS
        self.assertEqual((json.loads(file.read_text())["logs_begin"], file.stat().st_mode & 0o777), ({"ada": "2027-01-03 09:00:00"}, 0o644))
        self.assertTrue(said.startswith(file.read_text()))

    def test_the_check_says_when_the_page_has_other_settings(self):
        self.with_page()
        self.assertEqual(Install.check(self)[0], 0, "an install without a page has nothing to compare")
        self.page()
        self.assertEqual(Install.check(self)[0], 0, "a page that was given none says so itself")
        self.do("page-settings", "--give")
        self.assertEqual(Install.check(self)[0], 0)
        self.with_page(may_open=[], bug_code_pattern="^B")
        code, line = Install.check(self)
        self.assertEqual((code, "the page has other settings than this install: bug_code_pattern, may_open." in line), (1, True), line)
        self.with_page()
        self.table.write_text(self.table.read_text().replace("Cleo", "Cleopatra"))
        self.assertIn("other settings than this install: people.", Install.check(self)[1])
        self.table.write_text("no table\n")
        self.assertEqual(Install.check(self)[0], 0, "/availability has a check of its own")

    def test_settings_of_the_page_that_cannot_work_are_named(self):
        for key, value in (("bug_code_pattern", "("), ("dropped_name_pattern", "("), ("dropped_name_pattern", None), ("planted_mistakes", "probes"), ("planted_mistakes", ["probe"]), ("kinds_of_tests", {**self.PAGE["kinds_of_tests"], "unit": ["end-to-end"]}),
                           ("ticket_link", "http://tracker.example.com/{notion_page_id}"), ("ticket_link", "https://tracker.example.com/"), ("message_link", "https://x.example.com/{channel}/{who}"),
                           ("may_open", [{"name": "ada@example.com", "devices": []}]), ("may_open", [{"name": "ada@example.com", "devices": ["ada-phone"]}]), ("may_open", [{"name": "ada@example.com"}]), ("may_open", [{"name": "ada@example.com", "devices": [3221225991]}]),
                           ("may_open", [{"name": n, "devices": ["192.0.2.7"]} for n in ("ada@example.com", "Ada@example.com")]), ("may_open", [{"name": "ada@example.com", "devices": "192.0.2.7"}]),
                           ("waiting_for_a_tester", {"statuses": "to do"}), ("waiting_for_a_tester", {"statuses": ["Testing"]}), ("waiting_for_a_tester", {"statuses": ["merged"]})):
            with self.subTest(key=key, value=value):
                self.with_page(**{key: value})
                self.assertIn("page", self.do("page-settings", code=2).partition("config.json: ")[2])
        self.with_page(may_open=[])
        self.assertEqual(self.settings()["may_open"], {}, "nobody named, nobody gets in")
        self.with_page(waiting_for_a_tester={"statuses": ["to do"]})
        self.assertEqual(self.settings()["waiting_for_a_tester"], {"statuses": ["to do"]})

    def test_when_the_hourly_copy_has_stopped_the_check_and_the_nightly_run_say_so(self):
        units = self.home / ".config/systemd/user"
        self.time = at("09:00")
        self.copied()
        self.time = at("11:00")
        self.assertEqual(Install.check(self)[0], 0, "an install without the timer copies in the night alone")
        units.mkdir(parents=True)
        (units / ps.COPY_TIMER).write_text("")
        with mock.patch.object(ps.services, "unit_dir", lambda: units):
            code, line = Install.check(self)
            self.assertEqual((code, "the hourly copy has stopped: the newest is of 2027-01-11 09:00:00 UTC" in line), (1, True), line)
            self.assertIn("LIST the hourly copy has stopped", self.fill())
            self.assertEqual(Install.check(self)[0], 0, "that run was a copy, too")
            self.assertNotIn("has stopped", self.copied())
            with store.writing(db := self.db()):
                db._execute("DELETE FROM copies")
            self.assertIn("the newest is none at all", Install.check(self)[1])

    @unittest.skipUnless(sys.platform == "linux", "systemd's units are only there")
    def test_the_hourly_units_run_a_copy_of_the_home_they_name(self):
        """Its own line, in an environment as bare as the service manager's, filled in as the instruction does it."""
        lines = (HERE / "installation/process-statistics-copy.service.example").read_text().replace("<agent-home>", str(self.agents / "ada")).replace("<fleet>", str(HERE.parents[2])).splitlines()
        [variable], [command] = ([x.partition("=")[2] for x in lines if x.startswith(f"{key}=")] for key in ("Environment", "ExecStart"))
        self.assertIn("OnCalendar=*:50", (HERE / "installation/process-statistics-copy.timer.example").read_text().splitlines())
        (self.home / ".config/agent-fleet").mkdir(parents=True)
        shutil.copy(os.environ["FLEET_HOST_CONFIG"], self.home / ".config/agent-fleet/host.json")
        python, *rest = command.split()
        self.assertEqual((python, rest[-1]), ("/usr/bin/python3", "fill"), "without --apply it writes nothing in the tracker")
        done = subprocess.run([sys.executable, *rest], env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(self.home), **dict([variable.split("=", 1)])}, cwd="/", capture_output=True, text=True, timeout=60)
        self.assertIn("Notion", done.stdout + done.stderr, "it got as far as the tracker, which is not there for it")
        self.assertNotIn("REFUSED", done.stdout + done.stderr)

    def test_the_nightly_list_names_hours_without_a_ticket_and_tickets_whose_status_lags_behind(self):
        for code, status, day in (("7F1", "merged", "2027-01-05"), ("7F2", "merged", None), ("7F3", "released", "2027-01-05"), ("7F4", "merged", "2027-01-09"), ("7F5", "in progress", None)):
            self.ticket(code, **{"Status": {"select": {"name": status}}, "Target version": {"select": {"name": "1.2"}}, "Merged at": {"date": day and {"start": day}}, "Owner": {"select": {"name": "ada"}}})
        self.landing()
        self.do("record", "release", "1.2", "--live-at", "2027-01-06", "--commit", "origin/main")
        self.steps(self.folder("a", "7F5"), "08:00 code started")
        for n, (name, line) in enumerate((("said", "none"), ("unsaid", None), ("short", None))):
            self.folder(name, line)
            self.worked(f"d{n}", f"ada/{name}", *(f"{9 + m // 60:02}:{m % 60:02}" for m in range(0, 121 if n < 2 else 7, 3)))
        self.time = at("16:00")
        with store.writing(db := self.db()):        # from before the days that the list is about
            db.insert_rows("working_times", [{"assignment": "ada/unsaid", "subagent_id": "of-old", "began_at": "2027-01-08 10:00:00", "ended_at": "2027-01-08 15:00:00"},
                                             {"assignment": "ben/little", "subagent_id": "of-ben", "began_at": "2027-01-11 10:00:00", "ended_at": "2027-01-11 10:59:00"}])
        said = [line for line in self.copied().splitlines() if line.startswith("FORGOTTEN") and ("hours of work" in line or "status does not say so" in line)]
        self.assertEqual(said, ["FORGOTTEN ada: 2 hours of work since 2027-01-08 16:00 UTC are in folders that name no ticket: ada/unsaid 2.0, ada/short 0.1. "
                                "Add `tickets:` to their workspace.md, also `tickets: none`",
                                "FORGOTTEN ada: live, and the status does not say so, 2 in all: 7F1, 7F2"])

    # -------------------------------------------------------------- errands, and the line that each has for the page

    LINE = "Send the list of open bugs"

    def errand(self, *argv, when="10:00", what="errand", code=0):
        self.time = at(when)
        return self.do("record", what, *argv, code=code)

    def kept(self, *fields):
        return self.table_of("errand_id", *(fields or ("agent", "line", "assignment", "subagent_id", "began_at", "ended_at")), table="errands WHERE withdrawn_reason IS NULL")

    def test_an_errand_that_the_agent_does_itself(self):
        said = self.errand(f"  {self.LINE} ")
        self.assertIn("Errand 1 is recorded. When it is done: `record errand-done 1`.", said)
        self.assertIn(ps.ON_THE_PAGE, said)
        self.errand("Look why a test is slow", when="10:05")
        self.assertEqual(self.kept(), [(1, "ada", self.LINE, None, None, "2027-01-11 10:00:00", None), (2, "ada", "Look why a test is slow", None, None, "2027-01-11 10:05:00", None)])
        self.assertIn("Errand 1 was done at 2027-01-11 10:30:00 UTC, after 30 minutes.\n", self.errand(1, what="errand-done", when="10:30"))
        self.assertIn("errand 1 was done at 2027-01-11 10:30:00 UTC", self.errand(1, what="errand-done", when="11:00", code=2))
        self.errand(1, "--at", "2027-01-11T11:20+01:00", what="errand-done", when="11:00")
        self.assertIn("Errand 1 is recorded. " + ps.ON_THE_PAGE, self.errand("Send the list of all bugs", "--number", 1, when="11:00"), "it is done, so nothing is asked for")
        self.assertEqual(self.kept()[0], (1, "ada", "Send the list of all bugs", None, None, "2027-01-11 10:00:00", "2027-01-11 10:20:00"))
        for given, why in ((("--at", "2027-01-11T09:59Z"), "is before it began, at 2027-01-11 10:05:00 UTC"), (("--at", "2027-01-11T12:01Z"), "is still to come"), (("--at", "2027-01-11T11:00"), "is no time with its zone"), (("--at", "soon"), "is no time")):
            self.assertIn(why, self.errand(2, *given, what="errand-done", when="12:00", code=2))
        self.assertIn("after 186 minutes. If it was over before that: `record errand-done 2 --at TIME`", self.errand(2, what="errand-done", when="13:11"))
        self.assertIn("there is no errand 9", self.errand(9, what="errand-done", code=2))
        self.assertIn("the line has 5 characters", self.errand("a bug", code=2))
        self.assertIn("an errand needs its line", self.errand(code=2))
        self.assertIn("an errand needs its line", self.errand("--number", 1, code=2))
        self.be("ben")
        for argv, what in ((("Another line for it", "--number", 1), "errand"), ((1, "--at", "2027-01-11T10:10Z"), "errand-done")):
            self.assertIn("errand 1 is ada's", self.errand(*argv, what=what, when="14:00", code=2))
        self.assertIn("Errand 1 no longer counts", self.do("record", "withdraw", "--errand", 1, "--reason", "a person's name"), "that anybody may")
        self.be("ada")
        self.assertIn("errand 1 was withdrawn already", self.do("record", "withdraw", "--errand", 1, "--reason", "x", code=2))
        self.assertIn("errand 1 was withdrawn", self.errand(1, what="errand-done", code=2))
        self.assertIn("there is no errand 9", self.do("record", "withdraw", "--errand", 9, "--reason", "x", code=2))
        self.assertEqual([e[0] for e in self.kept()], [2])
        with mock.patch.object(ps, "agent_of", return_value=None):
            self.assertIn("nobody knows whose errand this is", self.errand(self.LINE, code=2))

    def test_the_same_errand_said_again_is_the_same_one(self):
        """Whoever hears that nothing was saved runs the command again, and it may have been saved all the same."""
        self.errand(self.LINE)
        again = self.errand(f" {self.LINE}", when="12:59")
        self.assertIn("Errand 1 is there already. When it is done: `record errand-done 1`.", again)
        self.assertEqual(self.kept(), [(1, "ada", self.LINE, None, None, "2027-01-11 10:00:00", None)], "it keeps the time at which it was taken")
        self.assertIn("Errand 2 is recorded. ", self.errand(self.LINE, when="13:00"), "after three hours it is a forgotten one, and this is the next")
        self.errand(2, what="errand-done", when="13:10")
        self.assertIn("Errand 3 is recorded. ", self.errand(self.LINE, when="13:20"), "that one was done")
        self.do("record", "withdraw", "--errand", 3, "--reason", "typed wrong")
        self.assertIn("Errand 4 is recorded. ", self.errand(self.LINE, when="13:30"), "that one was withdrawn")
        self.be("ben")
        self.assertIn("Errand 5 is recorded. ", self.errand(self.LINE, when="13:31"), "that one is another agent's")
        self.assertIn("Errand 5 is there already. ", self.errand(self.LINE, when="13:32"))
        self.assertEqual(self.kept("agent", "began_at"), [(1, "ada", "2027-01-11 10:00:00"), (2, "ada", "2027-01-11 13:00:00"), (4, "ada", "2027-01-11 13:30:00"), (5, "ben", "2027-01-11 13:31:00")])

    def test_only_an_errand_of_the_agent_itself_is_the_same_one(self):
        self.worked("h1", "", "10:00", "10:03"), self.worked("h2", "", "10:00", "10:03")
        self.steps(folder := self.folder("a", "none"), "10:00 code started")
        (Path(folder) / "workspace.md").write_text(f"tickets: none\nerrand: {self.LINE}\n")
        self.time = at("10:30")
        self.copied("--apply")
        self.assertIn("Errand 2 is recorded. When it is done", self.errand(self.LINE, when="10:31"), "the first is a folder's")
        self.assertIn("Errand 3 is recorded. It is over when its helper is. ", self.errand(self.LINE, "--helper", "h1", when="10:32"), "a helper is told from others by its id")
        self.errand("Check the old links", "--helper", "h2", when="10:33")
        self.assertIn("Errand 5 is recorded. When it is done", self.errand("Check the old links", when="10:34"), "the fourth is a helper's")
        self.errand("A line to be changed", when="10:35")
        self.assertIn("Errand 6 is recorded. ", self.errand("Check the old links", "--number", 6, when="10:36"))
        self.assertEqual(self.kept("line", "assignment", "subagent_id"), [
            (1, self.LINE, "ada/a", None), (2, self.LINE, None, None), (3, self.LINE, None, "h1"),
            (4, "Check the old links", None, "h2"), (5, "Check the old links", None, None), (6, "Check the old links", None, None)], "none took the place of another")

    def test_what_a_line_may_not_hold(self):
        people = {"Grace Example", "Zoe\u0308 Lee", "Al"}
        for line in ("Send the list of open bugs", "  Answer about v6.5.0 and 12,000 rows  ", "x" * 80, "12345678"[:5] + " things", "A graceful exit, e.g. of a job", "Ask who is next: iOS or Android?", "Café menu, 80 % done"):
            with self.subTest(line):
                self.assertEqual(ps.checked_line(line, people), line.strip())
        for line, why in (("seven c", "has 7 characters"), ("x" * 81, "has 81 characters"), ("  short  ", "has 5 characters"), ("Read https://example.com now", "an address or a path"), ("Look into /etc for it", "an address or a path"),
                          ("Look at C:\\temp for it", "an address or a path"), ("Is www-example up on www. too", "an address or a path"), ("Look at example.com again", "an address or the name of a file"), ("Shorten notes.md a bit", "an address or the name of a file"),
                          ("<what it is about>", "only the words of the form"), ("Tell @channel about it", "an `@`"), ("Tell \uff20channel about it", "an `@`"), ("Look for order 123456", "a number of 6 digits"), ("Call 555-123-4567 back", "a number of 6 digits"), ("All 1,000,000 of them", "a number of 6 digits"),
                          ("What grace asked for", "the name of a person: grace"), ("GRACE's list of bugs", "the name of a person: grace"), ("The example of a list", "the name of a person: example"), ("For Zoe\u0308 and all", "the name of a person: zoë"), ("For Zo\u00eb and all", "the name of a person: zoë"), ("One for al2 and more", "the name of a person: al"),
                          ("Turned \u202e around it", "that nobody can see"), ("Two lines\nof a text", "that nobody can see"), ("A tab\tin a line", "that nobody can see"), ("No\u200bspace in it", "that nobody can see")):
            with self.subTest(line), self.assertRaisesRegex(ps.Refused, re.escape(why)):
                ps.checked_line(line, people)
        self.assertIn("the line holds the name of a person: cleo", self.errand("What Cleo asked for", code=2), "the people of the table of working hours")
        (self.install / ".claude/skills/availability/config.json").unlink()
        self.assertIn("copy config.example.json there", self.errand("What nobody can compare", code=3), "without that table no line is checked, so none is saved")
        self.assertEqual(self.kept(), [])

    def test_an_errand_that_a_helper_does(self):
        self.folder("other", None)
        self.steps(self.folder("a"), "09:00 code started")
        self.worked("h1", "", "10:00", "10:04"), self.worked("h2", "ada/other", "10:00", "10:03"), self.worked("h3", "", "10:00", "10:03"), self.worked("h4", "", "10:00", "10:03", agent="ben")
        self.time = at("10:30")
        self.copied()
        self.assertIn("Errand 1 is recorded. It is over when its helper is. " + ps.ON_THE_PAGE, self.errand(self.LINE, "--helper", "h1", when="10:31"))
        self.errand("Another line for the same helper", "--helper", "h1", when="10:32")
        self.assertEqual(self.kept(), [(1, "ada", "Another line for the same helper", None, "h1", "2027-01-11 10:31:00", None)], "one helper is one errand")
        self.assertIn("over when its helper is", self.errand(1, what="errand-done", code=2))
        for helper in ("h4", "nobody", "../h1", "h*"):
            self.assertIn(f"ada has no helper {helper!r}", self.errand(self.LINE, "--helper", helper, code=2))
        self.assertIn("h2 worked in ada/other, so that folder is the errand", self.errand(self.LINE, "--helper", "h2", code=2))
        # the agent took it, and then a helper goes on
        self.errand("What was taken first", when="11:00")
        self.errand("--number", 2, "--helper", "h3", when="11:05")
        self.assertEqual(self.kept()[1], (2, "ada", "What was taken first", None, "h3", "2027-01-11 11:00:00", None), "it keeps the time at which it was taken")
        self.errand("What takes the place of the first", when="11:10")
        self.errand("--number", 3, "--helper", "h1", when="11:11")
        self.assertEqual([(e[0], e[4]) for e in self.kept()], [(2, "h3"), (3, "h1")])
        self.errand("A better line for a helper's", "--number", 3)
        self.assertEqual(self.kept("line", "subagent_id")[1], (3, "A better line for a helper's", "h1"))
        self.errand("Done by the agent itself", when="12:00")
        self.errand(4, what="errand-done", when="12:10")
        self.assertIn("errand 4 is done, so no helper goes on with it", self.errand("--number", 4, "--helper", "h3", when="12:11", code=2))

    def test_the_line_of_a_folder(self):
        self.ticket("7F3")
        self.steps(self.folder("a", "7F3"), "10:00 code started")
        for n, name in enumerate(("notes", "tools", "gone")):
            self.folder(name, "none" if n else None)
            self.worked(f"w{n}", f"ada/{name}", "10:00", "10:03")
        writes = lambda name, text: (self.agents / "ada/workspaces" / name / "workspace.md").write_text(text)      # noqa: E731
        writes("a", f"tickets: 7F3\nerrand: {self.LINE}\n"), writes("notes", "errand: What the notes are about\n"), writes("tools", "tickets: none\n  errand: not at the start of the line\n"), writes("gone", "Errand:\tA folder that goes away \n")
        def copied(when):
            self.time = at(when)
            return self.copied("--apply")
        self.assertNotIn("errand", copied("11:00"))
        first = [(1, "ada", "A folder that goes away", "ada/gone", None, None, None), (2, "ada", "What the notes are about", "ada/notes", None, None, None)]
        self.assertEqual(self.kept(), first, "nothing for the one with a ticket")
        shutil.rmtree(self.agents / "ada/workspaces/gone")
        writes("notes", "errand: What Cleo said about the notes\n"), writes("tools", "errand: none\n")
        self.assertIn("LIST ada: the line `errand:` in the workspace.md of ada/notes is not saved: the line holds the name of a person: cleo", copied("12:00"))
        self.assertEqual(self.kept(), first, "the old one stays, and so does that of a folder that is gone")
        writes("notes", "errand: What stands in the notes\n")
        self.assertNotIn("errand", copied("13:00"))
        self.assertEqual(self.kept("line"), [(1, "A folder that goes away"), (2, "What stands in the notes")])
        self.assertIn("errand 2 is the folder ada/notes: its line stands in the workspace.md there", self.errand("Another line for it", "--number", 2, code=2))
        self.assertIn("While `errand:` stands in the workspace.md of ada/notes, the next copy saves it again", self.do("record", "withdraw", "--errand", 2, "--reason", "wrong"))
        copied("14:00")
        self.assertEqual(self.kept("line"), [(1, "A folder that goes away"), (3, "What stands in the notes")])
        writes("notes", "tickets: none\n")
        copied("15:00")
        self.assertEqual(self.kept("line"), [(1, "A folder that goes away")], "a line that was taken out is gone")
        writes("notes", "errand: And one more line\n")
        with mock.patch.object(ps, "people", side_effect=ps.FleetError("nobody knows them")):
            self.time = at("15:10")
            self.assertIn("the lines of the folders without a ticket are not known: nobody knows them", self.fill("--apply"))
        self.assertNotIn("And one more line", repr(self.kept("line")), "nobody could check it")
        self.assertEqual(self.complete()["working_times"], "2027-01-11 15:10:00", "and the hours are there all the same")

    def test_hours_say_in_whose_home_their_log_lies(self):
        """Also those that were saved before that was: no log is read for it."""
        self.folder("other", None)
        self.steps(self.folder("a"), "10:00 code started")
        self.worked("a1", "ada/a", "10:01", "10:04"), self.worked("a2", "ada/other", "10:00", "10:03", agent="ben")
        self.worked("a3", "", "10:00", "10:03")
        self.time = at("10:30")
        self.copied()
        whose = lambda: self.table_of("subagent_id", "agent", table="working_times")      # noqa: E731
        self.assertEqual(whose(), [("a1", "ada"), ("a2", "ben"), ("a3", "ada")])
        with contextlib.closing(sqlite3.connect(ps.data_file())) as c:
            c.execute("UPDATE working_times SET agent = NULL")
            c.commit()
        (self.agents / "ada/.claude/projects/p/s/subagents/agent-a3.jsonl").unlink()
        self.time = at("11:00")
        with mock.patch.object(ps.sources, "working_times", side_effect=AssertionError("a log was read")):
            self.copied()
        self.assertEqual(whose(), [("a1", "ada"), ("a2", "ben"), ("a3", None)])

    def test_the_nightly_list_asks_once_for_the_end_of_an_errand(self):
        self.steps(self.folder("a"), "09:00 code started")
        self.worked("h1", "", "10:00", "10:04"), self.worked("h2", "", "10:00", "10:03")
        self.errand("Said that it was done", when="10:00")
        self.errand(1, what="errand-done", when="10:10")
        self.errand("Never said that it was done", when="10:00")
        self.errand("One for a helper", "--helper", "h1", when="10:00")
        self.errand("And one for another", "--helper", "h2", when="10:00")
        def asked(when, day=11):
            self.time = at(when, day)
            return [line for line in self.fill().splitlines() if line.startswith("FORGOTTEN") and "errand" in line]
        self.assertEqual(asked("12:59"), [])
        self.assertEqual(asked("13:00"), ["FORGOTTEN ada: errand 2 has no end: `record errand-done 2 --at TIME`"])
        self.assertEqual(len(asked("12:59", 12)), 1)
        self.assertEqual(asked("13:00", 12), [], "once, and then never again")
        self.folder("later", None)
        self.worked("h2", "ada/later", "11:00", "11:03", "11:06", "11:09", "11:12", "11:15")
        os.utime(self.agents / "ada/.claude/projects/p/s/subagents/agent-h2.jsonl", (at("13:30", 12).timestamp(),) * 2)
        self.assertEqual(asked("14:00", 12), ["FORGOTTEN ada: the helper of errand 4 worked in ada/later, so that folder is the errand: write `errand: ...` into the workspace.md there, unless it has a ticket, "
                                              "and `record withdraw --errand 4 --reason \"it has a folder\"`"])
        shutil.rmtree(self.agents / "ada/workspaces/later")
        self.assertEqual(asked("15:00", 12), [], "nobody can write a line there any more")

    # -------------------------------------------------------------- the tickets that somebody fills in later

    def filled_in(self, given, *argv, code=0):
        file = self.tmp / "folders.json"
        file.write_text(given if isinstance(given, str) else json.dumps(given))
        return self.do("record", "folder-tickets", "--from", file, *argv, code=code)

    def test_a_list_of_folders_is_saved_as_a_whole_or_not_at_all(self):
        for code in ("7F3", "7F4"):
            self.ticket(code)
        self.steps(self.folder("a", "7F4"), "10:00 code started")
        self.folder("line", "7F4"), self.folder("said-none", "none")
        for n, name in enumerate(("x", "y", "z")):
            self.folder(name, None)
            self.worked(f"c{n}", f"ada/{name}", "10:00", "10:03")
        self.time = at("11:00")
        self.copied()
        good = {"ada/x": ["7f3", "7F4"], "ada/y": [], "ada/z": None, "ada/said-none": ["7F3"], "ada/a": ["7F4"], "ada/line": ["7F4"]}
        self.assertIn("WOULD SAVE: 4 folders with tickets, 1 for no ticket. 1 are still open", self.filled_in(good, "--dry-run"))
        had = self.db().folder_tickets()
        self.assertEqual(had, {"ada/said-none": []} if "ada/said-none" in had else {})
        wrong = {"nobody/nowhere": [], "ada/x": ["9F9"], "ada/y": "7F3", "ada/a": ["7F3"], "ada/line": [], "ada/z": ["7F3"]}
        said = self.filled_in(wrong, code=1)
        for line in ("5 mistakes in ", "nobody/nowhere: that is no `<agent>/<folder>` of an agent with a home here", "ada/x: the tracker has no ticket 9F9", "ada/y: neither a list of ticket codes",
                     "ada/a: the file says 7F3, but a step or a test was recorded for 7F4", "ada/line: the file says no ticket, but its workspace.md says 7F4"):
            self.assertIn(line, said)
        self.assertEqual(self.db().folder_tickets(), had)
        self.assertIn("it stands there twice", self.filled_in('{"ada/x": ["7F3"], "ada/x": []}', code=1))
        for text in ("[]", "{", '"x"'):
            self.filled_in(text, code=2)
        self.assertIn("SAVED: 4 folders with tickets", self.filled_in(good))
        self.assertEqual({a: c for a, c in self.db().tickets_of_all_assignments().items()}, {"ada/x": ["7F3", "7F4"], "ada/y": [], "ada/said-none": ["7F3"], "ada/a": ["7F4"], "ada/line": ["7F4"]})
        self.assertEqual(self.rows("SELECT * FROM assignment_tickets"), [("ada/a", "7F4")])

    def deleted_folders(self):
        """An engineer works for 7F3, then in a folder for 7F4, in one for no ticket and in one that nobody can say anything of. Those three are cleaned up at once."""
        for code in ("7F3", "7F4"):
            self.ticket(code)
        self.steps(self.folder("first", "7F3"), "10:00 code started")
        for n, name in enumerate(("first", "deleted", "tidy", "odd")):
            self.folder(name, "7F3" if name == "first" else None)
            self.worked("a1", f"ada/{name}", *(f"10:{m:02d}" for m in range(10 * n, 10 * n + 10, 3)))
        for name in ("deleted", "tidy", "odd"):
            shutil.rmtree(self.agents / "ada/workspaces" / name)
        self.time = at("11:00")
        return {"ada/deleted": ["7F4"], "ada/tidy": [], "ada/odd": None}

    def hours(self):
        return [(folder, began[11:16], ended[11:16]) for folder, began, ended in self.table_of("assignment", "began_at", "ended_at", table="working_times", order="2")]

    def test_a_deleted_folder_keeps_its_hours_when_the_list_comes_before_the_first_copy(self):
        given = self.deleted_folders()
        with mock.patch.object(ps, "copy_sources", return_value=[]):        # the nightly run of a release that had no hourly copy: it knows the tickets alone
            self.fill()
        self.assertEqual((self.hours(), self.complete()), ([], {}))
        names = ("3 of these names have no folder any more and nothing recorded under them. A typing mistake looks the same, so read them:\n"
                 "  ada/deleted: 7F4\n  ada/tidy: for no ticket\n  ada/odd: still open, so its hours will count for the folder named before it. [] keeps them apart\n")
        self.assertEqual(self.filled_in(given, "--dry-run"), f"WOULD SAVE: 1 folders with tickets, 1 for no ticket. 1 are still open\n{names}")
        self.assertEqual(self.db().folder_tickets(), {})
        self.assertEqual(self.filled_in(given), f"SAVED: 1 folders with tickets, 1 for no ticket. 1 are still open\n{names}")
        self.copied()
        self.assertEqual(self.hours(), [("ada/first", "10:00", "10:10"), ("ada/deleted", "10:10", "10:20"), ("ada/tidy", "10:20", "10:39")])
        self.assertEqual(self.db().tickets_of_all_assignments(), {"ada/first": ["7F3"], "ada/deleted": ["7F4"], "ada/tidy": []})

    def test_a_list_that_comes_after_the_first_copy_says_that_it_moves_no_hours(self):
        given = self.deleted_folders()
        self.copied()
        said = self.filled_in(given)
        self.assertIn("The hours were copied before, last at 2027-01-11 11:00:00 UTC. A log that has not grown since is not read again, so its hours stay where they are", said)
        self.time = at("12:00")
        self.copied()
        self.assertEqual(self.hours(), [("ada/first", "10:00", "10:39")])
        self.assertIn("SAVED: 1 folders with tickets, 1 for no ticket. 1 are still open\n1 of these names have", self.filled_in(given), "a name that was saved is no new one")

    def test_a_name_that_no_folder_of_an_agent_can_have_is_refused(self):
        (self.agents / "ada/workspaces/plain").mkdir(parents=True)
        (self.agents / "no-agent/workspaces").mkdir(parents=True)
        self.assertEqual(self.filled_in({"ada/plain": []}), "SAVED: 0 folders with tickets, 1 for no ticket. 0 are still open\n", "a folder that is there and no worktree is no typing mistake")
        names = ("ada", "/x", "ada/", "ada/a/b", "ada/..", "ada/x.", "ada/-x", "ada/x y", "ada/x\n", "nobody/x", "no-agent/x", "Ada/x", "../x", "")
        said = self.filled_in(dict.fromkeys(names, []), code=1)
        self.assertEqual(said.count(": that is no `<agent>/<folder>` of an agent with a home here"), len(names), said)
        self.assertEqual(self.db().folder_tickets(), {"ada/plain": []})

    def test_settings_that_cannot_work_are_named(self):
        work = {"branch": "origin/main", "agent_in_first_line": None, "kinds": self.KINDS}
        deployed = {"workflow": "w.yml", "branch": "origin/live", "job": "server", "version_file": "v.json", "version": "{a}", "name": "{a}", "files": ["^server/"]}
        for name, good, wrong in (("landed_work", work, {"branch": "main", "kinds": [{"pattern": "x", "kind": "tests"}], "agent_in_first_line": "^x"}),
                                  ("landed_work", work, {"kinds": [{"pattern": "(", "kind": "unit tests"}]}), ("landed_work", work, {"kinds": "x"}),
                                  ("server_releases", deployed, {"branch": "--all", "files": "^server/", "job": " "}), ("server_releases", deployed, {"files": ["("]})):
            self.cfg = {k: v for k, v in self.cfg.items() if k not in ("landed_work", "server_releases")} | {name: good}
            self.save()
            self.assertEqual(ps.source_findings(self.cfg), [])
            for key, value in wrong.items():
                with self.subTest(name=name, key=key, value=value):
                    self.cfg[name] = {**good, key: value}
                    self.save()
                    self.assertIn(f"{name}.{key}", self.do("fill", code=2))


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
                             (lambda c: c.update(lines_of_code={"long_lived_branches": [], "tests": [], "not_counted": []}), "lines_of_code.long_lived_branches"),
                             (lambda c: c.update(lines_of_code={"long_lived_branches": ["m"], "tests": ["("], "not_counted": []}), "lines_of_code.tests"),
                             (lambda c: c.pop("test_phases"), "test_phases is missing"),
                             (lambda c: c.update(machines=[{"name": "Server"}]), "machines entry 1")):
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
        tracker = {**self.tracker, "status_options": {"to do": ["To do", "Testing"], "merged": ["Merged"], "released": ["Released"]}}
        self.assertEqual(ps.config_findings(example, tracker), [])


class Away(Case):
    """The database cannot be had: a step and a test call are kept in a file, and brought in later as if nothing had been."""

    def setUp(self):
        super().setUp()
        warnings.simplefilter("ignore", ResourceWarning)        # the program leaves closing to the end of its process, and here it has none
        self.addCleanup(setattr, store, "BUSY_SECS", store.BUSY_SECS)
        store.BUSY_SECS = 0.2
        self.waiting = self.path.with_suffix(".waiting")
        self.choice = self.path.with_suffix(".database.json")

    @contextlib.contextmanager
    def held(self):
        """Another writer has its turn and does not end it."""
        with contextlib.closing(connect(self.path)) as db:
            db.execute("BEGIN IMMEDIATE")
            yield
            db.execute("ROLLBACK")

    @contextlib.contextmanager
    def elsewhere(self, text='{"kind": "mysql", "socket": "/nowhere/s", "user": "ada"}'):
        self.choice.write_text(text)
        yield
        self.choice.unlink()

    check, log = Install.check, Assignments.log

    def all_of(self, table):
        with contextlib.closing(connect(self.path)) as db:
            return db.all_rows(table)

    def wait_files(self, kind=".json"):
        return sorted(self.waiting.glob(f"*{kind}"))

    def steps(self):
        return [tuple(r) for r in self.rows("SELECT assignment, step, happened_at, agent FROM steps ORDER BY step_id")]

    def test_a_step_is_kept_whatever_is_wrong_with_the_database(self):
        for n, away in enumerate((self.held, self.elsewhere, lambda: self.elsewhere("{"), lambda: self.elsewhere("[" * 200_000), lambda: self.elsewhere('{"kind": "other"}'))):
            with self.subTest(n):
                d = self.folder(f"work-{n}", f"7F{n + 1}")
                self.time = at(f"1{n}:00:07")
                began = time.monotonic()
                with away():
                    said = self.do("record", "code-started", "--in", d)
                self.assertLess(time.monotonic() - began, 3)
                self.assertIn(f"KEPT: code started, 2027-01-11 1{n}:00:07 UTC, for ada/work-{n}. ", said)
                self.assertIn("Do not record it again", said)
                [file] = self.wait_files()
                self.assertIn(str(file), said)
                self.assertEqual((file.stat().st_mode & 0o777, self.waiting.stat().st_mode & 0o777), (0o600, 0o700))
                self.assertEqual(len(self.steps()), 2 * n)
                self.time = at(f"1{n}:30")
                said = self.do("record", "code-ready", "--in", d)
                self.assertIn(f"BROUGHT IN: code started, 2027-01-11 1{n}:00:07 UTC.", said)
                self.assertIn("round 1", said)
                self.assertEqual(self.steps()[-2:], [(f"ada/work-{n}", "code started", f"2027-01-11 1{n}:00:07", "ada"), (f"ada/work-{n}", "code ready", f"2027-01-11 1{n}:30:00", "ada")])
                self.assertFalse(self.waiting.exists(), "nothing waits, so there is no folder")
                self.assertRegex(self.do("show", f"7F{n + 1}"), r"implementation hours: 0\.50\n")

    def test_a_missing_driver_is_no_reason_to_lose_a_step(self):
        import store_mysql
        with mock.patch.dict(sys.modules, {"pymysql": None}), self.elsewhere():
            self.assertIn("PyMySQL", self.do("record", "code-started", "--in", self.folder("a")))
            self.assertRaises(store_mysql.Unreachable, store_mysql.driver)
        self.assertEqual(len(self.wait_files()), 1)

    def test_when_there_is_no_database_nothing_is_kept(self):
        d = self.folder("a")

        def nothing_is_kept():
            self.assertIn("there is no database", self.do("record", "code-started", "--in", d, code=3))
            self.assertIn("there is no database", self.do("record", "test", "joined", "--run", "1800000000-1", "--at", "1800000000", "--in", d, "--command", "probes", code=3))
        shutil.rmtree(self.path.parent)
        nothing_is_kept()
        self.assertFalse(self.path.parent.exists(), "and nothing is made on the way")

    def test_a_test_call_that_cannot_be_kept_is_saved_at_once(self):
        """The disk of this machine is full, and that of the database is not."""
        run = ("--run", "1800000000-1", "--at", "1800000000", "--in", self.folder("a"), "--command", "probes")
        with mock.patch.object(os, "fsync", side_effect=OSError(28, "full")):
            self.assertEqual(self.do("record", "test", "joined", *run), "")
            self.assertEqual((self.rows("SELECT test_run_id FROM test_runs"), self.waiting.exists()), ([("1800000000-1",)], False))
            with self.elsewhere():
                self.assertIn("Nothing of this command was saved", self.do("record", "test", "started", *run, code=3))
        self.assertFalse(self.waiting.exists(), "and nothing half written is left")

    def test_no_file_that_waits_can_stop_a_recorder(self):
        self.waiting.mkdir(mode=0o700)
        call = {"kind": "test run", "assignment": None, "tickets": None, "event": "joined", "test_run_id": "1-1", "phase": None, "joined_queue_at": "t", "happened_at": "t", "agent": None}
        step = {"kind": "step", "step": "code started", "happened_at": "2027-01-11 08:00:00", "agent": None, "work": [{"assignment": "x"}]}
        texts = ["", "[" * 200_000, "[]", "{}", '{"kind": []}', "\x00", json.dumps({**call, "joined_queue_at": 2**70}), json.dumps(step), json.dumps({**step, "step": 1})]
        for n, text in enumerate(texts):
            (self.waiting / f"20270111T0000{n:02}.000000Z-1.json").write_text(text)
        said = self.do("record", "code-started", "--in", self.folder("a"))
        self.assertEqual((said.count("NOT TAKEN: "), len(self.wait_files(".refused")), self.wait_files()), (len(texts), len(texts), []))
        self.assertEqual([s[1] for s in self.steps()], ["code started"])
        gone = self.waiting / "20270111T000000.000000Z-1.json"
        with mock.patch.object(ps.waiting, "files", return_value=[gone]):
            self.assertEqual(ps.bring_in(None), [], "somebody else took it in just now, and nothing is wrong")

    def test_when_the_database_is_gone_that_should_be_there_everything_is_kept(self):
        """A server that was made anew answers and has no database yet; the same for a link to a file that is gone."""
        d = self.folder("a")
        run = ("--run", "1800000000-1", "--at", "1800000000", "--in", d, "--command", "probes")

        def is_kept():
            self.assertIn("any more: put its last backup back with `create --from`", self.do("record", "code-started", "--in", d))
            self.do("record", "test", "joined", *run)
            self.assertEqual(len(self.wait_files()), 2)
            for f in self.wait_files():
                f.unlink()
        with self.elsewhere(), mock.patch.object(store.store_mysql, "connect", return_value=None):
            is_kept()
            code, line = Install.check(self)
            self.assertEqual((code, "any more: put its last backup back" in line), (1, True), line)
        self.path.unlink()
        self.path.symlink_to("gone")
        is_kept()

    def test_what_a_person_can_say_again_is_not_kept(self):
        d = self.folder("a")
        self.do("record", "code-started", "--in", d)
        with self.elsewhere():
            for what in (["question", "--in", d, "--person", PERSON, "--message", message(self.time)], ["withdraw", "--step", "1", "--reason", "x"],
                         ["answer", "--question", "1", "--dropped"]):
                self.assertIn("run it again", self.do("record", *what, code=3))
        self.assertFalse(self.waiting.exists())

    def test_they_come_in_the_order_of_their_times_and_one_that_is_not_taken_holds_up_nobody(self):
        self.do("record", "code-started", "--in", self.folder("used", "9F1"))
        self.do("record", "code-accepted", "--in", self.folder("used", "9F1"))
        with self.held():
            for n, (what, name, code) in enumerate((("code-started", "a", "7F1"), ("code-started", "used", "9F2"), ("code-ready", "a", "7F1"))):
                self.time = at(f"1{n}:00")
                self.do("record", what, "--in", self.folder(name, code))
            (self.waiting / "20270111T000000.000000Z-1.json").write_text("{")
            (self.waiting / "20270111T000001.000000Z-1.json").write_text('{"kind": "something later"}')
            (self.waiting / "20270111T000002.000000Z-1.json").write_text(json.dumps({      # the database itself refuses a list
                "kind": "test run", "assignment": None, "tickets": None, "event": "joined", "test_run_id": ["1-1"], "phase": None, "joined_queue_at": "t", "happened_at": "t", "agent": None}))
        said = self.do("record", "code-accepted", "--in", self.folder("a", "7F1"))
        self.assertEqual([s[1:3] for s in self.steps()[2:]], [("code started", "2027-01-11 10:00:00"), ("code ready", "2027-01-11 12:00:00"), ("code accepted", "2027-01-11 12:00:00")])
        self.assertEqual(said.count("NOT TAKEN: "), 4)
        self.assertIn("already used for 9F1", said)
        self.assertEqual((len(self.wait_files()), len(self.wait_files(".refused"))), (0, 4))
        self.assertNotIn("NOT TAKEN", self.do("record", "code-started", "--in", self.folder("b", "7F2")), "it is told once by a step, and every night by fill")

    def test_a_step_that_was_saved_after_all_is_not_saved_twice(self):
        d = self.folder("a")
        Database_ = type(store.connect(self.path).database)
        commit = Database_.commit

        def its_answer_is_lost(database):
            commit(database)
            if [*database.execute("SELECT 1 FROM steps")]:
                Database_.commit = commit
                raise sqlite3.OperationalError("the answer is lost")
        self.addCleanup(setattr, Database_, "commit", commit)
        Database_.commit = its_answer_is_lost
        ticks = iter(range(60))
        ps.now = lambda: at(f"10:00:{next(ticks):02}")
        self.assertIn("KEPT: ", self.do("record", "code-started", "--in", d))
        self.assertEqual(len(self.steps()), 1)
        [file] = self.wait_files()
        text = file.read_text()
        self.do("record", "code-ready", "--in", d)
        file.parent.mkdir()
        file.write_text(text)           # it was killed before it could delete the file
        self.do("record", "code-accepted", "--in", d)
        self.assertEqual([s[1] for s in self.steps()], ["code started", "code ready", "code accepted"])
        self.assertFalse(self.waiting.exists())

    def test_a_step_that_waited_has_all_that_was_read_at_that_moment(self):
        folder = self.repository()
        self.log("ada", "a1b2", [("example-model-5", "max")])
        self.do("record", "code-started", "--in", folder)
        (folder / "a.py").write_text("one\ntwo\n")
        self.time = at("10:00")
        with self.held():
            self.do("record", "code-ready", "--in", folder)
            self.time = at("11:00")
            self.do("record", "code-accepted", "--in", folder, "--engineer", "a1b2")
        (folder / "a.py").write_text("one\n" * 50)        # and what comes after does not count for it
        self.time = at("12:00")
        self.assertEqual(self.do("record", "plan-started", "--in", self.folder("other", "7F9")).count("BROUGHT IN"), 2)
        [started, ready, accepted, _] = self.all_of("steps")
        self.assertTrue(ready["git_commit"] and ready["git_base_commit"])
        self.assertEqual((started["lines_added"], ready["branch_lines_added"]), (2, 2))
        self.assertEqual([tuple(r) for r in self.rows("SELECT subagent_id, model, reasoning_effort FROM engagements")], [("a1b2", "example-model-5", "max")])

    def test_a_number_waits_with_its_step_and_an_older_versions_file_has_none(self):
        d, run = self.folder("a"), f"{int(at('09:00').timestamp())}-7"
        self.addCleanup(os.environ.pop, "PROCESS_STATISTICS_RESULT", None)
        os.environ["PROCESS_STATISTICS_RESULT"] = "1"
        for older in (False, True):
            with self.subTest(older=older):
                self.db().execute("DELETE FROM steps")
                self.db().execute("DELETE FROM test_runs")
                self.time = at("09:00")
                with self.held():
                    self.do("record", "code-declined", "--in", d, "--findings", 5)
                    self.do("record", "test", "ended", "--run", run, "--at", int(at("09:10").timestamp()), "--in", d, "--command", "probes")
                for file in self.wait_files() if older else ():
                    facts = json.loads(file.read_text())
                    self.assertTrue({"exit_code", "command_fingerprint"} <= {*facts} or "findings" in facts["work"][0])
                    for new in ("exit_code", "command_fingerprint"):
                        facts.pop(new, None)
                    for work in facts.get("work", ()):
                        del work["findings"]
                    file.write_text(json.dumps(facts))
                self.time = at("10:00")
                self.assertIn("BROUGHT IN: code declined", self.do("record", "security-review-started", "--in", d))
                self.assertFalse(self.waiting.exists())
                [declined, _], [ended] = self.all_of("steps"), self.all_of("test_runs")
                self.assertEqual((declined["findings"], ended["exit_code"], ended["command_fingerprint"], ended["ended_at"]),
                                 (None, None, None, "2027-01-11 09:10:00") if older else (5, 1, ps.fingerprint("probes"), "2027-01-11 09:10:00"))

    def test_a_step_that_waited_with_its_old_name_comes_in_once_with_the_new_one(self):
        d = self.folder("a")
        for n, saved in enumerate((None, "attack ready", "security review ready")):       # before, its end was lost after it was saved: by the old version, by this one
            with self.subTest(saved):
                self.db().execute("DELETE FROM steps")
                self.time = at(f"1{n}:00")
                with self.held():
                    self.do("record", "security-review-ready", "--in", d)
                [file] = self.wait_files()
                facts = json.loads(file.read_text())
                self.assertEqual(facts["step"], "security review ready")
                file.write_text(json.dumps({**facts, "step": "attack ready"}))
                if saved:
                    self.db().execute("INSERT INTO steps (assignment, step, happened_at, agent) VALUES ('ada/a', ?, ?, 'ada')", (saved, facts["happened_at"]))
                self.assertIn("BROUGHT IN: security review ready", self.do("record", "tests-started", "--in", d))
                self.assertFalse(self.waiting.exists())
                self.assertEqual(self.rows("SELECT step FROM steps ORDER BY step_id"), [(saved or "security review ready",), ("tests started",)])

    def test_a_test_call_is_kept_before_anything_else_can_go_wrong(self):
        d, number = self.folder("a"), f"{int(at('10:00').timestamp())}-77"

        def call(event, when, *more):
            return self.do("record", "test", event, "--run", number, "--at", int(at(when).timestamp()), "--in", d, *more)
        with self.held():
            self.assertEqual(call("joined", "10:00", "--command", "probes --token=secret-looking"), "")
        with mock.patch.object(ps, "open_database", side_effect=SystemExit(0)):         # its own clock ends it
            call("started", "10:05")
        with self.elsewhere():
            call("ended", "10:15")
        self.assertEqual(len(self.wait_files()), 3)
        self.assertNotIn(b"secret-looking", b"".join(f.read_bytes() for f in self.wait_files()), "the command is not kept")
        self.assertEqual(self.rows("SELECT * FROM test_runs"), [])
        call("ended", "10:20")
        self.assertEqual(len(self.wait_files()), 3, "a test call brings nothing in: a check waits for it")
        self.do("record", "code-started", "--in", d)
        [run] = self.all_of("test_runs")
        self.assertEqual((run["phase"], run["joined_queue_at"], run["started_at"], run["ended_at"], run["assignment"]),
                         ("probes", "2027-01-11 10:00:00", "2027-01-11 10:05:00", "2027-01-11 10:20:00", "ada/a"))
        self.assertFalse(self.waiting.exists())

    def test_a_folder_that_was_used_up_just_now_is_made_again(self):
        import waiting
        real, calls = store.write_whole, iter(range(9))

        def first_time_gone(path, text):
            if next(calls) == 0:
                self.waiting.rmdir()
            real(path, text)
        with mock.patch.object(store, "write_whole", first_time_gone):
            self.assertTrue(waiting.keep(self.path, {"kind": "step"}).exists())

    def test_a_server_that_is_away_is_no_damage(self):
        """Who read that the database is broken would put an old copy over a good one."""
        with self.elsewhere():
            said = self.do("backup", code=3)
        self.assertIn("run it again now", said)
        self.assertNotIn("copy back", said)

    def test_the_check_says_which_database_it_is_and_what_waits(self):
        with self.held():
            self.do("record", "code-started", "--in", self.folder("a"))
        code, line = self.check()
        self.assertEqual(code, 0, line)
        self.assertIn(f"The database is {self.path}; 1 recorded steps, test calls or looks at a machine wait", line)
        with self.elsewhere():
            code, line = self.check()
        self.assertEqual(code, 1, line)
        self.assertRegex(line, "NO VERDICT: the database cannot be asked: (MySQL at /nowhere/s|PyMySQL, the driver for MySQL,) .* 1 recorded steps")

    def test_a_move_says_what_it_needs(self):
        for what, why in ((["--to", "mysql"], "needs --connection"), (["--to", "sqlite", "--connection", "x"], "takes none"), (["--to", "sqlite"], "it is there already")):
            self.assertIn(why, self.do("move", *what, code=2))
        file = self.tmp / "connection.json"
        for text in ("{", '{"kind": "mysql", "socket": "/x", "user": "ada", "host": "example"}'):
            file.write_text(text)
            self.do("move", "--to", "mysql", "--connection", file, code=3)
        self.assertFalse(self.choice.exists())


class Machines(Case):
    """`measure`, with machines that say what the case wants. What a look reads on a real one is in machines.test.py."""

    held, elsewhere, wait_files = Away.held, Away.elsewhere, Away.wait_files

    def setUp(self):
        super().setUp()
        warnings.simplefilter("ignore", ResourceWarning)        # as in Away
        self.addCleanup(setattr, store, "BUSY_SECS", store.BUSY_SECS)
        store.BUSY_SECS = 0.2
        self.waiting, self.choice = self.path.with_suffix(".waiting"), self.path.with_suffix(".database.json")
        self.cfg["machines"] = [{"name": "Server", "storage_path": "/home"}, {"name": "Mac", "storage_path": "/Users", "ssh": "ada@mac.example.com"}]
        self.save()
        self.says = {}
        change = mock.patch.object(ps.machines, "command_for", lambda m: self.says.get(m["name"]) or ["echo", self.answer()])
        change.start()
        self.addCleanup(change.stop)

    def answer(self):
        """A machine with two cores that runs since midnight and is busy a quarter of the time."""
        up = int((self.time - at("00:00")).total_seconds())
        return json.dumps({"seconds_since_start": up, "processor_core_count": 2, "processor_busy_seconds_counter": up / 2, "processor_total_seconds_counter": up * 2,
                           "memory_total_bytes": 100, "memory_used_bytes": 40, "storage_total_bytes": 1000, "storage_used_bytes": 900})

    def looks(self):
        return self.db().measurements("2027", "2028")

    def percents(self, machine="Server"):
        return [p["processor_busy_percent"] for p in ps.machines.machine_use(self.looks(), at("00:00"), 1)[machine].values()]

    def test_every_look_is_a_row_for_each_machine_and_a_line_in_the_log(self):
        self.says["Mac"] = ["sh", "-c", "echo ada@10.0.0.7: refused >&2; exit 255"]
        said = self.do("measure")
        self.assertIn("Server: processor not known yet, memory 40.0 %, storage 90.0 %\n", said)
        self.assertIn("Mac: unreachable\n", said)
        self.assertIn("10.0.0.7", said, "the log says more")
        self.time = at("09:05")
        del self.says["Mac"]
        self.assertIn("Server: processor 25.0 %, memory 40.0 %, storage 90.0 %\n", self.do("measure"))
        self.assertEqual([(r["measured_at"], r["machine"], r["not_measured_because"], r["memory_used_bytes"]) for r in sorted(self.looks(), key=lambda r: (r["measured_at"], r["machine"]))], [
            ("2027-01-11 09:00:00", "Mac", "unreachable", None), ("2027-01-11 09:00:00", "Server", None, 40),
            ("2027-01-11 09:05:00", "Mac", None, 40), ("2027-01-11 09:05:00", "Server", None, 40)])
        self.assertNotIn("10.0.0.7", json.dumps(self.looks()), "and what is stored does not")
        self.assertFalse(self.waiting.exists())

    def test_a_dry_run_saves_nothing(self):
        self.assertIn("NOTHING WAS SAVED", self.do("measure", "--dry-run"))
        with self.held():
            self.assertIn("Server: processor", self.do("measure", "--dry-run"))
        self.assertEqual((self.looks(), self.waiting.exists()), ([], False))

    def test_without_machines_or_with_wrong_ones_nothing_is_looked_at(self):
        self.cfg["machines"][1]["ssh"] = "-oProxyCommand=x"
        self.save()
        self.assertIn("take its target for an option", self.do("measure", code=2))
        del self.cfg["machines"]
        self.save()
        self.assertIn("names no machines", self.do("measure", code=2))
        self.assertEqual(self.looks(), [])

    def test_an_hour_without_the_database_is_brought_in_with_its_own_times(self):
        for n in range(12):
            self.time = at(f"10:{5 * n:02}")
            with self.held() if n % 2 else self.elsewhere():
                said = self.do("measure")
            self.assertIn("What it did not take waits in", said)
            self.assertIn("Server: processor", said)
        self.assertEqual((self.looks(), len(self.wait_files())), ([], 24))
        again = self.wait_files()[3]
        text = again.read_text()
        self.time = at("11:00")
        self.assertNotIn("waits", self.do("measure"))
        self.assertFalse(self.waiting.exists())
        self.waiting.mkdir()
        again.write_text(text)          # it was killed before it could delete this one
        self.do("record", "code-started", "--in", self.folder("a"))
        self.assertFalse(self.waiting.exists(), "a step brings them in too")
        times = [f"2027-01-11 10:{5 * n:02}:00" for n in range(12)] + ["2027-01-11 11:00:00"]
        self.assertEqual(sorted((r["machine"], r["measured_at"]) for r in self.looks()), [(m, t) for m in ("Mac", "Server") for t in times])
        self.assertEqual(self.percents(), [None] + [25] * 12, "as if it had never been away")

    def test_its_own_rows_come_first_and_then_what_waits(self):
        with self.held():
            self.do("measure")
        self.time = at("09:05")
        with mock.patch.object(ps, "bring_in", side_effect=SystemExit(0)):         # its own clock ends it there
            self.do("measure")
        self.assertEqual(({r["measured_at"] for r in self.looks()}, len(self.wait_files())), ({"2027-01-11 09:05:00"}, 2))
        self.time = at("09:10")
        with mock.patch.object(ps, "bring_in", side_effect=store.Trouble("away")):
            self.assertIn("The database cannot be had now (away)", self.do("measure"))
        self.assertEqual(len(self.looks()), 4)
        self.do("measure")
        self.assertEqual((len(self.looks()), self.waiting.exists()), (6, False))

    def test_one_that_never_ends_is_ended_by_the_commands_own_clock(self):
        """Whatever hangs: the row of the machine that did answer is saved by then, and the next run can start."""
        code = f"""import sys
sys.path.insert(0, {str(HERE)!r})
import process_statistics as ps
ps.MEASURING_SECS = 5
ps.machines.command_for = lambda m: ["echo", {self.answer()!r}] if m["name"] == "Server" else ["sleep", "30"]
sys.exit(ps.main(["measure"]))"""
        done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, -signal.SIGALRM, done.stderr)
        self.assertIn("Server: processor", done.stdout)
        self.assertEqual([r["machine"] for r in self.db().all_rows("machine_measurements")], ["Server"])
        self.assertTrue(ps.machines.LOOK_SECS + 4 * store.BUSY_SECS < ps.MEASURING_SECS < 300, "a look that hangs is given up long before, and all of it before the next run")

    def test_several_at_once_leave_one_row_for_each_time(self):
        """For real: the clock and this machine too."""
        self.cfg["machines"] = [{"name": "Here", "storage_path": "/"}]
        self.save()
        running = [subprocess.Popen([sys.executable, "-B", str(HERE / "process_statistics.py"), "measure"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                   for _ in range(5)]
        for p in running:
            self.assertRegex(p.communicate(timeout=120)[0], r"^Here: processor .*, memory \d+\.\d %, storage \d+\.\d %\n$")
        times = [r["measured_at"] for r in self.db().all_rows("machine_measurements")]
        self.assertEqual((len({*times}), {p.returncode for p in running}), (len(times), {0}))

    def test_the_units_measure_with_the_config_of_the_home_they_name(self):
        """Their own lines, in an environment as bare as the service manager's, filled in as the instruction does it."""
        self.cfg["machines"] = [{"name": "Here", "storage_path": "/"}]
        self.save()
        blanks = {"<agent-home>": self.agents / "ada", "<fleet>": HERE.parents[2], "<python>": "/usr/bin/python3", "<launchd-prefix>": "com.example"}
        unit, job = ((HERE / f"installation/process-statistics-measure.{kind}.example").read_text() for kind in ("service", "plist"))
        self.assertRaises(Exception, plistlib.loads, job.encode())      # one that is not filled in cannot be loaded
        for blank, value in blanks.items():
            self.assertIn(f"s|{blank}|", (HERE / "installation/INSTRUCTION.md").read_text())
            unit, job = unit.replace(blank, str(value)), job.replace(blank, str(value))
        lines = [x for x in unit.splitlines() if not x.startswith("#")]
        [variable] = [x.partition("=")[2] for x in lines if x.startswith("Environment=")]
        [command] = [x.partition("=")[2] for x in lines if x.startswith("ExecStart=")]
        job = plistlib.loads(job.encode())
        self.assertEqual((job["Label"], job["StartInterval"]), ("com.example.process-statistics-measure", 300))
        timer = (HERE / "installation/process-statistics-measure.timer.example").read_text().splitlines()
        self.assertIn("OnCalendar=*:00/5", timer)
        self.assertEqual(("Persistent=true" in timer, job["RunAtLoad"]), (True, True), "after a pause of the host the first look comes at once, and the check is green again")
        host = self.home / ".config/agent-fleet"
        host.mkdir(parents=True)
        shutil.copy(os.environ["FLEET_HOST_CONFIG"], host / "host.json")
        self.be("ben")
        for (python, *rest), more in ((command.split(), dict([variable.split("=", 1)])), (job["ProgramArguments"], job["EnvironmentVariables"])):
            self.assertEqual(python, "/usr/bin/python3")
            done = subprocess.run([sys.executable, *rest], env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(self.home), **more},
                                  cwd="/", capture_output=True, text=True, timeout=60)
            self.assertEqual((done.returncode, done.stdout[:16]), (0, "Here: processor "), done.stderr)
            self.assertNotIn("SAVED", done.stdout)
            with store.writing(db := self.db()):
                self.assertEqual(db._execute("DELETE FROM machine_measurements").rowcount, 1, "and the next one saves its own")

    def test_the_check_is_green_only_while_somebody_looks(self):
        code, line = Install.check(self)
        self.assertEqual((code, "measuring the machines has stopped: the newest row is older than a day, or there is none" in line), (1, True), line)
        self.do("measure")
        self.assertEqual(Install.check(self)[0], 0)
        self.time = at("09:10:59")
        self.assertEqual(Install.check(self)[0], 0)
        self.time = at("09:11")
        code, line = Install.check(self)
        self.assertEqual((code, "the newest row is of 2027-01-11 09:00:00 UTC" in line), (1, True), line)
        self.assertIn("Steps are recorded all the same", line)      # exit 1 tells an agent not to go on
        self.waiting.mkdir()
        (self.waiting / "20270111T090500.000000Z-77.refused").write_text("{}")      # as an older version leaves a look it does not know
        self.assertIn(f"1 were not taken: look into {self.waiting}", Install.check(self)[1], "the cause is in the line")
        del self.cfg["machines"]
        self.save()
        self.assertEqual(Install.check(self)[0], 0, "an install that measures nothing misses nothing")


if __name__ == "__main__":
    unittest.main()

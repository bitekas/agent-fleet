#!/usr/bin/env python3
"""The contract of store.py: what every database behind /process-statistics keeps, checked on the database itself.

ONE SET OF CASES FOR EVERY DATABASE. `Contract` holds them and knows no database; each class below it only says how to make an
empty one. A database that process_statistics.py may use passes all of them, and nothing is promised that no case checks.

EVERY PROMISE HAS A CONTROL that goes without it and must show the damage: a clock read before the turn, a look outside
`reading()`. When a control passes, the case beside it measures nothing.

All names, codes and times are invented.

Run: python3 .claude/skills/process-statistics/store.test.py [-k <name>]
"""
import json
import os
import resource
import signal
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(os.path.realpath(__file__)).parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2] / "lib"))
import statistics_example as example  # noqa: E402
import store  # noqa: E402
from fleetlib import _testkit  # noqa: E402

WORDS = "THE-REQUEST-IN-SOMEBODYS-OWN-WORDS"
DAY = "2027-01-11"
TEXTS = ["Ada", "ada", "ada ", " ada", "\u00e4da", "a\u0308da", "\U0001f600 \u4f60\u597d", "a'b\"c`d\\e%s?:x\n\t;--", "", "x" * 300_000,
         "".join(map(chr, range(32)))]
WORKER = """import json, os, signal, sys, time
sys.path.insert(0, %r)
import store
how, name, times = sys.argv[2], sys.argv[3], int(sys.argv[4])
db = store.open_store(json.loads(sys.argv[1]))
for n in range(times):
    before = time.time_ns()
    if how == "early":
        print("read", flush=True)
        sys.stdin.readline()
    with store.writing(db):
        at = before if how == "early" else time.time_ns()
        db.add_step(assignment=name, step="code started", happened_at=f"{at:020}")
        if how == "killed":
            print("written", flush=True)
            time.sleep(60)
""" % str(HERE)


class Contract:
    """The cases. A class for one database gives `place()`: where an empty one can be made, as store.make() takes it."""

    def setUp(self):
        super().setUp()
        self.where = self.place()
        self.db = self.kept(store.make(self.where))

    def kept(self, db):
        self.addCleanup(db.close)
        return db

    def other(self):
        """A second connection to the same database."""
        return self.kept(store.open_store(self.where))

    def add(self, assignment="ada/dark-mode", step="code started", when="10:00:00", db=None, **more):
        db = db or self.db
        with store.writing(db):
            return db.add_step(assignment=assignment, step=step, happened_at=f"{DAY} {when}", agent="ada", **more)

    def worker(self, how, name, times):
        return subprocess.Popen([sys.executable, "-B", "-c", WORKER, json.dumps(self.where), how, name, str(times)],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def end(self, *workers):
        """Let them go on, and wait for all of them."""
        for w in workers:
            w.communicate("go\n", timeout=240)
        self.assertEqual({w.returncode for w in workers}, {0})

    def times(self):
        """In the order of the steps' numbers."""
        return [r["happened_at"] for r in sorted(self.db.all_rows("steps"), key=lambda r: r["step_id"])]

    def everything(self, db):
        return {t: sorted(db.all_rows(t), key=lambda r: json.dumps(r, sort_keys=True)) for t in store.TABLES}

    def filled(self):
        """At least one row in every table, with texts and numbers that a careless copy would change."""
        first, second = self.add(git_commit="c1"), self.add(step="code ready", when="11:00:00", lines_added=3)
        with store.writing(self.db):
            self.db.set_tickets("ada/dark-mode", ["7F3", "7B12"])
            self.db.set_engagements("ada/dark-mode", "a1", [("ada", "example-model-5", "max"), ("ada", "example-model-5", None)])
            self.db.add_question(assignment="ada/dark-mode", person_chat_id="chat:u1", question_address="m1", asked_at=f"{DAY} 10:10:00", agent="ada")
            self.db.note_test_run(test_run_id="1-1", assignment="ada/dark-mode", phase="probes", joined_queue_at=f"{DAY} 10:20:00")
            self.db.set_tokens("ada/dark-mode", "a1", "engineer", {(first, "example-model-5"): [1, 2, 3, 4], (second, None): [2**53 + 1, 0, 0, 5]}, f"{DAY} 12:00:00")
            self.db.save_tickets({"p1": {"code": "7F3", "rank": 0.1, "name": TEXTS[6], "request_wording": TEXTS[7]}, "p2": {"code": None}})
            self.db.save_statistics([{"ticket_code": "7F3", "implementation_hours": 1 / 3, "code_review_rounds": 2, "measurement_notes": ""}])
            self.db.add_measurements([self.look("10:00:00"), self.look("10:05:00", processor_busy_seconds_counter=None, not_measured_because="timed_out")])
            for table in ("releases", "landed_lines", "account_switches", "standstills", "working_times", "copies"):
                self.db.insert_rows(table, example.ROWS[table])
            self.db.add_wait(waiting_ticket_code="7F3", awaited_ticket_code="7B12", began_at=f"{DAY} 10:00:00", agent="ada")
            self.db.save_statuses({"p1": "In work", "p2": None}, f"{DAY} 10:00:00")
        return first, second

    def look(self, when, machine="The server", **more):
        return {"machine": machine, "measured_at": f"{DAY} {when}", "seconds_since_start": 517474, "processor_busy_seconds_counter": 6723000.14,
                "processor_total_seconds_counter": 16442161.79, "storage_used_bytes": 1090252677120, **more}

    # -------------------------------------------------------------- what is kept

    def test_a_text_comes_back_exactly_as_it_was_given(self):
        with store.writing(self.db):
            self.db.save_tickets({f"p{n}": {"code": f"7F{n}", "name": text, "request_wording": None} for n, text in enumerate(TEXTS)})
        got = {r["notion_page_id"]: (r["name"], r["request_wording"]) for r in self.other().tickets()}
        self.assertEqual(got, {f"p{n}": (text, None) for n, text in enumerate(TEXTS)})

    def test_two_names_that_look_alike_are_two(self):
        names = [f"{t}/x" for t in TEXTS[:7]]
        for n, name in enumerate(names):
            self.add(name)
            with store.writing(self.db):
                self.db.set_tickets(name, [f"7F{n}"])
        self.assertEqual([self.db.tickets_of(name) for name in names], [[f"7F{n}"] for n in range(len(names))])
        self.assertEqual([len(self.db.steps_of(name)) for name in names], [1] * len(names))
        self.assertEqual(self.db.assignments(), sorted(names), "and the order is the one Python has")

    def test_a_space_at_the_end_makes_another_text(self):
        """In every key and in every search: some databases compare as if it were not there."""
        pair = ("x", "x ")
        with store.writing(self.db):
            for n, x in enumerate(pair):
                step = self.db.add_step(assignment=x, step="code started", happened_at=str(n), agent="ada")
                self.db.set_tickets(x, [f"7F3{x}"])
                self.db.save_tickets({x: {"code": x.upper(), "name": str(n)}})
                self.db.save_statistics([{"ticket_code": x, "tests_by_phase": str(n)}])
                self.db.note_test_run(x, assignment=x, joined_queue_at=str(n))
                self.db.add_question(assignment=x, person_chat_id="u", question_address=str(n), asked_at=str(n), agent="ada")
                self.db.set_engagements(x, "a1", [("ada", str(n), None)])
                self.db.set_tokens(x, f"a{x}", "engineer", {(step, None): [n] * 4}, str(n))
        db = self.other()
        for n, x in enumerate(pair):
            self.assertEqual([r["happened_at"] for r in db.steps_of(x)], [str(n)])
            self.assertEqual((db.tickets_of(x), db.assignments_of_ticket(f"7F3{x}")), ([f"7F3{x}"], [x]))
            self.assertEqual([r["name"] for r in db.tickets_with_code(x.upper())], [str(n)])
            self.assertEqual([(r["test_run_id"], r["joined_queue_at"]) for r in db.test_runs_of(x)], [(x, str(n))])
            self.assertEqual([q["asked_at"] for q in db.questions_of(x)], [str(n)])
            self.assertEqual([e["model"] for e in db.engagements_of(x)], [str(n)])
            self.assertEqual(([r["output_tokens"] for r in db.tokens_of(x)], db.assignments_of_subagent(f"a{x}")), ([n], [x]))
        self.assertEqual(db.assignments(), [*pair])
        self.assertEqual({r["ticket_code"]: r["tests_by_phase"] for r in db.all_rows("ticket_statistics")}, {"x": "0", "x ": "1"})
        with store.writing(self.db):
            self.db.rename_codes({"x ": "y"})
            self.db.ticket_has_new_page("x ", "z")
            self.db.drop_engagements("x ")
        self.assertEqual(({r["ticket_code"] for r in db.all_rows("ticket_statistics")}, {r["notion_page_id"] for r in db.tickets()}, len(db.engagements_of("x"))),
                         ({"x", "y"}, {"x", "z"}, 1))

    def test_a_number_comes_back_exactly(self):
        for rank in (0.1, 1 / 3, 1e-9, 123456789.123456789, -0.5, None):
            with store.writing(self.db):
                self.db.save_tickets({"p": {"code": "7F1", "rank": rank}})
            self.assertEqual([r["rank"] for r in self.other().tickets()], [rank])
        n = self.add(lines_added=2**53 + 1)
        row = self.other().step(n)
        self.assertEqual((row["lines_added"], type(row["lines_added"]), row["lines_removed"]), (2**53 + 1, int, None))

    def test_a_name_that_is_too_long_is_refused_and_never_cut(self):
        name = "n" * 5000
        try:
            self.add(name)
        except store.failures():
            self.assertEqual(self.db.assignments(), [])
        else:
            self.assertEqual(self.db.assignments(), [name])
        self.add("n" * 500)
        self.assertIn("n" * 500, self.db.assignments(), "a folder of the longest name a disk allows fits")

    def test_a_row_is_a_dict_with_the_stored_names(self):
        self.filled()
        for table, fields in store.TABLES.items():
            for row in self.db.all_rows(table):
                self.assertEqual((type(row), list(row)), (dict, [f.split()[0] for f in fields]), table)

    # -------------------------------------------------------------- the operations

    def test_steps(self):
        first, second = self.add(), self.add(step="code ready", when="11:00:00")
        self.add("ben/other")
        self.assertLess(first, second)
        self.assertEqual([(r["step_id"], r["step"]) for r in self.db.steps_of("ada/dark-mode")], [(first, "code started"), (second, "code ready")])
        with store.writing(self.db):
            self.db.change_step(second, lines_added=7, recorded_by_subagent_id="a1")
            self.db.change_step(first, withdrawn_reason="wrong folder")
        self.assertEqual([(r["lines_added"], r["recorded_by_subagent_id"]) for r in self.db.steps_of("ada/dark-mode")], [(7, "a1")])
        self.assertEqual(self.db.step(first)["withdrawn_reason"], "wrong folder")
        self.assertIsNone(self.db.step(10_000))
        self.assertEqual(self.db.assignments(), ["ada/dark-mode", "ben/other"])
        third = self.add("cy/late", when="23:00:00")
        with store.writing(self.db):
            self.db.add_step(assignment="nobody/late", step="code started", happened_at=f"{DAY} 23:00:00", agent=None)
        self.assertEqual([r["step_id"] for r in self.db.steps_without_recorder(f"{DAY} 12:00:00")], [third], "without an agent there is no log to look in")
        self.assertEqual(self.db.count_rows("steps"), 5)

    def test_work_and_its_tickets(self):
        self.assertEqual((self.db.tickets_of("ada/a"), self.db.count_records("ada/a"), self.db.ticket_codes()), ([], 0, []))
        with store.writing(self.db):
            self.db.set_tickets("ada/a", ["7F3", "7B1"])
            self.db.set_tickets("ben/a", ["7F3"])
        self.assertEqual((self.db.tickets_of("ada/a"), self.db.assignments_of_ticket("7F3"), self.db.ticket_codes()), (["7B1", "7F3"], ["ada/a", "ben/a"], ["7B1", "7F3"]))
        with store.writing(self.db):
            self.db.set_tickets("ada/a", ["7F4"])
            self.db.add_question(assignment="cy/a", person_chat_id="u", question_address="m", asked_at="t", agent="cy")
            self.db.note_test_run(test_run_id="1-1", assignment="dee/a", joined_queue_at="t")
        self.add("ada/ab")
        self.add("eve/a")
        self.assertEqual((self.db.tickets_of("ada/a"), self.db.assignments_of_ticket("7F3")), (["7F4"], ["ben/a"]))
        self.assertEqual(self.db.assignments_in_folders_named("a"), ["eve/a", "cy/a", "ada/a", "ben/a"], "steps first, then questions, then tickets; tests alone are no use")
        self.assertEqual([self.db.count_records(a) for a in ("ada/a", "ada/ab", "cy/a", "dee/a")], [0, 1, 1, 1])

    def test_questions(self):
        with store.writing(self.db):
            numbers = [self.db.add_question(assignment="ada/a", person_chat_id="u", question_address=f"m{n}", asked_at=f"{DAY} 1{n}:00:00", agent="ada") for n in range(3)]
            self.db.change_question(numbers[1], wait_ended_at=f"{DAY} 12:00:00", answer_address="m9")
            self.db.change_question(numbers[2], withdrawn_reason="typed twice")
        self.assertEqual([q["question_id"] for q in self.db.questions_of("ada/a")], numbers[:2])
        self.assertEqual([q["question_id"] for q in self.db.open_questions(f"{DAY} 23:00:00")], numbers[:1])
        self.assertEqual(self.db.open_questions(f"{DAY} 10:00:00"), [])
        self.assertEqual((self.db.question(numbers[2])["withdrawn_reason"], self.db.question(10_000)), ("typed twice", None))

    def test_the_first_value_of_a_test_run_stays_and_the_last_start_counts(self):
        def note(**fields):
            with store.writing(self.db):
                self.db.note_test_run(test_run_id="1-1", **fields)
            r = self.db.test_runs_of("ada/a")
            return r and tuple(r[0][f] for f in ("phase", "joined_queue_at", "started_at", "ended_at", "agent"))
        self.assertEqual(note(ended_at="t9", joined_queue_at="t1"), [])
        self.assertEqual(note(assignment="ada/a", phase="probes", started_at="t5", joined_queue_at="t1", agent="ada"), ("probes", "t1", "t5", "t9", "ada"))
        self.assertEqual(note(assignment="ben/b", phase="other", started_at="t3", ended_at="t7", joined_queue_at="t1", agent="ben"), ("probes", "t1", "t5", "t9", "ada"))
        self.assertEqual(note(started_at="t6", joined_queue_at="t1"), ("probes", "t1", "t6", "t9", "ada"))
        self.assertEqual(self.db.test_runs_of("ben/b"), [])

    def test_engineers(self):
        with store.writing(self.db):
            self.db.set_engagements("ada/a", "a1", [("ada", "m1", "high"), ("ada", "m2", None)])
            self.db.set_engagements("ada/a", "a2", [(None, None, None)])
            self.db.set_engagements("ada/a", "a1", [("ada", "m3", "max")])
        self.assertEqual({(e["subagent_id"], e["model"]) for e in self.db.engagements_of("ada/a")}, {("a2", None), ("a1", "m3")})
        with store.writing(self.db):
            self.db.drop_engagements("ada/a")
        self.assertEqual(self.db.engagements_of("ada/a"), [])

    def test_tokens(self):
        first, second = self.add("ada/a"), self.add("ada/a", "code ready")
        third = self.add("ada/b")
        with store.writing(self.db):
            self.db.set_tokens("ada/a", "a1", "engineer", {(first, "m1"): [1, 1, 1, 1], (second, "m1"): [2, 2, 2, 2]}, "t5")
            self.db.set_tokens("ada/b", "a1", "engineer", {(third, "m1"): [3, 3, 3, 3]}, "t4")
            self.db.set_tokens("ada/a", "a1", "engineer", {(second, "m1"): [4, 4, 4, 4], (second, "m2"): [5, 5, 5, 5]}, "t6")
            self.db.keep_tokens_of_a_lost_log("ada/a", "a1", "engineer", first, "t8")         # what was read before stays
            self.db.keep_tokens_of_a_lost_log("ada/a", "a2", "expert", first, "t7")           # nothing was: a row without numbers
        got = sorted((r["step_id"], r["subagent_id"], r["role"], r["model"], r["output_tokens"], r["counted_at"]) for r in self.db.tokens_of("ada/a"))
        self.assertEqual(got, [(first, "a2", "expert", None, None, "t7"), (second, "a1", "engineer", "m1", 4, "t8"), (second, "a1", "engineer", "m2", 5, "t8")])
        self.assertEqual((self.db.assignments_of_subagent("a1"), self.db.tokens_counted_at()), (["ada/a", "ada/b"], {"ada/a": "t7", "ada/b": "t4"}))
        with store.writing(self.db):
            self.db.move_tokens(second, first)
            self.db.forget_when_tokens_were_counted("ada/a")
        self.assertEqual({(r["step_id"], r["counted_at"]) for r in self.db.tokens_of("ada/a")}, {(first, "")})
        self.assertEqual(self.db.tokens_counted_at()["ada/b"], "t4")

    def test_the_copy_of_the_tracker(self):
        with store.writing(self.db):
            self.db.save_tickets({"p1": {"code": "7F1", "name": "one"}, "p2": {"code": "7f2", "name": "two", "merged_at": DAY}})
            self.db.save_tickets({"p1": {"name": "uno"}, "p3": {"code": "7F3"}})
        got = {r["notion_page_id"]: (r["code"], r["name"]) for r in self.db.tickets()}
        self.assertEqual(got, {"p1": ("7F1", "uno"), "p2": ("7f2", "two"), "p3": ("7F3", None)}, "a field that is not given keeps its value")
        self.assertEqual([t["merged_at"] for t in self.db.tickets_with_code("7F2")], [DAY])
        with store.writing(self.db):
            self.db.ticket_has_new_page("p2", "p9")
        self.assertEqual(sorted(r["notion_page_id"] for r in self.db.tickets()), ["p1", "p3", "p9"])

    def test_a_ticket_waits_for_another_one(self):
        with store.writing(self.db):
            first, second = (self.db.add_wait(waiting_ticket_code=a, awaited_ticket_code=b, began_at=f"{DAY} 10:00:00", agent="ada") for a, b in (("7F1", "7F2"), ("7F2", "7F3")))
            self.db.change_wait(first, ended_at=f"{DAY} 11:00:00")
            self.db.change_wait(second, withdrawn_reason="another ticket was meant")
        self.assertEqual([(w["wait_id"], w["waiting_ticket_code"], w["awaited_ticket_code"], w["ended_at"]) for w in self.db.waits()], [(first, "7F1", "7F2", f"{DAY} 11:00:00")])
        self.assertEqual((self.db.wait(second)["withdrawn_reason"], self.db.wait(10_000)), ("another ticket was meant", None))

    def test_an_errand_is_a_folder_a_helper_or_what_an_agent_did_itself(self):
        with store.writing(self.db):
            numbers = [self.db.add_errand(agent="ada", line=line, **more) for line, more in (
                ("own", {"began_at": f"{DAY} 10:00:00"}), ("folder", {"assignment": "ada/a"}), ("helper", {"subagent_id": "a1"}), ("own and wrong", {}), ("folder and wrong", {"assignment": "ada/b"}), ("helper and wrong", {"subagent_id": "a2"}))]
            for n in numbers[3:]:
                self.db.change_errand(n, withdrawn_reason="a mistake")
        self.assertEqual([e["line"] for e in self.db.errands()], ["own", "folder", "helper"])
        self.assertEqual(self.db.own_errands(), numbers[:1])
        said = [self.db.errand_of(*asked) for asked in (("errand_id", numbers[0]), ("assignment", "ada/a"), ("subagent_id", "a1"), ("assignment", "ada/b"), ("subagent_id", "a2"), ("assignment", "a1"), ("line", "own"), ("line", "own and wrong"))]
        self.assertEqual([e and e["line"] for e in said], ["own", "folder", "helper", None, None, None, "own", None])
        self.assertRaises(KeyError, self.db.errand_of, "line = '' OR errand_id", 1)
        self.assertEqual((self.db.errand(numbers[3])["withdrawn_reason"], self.db.errand(10_000)), ("a mistake", None))

    def test_whose_helper_somebody_is(self):
        """Hours saved before that was known get it later, and only those."""
        hours = [{"subagent_id": who, "assignment": of, "agent": agent, "began_at": f"{DAY} 10:0{n}:00", "ended_at": f"{DAY} 10:0{n}:30"} for n, (who, of, agent) in enumerate((("a1", None, None), ("a1", "ben/b", None), ("a1", "ada/a", None), ("a2", None, "ben")))]
        with store.writing(self.db):
            self.db.insert_rows("working_times", hours)
        self.assertEqual((self.db.helpers_without_an_agent(), self.db.folders_of_helper("a1"), self.db.folders_of_helper("a2")), (["a1"], ["ada/a", "ben/b"], []))
        with store.writing(self.db):
            self.db.save_whose_helpers({"a1": "ada"})
        self.assertEqual(sorted((r["subagent_id"], r["agent"]) for r in self.db.all_rows("working_times")), [("a1", "ada")] * 3 + [("a2", "ben")])
        self.assertEqual(self.db.helpers_without_an_agent(), [])

    def test_a_status_gets_a_row_only_when_it_changed(self):
        for at, now in (("t1", {"p1": "To do", "p2": None}), ("t2", {"p1": "To do", "p2": None}), ("t3", {"p1": "Testing", "p2": "To do"}), ("t4", {"p2": "To do"}), ("t5", {"p1": "To do", "p2": "to do"})):
            with store.writing(self.db):
                self.db.save_statuses(now, at)
        said = {"p1": [("t1", "To do"), ("t3", "Testing"), ("t5", "To do")], "p2": [("t1", None), ("t3", "To do"), ("t5", "to do")]}
        self.assertEqual(self.db.statuses(), said)
        with store.writing(self.db):
            self.db.ticket_has_new_page("p1", "p9")
        self.assertEqual(self.db.statuses(), {"p2": said["p2"], "p9": said["p1"]}, "a page made anew goes on with them")

    def test_codes_that_change_place_stay_two(self):
        with store.writing(self.db):
            for n in "1234":
                self.db.set_tickets(f"ada/{n}", [f"7F{n}"])
            self.db.save_statistics([{"ticket_code": f"7F{n}", "tests_by_phase": n} for n in "1234"])
            self.db.add_landed_lines({"git_commit": n, "ticket_codes": some} for n, some in enumerate(("7F1", "7F2", "7F1, 7F2", "7F31", None)))
            self.db.set_folder_tickets({"ada/5": ["7F1", "7F3"], "ada/6": [], "ada/7": ["7F9"]})
            self.db.set_folder_tickets({"ada/7": ["7F2"]})
            for a, b in (("7F1", "7F2"), ("7F3", "7F5")):
                self.db.add_wait(waiting_ticket_code=a, awaited_ticket_code=b)
            self.db.rename_codes({"7F1": "7F2", "7F2": "7F1", "7F3": "7F4"})
        self.assertEqual([(w["waiting_ticket_code"], w["awaited_ticket_code"]) for w in self.db.waits()], [("7F2", "7F1"), ("7F4", "7F5")])
        self.assertEqual(self.db.folder_tickets(), {"ada/5": ["7F2", "7F4"], "ada/6": [], "ada/7": ["7F1"]})
        self.assertEqual([r["ticket_codes"] for r in sorted(self.db.all_rows("landed_lines"), key=lambda r: r["git_commit"])], ["7F2", "7F1", "7F2, 7F1", "7F31", None])
        self.assertEqual({a: self.db.tickets_of(f"ada/{a}") for a in "1234"}, {"1": ["7F2"], "2": ["7F1"], "3": ["7F4"], "4": ["7F4"]})
        self.assertEqual({r["ticket_code"]: r["tests_by_phase"] for r in self.db.all_rows("ticket_statistics")}, {"7F2": "1", "7F1": "2", "7F4": "3"})

    def test_the_numbers_of_a_ticket_are_replaced_and_dropped(self):
        with store.writing(self.db):
            self.db.save_statistics([{"ticket_code": "7F1", "measurement_notes": "n", "tokens_used": 5}, {"ticket_code": "7F2"}])
            self.db.save_statistics([{"ticket_code": "7F1", "measurement_notes": "m"}])
            self.db.drop_empty_statistics(["7F1", "7F2"])        # only the ones without any
        self.assertEqual([(r["ticket_code"], r["measurement_notes"], r["tokens_used"]) for r in self.db.all_rows("ticket_statistics")], [("7F1", "m", None)])

    def test_a_machine_has_one_row_for_each_time(self):
        rows = [self.look("10:00:00"), self.look("10:00:00", "the server "), self.look("10:05:00", not_measured_because="unreachable")]
        with store.writing(self.db):
            self.assertEqual(self.db.add_measurements([]), 0)
            self.assertEqual(self.db.add_measurements([rows[2], *rows[:2], rows[0]]), 3)
            self.assertEqual(self.db.add_measurements(self.look(f"10:0{n}:00", memory_used_bytes=5) for n in range(7)), 5, "only the times that were not there")
        self.assertEqual([r["measured_at"][-8:] for r in self.db.measurements(DAY, "2028")], ["10:00:00", "10:00:00", *(f"10:0{n}:00" for n in range(1, 7))])
        [server] = [r for r in self.db.measurements(f"{DAY} 10:00:00", f"{DAY} 10:01:00") if r["machine"] == "The server"]
        self.assertEqual(server, {**dict.fromkeys(store.names("machine_measurements")), **rows[0]}, "the first one stays, and what was not given is None")
        self.assertEqual(self.db.measurements(f"{DAY} 10:06:01", "2028"), [])

    # -------------------------------------------------------------- what the hourly copy saves

    def test_a_release_gets_what_it_did_not_say_and_loses_nothing(self):
        with store.writing(self.db):
            self.db.add_releases([{"name": "1.2.40", "version": "1.2", "git_commit": "c1", "server_live_at": "t1"}])
            self.db.add_releases([{"name": "other", "git_commit": "c1", "server_live_at": "t9", "stores_live_at": "t3"}, {"name": "1.3", "git_commit": "c2"}, {"name": "1.4", "git_commit": "c2"}])
        self.assertEqual([(r["name"], r["version"], r["git_commit"], r["server_live_at"], r["stores_live_at"]) for r in sorted(self.db.all_rows("releases"), key=lambda r: r["git_commit"])],
                         [("1.2.40", "1.2", "c1", "t1", "t3"), ("1.3", None, "c2", None, None)])

    def test_a_landed_commit_is_tied_to_its_work_later(self):
        with store.writing(self.db):
            self.db.add_landed_lines([{"git_commit": "c1", "kind": "implementation", "assignment": "ada/a"}, {"git_commit": "c2", "kind": "implementation"}, {"git_commit": "c2", "kind": "unit tests"}])
            self.assertEqual(self.db.landed_commits(), {"c1", "c2"})
            self.db.tie_commits({"c2": "ada/b"})
        self.assertEqual({(r["git_commit"], r["assignment"]) for r in self.db.all_rows("landed_lines")}, {("c1", "ada/a"), ("c2", "ada/b")})

    def test_switches_standstills_and_copies_are_there_once(self):
        with store.writing(self.db):
            for _ in range(2):
                self.db.add_account_switches([{"agent": "ada", "switched_at": "t1"}, {"agent": "ben", "switched_at": "t1"}])
                self.db.set_copied("tickets", "t1")
            self.db.save_standstills([{"agent": "ada", "account_used_up_at": "t1", "went_on_at": None}, {"agent": "ben", "account_used_up_at": "t1", "went_on_at": "t2"}])
            self.db.save_standstills([{"agent": "ada", "account_used_up_at": "t1", "went_on_at": "t3"}])
            self.db.set_copied("tickets", "t2")
        self.assertEqual(self.db.count_rows("account_switches"), 2)
        self.assertEqual([(r["agent"], r["went_on_at"]) for r in self.db.standstills()], [("ada", "t3"), ("ben", "t2")])
        self.assertEqual(self.db.copies(), [{"copied_table": "tickets", "complete_until": "t2"}])

    def test_only_a_run_without_an_end_is_noted_as_gone(self):
        with store.writing(self.db):
            for n, ended in (("1-1", None), ("2-2", "t5"), ("3-3", None)):
                self.db.note_test_run(n, assignment="ada/a", joined_queue_at="t1", ended_at=ended)
            self.assertEqual({r["test_run_id"] for r in self.db.runs_without_an_end()}, {"1-1", "3-3"})
            self.db.note_gone(["1-1", "2-2"], "t7")         # 2-2 ended after somebody looked
            self.db.note_gone(["1-1"], "t8")
        self.assertEqual([(r["test_run_id"], r["ended_at"], r["found_gone_at"]) for r in self.db.test_runs_of("ada/a")], [("1-1", None, "t7"), ("2-2", "t5", None), ("3-3", None, None)])

    # -------------------------------------------------------------- what the page asks. The rows are those of statistics_example.py

    def asked(self):
        example.fill(self.db)
        return self.kept(store.open_to_read(self.where))

    def test_every_answer_has_every_key_and_nothing_else(self):
        """The keys are the contract with the page: one that is left out reads there as `nobody recorded it`."""
        db, all_days = self.asked(), ("2020", "2030")
        for ask, args, keys in (
                ("tickets", (), None), ("releases", (), None), ("questions", (), None), ("account_switches", (), None), ("standstills", (), None),
                ("working_times_of", ("ada/dark-mode",), "working_times"), ("measurements", all_days, "machine_measurements"), ("copies", (), None)):
            with self.subTest(ask=ask):
                rows = getattr(db, ask)(*args)
                self.assertTrue(rows)
                self.assertEqual({tuple(r) for r in rows}, {tuple(store.names(keys or ask))})

    def test_whole_tables_come_row_by_row_as_the_page_reads_them(self):
        db = self.asked()
        rows = example.ROWS
        for table, fields in (
                ("steps", "step_id assignment step happened_at agent findings git_commit"), ("step_tokens", "step_id model role new_input_tokens output_tokens"),
                ("test_runs", "assignment phase agent joined_queue_at started_at ended_at exit_code command_fingerprint found_gone_at"),
                ("working_times", "assignment agent_kind began_at ended_at"), ("landed_lines", "committed_at agent assignment ticket_codes kind lines_added lines_removed")):
            with self.subTest(table):
                got = db.every(table, *fields.split())
                self.assertIs(iter(got), got, "it is read while it is asked for, and not held as a whole")
                self.assertEqual(sorted(got, key=repr), sorted((tuple(r.get(f) for f in fields.split()) for r in rows[table] if not r.get("withdrawn_reason")), key=repr))
        self.assertEqual([*db.every("steps", "step_id")], sorted((r["step_id"],) for r in rows["steps"] if not r.get("withdrawn_reason")))
        with self.assertRaises(KeyError):
            db.every("steps", "step_id, assignment")
        self.assertEqual([r["question_id"] for r in db.questions()], [1, 2, 6, 5, 3, 7], "4 was withdrawn")

    def test_the_runs_come_in_the_order_in_which_they_joined(self):
        """Whatever the order in which they were saved: a call that waited for the database brings an older run after a newer one."""
        with store.writing(self.db):
            for second in (1799679660, 1799679600, 1799679720, 1799679601):
                self.db.note_test_run(f"{second}-7", assignment="ada/a", joined_queue_at=f"t{second}")
        self.assertEqual([r[0] for r in self.db.every("test_runs", "joined_queue_at")], ["t1799679600", "t1799679601", "t1799679660", "t1799679720"])

    def test_a_table_that_is_left_half_way_leaves_the_store_as_it_was(self):
        db = self.asked()
        some = db.every("test_runs", "agent")
        next(some)
        some.close()
        self.assertEqual(db.count_rows("test_runs"), len(example.ROWS["test_runs"]))

    def test_a_ticket_by_its_page(self):
        db = self.asked()
        self.assertEqual([db.ticket_on_page(r["notion_page_id"]) for r in db.tickets()], db.tickets())
        self.assertEqual((db.ticket_on_page("nobody's"), db.ticket_on_page(None)), (None, None))

    def test_what_was_first_recorded(self):
        db = self.asked()
        first = db.first_recorded()
        self.assertEqual((first["steps"], first["token_models"], first["test_runs"], first["server_releases"], first["store_releases"], first["tickets"]),
                         ("2027-03-08 14:00:00", "2027-03-08 14:00:00", "2026-11-01 05:30:00", "2027-02-01 19:00:00", "2027-02-24", "2027-01-20 15:00:00"))
        with store.writing(self.db):
            for table in store.TABLES:
                self.db.replace_rows(table, [])
        self.assertEqual({*db.first_recorded().values()}, {None}, "nothing recorded is no time, and no 0")

    def test_the_releases_and_the_tickets_of_the_work(self):
        db = self.asked()
        self.assertEqual([r["name"] for r in db.releases()], ["1.0", "1.1", "1.2.40", "1.2"])
        self.assertEqual(db.tickets_of_all_assignments(), {"ada/dark-mode": ["7F3"], "ada/dark-mode-attack": ["7F3"], "ada/two-bugs": ["7B12", "7B31"], "ben/offline-lists": ["8F1"],
                                                           "ben/old-sharing": ["7F20"], "ben/tools": [], "cy/new-menu": ["9F9"], "blockers.md 7F3": ["7F3"], "blockers.md 8F1": ["8F1"]}, "[]: for none. ben/notes is missing: nobody has said")
        self.assertEqual((db.tickets_of("ben/old-sharing"), db.assignments_of_ticket("7F20"), db.tickets_of("ada/two-bugs")), ([], [], ["7B12", "7B31"]),
                         "what was said later never reaches the numbers in the tracker")
        self.assertEqual({r["complete_until"] for r in db.copies() if r["copied_table"] == "account_switches"}, {example.STOPPED})

    def test_who_only_reads_changes_nothing(self):
        db, before = self.asked(), self.everything(self.db)
        with self.assertRaises(store.failures()):
            with store.writing(db):
                db.set_copied("tickets", "t9")
        with self.assertRaises(store.failures()):
            db.insert_rows("copies", [{"copied_table": "x"}])           # without a turn too
        self.assertEqual(self.everything(self.db), before)
        with store.reading(db):
            self.assertEqual(len(db.tickets()), 10)

    def test_who_only_reads_is_told_what_an_older_one_lacks(self):
        """And adds nothing: a field that is not there would read as if nobody had recorded it."""
        self.db._execute("ALTER TABLE tickets DROP COLUMN live_at")
        with self.assertRaisesRegex(store.Trouble, r"has no tickets\.live_at yet"):
            store.open_to_read(self.where)
        self.assertNotIn("live_at", self.db.database.fields("tickets"))
        self.other()
        self.kept(store.open_to_read(self.where))

    # -------------------------------------------------------------- several at once

    def test_the_same_look_saved_by_two_at_once_is_one_row(self):
        """Whether it is there already is asked in the turn. Outside of it both would find nothing."""
        added = []

        def second():
            db = store.open_store(self.where)       # in its own thread
            with store.writing(db):
                added.append(db.add_measurements([self.look("10:00:00")]))
            db.close()
        waits = threading.Thread(target=second, daemon=True)
        with store.writing(self.db):
            waits.start()
            time.sleep(0.5)
            self.assertEqual((added, self.db.add_measurements([self.look("10:00:00")])), ([], 1))
        waits.join(60)
        self.assertEqual((added, self.db.count_rows("machine_measurements")), ([0], 1))

    def test_eight_writers_lose_nothing_and_their_numbers_are_in_the_order_of_their_times(self):
        self.end(*(self.worker("turn", f"ada/turn-{n}", 50) for n in range(8)))
        times = self.times()
        self.assertEqual((len(times), times), (400, sorted(times)))

    def test_the_control_of_their_order(self):
        """A clock that is read before the turn gives another order as soon as somebody else has a turn in between."""
        early = self.worker("early", "ada/early", 1)
        self.assertEqual(early.stdout.readline(), "read\n")
        self.end(self.worker("turn", "ada/turn", 1))
        self.end(early)
        times = self.times()
        self.assertEqual((len(times), times), (2, sorted(times, reverse=True)))

    def test_a_writer_that_waited_sees_what_the_one_before_it_saved(self):
        seen = {}

        def look(how, form):
            db = store.open_store(self.where)       # in its own thread
            with form(db):
                if how == "early":
                    db.assignments()
                    looked.set()
                    saved.wait(60)
                seen[how] = db.assignments()
            db.close()
        looked, saved = threading.Event(), threading.Event()
        early = threading.Thread(target=look, args=("early", store.reading), daemon=True)      # so that a red case ends too
        early.start()
        looked.wait(60)
        with store.writing(self.db):
            waits = threading.Thread(target=look, args=("in its turn", store.writing), daemon=True)
            waits.start()
            time.sleep(0.5)
            self.assertNotIn("in its turn", seen, "it waits")
            self.db.add_step(assignment="ada/first", step="code started", happened_at="t")
        saved.set()
        waits.join(60)
        early.join(60)
        self.assertEqual(seen, {"in its turn": ["ada/first"], "early": []}, "the control: who looked before the turn goes on without it")

    def test_a_write_that_fails_leaves_nothing(self):
        with self.assertRaises(ZeroDivisionError):
            with store.writing(self.db):
                self.db.add_step(assignment="ada/a", step="code started", happened_at="t")
                self.db.set_tickets("ada/a", ["7F1"])
                self.assertEqual(self.db.tickets_of("ada/a"), ["7F1"], "the writer itself sees it")
                self.assertEqual(self.other().tickets_of("ada/a"), [], "and nobody else")
                1 / 0
        self.assertEqual((self.db.assignments(), self.db.tickets_of("ada/a")), ([], []))
        self.add("ada/b")
        self.assertEqual(self.other().assignments(), ["ada/b"], "and the next one is saved")

    def test_a_writer_that_is_killed_leaves_nothing_and_holds_nobody_up(self):
        w = self.worker("killed", "ada/killed", 1)
        self.assertEqual(w.stdout.readline(), "written\n")
        w.send_signal(signal.SIGKILL)
        w.communicate()
        began = time.monotonic()
        self.add("ada/next")
        self.assertLess(time.monotonic() - began, store.BUSY_SECS)
        self.assertEqual(self.db.assignments(), ["ada/next"])

    def test_a_full_disk_leaves_the_old_one_in_use_and_no_file(self):
        """In a restore and in a backup. Files of this process may get only so long, which is an error in the middle of the copy."""
        self.filled()
        source = self.kept(store.make({"kind": "sqlite", "file": str(self.tmp / "source.sqlite3")}))
        self.add("ben/restored", db=source)

        def files():
            return sorted(p.name for p in self.tmp.rglob("*") if p.name.startswith(".") or not p.name.endswith(("-wal", "-shm")))
        before, there, limit = self.everything(self.db), files(), resource.getrlimit(resource.RLIMIT_FSIZE)
        for what, does in (("restore", lambda: store.put(self.where, source, "until-1")), ("backup", lambda: self.db.backup(self.tmp / "backup.sqlite3"))):
            with self.subTest(what):
                resource.setrlimit(resource.RLIMIT_FSIZE, (20_000, limit[1]))
                try:
                    self.assertRaises(store.failures(), does)
                finally:
                    resource.setrlimit(resource.RLIMIT_FSIZE, limit)
                self.assertEqual((self.everything(self.other()), files()), (before, there))
        self.assertTrue(self.add("ada/next"))
        new, kept = store.put(self.where, source, "until-1")
        self.assertEqual((self.kept(new).assignments(), len([f for f in kept if f.endswith("3")])), (["ben/restored"], 1), "the control: with room it works")
        self.assertIn("ada/next", self.kept(store.connect(kept[0])).assignments())

    def test_what_killed_copies_left_goes_even_when_the_next_one_fails(self):
        """They may be what has filled the disk."""
        self.filled()
        old, young = self.tmp / ".2027-01-11T05.sqlite3.77.tmp", self.tmp / ".2027-01-11T09.sqlite3.78.tmp"
        for file in (old, young):
            file.write_text("")
        os.utime(old, (time.time() - 3700,) * 2)
        limit = resource.getrlimit(resource.RLIMIT_FSIZE)
        resource.setrlimit(resource.RLIMIT_FSIZE, (20_000, limit[1]))
        try:
            self.assertRaises(store.failures(), self.db.backup, self.tmp / "backup.sqlite3")
        finally:
            resource.setrlimit(resource.RLIMIT_FSIZE, limit)
        self.assertEqual((old.exists(), young.exists(), (self.tmp / "backup.sqlite3").exists()), (False, True, False))

    def test_a_writer_waits_so_long_and_no_longer(self):
        db = self.other()
        with store.writing(self.db):
            self.db.add_step(assignment="ada/first", step="code started", happened_at="t")
            began = time.monotonic()
            with self.assertRaises(store.failures()):
                self.add("ada/second", db=db)
            waited = time.monotonic() - began
        self.assertTrue(store.BUSY_SECS - 1 <= waited < 2 * store.BUSY_SECS, waited)
        self.assertEqual(self.db.assignments(), ["ada/first"])
        self.add("ada/third", db=db)
        self.assertEqual(self.db.assignments(), ["ada/first", "ada/third"], "the same connection goes on")

    def test_a_reader_sees_one_state_and_holds_up_no_writer(self):
        self.add("ada/a")
        reader = self.other()
        with store.reading(reader):
            self.assertEqual(reader.assignments(), ["ada/a"])
            began = time.monotonic()
            self.add("ada/b")
            self.assertLess(time.monotonic() - began, store.BUSY_SECS)
            self.assertEqual(reader.assignments(), ["ada/a"])
        self.assertEqual(reader.assignments(), ["ada/a", "ada/b"], "the control: outside of it every look is a new one")

    def test_the_same_step_is_known_again(self):
        self.add(step="code ready", when="11:00:00")
        number = self.add(when="10:00:00")
        same = dict(assignment="ada/dark-mode", step="code started", happened_at=f"{DAY} 10:00:00", agent="ada")
        self.assertTrue(self.db.has_step(**same))
        for other in ({"assignment": "ada/x"}, {"step": "code ready"}, {"happened_at": f"{DAY} 10:00:01"}, {"agent": None}):
            self.assertFalse(self.db.has_step(**{**same, **other}), other)
        with store.writing(self.db):
            self.db.change_step(number, withdrawn_reason="wrong folder")
        self.assertTrue(self.db.has_step(**same), "also when it was withdrawn since: it does not come back")

    # -------------------------------------------------------------- making, completing, copying

    def test_a_database_that_nobody_made_is_missed_and_not_made(self):
        where = self.place()
        for _ in range(2):
            with self.assertRaises(store.NoDatabase):
                store.open_store(where)

    def test_a_field_of_a_later_version_is_added_in_place(self):
        self.filled()
        before = self.everything(self.db)
        old = store.TABLES["steps"]
        self.addCleanup(store.TABLES.__setitem__, "steps", old)
        store.TABLES["steps"] = [*old, "later TEXT", "later_number INTEGER"]
        new = self.other()
        self.assertEqual([(r["later"], r["later_number"]) for r in new.all_rows("steps")], [(None, None)] * 2)
        with store.writing(new):
            new.change_step(before["steps"][0]["step_id"], later="x")
        store.TABLES["steps"] = old
        self.assertEqual(self.everything(self.db), before, "no row is another one")
        self.assertTrue(self.add(step="code accepted"), "and the version before goes on writing")

    def test_an_index_of_a_later_version_is_added_in_place(self):
        self.addCleanup(store.INDEXED.pop, "tickets_by_merged_at", None)
        store.INDEXED["tickets_by_merged_at"] = ("tickets", "merged_at")
        self.assertTrue(self.db.database.lacks(store.TABLES, store.INDEXED))
        self.assertFalse(self.other().database.lacks(store.TABLES, store.INDEXED))

    def test_the_version_before_keeps_what_a_later_one_added(self):
        """While a host changes over both write, and later fields are not the older one's to lose."""
        self.filled()
        for table in ("tickets", "ticket_statistics"):
            fields = store.TABLES[table]
            self.addCleanup(store.TABLES.__setitem__, table, fields)
            store.TABLES[table] = [*fields, "later TEXT"]
        new = self.other()
        with store.writing(new):
            new.save_tickets({"p1": {"later": "x"}})
            new.save_statistics([{"ticket_code": "7F3", "later": "y"}])
        for table in ("tickets", "ticket_statistics"):
            store.TABLES[table] = store.TABLES[table][:-1]
        with store.writing(self.db):
            self.db.save_tickets({"p1": {"name": "another"}})
            self.db.ticket_has_new_page("p1", "p7")
            self.db.rename_codes({"7F3": "7F4"})
        for table in ("tickets", "ticket_statistics"):
            store.TABLES[table] = [*store.TABLES[table], "later TEXT"]
        self.assertEqual([(r["notion_page_id"], r["name"], r["later"]) for r in new.tickets() if r["code"]], [("p7", "another", "x")])
        self.assertEqual([(r["ticket_code"], r["later"]) for r in new.all_rows("ticket_statistics")], [("7F4", "y")])

    def test_an_error_carries_no_stored_value(self):
        with self.assertRaises(store.failures()) as caught:
            with store.writing(self.db):
                self.db.insert_rows("tickets", [{"notion_page_id": WORDS, "request_wording": WORDS}] * 2)
        said = store.said(caught.exception)
        self.assertNotIn(WORDS, said)
        self.assertTrue(said)
        self.assertEqual(self.db.tickets(), [])

    def test_a_sound_database_is_called_sound(self):
        self.filled()
        self.assertIsNone(self.db.damage())

    def test_a_backup_is_one_sqlite_file_with_every_row(self):
        self.filled()
        target = self.tmp / "monday.sqlite3"
        target.write_text("an older one")
        self.db.backup(target)
        self.assertEqual((target.stat().st_mode & 0o777, [p.name for p in self.tmp.glob("monday*")]), (0o600, ["monday.sqlite3"]))
        copy = self.kept(store.open_store({"kind": "sqlite", "file": str(target)}))
        self.assertEqual(self.everything(copy), self.everything(self.db))
        self.assertIsNone(copy.damage())
        self.assertTrue(copy.is_of_this_skill())

    def test_a_backup_is_put_back_whole_and_what_was_there_is_kept(self):
        self.filled()
        before, backup = self.everything(self.db), self.tmp / "monday.sqlite3"
        self.db.backup(backup)
        last = self.add("ben/later")
        db, files = store.put(self.where, self.kept(store.connect(backup, "ro")), "until-now")
        self.kept(db)
        self.assertEqual(self.everything(db), before)
        kept = self.kept(store.connect(next(f for f in files if ".until-now" in f and f.endswith(".sqlite3"))))
        self.assertEqual(kept.step(last)["assignment"], "ben/later")
        self.assertGreater(self.add("cy/next"), max(r["step_id"] for r in before["steps"]), "and it goes on with a number of its own")
        self.assertEqual(self.db.assignments(), ["ada/dark-mode", "cy/next"], "a connection from before writes into the one that is in use now")

    def test_a_backup_from_before_a_field_or_a_table_was_there_is_taken(self):
        now, indexed = {**store.TABLES}, {**store.INDEXED}

        def as_now():
            store.TABLES.update(now)
            store.INDEXED.update(indexed)
        self.addCleanup(as_now)
        store.TABLES["steps"] = now["steps"][:6]
        for name in ("step_tokens_by_step_id", "step_tokens_by_subagent_id"):
            del store.INDEXED[name]
        del store.TABLES["step_tokens"]
        file = self.tmp / "old.sqlite3"
        old = self.kept(store.make({"kind": "sqlite", "file": str(file)}))
        n = self.add("ada/a", db=old)
        as_now()
        db, _ = store.put(self.where, self.kept(store.connect(file, "ro")), "until-now")
        self.kept(db)
        self.assertEqual((db.step(n)["assignment"], db.step(n)["git_commit"], db.all_rows("step_tokens")), ("ada/a", None, []))

    def test_a_copy_that_would_lose_something_is_refused_and_names_it(self):
        self.filled()
        now = {**store.TABLES}
        self.addCleanup(store.TABLES.update, now)
        self.addCleanup(store.TABLES.pop, "later_table", None)
        target = self.kept(store.make({"kind": "sqlite", "file": str(self.tmp / "target.sqlite3")}))
        for later, name in (({"steps": [*now["steps"], "later TEXT"]}, "steps.later"), ({"later_table": ["a TEXT"]}, "later_table, steps.later")):
            store.TABLES.update(later)
            self.other()        # the later version was here
            store.TABLES.pop("later_table", None)
            store.TABLES.update(now)
            with self.assertRaisesRegex(store.Trouble, f"does not know {name} and"), store.writing(target):
                store.copy(self.db, target)
            self.assertEqual(target.all_rows("tickets"), [])
        with store.writing(self.db):
            self.assertTrue(self.db.add_step(assignment="ada/a", step="code started", happened_at="t"), "to record is no copy: the version before goes on")


class Sqlite(Contract, _testkit.IsolatedTest):
    def place(self):
        self.number = getattr(self, "number", 0) + 1
        return {"kind": "sqlite", "file": str(self.tmp / f"{self.number}.sqlite3")}

    def test_a_damaged_one_is_not_called_sound(self):
        path = Path(self.where["file"])
        for n in range(200):
            self.add(f"ada/{n}")
        self.db.close()
        whole = path.read_bytes()
        path.write_bytes(whole[:8192] + os.urandom(4096) + whole[12288:])
        db = store.connect(path)
        self.addCleanup(db.close)
        self.assertTrue(db.damage())

    def test_a_broken_file_is_told_from_one_that_is_busy(self):
        """One whose list of tables is broken fails when it is opened, and to try that again helps nobody."""
        with store.writing(self.db), mock.patch.object(store, "BUSY_SECS", 0.1), self.assertRaises(store.failures()) as busy:
            with store.writing(self.other()):
                pass
        self.assertFalse(store.is_damaged(busy.exception), busy.exception)
        where = self.place()        # one that nobody has open: beside it lies no -wal in which the page is still whole
        store.make(where).close()
        path = Path(where["file"])
        whole = path.read_bytes()
        for broken in (whole[:100] + b"\xff" * (len(whole) - 100), b"\xff" * len(whole)):
            path.write_bytes(broken)
            with self.assertRaises(store.failures()) as caught:
                self.kept(store.open_store(where))
            self.assertTrue(store.is_damaged(caught.exception), caught.exception)

    def test_a_reader_and_a_writer_never_wait_for_each_other_after_a_restore_either(self):
        """That is what the WAL is for. The control is a backup: it is one file for good."""
        self.filled()
        backup = self.tmp / "monday.sqlite3"
        self.db.backup(backup)
        put, _ = store.put(self.where, self.kept(store.connect(backup, "ro")), "until-now")
        mode = lambda db: db.database.execute("PRAGMA journal_mode").fetchone()[0]  # noqa: E731
        self.assertEqual((mode(self.kept(put)), mode(self.kept(store.connect(backup)))), ("wal", "delete"))

    def test_one_with_something_that_runs_by_itself_is_not_of_this_skill(self):
        self.assertTrue(self.db.is_of_this_skill())
        self.db.database.execute("CREATE TRIGGER t AFTER INSERT ON steps BEGIN DELETE FROM steps; END")
        self.assertFalse(self.db.is_of_this_skill())


class WhichOne(_testkit.IsolatedTest):
    """The choice beside the data. What move() does with it is in store_mysql.test.py, because it needs both."""

    def setUp(self):
        super().setUp()
        self.file = self.tmp / "1ab-2.sqlite3"
        self.choice = self.tmp / "1ab-2.database.json"

    def test_without_a_choice_it_is_the_file(self):
        self.assertEqual(store.chosen(self.file), {"kind": "sqlite", "file": str(self.file)})

    def test_the_choice_names_a_socket_and_a_user(self):
        self.choice.write_text('{"kind": "mysql", "socket": "/run/x.sock", "user": "someone"}')
        self.assertEqual(store.chosen(self.file), {"kind": "mysql", "socket": "/run/x.sock", "user": "someone",
                                                   "database": "process_statistics_1ab_2", "file": str(self.file)})

    def test_every_other_choice_is_trouble_and_never_the_file(self):
        good = {"kind": "mysql", "socket": "/run/x.sock", "user": "someone"}
        for bad in ({**good, "host": "example"}, {**good, "password": "x"}, {**good, "kind": "sqlite"}, {**good, "socket": "x.sock"}, {**good, "socket": 3},
                    {**good, "user": ""}, {**good, "user": "a b"}, {**good, "user": None}, {k: good[k] for k in ("kind", "socket")}, [], None, "mysql"):
            self.choice.write_text(json.dumps(bad))
            with self.assertRaises(store.Trouble, msg=str(bad)) as caught:
                store.chosen(self.file)
            self.assertTrue(store.is_away(caught.exception), "a step is kept until somebody puts it right")
        self.choice.write_text("{")
        self.assertRaises(store.Trouble, store.chosen, self.file)
        self.choice.unlink()
        self.choice.symlink_to(self.tmp / "gone")
        self.assertRaises(store.Trouble, store.chosen, self.file)


class TheProgram(unittest.TestCase):
    def test_the_program_knows_no_database(self):
        """What stands behind store.py is its own affair, so no SQL and no driver is found outside of it."""
        text = (HERE / "process_statistics.py").read_text(encoding="utf-8")
        found = [w for w in ("import sqlite3", "sqlite3.", "store_sqlite", "store_mysql", "pymysql", ".execute", "SELECT ", "INSERT ", "UPDATE ", "DELETE FROM", "PRAGMA") if w in text]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()

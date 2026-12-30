#!/usr/bin/env python3
"""Regression guard for dashboard_numbers.py.

THE NUMBERS IN HERE WERE ADDED UP BY HAND from the rows of statistics_example.py, each with its sum beside it. Nothing here is the
program's own answer copied down: a rule that is wrong in the program would be wrong in the test, too.

EVERY RULE HAS A PLANTED MISTAKE (PLANTED): the same tests run on a copy of the program with one line changed, and have to fail. A
mistake that no longer fits its line stops the test, because it would prove nothing any more.

WHAT ADDS UP is asked of every number, every part, many spans and many filters at once (Together): the bars make the total, and so do
the rows behind it.

Run: python3 .claude/skills/process-statistics/dashboard_numbers.test.py [-k <name>]
"""
import contextlib
import functools
import itertools
import os
import random
import sqlite3
import sys
import tempfile
import types
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(os.path.realpath(__file__)).parent
sys.path.insert(0, str(HERE))
import dashboard_numbers  # noqa: E402
import statistics_example as example  # noqa: E402
import store  # noqa: E402

H, D = 3600, 86400
MARCH_16 = date(2027, 3, 16)
MONTH, WEEK = (date(2027, 2, 15), MARCH_16), (date(2027, 3, 10), MARCH_16)
ALL = (date(2026, 11, 1), MARCH_16)

# {number: (total, {part: its total})} of the 30 days up to March 16, 2027, Toronto days. What was recorded from the middle of March 8
# on counts from March 9.
OF_THE_MONTH = {
    "tasks": (2, {"1.1": 1, "1.2": 1, "1.0": 0}),               # 7F20 on February 20, 7F3 on March 9. 7F9 was before
    "fixed": (2, {}),                                           # 7B12 and 7B31
    "reported": (3, {"tester": 1, "user": 1, "": 1}),           # 7B12, 8B2, and 7B31 without a finder
    "found_after": (2, {"tester": 1, "user": 1}),
    "lines": (315, {"implementation": 80 + 10 + 30, "unit tests": 40 + 25, "e2e tests": 60, "penetration testing": 70}),
    "lines_documents": (12, {}),
    "lines_deleted": (20 + 5 + 30 + 4, {}),                     # of code; not the 2 of documents, nor what doesn't count
    "time": (11 * H - 300, {
        "planning": 3 * H + 300,                                # b1 on March 16, 14:00 to 17:05
        "implementation": (30 + 10 + 20 + 10 + 55 + 20) * 60,   # a1 after midnight, a7, a5 before the tests and after them, a6
        "writing tests": 50 * 60,                               # a5 from tests started to tests ready
        "attack": 135 * 60,                                     # a4 in both folders
        "review": 0, "repairs": 0,
        "not recorded": (30 + 20 + 10 + 30 + 50) * 60}),        # b3, b4, c2, c1, b2: folders without a step
    "waiting": (H + 1200 + 60 + H + H, {"e2e": 2 * H, "other": 1200, "unit": 60, "phones": H, "attacks": 0}),       # runs 11, 25, 16, 19, 24
    "running": (21100, {"e2e": 140 * 60, "unit": 80 + 300 + H + 120, "phones": 2 * H, "attacks": 1200, "other": 200}),
    "waiting_others": (1200, {"": 1200}),                       # run 25, of which nobody said the kind
    "running_others": (200, {"planted mistakes": 200}),         # run 15
    "repeats": (2, {}),                                         # 12 after 11, and 20 after 18, because 19 never got to start
    "blocked": (95 * H + 660, {"Dana": 60, "Eli": 95 * H + 600}),   # one minute; from March 12, 20:00 to 17:10 on March 16, and 2 h on March 9
    "blocked_working": (15 * H + 1200, {"Eli": 15 * H + 1200}),     # 2 h, 8 h, 4 h 10 min; and 1 h 10 min on March 9
    "agents_wait": (2400 + 2 * H, {"": 2400 + 2 * H}),          # the second one is still in an agent's own list
    "mistakes": (4, {"expert": 0, "attack": 2, "tests": 2}),    # the expert's 3 were on March 8. Tests: 11 and 18 were red, and green then
    "switches": (1, {"ada": 1}),                                # ben's was after the copy had stopped
    "standstill": (3300, {"ada": 3300, "ben": 0, "cy": None}),  # ben's began after the last copy. Cy keeps no log
    "new_by_step": (16301, {"plan": 900 + 800 + 600, "code": 7001 + 3000 + 4000, "review": 0, "tests": 0}),
    "read_by_step": (97000, {"plan": 7000, "code": 90000, "review": 0, "tests": 0}),
    "tokens_by_agent": (113301, {"ada": 104001, "ben": 9300}),
    "tokens_by_model": (113301, {"example-model-5": 113301}),
}
# {number: (total, the total of the 7 days before)} of March 10 to 16. None: not all of the days before were recorded.
OF_THE_WEEK = {
    "tasks": (0, 1), "fixed": (2, 0), "reported": (1, 1), "lines": (35, 250), "lines_deleted": (30, 25), "lines_documents": (12, 0),
    "waiting": (3660, 2 * H + 1200), "running": (300 + 1800 + H + 2 * H, 80 * 60 + 80 + 1200 + 200), "repeats": (1, 1), "time": (8 * H, None),
    "blocked": (93 * H + 660, None), "switches": (0, None), "standstill": (0, 3300), "tokens_by_step": (113301, None)}


STILL = tuple(dashboard_numbers.MINUTES[i] for i in sorted(dashboard_numbers.LIES_STILL))


def read(program, where, settings=None):
    db = store.open_to_read(where)
    try:
        return program.Numbers(db, settings or example.SETTINGS)
    finally:
        db.close()


class Case(unittest.TestCase):
    program = dashboard_numbers         # the one that is tried; PLANTED gives another

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory(prefix="dashboard-numbers-")
        cls.addClassCleanup(cls.folder.cleanup)
        cls.where = example.make(cls.folder.name)
        cls.of = read(cls.program, cls.where)

    def numbers(self, span=MONTH, of=None, **chosen):
        return (of or self.of).answer(*span, self.program.Chosen(**chosen))["numbers"]

    def ticket(self, code, of=None):
        db = store.open_to_read(of.where if of else self.where)
        try:
            return (of or self.of).ticket(db, code)
        finally:
            db.close()

    def flight(self, span=MONTH, of=None, **chosen):
        """The answer, and {ticket or errand: its status at each moment, None where it isn't in flight}."""
        found = self.numbers(span, of, **chosen)["in_flight"]
        strips = {}
        for t in found["tasks"]:
            strip = [None] * t["begins"] + [what for what, moments in zip(t["pieces"][::2], t["pieces"][1::2]) for _ in range(moments)]
            strips[t["code"] or t["errand"]] = strip + [None] * (found["moments"] - len(strip))
            self.assertEqual((len(strips[t["code"] or t["errand"]]), t["code"] is None), (found["moments"], t["errand"] is not None))
        self.assertEqual(len(strips), len(found["tasks"]), "each has a name of its own")
        return found, strips

    def with_rows(self, settings=None, sql=(), **tables):
        """The numbers of the example after these statements of SQL and with more rows in it."""
        where = example.make(tempfile.mkdtemp(dir=self.folder.name))
        with contextlib.closing(sqlite3.connect(where["file"])) as c:
            for statement in sql:
                c.execute(statement)
            c.commit()
        db = store.open_store(where)
        try:
            with store.writing(db):
                for table, rows in tables.items():
                    db.insert_rows(table, rows)
        finally:
            db.close()
        found = read(self.program, where, settings)
        found.where = where
        return found


class ByHand(Case):
    def test_the_month(self):
        found = self.numbers()
        for name, (total, parts) in OF_THE_MONTH.items():
            with self.subTest(name):
                self.assertEqual((found[name]["total"], {p["name"]: p["total"] for p in found[name]["parts"]}), (total, parts))
                # only the hours of tests reach back so far that all of the 30 days before were recorded, and there were none
                self.assertEqual(found[name]["before"], 0 if name in ("waiting", "running", "waiting_others", "running_others") else None)

    def test_the_week_and_the_one_before(self):
        found = self.numbers(WEEK)
        self.assertEqual({n: (found[n]["total"], found[n]["before"]) for n in OF_THE_WEEK}, OF_THE_WEEK)

    def test_what_all_hours_went_into(self):
        x = self.numbers()["hours"]
        self.assertEqual({k["name"]: k["total"] for k in x["kinds"]}, {
            "building": 11 * H - 300 - 135 * 60, "reviewing": 135 * 60,       # all work, and of it the attack. Nobody reviewed
            "e2e": 140 * 60, "unit": 80 + 300 + H + 120, "other": 2 * H + 1200 + 200,       # the phones and the attack tests are in it, as in a ticket's history
            "waiting for a place": 3 * H + 1260, "waiting for a person": 95 * H + 660, "waiting for another agent": 2400 + 2 * H})
        self.assertEqual((x["waiting"]["total"], x["together"]["total"]), (3 * H + 1260 + 95 * H + 660 + 2400 + 2 * H, 11 * H - 300 + 21100 + 101 * H + 720))
        self.assertEqual((x["waiting"]["before"], x["together"]["before"]), (None, None), "nobody recorded the questions of all the days before")
        self.assertEqual(sum(v or 0 for v in x["together"]["bars"]), x["together"]["total"])
        # On the two days before the first whole day of the questions, the waiting is what tests waited, and it can be compared
        early = self.numbers((date(2027, 3, 4), date(2027, 3, 5)))
        self.assertEqual((early["blocked"]["total"], early["hours"]["waiting"]["total"], early["hours"]["waiting"]["before"]), (None, H, 0))
        self.assertIsNone(early["hours"]["kinds"][0]["total"], "no hours of agents, which is not none")
        self.assertIsNone(self.numbers((date(2026, 10, 1), date(2026, 10, 2)), self.with_rows(sql=["UPDATE tickets SET asked_at = '2026-09-01' WHERE code = '7F9'"]))["hours"]["together"]["total"])
        # An install in which nobody ever asks anybody still gets its comparison
        self.assertEqual(self.numbers(of=self.with_rows(sql=["DELETE FROM questions"]))["hours"]["waiting"]["before"], 0)

    def test_behind_one_of_the_other_checks(self):
        of = self.with_rows(test_runs=[example.run(31, "ada/dark-mode", "planted mistakes", "2027-03-09 08:40:00", "2027-03-09 08:40:00", "2027-03-09 08:41:00", "ada", 1, "c" * 16)])
        for name, part, value, runs in (("waiting_others", "", 1200, 1), ("running_others", "planted mistakes", 260, 2)):
            rows = of.behind(name, part, *MONTH, self.program.Chosen())
            self.assertEqual([(r["value"], r["count"], r["codes"], r["agent"]) for r in rows["with_ticket"] + rows["without_ticket"]], [(value, runs, ("7F3",), "ada")], name)

    def test_shares_middles_and_averages(self):
        x = self.numbers()
        self.assertEqual((x["green"]["good"], x["green"]["of"]), (2, 4))        # 13 and 14; 11 and 18 were red. The planted mistake doesn't count
        self.assertEqual({k: (v["good"], v["of"], v["rounds"]) for k, v in x["accepted"].items() if k != "first"}, {"all": (2, 2, 2), "plan": (0, 0, 0), "code": (2, 2, 2)})
        self.assertEqual([(t["code"], t["seconds"], t["whole_days"]) for t in x["merged"]["tickets"]],
                         [("7B31", 4 * D + 5 * H + 1800, False), ("7B12", 8 * D, True), ("7F3", 8 * D + H, False), ("7F20", 10 * D, True)])
        self.assertEqual([(t["code"], t["seconds"]) for t in x["live"]["tickets"]],
                         [("7B12", 8 * D + 3 * H), ("7F3", 10 * D + 3 * H), ("7F20", 14 * D), ("7B6", 19 * D), ("7B5", 22 * D)])
        self.assertEqual(x["live"]["left_out"], [{"why": "without a day", "count": 1}])         # 7F9
        # In minutes. March 9: a1 30, a4 135 with a7 beside it for 10. March 10: a5 135 with b2 beside it for 50, then 30, 20, 10, 30. March 12: 20. March 16: 185
        self.assertEqual(x["together"]["now"], {"sum": 175 + 275 + 20 + 185, "of": 165 + 225 + 20 + 185, "most": 2})
        self.assertEqual([(r["name"], r["what"], r["day"], r["codes"]) for r in x["releases"]["list"]],
                         [("1.2", "both", "2027-03-11", ["7F3"]), ("1.2.40", "server", "2027-03-10", ["7B12"]), ("1.1", "both", "2027-02-24", ["7F20", "7B5", "7B6"])])
        self.assertEqual({v["name"]: v["days"] for v in x["versions"]}, {"1.1": 6, "1.2": 4, "1.3": 7})
        self.assertEqual([(o["code"], o["seconds"]) for o in x["open"]["list"]], [("8B2", D + 2 * H + 600)])
        self.assertEqual(self.numbers(WEEK)["open"]["before"], 2)               # 7B12 and 7B31 on the evening of March 9
        self.assertEqual([(q["seconds"], q["person"], *q["codes"]) for q in x["oldest"]], [(93 * H + 600, "Eli", "8F1")])

    def test_the_two_days_on_which_the_clocks_change(self):
        self.assertEqual(self.numbers((date(2027, 3, 14),) * 2)["running"]["total"], H)     # half past one to half past three is one hour
        # From 11 in the evening of March 13 to 3 in the night of the 15th: 1 h, then a day of 23 h, then 3 h
        of = self.with_rows(working_times=[example.work("ben/tools", "b8", "software-engineer", "2027-03-14 04:00:00", "2027-03-15 07:00:00")])
        self.assertEqual([self.numbers((date(2027, 3, d),) * 2, of)["time"]["total"] for d in (13, 14, 15)], [H, 23 * H, 3 * H])

    def test_what_nobody_recorded_is_never_nothing(self):
        x = self.numbers((date(2026, 12, 1), date(2026, 12, 31)))
        self.assertEqual({n: x[n]["total"] for n in ("time", "tokens_by_step", "blocked", "lines", "mistakes", "switches", "standstill", "tasks")},
                         dict.fromkeys(("time", "tokens_by_step", "blocked", "lines", "mistakes", "switches", "standstill", "tasks")))
        self.assertEqual(x["waiting"]["total"], 0)      # these days were recorded, and nothing waited
        self.assertIsNone(self.of.answer(date(2026, 1, 1), date(2026, 1, 31), self.program.Chosen()))

    def test_filters(self):
        self.assertEqual(self.numbers(agents=["ben"])["time"]["total"], (185 + 30 + 20 + 50) * 60)          # b1, b3, b4, b2
        self.assertEqual(self.numbers(tickets=["7F20"])["time"]["total"], 30 * 60)          # b3, whose ticket was said later
        self.assertEqual(self.numbers(tickets=["7F3"])["lines"]["total"], 180)              # and not the 70 of 7F31
        self.assertEqual(self.numbers(tickets=["7B12", "7B31"])["lines"]["total"], 35)      # work on both counts once
        self.assertEqual(self.numbers(versions=["1.3"])["tokens_by_step"]["total"], 113301)     # 8F1, and 7B31 with 7B12
        self.assertEqual(self.numbers(versions=["1.1"])["tokens_by_step"]["total"], 0)
        self.assertEqual(self.numbers(agents=["ada"], tickets=["8F1"])["time"]["total"], 0)     # both have to be true

    def test_a_run_counts_as_repeated_only_after_a_red_one_that_was_over(self):
        def run(n, joined, ended, code):
            return example.run(n, "ben/x", "end-to-end", f"2027-03-13 {joined}:00", f"2027-03-13 {joined}:00", f"2027-03-13 {ended}:00", "ben", code, "0" * 16)
        day, before = (date(2027, 3, 13),) * 2, self.numbers((date(2027, 3, 13),) * 2)
        self.assertEqual((before["repeats"]["total"], before["green"]["of"]), (0, 0))
        for name, runs, repeats, green, saved in (
                ("one after the other", [("10:00", "10:10", 1), ("10:20", "10:30", 1), ("10:40", "10:50", 0)], 2, (0, 1), 1),
                ("beside it", [("10:00", "10:30", 1), ("10:20", "10:25", 0)], 0, (1, 2), 0),
                ("after a green one", [("10:00", "10:10", 0), ("10:20", "10:30", 1)], 0, (1, 2), 0),
                ("nothing ran in between", [("10:00", "10:10", 1), ("10:20", "10:30", 75), ("10:40", "10:50", 0)], 1, (0, 1), 1)):
            with self.subTest(name):
                x = self.numbers(day, self.with_rows(test_runs=[run(30 + i, *r) for i, r in enumerate(runs)]))
                self.assertEqual((x["repeats"]["total"], (x["green"]["good"], x["green"]["of"]), x["mistakes"]["parts"][2]["total"]), (repeats, green, saved))

    def test_a_step_that_begins_while_somebody_works(self):
        """The hours before it stay with the step before, however long somebody worked without a break."""
        rows = [example.step(40, "ben/y", "plan started", "2027-03-13 14:00:00", "ben"), example.step(41, "ben/y", "plan accepted", "2027-03-13 15:00:00", "ben"),
                example.step(42, "ben/y", "code declined", "2027-03-13 17:00:00", "ben"), example.step(43, "ben/y", "code accepted", "2027-03-13 18:00:00", "ben")]
        of = self.with_rows(steps=rows, working_times=[example.work("ben/y", "b9", "software-engineer", "2027-03-13 13:00:00", "2027-03-13 17:30:00")])
        self.assertEqual({p["name"]: p["total"] for p in self.numbers((date(2027, 3, 13),) * 2, of)["time"]["parts"] if p["total"]},
                         {"planning": 2 * H, "implementation": 2 * H, "repairs": 1800})


class AtTheSameTime(Case):
    """Agents that work in the same minute, and not in the same hour. The sum of these minutes is the agentic time."""

    def those(self, day, *stretches):
        """What the page says of a day on which these worked, given as minutes since its midnight."""
        night = datetime.fromisoformat(self.of.midnights[(day - self.of.days[0]).days])
        at = lambda m: (night + timedelta(minutes=m)).strftime("%Y-%m-%d %H:%M:%S")      # noqa: E731
        of = self.with_rows(sql=["DELETE FROM working_times"], working_times=[example.work("ben/tools", f"x{n}", "software-engineer", at(a), at(b)) for n, (a, b) in enumerate([(-3000, -2990), *stretches])])
        return self.numbers((day, day), of), of.behind("together", None, day, day, self.program.Chosen())

    def test_one_after_the_other_in_the_same_hour(self):
        x, behind = self.those(date(2027, 3, 11), (600, 610), (610, 625), (640, 655))
        self.assertEqual(x["together"]["now"], {"sum": 40, "of": 40, "most": 1})
        self.assertEqual((behind["minutes"], behind["most"], behind["spread"], behind["busiest"]), (40, 1, [(1, 40)], ["2027-03-11 15:00:00"]))

    def test_beside_each_other(self):
        x, behind = self.those(date(2027, 3, 11), (600, 660), (630, 690), (640, 650), (700, 700.4))
        self.assertEqual(x["together"]["now"], {"sum": 130, "of": 90, "most": 3})
        self.assertEqual((behind["spread"], behind["busiest"], behind["more"]), ([(3, 10), (2, 20), (1, 60)], ["2027-03-11 15:00:00"], 0))

    def test_the_sum_is_the_agentic_time(self):
        for span in (MONTH, WEEK, (MARCH_16, MARCH_16)):
            for chosen in ({}, {"agents": ["ben"]}, {"tickets": ["7F3"]}):
                x = self.numbers(span, **chosen)
                self.assertEqual(x["together"]["now"]["sum"] * 60, x["time"]["total"], f"{span} {chosen}")

    def test_over_midnight_and_a_step_and_the_night_the_clocks_change(self):
        """March 14 has 23 hours in Toronto. a5's stretch of March 10 is cut where the tests began, at a second that is no full minute."""
        x, _ = self.those(date(2027, 3, 14), (-30, 23 * 60 + 30))
        self.assertEqual((x["together"]["now"], x["time"]["total"]), ({"sum": 23 * 60, "of": 23 * 60, "most": 1}, 23 * H))
        for second in ("00", "20", "30", "50"):
            of = self.with_rows(steps=[example.step(60, "ada/two-bugs", "code started", f"2027-03-10 14:50:{second}", "ada")])
            self.assertEqual(self.numbers(of=of)["together"]["now"]["most"], 2, "a5 and b2, and a5 not twice")


class OneTicket(Case):
    def test_whose_minutes(self):
        t = self.ticket("7F3")
        h = t["history"]
        # March 8, from midnight in Toronto (05:00 UTC): 9 h before the first step; a1 50 min; an expert 25 min; a person 3 h; a1 again for the
        # last hour, with a unit test of 80 s and 20 min of an end-to-end test in it
        self.assertEqual(h["days"][0]["sums"], [20, 1, 0, 50 + 339, 25, 0, 180, 0, 0, 540, 0, 0, 0, 0, 0, 15 + 120 + 150, 0, 0], "the rest waits for an agent")
        self.assertEqual(sum(h["days"][1]["sums"]), 24 * 60)
        self.assertEqual(h["days"][1]["sums"][11], 13 * 60)         # merged at 16:00 UTC, 11 in the morning
        self.assertEqual((h["people"], h["days"][0]["people"], h["finished"], h["since_before"]), (["Dana", "Eli"], [180, 0], True, False))
        self.assertEqual((t["rounds"], t["found"]), ({"plan": 2, "code": 1}, {"expert": 3, "attack": 2, "tests": 1, "without_a_number": 0}))
        self.assertEqual((t["size"]["lost_logs"], h["results_recorded"], h["results_since"]), (1, True, None), "the log of the attack was gone")
        self.assertEqual((t["words"], t["asked_by"]), ("could it be dark at night please", "Dana"))
        self.assertEqual(t["size"] | {"new": 0, "read": 0}, {"lines": 180, "documents": 0, "deleted": 25, "new": 0, "read": 0, "branch_lines": None, "lost_logs": 1})
        self.assertEqual(t["size"]["read"], 300_000 + 100_000 + 4_000_000 + 10_000)         # of all days, March 8 too

    def test_each_minute_counts_once(self):
        for code in self.of.tickets:
            h = self.ticket(code)["history"]
            for day in (h or {"days": []})["days"]:
                with self.subTest(f"{code} {day['day']}"):
                    self.assertEqual(sum(day["sums"]), day["to"] - day["from"])
                    self.assertIn(day["to"] - day["from"], (23 * 60, 24 * 60, 25 * 60))
            if h:
                self.assertEqual([p[3] for p in h["pieces"][:-1]], [p[2] for p in h["pieces"][1:]], "no gap and nothing twice")

    def test_before_it_was_recorded(self):
        for code in ("7F9", "7B5"):             # finished before anything was recorded
            t = self.ticket(code)
            self.assertEqual((t["history"], t["found"], t["hours_of_agents"], t["started_at"], t["size"]["new"]), (None,) * 5)
        self.assertIsNone(self.ticket("8B2")["history"])        # nobody has begun
        self.assertIsNone(self.ticket("9F9"))                   # work names it, and the tracker doesn't
        # what began before is not idle until then: nobody knows
        t = self.with_rows(assignment_tickets=[{"assignment": "ben/early", "ticket_code": "8B2"}],
                           steps=[example.step(44, "ben/early", "code started", "2027-03-05 15:00:00", "ben")])       # no hours of agents before March 8
        h = self.ticket("8B2", t)["history"]
        self.assertTrue(h["since_before"])
        self.assertEqual([sum(d["sums"][i] for i in self.program.LIES_STILL) for d in h["days"][:3]], [0, 0, 0])      # idle on March 5, 6 and 7
        self.assertEqual(h["days"][1]["sums"][8], 24 * 60)

    def test_its_lines_are_those_that_name_it_and_those_of_its_work(self):
        """The commits of the example that count: 7F3: 1. 7B12 and 7B31: 2, which names no ticket and was made in their work, and 3, which names both. 7F20: 6.
        5 names 7F31, which only begins like 7F3 and is no ticket of the tracker."""
        of = self.with_rows(landed_lines=[*example.lines("7", "2027-03-11 15:00:00", "ada", "ada/two-bugs", "7B12", documents_and_plans=(9, 1), implementation=(3, 2)),
                                          *example.lines("8", "2027-03-11 16:00:00", "ada", "ada/two-bugs", "7B12", documents_and_plans=(5, 0))])
        lines = {code: [self.ticket(code, of)["size"][k] for k in ("lines", "documents", "deleted")] for code in ("7F3", "7B12", "7B31", "7F20", "7F9")}
        self.assertEqual(lines, {"7F3": [180, 0, 25], "7B12": [38, 9 + 5, 32], "7B31": [35, 0, 30], "7F20": [30, 0, 4], "7F9": [None] * 3}, "and nothing was landed for 7F9")

    def test_a_folder_with_hours_alone_worked_on_it_too(self):
        """Cy's helper worked on 8F1 and on 8B2 in one folder, and no step was recorded there. Nothing at all is recorded in ada/empty."""
        of = self.with_rows(assignment_tickets=[{"assignment": w, "ticket_code": c} for w, c in (("cy/helps", "8F1"), ("cy/helps", "8B2"), ("ada/empty", "8F1"), ("ada/empty", "7F9"))],
                            working_times=[example.work("cy/helps", "c5", None, "2027-03-16 12:00:00", "2027-03-16 12:30:00")])
        self.assertEqual([[self.ticket(code, of)[k] for k in ("leads", "together_with")] for code in ("8F1", "8B2")], [[["Ben", "Cy"], ["8B2"]], [["Cy"], ["8F1"]]])

    def test_every_mistake_that_a_test_found_counts_for_each_ticket_of_its_work(self):
        def run(n, hour, code, mark):
            return example.run(n, "ada/two-bugs", "unit tests", f"2027-03-11 {hour}:00", f"2027-03-11 {hour}:00", f"2027-03-11 {hour}:30", "ada", code, mark * 16)
        before = {code: self.ticket(code)["found"]["tests"] for code in ("7B12", "7B31", "7F3")}
        of = self.with_rows(test_runs=[run(60, "03:01", 1, "8"), run(61, "03:02", 0, "8"), run(62, "03:03", 1, "9"), run(63, "03:04", 1, "9"), run(64, "03:05", 0, "9")])
        found = {code: self.ticket(code, of)["found"]["tests"] - before[code] for code in before}
        self.assertEqual(found, {"7B12": 2, "7B31": 2, "7F3": 0}, "each red run that was followed by a green one")

    def test_one_ticket_never_goes_over_what_belongs_to_the_others(self):
        """Every reading asks for every ticket of the past. If one of them went over everything that is recorded, ten times as much would
        take a hundred times as long. So each question to the database finds its rows by an index, and what was read once is only looked up."""
        class OnlyLookedUp(dict):
            def refused(self, *_):
                raise AssertionError("one ticket went over what belongs to all of them")
            __iter__ = keys = values = items = refused

        class Watched(self.program.Numbers):
            asked, calls = [], []

            def only_looked_up(self, ask, *args):
                """Everything that is as long as what is recorded can't be gone over while this one is worked out."""
                own = {k: v for k, v in vars(self).items() if isinstance(v, dict) and k not in ("settings", "first", "first_time", "copied")}
                vars(self).update({k: OnlyLookedUp(v) for k, v in own.items()})
                self.calls.append(ask.__name__)
                try:
                    return ask(*args)
                finally:
                    vars(self).update(own)

            def _turns(self, work):
                return self.only_looked_up(super()._turns, work)

            def _ticket(self, db, code):
                db.database.db.set_trace_callback(self.asked.append)
                try:
                    return self.only_looked_up(super()._ticket, db, code)
                finally:
                    db.database.db.set_trace_callback(None)
        of = read(types.SimpleNamespace(Numbers=Watched), self.where)
        of.where = self.where
        self.assertEqual((of.not_worked_out, of.not_drawn, {*Watched.calls}), ([], [], {"_turns", "_ticket"}))
        self.assertEqual(of.answer(*MONTH, self.program.Chosen()), self.of.answer(*MONTH, self.program.Chosen()))
        for code in self.of.tickets:        # and those that no reading asks for, because nobody has begun
            self.assertEqual(self.ticket(code, of), self.ticket(code))
        self.assertGreater(len(Watched.asked), 5 * len(self.of.tickets))
        with contextlib.closing(sqlite3.connect(self.where["file"])) as plans:
            for question in Watched.asked:
                for *_, how in plans.execute(f"EXPLAIN QUERY PLAN {question}"):
                    self.assertNotIn("SCAN", how, question)

    def test_a_code_that_is_words(self):
        """The tracker lets people write anything there, also small letters."""
        t = self.with_rows(tickets=[example.ticket(99, "Copy of 7F3: Dark mode", "Dark mode", "Idea", "1.2", "Ada", "2027-03-01 15:00:00")])
        self.assertEqual((self.ticket("Copy of 7F3: Dark mode", t) or {}).get("name"), "Dark mode")

    def test_one_that_goes_on(self):
        t = self.ticket("8F1")
        self.assertEqual((t["finished"], t["merged_at"], t["size"]["lines"], t["hours_of_agents"]), (False, None, None, 185 * 60))
        self.assertEqual(t["history"]["days"][-1]["sums"][3], 185)
        self.assertEqual(t["link"], "https://chat.example.com/archives/c1/p1800000006000100")


class TheEnd(Case):
    """Where a history ends when the tracker knows only the day of the merge. 7F3's last commit with implementation is of March 9, 05:30 UTC,
    and its code was accepted at 11:00 UTC. Midnight in Toronto is at 05:00 UTC."""

    def of_7f3(self, merged, *more):
        h = self.ticket("7F3", self.with_rows(sql=[f"UPDATE tickets SET merged_at = '{merged}' WHERE code = '7F3'"], landed_lines=list(more)))["history"]
        return {d["day"]: {k: n for k, n in zip(self.program.MINUTES, d["sums"]) if k in ("finished", *STILL) and n} for d in h["days"]}

    def test_a_document_or_a_test_that_came_later(self):
        without = self.of_7f3("2027-03-09")
        self.assertEqual((max(without), without["2027-03-09"]["finished"]), ("2027-03-09", 18 * 60))
        for kind in ({"documents_and_plans": (3, 0)}, {"unit_tests": (30, 0)}):
            self.assertEqual(self.of_7f3("2027-03-09", *example.lines("9", "2027-03-14 15:00:00", "cy", None, "7F3", **kind)), without)

    def test_a_repair_after_the_merge(self):
        """The time of the merge is its first one, so what was built after it isn't cut off."""
        merged = "2027-03-09 16:00:00"
        self.assertEqual(max(self.of_7f3(merged)), "2027-03-09")
        self.assertEqual(max(self.of_7f3(merged, *example.lines("9", "2027-03-10 15:00:00", "ada", None, "7F3", implementation=(5, 0)))), "2027-03-10")

    def test_the_wait_for_the_merge(self):
        h = self.of_7f3("2027-03-12")
        self.assertEqual((h.get("2027-03-10"), h.get("2027-03-11")), ({"waiting for its update": 24 * 60},) * 2, "accepted, and not in yet")
        self.assertFalse({*h.get("2027-03-12", {})} & {*STILL})


class Machines(Case):
    def looks(self, points=9000, of=None):
        db = store.open_to_read(of.where if of else self.where)
        try:
            return (of or self.of).machines(db, MARCH_16, MARCH_16, points)
        finally:
            db.close()

    def test_what_a_look_says(self):
        server, mac = self.looks()["machines"]
        at = [i for i, v in enumerate(server["looks"][1]) if v is not None]
        self.assertEqual([server["looks"][1][i] for i in at], [round(n / 64, 4) for n in (20, 24, 6)])
        # 600 of 2,400 seconds between the first two looks. Then it was started anew, and its counters began again
        self.assertEqual([server["looks"][0][i] for i in at], [None, 600 / 2400, None])
        self.assertEqual([i for i, v in enumerate(mac["looks"][1]) if v is not None], at[1:2], "the look that failed is a gap and no 0")
        self.assertEqual((server["fullest"]["value"], mac["fullest"]["value"]), (301 / 1024, 200 / 1024))
        away = self.with_rows(machine_measurements=[example.look("The build Mac", "2027-03-16 17:55:00", None, None, why="timed out")])
        self.assertEqual(self.looks(of=away)["machines"][1]["last"]["at"], "2027-03-16 17:50:00", "the last one that was answered")

    def test_fewer_points_keep_the_highest(self):
        server = self.looks(points=24)["machines"][0]
        self.assertLessEqual(len(server["looks"][1]), 24)
        self.assertEqual(max(v for v in server["looks"][1] if v is not None), 24 / 64)


SPANS = [MONTH, WEEK, ALL, (MARCH_16, MARCH_16), (date(2027, 3, 8), date(2027, 3, 9)), (date(2027, 3, 13), date(2027, 3, 15)), (date(2027, 1, 1), date(2027, 3, 12))]
FILTERS = [{}, {"agents": ["ada"]}, {"agents": ["ben", "cy"]}, {"versions": ["1.2"]}, {"tickets": ["7F3"]}, {"tickets": ["7B12", "8F1"]}, {"agents": ["ada"], "versions": ["1.3"]}]


def day(n, month=3):
    return (date(2027, month, n),) * 2


class WhatNobodyKnows(Case):
    """What was not recorded, and what somebody wrote down about a day that hasn't come: never a 0, never more than is known."""

    def test_a_minute_after_the_hours_have_stopped_coming(self):
        """The hours of agents were last copied on March 14, and everything else goes on. Nobody knows who worked on the 15th."""
        of = self.with_rows(sql=["UPDATE copies SET complete_until = '2027-03-14 12:00:00' WHERE copied_table = 'working_times'", "DELETE FROM working_times WHERE began_at > '2027-03-14 12:00:00'"],
                            assignment_tickets=[{"assignment": "ben/names", "ticket_code": "8B2"}], steps=[example.step(40, "ben/names", "code started", "2027-03-13 14:00:00", "ben")])
        minutes = self.program.MINUTES
        h = {d["day"]: dict(zip(minutes, d["sums"])) for d in self.ticket("8B2", of)["history"]["days"]}
        self.assertEqual((sum(h["2027-03-15"][k] for k in STILL), h["2027-03-15"]["not counted yet"]), (0, 24 * 60))
        self.assertEqual((h["2027-03-14"]["waiting for an agent"], h["2027-03-14"]["not counted yet"]), (7 * 60, 16 * 60))      # to 12:00 UTC, on a day of 23 hours
        self.assertEqual((h["2027-03-16"]["not counted yet"], h["2027-03-16"]["finished"]), (13 * 60 + 10, 10 * 60 + 50))        # to 17:10 UTC, and the rest is still to come
        done = self.ticket("7F3", of)["history"]
        self.assertEqual(done, self.ticket("7F3")["history"], "one that was over before that is the same")

    def test_steps_that_another_folder_only_borrowed(self):
        """ada/b has steps for 7F20. cy/ab works on 7F20 and 7F9 and has none. ben/a works on 7F9 alone and has none: nobody knows what for."""
        rows = dict(steps=[example.step(40, "ada/b", "plan started", "2027-03-13 09:00:00", "ada")],
                    assignment_tickets=[{"assignment": "ada/b", "ticket_code": "7F20"}, {"assignment": "cy/ab", "ticket_code": "7F20"}, {"assignment": "cy/ab", "ticket_code": "7F9"},
                                        {"assignment": "ben/a", "ticket_code": "7F9"}])
        times = [example.work("cy/ab", "x1", "software-engineer", "2027-03-13 10:00:00", "2027-03-13 11:00:00"), example.work("ben/a", "x2", "software-engineer", "2027-03-13 12:00:00", "2027-03-13 13:00:00")]
        for order in (times, times[::-1]):
            of = self.with_rows(working_times=order, **rows)
            for agent, planning, unknown in (("ben", 0, H), ("cy", H, 0)):
                parts = {p["name"]: p["total"] for p in self.numbers(day(13), of, agents=[agent])["time"]["parts"]}
                self.assertEqual((parts["planning"], parts["not recorded"]), (planning, unknown), (agent, order[0]["assignment"]))

    def test_the_steps_of_both_tickets_of_a_folder(self):
        """cy/both works on 7F20 and 7F9 and has no step of its own: from 9:00 on the plan of the one is written, and from 10:00 on the tests of the other."""
        of = self.with_rows(steps=[example.step(40, "ada/b", "plan started", "2027-03-13 09:00:00", "ada"), example.step(41, "ben/a", "tests started", "2027-03-13 10:00:00", "ben")],
                            assignment_tickets=[{"assignment": w, "ticket_code": c} for w, c in (("ada/b", "7F20"), ("ben/a", "7F9"), ("cy/both", "7F20"), ("cy/both", "7F9"))],
                            working_times=[example.work("cy/both", "x1", "software-engineer", "2027-03-13 09:00:00", "2027-03-13 10:30:00")])
        parts = {p["name"]: p["total"] for p in self.numbers(day(13), of, agents=["cy"])["time"]["parts"] if p["total"]}
        self.assertEqual(parts, {"planning": H, "writing tests": H // 2})

    def test_the_first_day_of_a_version_and_of_a_task(self):
        """Each version has one task, on which two folders worked. The earliest of its steps, its hours and its commits is on the 9th, and each version has another one of
        the three then. The three are on the days (from, and a day later in the other folder) that stand here."""
        when, rows = {"2.1": (9, 11, 13), "2.2": (11, 9, 13), "2.3": (11, 13, 9)}, {t: [] for t in ("tickets", "assignment_tickets", "steps", "working_times", "landed_lines")}
        for n, (version, days) in enumerate(when.items()):
            code = f"9V{n}"
            rows["tickets"].append(example.ticket(50 + n, code, "One of a version", "Merged", version, "Ada", "2027-03-01 15:00:00", merged_at="2027-03-15 15:00:00"))
            for later, work in enumerate((f"ada/v{n}", f"ben/v{n}")):
                step, hours, commit = (f"2027-03-{d + later:02} 15:00:00" for d in days)
                rows["assignment_tickets"].append({"assignment": work, "ticket_code": code})
                rows["steps"].append(example.step(50 + 2 * n + later, work, "code started", step, "ada"))
                rows["working_times"].append(example.work(work, f"v{n}", "software-engineer", hours, hours.replace("15:00:00", "15:30:00")))
                rows["landed_lines"] += example.lines("789abc"[2 * n + later], commit, "ada", work, None, implementation=(1, 0))
        # and all tokens of a task count from the day of its first step on: those of 9V1 are known, though hours of it are from the day before anybody counted tokens
        rows["working_times"].append(example.work("ada/v1", "v1", "software-engineer", "2027-03-08 15:00:00", "2027-03-08 15:30:00"))
        x = self.numbers(of=self.with_rows(step_tokens=[example.tokens(52, "v1", "engineer", "example-model-5", 1, 20, 300, 4000)], **rows))
        self.assertEqual({v["name"]: v["first"] for v in x["versions"] if v["name"] in when}, {"2.1": "2027-03-09", "2.2": "2027-03-08", "2.3": "2027-03-09"})
        self.assertEqual((x["for_a_task"]["first"], x["for_a_task"]["codes"]), ("2027-03-09", [["9V1", 4021, 300]]))

    def test_a_zone_whose_midnight_is_at_half_past(self):
        """In Kolkata a day begins at 18:30 UTC, so two runs of the same hour in UTC can belong to two days."""
        of = self.with_rows(example.SETTINGS | {"time_zone": "Asia/Kolkata"}, test_runs=[
            example.run(50, "ben/x", "unit tests", "2027-03-13 18:05:00", "2027-03-13 18:05:00", "2027-03-13 18:06:00", "ben", 0, "1" * 16),
            example.run(51, "ben/x", "unit tests", "2027-03-13 18:45:00", "2027-03-13 18:45:00", "2027-03-13 18:48:00", "ben", 0, "1" * 16)])
        self.assertEqual([self.numbers(day(n), of, agents=["ben"])["running"]["total"] for n in (13, 14)], [60, 180 + H])      # and run 21 on the 14th

    def test_an_open_question_whose_list_nobody_could_read_any_more(self):
        """Last seen at 15:00, so it waited for two hours and at most one more. It goes on in the list of the open ones, with that day."""
        of = self.with_rows(folder_tickets=[{"assignment": "blockers.md 7F3", "ticket_code": "7F3"}], questions=[
            example.question(9, "blockers.md 7F3", "2027-03-14 13:00:00", None, "ada", person_chat_id="chat:u1", last_seen_in_blockers_at="2027-03-14 15:00:00")])
        self.assertEqual({p["name"]: p["total"] for p in self.numbers(of=of)["blocked"]["parts"]}["Dana"], 60 + 3 * H)
        found = {q["asked"]: (q["seconds"], q["last_seen"]) for q in self.numbers(of=of)["oldest"]}
        self.assertEqual(found, {"2027-03-12 20:00:00": (93 * H + 600, None), "2027-03-14 13:00:00": (3 * H, "2027-03-14 15:00:00")})
        self.assertEqual({q["asked"]: q["last_seen"] for q in self.numbers(day(12), of)["oldest"]}, {"2027-03-12 20:00:00": None})
        of = self.with_rows(assignment_tickets=[{"assignment": "ben/names", "ticket_code": "8B2"}], folder_tickets=[{"assignment": "blockers.md 8B2", "ticket_code": "8B2"}],
                            steps=[example.step(40, "ben/names", "code started", "2027-03-13 14:00:00", "ben")], questions=[
            example.question(9, "blockers.md 8B2", "2027-03-14 13:00:00", None, "ben", person_chat_id="chat:u1", last_seen_in_blockers_at="2027-03-14 15:00:00")])
        self.assertEqual(self.ticket("8B2", of)["history"]["all"]["sums"][6], 3 * 60)
        seen = self.with_rows(questions=[example.question(9, "blockers.md 7F3", "2027-03-14 13:00:00", None, "ada", person_chat_id="chat:u1", last_seen_in_blockers_at="2027-03-16 17:00:00")])
        self.assertEqual([q["last_seen"] for q in self.numbers(of=seen)["oldest"]], [None, None], "seen by the last copy, so it is open")

    def test_the_repeats_against_the_plain_definition(self):
        """A run is a repeated one when the last run of the same work and command that had ended before it joined the queue was red. The
        program keeps only what it still needs of the runs before. Here every run looks at all of them, 12 times 700 runs, at random."""
        tried = 0
        for seed in range(12):
            rnd, rows, at = random.Random(seed), [], datetime(2027, 3, 9, 5)
            for n in range(700):
                at += timedelta(seconds=rnd.choice((0, 1, 30, 300, 900)))
                began = at + timedelta(seconds=rnd.choice((0, 5, 600)))
                ended = began + timedelta(seconds=rnd.choice((0, 10, 400, 5000)))
                rows.append((n, rnd.choice(("ben/x", "ada/y")), rnd.choice("ab") * 16, at, began, ended if rnd.random() < .97 else None, rnd.choice((0, 1, 1, 75, None))))
            text = lambda t: t and t.strftime("%Y-%m-%d %H:%M:%S")      # noqa: E731
            of = self.with_rows(sql=["DELETE FROM test_runs WHERE joined_queue_at > '2027-03-01'"], test_runs=[
                example.run(1000 + n, work, "unit tests", text(j), text(b), text(e), work[:3], code, mark) for n, work, mark, j, b, e, code in rows])
            over = [r for r in rows if r[5] and r[6] in (0, 1) and r[4] < datetime(2027, 3, 16, 17, 10)]
            first, green, repeats, saved, clear = 0, 0, 0, set(), True
            for r in over:
                before = [o for o in over if o[1:3] == r[1:3] and o[5] <= r[3] and (o[3], o[0]) < (r[3], r[0])]
                last = [o for o in before if o[5] == max(b[5] for b in before)]
                clear &= len({o[6] for o in last}) < 2      # two that ended in the same second, a red one and a green one: either is right
                if not last or last[0][6] == 0:
                    first, green = first + 1, green + (r[6] == 0)
                else:
                    repeats += 1
                    if r[6] == 0:
                        saved.add(last[0][0])
            if not clear:
                continue
            x = self.numbers((date(2027, 3, 9), MARCH_16), of)
            tests = {p["name"]: p["total"] for p in x["mistakes"]["parts"]}["tests"]
            self.assertEqual((x["green"]["of"], x["green"]["good"], x["repeats"]["total"], tests), (first, green, repeats, len(saved)), f"seed {seed}")
            tried += 1
        self.assertGreater(tried, 5, "in too many of them two runs ended together, so this says little")

    def test_a_finder_nobody_knows(self):
        of = self.with_rows(sql=["UPDATE tickets SET found_by = 'a customer' WHERE code = '8B2'"])
        x = self.numbers(of=of)
        self.assertEqual({p["name"]: p["total"] for p in x["reported"]["parts"]}, {"tester": 1, "": 2})
        self.assertEqual((x["found_after"]["total"], x["found_after"]["left_out"]), (1, [{"why": "bugs without a finder", "count": 2}]))

    def test_a_day_that_has_not_come_yet(self):
        of = self.with_rows(sql=["UPDATE tickets SET merged_at = '2027-08-01', live_at = '2027-08-02' WHERE code = '7F20'", "UPDATE tickets SET merged_at = '2027-08-01' WHERE code = '8B2'",
                                 "UPDATE releases SET stores_live_at = '2027-08-02' WHERE name = '1.2.40'",
                                 "INSERT INTO releases (name, version, server_live_at) VALUES ('1.3', '1.3', '2027-08-02')"])
        x, before = self.numbers(day(16), of), self.numbers(day(16))
        self.assertEqual([x[n]["total"] for n in ("tasks", "fixed", "releases")] + [x[n]["tickets"] for n in ("merged", "live")], [0, 0, 0, [], []])
        self.assertEqual(x["open"]["total"], before["open"]["total"])
        self.assertEqual([r["name"] for r in self.numbers(of=of)["releases"]["list"]], [r["name"] for r in self.numbers()["releases"]["list"]])
        self.assertEqual([v["last"] for v in of.versions()], [v["last"] for v in self.of.versions()])
        self.assertEqual([self.ticket("8B2", of)[k] for k in ("finished", "merged_at", "live_at")], [False, None, None])
        self.assertEqual([self.ticket("7F20", of)[k] for k in ("finished", "merged_at", "live_at")], [True, None, None], "its status says so")

    def test_times_to_the_merge_before_anything_was_recorded(self):
        x = self.numbers((date(2026, 12, 1), date(2026, 12, 31)))
        self.assertEqual([(x[n]["recorded"], x[n]["tickets"], x[n]["before"]) for n in ("merged", "live")], [(False, [], None)] * 2)
        # the first release was on February 1. A ticket of January could have been live, and nobody would have written it down
        x = self.numbers((date(2027, 1, 25), date(2027, 1, 31)))
        self.assertEqual((x["merged"]["recorded"], x["live"]["recorded"], x["live"]["first"]), (True, False, "2027-02-01"))
        x = self.numbers(day(13), self.with_rows(sql=["UPDATE tickets SET merged_at = NULL, live_at = NULL WHERE code = '7B31'"]))
        self.assertEqual((x["merged"]["tickets"], x["merged"]["left_out"]), ([], [{"why": "without a day", "count": 1}]), "said also where none is in the list")

    def test_finished_tasks_none_of_which_has_a_day(self):
        """Three tasks are out, and nobody wrote down when. So how many were finished in these days is not known, and isn't 0."""
        of = self.with_rows(sql=["UPDATE tickets SET merged_at = NULL WHERE code IN ('7F3', '7F20', '7F9')"])
        x = self.numbers(of=of)
        self.assertEqual([x["tasks"][k] for k in ("total", "before", "left_out")], [None, None, [{"why": "without a day", "count": 3}]])
        self.assertIsNone(x["for_a_task"])
        self.assertEqual((x["fixed"]["total"], len(x["merged"]["tickets"]), x["merged"]["recorded"]), (2, 2, True), "the bugs have their days")
        self.assertEqual([self.numbers(WEEK, o)["merged"]["recorded_before"] for o in (of, None)], [False, True], "a task of the days before would be missing in the comparison")
        self.assertEqual(x["merged"]["left_out"][0]["count"], 3)

    def test_fixed_bugs_some_of_which_have_no_day(self):
        """The first day that somebody wrote down is March 10. Two others are out without one, so before it nobody knows."""
        of = self.with_rows(sql=["UPDATE tickets SET merged_at = NULL WHERE code IN ('7B5', '7B6')"])
        x, whole = self.numbers(WEEK, of), self.numbers(WEEK)
        self.assertEqual([x["fixed"][k] for k in ("total", "before", "first")], [2, None, "2027-03-10"])
        self.assertEqual((whole["fixed"]["before"], whole["merged"]["recorded_before"], x["merged"]["recorded_before"]), (0, True, False))
        self.assertIsNone(self.numbers((date(2027, 3, 1), date(2027, 3, 9)), of)["fixed"]["total"])
        self.assertEqual((x["open"]["total"], x["reported"]["first"]), (whole["open"]["total"], whole["reported"]["first"]), "how many are open today is known")

    def test_what_went_live_is_a_ticket_and_a_release(self):
        """The first release is of February 1, the first ticket that is left of March 1. What went live in between has no ticket."""
        of = self.with_rows(sql=["DELETE FROM tickets WHERE asked_at < '2027-03-01' OR code IS NULL"])
        self.assertEqual([(x["first"], x["recorded_before"]) for x in (self.numbers((date(2027, 3, 8), MARCH_16), o)["live"] for o in (of, self.of))], [("2027-03-01", False), ("2027-02-01", True)])

    def test_a_kind_of_step_that_nobody_has_recorded_yet(self):
        """Then the tokens of tests and the hours of writing them stand under another kind, so theirs is not known. The sum is."""
        of = self.with_rows(sql=["DELETE FROM step_tokens WHERE step_id IN (9, 10, 13, 14)", "DELETE FROM steps WHERE step LIKE 'security review %' OR step LIKE 'tests %'"])
        x, week = self.numbers(of=of), self.numbers((date(2027, 3, 13), MARCH_16), of)
        parts = lambda x, n: {p["name"]: p["total"] for p in x[n]["parts"]}      # noqa: E731
        self.assertEqual((parts(x, "tokens_by_step")["tests"], parts(x, "time")["writing tests"], parts(x, "time")["attack"]), (None, None, 135 * 60), "who attacks is known by his kind")
        self.assertEqual((x["time"]["total"], x["tokens_by_step"]["total"]), (OF_THE_MONTH["time"][0], OF_THE_MONTH["tokens_by_agent"][0]))
        self.assertEqual((week["time"]["before"], week["tokens_by_step"]["before"]), (OF_THE_MONTH["time"][0] - 3 * H - 300, 14001 + 90000 + 7000 - 7000), "a part that is missing changes nothing in the sum")
        # with such steps, but the first of them only in the days before
        self.assertEqual(self.numbers((date(2027, 3, 13), MARCH_16))["time"]["before"], OF_THE_MONTH["time"][0] - 3 * H - 300)
        firsts = {n: {p["name"]: p["first"] for p in self.numbers()[n]["parts"]} for n in ("time", "tokens_by_step")}
        self.assertEqual((firsts["time"]["writing tests"], firsts["time"]["attack"], firsts["tokens_by_step"]["tests"]), ("2027-03-10", "2027-03-09", "2027-03-09"), "that day is in it")

    def test_what_was_saved_under_the_old_names_gives_the_same_answers(self):
        more = {"steps": [example.step(50, "ben/offline-lists", "security review started", "2027-03-16 15:00:00", "ben"), example.step(51, "ada/dark-mode", "security review ready", "2027-03-10 16:00:00", "cy")],
                "step_tokens": [example.tokens(50, "a4", "security reviewer", None, 1000, 200, 30, 4), example.tokens(51, "a3", "security reviewer's helper", None, 5000, 0, 0, 0)]}

        def answers(of):
            return [of.answer(*span, self.program.Chosen()) for span in (MONTH, WEEK)] + [self.ticket(code, of) for code in ("7F3", "8F1")]
        new = answers(self.with_rows(**more))
        [row] = [r for r in new[0]["numbers"]["in_progress"]["list"] if r["code"] == "8F1"]
        self.assertEqual((row["step"], {p["name"]: p["total"] for p in new[0]["numbers"]["new_by_step"]["parts"]}["tests"]), ("security review started", 1204 + 5000))
        for which in ("step_id > 0", "step_id < 51"):      # all of the past, and what began before an update and ended after it
            with self.subTest(which):
                where = self.with_rows(**more).where
                with contextlib.closing(sqlite3.connect(where["file"])) as c:
                    for change in ("steps SET step = replace(step, 'security review', 'attack')", "step_tokens SET role = replace(role, 'security reviewer', 'attacker')"):
                        self.assertGreater(c.execute(f"UPDATE {change} WHERE {which}").rowcount, 1)
                    c.commit()
                of = read(self.program, where)
                of.where = where
                self.assertEqual(answers(of), new)

    def test_a_no_that_does_not_say_how_many(self):
        """It means at least one mistake, so the sum is too low and has to say so, on both sides of a comparison."""
        more = [example.step(50, "ada/dark-mode", "code declined", "2027-03-10 15:00:00", "ben"), example.step(51, "ada/dark-mode", "security review ready", "2027-03-10 16:00:00", "cy")]
        of = self.with_rows(steps=more)
        x, after = self.numbers(of=of)["mistakes"], self.numbers((date(2027, 3, 13), MARCH_16), of)["mistakes"]
        both = [{"why": "reviews without a number", "count": 1}, {"why": "attacks without a number", "count": 1}]
        self.assertEqual((x["total"], x["left_out"], x["left_out_before"]), (OF_THE_MONTH["mistakes"][0], both, []))
        self.assertEqual((after["left_out"], after["left_out_before"]), ([], [x["why"] for x in both]))
        self.assertEqual(self.ticket("7F3", of)["found"], {"expert": 3, "attack": 2, "tests": 1, "without_a_number": 2})
        self.assertEqual(self.numbers(of=of, agents=["Ben"])["mistakes"]["left_out"], [], "they were no reviews of ben's work")
        found = self.numbers((date(2027, 3, 13), MARCH_16))["mistakes"]
        self.assertEqual((found["left_out"], found["left_out_before"]), ([], []))

    def test_bugs_without_a_finder_in_the_days_before(self):
        """7B31, of March 8, says nothing. So the week before March 10 can have had one more, and March 10 and 11 can't."""
        self.assertEqual([self.numbers(span)["found_after"]["left_out_before"] for span in (WEEK, (date(2027, 3, 12), date(2027, 3, 13)))], [["bugs without a finder"], []])

    def test_nobody_was_asked_only_since_questions_were_recorded(self):
        def asked(since, code="7F3"):
            h = self.ticket(code, self.with_rows(sql=[f"DELETE FROM questions WHERE asked_at < '{since}'"]))["history"]
            return h["questions_recorded"], h["questions_since"]
        self.assertEqual(asked("2027-03-10"), (False, None), "7F3 had ended before the first question that anybody recorded")
        self.assertEqual(asked("2027-03-09"), (True, "2027-03-09 11:30:00"), "it went on when it was recorded")
        self.assertEqual(asked("2027-03-10", "8F1"), (True, None), "it began later")
        self.assertEqual(asked("2027-04-01", "8F1"), (False, None), "and here nobody ever recorded one")

    def test_mistakes_that_tests_found_only_since_results_were_recorded(self):
        def results(sql, code="7F3"):
            h = self.ticket(code, self.with_rows(sql=[sql]))["history"]
            return h["results_recorded"], h["results_since"]
        self.assertEqual(results("UPDATE test_runs SET exit_code = NULL"), (False, None))
        self.assertEqual(results("UPDATE test_runs SET exit_code = NULL WHERE joined_queue_at < '2027-03-10'"), (False, None), "7F3 had ended by then")
        self.assertEqual(results("UPDATE test_runs SET exit_code = NULL WHERE joined_queue_at < '2027-03-10'", "8F1"), (True, None))
        first = min(r["joined_queue_at"] for r in example.ROWS["test_runs"] if r["exit_code"] is not None and r["joined_queue_at"] > "2027-03-08 15")
        self.assertEqual(results("UPDATE test_runs SET exit_code = NULL WHERE joined_queue_at < '2027-03-08 15'"), (True, first), "it was under way")

    def test_since_when_versions_in_the_stores_are_recorded(self):
        for sql, first in (("UPDATE releases SET stores_live_at = NULL", None), ("UPDATE releases SET stores_live_at = NULL WHERE version = '1.1'", "2027-03-11"), ("SELECT 1", "2027-02-24")):
            self.assertEqual(self.numbers(of=self.with_rows(sql=[sql]))["releases"]["stores_first"], first)

    def test_dropped_tickets(self):
        """They keep the status they had, so without the rule they are open, or finished without a day, for ever."""
        rows = [("Idea", None, None), ("In progress", None, None), ("Merged", None, None), ("Released", "2027-03-11 15:00:00", "2027-03-12 15:00:00")]
        extra = lambda name: [example.ticket(90 + n, f"9{kind}{n}", name, status, "1.2", "Ada", "2027-03-10 15:00:00", merged_at=merged, live_at=live, found_by="user" if kind == "B" else None)
                              for kind in "BF" for n, (status, merged, live) in enumerate(rows, 1 if kind == "B" else 5)]      # noqa: E731
        for span in (MONTH, WEEK, (MARCH_16, MARCH_16)):
            self.assertEqual(self.numbers(span, self.with_rows(tickets=extra("Dropped: Old colors"))), self.numbers(span))
        x, base = self.numbers(WEEK, self.with_rows(tickets=extra("Dropped frames while scrolling"))), self.numbers(WEEK)
        more = lambda *path: [functools.reduce(lambda a, k: a[k], path, n) for n in (x, base)]      # noqa: E731
        self.assertEqual([a - b for a, b in (more("reported", "total"), more("open", "total"), more("fixed", "total"), more("tasks", "total"))], [4, 2, 1, 1], "a real bug with such a name counts")

    def test_the_work_on_a_dropped_ticket(self):
        of = self.with_rows(sql=["UPDATE tickets SET name = 'Dropped: ' || name WHERE code = '7F3'"])
        x, base = self.numbers(of=of), self.numbers()
        self.assertEqual((x["tasks"]["total"], base["tasks"]["total"]), (1, 2))
        for name in ("lines", "time", "running", "tokens_by_step", "blocked", "mistakes"):
            self.assertEqual(x[name]["total"], base[name]["total"], name)
        self.assertEqual((self.ticket("7F3", of)["name"], "7F3" in [t["code"] for t in of.start()["tickets"]]), ("Dropped: Dark mode", True), "it can still be opened")

    def test_bugs_that_were_fixed_on_a_day_nobody_wrote_down(self):
        """7B31 is out. Whether it was still open on March 13, nobody knows. Today it isn't."""
        of = self.with_rows(sql=["UPDATE tickets SET merged_at = NULL WHERE code = '7B31'"])
        past, now = self.numbers(day(13), of)["open"], self.numbers(day(16), of)["open"]
        self.assertEqual((past["total"], past["left_out"], past["before"]), (0, [{"why": "without a day", "count": 1}], None))
        self.assertEqual((now["total"], now["left_out"], now["before"], now["left_out_before"]), (1, [], None, 1))
        self.assertEqual(self.numbers(day(16))["open"]["before"], 1, "the control: with its day the day before is known")

    def test_mistakes_whose_parts_began_on_different_days(self):
        x = self.numbers()["mistakes"]
        self.assertEqual({p["name"]: p["first"] for p in x["parts"]}, {"expert": "2027-03-09", "attack": "2027-03-09", "tests": "2027-02-19"})
        there = {p["name"]: [b is not None for b in p["bars"]].index(True) for p in x["parts"]}
        self.assertEqual(there, {"expert": 22, "attack": 22, "tests": 4}, "before its own first day a part is None and not 0")


class InProgress(Case):
    TICKETS = [example.ticket(20, "9F1", "Only hours", "To do", "1.4", "Ada", "2027-03-01 15:00:00"),
               example.ticket(21, "9F2", "Dropped: a sound", "In work", None, "Ada", "2027-03-01 15:00:00"),
               example.ticket(22, "9F3", "Merged on a day to come", "In work", "1.4", "Ada", "2027-03-11 15:00:00", merged_at="2027-08-01"),
               example.ticket(23, "9F4", "Merged on a day nobody wrote down", "Merged", None, "Ada", "2027-03-01 15:00:00"),
               example.ticket(24, "9F5", "Nobody has begun", "In work", None, "Ada", "2027-03-01 15:00:00"),
               example.ticket(25, "9B6", "Of somebody else", "In work", "1.3", "Ada", "2027-03-02")]
    WORK = [("ada/hours", "9F1"), ("ada/sound", "9F2"), ("ada/to-come", "9F3"), ("ada/no-day", "9F4"), ("cy/two", "9B6"), ("cy/two", "9F3"), ("ben/two", "9B6"), ("ben/empty", "9B6"), ("ben/empty", "9F5")]
    STEPS = [example.step(50, "ada/sound", "code started", "2027-03-12 15:00:00", "ada"), example.step(51, "ada/to-come", "code started", "2027-03-12 15:00:00", "ada"),
             example.step(52, "ada/no-day", "code started", "2027-03-12 15:00:00", "ada"),
             example.step(53, "cy/two", "plan declined", "2027-03-12 15:00:00", "ben", findings=2, branch_lines_added=500, branch_test_lines_added=0),
             example.step(54, "cy/two", "code ready", "2027-03-14 15:00:00", "cy", branch_lines_added=30, branch_test_lines_added=12),
             example.step(55, "cy/two", "code received", "2027-03-14 15:10:00", "ben"),
             example.step(56, "ben/two", "tests started", "2027-03-13 15:00:00", "ben", branch_lines_added=100, branch_test_lines_added=None)]

    def more(self, **tables):
        given = {"tickets": self.TICKETS, "assignment_tickets": [{"assignment": w, "ticket_code": c} for w, c in self.WORK], "steps": self.STEPS,
                 "working_times": [example.work("ada/hours", "d1", "software-engineer", "2027-03-12 15:00:00", "2027-03-12 16:00:00")]}
        return self.with_rows(**{table: given.get(table, []) + tables.get(table, []) for table in {**given, **tables}})

    def rows(self, of, **chosen):
        now = self.numbers(of=of, **chosen)["in_progress"]
        self.assertEqual(now["bugs"], sum("B" in r["code"] for r in now["list"]))
        self.assertEqual(now["tasks"], len(now["list"]) - now["bugs"])
        return {r["code"]: r for r in now["list"]}

    def test_which_tickets(self):
        self.assertEqual([*self.rows(self.of)], ["8F1"])
        self.assertEqual([*self.rows(self.more())], ["8F1", "9B6", "9F3", "9F1"], "the last thing that happened first")

    def test_the_filters_and_the_days(self):
        of = self.more()
        for chosen, codes in (({"agents": ["ada"]}, ["9F3", "9F1"]), ({"agents": ["cy"]}, ["9B6", "9F3"]), ({"agents": ["ben"]}, ["8F1", "9B6"]), ({"versions": ["1.3"]}, ["8F1", "9B6"]),
                              ({"tickets": ["9F1"]}, ["9F1"]), ({"tickets": ["7F3"]}, []), ({"agents": ["ada"], "versions": ["1.3"]}, [])):
            with self.subTest(str(chosen)):
                self.assertEqual([*self.rows(of, **chosen)], codes)
        self.assertEqual(self.numbers(day(9), of)["in_progress"], self.numbers(of=of)["in_progress"], "whatever days are chosen")

    def test_a_row_is_what_the_ticket_says(self):
        of = self.more()
        for code, row in self.rows(of).items():
            with self.subTest(code):
                t = self.ticket(code, of)
                self.assertEqual({k: v for k, v in row.items() if k != "history"}, {k: t[k] for k in row if k != "history"})
                self.assertEqual(row["history"], {k: t["history"][k] for k in row["history"]})
                self.assertFalse({"name", "words", "link", "asked_by", "owner", "tested_by"} & row.keys(), "what a person wrote")

    def test_what_a_row_says(self):
        rows = self.rows(self.more())
        self.assertEqual({c: r["step"] for c, r in rows.items()}, {"8F1": "plan started", "9B6": "code received", "9F3": "code received", "9F1": None})
        self.assertEqual({c: r["size"]["branch_lines"] for c, r in rows.items()}, {"8F1": None, "9B6": 142, "9F3": 42, "9F1": None}, "the last step of each folder that knows it")
        self.assertEqual({c: r["together_with"] for c, r in rows.items()}, {"8F1": [], "9B6": ["9F3"], "9F3": ["9B6"], "9F1": []}, "a folder without work joins nothing")
        self.assertEqual((rows["9B6"]["leads"], rows["9F1"]["hours_of_agents"]), (["Ben", "Cy"], 3600))

    def test_when_something_last_happened(self):
        self.assertEqual(self.rows(self.of)["8F1"]["last_at"], "2027-03-16 17:05:00", "what began after the copy is not there yet")
        runs = lambda *rows: self.rows(self.more(test_runs=[example.run(60 + n, "ada/hours", "unit tests", *r[:3], "ada", **r[3]) for n, r in enumerate(rows)]))["9F1"]["last_at"]      # noqa: E731
        waits, starts = "2027-03-14 15:00:00", "2027-03-14 16:00:00"
        self.assertEqual(runs((waits, None, None, {})), waits, "in the queue nothing happens")
        self.assertEqual(runs((waits, starts, None, {})), "2027-03-16 17:10:00", "it runs")
        self.assertEqual(runs((waits, starts, None, {"found_gone_at": "2027-03-15 10:00:00"})), starts, "it is gone, and nobody knows since when")
        self.assertEqual(runs((waits, starts, "2027-03-14 16:30:00", {})), "2027-03-14 16:30:00")

    def test_a_start_that_nobody_recorded(self):
        """The recording is complete from March 8, 14:00."""
        rows = self.rows(self.more())
        self.assertEqual({c: r["start_recorded"] for c, r in rows.items()}, {"8F1": True, "9B6": False, "9F3": True, "9F1": False})
        # its hours are older than its first step, so that step is not where it began
        of = self.more(working_times=[example.work("ada/late", "d2", "software-engineer", "2027-03-12 15:00:00", "2027-03-12 16:00:00")], steps=[example.step(57, "ada/late", "code started", "2027-03-12 15:30:00", "ada")],
                       assignment_tickets=[{"assignment": "ada/late", "ticket_code": "9F5"}])
        self.assertIs(self.rows(of)["9F5"]["start_recorded"], False)
        for asked, known in (("2027-03-08", False), ("2027-03-09", True)):       # a day, and it counts from its first minute
            of = self.with_rows(sql=[f"UPDATE tickets SET asked_at = '{asked}' WHERE code = '8B2'"], assignment_tickets=[{"assignment": "ben/x", "ticket_code": "8B2"}],
                                working_times=[example.work("ben/x", "d3", None, "2027-03-12 15:00:00", "2027-03-12 16:00:00")])
            self.assertIs(self.rows(of)["8B2"]["start_recorded"], known, asked)
        self.assertEqual([self.ticket(c)["start_recorded"] for c in ("7F3", "8B2")], [True, None], "a finished one too, and one that nobody has begun")

    def test_a_ticket_that_cannot_be_worked_out(self):
        class Fails(self.program.Numbers):
            def _ticket(self, db, code):
                if code == "9B6":
                    raise ValueError(code)
                return super()._ticket(db, code)
        whole = self.more()
        with contextlib.closing(store.open_to_read(whole.where)) as db:
            try:
                of = Fails(db, example.SETTINGS)
            except ValueError:
                self.fail("one ticket takes all numbers away")
        found, good = self.numbers(of=of), self.numbers(of=whole)
        self.assertEqual((found["in_progress"]["not_worked_out"], [r["code"] for r in found["in_progress"]["list"]]), (1, ["8F1", "9F3", "9F1"]))
        others = lambda numbers: {k: v for k, v in numbers.items() if k not in ("in_progress", "in_flight")}      # noqa: E731
        self.assertEqual(others(found), others(good), "all others are there")
        self.assertEqual((found["in_flight"]["not_worked_out"], [t for t in good["in_flight"]["tasks"] if t["code"] != "9B6"]), (1, found["in_flight"]["tasks"]))
        self.assertEqual(of.not_worked_out, ["ValueError"], "the kind of mistake, and no ticket")

    def test_a_run_of_which_only_the_end_is_known(self):
        run = {"test_run_id": "1804863600-99", "assignment": "ada/hours", "phase": "unit tests", "ended_at": "2027-03-14 16:30:00", "agent": "ada"}
        row = self.rows(self.more(test_runs=[run])).get("9F1")
        self.assertEqual(row and row["last_at"], "2027-03-14 16:30:00")
        self.assertIn("9F1", self.rows(self.more(test_runs=[run | {"ended_at": None}])), "and one of which nothing is")


class InFlight(Case):
    TICKETS, WORK, STEPS, more = InProgress.TICKETS, InProgress.WORK, InProgress.STEPS, InProgress.more
    MARK = "somebody wrote this"

    def errands(self, of=None, span=MONTH, **chosen):
        return sorted((t for t in self.flight(span, of, **chosen)[0]["tasks"] if t["errand"]), key=lambda t: t["began_at"])

    def test_every_moment_against_the_ticket_itself(self):
        """What a ticket says about the minute of a moment is what it has here, for every ticket and every moment, with a grid of one minute and with a wider one.
        An errand can't be asked, so it is what its history said before it was packed away. Every status there is has to come up."""
        histories, pack = {}, self.program.Numbers._in_flight

        def noted(numbers, keys, row, history, *more):
            histories[row["code"] or row["errand"]] = history
            pack(numbers, keys, row, history, *more)
        with mock.patch.object(self.program.Numbers, "_in_flight", noted):
            of = self.more(tickets=[example.ticket(40, "9G1", "At a tester", "Testing", "1.4", "Ada", "2027-03-01 15:00:00"), example.ticket(41, "9G2", "Waits for it", "In work", "1.4", "Ada", "2027-03-01 15:00:00")],
                           assignment_tickets=[{"assignment": "ada/tested", "ticket_code": "9G1"}, {"assignment": "ada/waits", "ticket_code": "9G2"}],
                           steps=[example.step(60, "ada/tested", "code accepted", "2027-03-15 12:00:00", "ben"), example.step(61, "ada/waits", "code started", "2027-03-15 12:00:00", "ada")],
                           test_runs=[example.run(90, "ada/waits", "unit tests", "2027-03-16 13:00:00", "2027-03-16 13:30:00", "2027-03-16 13:40:00", "ada", 0)],
                           ticket_statuses=[{"notion_page_id": "page-40", "status": "Testing", "first_seen_at": "2027-03-16 11:00:00"}],
                           ticket_waits=[{"wait_id": 1, "waiting_ticket_code": "9G2", "awaited_ticket_code": "9G1", "began_at": "2027-03-16 12:00:00", "agent": "ada"}],
                           errands=[example.errand(1, "ada", "Send the list of open bugs", "2027-03-16 12:00:00", "2027-03-16 12:20:00")])
        tried, seen = 0, set()
        for span, every in ((day(9), 1), (day(16), 1), (MONTH, 5)):
            found, strips = self.flight(span, of)
            self.assertEqual(found["every"], every)
            self.assertEqual(found["first"] + (found["moments"] - 1) * every + 1, min(self.program.minute_of_time("2027-03-16 17:10:00"), self.program.minute_of_time(of.end_of(of.index(str(span[1]))))), "the last moment is the last minute")
            for code in [*of.counted, *(x for x in histories if x[0] == "~")]:
                pieces = ((histories[code] if code[0] == "~" else (self.ticket(code, of) or {}).get("history")) or {}).get("pieces") or []
                for n in range(found["moments"]):
                    minute = found["first"] + n * every
                    says = next((what for what, _, a, b in pieces if a <= minute < b), None)
                    says = says if says in self.program.UNDER_WAY else None
                    if strips.get(code, [None] * found["moments"])[n] != says:
                        self.fail(f"{code} at {n} of {found['moments']}: {strips.get(code, [None] * (n + 1))[n]} and not {says}")
                    tried += says is not None
                    seen.add(says)
        self.assertGreater(tried, 5000)
        self.assertEqual(seen, {None, *self.program.UNDER_WAY}, "every status was among them")

    def test_the_last_moment_is_what_is_in_progress(self):
        """Whatever is chosen, also where somebody works on a ticket that was finished long ago, and one that began in this very minute."""
        late = [example.ticket(30, "9F7", "Finished, and somebody goes on", "Merged", "1.3", "Ada", "2027-03-01 15:00:00", merged_at="2027-03-12"),
                example.ticket(31, "9F8", "Begun just now", "In work", "1.3", "Ada", "2027-03-01 15:00:00")]
        of = self.more(tickets=late, assignment_tickets=[{"assignment": "ada/on", "ticket_code": "9F7"}, {"assignment": "ada/now", "ticket_code": "9F8"}],
                       working_times=[example.work("ada/on", "d8", None, "2027-03-16 12:00:00", "2027-03-16 17:10:00")], steps=[example.step(58, "ada/now", "code started", "2027-03-16 17:09:50", "ada")])
        some = 0
        for span in (MONTH, WEEK, day(16), (date(2027, 3, 16), date(2027, 3, 20))):
            for chosen in ({}, *({"agents": [a]} for a in ("ada", "ben", "cy")), *({"versions": [v]} for v in ("1.2", "1.3", "1.4")), *({"tickets": [t]} for t in ("9F1", "9F7", "9F8", "7F3")),
                           {"agents": ["ada"], "versions": ["1.3"]}, {"agents": ["ada", "cy"], "versions": ["1.4"]}):
                with self.subTest(f"{span} {chosen}"):
                    now = {r["code"] for r in self.numbers(span, of, **chosen)["in_progress"]["list"]}
                    self.assertEqual({t for t, strip in self.flight(span, of, **chosen)[1].items() if strip[-1] is not None and "~" not in t}, now)
                    some += len(now)
        self.assertGreater(some, 30)
        self.assertIn("9F7", self.flight(of=of)[1], "it is there before that")
        self.assertEqual(self.flight((date(2027, 3, 13), date(2027, 3, 15)), of)[1]["9B6"][-1], self.program.AGENT, "the last moment of other days is one of those days")

    def test_the_errands(self):
        """Work in ben/notes and in ben/tools, and that of a helper who worked in no folder."""
        self.assertEqual(len(self.errands()), 3)
        notes, tools, none = self.errands()
        self.assertEqual([(t["agents"], t["began_at"], t["last_at"], t["worked"], t["reviewed"], t["hours_of_agents"], t["gone"]) for t in (notes, tools, none)], [
            (["ben"], "2027-02-28 15:00:00", "2027-03-10 15:40:00", 1, 0, 50 * 60, 0),      # from its first test run to the end of the work
            (["ben"], "2027-03-10 17:00:00", "2027-03-10 17:20:00", 1, 0, 20 * 60, 0), ([], "2027-03-10 18:00:00", "2027-03-10 18:30:00", 1, 0, 30 * 60, 0)])
        self.assertEqual(none["sums"], [{"not started": 13 * 60, "building": 30, "finished": 10 * 60 + 30}.get(name, 0) for name in self.program.MINUTES], "one number for each status, in their order")
        found, strips = self.flight(day(10))
        since = lambda text: self.program.minute_of_time(f"2027-03-10 {text}:00") - found["first"]      # noqa: E731
        strip = strips[notes["errand"]]
        self.assertEqual([strip[since(at)] for at in ("14:49", "14:50", "15:00", "15:29", "15:30", "15:39", "15:40")], [7, 3, 0, 0, 3, 3, None], "idle, building, an e2e test, building")
        self.assertEqual([n for n, what in enumerate(strips[none["errand"]]) if what is not None], [*range(since("18:00"), since("18:30"))])
        self.assertEqual({t["errand"] for t in self.flight(day(9))[0]["tasks"] if t["errand"]}, {notes["errand"]}, "between two pieces of work it lies still and is in flight")

    def test_an_errand_of_tests_alone(self):
        """Nobody worked there and no step was saved: it goes from the queue of the first run to the end of the last one, or on where one still runs."""
        runs = [example.run(70, "cy/check", "end-to-end", "2027-03-11 15:00:00", "2027-03-11 15:20:00", "2027-03-11 15:30:00", "cy", 0), example.run(71, "cy/on", "unit tests", "2027-03-16 16:00:00", "2027-03-16 16:00:00", None, "cy"),
                example.run(72, "cy/gone", "unit tests", "2027-03-12 15:00:00", "2027-03-12 15:10:00", None, "cy", found_gone_at="2027-03-12 19:00:00")]
        of = self.with_rows(test_runs=runs)
        found = [t for t in self.errands(of) if t["agents"] == ["cy"]]
        self.assertEqual(len(found), 3)
        check, gone, on = found
        self.assertEqual([(t["began_at"], t["last_at"], t["hours_of_agents"], t["gone"]) for t in (check, gone, on)], [
            ("2027-03-11 15:00:00", "2027-03-11 15:30:00", None, 0), ("2027-03-12 15:00:00", "2027-03-12 15:10:00", None, 1), ("2027-03-16 16:00:00", "2027-03-16 17:10:00", None, 0)], "no agent's hours are not recorded, never none")
        strips = self.flight((date(2027, 3, 11), date(2027, 3, 11)), of)[1]
        self.assertEqual([[what for what in strip if what is not None] for name, strip in strips.items() if name == check["errand"]], [[5] * 20 + [0] * 10], "it waits, and it runs")
        self.assertEqual(self.flight(day(16), of)[1][on["errand"]][-1], 1)

    def test_the_filters_of_the_errands(self):
        helpers = lambda **chosen: [t["agents"] for t in self.errands(**chosen)]      # noqa: E731
        self.assertEqual(helpers(agents=["ben"]), [["ben"], ["ben"]])
        self.assertEqual((helpers(agents=["ada"]), helpers(versions=["1.3"]), helpers(tickets=["8F1"])), ([], [], []), "no errand has a version or a ticket")

    def test_what_only_touches_the_chosen_day(self):
        """March 11 goes from 5:00 to 5:00 in UTC. One errand ends in its first minute and one begins in its last. The two others end and begin right outside of it."""
        of = self.with_rows(working_times=[example.work(work, "e1", None, *times) for work, times in {
            "ada/in-the-first": ("2027-03-11 04:00:00", "2027-03-11 05:01:00"), "ada/before": ("2027-03-11 04:01:00", "2027-03-11 05:00:00"),
            "ada/in-the-last": ("2027-03-12 04:59:00", "2027-03-12 05:30:00"), "ada/after": ("2027-03-12 05:00:00", "2027-03-12 05:31:00")}.items()])
        found = self.numbers(day(11), of)["in_flight"]
        self.assertEqual(found["every"], 1)
        self.assertEqual({t["began_at"]: (t["begins"], t["pieces"]) for t in found["tasks"] if t["errand"]}, {"2027-03-11 04:00:00": (0, [3, 1]), "2027-03-12 04:59:00": (found["moments"] - 1, [3, 1])})

    def test_an_errand_between_the_last_two_moments(self):
        """The month has a moment every five minutes, the last ones at 17:04 and 17:09. A ticket is in the list of the last one because it is in progress. An errand never is."""
        of = self.with_rows(working_times=[example.work("ada/short", "e1", None, "2027-03-16 17:05:00", "2027-03-16 17:07:00")])
        self.assertEqual([[t["began_at"] for t in self.errands(of, span) if t["began_at"] > "2027-03-16"] for span in (MONTH, day(16))], [[], ["2027-03-16 17:05:00"]])

    def test_two_errands_in_one_minute(self):
        of = self.with_rows(working_times=[example.work(w, who, None, f"2027-03-11 15:00:{n:02}", f"2027-03-11 15:{n + 10}:00") for n, (w, who) in enumerate((("ada/x", "e1"), ("cy/y", "e2"), (None, "e3"), (None, "e4")))])
        found = [t for t in self.errands(of) if t["began_at"].startswith("2027-03-11")]
        self.assertEqual((len(found), len({t["errand"] for t in found})), (4, 4))
        self.assertEqual([t["last_at"] for t in found], [f"2027-03-11 15:{n}:00" for n in (10, 11, 12, 13)], "each with its own work")

    def test_a_line_is_the_name_of_an_errand(self):
        """One for a folder, one for a helper who worked in none. One for a folder of a ticket and one for a helper who went into a folder have nothing to draw."""
        lines = [example.errand(1, "ben", "What the notes are about", assignment="ben/notes"), example.errand(2, "cy", "The list of open bugs", "2027-03-10 17:58:00", subagent_id="e9"),
                 example.errand(3, "ada", "A folder with a ticket", assignment="ada/dark-mode"), example.errand(4, "ada", "A helper in a folder", "2027-03-08 15:00:00", subagent_id="a2"),
                 example.errand(5, "ben", "What nobody may see now", assignment="ben/tools", withdrawn_reason="wrong")]
        of = self.with_rows(sql=["UPDATE working_times SET subagent_id = 'e9' WHERE assignment IS NULL"], errands=lines)
        self.assertEqual([(t["line"], t["agents"], t["began_at"], t["no_end_recorded"]) for t in self.errands(of)], [
            ("What the notes are about", ["ben"], "2027-02-28 15:00:00", False), (None, ["ben"], "2027-03-10 17:00:00", False),
            ("The list of open bugs", ["cy"], "2027-03-10 18:00:00", False)], "a helper's log says when it began")
        self.assertEqual({k: v for k, v in self.numbers(of=of).items() if k not in ("in_flight", "in_progress")}, {k: v for k, v in self.numbers().items() if k not in ("in_flight", "in_progress")}, "no other number moves")

    def test_a_helper_without_a_folder_has_an_agent(self):
        """The one in whose home his log lies. He is at work for that agent, also in the list of who was on what."""
        of = self.with_rows(sql=["UPDATE working_times SET agent = 'cy' WHERE assignment IS NULL", "UPDATE working_times SET agent = 'cy' WHERE assignment = 'ben/notes'"])
        self.assertEqual([t["agents"] for t in self.errands(of)], [["ben"], ["ben"], ["cy"]], "in a folder it is the folder's")
        self.assertEqual([t["agents"] for t in self.errands(of, agents=["cy"])], [["cy"]])
        found = self.flight(day(10), of)[0]
        self.assertEqual([at[1] - at[0] for _, *at in found["working"].get("cy", ())], [30])
        self.assertNotIn("cy", self.flight(day(10))[0]["working"], "and nobody's where that isn't known")

    def own(self, *errands, span=MONTH):
        """[(its row, its strip without the moments in which it isn't there)] of what agents did themselves, and the numbers."""
        of = self.with_rows(errands=errands)
        found, strips = self.flight(span, of)
        rows = [t for t in found["tasks"] if t["errand"] and self.program.TAKEN in t["pieces"][::2]]
        return [(t, [what for what in strips[t["errand"]] if what is not None]) for t in sorted(rows, key=lambda t: t["began_at"])], of, found

    def test_what_an_agent_does_itself(self):
        rows, of, found = self.own(example.errand(1, "ada", "Send the list of open bugs", "2027-03-11 15:00:20", "2027-03-11 15:45:00"), example.errand(2, "ada", "A short answer to Dana's team", "2027-03-11 16:00:00", "2027-03-11 16:00:10"),
                                   example.errand(3, "zoe", "Who is that", "2027-03-11 17:00:00", "2027-03-11 17:05:00"), span=day(11))
        self.assertEqual([(t["line"], t["agents"], t["began_at"], t["last_at"], t["worked"], t["hours_of_agents"], t["no_end_recorded"], strip) for t, strip in rows], [
            ("Send the list of open bugs", ["ada"], "2027-03-11 15:00:20", "2027-03-11 15:45:00", 0, None, False, [17] * 45),
            (None, ["ada"], "2027-03-11 16:00:00", "2027-03-11 16:00:10", 0, None, False, [17]),        # Dana is one of the people in the settings
            ("Who is that", [], "2027-03-11 17:00:00", "2027-03-11 17:05:00", 0, None, False, [17] * 5)])
        self.assertEqual([t["sums"][17] for t, _ in rows], [45, 1, 5])
        self.assertEqual(sum(t["sums"][i] for t, _ in rows for i in self.program.UNDER_WAY - {17}), 0, "and nothing else")
        first, second = rows[0][0], rows[1][0]
        on = {key: at for key, *at in found["working"].get("ada", ())}
        self.assertEqual((on.get(first["errand"]), on.get(second["errand"])), ([first["begins"], first["begins"] + 45], [second["begins"], second["begins"] + 1]), "that is what it was on then")
        self.assertNotIn("zoe", found["working"], "she isn't one of our agents")
        self.assertEqual(self.numbers(of=of)["time"], self.numbers()["time"], "it is in no hours")

    def test_an_errand_without_an_end(self):
        """It is there for three hours. The numbers end at 17:10."""
        rows, of, found = self.own(example.errand(1, "ada", "Begun three hours ago", "2027-03-16 14:10:00"), example.errand(2, "cy", "Begun a minute later", "2027-03-16 14:11:00"),
                                   example.errand(3, "cy", "Said later, with its end", "2027-03-16 09:00:00", "2027-03-16 13:30:00"), example.errand(4, "ada", "Forgotten long ago", "2027-03-16 10:00:00"),
                                   example.errand(5, "ada", "After the numbers", "2027-03-17 11:10:00"), span=day(16))
        self.assertEqual([(t["line"], t["last_at"], t["no_end_recorded"], len(strip)) for t, strip in rows], [
            ("Said later, with its end", "2027-03-16 13:30:00", False, 270), ("Forgotten long ago", "2027-03-16 13:00:00", True, 180), ("Begun three hours ago", "2027-03-16 17:10:00", True, 180), ("Begun a minute later", "2027-03-16 17:10:00", False, 179)])
        now = self.numbers(of=of)["in_progress"]["working"]
        self.assertIn(rows[3][0]["errand"], now["cy"])
        self.assertEqual((of.not_drawn, found["not_worked_out"]), ([], 0))
        self.assertEqual(self.own(example.errand(1, "ada", "Before all of this", "2027-02-01 10:00:00", "2027-02-01 11:00:00"))[0], [], "what was before the first recorded work isn't drawn")

    def test_nothing_that_somebody_wrote(self):
        """The mark stands in every field of an errand that holds a text of somebody. Its line was made for the page, and in nothing else of the answer is the mark. No folder's name is in any number."""
        mark = self.MARK
        sql = [f"UPDATE {table} SET assignment = '{'ben/' + mark}' WHERE assignment = 'ben/notes'" for table in ("test_runs", "working_times")]
        sql += [f"UPDATE working_times SET agent_kind = '{mark}', subagent_id = '{mark}' WHERE assignment = 'ben/{mark}'", f"UPDATE working_times SET agent_kind = '{mark} too', subagent_id = '{mark} too' WHERE assignment IS NULL",
                f"UPDATE test_runs SET phase = '{mark}', agent = '{mark}', command_fingerprint = '{mark}', test_run_id = '{mark}' || test_run_id WHERE assignment = 'ben/{mark}'"]
        of = self.with_rows(sql=sql, steps=[example.step(60, f"ben/{mark}", "code started", "2027-03-10 15:00:00", mark, recorded_by_subagent_id=mark, git_commit=mark)],
                            working_times=[example.work(f"{mark}/x", mark, mark, "2027-03-11 15:00:00", "2027-03-11 15:30:00")], engagements=[{"assignment": f"ben/{mark}", "agent": mark, "subagent_id": mark, "model": mark, "reasoning_effort": mark}],
                            questions=[example.question(60, f"ben/{mark}", "2027-03-10 15:10:00", "2027-03-10 15:20:00", mark, person_chat_id=mark, answer_address=mark)],
                            errands=[example.errand(1, mark, mark, assignment=f"ben/{mark}"), example.errand(2, mark, mark, "2027-03-10 15:00:00", subagent_id=f"{mark} too"), example.errand(3, mark, mark, "2027-03-10 15:00:00", "2027-03-10 15:10:00"),
                                     example.errand(4, "ada", mark + " of Dana", "2027-03-10 15:00:00", "2027-03-10 15:10:00")])
        found = self.numbers(ALL, of)
        self.assertEqual(len([t for t in found["in_flight"]["tasks"] if t["errand"]]), 6, "they are there, also the one of an agent that nobody knows")
        self.assertEqual(sorted(str(t.pop("line")) for t in found["in_flight"]["tasks"] if t["errand"]), ["None", "None", "None", mark, mark, mark])
        self.assertNotIn(mark, repr(found["in_flight"]))
        self.assertNotIn("ben/", repr(found))
        self.assertEqual({*found["in_flight"]["working"]} | {*found["in_progress"]["working"]}, {"ada", "ben"}, "agents of the settings alone")
        self.assertEqual({k for t in found["in_flight"]["tasks"] for k in t}, {"code", "errand", "now", "agents", "begins", "pieces", "began_at", "last_at", "worked", "reviewed", "hours_of_agents", "gone", "sums", "questions_recorded", "no_end_recorded"},
                         "a new field needs a look at what it may say")

    def test_one_that_cannot_be_worked_out(self):
        class Fails(self.program.Numbers):
            def _ticket(self, db, code):
                if code == "7F3":
                    raise ValueError(code)
                return super()._ticket(db, code)

            def _recorded_of(self, db, works):
                if works == ["ben/notes"]:
                    raise KeyError(works)
                return super()._recorded_of(db, works)
        with contextlib.closing(store.open_to_read(self.where)) as db:
            try:
                of = Fails(db, example.SETTINGS)
            except (ValueError, KeyError):
                self.fail("one of them takes all numbers away")
        found, good = self.numbers(of=of), self.numbers()
        self.assertEqual((found["in_flight"]["not_worked_out"], len(good["in_flight"]["tasks"]) - len(found["in_flight"]["tasks"])), (2, 2))
        self.assertEqual({k: v for k, v in found.items() if k != "in_flight"}, {k: v for k, v in good.items() if k != "in_flight"}, "all others are there, and nothing in progress is missing")
        self.assertEqual((of.not_drawn, of.not_worked_out), (["ValueError", "KeyError"], []), "the kinds of mistakes, and no name")

    def test_days_of_which_nothing_is_recorded(self):
        found, strips = self.flight(day(1))
        self.assertEqual((found["first"], found["moments"], strips), (None, 0, {}))
        first = self.flight(day(8))[0]
        self.assertEqual((first["first"], first["moments"], first["recorded_from"]), (self.program.minute_of_time("2027-03-08 14:00:00"), 15 * 60, "2027-03-08 14:00:00"), "from the first working time on, to midnight in Toronto")

    def test_where_the_hours_have_stopped_coming(self):
        """Then nobody knows what was going on after that, so the graph ends there."""
        of = self.with_rows(sql=["UPDATE copies SET complete_until = '2027-03-16 15:00:00' WHERE copied_table = 'working_times'"])
        found, strips = self.flight(day(16), of)
        self.assertEqual(found["first"] + found["moments"], self.program.minute_of_time("2027-03-16 15:00:00"))
        self.assertEqual({c for c, strip in strips.items() if strip[-1] is not None}, {"8F1"})


class WhyItLiesStill(Case):
    """The reasons of a ticket's idle minutes, and what its agent was on meanwhile. 9G1 is Ada's, and work on it began on March 14."""
    W, A = "ada/first", "ben/second"

    def waiting(self, *said, status="In work", work=(), folders=(W, A), sql=(), runs=(), waits=(), statuses=(), others=(), settings=None, **more):
        """9G1 with these steps: (folder, step, day in March, hour in UTC)."""
        steps = [example.step(70 + n, folder, step, f"2027-03-{day} {hour}:00:00", folder.split("/")[0]) for n, (folder, step, day, hour) in enumerate(said)]
        return self.with_rows(settings, sql=sql, tickets=[example.ticket(40, "9G1", "Why it waits", status, "1.4", "Ada", "2027-03-01 15:00:00", **more), *others], steps=steps, ticket_waits=waits,
                              ticket_statuses=[{"notion_page_id": page, "status": said, "first_seen_at": f"2027-03-{at}:00"} for page, said, at in statuses],
                              assignment_tickets=[{"assignment": w, "ticket_code": "9G1"} for w in folders],
                              working_times=[example.work(self.W, "e1", None, "2027-03-14 10:00:00", "2027-03-14 11:00:00"), *work], test_runs=runs)

    def at(self, of, *times):
        """What the ticket says about these minutes, (day in March, hour in UTC)."""
        pieces = self.ticket("9G1", of)["history"]["pieces"]
        return [next(what for what, _, a, b in pieces if a <= self.program.minute_of_time(f"2027-03-{day} {hour}:00") < b) for day, hour in times]

    def test_one_reason_after_the_other(self):
        n, w = self.program, self.W
        of = self.waiting((w, "plan started", 14, 12), (w, "plan accepted", 14, 13), (w, "code ready", 14, 14), (w, "code declined", 14, 15), (w, "code accepted", 14, 16),
                     (w, "code started", 15, 12), (w, "code accepted", 15, 13))
        self.assertEqual(self.at(of, (14, "10:30"), (14, "11:30"), (14, "12:30"), (14, "13:30"), (14, "14:30"), (14, "15:30"), (14, "16:00"), (15, "11:59"), (15, "12:30"), (16, "17:00")),
                         [3, n.NO_STEP, n.AGENT, n.AGENT, n.AGENT, n.AGENT, n.UPDATE, n.UPDATE, n.AGENT, n.UPDATE])
        self.assertEqual(self.ticket("9G1", of)["now"], n.UPDATE)
        self.assertEqual(self.ticket("9G1", self.waiting())["now"], n.NO_STEP, "somebody worked, and no step says where it stands")

    def test_its_update_only_when_nothing_else_of_it_is_open(self):
        n, w, a = self.program, self.W, self.A
        yes = (w, "code accepted", 14, 12)
        for more, late in (([(a, "code ready", 14, 13), (a, "code accepted", 15, 12)], n.UPDATE), ([(a, "code ready", 14, 13), (a, "code declined", 15, 12)], n.AGENT),
                           ([(a, "tests started", 14, 13), (a, "tests ready", 15, 12)], n.UPDATE), ([(w, "security review started", 14, 13), (w, "security review ready", 15, 12)], n.UPDATE),
                           ([(w, "attack started", 14, 13), (w, "attack ready", 15, 12)], n.UPDATE), ([(a, "plan started", 14, 13), (a, "plan accepted", 15, 12)], n.AGENT),
                           ([(w, "plan started", 14, 13), (w, "plan accepted", 15, 12)], n.AGENT)):       # the code of this plan comes next, in either folder
            with self.subTest(more):
                self.assertEqual(self.at(self.waiting(yes, *more), (14, "12:30"), (14, "13:30"), (15, "12:30")), [n.UPDATE, n.AGENT, late])

    def test_a_step_that_is_over_in_one_folder_goes_on_in_the_other(self):
        """Tests are written in both folders, and the ones of the second are ready first. Then a second review of the code begins in both, and the yes for the first comes first."""
        n, w, a = self.program, self.W, self.A
        of = self.waiting((w, "code accepted", 14, 12), (a, "code accepted", 14, 12), (w, "tests started", 14, 13), (a, "tests started", 14, 13), (a, "tests ready", 14, 15), (w, "tests ready", 14, 17),
                          (w, "code ready", 15, 12), (a, "code ready", 15, 12), (w, "code accepted", 15, 14), (a, "code accepted", 15, 16))
        self.assertEqual(self.at(of, (14, "12:30"), (14, "14:00"), (14, "16:00"), (14, "18:00"), (15, "13:00"), (15, "15:00"), (15, "17:00")), [n.UPDATE, n.AGENT, n.AGENT, n.UPDATE, n.AGENT, n.AGENT, n.UPDATE])

    def test_after_the_merge_nothing_waits_for_an_update(self):
        n, w = self.program, self.W
        of = self.waiting((w, "code accepted", 14, 12), (w, "code started", 15, 15), (w, "code accepted", 15, 17), merged_at="2027-03-15 13:00:00", status="Merged")
        self.assertEqual(self.at(of, (15, "12:59"), (15, "13:00"), (15, "16:00")), [n.UPDATE, n.AGENT, n.AGENT])
        self.assertIsNone(self.ticket("9G1", of)["now"], "one that is finished waits for nobody")

    def test_the_clocks_of_the_steps_say_the_same(self):
        """replay() and pieces() know what is open, one folder at a time and from the first step on. This goes through all of them once. Every line of three steps is tried."""
        ps, tried = self.program.ps, {True: 0, False: 0}
        for line in itertools.product(sorted(ps.KNOWN), repeat=3):
            own = [{"step_id": n, "step": step, "happened_at": f"2027-03-14 1{n}:00:00"} for n, step in enumerate(line)]
            clocks = ps.replay(own)
            code, plan = clocks["code"], clocks["plan"]
            waits = code.rounds > 0 and code.state is None and plan.state is None and not any(p.goes_on() for p in ps.pieces(own).values())
            self.assertEqual(self.of._why_idle({"ada/a": own}, None)[-1][1] == self.program.UPDATE, waits, line)
            tried[waits] += 1
        self.assertGreater(min(tried.values()), 50)

    def test_waiting_for_a_tester(self):
        """From the first copy that saw the status until the one that saw another. Before the first copy that kept it, nobody knows."""
        n, yes, seen = self.program, (self.W, "code accepted", 14, 12), [("page-40", said, at) for said, at in (("To do", "14 14:00"), ("Testing", "15 12:00"), ("In work", "15 14:00"), ("Testing", "16 12:00"))]
        of = self.waiting(yes, status="Testing", statuses=[*seen, ("page-9", "Testing", "14 14:00")])
        self.assertEqual(self.at(of, (14, "12:30"), (15, "11:59"), (15, "12:00"), (15, "13:59"), (15, "14:00"), (16, "11:59"), (16, "12:00"), (16, "17:09")), [n.UPDATE, n.UPDATE, n.TESTER, n.TESTER, n.UPDATE, n.UPDATE, n.TESTER, n.TESTER])
        t = self.ticket("9G1", of)
        self.assertEqual((t["now"], t["history"]["all"]["sums"][n.TESTER]), (n.TESTER, 2 * 60 + 5 * 60 + 10))
        [row] = [r for r in self.numbers(of=of)["in_progress"]["list"] if r["code"] == "9G1"]
        self.assertEqual((row["now"], [self.flight(span, of)[1]["9G1"][-1] for span in (MONTH, day(16), day(15))]), (n.TESTER, [n.TESTER, n.TESTER, n.UPDATE]))
        busy = self.waiting(yes, status="Testing", statuses=seen, work=[example.work(self.A, "e2", None, "2027-03-16 16:00:00", "2027-03-16 17:10:00")])
        self.assertEqual((self.ticket("9G1", busy)["now"], self.flight(MONTH, busy)[1]["9G1"][-1]), (3, 3), "somebody builds")
        queued = self.waiting(yes, status="Testing", statuses=seen, runs=[example.run(80, self.A, "unit tests", "2027-03-16 17:00:00", None, None, "ada")])
        self.assertEqual((self.ticket("9G1", queued)["now"], self.flight(MONTH, queued)[1]["9G1"][-1]), (5, 5), "a test waits for a place, and no tester for anything")
        merged = self.waiting(yes, (self.W, "code started", 16, 15), (self.W, "code accepted", 16, 16), status="Merged", statuses=seen, merged_at="2027-03-16 14:00:00")
        self.assertEqual(self.at(merged, (16, "13:59"), (16, "14:00"), (16, "15:30")), [n.TESTER, n.AGENT, n.AGENT], "what is merged has been tested")
        for settings in ({**example.SETTINGS, "waiting_for_a_tester": {"statuses": []}}, {k: v for k, v in example.SETTINGS.items() if k != "waiting_for_a_tester"}):
            without = self.waiting(yes, status="Testing", statuses=seen, settings=settings)
            self.assertEqual((self.ticket("9G1", without)["now"], self.ticket("9G1", without)["history"]["all"]["sums"][n.TESTER]), (n.UPDATE, 0), "an install that names no such status has no such reason")

    def wait(self, number, other, began, ended=None, code="9G1", **more):
        return {"wait_id": number, "waiting_ticket_code": code, "awaited_ticket_code": other, "began_at": f"2027-03-{began}:00", "ended_at": ended and f"2027-03-{ended}:00", "agent": "ada", **more}

    def test_waiting_for_another_ticket(self):
        """From the command until the first of these that is known: the other command, the merge of one of the two, the end of its day, a copy that saw it finished."""
        n = self.program

        def spans(waits, statuses=(), status="In work", merged=None, own=None):
            of = self.waiting((self.W, "code started", 14, 12), waits=waits, statuses=[("page-41", said, at) for said, at in statuses], others=[example.ticket(41, "9G2", "The other one", status, "1.4", "Ada", "2027-03-01 15:00:00", merged_at=merged)],
                              **({"merged_at": own, "status": "Merged"} if own else {}))
            stamp = lambda m: datetime.fromtimestamp(m * 60, timezone.utc).strftime("%d %H:%M")      # noqa: E731
            t = self.ticket("9G1", of)
            return [f"{stamp(a)} to {stamp(b)}" for what, _, a, b in t["history"]["pieces"] if what == n.ANOTHER], t["waits_for"], t["now"]
        one, open_now, over = [self.wait(1, "9G2", "15 12:00")], (["9G2"], n.ANOTHER), ([], n.AGENT)
        for why, given, until, now in (
                ("it goes on", {}, "16 17:10", open_now), ("the command", {"waits": [self.wait(1, "9G2", "15 12:00", "15 13:00")]}, "15 13:00", over),
                ("the time of the merge", {"status": "Merged", "merged": "2027-03-15 14:00:00", "statuses": [("In work", "14 10:00"), ("Merged", "15 15:00")]}, "15 14:00", over),
                ("the day of the merge, and a copy that saw it", {"status": "Merged", "merged": "2027-03-15", "statuses": [("In work", "14 10:00"), ("Merged", "15 15:00")]}, "15 15:00", over),
                ("the day of the merge, and a copy a day later", {"status": "Merged", "merged": "2027-03-15", "statuses": [("In work", "14 10:00"), ("Merged", "16 15:00")]}, "16 04:00", over),
                ("the day of the merge alone", {"status": "Merged", "merged": "2027-03-15"}, "16 04:00", over),
                ("a status and no merge", {"status": "Merged", "statuses": [("In work", "14 10:00"), ("Merged", "15 16:00")]}, "15 16:00", over),
                ("it was finished once before", {"statuses": [("Merged", "14 10:00"), ("In work", "15 11:00")]}, "16 17:10", open_now),
                ("a day that has not come yet", {"merged": "2027-03-20"}, "16 17:10", open_now),
                ("the merge of the ticket that waits", {"own": "2027-03-16 12:00:00"}, "16 12:00", ([], None))):
            with self.subTest(why):
                self.assertEqual(spans(**{"waits": one, **given}), ([f"15 12:00 to {until}"], *now))
        self.assertEqual(spans(one, status="Merged", merged="2027-03-14"), ([], *over), "it was finished before that, so nothing waited")
        self.assertEqual(spans([self.wait(1, "9G2", "15 12:00", withdrawn_reason="wrong")]), ([], *over))
        self.assertEqual(spans([self.wait(1, "9X9", "15 12:00")]), (["15 12:00 to 16 17:10"], ["9X9"], n.ANOTHER), "a code that is gone from the tracker")
        self.assertEqual(spans([self.wait(1, "9G2", "16 17:30")]), ([], *over), "nothing is known after the newest copy")
        goes_on = self.waiting((self.W, "code accepted", 14, 12), (self.W, "code started", 16, 15), (self.W, "code accepted", 16, 16), waits=one, status="Merged", merged_at="2027-03-16 12:00:00",
                               others=[example.ticket(41, "9G2", "The other one", "In work", "1.4", "Ada", "2027-03-01 15:00:00")])
        self.assertEqual(self.at(goes_on, (16, "11:59"), (16, "12:00"), (16, "15:30")), [n.ANOTHER, n.AGENT, n.AGENT], "what comes after its merge waits for nothing")
        dropped = self.waiting((self.W, "code started", 14, 12), waits=one, others=[example.ticket(41, "9G2", "Dropped: the other one", "To do", "1.4", "Ada", "2027-03-01 15:00:00")])
        self.assertEqual(self.ticket("9G1", dropped)["waits_for"], ["9G2"], "nobody has said that it needn't wait")

    def test_which_reason_comes_first(self):
        """All of them hold at once, and then one after the other falls away."""
        n = self.program
        of = self.waiting((self.W, "code accepted", 14, 12), status="Testing", statuses=[("page-40", "Testing", "14 14:00"), ("page-40", "In work", "15 16:00")], waits=[self.wait(1, "8F1", "14 14:00", "15 14:00")],
                          work=[example.work(self.A, "e2", None, "2027-03-15 10:00:00", "2027-03-15 11:00:00")])
        self.assertEqual(self.at(of, (14, "13:00"), (14, "14:00"), (15, "10:30"), (15, "13:59"), (15, "14:00"), (15, "16:00")), [n.UPDATE, n.ANOTHER, 3, n.ANOTHER, n.TESTER, n.UPDATE])

    def test_two_waits_at_once_on_the_graph(self):
        of = self.waiting((self.W, "code started", 14, 12), waits=[self.wait(1, "8F1", "15 12:00", "15 13:00"), self.wait(2, "7B31", "15 12:30"), self.wait(3, "8F1", "16 12:00"), self.wait(4, "9G1", "15 12:00", code="8B2")])
        found = self.numbers(day(15), of)["in_flight"]
        minute = lambda hour: self.program.minute_of_time(f"2027-03-15 {hour}:00") - found["first"]      # noqa: E731
        by_code = {t["code"]: t.get("waits_for") for t in found["tasks"]}
        self.assertEqual(by_code.pop("9G1"), [["8F1", minute("12:00"), minute("13:00")]], "7B31 was merged before that, so nothing waited for it")
        self.assertEqual({t["code"] for t in self.numbers(MONTH, of)["in_flight"]["tasks"] if "waits_for" in t}, {"9G1"}, "only where there is one")
        today = self.numbers(day(16), of)
        [task] = [t for t in today["in_flight"]["tasks"] if t["code"] == "9G1"]
        noon = self.program.minute_of_time("2027-03-16 12:00:00") - today["in_flight"]["first"]
        self.assertEqual((task["waits_for"], [r["waits_for"] for r in today["in_progress"]["list"] if r["code"] == "9G1"]), ([["8F1", noon, today["in_flight"]["moments"]]], [["8F1"]]))

    def test_who_goes_on_with_a_finished_ticket_is_not_free(self):
        """9G1 was finished on March 14, and a helper of Ada's works on it on March 16 until now. The ticket's own minutes end where they did."""
        yes = (self.W, "code accepted", 14, 12)
        plain, of = (self.waiting(yes, status="Merged", merged_at="2027-03-14 13:00:00", work=[example.work(self.A, "e2", None, "2027-03-16 16:00:00", "2027-03-16 17:10:00")][:n]) for n in (0, 1))
        self.assertEqual(self.numbers(of=of)["in_progress"]["working"].get("ben"), ["9G1"])
        self.assertNotIn("9G1", (self.numbers(of=plain)["in_progress"]["working"].get("ben") or ()), "the control")
        self.assertEqual(self.ticket("9G1", of)["history"]["pieces"], self.ticket("9G1", plain)["history"]["pieces"])
        old = self.waiting(yes, status="Merged", merged_at="2027-02-10 13:00:00", sql=["DELETE FROM steps"], work=[example.work(self.A, "e2", None, "2027-03-16 16:00:00", "2027-03-16 17:10:00")])
        self.assertEqual(self.numbers(of=old)["in_progress"]["working"].get("ben"), ["9G1"], "also where the ticket has no minute of its own")

    def test_who_was_on_what(self):
        """By whose folder it was: Ada's helper on March 15 from 10 to 11, a test of Ben's folder from 11 to 12, and at the end only Ben's helper."""
        work = [example.work(self.W, "e2", None, "2027-03-15 10:00:00", "2027-03-15 11:00:00"), example.work(self.A, "e3", "technical-expert", "2027-03-16 17:00:00", "2027-03-16 17:10:00"),
                example.work("ben/no-ticket", "e4", None, "2027-03-16 17:09:00", "2027-03-16 17:10:00"), example.work("nobody/x", "e5", None, "2027-03-16 17:05:00", "2027-03-16 17:10:00")]
        of = self.waiting((self.W, "code started", 14, 12), work=work, folders=(self.W, self.A, "nobody/x"), runs=[example.run(80, self.A, "unit tests", "2027-03-15 10:30:00", "2027-03-15 11:00:00", "2027-03-15 12:00:00", "ada", 0)])
        for chosen in ({}, {"versions": ["1.2"]}, {"agents": ["cy"]}):
            found = self.numbers(day(15), of, **chosen)["in_flight"]
            minute = lambda hour: self.program.minute_of_time(f"2027-03-15 {hour}:00") - found["first"]      # noqa: E731
            on = {agent: {key: spans for key, *spans in tasks} for agent, tasks in found["working"].items()}
            self.assertEqual((on["ada"]["9G1"], on["ben"]["9G1"]), ([minute("10:00"), minute("11:00")], [minute("11:00"), minute("12:00")]), "the wait for a place is no work, and no filter hides it")
            now = self.numbers(of=of, **chosen)["in_progress"]["working"]
            self.assertEqual({agent: [key if key == "9G1" else key[0] for key in keys] for agent, keys in now.items()}, {"ben": ["9G1", "~"]})
        everything = self.numbers(MONTH, of)
        last = everything["in_flight"]["moments"] - 1
        self.assertEqual({agent: [key for key, *spans in tasks if any(a <= last < b for a, b in zip(spans[::2], spans[1::2]))] for agent, tasks in everything["in_flight"]["working"].items()
                          if any(spans[-1] > last for _, *spans in tasks)}, everything["in_progress"]["working"], "the last moment of the graph and the rows of today say the same")

    def test_two_helpers_at_once(self):
        """The one who began later is done first, and Ada is on it until the other one is done, too."""
        of = self.waiting(work=[example.work(self.W, who, None, f"2027-03-15 {a}:00", f"2027-03-15 {b}:00") for who, a, b in (("e2", "10:00", "12:00"), ("e3", "10:30", "11:00"), ("e4", "12:00", "12:30"))])
        found = self.numbers(day(15), of)["in_flight"]
        first = self.program.minute_of_time("2027-03-15 10:00:00") - found["first"]
        self.assertEqual(found["working"]["ada"], [["9G1", first, first + 150]], "and without a gap where one follows on another")
        self.assertNotIn("worked_by", self.ticket("9G1", of), "it has a calculation and an answer of its own")

    def test_a_ticket_that_waits_is_not_worked_on(self):
        """9G1 began last and waits for an agent until the end. 8B2 began a day before it and was built until five minutes before the end. The newest work comes first in the
        second graph, and waiting is none."""
        of = self.waiting((self.W, "code started", 14, 12), work=[example.work("ben/names", who, None, f"2027-03-{a}:00", f"2027-03-{b}:00") for who, a, b in (("b7", "13 12:00", "13 13:00"), ("b8", "16 16:00", "16 17:05"))],
                          sql=["INSERT INTO assignment_tickets (assignment, ticket_code) VALUES ('ben/names', '8B2')"])
        self.assertEqual([t["code"] for t in self.numbers(MONTH, of)["in_flight"]["tasks"] if t["code"] in ("9G1", "8B2")], ["8B2", "9G1"])


class Together(Case):
    def test_the_bars_the_parts_and_the_rows_behind_make_the_total(self):
        tried = 0
        for span in SPANS:
            for chosen in FILTERS:
                for name, x in self.numbers(span, **chosen).items():
                    if not isinstance(x, dict) or "bars" not in x:
                        continue
                    for part in (None, *(p["name"] for p in x["parts"])):
                        with self.subTest(f"{name} {part} {span[0]} {chosen}"):
                            one = x if part is None else next(p for p in x["parts"] if p["name"] == part)
                            bars = [b for b in one["bars"] if b is not None]
                            self.assertEqual(one["total"] or 0, sum(bars))
                            self.assertEqual(one["total"] is None, not bars, "not recorded, and nothing")
                            behind = self.of.behind(name, part, *span, self.program.Chosen(**chosen))
                            rows = [*behind["with_ticket"], *behind["without_ticket"]]
                            self.assertEqual(sum(r["value"] for r in rows), one["total"] or 0)
                            tried += bool(one["total"])
                    if x["parts"]:
                        self.assertEqual(sum(p["total"] or 0 for p in x["parts"]), x["total"] or 0, name)
        self.assertGreater(tried, 500, "so few of them were more than nothing that this says little")

    def test_a_day_at_a_time_makes_the_month(self):
        days = [MONTH[0] + timedelta(days=n) for n in range(30)]
        month, each = self.numbers(), [self.numbers((d, d)) for d in days]
        for name, x in month.items():
            if isinstance(x, dict) and "bars" in x:
                self.assertEqual(sum(d[name]["total"] or 0 for d in each), x["total"], name)

    def test_bars_of_a_week_from_sixty_days_on(self):
        long, short = (MARCH_16 - timedelta(days=59), MARCH_16), (MARCH_16 - timedelta(days=58), MARCH_16)
        a, b = (self.of.answer(*s, self.program.Chosen()) for s in (long, short))
        self.assertEqual((len(a["bars"]), len(b["bars"])), (9, 59))
        self.assertEqual(sum(x or 0 for x in a["numbers"]["running"]["bars"]), sum(x or 0 for x in b["numbers"]["running"]["bars"]))

    def test_nothing_says_more_than_it_may(self):
        """A person's own words go out with one ticket, when somebody opens it, and in no other answer."""
        words = "dark at night"
        said = repr([self.of.start(), self.numbers(ALL), self.of.behind("time", None, *ALL, self.program.Chosen())])
        self.assertNotIn(words, said)
        self.assertIn(words, repr(self.ticket("7F3")))


# One line of the program, what stands there instead, and the test that has to fail then.
PLANTED = [
    ('return n if what in FILLED_IN or self.midnights[n] == text else n + 1', 'return n', "ByHand.test_the_month"),
    ('lo, hi = max(lo, first), min(hi, last)\n        if source', 'if source', "ByHand.test_the_month"),
    ('if last is None or last[1]:', 'if last is None:', "ByHand.test_a_run_counts_as_repeated_only_after_a_red_one_that_was_over"),
    ('before = [o for o in others if o[0] <= joined]', 'before = [*others]', "ByHand.test_a_run_counts_as_repeated_only_after_a_red_one_that_was_over"),
    ('if said == "no result" or', 'if', "ByHand.test_the_month"),
    ('if turns and then < len(turns[0]) and turns[0][then] < night:', 'if False:', "ByHand.test_a_step_that_begins_while_somebody_works"),
    ('elif r["step"] == "tests ready" and', 'elif False and', "ByHand.test_the_month"),
    ('subject != ps.SECURITY or r["step"] == "plan accepted"', 'subject != ps.SECURITY', "ByHand.test_a_step_that_begins_while_somebody_works"),
    ('if (step := ps.CALLED.get(step)) and', 'if step in ps.KNOWN and', "WhatNobodyKnows.test_what_was_saved_under_the_old_names_gives_the_same_answers"),
    ('.get(ps.side_of(role), kind)', '.get(role, kind)', "WhatNobodyKnows.test_what_was_saved_under_the_old_names_gives_the_same_answers"),
    ('            k = day << 40 | key << 8 | step', '            k = day << 40 | key << 8 | 1', "ByHand.test_the_month"),
    ('phase in s["planted_mistakes"] or names(phase) in planted', 'False', "ByHand.test_shares_middles_and_averages"),
    ('timedelta(hours=1)).strftime(ps.STAMP)) if seen else self.until', 'timedelta(hours=1)).strftime(ps.STAMP)) if seen else q["asked_at"]', "ByHand.test_the_month"),
    ('timedelta(hours=1)).strftime(ps.STAMP)) if seen else', 'timedelta(hours=1)).strftime(ps.STAMP)) if None else', "WhatNobodyKnows.test_an_open_question_whose_list_nobody_could_read_any_more"),
    ('seconds(q["asked_at"], min(end, q["known_until"]))', 'seconds(q["asked_at"], end)', "WhatNobodyKnows.test_an_open_question_whose_list_nobody_could_read_any_more"),
    ('minute(self.waited_until(x))', 'minute(x["wait_ended_at"] or self.until)', "WhatNobodyKnows.test_an_open_question_whose_list_nobody_could_read_any_more"),
    ('min(self.until, self.copied.get("working_times", self.until))', 'self.until', "WhatNobodyKnows.test_a_minute_after_the_hours_have_stopped_coming"),
    ('self.borrowed[codes] = [', 'self.work_steps[work] = self.borrowed[codes] = [', "WhatNobodyKnows.test_steps_that_another_folder_only_borrowed"),
    ('if began[:16] != minute:', 'if began[:13] != minute[:13]:', "WhatNobodyKnows.test_a_zone_whose_midnight_is_at_half_past"),
    ('if green and not last[4]:', 'if green:', "WhatNobodyKnows.test_the_repeats_against_the_plain_definition"),
    ('last = max(before, key=lambda o: o[0])', 'last = before[-1]', "WhatNobodyKnows.test_the_repeats_against_the_plain_definition"),
    ('if r["found_by"] in FINDERS else None', '', "WhatNobodyKnows.test_a_finder_nobody_knows"),
    ('(date.fromisoformat(text) - self.days[0]).days, len(self.days))', '(date.fromisoformat(text) - self.days[0]).days, len(self.days) - 1)', "WhatNobodyKnows.test_a_day_that_has_not_come_yet"),
    ('r[f] if r[f] and self.index(r[f]) < len(self.days) else None for f in ("server', 'r[f] for f in ("server', "WhatNobodyKnows.test_a_day_that_has_not_come_yet"),
    ('text if text and self.index(text) < len(self.days) else None', 'text', "WhatNobodyKnows.test_a_day_that_has_not_come_yet"),
    ('return bool(self.if_it_came(merged_at)) or', 'return bool(merged_at) or', "InProgress.test_which_tickets"),
    ('return bool(self.if_it_came(merged_at)) or status in self.settings["finished_statuses"]', 'return bool(self.if_it_came(merged_at))', "InProgress.test_which_tickets"),
    ('at_work.keys() & self.counted.keys()', 'at_work.keys() & self.tickets.keys()', "InProgress.test_which_tickets"),
    ('(self.first_work, self.first_work_of_ticket)):', '({}, self.first_work_of_ticket)):', "InProgress.test_which_tickets"),
    ('self.in_progress.sort(key=lambda x: x[1]["last_at"], reverse=True)', '', "InProgress.test_which_tickets"),
    ('if k not in ("review", "attack")]', ']', "ByHand.test_what_all_hours_went_into"),
    ('"other": ("running", [k for k in KINDS_OF_TESTS if k not in ("e2e", "unit")])', '"other": ("running", ["other"])', "ByHand.test_what_all_hours_went_into"),
    ('        there = [p for p in parts if p["total"] is not None]\n        before = [p["before"] for p in there]', '        there = [p for p in parts if p["total"] is not None]\n        before = [p["before"] for p in parts]', "ByHand.test_what_all_hours_went_into"),
    ('{n: own[n] or "" for n, kind in kinds.items() if kind == "other"}', '{n: own[n] or "" for n, kind in kinds.items()}', "ByHand.test_the_month"),
    ('"waiting_others": "runs_others", "running_others": "runs_others"}', '}', "ByHand.test_behind_one_of_the_other_checks"),
    ('[self.key(agent, (code,)) for agent in at_work[code]]', '[self.tickets[code]["key"]]', "InProgress.test_the_filters_and_the_days"),
    ('            except Exception as e:\n                (self', '            except KeyError as e:\n                (self', "InProgress.test_a_ticket_that_cannot_be_worked_out"),
    ('or x["joined_queue_at"] or x["ended_at"] or "~")', 'or x["joined_queue_at"] or "~")', "InProgress.test_a_run_of_which_only_the_end_is_known"),
    ('(self.until if x["started_at"] and not x["found_gone_at"] else', '(self.until if not x["found_gone_at"] else', "InProgress.test_when_something_last_happened"),
    ('"step": saved[-1][2]', '"step": saved[0][2]', "InProgress.test_what_a_row_says"),
    ('][-1:] for own in steps.values()]', '] for own in steps.values()]', "InProgress.test_what_a_row_says"),
    ('+ (x["branch_test_lines_added"] or 0)', '', "InProgress.test_what_a_row_says"),
    ('for w in worked_in for c in self.tickets_of[w]} - {code}', 'for w in works for c in self.tickets_of[w]} - {code}', "InProgress.test_what_a_row_says"),
    ('saved[0][2] in ps.STARTS or', 'saved[0][2] or', "InProgress.test_a_start_that_nobody_recorded"),
    ('saved[0][0] == begun and', '', "InProgress.test_a_start_that_nobody_recorded"),
    ('or asked and asked > self.recorded_from())', ')', "InProgress.test_a_start_that_nobody_recorded"),
    ('there = first is not None and max(lo, first) <= min(hi, last)', 'there = True', "WhatNobodyKnows.test_times_to_the_merge_before_anything_was_recorded"),
    ('of = [self.first["live"]] if live else', 'of =', "WhatNobodyKnows.test_times_to_the_merge_before_anything_was_recorded"),
    ('max(self.first["releases"], self.first["tickets"])', 'self.first["releases"]', "WhatNobodyKnows.test_what_went_live_is_a_ticket_and_a_release"),
    ('if whole else max(0, min(written)) if written else None', '', "WhatNobodyKnows.test_finished_tasks_none_of_which_has_a_day"),
    ('max(0, min(written)) if written else None', 'None', "WhatNobodyKnows.test_fixed_bugs_some_of_which_have_no_day"),
    ('None not in of and max(of) <= 2 * lo', 'first <= 2 * lo', "WhatNobodyKnows.test_finished_tasks_none_of_which_has_a_day"),
    ('self.first["tokens"], self.first["finished_tasks"]', 'self.first["tokens"], self.first["tickets"]', "WhatNobodyKnows.test_finished_tasks_none_of_which_has_a_day"),
    ('elif part == "writing tests" or part == "tests" and name.endswith("_by_step"):', 'elif False:', "WhatNobodyKnows.test_a_kind_of_step_that_nobody_has_recorded_yet"),
    ('if found["total"] is not None and name not in ("mistakes", "standstill"):', 'if False:', "WhatNobodyKnows.test_a_kind_of_step_that_nobody_has_recorded_yet"),
    ('rank = kind == LINES_OF_CODE[0], at', 'rank = True, at', "TheEnd.test_a_document_or_a_test_that_came_later"),
    ('+ 30) // 60', ') // 3600', "AtTheSameTime.test_one_after_the_other_in_the_same_hour"),
    ('change[x >> 24 & 0x7FF] -= 1', 'change[min(x >> 24 & 0x7FF, len(change) - 2) + 1] -= 1', "AtTheSameTime.test_the_sum_is_the_agentic_time"),
    ('if end == night:\n                        self.together', 'if True:\n                        self.together', "AtTheSameTime.test_over_midnight_and_a_step_and_the_night_the_clocks_change"),
    ('here.count(n)', '1', "AtTheSameTime.test_beside_each_other"),
    ('last.append(merged)', 'pass', "TheEnd.test_the_wait_for_the_merge"),
    ('over = over or max(last, default=None)', 'over = over or merged if merged and len(merged) == 19 else max(last, default=None)', "TheEnd.test_a_repair_after_the_merge"),
    ('if step in ps.FINDINGS and findings != 0:', 'if step in ps.FINDINGS and findings:', "WhatNobodyKnows.test_a_no_that_does_not_say_how_many"),
    ('for name, those in (("mistakes", unnumbered), ("found_after", unnamed)):', 'for name, those in (("mistakes", lambda a, b: []), ("found_after", unnamed)):', "WhatNobodyKnows.test_a_no_that_does_not_say_how_many"),
    ('for name, those in (("mistakes", unnumbered), ("found_after", unnamed)):', 'for name, those in (("mistakes", unnumbered), ("found_after", lambda a, b: [])):', "WhatNobodyKnows.test_bugs_without_a_finder_in_the_days_before"),
    ('by["without_a_number" if x["findings"] is None else', 'by["expert" if x["findings"] is None else', "WhatNobodyKnows.test_a_no_that_does_not_say_how_many"),
    ('first is not None and minute(first) < end', 'True', "WhatNobodyKnows.test_nobody_was_asked_only_since_questions_were_recorded"),
    ('and max(start, recorded) < minute(first) else', 'and False else', "WhatNobodyKnows.test_nobody_was_asked_only_since_questions_were_recorded"),
    ('("results", self.first_time["test_results"])', '("results", self.first_time["test_runs"])', "WhatNobodyKnows.test_mistakes_that_tests_found_only_since_results_were_recorded"),
    ('"releases", "store_releases",', '"releases",', "WhatNobodyKnows.test_since_when_versions_in_the_stores_are_recorded"),
    ('if not dropped.search(t["name"] or "")', '', "WhatNobodyKnows.test_dropped_tickets"),
    ('if code not in self.counted:', 'if False:', "WhatNobodyKnows.test_dropped_tickets"),
    ('for code, t in self.counted.items() if asked_by(n, t) and', 'for code, t in self.tickets.items() if asked_by(n, t) and', "WhatNobodyKnows.test_dropped_tickets"),
    ('unknown = sum(1 for t in self.counted.values()', 'unknown = sum(1 for t in self.tickets.values()', "WhatNobodyKnows.test_dropped_tickets"),
    ('"before": None if before is None or unknown(lo - 1) else len(before),', '"before": None if before is None else len(before),', "WhatNobodyKnows.test_bugs_that_were_fixed_on_a_day_nobody_wrote_down"),
    ('return 0 if n == len(self.days) - 1 else sum(', 'return sum(', "WhatNobodyKnows.test_bugs_that_were_fixed_on_a_day_nobody_wrote_down"),
    ('name = "by_tests" if part == "tests" else "by_review"', 'name = "by_tests"', "WhatNobodyKnows.test_mistakes_whose_parts_began_on_different_days"),
    ('return max(filter', 'return min(filter', "OneTicket.test_before_it_was_recorded"),
    ('8 if a < recorded else', '', "OneTicket.test_before_it_was_recorded"),
    ('self.page_of.get(code.upper())', 'self.page_of.get(code)', "OneTicket.test_a_code_that_is_words"),
    ('self.page_of.setdefault(r["code"].upper(), ', 'self.page_of.setdefault(r["code"], ', "OneTicket.test_a_code_that_is_words"),
    ('if codes else self.tickets_of.get(work)\n            for c in', 'if codes else ()\n            for c in', "OneTicket.test_its_lines_are_those_that_name_it_and_those_of_its_work"),
    ('own["deleted"] += removed or 0', 'own["deleted"] = removed or 0', "OneTicket.test_its_lines_are_those_that_name_it_and_those_of_its_work"),
    ('own["documents"] += added or 0', 'own["documents"] = added or 0', "OneTicket.test_its_lines_are_those_that_name_it_and_those_of_its_work"),
    ('for code in codes for other in', 'for code in codes[:1] for other in', "WhatNobodyKnows.test_the_steps_of_both_tickets_of_a_folder"),
    ('*(b << STATUS_BITS for _, _, b in pieces[-1:])', '*(a << STATUS_BITS for _, a, _ in pieces[-1:])', "InFlight.test_every_moment_against_the_ticket_itself"),
    ('or edges[0] >> STATUS_BITS >= end)', 'or edges[0] >> STATUS_BITS >= end - 1)', "InFlight.test_what_only_touches_the_chosen_day"),
    ('edges[-1] >> STATUS_BITS <= first or', 'edges[-1] >> STATUS_BITS <= first + 1 or', "InFlight.test_what_only_touches_the_chosen_day"),
    ('if end == now and code:', 'if end == now and (code or row.setdefault("now", IDLE)):', "InFlight.test_an_errand_between_the_last_two_moments"),
    ('first_of[code] = min(at, first_of.get(code, "~"))', 'first_of[code] = max(at, first_of.get(code, ""))', "WhatNobodyKnows.test_the_first_day_of_a_version_and_of_a_task"),
    ('self.first_commit[c] = min(at, self.first_commit.get(c, "~"))', 'self.first_commit[c] = max(at, self.first_commit.get(c, ""))', "WhatNobodyKnows.test_the_first_day_of_a_version_and_of_a_task"),
    ('for first in (self.first_step_of_ticket, self.first_work_of_ticket, self.first_commit)', 'for first in (self.first_work_of_ticket, self.first_commit)', "WhatNobodyKnows.test_the_first_day_of_a_version_and_of_a_task"),
    ('for first in (self.first_step_of_ticket, self.first_work_of_ticket, self.first_commit)', 'for first in (self.first_step_of_ticket, self.first_commit)', "WhatNobodyKnows.test_the_first_day_of_a_version_and_of_a_task"),
    ('for first in (self.first_step_of_ticket, self.first_work_of_ticket, self.first_commit)', 'for first in (self.first_step_of_ticket, self.first_work_of_ticket)', "WhatNobodyKnows.test_the_first_day_of_a_version_and_of_a_task"),
    ('begun, used = self.first_step_of_ticket, self.used', 'begun, used = self.first_work_of_ticket, self.used', "WhatNobodyKnows.test_the_first_day_of_a_version_and_of_a_task"),
    ('[w for w in works if steps[w] or w in with_hours]', '[w for w in works if steps[w]]', "OneTicket.test_a_folder_with_hours_alone_worked_on_it_too"),
    ('elif kind == DOCUMENTS:', 'else:', "OneTicket.test_its_lines_are_those_that_name_it_and_those_of_its_work"),
    ('works = self.tickets.get(code) or {}, self.settings, self.work_of_ticket.get(code, [])', 'works = self.tickets.get(code) or {}, self.settings, [w for w, codes in self.tickets_of.items() if code in codes]',
     "OneTicket.test_one_ticket_never_goes_over_what_belongs_to_the_others"),
    ('others = {other for code in codes for other in self.work_of_ticket[code]}', 'others = {o for o, its in self.tickets_of.items() if {*codes} & {*its}}',
     "OneTicket.test_one_ticket_never_goes_over_what_belongs_to_the_others"),
    ('self.saved_of_ticket.get(one, 0) + 1', '1', "OneTicket.test_every_mistake_that_a_test_found_counts_for_each_ticket_of_its_work"),
    ('used = [x for w in works for x in db.tokens_of(w)]', 'used = [x for w in works for x in db.tokens_of(w)] + [x for x in db.all_rows("landed_lines") if None]',
     "OneTicket.test_one_ticket_never_goes_over_what_belongs_to_the_others"),
    ('min(kinds, default=reason)', 'max(kinds, default=reason)', "OneTicket.test_whose_minutes"),
    ('and m["seen"][2] > old[2]:', 'and m["seen"][2] != old[2]:', "Machines.test_what_a_look_says"),
    ('if r["not_measured_because"]:', 'if False:', "Machines.test_what_a_look_says"),
    ('if v is not None and (here[i] is None or v > here[i]):', 'if v is not None:', "Machines.test_fewer_points_keep_the_highest"),
    ('every + 1)\n        first = end - 1 - (count - 1) * every', 'every + 1)\n        first = begin', "InFlight.test_every_moment_against_the_ticket_itself"),
    ('edges[-1] >> STATUS_BITS <= first or', 'edges[1] >> STATUS_BITS <= first or', "InFlight.test_every_moment_against_the_ticket_itself"),
    ('STATUS_BITS = 5', 'STATUS_BITS = 4', "InFlight.test_every_moment_against_the_ticket_itself"),
    ('[row["sums"].get(i, 0) for i in', '[row["sums"].get(i) for i in', "InFlight.test_the_errands"),
    ('or edges[0] >> STATUS_BITS >= end)', 'or edges[-1] >> STATUS_BITS >= end)', "InFlight.test_every_moment_against_the_ticket_itself"),
    ('if what in UNDER_WAY]) if history', 'if what in {*UNDER_WAY, 11}]) if history', "InFlight.test_every_moment_against_the_ticket_itself"),
    ('min(count, -((first - minute) // every))', 'min(count, (minute - first) // every)', "InFlight.test_every_moment_against_the_ticket_itself"),
    ('whys = [(0, why)] if over else self._why_idle(steps, merged)', 'whys = [(0, why)]', "WhyItLiesStill.test_one_reason_after_the_other"),
    ('if what == "accepted" or what == "ready" and subject in ps.PIECES:', 'if what in ("accepted", "ready"):', "WhyItLiesStill.test_the_clocks_of_the_steps_say_the_same"),
    ('elif (subject, what) == ("plan", "accepted") and accepted:', 'elif False:', "WhyItLiesStill.test_its_update_only_when_nothing_else_of_it_is_open"),
    ('UPDATE if accepted and not going_on and', 'UPDATE if accepted and', "WhyItLiesStill.test_its_update_only_when_nothing_else_of_it_is_open"),
    ('going_on.discard((folder, subject))', 'going_on -= {x for x in going_on if x[1] == subject}', "WhyItLiesStill.test_a_step_that_is_over_in_one_folder_goes_on_in_the_other"),
    ('own[-1] = max(b, own[-1])', 'own[-1] = b', "WhyItLiesStill.test_two_helpers_at_once"),
    ('busy = b if what not in LIES_STILL else busy', 'busy = b if what != IDLE else busy', "WhyItLiesStill.test_a_ticket_that_waits_is_not_worked_on"),
    ('if k != "worked_by"}', '}', "WhyItLiesStill.test_two_helpers_at_once"),
    ('and not landed else AGENT', 'else AGENT', "WhyItLiesStill.test_after_the_merge_nothing_waits_for_an_update"),
    ('own = worked.setdefault(agent, []) if agent in s["agents"] else []', 'own = worked.setdefault(agent, [])', "WhyItLiesStill.test_who_was_on_what"),
    ('minute(x["started_at"] or stop), 0, None))', 'minute(x["started_at"] or stop), 0, x["assignment"]))', "WhyItLiesStill.test_who_was_on_what"),
    ('last = minute_of_time(self.worked_until()) - 1', 'last = minute_of_time(self.worked_until()) - 6', "WhyItLiesStill.test_who_was_on_what"),
    ('*(m for m, _ in whys), *(m for h', '*(m for h', "WhyItLiesStill.test_one_reason_after_the_other"),
    ('*(m for h in held for m in h[1:])) if edges', '*()) if edges', "WhyItLiesStill.test_waiting_for_another_ticket"),
    ('if status in testing and a < b]', 'if status in testing][-1:]', "WhyItLiesStill.test_waiting_for_a_tester"),
    ('min(b, minute(merged)) if merged else b)', 'b)', "WhyItLiesStill.test_waiting_for_a_tester"),
    ('(self.settings.get("waiting_for_a_tester") or {}).get("statuses", ())', '("Testing",)', "WhyItLiesStill.test_waiting_for_a_tester"),
    ('min(kinds, default=reason)', 'reason if reason == TESTER else min(kinds, default=reason)', "WhyItLiesStill.test_waiting_for_a_tester"),
    ('+ timedelta(days=1))\n            return min(filter', ')\n            return min(filter', "WhyItLiesStill.test_waiting_for_another_ticket"),
    ('if at >= since and status in', 'if status in', "WhyItLiesStill.test_waiting_for_another_ticket"),
    ('finished_at(other, begun), finished_at(code, begun))', 'finished_at(other, begun))', "WhyItLiesStill.test_waiting_for_another_ticket"),
    ('if begun < min(end, self.until):', 'if True:', "WhyItLiesStill.test_waiting_for_another_ticket"),
    ('in self.waits_of_ticket.get(code.upper(), ()) if goes_on]', 'in self.waits_of_ticket.get(code.upper(), ())]', "WhyItLiesStill.test_waiting_for_another_ticket"),
    ('next((what for what, c, d in held if c <= a < d), None) or', 'next((what for what, c, d in reversed(held) if c <= a < d), None) or', "WhyItLiesStill.test_which_reason_comes_first"),
    ('"waits_for": [w[:3] for w in self.waits_of_ticket.get(code, ())], ', '"waits_for": (), ', "WhyItLiesStill.test_two_waits_at_once_on_the_graph"),
    ('min(b, now, read), who, work) for k', 'min(b, end, read), who, work) for k', "WhyItLiesStill.test_who_goes_on_with_a_finished_ticket_is_not_free"),
    ('if pieces or worked or not over', 'if pieces or not over', "WhyItLiesStill.test_who_goes_on_with_a_finished_ticket_is_not_free"),
    ('            return None, worked\n', '            return None, {}\n', "WhyItLiesStill.test_who_goes_on_with_a_finished_ticket_is_not_free"),
    ('a <= first + (count - 1) * every:', 'a < first + (count - 1) * every:', "WhyItLiesStill.test_who_was_on_what"),
    ('if over and there:', 'if there and not over:', "InFlight.test_the_last_moment_is_what_is_in_progress"),
    ('elif not over and not there:', 'elif False:', "InFlight.test_the_last_moment_is_what_is_in_progress"),
    ('            try:\n                t = self._ticket(db, code)', '            if over:\n                continue\n            try:\n                t = self._ticket(db, code)', "InFlight.test_every_moment_against_the_ticket_itself"),
    ('*self.first_work, *self.tested}', '*self.first_work}', "InFlight.test_an_errand_of_tests_alone"),
    ('steps, runs, times, asked, None, over)', 'steps, runs, times, asked, None)', "InFlight.test_an_errand_of_tests_alone"),
    ('(("subagent_id", who, t) for who, t in sorted(self.without_a_folder.items()))', '()', "InFlight.test_the_errands"),
    ('self._in_flight([self.key(next(iter(row["agents"]), None), ())]', 'self._in_flight([self.key(None, ())]', "InFlight.test_the_filters_of_the_errands"),
    ('(("errand_id", n, None) for n in db.own_errands())', '()', "InFlight.test_what_an_agent_does_itself"),
    ('(("errand_id", n, None) for n in db.own_errands())', '(("errand_id", e["errand_id"], None) for e in db.errands())', "InFlight.test_a_line_is_the_name_of_an_errand"),
    ('said = db.errand_of(field, of)', 'said = db.errand_of(field, of) if field != "subagent_id" else None', "InFlight.test_a_line_is_the_name_of_an_errand"),
    ('said = db.errand_of(field, of)', 'said = db.errand_of(field, of) if field != "assignment" else None', "InFlight.test_a_line_is_the_name_of_an_errand"),
    ('else times[0]["agent"] or said and said["agent"]', 'else said and said["agent"]', "InFlight.test_a_helper_without_a_folder_has_an_agent"),
    ('else times[0]["agent"] or said and said["agent"]', 'else times[0]["agent"]', "InFlight.test_a_line_is_the_name_of_an_errand"),
    ('0, x.get("assignment") or x["agent"]))', '0, x.get("assignment")))', "InFlight.test_a_helper_without_a_folder_has_an_agent"),
    ('0, x.get("assignment") or x["agent"]))', '0, x["agent"] or x.get("assignment")))', "InFlight.test_a_helper_without_a_folder_has_an_agent"),
    ('forgotten = not said["ended_at"] and most <= self.until', 'forgotten = not said["ended_at"]', "InFlight.test_an_errand_without_an_end"),
    ('forgotten = not said["ended_at"] and most <= self.until', 'forgotten = most <= self.until', "InFlight.test_an_errand_without_an_end"),
    ('over = min(said["ended_at"] or most, self.until)', 'over = min(said["ended_at"] or "~", self.until)', "InFlight.test_an_errand_without_an_end"),
    ('over = min(said["ended_at"] or most, self.until)', 'over = min(said["ended_at"] or "~", most, self.until)', "InFlight.test_an_errand_without_an_end"),
    ('{agent: minutes} if minutes and agent in self.settings["agents"] else {}', '{}', "InFlight.test_what_an_agent_does_itself"),
    ('{agent: minutes} if minutes and agent in self.settings["agents"] else {}', '{agent: minutes}', "InFlight.test_what_an_agent_does_itself"),
    ('return ps.checked_line(text, {*self.settings["people"].values()})', 'return text', "InFlight.test_nothing_that_somebody_wrote"),
    ('f"~{begun}.{in_minute[begun]}"', 'f"~{begun}"', "InFlight.test_two_errands_in_one_minute"),
    ('[agent] if agent in s["agents"] else []', '[work] if agent in s["agents"] else []', "InFlight.test_nothing_that_somebody_wrote"),
    ('"errand": f"~{begun}.{in_minute[begun]}"', '"errand": f"~{begun}.{in_minute[begun]}{times and times[0][\'subagent_id\']}"', "InFlight.test_nothing_that_somebody_wrote"),
    ('(self.not_drawn if over else self.not_worked_out).append', 'self.not_worked_out.append', "InFlight.test_one_that_cannot_be_worked_out"),
    ('minute_of_time(recorded or self.until)), min(', '0), min(', "InFlight.test_days_of_which_nothing_is_recorded"),
    ('min(minute_of_time(self.end_of(hi)), now)', 'min(minute_of_time(self.end_of(hi)), minute_of_time(self.until))', "InFlight.test_where_the_hours_have_stopped_coming"),
]


class Planted(unittest.TestCase):
    def test_every_mistake_is_found(self):
        source = (HERE / "dashboard_numbers.py").read_text(encoding="utf-8")
        for old, new, test in PLANTED:
            with self.subTest(old):
                self.assertEqual(source.count(old), 1, "this line isn't there once any more, so this mistake proves nothing: write it anew")
                program = types.ModuleType("dashboard_numbers")
                program.__file__ = str(HERE / "dashboard_numbers.py")
                try:
                    exec(compile(source.replace(old, new), "planted", "exec"), program.__dict__)
                except SyntaxError as e:
                    self.fail(f"the mistake is no program, so it proves nothing: {e}")
                kind, name = test.split(".")
                tried = type(kind, (globals()[kind],), {"program": program})
                suite = unittest.TestSuite([tried(name)])
                result = unittest.TestResult()
                suite.run(result)
                self.assertEqual(result.testsRun, 1, "the test did not run, so it found nothing")
                self.assertTrue(result.failures and not result.errors, f"not found by {test}: {result.errors[:1]}")


if __name__ == "__main__":
    unittest.main()

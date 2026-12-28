#!/usr/bin/env python3
"""Regression guard for availability.py and installation/check.

HERMETIC. Every case builds its own world in a tempfile.mkdtemp() it removes:
a host.json whose agents_root and claims_dir are inside it (FLEET_HOST_CONFIG),
an install root holding the skill's config.json (FLEET_CONTEXT_ROOT), an hours
table, an absences file, and agent homes whose `.claude` directories stand for
different callers (CLAUDE_CONFIG_DIR). tests/run-all.sh exports the repository's
fixture host config, whose claims_dir is a shared path; every run here overrides
it, and no case reads or writes the real claims directory.

THE CLOCK. `check` takes --at, so every verdict about hours, DST and absences is
judged at a fixed instant. `presence set` reads the real clock (it has no --at
on purpose: a mark is set now, by whoever waited), so the cases that set a mark
use hours that make the person WORKING at any real instant: all day every day, or
a window built around the real clock (`window_around_now`).

WHY THE DST CASES ARE BUILT THIS WAY. Each crosses a transition between the
instant judged and the `until` printed, in a northern zone (Europe/Berlin) and a
southern one (Australia/Sydney, whose clocks go back in April). A script that
took the offset in force at --at and applied it to the other side of the
transition prints an `until` one hour off, and only these cases see it. The
Chicago cases put a range boundary inside the skipped hour and inside the
repeated one, the two places where a wall time does not name exactly one
instant.

THE CONCURRENCY CASES. Two `presence set` calls at the same moment must leave
exactly one MARKED. The subprocess case launches several at once through the
real command line; its race window is small, so it can pass by luck on a script
without the lock. The in-process case is the one that cannot: it widens the
window between reading the mark and writing it (a sleep wrapped around
read_mark) so two unlocked setters both read "no mark", and it requires one
winner. Remove the lock and that case goes red every time.

A case that cannot reach its subject FAILS: each run asserts the exit code AND
the line, so a run that died before judging anything never reads as a pass.

Run: python3 .claude/skills/availability/availability.test.py [-k <name>]
"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(os.path.realpath(__file__)).parent
SCRIPT = HERE / "availability.py"
CHECK = HERE / "installation" / "check"
FLEET_ROOT = HERE.parents[2]
CLAIM = FLEET_ROOT / ".claude" / "skills" / "chat-transport" / "claim.py"
sys.path.insert(0, str(FLEET_ROOT / "lib"))
from fleetlib import _testkit  # noqa: E402

UTC = timezone.utc
SCRUB = _testkit.SCRUB
SUFFIX = " [default hours]"
# Invented ids whose second character is not 0, so no line of this file trips the
# leak gate's slack-id pattern; the example twins carry the realistic form.
ADA_ID = "slack:UEXAMPLEADA"
SRC = "slack:channel:CEXAMPLEOFF:1767000000.000100"
Q = "slack:channel:CEXAMPLEOFF:1767000000.000200"
HEADER = "| Person | Chat ids | Time zone | Days | Hours |\n|---|---|---|---|---|\n"
ROWS = {
    "Ada Example": (ADA_ID, "Europe/Berlin", "mon-fri", "09:00-17:30"),
    "Ben Example": ("-", "Australia/Sydney", "mon-fri", "09:00-17:00"),
    "Cy Example": ("", "America/Chicago", "sun-thu", "22:00-06:00"),
    "Dee Example": ("", "UTC", "mon-sun", "00:00-24:00"),
}
CHICAGO_WEEK = {"time_zone": "America/Chicago", "days": "mon-fri", "hours": "09:00-18:00"}


def window_around_now():
    """Hours that make anyone WORKING now: UTC, every day, from an hour ago to two
    hours ahead, and the instant that window ends (the `ends` a mark set now
    gets). Minutes, not seconds, so the run's own duration cannot cross an edge."""
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    start, end = now - timedelta(hours=1), now + timedelta(hours=2)
    return ({"time_zone": "UTC", "days": "mon-sun", "hours": f"{start:%H:%M}-{end:%H:%M}"},
            end.strftime("%Y-%m-%dT%H:%MZ"))


# The window an install with availability opens (INSTRUCTION.md step 4).
OPEN_WINDOW = {"days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"], "start": "00:00", "end": "23:59"}


def in_process(case, w, agent="scout"):
    """availability.py loaded as a module, with `w`'s environment as the process
    environment for the rest of the case (restored at cleanup): the seam for the
    cases that must patch a function or interleave two callers."""
    spec = importlib.util.spec_from_file_location("availability_under_test", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m  # dataclasses read their module from sys.modules
    case.addCleanup(sys.modules.pop, spec.name, None)
    spec.loader.exec_module(m)
    saved = dict(os.environ)
    case.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
    os.environ.clear()
    os.environ.update(w.env(agent))
    return m


class World:
    """One hermetic install and host. `run` executes the script as an agent."""

    def __init__(self, case, rows=None, default=None, writer="scribe"):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="availability-test-")))
        case.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for d in (self.tmp, *self.tmp.parents):
            if os.path.lexists(d / ".git"):
                case.fail(f"the temporary root {self.tmp} lies inside the git tree {d}")
        self.agents = self.tmp / "agents"
        self.claims = self.tmp / "claims"
        self.claims.mkdir(mode=0o700, parents=True)
        self.host = _testkit.write_json(self.tmp / "host.json", {
            "schema": 1, "agents_root": str(self.agents), "fleet_checkout": str(FLEET_ROOT),
            "claims_dir": str(self.claims)})
        self.install = _testkit.make_install(self.tmp / "install", self.manifest(OPEN_WINDOW))
        self.context = self.install / ".claude" / "skills" / "availability"
        self.hours = self.tmp / "kb" / "people" / "working-hours.md"
        self.absences = self.agents / writer / "state" / "availability" / "absences.json"
        self.writer = writer
        self.write_rows(ROWS if rows is None else rows)
        _testkit.write_json(self.absences, {"absences": []})
        self.write_config(default or CHICAGO_WEEK)

    @staticmethod
    def manifest(chase=None):
        """The test manifest: availability listed, with `chase` as its
        house_rules.blocker_chase when given (None leaves the fleet default)."""
        m = json.loads(json.dumps(_testkit.MINIMAL))
        m["skills"] = m["skills"] + ["availability"]
        if chase is not None:
            m["house_rules"] = {"blocker_chase": chase}
        return m

    def write_config(self, default, **over):
        cfg = {"hours": {"file": str(self.hours)},
               "absences": {"file": str(self.absences), "writer": self.writer},
               "default_hours": default,
               "announcements": {"address": "slack:channel:CEXAMPLETIMEOFF"}}
        cfg.update(over)
        _testkit.write_json(self.context / "config.json", cfg)

    def write_rows(self, rows, prose="# Working hours\n\nProse for people.\n\n"):
        self.hours.parent.mkdir(parents=True, exist_ok=True)
        body = "".join(f"| {p} | {i} | {z} | {d} | {h} |\n" for p, (i, z, d, h) in rows.items())
        self.hours.write_text(prose + HEADER + body + "\nMore prose.\n", encoding="utf-8")

    def env(self, agent):
        env = {k: v for k, v in os.environ.items() if k not in SCRUB}
        cfg = self.agents / agent / ".claude"
        cfg.mkdir(parents=True, exist_ok=True)
        env.update(FLEET_HOST_CONFIG=str(self.host), FLEET_CONTEXT_ROOT=str(self.install),
                   CLAUDE_CONFIG_DIR=str(cfg), HOME=str(self.tmp / "home"))
        return env

    def run(self, *args, agent="scout", script=SCRIPT, extra_env=None):
        env = dict(self.env(agent), **(extra_env or {}))
        p = subprocess.run([sys.executable, "-B", str(script), *args], capture_output=True, text=True,
                           env=env, cwd=self.tmp, timeout=120)
        return p.returncode, p.stdout.strip().splitlines(), p.stderr

    def popen(self, *args, agent):
        return subprocess.Popen([sys.executable, "-B", str(SCRIPT), *args], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, env=self.env(agent), cwd=self.tmp)

    def mark_path(self, key):
        return self.claims / "presence" / f"{key}.json"

    def entries(self):
        return json.loads(self.absences.read_text(encoding="utf-8"))["absences"]


class Case(unittest.TestCase):
    maxDiff = None

    def expect(self, got, code, line):
        """`got` is (exit, lines, stderr): exactly one line, equal to `line`."""
        rc, lines, err = got
        self.assertEqual((rc, lines), (code, [line]), f"stderr: {err}")

    def expect_start(self, got, code, start):
        rc, lines, err = got
        self.assertEqual(rc, code, f"lines {lines}, stderr {err}")
        self.assertTrue(lines and lines[0].startswith(start), f"lines {lines}, stderr {err}")
        return lines


class Worked(Case):
    """`worked` at a fixed clock (the module's seam), because it refuses a time long past."""

    def worked(self, person, start, until, rows=None, absences=(), now="2027-04-10T00:00+00:00"):
        w = World(self, rows=rows)
        _testkit.write_json(w.absences, {"absences": [
            {"id": f"a-{n}", "person": who, "kind": "sick", "from": a, "until": b, "source": SRC, "note": ""}
            for n, (who, a, b) in enumerate(absences)]})
        m = in_process(self, w)
        m.clock = lambda: datetime.fromisoformat(now)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = m.main(["worked", person, "--from", start, "--until", until])
        return code, out.getvalue().strip().splitlines()

    def test_a_night_and_a_weekend_are_left_out(self):
        # Friday 17:00 to Monday 10:00 in Berlin: half an hour on Friday, one hour on Monday.
        self.assertEqual(self.worked("Ada Example", "2027-04-02T15:00:30Z", "2027-04-05T08:00Z"),
                         (0, ["WORKED 2027-04-02T15:00:30Z until 2027-04-02T15:30Z", "WORKED 2027-04-05T07:00Z until 2027-04-05T08:00Z"]))
        self.assertEqual(self.worked("Ada Example", "2027-04-03T08:00Z", "2027-04-04T08:00Z"), (0, ["NONE"]))

    def test_each_side_of_a_clock_change_has_its_own_offset(self):
        # Clocks go forward on Sunday 2027-03-28: 09:00 is 08:00Z on Friday and 07:00Z on Monday.
        self.assertEqual(self.worked("Ada Example", "2027-03-26T00:00Z", "2027-03-30T00:00Z"),
                         (0, ["WORKED 2027-03-26T08:00Z until 2027-03-26T16:30Z", "WORKED 2027-03-29T07:00Z until 2027-03-29T15:30Z"]))

    def test_an_absence_is_cut_out_and_only_of_its_own_person(self):
        day = ("2027-04-05T00:00Z", "2027-04-06T00:00Z")
        two = [("Ada Example", "2027-04-05T09:00Z", "2027-04-05T10:00Z"), ("Ada Example", "2027-04-05T14:00Z", None)]
        self.assertEqual(self.worked("Ada Example", *day, absences=two),
                         (0, ["WORKED 2027-04-05T07:00Z until 2027-04-05T09:00Z", "WORKED 2027-04-05T10:00Z until 2027-04-05T14:00Z"]))
        self.assertEqual(self.worked("Ada Example", *day, absences=[("Ben Example", "2027-04-01T00:00Z", None)]),
                         (0, ["WORKED 2027-04-05T07:00Z until 2027-04-05T15:30Z"]))
        self.assertEqual(self.worked("Ada Example", *day, absences=[("Ada Example", "2027-04-01T00:00Z", None)]), (0, ["NONE"]))

    def test_a_person_on_the_default_hours_is_told_apart(self):
        code, lines = self.worked("Nobody Example", "2027-04-05T00:00Z", "2027-04-06T00:00Z")
        self.assertEqual((code, lines), (0, ["WORKED 2027-04-05T14:00Z until 2027-04-05T23:00Z" + SUFFIX]))

    def test_a_time_that_cannot_be_judged_is_no_verdict(self):
        code, lines = self.worked("Ada Example", "2027-03-10T00:00Z", "2027-04-06T00:00Z")
        self.assertEqual(code, 3)
        self.assertIn("more than 30 days ago", lines[0])
        self.assertEqual(self.worked("Ada Example", "2027-03-12T00:00Z", "2027-03-12T01:00Z"), (0, ["NONE"]), "the control: 29 days")
        for bad in (("2027-04-05T00:00Z", "2027-04-05T00:00Z"), ("2027-04-05", "2027-04-06T00:00Z")):
            self.assertEqual(self.worked("Ada Example", *bad)[0], 2)


class Hours(Case):
    def test_dst_northern_both_transitions(self):
        w = World(self)
        # Friday 18:00 CET; clocks go forward on Sunday 2027-03-28: Monday 09:00 CEST is 07:00Z.
        self.expect(w.run("check", "Ada Example", "--at", "2027-03-26T17:00Z"), 1,
                    "OFF Ada Example until 2027-03-29T07:00Z (outside hours)")
        self.expect(w.run("check", "Ada Example", "--at", "2027-03-29T07:30Z"), 0,
                    "WORKING Ada Example until 2027-03-29T15:30Z")
        # Friday 18:00 CEST; clocks go back on Sunday 2027-10-31: Monday 09:00 CET is 08:00Z.
        self.expect(w.run("check", "Ada Example", "--at", "2027-10-29T16:00Z"), 1,
                    "OFF Ada Example until 2027-11-01T08:00Z (outside hours)")

    def test_dst_southern_both_transitions(self):
        w = World(self)
        # Sydney: Friday 18:00 AEDT; clocks go back on Sunday 2027-04-04: Monday 09:00 AEST is 23:00Z.
        self.expect(w.run("check", "Ben Example", "--at", "2027-04-02T07:00Z"), 1,
                    "OFF Ben Example until 2027-04-04T23:00Z (outside hours)")
        # Friday 18:00 AEST; clocks go forward on Sunday 2027-10-03: Monday 09:00 AEDT is 22:00Z.
        self.expect(w.run("check", "Ben Example", "--at", "2027-10-01T08:00Z"), 1,
                    "OFF Ben Example until 2027-10-03T22:00Z (outside hours)")
        self.expect(w.run("check", "Ben Example", "--at", "2027-10-03T22:30Z"), 0,
                    "WORKING Ben Example until 2027-10-04T06:00Z")

    def test_dst_skipped_and_repeated_hour(self):
        w = World(self, rows={
            "Night Example": ("", "America/Chicago", "mon-sun", "22:00-06:00"),
            "Gap Example": ("", "America/Chicago", "mon-sun", "02:00-02:30"),
            "Fold Example": ("", "America/Chicago", "mon-sun", "00:30-01:30"),
        })
        # Saturday 22:00 CST (04:00Z) to Sunday 06:00 CDT (11:00Z): 7 hours across the skipped hour.
        self.expect(w.run("check", "Night Example", "--at", "2027-03-14T05:00Z"), 0,
                    "WORKING Night Example until 2027-03-14T11:00Z")
        # 02:00-02:30 on 2027-03-14 never shows on a Chicago clock: no working minute that night.
        self.expect(w.run("check", "Gap Example", "--at", "2027-03-14T08:00Z"), 1,
                    "OFF Gap Example until 2027-03-15T07:00Z (outside hours)")
        # On 2027-11-07 01:00-01:59 shows twice; 01:30 is its FIRST showing (06:30Z), so 01:15 CST is off.
        self.expect(w.run("check", "Fold Example", "--at", "2027-11-07T06:15Z"), 0,
                    "WORKING Fold Example until 2027-11-07T06:30Z")
        self.expect(w.run("check", "Fold Example", "--at", "2027-11-07T07:15Z"), 1,
                    "OFF Fold Example until 2027-11-08T06:30Z (outside hours)")

    def test_over_midnight_range_belongs_to_its_start_day(self):
        w = World(self)
        # Thursday 23:00 CST: Thursday's range runs to Friday 06:00.
        self.expect(w.run("check", "Cy Example", "--at", "2027-01-08T05:00Z"), 0,
                    "WORKING Cy Example until 2027-01-08T12:00Z")
        # Friday 05:00 CST is still Thursday's range.
        self.expect(w.run("check", "Cy Example", "--at", "2027-01-08T11:00Z"), 0,
                    "WORKING Cy Example until 2027-01-08T12:00Z")
        # Friday 23:00 CST: Friday is not a working day; Sunday 22:00 CST is next.
        self.expect(w.run("check", "Cy Example", "--at", "2027-01-09T05:00Z"), 1,
                    "OFF Cy Example until 2027-01-11T04:00Z (outside hours)")

    def test_touching_ranges_are_one_span(self):
        w = World(self, rows={
            "Split Example": ("", "UTC", "mon-fri", "07:00-12:00, 12:00-17:00"),
            "Late Example": ("", "UTC", "mon-sun", "20:00-24:00, 00:00-04:00"),
        })
        self.expect(w.run("check", "Split Example", "--at", "2027-01-04T08:00Z"), 0,
                    "WORKING Split Example until 2027-01-04T17:00Z")
        self.expect(w.run("check", "Late Example", "--at", "2027-01-04T23:00Z"), 0,
                    "WORKING Late Example until 2027-01-05T04:00Z")

    def test_24_00_accepted_and_equal_start_end_refused(self):
        w = World(self)
        self.expect(w.run("validate"), 0, "VALID")
        w.write_rows(dict(ROWS, **{"Eq Example": ("", "UTC", "mon-fri", "09:00-09:00"),
                                   "Late Example": ("", "UTC", "mon-fri", "24:00-06:00")}))
        rc, lines, err = w.run("validate")
        self.assertEqual(rc, 3, lines)
        self.assertEqual(len(lines), 2, lines)
        self.assertIn("09:00-09:00", lines[0])
        self.assertIn("ambiguous", lines[0])
        self.assertIn("24:00-06:00", lines[1])
        self.expect_start(w.run("check", "Eq Example", "--at", "2027-01-04T10:00Z"), 3, "NO VERDICT: ")

    def test_hours_that_never_end(self):
        w = World(self)
        self.expect(w.run("check", "Dee Example", "--at", "2027-01-20T10:00Z"), 0,
                    "WORKING Dee Example until open")
        self.expect_start(w.run("absence", "add", "Dee Example", "--from", "2027-02-01", "--until",
                                "2027-02-03", "--kind", "time-off", "--source", SRC, agent="scribe"),
                          0, "ADDED ")
        self.expect(w.run("check", "Dee Example", "--at", "2027-01-20T10:00Z"), 0,
                    "WORKING Dee Example until 2027-02-01T00:00Z")
        self.expect(w.run("check", "Dee Example", "--at", "2027-02-02T10:00Z"), 1,
                    "OFF Dee Example until 2027-02-04T00:00Z (absence dee-example-2027-02-01 time-off)")

    def test_never_ending_mark_lasts_until_clear(self):
        w = World(self, rows={"Dee Example": ROWS["Dee Example"]})
        lines = self.expect_start(w.run("presence", "set", "Dee Example", "--question", Q, agent="scout"),
                                  0, "MARKED ")
        mark = json.loads(lines[0][len("MARKED "):])
        self.assertIsNone(mark["ends"], mark)
        later = (datetime.now(UTC) + timedelta(days=3)).strftime("%Y-%m-%dT%H:%MZ")
        rc, lines, err = w.run("check", "Dee Example", "--at", later, agent="ranger")
        self.assertEqual(rc, 1, (lines, err))
        self.assertEqual(lines, [f"OFF Dee Example until unknown (marked offline since {mark['since']}, "
                                 f"set by scout)"])
        self.expect_start(w.run("presence", "clear", "Dee Example", "--source", SRC, agent="ranger"),
                          0, "CLEARED ")
        self.expect(w.run("check", "Dee Example", "--at", later, agent="ranger"), 0,
                    "WORKING Dee Example until open")


    def test_never_ending_mark_lapses_when_the_hours_gain_an_end(self):
        """A null-end mark lives only while the person's current hours never end:
        once their row has an end, check ignores it (even days later, inside the
        new hours) and the next presence write, for anyone, deletes it."""
        hours, ends = window_around_now()
        w = World(self, rows={"Dee Example": ROWS["Dee Example"],
                              "Eve Example": ("", hours["time_zone"], hours["days"], hours["hours"])})
        self.expect_start(w.run("presence", "set", "Dee Example", "--question", Q, agent="scout"), 0, "MARKED ")
        self.expect_start(w.run("check", "Dee Example"), 1, "OFF Dee Example until unknown (marked offline")
        w.write_rows({"Dee Example": ("", hours["time_zone"], hours["days"], hours["hours"]),
                      "Eve Example": ("", hours["time_zone"], hours["days"], hours["hours"])})
        self.expect(w.run("check", "Dee Example"), 0, f"WORKING Dee Example until {ends}")
        week = (datetime.now(UTC) + timedelta(days=7)).strftime("%Y-%m-%dT%H:%MZ")
        self.expect_start(w.run("check", "Dee Example", "--at", week), 0, "WORKING Dee Example until ")
        self.assertTrue(w.mark_path("dee-example").exists())
        self.expect_start(w.run("presence", "set", "Eve Example", "--question", Q, agent="ranger"), 0, "MARKED ")
        self.assertFalse(w.mark_path("dee-example").exists())


class Absences(Case):
    def test_until_is_inclusive_of_its_last_day(self):
        w = World(self)
        rc, lines, err = w.run("absence", "add", "Ada Example", "--from", "2027-01-04", "--until", "2027-01-08",
                               "--kind", "vacation", "--source", SRC, "--note", "skiing", agent="scribe")
        self.assertEqual(rc, 0, (lines, err))
        self.assertEqual(json.loads(lines[0][len("ADDED "):]), {
            "id": "ada-example-2027-01-04", "person": "Ada Example", "kind": "vacation",
            "from": "2027-01-03T23:00Z", "until": "2027-01-08T23:00Z", "source": SRC, "note": "skiing",
            "from_as_typed": "2027-01-04", "until_as_typed": "2027-01-08",
            "ended_by": [], "removed_at": None, "removed_by": None})
        # Friday the 8th, 11:00 Berlin: the last day off is off.
        self.expect(w.run("check", "Ada Example", "--at", "2027-01-08T10:00Z"), 1,
                    "OFF Ada Example until 2027-01-11T08:00Z (absence ada-example-2027-01-04 vacation)")
        self.expect(w.run("check", "Ada Example", "--at", "2027-01-11T08:00Z"), 0,
                    "WORKING Ada Example until 2027-01-11T16:30Z")

    def test_open_ended_absence(self):
        w = World(self)
        self.expect_start(w.run("absence", "add", "Ben Example", "--from", "2027-01-04", "--until", "open",
                                "--kind", "sick", "--source", SRC, agent="scribe"), 0, "ADDED ")
        self.expect(w.run("check", "Ben Example", "--at", "2027-06-01T01:00Z"), 1,
                    "OFF Ben Example until unknown (absence ben-example-2027-01-04 sick)")

    def test_absence_starting_inside_a_span_ends_it(self):
        w = World(self)
        self.expect_start(w.run("absence", "add", "Ada Example", "--from", "2027-01-04T13:00", "--until",
                                "open", "--kind", "other", "--source", SRC, agent="scribe"), 0, "ADDED ")
        self.expect(w.run("check", "Ada Example", "--at", "2027-01-04T09:00Z"), 0,
                    "WORKING Ada Example until 2027-01-04T12:00Z")

    def test_non_writer_add_refused(self):
        w = World(self)
        before = w.absences.read_bytes()
        rc, lines, err = w.run("absence", "add", "Ada Example", "--from", "2027-01-04", "--until", "2027-01-08",
                               "--kind", "vacation", "--source", SRC, agent="scout")
        self.assertEqual(rc, 2, (lines, err))
        self.assertTrue(lines[0].startswith("refusing: only scribe writes"), lines)
        self.assertEqual(w.absences.read_bytes(), before)

    def test_replayed_add_is_unchanged(self):
        w = World(self)
        add = ("absence", "add", "Ada Example", "--from", "2027-01-04", "--until", "2027-01-08",
               "--kind", "vacation", "--source", SRC)
        self.expect_start(w.run(*add, agent="scribe"), 0, "ADDED ")
        self.expect(w.run(*add, agent="scribe"), 0, "UNCHANGED ada-example-2027-01-04")
        self.assertEqual(len(w.entries()), 1)
        # Another source for the same span is another report, so another entry with the -2 id.
        lines = self.expect_start(w.run(*add[:-1], Q, agent="scribe"), 0, "ADDED ")
        self.assertEqual(json.loads(lines[0][len("ADDED "):])["id"], "ada-example-2027-01-04-2")

    def test_end_remove_list_and_the_30_day_drop(self):
        w = World(self)
        now = datetime.now(UTC)

        def at(days):
            return (now + timedelta(days=days)).strftime("%Y-%m-%dT%H:%MZ")
        _testkit.write_json(w.absences, {"absences": [
            {"id": "old", "person": "Ada Example", "kind": "sick", "from": at(-50), "until": at(-40),
             "source": SRC, "note": ""},
            {"id": "recent", "person": "Ada Example", "kind": "sick", "from": at(-25), "until": at(-20),
             "source": SRC, "note": ""},
            {"id": "ahead", "person": "Zed Example", "kind": "holiday", "from": at(10), "until": None,
             "source": SRC, "note": "a day"}]})
        rc, lines, err = w.run("absence", "list")
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("ABSENCE ahead holiday Zed Example from "), lines)
        # The source is printed: it is how the writer finds an edited post's old entry.
        self.assertTrue(lines[0].endswith(f"until open (America/Chicago) source: {SRC} note: a day{SUFFIX}"),
                        lines)
        self.expect(w.run("absence", "list", "Ada Example"), 0, "NONE")
        lines = self.expect_start(w.run("absence", "end", "ahead", "--at", at(12), "--source", SRC,
                                        agent="scribe"), 0, "ENDED ")
        self.assertTrue(lines[0].endswith(SUFFIX), lines)
        self.assertEqual(json.loads(lines[0][len("ENDED "):-len(SUFFIX)])["until"], at(12))
        self.assertEqual([e["id"] for e in w.entries()], ["recent", "ahead"])
        lines = self.expect_start(w.run("absence", "remove", "ahead", "--source", Q, agent="scribe"), 0,
                                  "REMOVED ")
        self.assertEqual(json.loads(lines[0][len("REMOVED "):-len(SUFFIX)])["removed_by"], Q)
        # Kept as a tombstone, which list ignores; a second remove changes nothing.
        self.assertEqual([e["id"] for e in w.entries()], ["recent", "ahead"])
        self.expect(w.run("absence", "list"), 0, "NONE")
        self.expect(w.run("absence", "remove", "ahead", "--source", Q, agent="scribe"), 0,
                    f"UNCHANGED ahead{SUFFIX}")
        self.expect_start(w.run("absence", "remove", "nothing-here", "--source", SRC, agent="scribe"), 2,
                          "refusing: no absence nothing-here")
        # A tombstone goes 30 days after its removal, not its until.
        entries = w.entries()
        entries[1]["removed_at"] = at(-31)
        entries.append(dict(entries[1], id="removed-lately", removed_at=at(-29)))
        _testkit.write_json(w.absences, {"absences": entries})
        self.expect_start(w.run("absence", "add", "Ada Example", "--from", "2030-01-01", "--until", "2030-01-01",
                                "--kind", "other", "--source", SRC + "9", agent="scribe"), 0, "ADDED ")
        self.assertEqual([e["id"] for e in w.entries()], ["recent", "removed-lately", "ada-example-2030-01-01"])

    def test_an_edited_post_is_a_new_absence(self):
        """A post edited to new dates or kind keeps its address. Its add is a new
        absence, not a replay: the writer removes the old entry and adds the new
        one, both from that post. The identical add stays a replay after an end
        or a remove (the add's own until is kept, since `end` changes `until`)."""
        w = World(self)
        add = ("absence", "add", "Ada Example", "--kind", "vacation", "--source", SRC)
        self.expect_start(w.run(*add, "--from", "2027-02-01", "--until", "2027-02-03", agent="scribe"), 0, "ADDED ")
        self.expect_start(w.run("absence", "remove", "ada-example-2027-02-01", "--source", SRC, agent="scribe"), 0,
                          "REMOVED ")
        lines = self.expect_start(w.run(*add, "--from", "2027-02-08", "--until", "2027-02-10", agent="scribe"), 0,
                                  "ADDED ")
        self.assertIn('"id": "ada-example-2027-02-08"', lines[0])
        self.expect_start(w.run("check", "Ada Example", "--at", "2027-02-09T10:00Z"), 1, "OFF Ada Example ")
        # Each of the three is its own: the until alone, the kind alone, the from alone.
        self.expect_start(w.run(*add, "--from", "2027-02-08", "--until", "2027-02-12", agent="scribe"), 0, "ADDED ")
        self.expect_start(w.run("absence", "add", "Ada Example", "--kind", "sick", "--source", SRC, "--from",
                                "2027-02-08", "--until", "2027-02-10", agent="scribe"), 0, "ADDED ")
        self.expect_start(w.run(*add, "--from", "2027-02-09", "--until", "2027-02-10", agent="scribe"), 0, "ADDED ")
        # The same add again and the first (removed) one replayed: replays. The key
        # is the arguments as typed, so the same instant written another way is not.
        self.expect(w.run(*add, "--from", "2027-02-08", "--until", "2027-02-10", agent="scribe"), 0,
                    "UNCHANGED ada-example-2027-02-08")
        self.expect(w.run(*add, "--from", "2027-02-01", "--until", "2027-02-03", agent="scribe"), 0,
                    "UNCHANGED ada-example-2027-02-01")
        # Ended early by another post: the identical add is still a replay.
        self.expect_start(w.run("absence", "end", "ada-example-2027-02-08", "--at", "2027-02-09",
                                "--source", Q, agent="scribe"), 0, "ENDED ")
        self.expect(w.run(*add, "--from", "2027-02-08", "--until", "2027-02-10", agent="scribe"), 0,
                    "UNCHANGED ada-example-2027-02-08")
        self.assertEqual(len(w.entries()), 5)
        self.expect_start(w.run(*add, "--from", "2027-02-08T00:00", "--until", "2027-02-10", agent="scribe"), 0,
                          "ADDED ")

    def test_a_replay_survives_a_change_of_time_zone(self):
        """The replay key is the add's arguments as typed, not the instants they
        resolve to in the person's current zone: a row that changes zone, or a
        person with no row who gains one, must not turn an identical replay into
        a new absence that revives an ended one."""
        w = World(self)
        add = ("absence", "add", "Ada Example", "--from", "2026-12-10", "--until", "open", "--kind", "sick",
               "--source", SRC)
        w.write_rows(dict(ROWS, **{"Ada Example": (ADA_ID, "America/Denver", "mon-fri", "09:00-17:30")}))
        self.expect_start(w.run(*add, agent="scribe"), 0, "ADDED ")
        self.expect_start(w.run("absence", "end", "ada-example-2026-12-10", "--at", "2026-12-14",
                                "--source", Q, agent="scribe"), 0, "ENDED ")
        w.write_rows(dict(ROWS, **{"Ada Example": (ADA_ID, "Europe/London", "mon-fri", "09:00-17:30")}))
        self.expect(w.run(*add, agent="scribe"), 0, "UNCHANGED ada-example-2026-12-10")
        self.expect(w.run("check", "Ada Example", "--at", "2026-12-15T10:00Z"), 0,
                    "WORKING Ada Example until 2026-12-15T17:30Z")
        # A person with no row (default hours) who then gains a row in another zone.
        new = ("absence", "add", "slack:UEXAMPLENEW", "--from", "2026-12-10", "--until", "open",
               "--kind", "sick", "--source", SRC)
        lines = self.expect_start(w.run(*new, agent="scribe"), 0, "ADDED ")
        new_id = json.loads(lines[0][len("ADDED "):-len(SUFFIX)])["id"]
        self.expect_start(w.run("absence", "end", new_id, "--at", "2026-12-14", "--source", Q, agent="scribe"), 0,
                          "ENDED ")
        w.write_rows(dict(ROWS, **{"New Example": ("slack:UEXAMPLENEW", "Pacific/Auckland", "mon-sun",
                                                   "00:00-24:00")}))
        self.expect(w.run(*new, agent="scribe"), 0, f"UNCHANGED {new_id}")
        self.assertEqual(len(w.entries()), 2)

    def test_replayed_writes_change_nothing(self):
        """Every absence write is keyed by its source. The writer's read-back replays
        the posts it finds in any order: an add replayed after its absence was
        ended or removed must not revive it, an end replayed after a correction
        must not undo it, and a second remove is no error."""
        w = World(self)
        src = [f"slack:channel:CEXAMPLEOFF:17670000{n:02d}.000100" for n in range(10)]
        add = ("absence", "add", "Dee Example", "--from", "2026-12-01", "--until", "open", "--kind", "sick",
               "--source", src[0])
        self.expect_start(w.run(*add, agent="scribe"), 0, "ADDED ")
        self.expect_start(w.run("absence", "end", "dee-example-2026-12-01", "--at", "2026-12-10",
                                "--source", src[1], agent="scribe"), 0, "ENDED ")
        self.expect(w.run(*add, agent="scribe"), 0, "UNCHANGED dee-example-2026-12-01")
        self.expect(w.run("absence", "end", "dee-example-2026-12-01", "--at", "now", "--source", src[1],
                          agent="scribe"), 0, "UNCHANGED dee-example-2026-12-01")
        self.assertEqual([(e["until"], e["ended_by"]) for e in w.entries()], [("2026-12-10T00:00Z", [src[1]])])
        # A correction from another post applies; the stale end replayed after it does not undo it.
        self.expect_start(w.run("absence", "end", "dee-example-2026-12-01", "--at", "2026-12-12",
                                "--source", src[2], agent="scribe"), 0, "ENDED ")
        self.expect(w.run("absence", "end", "dee-example-2026-12-01", "--at", "2026-12-10", "--source", src[1],
                          agent="scribe"), 0, "UNCHANGED dee-example-2026-12-01")
        self.assertEqual(w.entries()[0]["until"], "2026-12-12T00:00Z")
        self.expect(w.run("check", "Dee Example", "--at", "2026-12-15T00:00Z"), 0, "WORKING Dee Example until open")
        # Removed, then the add, the remove and an end replayed.
        later = ("absence", "add", "Dee Example", "--from", "2027-03-01", "--until", "2027-03-05",
                 "--kind", "vacation", "--source", src[3])
        self.expect_start(w.run(*later, agent="scribe"), 0, "ADDED ")
        self.expect_start(w.run("absence", "remove", "dee-example-2027-03-01", "--source", src[4],
                                agent="scribe"), 0, "REMOVED ")
        self.expect(w.run(*later, agent="scribe"), 0, "UNCHANGED dee-example-2027-03-01")
        self.expect(w.run("absence", "remove", "dee-example-2027-03-01", "--source", src[4], agent="scribe"), 0,
                    "UNCHANGED dee-example-2027-03-01")
        self.expect_start(w.run("absence", "end", "dee-example-2027-03-01", "--at", "2027-03-03",
                                "--source", src[5], agent="scribe"), 2,
                          "refusing: absence dee-example-2027-03-01 was removed")
        self.expect(w.run("check", "Dee Example", "--at", "2027-03-02T12:00Z"), 0, "WORKING Dee Example until open")
        self.assertEqual(len(w.entries()), 2)
        # One post may announce two people: each is recorded.
        for who in ("Ada Example", "Ben Example"):
            self.expect_start(w.run("absence", "add", who, "--from", "2027-04-02", "--until", "2027-04-02",
                                    "--kind", "holiday", "--source", src[6], agent="scribe"), 0, "ADDED ")
        self.assertEqual(len(w.entries()), 4)


class Faults(Case):
    def test_malformed_hours_table(self):
        w = World(self)
        w.write_rows(dict(ROWS, **{"Bad Example": ("", "Mars/Olympus", "mon-fri", "09:00-17:00")}))
        rc, lines, err = w.run("check", "Bad Example", "--at", "2027-01-04T10:00Z")
        self.assertEqual(rc, 3, (lines, err))
        self.assertIn("Mars/Olympus", lines[0])
        w.hours.write_text("# Working hours\n\nNo table here.\n", encoding="utf-8")
        self.expect_start(w.run("check", "Ada Example"), 3, "NO VERDICT: ")
        # A table inside a code block is an example, not the table.
        w.hours.write_text("```\n" + HEADER + "| Ada Example | - | UTC | mon-sun | 00:00-24:00 |\n```\n",
                           encoding="utf-8")
        self.expect_start(w.run("check", "Ada Example"), 3, "NO VERDICT: ")
        indented = "".join("    " + ln + "\n" for ln in (HEADER + "| Ada Example | - | UTC | mon-sun | 00:00-24:00 |"
                                                         ).splitlines())
        w.hours.write_text("An example:\n\n" + indented + "\n" + HEADER + "| Ada Example | - | UTC | mon-fri | "
                           "09:00-10:00 |\n", encoding="utf-8")
        self.expect(w.run("check", "Ada Example", "--at", "2027-01-04T09:30Z"), 0,
                    "WORKING Ada Example until 2027-01-04T10:00Z")
        w.hours.write_text(HEADER + "| Short | row |\n", encoding="utf-8")
        rc, lines, err = w.run("validate")
        self.assertEqual(rc, 3)
        self.assertIn("not a table row of 5 cells", lines[0])

    def test_a_bad_row_blocks_only_the_lookups_it_could_concern(self):
        """A row that does not parse is a 3 for a name with its Person key and for a
        chat id in its raw Chat ids cell; every other lookup answers, and validate
        still names it. A row whose Person cannot be read could be anyone's: a 3
        for every lookup. A structural fault is a 3 for every lookup."""
        w = World(self)
        bad = "slack:UEXAMPLEBAD"
        w.write_rows(dict(ROWS, **{"Bad Example": (bad, "Gotham", "mon-fri", "09:00-17:00")}))
        for who in ("Bad Example", "bad example", bad):
            rc, lines, err = w.run("check", who, "--at", "2027-01-04T10:00Z")
            self.assertEqual(rc, 3, (who, lines, err))
            self.assertIn("time zone 'Gotham'", lines[0])
        self.expect(w.run("check", "Ada Example", "--at", "2027-01-04T10:00Z"), 0,
                    "WORKING Ada Example until 2027-01-04T16:30Z")
        self.expect(w.run("check", "Zed Example", "--at", "2027-01-04T16:00Z"), 0,
                    f"WORKING Zed Example until 2027-01-05T00:00Z{SUFFIX}")
        self.expect(w.run("presence", "clear", "Dee Example", "--source", SRC), 0, "UNCHANGED Dee Example")
        self.expect_start(w.run("validate"), 3, "NO VERDICT: ")
        w.write_rows(dict(ROWS, **{"": ("slack:UEXAMPLENOBODY", "UTC", "mon-fri", "09:00-17:00")}))
        self.expect_start(w.run("check", "Ada Example", "--at", "2027-01-04T10:00Z"), 3, "NO VERDICT: ")

    def test_a_bad_row_before_a_row_with_chat_ids_still_blocks(self):
        """The bad rows are collected in one list while each row is read; a later
        good row with Chat ids must not lose it (a wrong answer that validate
        then reports as VALID)."""
        w = World(self)
        w.write_rows({"Eve Example": ("", "Gotham", "mon-fri", "09:00-17:00"), **ROWS})
        for case in (("check", "Eve Example", "--at", "2027-01-04T10:00Z"), ("validate",)):
            rc, lines, err = w.run(*case)
            self.assertEqual(rc, 3, (case, lines, err))
            self.assertIn("time zone 'Gotham'", lines[0])

    def test_a_malformed_chat_ids_cell_is_a_finding_not_a_crash(self):
        w = World(self)
        w.write_rows(dict(ROWS, **{"Fay Example": ("slackUEXAMPLEFAY", "UTC", "mon-fri", "09:00-17:00"),
                                   "Gus Example": ("", "Gotham", "mon-fri", "09:00-17:00")}))
        self.expect(w.run("check", "Dee Example", "--at", "2027-01-04T10:00Z"), 0, "WORKING Dee Example until open")
        rc, lines, err = w.run("check", "Fay Example", "--at", "2027-01-04T10:00Z")
        self.assertEqual(rc, 3, (lines, err))
        self.assertIn("Chat ids ['slackUEXAMPLEFAY']", lines[0])
        self.expect_start(w.run("check", "Gus Example"), 3, "NO VERDICT: ")
        rc, lines, err = w.run("validate")
        self.assertEqual(rc, 3, (lines, err))
        self.assertEqual(len(lines), 2, lines)
        self.assertNotIn("crashed", " ".join(lines))

    def test_a_bad_row_blocks_whole_chat_ids_only(self):
        w = World(self)
        w.write_rows(dict(ROWS, **{"Eve Example": ("slack:UEXAMPLEEVE2 , slack:UEXAMPLEEVX", "Gotham", "mon-fri",
                                                   "09:00-17:00")}))
        for who in ("slack:UEXAMPLEEVE2", "slack:UEXAMPLEEVX", "slack:uexampleeve2"):  # any case
            self.expect_start(w.run("check", who, "--at", "2027-01-04T10:00Z"), 3, "NO VERDICT: ")
        # A prefix of one of its ids is another person, and gets an answer.
        rc, lines, err = w.run("check", "slack:UEXAMPLEEVE", "--at", "2027-01-04T10:00Z")
        self.assertIn(rc, (0, 1), (lines, err))
        self.assertTrue(lines[0].endswith(SUFFIX), lines)

    def test_a_bad_absence_blocks_only_its_person(self):
        """A malformed entry is a 3 for the person it names, and for everyone when it
        names nobody readable. The writer's add, end and remove succeed beside it
        and keep it exactly as it is, and `remove <id>` deletes it: the repair."""
        w = World(self)
        broken = {"id": "dee-example-2027-01-04", "person": "Dee Example", "kind": "vacation",
                  "from": "2027-01-04", "until": None, "source": SRC, "note": ""}
        good = {"id": "ada-example-2027-01-04", "person": "Ada Example", "kind": "vacation",
                "from": "2027-01-03T23:00Z", "until": "2027-01-08T23:00Z", "source": SRC, "note": ""}
        _testkit.write_json(w.absences, {"absences": [good, broken]})
        self.expect(w.run("check", "Ada Example", "--at", "2027-01-05T10:00Z"), 1,
                    "OFF Ada Example until 2027-01-11T08:00Z (absence ada-example-2027-01-04 vacation)")
        rc, lines, err = w.run("check", "Dee Example", "--at", "2027-01-05T10:00Z")
        self.assertEqual(rc, 3, (lines, err))
        self.assertIn("carries no zone", lines[0])
        self.expect_start(w.run("absence", "list", "Ada Example"), 0, "ABSENCE ada-example-2027-01-04 ")
        rc, lines, err = w.run("absence", "list")
        self.assertEqual(rc, 3, (lines, err))
        self.assertEqual([ln.split()[0] for ln in lines], ["ABSENCE", "NO"], lines)
        # The writer works beside it, and keeps it where and as it was.
        self.expect_start(w.run("absence", "add", "Ben Example", "--from", "2027-02-01", "--until", "2027-02-02",
                                "--kind", "holiday", "--source", Q, agent="scribe"), 0, "ADDED ")
        self.expect_start(w.run("absence", "end", "ada-example-2027-01-04", "--at", "2027-01-06", "--source", Q,
                                agent="scribe"), 0, "ENDED ")
        self.assertEqual(w.entries()[1], broken)
        self.expect_start(w.run("absence", "add", "Dee Example", "--from", "2027-02-01", "--until", "2027-02-02",
                                "--kind", "holiday", "--source", Q, agent="scribe"), 3, "NO VERDICT: ")
        self.expect_start(w.run("absence", "end", broken["id"], "--at", "2027-01-06", "--source", Q,
                                agent="scribe"), 3, "NO VERDICT: ")
        self.expect(w.run("absence", "remove", broken["id"], "--source", Q, agent="scribe"), 0,
                    f"REMOVED {json.dumps(broken, separators=(', ', ': '))}")
        self.expect(w.run("check", "Dee Example", "--at", "2027-01-05T10:00Z"), 0, "WORKING Dee Example until open")
        self.expect(w.run("validate"), 0, "VALID")
        # An entry naming nobody readable could be anyone's.
        _testkit.write_json(w.absences, {"absences": w.entries() + [dict(broken, id="who", person=42)]})
        self.expect_start(w.run("check", "Ada Example", "--at", "2027-01-05T10:00Z"), 3, "NO VERDICT: ")
        self.expect_start(w.run("absence", "remove", "who", "--source", Q, agent="scribe"), 0, "REMOVED ")
        self.expect(w.run("validate"), 0, "VALID")

    def test_malformed_absences_file(self):
        w = World(self)
        w.absences.write_text("{\"absences\": [", encoding="utf-8")
        self.expect_start(w.run("check", "Ada Example", "--at", "2027-01-04T10:00Z"), 3, "NO VERDICT: ")
        _testkit.write_json(w.absences, {"absences": [
            {"id": "x", "person": "Ada Example", "kind": "nap", "from": "2027-01-03T23:00Z", "until": None,
             "source": SRC, "note": ""}]})
        rc, lines, err = w.run("check", "Ada Example", "--at", "2027-01-04T10:00Z")
        self.assertEqual(rc, 3, (lines, err))
        self.assertIn("kind 'nap'", lines[0])
        w.absences.unlink()
        self.expect_start(w.run("validate"), 3, "NO VERDICT: no absences file")

    def test_a_chat_id_is_one_person_whatever_its_case(self):
        """Transports issue ids that never differ only in case, so a chat id typed
        in another case is the same person: it finds their row, and one chat id in
        two rows in two cases is a finding."""
        w = World(self)
        self.expect(w.run("check", ADA_ID.lower(), "--at", "2027-01-04T10:00Z"), 0,
                    "WORKING Ada Example until 2027-01-04T16:30Z")
        w.write_rows(dict(ROWS, **{"Zoe Example": (ADA_ID.lower(), "UTC", "mon-fri", "09:00-17:00")}))
        rc, lines, err = w.run("validate")
        self.assertEqual(rc, 3, (lines, err))
        self.assertIn("share the chat id", " ".join(lines))

    def marked_files(self, w, people):
        """Mark each of `people`, who the script must tell apart: each is MARKED
        (not UNCHANGED, which would mean a shared key), and no two of their mark
        files differ only in case, which a case-insensitive filesystem (macOS)
        would open as one. Checked on the names, so it reds on any filesystem."""
        for who in people:
            self.expect_start(w.run("presence", "set", who, "--question", Q), 0, "MARKED ")
        marks = sorted(f.name for f in (w.claims / "presence").iterdir() if f.name.endswith(".json"))
        self.assertEqual(len(marks), len(people), marks)
        self.assertEqual(len({f.lower() for f in marks}), len(people), marks)

    def test_a_name_and_a_chat_id_never_share_a_file_name_in_any_case(self):
        w = World(self, default=window_around_now()[0])
        self.marked_files(w, ["slack:UEXAMPLEZOE", "Slack Uexamplezoe"])

    def test_two_transports_that_hyphenate_alike_are_two_people(self):
        w = World(self, default=window_around_now()[0])
        self.marked_files(w, ["slack-x:abc", "slack:x-abc"])

    def test_chat_id_with_no_row_is_a_default_hours_person(self):
        """A chat id matching no row answers from the default hours, keyed by that
        chat id; when a row listing it is written later, the person's mark and
        absences keyed by the chat id are still theirs, under the row's name. A chat
        id differing only in case is the same person."""
        hours, ends = window_around_now()
        w = World(self, default=hours)
        nora = "slack:UEXAMPLENORA"
        self.expect(w.run("check", ADA_ID, "--at", "2027-01-04T10:00Z"), 0,
                    "WORKING Ada Example until 2027-01-04T16:30Z")
        self.expect(w.run("check", nora), 0, f"WORKING {nora} until {ends}{SUFFIX}")
        lines = self.expect_start(w.run("presence", "set", nora, "--question", Q), 0, "MARKED ")
        self.assertTrue(lines[0].endswith(SUFFIX), lines)
        self.assertTrue((w.claims / "presence" / "slack.uexamplenora.json").is_file())
        self.expect_start(w.run("check", nora), 1, f"OFF {nora} until {ends} (marked offline since ")
        self.expect_start(w.run("check", "slack:uexamplenora"), 1,
                          f"OFF slack:uexamplenora until {ends} (marked offline since ")
        later = (datetime.now(UTC) + timedelta(days=40)).strftime("%Y-%m-%d")
        self.expect_start(w.run("absence", "add", nora, "--from", later, "--until", later, "--kind", "holiday",
                                "--source", SRC, agent="scribe"), 0, f"ADDED {{\"id\": \"slack.uexamplenora-{later}\"")
        w.write_rows(dict(ROWS, **{"Nora Example": (nora, hours["time_zone"], hours["days"], hours["hours"])}))
        for who in (nora, "Nora Example"):
            self.expect_start(w.run("check", who), 1, "OFF Nora Example until ")
        rc, lines, err = w.run("absence", "list", "Nora Example")
        self.assertEqual((rc, [ln.split()[1] for ln in lines]), (0, [f"slack.uexamplenora-{later}"]), err)
        lines = self.expect_start(w.run("presence", "clear", "Nora Example", "--source", SRC), 0, "CLEARED ")
        self.assertFalse((w.claims / "presence" / "slack.uexamplenora.json").exists())
        self.expect(w.run("check", "Nora Example"), 0, f"WORKING Nora Example until {ends}")

    def test_a_bare_user_id_is_refused_naming_the_chat_id_to_pass(self):
        """A chat id typed without its transport was read as a name: it matched no
        row and answered from the default hours while the person's row lists the
        chat id, and a mark or an absence set that way was keyed apart from the
        chat id's. Every mode that takes a person refuses a value with no `:` equal,
        in any case, to the user id of a chat id in the hours table (no verdict,
        nothing written), naming the chat id to pass. Controls: that chat id
        answers from the row, and a name no row's chat id holds still answers from
        the default hours."""
        w = World(self)
        bare = ADA_ID.split(":", 1)[1]
        before = w.absences.read_bytes()
        for typed in (bare, bare.lower()):
            line = (f"NO VERDICT: {typed!r} is the user id of {ADA_ID} in the hours table, not a name: "
                    f"pass {ADA_ID}")
            for args, agent in ((("check", typed, "--at", "2027-01-04T10:00Z"), "scout"),
                                (("absence", "add", typed, "--from", "2027-02-01", "--until", "2027-02-02",
                                  "--kind", "holiday", "--source", SRC), "scribe"),
                                (("absence", "list", typed), "scout"),
                                (("presence", "set", typed, "--question", Q), "scout"),
                                (("presence", "clear", typed, "--source", SRC), "scout")):
                self.expect(w.run(*args, agent=agent), 3, line)
        self.assertEqual(w.absences.read_bytes(), before, "a refused add wrote the absences file")
        self.assertFalse((w.claims / "presence").exists() and any((w.claims / "presence").iterdir()),
                         "a refused presence set left a mark")
        self.expect(w.run("check", ADA_ID, "--at", "2027-01-04T10:00Z"), 0,
                    "WORKING Ada Example until 2027-01-04T16:30Z")
        self.expect(w.run("check", "Zed Example", "--at", "2027-01-04T16:00Z"), 0,
                    f"WORKING Zed Example until 2027-01-05T00:00Z{SUFFIX}")

    def test_a_bare_value_shaped_like_an_enabled_transports_user_id_is_refused(self):
        """A user id typed without its transport for a person with no row is keyed
        as a name, so a row added later listing the chat id does not find what was
        set under it. A value with no `:` matching no row that has the shape of the
        user ids of a transport the install enables (its descriptor's ids.user) is
        refused the same way. Controls: a name the shape does not fit (the shape is
        case-sensitive) answers from the default hours, and so does a value shaped
        like the user ids of a transport the install does not enable (telegram's
        digits; the test install enables slack alone)."""
        w = World(self)
        self.expect(w.run("check", "UEXAMPLENORA", "--at", "2027-01-04T16:00Z"), 3,
                    "NO VERDICT: 'UEXAMPLENORA' matches no row and has the shape of a slack user id, not a name: "
                    "pass slack:UEXAMPLENORA")
        for name in ("Uexamplenora", "12345678"):
            self.expect(w.run("check", name, "--at", "2027-01-04T16:00Z"), 0,
                        f"WORKING {name} until 2027-01-05T00:00Z{SUFFIX}")

    def test_name_matching_two_rows_refused(self):
        w = World(self, rows={"Ada Example": ROWS["Ada Example"], "ada  example": ("", "UTC", "mon-fri",
                                                                                  "09:00-17:00")})
        self.expect_start(w.run("check", "ADA EXAMPLE", "--at", "2027-01-04T10:00Z"), 2,
                          "refusing: the name 'ADA EXAMPLE' matches 2 rows")
        rc, lines, err = w.run("validate")
        self.assertEqual(rc, 3)
        self.assertIn("are one person", lines[0])

    def test_bad_at_refused(self):
        w = World(self)
        self.expect_start(w.run("check", "Ada Example", "--at", "2027-01-04T10:00"), 2, "refusing: bad --at")

    def test_missing_claims_dir_names_fleet_install(self):
        w = World(self)
        w.claims.rmdir()
        rc, lines, err = w.run("check", "Ada Example", "--at", "2027-01-04T10:00Z")
        self.assertEqual(rc, 3, (lines, err))
        # claim.py's own message, kept: the remedy names the command that creates it.
        self.assertEqual(lines, [f"NO VERDICT: NO CLAIMS DIR {w.claims} - "
                                 f"`fleet install --agents-root {w.tmp}` creates it"])

    def test_a_crash_is_exit_3_never_1(self):
        """The real main() with evaluate() made to raise, and made to return an OFF
        verdict as a WORKING-less non-OFF line: both must exit 3, never 1."""
        w = World(self)
        driver = w.tmp / "driver.py"
        driver.write_text(
            "import importlib.util, sys\n"
            f"spec = importlib.util.spec_from_file_location('availability', {str(SCRIPT)!r})\n"
            "m = importlib.util.module_from_spec(spec); sys.modules['availability'] = m\n"
            "spec.loader.exec_module(m)\n"
            "def boom(*a): raise RuntimeError('planted')\n"
            "if sys.argv[1] == 'raise': m.evaluate = boom\n"
            "else: m.line_of = lambda p, v: 'GARBLED ' + p.name\n"
            "sys.exit(m.main(['check', 'Ada Example', '--at', '2027-01-04T18:00Z']))\n", encoding="utf-8")
        for how in ("raise", "garble"):
            rc, lines, err = w.run(how, script=driver)
            self.assertEqual(rc, 3, (how, lines, err))
            self.assertTrue(lines and lines[0].startswith("NO VERDICT: "), (how, lines))


class Marks(Case):
    def test_mark_set_by_one_agent_is_off_for_another(self):
        hours, ends = window_around_now()
        w = World(self, rows={"Eve Example": ("", hours["time_zone"], hours["days"], hours["hours"])})
        lines = self.expect_start(w.run("presence", "set", "Eve Example", "--question", Q, agent="scout"),
                                  0, "MARKED ")
        mark = json.loads(lines[0][len("MARKED "):])
        self.assertEqual((mark["set_by"], mark["ends"], mark["question"]), ("scout", ends, Q))
        rc, lines, err = w.run("check", "Eve Example", agent="ranger")
        self.assertEqual((rc, lines), (1, [f"OFF Eve Example until {ends} (marked offline since "
                                           f"{mark['since']}, set by scout)"]), err)

    def test_second_set_keeps_the_first_setter(self):
        w = World(self)
        self.expect_start(w.run("presence", "set", "Dee Example", "--question", Q, agent="scout"), 0, "MARKED ")
        self.expect(w.run("presence", "set", "Dee Example", "--question", SRC, agent="ranger"), 0,
                    "UNCHANGED Dee Example")
        self.assertEqual(json.loads(w.mark_path("dee-example").read_text())["set_by"], "scout")

    def test_concurrent_sets_through_the_command_line(self):
        w = World(self)
        agents = ["scout", "ranger", "pilot", "warden", "scribe", "keeper"]
        for a in agents:
            w.env(a)
        procs = [w.popen("presence", "set", "Dee Example", "--question", Q, agent=a) for a in agents]
        outs = [(a, *p.communicate(timeout=120), p.returncode) for a, p in zip(agents, procs)]
        winners = [a for a, out, err, rc in outs if out.startswith("MARKED ")]
        losers = [a for a, out, err, rc in outs if out.strip() == "UNCHANGED Dee Example"]
        self.assertEqual(len(winners), 1, outs)
        self.assertEqual(len(losers), len(agents) - 1, outs)
        self.assertEqual(json.loads(w.mark_path("dee-example").read_text())["set_by"], winners[0])

    def test_concurrent_sets_in_process_widened_window(self):
        """Two setters whose read-decide-write window is widened to 0.3 s: without
        the lock both read "no mark" and both print MARKED."""
        w = World(self)
        m = in_process(self, w)
        real_read = m.read_mark

        def slow_read(path):
            got = real_read(path)
            time.sleep(0.3)
            return got
        m.read_mark = slow_read
        m.caller = lambda: threading.current_thread().name
        results = {}

        def setter(name):
            ns = m.parser().parse_args(["presence", "set", "Dee Example", "--question", Q])
            results[name] = m.mode_presence_set(ns, datetime.now(UTC)).lines[0][0]
        threads = [threading.Thread(target=setter, args=(n,), name=n) for n in ("scout", "ranger")]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        marked = [n for n, line in results.items() if line.startswith("MARKED ")]
        self.assertEqual(len(results), 2, results)
        self.assertEqual(len(marked), 1, results)
        self.assertEqual(json.loads(w.mark_path("dee-example").read_text())["set_by"], marked[0])

    def test_clock_is_read_inside_the_presence_lock(self):
        """The reviewer's interleaving, made deterministic through the clock seam: a
        writer's pre-lock reading is S; while it waited, another agent wrote a mark
        with since S+1. Judged at S that mark is "not yet live", so set would
        overwrite it and clear would miss it; judged at the in-lock reading S+1 it
        stands."""
        w = World(self)
        m = in_process(self, w)
        s0 = datetime.now(UTC).replace(microsecond=0)
        m.clock = lambda: s0 + timedelta(seconds=1)
        theirs = {"person": "Dee Example", "since": (s0 + timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "set_by": "ranger", "question": Q, "ends": None}
        w.mark_path("dee-example").parent.mkdir(mode=0o700, exist_ok=True)
        w.mark_path("dee-example").write_text(json.dumps(theirs) + "\n", encoding="utf-8")
        ns = m.parser().parse_args(["presence", "set", "Dee Example", "--question", Q])
        self.assertEqual(m.mode_presence_set(ns, s0).lines[0][0], "UNCHANGED Dee Example")
        self.assertEqual(json.loads(w.mark_path("dee-example").read_text())["set_by"], "ranger")
        ns = m.parser().parse_args(["presence", "clear", "Dee Example", "--source", SRC])
        self.assertTrue(m.mode_presence_clear(ns, s0).lines[0][0].startswith("CLEARED "))
        self.assertFalse(w.mark_path("dee-example").exists())

    def test_mark_past_ends_is_ignored_then_deleted_by_the_next_write(self):
        w = World(self)
        past = (datetime.now(UTC) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%MZ")
        long_ago = (datetime.now(UTC) - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%MZ")
        (w.claims / "presence").mkdir(mode=0o700)
        stale = {"person": "Dee Example", "since": long_ago, "set_by": "scout", "question": Q, "ends": past}
        w.mark_path("dee-example").write_text(json.dumps(stale), encoding="utf-8")
        self.expect(w.run("check", "Dee Example", agent="ranger"), 0, "WORKING Dee Example until open")
        self.assertTrue(w.mark_path("dee-example").exists(), "check must not write")
        # A write about ANOTHER person is the next write; it deletes the expired mark.
        self.expect(w.run("presence", "clear", "Ada Example", "--source", SRC, agent="ranger"), 0,
                    "UNCHANGED Ada Example")
        self.assertFalse(w.mark_path("dee-example").exists())
        # A temp file a killed writer left over an hour ago goes too; a fresh one stays.
        orphan = w.claims / "presence" / ".dee-example.json.4242.0123456789ab.tmp"
        fresh = w.claims / "presence" / ".dee-example.json.4243.0123456789ab.tmp"
        for f in (orphan, fresh):
            f.write_text("{", encoding="utf-8")
        os.utime(orphan, (time.time() - 7200,) * 2)
        self.expect(w.run("presence", "clear", "Ada Example", "--source", SRC), 0, "UNCHANGED Ada Example")
        self.assertEqual((orphan.exists(), fresh.exists()), (False, True))

    def test_clear_with_no_mark_is_unchanged(self):
        w = World(self)
        self.expect(w.run("presence", "clear", "Dee Example", "--source", SRC), 0, "UNCHANGED Dee Example")
        self.assertFalse((w.claims / "presence").exists(), "a clear with nothing to clear creates nothing")
        self.expect_start(w.run("presence", "set", "Dee Example", "--question", Q), 0, "MARKED ")
        self.expect_start(w.run("presence", "clear", "dee example", "--source", SRC), 0, "CLEARED ")
        self.expect(w.run("presence", "clear", "Dee Example", "--source", SRC), 0, "UNCHANGED Dee Example")

    def test_set_outside_hours_or_absent_is_skipped(self):
        w = World(self, rows={"Nap Example": ("", "UTC", "mon-sun", "00:00-00:01")})
        now = datetime.now(UTC)
        if now.hour == 0 and now.minute == 0:
            self.skipTest("the one working minute of the fixture is now")
        self.expect(w.run("presence", "set", "Nap Example", "--question", Q), 0,
                    "SKIPPED Nap Example: outside their hours")
        w.write_rows({"Dee Example": ROWS["Dee Example"]})
        self.expect_start(w.run("absence", "add", "Dee Example", "--from", "2026-01-01", "--until", "open",
                                "--kind", "sick", "--source", SRC, agent="scribe"), 0, "ADDED ")
        self.expect(w.run("presence", "set", "Dee Example", "--question", Q), 0,
                    "SKIPPED Dee Example: absence dee-example-2026-01-01 sick")
        self.assertFalse(w.mark_path("dee-example").exists())

    def test_presence_directory_survives_claim_prune(self):
        w = World(self)
        self.expect_start(w.run("presence", "set", "Dee Example", "--question", Q), 0, "MARKED ")
        old = time.time() - 40 * 86400
        claim = w.claims / "CEXAMPLEOFF-1767000000.000100"
        claim.write_text("agent: scout\nclaimed: 2026-01-01T00:00:00Z\n", encoding="utf-8")
        for p in (claim, w.claims / "presence", w.mark_path("dee-example")):
            os.utime(p, (old, old))
        env = w.env("scout")
        p = subprocess.run([sys.executable, "-B", str(CLAIM), "prune", "--older-than", "1", "--dir",
                            str(w.claims)], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "PRUNED 1"), p.stderr)
        self.assertFalse(claim.exists(), "the control: prune ran and deleted the old claim")
        self.assertTrue(w.mark_path("dee-example").is_file(), "prune deleted a mark")
        self.expect_start(w.run("check", "Dee Example", agent="ranger"), 1, "OFF Dee Example until unknown")


class DefaultHours(Case):
    def test_default_hours_person_beside_a_row_person(self):
        w = World(self, rows=dict(ROWS, **{"Row Example": ("", "America/Chicago", "mon-fri",
                                                           "09:00-18:00")}))
        # Monday 2027-01-04 10:00 Chicago; then 20:00.
        for who, suffix in (("Zed Example", SUFFIX), ("Row Example", "")):
            self.expect(w.run("check", who, "--at", "2027-01-04T16:00Z"), 0,
                        f"WORKING {who} until 2027-01-05T00:00Z{suffix}")
            self.expect(w.run("check", who, "--at", "2027-01-05T02:00Z"), 1,
                        f"OFF {who} until 2027-01-05T15:00Z (outside hours){suffix}")
        hours, ends = window_around_now()
        w.write_config(hours)
        w.write_rows(dict(ROWS, **{"Row Example": ("", hours["time_zone"], hours["days"], hours["hours"])}))
        for who, suffix in (("Zed Example", SUFFIX), ("Row Example", "")):
            rc, lines, err = w.run("presence", "set", who, "--question", Q, agent="scout")
            self.assertEqual(rc, 0, err)
            self.assertTrue(lines[0].startswith("MARKED ") and lines[0].endswith(suffix), lines)
            mark = json.loads(lines[0][len("MARKED "):len(lines[0]) - len(suffix)])
            self.assertEqual(mark["ends"], ends)
            self.expect(w.run("check", who, agent="ranger"), 1,
                        f"OFF {who} until {ends} (marked offline since {mark['since']}, set by scout){suffix}")
            self.expect(w.run("presence", "set", who, "--question", Q, agent="ranger"), 0,
                        f"UNCHANGED {who}{suffix}")
        stored = json.loads(w.mark_path("zed-example").read_text())
        self.expect(w.run("presence", "clear", "zed example", "--source", SRC), 0,
                    f"CLEARED {json.dumps(stored, separators=(', ', ': '))}{SUFFIX}")

    def test_a_row_added_replaces_the_default_at_once(self):
        w = World(self)
        self.expect(w.run("check", "Eve Example", "--at", "2027-01-04T16:00Z"), 0,
                    f"WORKING Eve Example until 2027-01-05T00:00Z{SUFFIX}")
        w.write_rows(dict(ROWS, **{"Eve Example": ("", "Asia/Tokyo", "mon-fri", "09:00-17:00")}))
        self.expect(w.run("check", "Eve Example", "--at", "2027-01-04T16:00Z"), 1,
                    "OFF Eve Example until 2027-01-05T00:00Z (outside hours)")
        self.expect(w.run("check", "eve example", "--at", "2027-01-05T01:00Z"), 0,
                    "WORKING Eve Example until 2027-01-05T08:00Z")

    def test_default_hours_lines_on_refusal_and_absences(self):
        w = World(self)
        self.expect(w.run("absence", "add", "Zed Example", "--from", "2027-01-04", "--until", "2027-01-03",
                          "--kind", "vacation", "--source", SRC, agent="scribe"), 2,
                    f"refusing: --until 2027-01-03 is not after --from 2027-01-04{SUFFIX}")
        lines = self.expect_start(w.run("absence", "add", "Zed Example", "--from", "2027-01-04", "--until",
                                        "2027-01-08", "--kind", "vacation", "--source", SRC, agent="scribe"),
                                  0, "ADDED ")
        self.assertTrue(lines[0].endswith(SUFFIX), lines)
        entry = json.loads(lines[0][len("ADDED "):-len(SUFFIX)])
        # Chicago midnight: the default hours' zone keys the whole days.
        self.assertEqual((entry["id"], entry["from"], entry["until"]),
                         ("zed-example-2027-01-04", "2027-01-04T06:00Z", "2027-01-09T06:00Z"))


class ClaimsDir(Case):
    def test_resolves_the_directory_claim_py_resolves(self):
        """availability.py and chat-transport's claim.py read ONE host.json and must
        name ONE claims directory, or marks land where claim.py's prune and every
        check of the directory never look. The claims_dir value is built so that
        each plausible second parser names a DIFFERENT EXISTING directory, so a
        drifted copy writes its mark there rather than failing loudly: `~` (both
        expand it), a symlink followed by `..` (claim.py normalises lexically; the
        unnormalised path resolves beside the link's target) and a `$VAR` (claim.py
        leaves it; an expandvars would not). claim.py's answer is read from claim.py
        itself, never restated here; the first assertion pins this case's premise,
        so a claim.py that changed its expansion reds here, not as a false pass."""
        w = World(self)
        home = w.tmp / "home"
        (home / "real" / "deep").mkdir(parents=True)
        (home / "link").symlink_to(home / "real" / "deep")
        lexical = home / "claims-$AVAILABILITY_TEST_VAR"
        physical = home / "real" / "claims-$AVAILABILITY_TEST_VAR"
        expanded = home / "claims-expanded"
        for d in (lexical, physical, expanded):
            d.mkdir(mode=0o700)
        _testkit.write_json(w.host, {"schema": 1, "agents_root": str(w.agents), "fleet_checkout": str(FLEET_ROOT),
                                     "claims_dir": "~/link/../claims-$AVAILABILITY_TEST_VAR"})
        extra = {"AVAILABILITY_TEST_VAR": "expanded"}
        p = subprocess.run([sys.executable, "-B", "-c",
                            "import importlib.util, sys\n"
                            "s = importlib.util.spec_from_file_location('fleet_claim', sys.argv[1])\n"
                            "m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
                            "print(m.require_dir(m.configured_dir()))", str(CLAIM)],
                           capture_output=True, text=True, env=dict(w.env("scout"), **extra), timeout=120)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, str(lexical)), p.stderr)
        rc, lines, err = w.run("presence", "set", "Dee Example", "--question", Q, extra_env=extra)
        self.assertEqual(rc, 0, (lines, err))
        self.assertTrue(lines and lines[0].startswith("MARKED "), lines)
        landed = sorted(str(d) for d in (lexical, physical, expanded, w.claims)
                        if (d / "presence" / "dee-example.json").exists())
        self.assertEqual(landed, [str(lexical)])
        self.expect(w.run("validate", extra_env=extra), 0, "VALID")


class InstallCheck(Case):
    def run_check(self, w):
        p = subprocess.run([sys.executable, "-B", str(CHECK)], capture_output=True, text=True,
                           env=w.env("scout"), cwd=w.tmp, timeout=120)
        return p.returncode, p.stdout.strip().splitlines(), p.stderr

    def test_check_valid_broken_and_absent(self):
        w = World(self)
        rc, lines, err = self.run_check(w)
        self.assertEqual(rc, 0, (lines, err))
        self.assertTrue(lines[0].startswith("OK: "), lines)
        w.write_rows(dict(ROWS, **{"Bad Example": ("", "UTC", "mon-fri", "9-5")}))
        rc, lines, err = self.run_check(w)
        self.assertEqual(rc, 1, (lines, err))
        self.assertIn("'9-5' is not HH:MM-HH:MM", lines[0])
        (w.context / "config.json").unlink()
        rc, lines, err = self.run_check(w)
        self.assertEqual(rc, 2, (lines, err))
        self.assertTrue(lines[0].startswith("NOT INSTALLED: "), lines)

    def test_check_names_a_narrower_chase_window(self):
        """Each narrowed key, and the fleet default (no blocker_chase at all), is
        exit 1 naming EXACTLY the narrowed keys; the days are judged as a set, so a
        reordered full week is open. An unreadable manifest is NO VERDICT."""
        w = World(self)
        week = OPEN_WINDOW["days"]
        cases = [
            (dict(OPEN_WINDOW, days=week[:6]), ["days"]),
            (dict(OPEN_WINDOW, start="08:00"), ["start"]),
            (dict(OPEN_WINDOW, end="22:00"), ["end"]),
            (None, ["days", "start", "end"]),
            (dict(OPEN_WINDOW, days=list(reversed(week))), []),
        ]
        for chase, narrowed in cases:
            with self.subTest(chase=chase):
                _testkit.make_install(w.install, w.manifest(chase))
                rc, lines, err = self.run_check(w)
                if not narrowed:
                    self.assertEqual(rc, 0, (lines, err))
                    continue
                self.assertEqual(rc, 1, (lines, err))
                self.assertTrue(lines[0].startswith("NOT CURRENT (version "), lines)
                named = [k for k in ("days", "start", "end") if f"house_rules.blocker_chase.{k} is" in lines[0]]
                self.assertEqual(named, narrowed, lines)
        (w.install / ".claude" / "fleet.json").write_text("{", encoding="utf-8")
        rc, lines, err = self.run_check(w)
        self.assertEqual(rc, 1, (lines, err))
        self.assertTrue(lines[0].startswith("NO VERDICT: the install manifest's blocker_chase window"), lines)

    def test_check_refuses_the_example_config_and_runs_under_bash(self):
        w = World(self)
        shutil.copyfile(HERE / "config.example.json", w.context / "config.json")
        rc, lines, err = self.run_check(w)
        self.assertEqual(rc, 1, (lines, err))
        self.assertIn("Area/City", lines[0])
        p = subprocess.run(["bash", str(CHECK)], capture_output=True, text=True, env=w.env("scout"),
                           cwd=w.tmp, timeout=120)
        self.assertEqual((p.returncode, p.stdout.strip().splitlines()), (rc, lines), p.stderr)

    def test_example_twins_are_a_working_instance(self):
        w = World(self)
        shutil.copyfile(HERE / "working-hours.example.md", w.hours)
        shutil.copyfile(HERE / "absences.example.json", w.absences)
        self.expect(w.run("validate"), 0, "VALID")
        self.expect(w.run("check", "Ada Example", "--at", "2027-01-05T10:00Z"), 1,
                    "OFF Ada Example until 2027-01-11T08:00Z (absence ada-example-2027-01-04 vacation)")
        self.expect(w.run("check", "Cy Example", "--at", "2027-01-08T05:00Z"), 0,
                    "WORKING Cy Example until 2027-01-08T12:00Z")
        # Friday 19:30 in Kolkata (+05:30), inside the second of two ranges; then his open sick leave.
        self.expect(w.run("check", "Ben Example", "--at", "2026-12-18T14:00Z"), 0,
                    "WORKING Ben Example until 2026-12-18T18:00Z")
        self.expect(w.run("check", "Ben Example", "--at", "2027-01-04T14:00Z"), 1,
                    "OFF Ben Example until unknown (absence ben-example-2026-12-21 sick)")


if __name__ == "__main__":
    unittest.main(verbosity=2)

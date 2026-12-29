#!/usr/bin/env python3
"""machines.py: what a look at a machine reads and what a graph makes of the stored rows. No database and no other machine.

The PROBE runs for real on the system this test runs on, so a run on Linux covers the one half of it and a run on macOS the
other. What it makes of the readings is checked for both everywhere, with readings that were made up. All names, times and
numbers of the stored rows are invented.

Run: python3 .claude/skills/process-statistics/machines.test.py [-k <name>]
"""
import contextlib
import io
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(os.path.realpath(__file__)).parent))
import machines  # noqa: E402

START = datetime(2027, 1, 11, 9, 0, tzinfo=timezone.utc)
HERE = {"name": "Here", "storage_path": "/"}
GOOD = {"seconds_since_start": 9, "processor_core_count": 2, "processor_busy_seconds_counter": 1, "processor_total_seconds_counter": 18,
        "memory_total_bytes": 100, "memory_used_bytes": 40, "storage_total_bytes": 1000, "storage_used_bytes": 900}


def row(seconds, since_start, busy, total, machine="Server", **more):
    """A row of the look so many seconds after START. Two cores, so 300 seconds are 600 of the processor."""
    return {**GOOD, "machine": machine, "measured_at": f"{START + timedelta(seconds=seconds):%Y-%m-%d %H:%M:%S}", "not_measured_because": None,
            "seconds_since_start": since_start, "processor_busy_seconds_counter": busy, "processor_total_seconds_counter": total, **more}


def silent(seconds, machine="Server", because=machines.UNREACHABLE):
    return {**row(seconds, None, None, None, machine), **dict.fromkeys(machines.NUMBERS), "not_measured_because": because}


def percents(*rows, step=300, start=START, machine="Server"):
    return {n: p["processor_busy_percent"] for n, p in machines.machine_use(rows, start, step).get(machine, {}).items()}


class Processor(unittest.TestCase):
    """The rules of the average, one after the other."""

    def test_between_two_looks_it_is_what_the_counters_gained(self):
        self.assertEqual(percents(row(0, 10_000, 5000, 20_000), row(300, 10_300, 5150, 20_600), row(600, 10_600, 5150, 21_200)), {0: None, 1: 25, 2: 0})

    def test_the_first_look_at_a_machine_that_runs_for_long_has_none(self):
        self.assertEqual(percents(row(0, 10_000, 5000, 20_000)), {0: None})

    def test_after_a_restart_it_counts_from_the_start_of_the_machine(self):
        self.assertEqual(percents(row(0, 10_000, 5000, 20_000), row(300, 100, 50, 200)), {0: None, 1: 25})

    def test_also_when_its_counters_are_past_the_ones_of_the_look_before(self):
        """The control: 145 - 5 of 580 - 10 would be another number."""
        self.assertEqual(percents(row(0, 70, 5, 10), row(300, 290, 145, 580)), {0: 50, 1: 25})

    def test_two_restarts_in_a_row(self):
        self.assertEqual(percents(row(0, 10_000, 5000, 20_000), row(300, 200, 100, 400), row(600, 100, 20, 200), row(900, 400, 140, 800)),
                         {0: None, 1: 25, 2: 10, 3: 20}, "the last one counts from the look before, not from the start again: that would be 17.5")

    def test_a_restart_just_before_the_look_has_none_and_nothing_of_the_time_before_it_stands_in_the_next(self):
        self.assertEqual(percents(row(0, 10_000, 5000, 20_000), row(300, 20, 40, 40), row(600, 320, 160, 640)), {0: None, 1: None, 2: 25})

    def test_one_missed_look_still_gives_an_average_and_two_give_none(self):
        self.assertEqual(percents(row(0, 10_000, 5000, 20_000), silent(300), row(600, 10_600, 5300, 21_200)), {0: None, 2: 25})
        self.assertEqual(percents(row(0, 10_000, 5000, 20_000), silent(300), row(900, 10_900, 5300, 21_800), row(1200, 11_200, 5450, 22_400)),
                         {0: None, 3: None, 4: 25})

    def test_the_first_look_soon_after_a_start_has_one_and_a_later_one_has_none(self):
        self.assertEqual(percents(row(0, machines.LONGEST_SECS, 330, 1320)), {0: 25})
        self.assertEqual(percents(row(0, machines.LONGEST_SECS + 1, 330, 1320)), {0: None})

    def test_a_counter_that_begins_again_gives_none_once_and_never_a_number_below_0(self):
        self.assertEqual(percents(row(0, 10_000, 5000, 20_000), row(300, 10_300, 5150, 600), row(600, 10_600, 5300, 1200)), {0: None, 1: None, 2: 25})
        self.assertEqual(percents(row(0, 10_000, 5000, 20_000), row(300, 10_300, 10, 20_600)), {0: None, 1: None})

    def test_a_machine_that_is_busy_all_the_time_has_100_and_not_none(self):
        """Large decimals whose differences are the same differ by a billionth, and an idle counter can go back by a tick."""
        self.assertGreater(11754320.06 - 11753670.36, 13561252.68 - 13560602.98, "the control: as they are, more was busy than there was")
        self.assertEqual(percents(row(0, 10_000, 11753670.36, 13560602.98), row(300, 10_300, 11754320.06, 13561252.68)), {0: None, 1: 100})
        self.assertEqual(percents(row(0, 10_000, 5000, 20_000), row(300, 10_300, 5600, 20_599.99)), {0: None, 1: 100})
        self.assertEqual(percents(row(0, 10_000, 5000, 20_000), row(300, 10_300, 5602, 20_600)), {0: None, 1: None})

    def test_two_looks_at_once_make_no_average_of_a_second(self):
        """The look one second later has none, and the next is measured from the look before both."""
        self.assertEqual(percents(row(0, 10_000, 5000, 20_000), row(300, 10_300, 5150, 20_600), row(301, 10_301, 5152, 20_602), row(600, 10_600, 5300, 21_200),
                                  step=1), {0: None, 300: 25, 301: None, 600: 25})

    def test_machines_do_not_count_for_each_other(self):
        rows = [row(0, 10_000, 5000, 20_000), row(0, 500, 0, 10, "Mac"), row(300, 10_300, 5150, 20_600), row(300, 800, 300, 610, "Mac")]
        self.assertEqual((percents(*rows), percents(*rows, machine="Mac")), ({0: None, 1: 25}, {0: 0, 1: 50}))


class Points(unittest.TestCase):
    def test_a_point_holds_every_look_of_its_time(self):
        rows = [row(-300, 9700, 4990, 19_400), row(0, 10_000, 5000, 20_000, memory_used_bytes=30, memory_total_bytes=90),
                row(300, 10_300, 5150, 20_600, memory_used_bytes=10),       # the highest is not the newest, and the total is the newest
                row(600, 10_600, 5450, 21_200, memory_used_bytes=80, memory_total_bytes=200, storage_used_bytes=901)]
        self.assertEqual(machines.machine_use(rows, START, 600), {"Server": {
            0: {"processor_core_count": 2, "processor_busy_percent": 100 * 160 / 1200, "highest_processor_busy_percent": 25,
                "memory_total_bytes": 100, "memory_used_bytes": 20, "highest_memory_used_bytes": 30,
                "storage_total_bytes": 1000, "storage_used_bytes": 900, "highest_storage_used_bytes": 900},
            1: {"processor_core_count": 2, "processor_busy_percent": 50, "highest_processor_busy_percent": 50,
                "memory_total_bytes": 200, "memory_used_bytes": 80, "highest_memory_used_bytes": 80,
                "storage_total_bytes": 1000, "storage_used_bytes": 901, "highest_storage_used_bytes": 901}}})

    def test_ten_minutes_count_twice_as_much_as_five(self):
        """Half busy for 10 minutes, because one look was missed, and idle for 5. The average of the two percents would be 25."""
        rows = [row(0, 10_000, 5000, 20_000), row(600, 10_600, 5600, 21_200), row(900, 10_900, 5600, 21_800)]
        self.assertAlmostEqual(percents(*rows, step=3600)[0], 100 / 3)

    def test_where_nobody_measured_there_is_no_point_and_no_0(self):
        rows = [row(0, 10_000, 5000, 20_000), silent(300), silent(300, "Mac"), row(1200, 11_200, 5000, 22_400)]
        use = machines.machine_use(rows, START, 300)
        self.assertEqual({m: [*points] for m, points in use.items()}, {"Server": [0, 4]})

    def test_the_order_of_the_rows_does_not_matter(self):
        rows = [row(300 * n, 10_000 + 300 * n, 5000 + 150 * n, 20_000 + 600 * n) for n in range(5)]
        self.assertEqual(percents(*reversed(rows)), percents(*rows))

    def test_a_year_is_read_in_a_few_seconds(self):
        rows = [row(300 * n, 10_000 + 300 * n, 5000 + 150 * n, 20_000 + 600 * n) for n in range(365 * 288)]
        began = time.process_time()
        use = machines.machine_use(rows, START, 86_400)
        self.assertLess(time.process_time() - began, 10)
        self.assertEqual((len(use["Server"]), {round(p["processor_busy_percent"], 6) for p in use["Server"].values()}), (365, {25.0}))


class Look(unittest.TestCase):
    def ask(self, command, machine=HERE):
        err = io.StringIO()
        with mock.patch.object(machines, "command_for", return_value=command), contextlib.redirect_stderr(err):
            answer = machines.ask(machine)
        return answer, err.getvalue()

    def test_what_this_machine_says_is_what_its_own_tools_say(self):
        """Two looks around a second of work, against the system's own words about it."""
        first, reason = machines.ask(HERE)
        self.assertIsNone(reason)
        until = time.monotonic() + 1.5
        while time.monotonic() < until:
            pass
        second, _ = machines.ask(HERE)
        self.assertEqual({*second}, {*machines.NUMBERS})
        self.assertEqual(second["processor_core_count"], os.cpu_count())
        gained = {f: second[f] - first[f] for f in machines.NUMBERS}
        cores_awake = gained["processor_total_seconds_counter"] / os.cpu_count()
        self.assertTrue(1 <= cores_awake <= 30, gained)
        self.assertGreaterEqual(gained["processor_busy_seconds_counter"], 1, "one core was busy all the time")
        disk = os.statvfs("/")
        self.assertEqual(second["storage_total_bytes"], disk.f_blocks * disk.f_frsize)
        self.assertAlmostEqual(second["storage_used_bytes"], (disk.f_blocks - disk.f_bavail) * disk.f_frsize, delta=5e9)
        if platform.system() == "Linux":
            said = dict(line.split(":") for line in Path("/proc/meminfo").read_text().splitlines())
            total = int(said["MemTotal"].split()[0]) * 1024
            up = float(Path("/proc/uptime").read_text().split()[0])
        else:
            total = int(subprocess.run(["/usr/sbin/sysctl", "-n", "hw.memsize"], capture_output=True, check=True).stdout)
            boot = subprocess.run(["/usr/sbin/sysctl", "-n", "kern.boottime"], capture_output=True, text=True, check=True).stdout
            up = time.time() - int(boot.split("sec = ")[1].split(",")[0])
        self.assertEqual(second["memory_total_bytes"], total)
        self.assertTrue(0.01 * total < second["memory_used_bytes"] < total)
        self.assertAlmostEqual(second["seconds_since_start"], up, delta=60)

    def told(self, system, **instead):
        """What PROBE makes of these readings. Each text that is replaced has to be in it, or the case would read this machine."""
        probe = machines.PROBE
        for old, new in {"platform.system()": repr(system), 'os.sysconf("SC_CLK_TCK")': "100", **instead}.items():
            self.assertIn(old, probe)
            probe = probe.replace(old, new)
        done = subprocess.run([sys.executable, "-I", "-", "/"], input=probe, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        said = json.loads(done.stdout)
        return [said[f] for f in ("seconds_since_start", "processor_busy_seconds_counter", "processor_total_seconds_counter", "memory_total_bytes", "memory_used_bytes")]

    def test_which_times_are_busy_and_which_memory_is_used(self):
        """Each number has a digit of its own, so a sum shows what is in it. A real machine only shows that it is about right."""
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "stat").write_text("cpu  100 2000 30000 400000 5000000 60000000 700000000 8000000000 90000000000 100000000000\ncpu0 1 1 1 1 1 1 1 1 1 1\n")
            (folder / "meminfo").write_text("MemTotal:       9000 kB\nMemFree:         100 kB\nMemAvailable:   2000 kB\nHugePages_Total:       0\n")
            self.assertEqual(self.told("Linux", **{'"/proc/stat"': repr(str(folder / "stat")), '"/proc/meminfo"': repr(str(folder / "meminfo")),
                                                   "time.clock_gettime(time.CLOCK_BOOTTIME)": "77.9"}),
                             [77, 87600321.0, 87654321.0, 9000 * 1024, 7000 * 1024], "all but idle and disk wait; guest times are in user and nice already")
            for name, says in (("vm_stat", 'Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free:                 5.\nPages active:    70000.\nPages wired down:        2000.\n'
                                'Pages purgeable:       1.\n"Translation faults":  900000.\nFile-backed pages:     60000.\nAnonymous pages:   300.\nPages stored in compressor:   800000.\nPages occupied by compressor:  10000.\n'),
                               ("sysctl", "34359738368\n")):
                (folder / name).write_text(f"#!/bin/sh\ncat <<'END'\n{says}END\n")
                (folder / name).chmod(0o700)
            fake = ("type('Library', (), {'mach_host_self': staticmethod(lambda: 1), 'host_statistics': staticmethod(lambda host, kind, ticks, count: "
                    "ticks.__setitem__(slice(0, 4), (100, 2000, 30000, 400000)) if kind == 3 else 1)})")
            self.assertEqual(self.told("Darwin", **{"ctypes.CDLL(None)": fake, "/usr/bin/vm_stat": str(folder / "vm_stat"), "/usr/sbin/sysctl": str(folder / "sysctl"),
                                                    "time.clock_gettime(time.CLOCK_MONOTONIC_RAW)": "77.9"}),
                             [77, 4021.0, 4321.0, 34359738368, 16384 * (300 - 1 + 2000 + 10000)], "user, system and nice; anonymous, wired and compressed without purgeable")

    def test_every_other_answer_is_no_numbers_and_one_of_three_words(self):
        there = {**HERE, "ssh": "ada@mac.example.com"}
        for command, machine, reason in (
                (["sh", "-c", "exit 255"], there, "unreachable"), (["sh", "-c", "exit 255"], HERE, "unreadable_answer"),
                (["sh", "-c", "echo ada@10.0.0.7 >&2; exit 1"], there, "unreadable_answer"), (["/nowhere/python3"], HERE, "unreadable_answer"),
                ([sys.executable, "-c", "print('[' * 200_000)"], there, "unreadable_answer"), (["echo", "Welcome"], there, "unreadable_answer"), (["echo", "[1]"], there, "unreadable_answer"), (["true"], there, "unreadable_answer")):
            answer, log = self.ask(command, machine)
            self.assertEqual(answer, (None, reason), command)
            self.assertTrue(log.startswith("Here: "), "the log says more")

    def test_a_number_that_cannot_be_right_is_none(self):
        self.assertEqual(self.ask(["echo", json.dumps(GOOD)])[0], (GOOD, None), "the control")
        for wrong in ({"memory_used_bytes": -1}, {"memory_used_bytes": 101}, {"storage_total_bytes": 0, "storage_used_bytes": 0}, {"processor_core_count": "2"},
                      {"processor_busy_seconds_counter": 19}, {"seconds_since_start": None}, {"memory_total_bytes": True}, {"processor_total_seconds_counter": float("nan")},
                      # and what no database takes into its field: one such machine would cost the others their rows
                      {"storage_total_bytes": 10 ** 30}, {"processor_core_count": 2.5}, {"processor_total_seconds_counter": float("inf")}):
            answer, log = self.ask(["echo", json.dumps({**GOOD, **wrong})])
            self.assertEqual(answer, (None, "unreadable_answer"), wrong)
            self.assertIn([*wrong][-1].split("_")[0], log)
        self.assertEqual(self.ask(["echo", json.dumps({k: v for k, v in GOOD.items() if k != "memory_used_bytes"})])[0], (None, "unreadable_answer"))

    def test_one_that_hangs_holds_up_nobody(self):
        commands = {"Hangs": ["sleep", "60"], "Off": ["sh", "-c", "exit 255"], "Good": ["echo", json.dumps(GOOD)]}
        began = time.monotonic()
        came = []
        with mock.patch.object(machines, "command_for", lambda m: commands[m["name"]]), mock.patch.object(machines, "LOOK_SECS", 4), contextlib.redirect_stderr(io.StringIO()):
            for r in machines.look_at([{**HERE, "name": n, "ssh": "x"} for n in commands], "2027-01-11 09:00:00"):
                came.append((r["machine"], r["not_measured_because"], time.monotonic() - began))
                self.assertEqual([*r], ["machine", "measured_at", "not_measured_because", *machines.NUMBERS])
                self.assertEqual({r[f] for f in machines.NUMBERS} == {None}, r["machine"] != "Good")
        self.assertEqual({(m, why) for m, why, _ in came}, {("Hangs", "timed_out"), ("Off", "unreachable"), ("Good", None)})
        self.assertEqual(came[-1][0], "Hangs")
        self.assertLess(came[1][2], 3, "the others were there before it was given up")
        self.assertLess(came[2][2], 15)

    def test_the_way_to_another_machine(self):
        """What ssh would run there, run by a shell here, with a python3 that says what it got."""
        *ssh, target, there = machines.command_for({"name": "Mac", "ssh": "ada@mac.example.com", "storage_path": "/Volumes/It's big"})
        self.assertEqual((ssh[0], target), ("ssh", "ada@mac.example.com"))
        self.assertIn("BatchMode=yes", ssh, "it never asks for a password")
        self.assertIn("exec /usr/bin/python3 -I - ", there)
        said = subprocess.run(["sh", "-c", there.replace("exec /usr/bin/python3", f"exec {sys.executable}").replace("/usr/bin/xcode-select", "true")],
                              input=b"import sys; print(sys.argv[1:])", capture_output=True, timeout=60)
        self.assertEqual((said.returncode, said.stdout.decode().strip()), (0, str(["/Volumes/It's big"])), said.stderr)
        mac = there.replace('"$(uname)"', "Darwin")
        self.assertEqual(subprocess.run(["sh", "-c", mac.replace("/usr/bin/xcode-select", "false")], input=b"", capture_output=True, timeout=60).returncode, 1,
                         "a Mac without Apple's tools: python3 is not called")

    def test_a_line_for_the_log(self):
        before = [row(0, 10_000, 5000, 20_000), row(0, 1, 1, 1, "Mac")]
        self.assertEqual(machines.in_words(row(300, 10_300, 5150, 20_600), before), "Server: processor 25.0 %, memory 40.0 %, storage 90.0 %")
        self.assertEqual(machines.in_words(row(300, 10_300, 5150, 20_600), []), "Server: processor not known yet, memory 40.0 %, storage 90.0 %")
        self.assertEqual(machines.in_words(silent(300), before), "Server: unreachable")


class Config(unittest.TestCase):
    def test_what_is_wrong_in_the_list_is_named(self):
        there = {"name": "Mac", "ssh": "ada@mac.example.com", "storage_path": "/Users"}
        self.assertEqual(machines.findings([HERE, there]), [], "the control")
        for wrong, says in (([], "at least one"), ({}, "at least one"), (None, "at least one"), (["Server"], "entry 1"), ([HERE, {**there, "name": " "}], "entry 2"),
                            ([{**HERE, "port": "22"}], "entry 1"), ([{"name": "Server"}], "entry 1"), ([{**HERE, "name": 7}], "entry 1"),
                            ([{**HERE, "ssh": None}], "entry 1"), ([{**HERE, "storage_path": "home"}], "does not begin with /"),
                            ([{**HERE, "ssh": "-oProxyCommand=x"}], "for an option"), ([HERE, {**there, "name": "Here"}], "'Here' twice")):
            [found] = machines.findings(wrong)
            self.assertIn(says, found)


if __name__ == "__main__":
    unittest.main()

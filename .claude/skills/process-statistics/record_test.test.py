#!/usr/bin/env python3
"""Regression guard for record_test.sh: what a queue script may expect of it, and what it must never do to a test run.

Every case runs real bash scripts, built here like the queue scripts of an install, against the real recorder and a real
database in a temporary host (Case of process_statistics.test.py), or against a stand-in recorder where one has to hang.

CONTROLS. A rule that a case could pass by luck has one: the same script with that one rule taken out of record_test.sh
(`without()`, which fails when the text it removes is not there), and it must show the damage. When a control passes,
the case above it measures nothing.

`bash` is the one on PATH: 3.2 on macOS, where these cases run too.

Run: python3 .claude/skills/process-statistics/record_test.test.py [-k <name>]
"""
import contextlib
import importlib.util
import os
import re
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(os.path.realpath(__file__)).parent
_spec = importlib.util.spec_from_file_location("process_statistics_test", HERE / "process_statistics.test.py")
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)

# A script in which a check waits: its own lock (a flock on descriptor 9, which python takes because macOS has no
# flock command), one EXIT trap that says "ended" and then gives the place back, and the command it was given.
LANE = """#!/usr/bin/env bash
set -euo pipefail
. "{record}"
place="$1"; shift
cleanup() {{ exec 9>&-; echo cleaned; }}
trap 'record_test ended; cleanup' EXIT
record_test joined "$@"
exec 9>"$place"
waited=0
until python3 -c 'import fcntl; fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)' 2>/dev/null; do
  waited=$((waited + 1))
  if [ "$waited" -gt "${{TRIES:-200}}" ]; then record_test gave-up; echo NOTHING RAN; exit 75; fi
  sleep 0.1
done
record_test started
wait
rc=0
"$@" 9>&- || rc=$?
record_test result "$rc"
exit "$rc"
"""
HANGS = """import sys, time
open(sys.argv[0] + ".calls", "a").write(sys.argv[3] + "\\n")
time.sleep(12 if sys.argv[3] != "ended" else 0)
"""


class Case(base.Case):
    def setUp(self):
        super().setUp()
        self.d = self.folder("dark-mode")

    def script(self, name, text=LANE, record=HERE / "record_test.sh"):
        f = self.tmp / name
        f.write_text(text.replace("{record}", str(record)).replace("{{", "{").replace("}}", "}"))
        return str(f)

    def without(self, *pairs, program=None):
        """The path of a record_test.sh in which each `old` is `new`, beside the real recorder or a stand-in."""
        folder = self.tmp / f"record-{len(list(self.tmp.glob('record-*')))}"
        folder.mkdir()
        text = (HERE / "record_test.sh").read_text()
        for old, new in pairs:
            self.assertEqual(text.count(old), 1, f"record_test.sh no longer has {old!r}: repair this control")
            text = text.replace(old, new)
        (folder / "record_test.sh").write_text(text)
        (folder / "process_statistics.py").write_text(program or (
            f"import runpy, sys\nsys.argv[0] = {str(HERE / 'process_statistics.py')!r}\n"
            "runpy.run_path(sys.argv[0], run_name='__main__')\n"))
        return folder / "record_test.sh"

    def start(self, *argv, cwd=None, **env):
        p = subprocess.Popen(["bash", *map(str, argv)], cwd=cwd or self.d, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, start_new_session=True, env={**{k: v for k, v in os.environ.items() if not k.startswith("PROCESS_STATISTICS_")}, **env})
        self.addCleanup(self.stop, p)
        return p

    @staticmethod
    def stop(p):
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):       # macOS: "not permitted" where only ended processes are left in it
            pass
        p.wait()
        for f in (p.stdout, p.stderr):
            if f:
                f.close()

    def run_it(self, *argv, code=0, **env):
        p = self.start(*argv, **env)
        out, err = p.communicate(timeout=60)
        self.assertEqual((p.returncode, err), (code, ""), out)
        return out

    def settled(self, want, fields="phase, started_at IS NOT NULL, ended_at IS NOT NULL", secs=15, of=None):
        """The rows of test_runs, or the one of this script, once they are `want`: what goes in the background arrives a moment later."""
        its = f"WHERE test_run_id LIKE '%-{of.pid}'" if of else ""
        until = time.monotonic() + secs
        while True:
            rows = self.rows(f"SELECT {fields} FROM test_runs {its} ORDER BY test_run_id")
            if rows == want or time.monotonic() > until:
                self.assertEqual(rows, want)
                return
            time.sleep(0.05)

    def seconds(self):
        """[(in the queue, running)] of every run, in seconds."""
        return [(q, r) for q, r in self.rows(
            "SELECT unixepoch(COALESCE(started_at, ended_at)) - unixepoch(joined_queue_at), unixepoch(ended_at) - unixepoch(started_at) "
            "FROM test_runs ORDER BY test_run_id")]

    def hold(self, place, secs):
        """Another check that has the place for so long. Returns when it has it."""
        p = subprocess.Popen([sys.executable, "-c", "import fcntl, sys, time\nf = open(sys.argv[1], 'w')\n"
                              "fcntl.flock(f, fcntl.LOCK_EX)\nprint('held', flush=True)\ntime.sleep(float(sys.argv[2]))",
                              str(place), str(secs)], stdout=subprocess.PIPE, text=True, start_new_session=True)
        self.addCleanup(self.stop, p)
        self.assertEqual(p.stdout.readline(), "held\n")


class Runs(Case):
    def test_one_run_its_queue_its_end_and_its_exit_code(self):
        lane = self.script("lane.sh")
        self.hold(self.tmp / "place", 2.5)
        out = self.run_it(lane, self.tmp / "place", "bash", "-c", "sleep 1.2; echo probe; exit 3", code=3)
        self.assertEqual(out, "probe\ncleaned\n", "it prints nothing of its own, and the script's own cleanup still happens")
        self.settled([("ada/dark-mode", "ada", "probes", 1, 1)], "assignment, agent, phase, started_at IS NOT NULL, ended_at IS NOT NULL")
        twice = self.script("twice.sh", LANE.replace("record_test joined", "trap 'record_test ended' EXIT\nrecord_test joined"))
        self.assertNotIn("cleaned", self.run_it(twice, self.tmp / "other", "true"), "the control: a second trap replaces the script's own")
        (queue, running) = self.seconds()[0]
        self.assertIn(queue, (2, 3, 4))
        self.assertIn(running, (1, 2))

    def test_a_check_for_another_folder_belongs_to_that_one(self):
        other = self.folder("other", tickets="7F9")
        self.run_it(self.script("lane.sh"), self.tmp / "place", "env", "-C", other, "true", "probe")
        self.settled([("ada/other", 1, 1)], "assignment, started_at IS NOT NULL, ended_at IS NOT NULL")

    def test_the_last_start_of_the_scripts_inside_counts(self):
        outer, inner = self.script("outer.sh"), self.script("inner.sh")
        self.hold(self.tmp / "second", 2.5)
        self.run_it(outer, self.tmp / "first", "bash", "-c", f"bash {inner} {self.tmp / 'second'} true; sleep 2.2", "probe")
        self.settled([("probes", 1, 1)])
        (queue, running), = self.seconds()
        self.assertIn(queue, (2, 3, 4), "the wait for the second place is queue, and there is one run and not two")
        self.assertGreaterEqual(running, 2, "the end is the first script's")

    def loader(self):
        """The lines SKILL.md gives a script to find record_test.sh by, as they stand there."""
        text = (HERE / "SKILL.md").read_text()
        return re.search(r"```bash\n(record_test\(\) \{ :; \}.*?)```", text, re.S).group(1)

    def test_a_lock_in_a_folder_of_its_own_does_not_touch_the_run_around_it(self):
        lock = self.script("lock.sh", "#!/usr/bin/env bash\nset -euo pipefail\n" + self.loader()
                           + '[ -n "${{MY_LOCK_DIR:-}}" ] || record_test started\n')
        body = f"sleep 2.2; bash {lock}; sleep 1"
        self.run_it(lock, MY_LOCK_DIR="own")
        for own in ("own", ""):
            self.run_it(self.script("lane.sh"), self.tmp / "place", "bash", "-c", body, "probe", MY_LOCK_DIR=own)
        self.settled([("probes", 1, 1)] * 2)
        (untouched, _), (moved, _) = self.seconds()
        self.assertLessEqual(untouched, 1)
        self.assertGreaterEqual(moved, 2, "the control: the lock in its usual folder does move the start")

    def test_the_lines_that_find_it_stop_no_script_on_a_machine_without_a_fleet(self):
        text = "#!/usr/bin/env bash\nset -euo pipefail\n" + self.loader() + \
            'record_test joined "probe"\nrecord_test started\nrecord_test ended\necho through\n'
        for host in ("none.json", "empty.json"):
            (self.tmp / "empty.json").write_text("{}")
            self.assertEqual(self.run_it(self.script("found.sh", text), FLEET_HOST_CONFIG=str(self.tmp / host)), "through\n")
        self.assertEqual(self.rows("SELECT * FROM test_runs"), [])

    def test_switched_off_it_records_nothing(self):
        self.run_it(self.script("lane.sh"), self.tmp / "place", "true", PROCESS_STATISTICS_OFF="1")
        self.run_it(self.script("lane.sh"), self.tmp / "place", "true", "probe")
        self.settled([("probes", 1, 1)])

    def test_a_host_without_a_fleet_or_an_install_records_nothing(self):
        for name, env in (("no fleet", {"HOME": str(self.tmp / "nobody"), "FLEET_HOST_CONFIG": str(self.tmp / "none.json")}),
                          ("no config", {"FLEET_CONTEXT_ROOT": str(self.tmp)}), ("no python", {"PATH": str(self.tools())})):
            with self.subTest(name):
                self.run_it(self.script("plain.sh", '#!/usr/bin/env bash\nset -eu\n. "{record}"\ntrap "record_test ended" EXIT\n'
                                        'record_test joined "$@"\nrecord_test started\n'), "true", **env)
        time.sleep(1)
        self.assertEqual(self.rows("SELECT * FROM test_runs"), [])

    def tools(self):
        """A PATH with date and dirname, and no python3."""
        d = self.tmp / "bin"
        d.mkdir()
        for name in ("date", "dirname", "bash"):
            (d / name).symlink_to(subprocess.run(["bash", "-c", f"command -v {name}"], capture_output=True, text=True).stdout.strip())
        return d


class Results(Case):
    """How the check ended, and nothing where nobody can know."""
    WHOLE = "exit_code, started_at IS NOT NULL, ended_at IS NOT NULL"

    def setUp(self):
        super().setUp()
        for one in (signal.SIGHUP, signal.SIGINT):       # started in the background these are ignored, and so by every script here
            self.addCleanup(signal.signal, one, signal.signal(one, lambda *_: None))

    def ended(self, want, lane=None, code=0, command=("true",), **env):
        p = self.start(lane or self.script("lane.sh"), self.tmp / "place", *command, **env)
        out, err = p.communicate(timeout=60)
        self.assertEqual((p.returncode, err), (code, ""), out)
        self.settled([(want, 1, 1)], self.WHOLE, of=p)

    def test_green_red_and_a_code_that_others_use_for_giving_up(self):
        for code in (0, 1, 75, 137):
            with self.subTest(code):
                self.ended(code, command=("bash", "-c", f"exit {code}"), code=code)

    def test_a_script_that_says_none_has_none(self):
        silent = self.script("silent.sh", LANE.replace('record_test result "$rc"\n', ""))
        self.ended(None, lane=silent)
        self.ended(None, lane=silent, command=("bash", "-c", "exit 3"), code=3)
        self.hold(self.tmp / "place", 20)
        self.ended(None, code=75, TRIES="5")

    def test_only_a_number_is_kept_and_the_last_one_counts(self):
        for said, want in ((("1", "x"), 1), (("x",), None), (("",), None), (("-1",), None), (("1 2",), None), (("0000",), None), (("*",), None),
                           (("1", "0"), 0), (("1", "143"), None), (("129",), None), (("130",), None)):
            with self.subTest(said):
                calls = "\n".join(f'record_test result "{x}"' for x in said)
                self.ended(want, lane=self.script("says.sh", LANE.replace('record_test result "$rc"', calls)))
        self.ended(None, lane=self.script("nothing.sh", LANE.replace('record_test result "$rc"', "record_test result")))

    def test_a_script_inside_another_has_no_say(self):
        outer, inner = self.script("outer.sh"), self.script("inner.sh")
        for inside, last in ((1, 0), (0, 1)):
            with self.subTest(inside=inside, last=last):
                body = f"bash {inner} {self.tmp / 'second'} bash -c 'exit {inside}' || :; exit {last}"
                self.ended(last, lane=outer, command=("bash", "-c", body), code=last)
        for silent, want in ((LANE.replace('record_test result "$rc"\n', ""), None), (LANE, 0)):
            self.ended(want, lane=self.script("outer.sh", silent), command=("bash", inner, self.tmp / "second", "true"))

    def test_a_number_that_was_in_the_environment_before_is_not_the_runs(self):
        silent = self.script("silent.sh", LANE.replace('record_test result "$rc"\n', ""))
        self.ended(None, lane=silent, PROCESS_STATISTICS_RESULT="0")

    def stopped(self, lane, one, group, waits, want):
        """The script's exit code once `one` was sent to it, or to it and its check, and its row is `want`."""
        p = self.start(lane, self.tmp / "place", "bash", "-c", "sleep 3", "probe")
        try:
            self.settled([(None, int(not waits), 0)], self.WHOLE, of=p)
            time.sleep(0.3)
            (os.killpg if group else os.kill)(p.pid, one)
            if group and waits and one == signal.SIGINT:
                # A bash whose `sleep` ends by itself in the moment an INT comes goes on as if the sleep had dealt with it: 9 of 250 did, and
                # none after a second one. Whoever presses Ctrl-C and sees that nothing stopped presses it again.
                with contextlib.suppress(subprocess.TimeoutExpired):
                    p.wait(timeout=3)
                if p.poll() is None:
                    os.killpg(p.pid, one)
            code = p.wait(timeout=20)
        finally:
            self.stop(p)
        self.settled([(want, int(not waits), 1)], self.WHOLE, of=p)
        return code

    def test_a_stopped_check_has_no_result(self):
        lane = self.script("lane.sh")
        python = "python3 -c 'import fcntl; fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)' 2>/dev/null"
        waiting = self.script("waiting.sh", LANE.replace(python, "false"))      # python can end with 1 at an INT, and bash waits on
        self.assertNotIn(python, Path(waiting).read_text())
        for one in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            for group in (True, False) if one != signal.SIGINT else (True,):
                for waits in (False, True):
                    with self.subTest(one.name, group=group, waits=waits):
                        self.assertNotEqual(self.stopped(waiting if waits else lane, one, group, waits, None), 0)
        self.assertEqual(self.stopped(lane, signal.SIGINT, False, False, 0), 0, "an INT to bash alone stops nothing: it waits for its check and goes on")

    def test_read_in_the_trap_a_stopped_check_would_be_green(self):
        lane = self.script("trap.sh", LANE.replace('record_test result "$rc"\n', "").replace(
            "trap 'record_test ended", "trap 'record_test result \"$?\"; record_test ended"))
        self.assertNotEqual(self.stopped(lane, signal.SIGTERM, False, False, 0), 0)

    def test_a_check_that_was_told_to_stop_first_has_no_result(self):
        """A stop of all of it can reach the check a moment before the script."""
        for how, change, want in (("with", (), None), ("without", (("      129|130|143) record_test_result=\"\" ;;\n", ""),), 143)):
            with self.subTest(line=how):
                self.ended(want, lane=self.script("lane.sh", LANE, self.without(*change)), command=("bash", "-c", "exit 143"), code=143)

    def test_an_older_program_beside_it_still_gets_the_end(self):
        strict = self.without(program="import sys\nopen(sys.argv[0] + '.calls', 'a').write(' '.join(a.split('=')[0] for a in sys.argv[1:]) + '\\n')\n")
        self.run_it(self.script("lane.sh", LANE, strict), self.tmp / "place", "true")
        calls = (strict.parent / "process_statistics.py.calls").read_text().splitlines()
        self.assertIn("record test ended --run --at --in --command", calls)


class Stopped(Case):
    def test_a_script_that_ends_before_it_ever_waited_ends_as_without_us(self):
        self.run_it(self.script("early.sh", "#!/usr/bin/env bash\nset -euo pipefail\n. \"{record}\"\ntrap 'record_test ended' EXIT\nexit 3\n"), code=3)
        self.assertEqual(self.rows("SELECT * FROM test_runs"), [])

    def test_giving_up_is_all_queue(self):
        self.hold(self.tmp / "place", 20)
        out = self.run_it(self.script("lane.sh"), self.tmp / "place", "probe", code=75, TRIES="15")
        self.assertIn("NOTHING RAN", out)
        self.settled([("probes", 1, 1)])
        (queue, running), = self.seconds()
        self.assertGreaterEqual(queue, 1)
        self.assertLessEqual(running, 1)

    def test_a_check_that_ends_with_the_same_code_ran(self):
        self.run_it(self.script("lane.sh"), self.tmp / "place", "bash", "-c", "sleep 2.2; exit 75", "probe", code=75)
        self.settled([("probes", 1, 1)])
        self.assertGreaterEqual(self.seconds()[0][1], 2)

    def test_stopped_while_it_waits_and_while_it_runs(self):
        lane = self.script("lane.sh")
        today = self.script("today.sh", "\n".join(x for x in LANE.split("\n") if "record_test" not in x and not x.startswith(". ")))
        self.assertNotIn("trap", Path(today).read_text())
        for name in ("waits", "runs"):
            with self.subTest(name):
                self.db().execute("DELETE FROM test_runs")
                place = self.tmp / f"place-{name}"
                if name == "waits":
                    self.hold(place, 20)
                codes = []
                for script in (lane, today):    # the same script with nothing of ours in it
                    p = self.start(script, place, "bash", "-c", "sleep 8", "probe")
                    time.sleep(2.2)
                    begun = time.monotonic()
                    os.kill(p.pid, signal.SIGTERM)
                    codes.append(p.wait(timeout=20))
                    self.assertLess(time.monotonic() - begun, 3, "it does not wait for the check it started")
                    self.stop(p)
                self.assertEqual(codes[0], codes[1])
                self.assertIn(codes[0], (143, -15))
                self.settled([("probes", int(name == "runs"), 1)])

    def test_killed_the_hard_way_there_is_no_end(self):
        p = self.start(self.script("lane.sh"), self.tmp / "place", "bash", "-c", "sleep 20", "probe")
        self.settled([("probes", 1, 0)])
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        time.sleep(1)
        self.assertEqual(self.rows("SELECT ended_at FROM test_runs"), [(None,)])
        self.assertIn("1 of 1 test run has no end.", self.of()["measurement_notes"])

    def ended_after_a_unit_stops(self, record):
        """Run the lane and kill its whole group the moment it ends, as a service manager does."""
        self.db().execute("DELETE FROM test_runs")
        p = self.start(self.script("lane.sh", LANE, record), self.tmp / "place", "bash", "-c", "sleep 1.5", "probe")
        self.settled([("probes", 1, 0)])
        p.wait(timeout=20)
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):       # as in stop()
            pass
        time.sleep(1)
        return self.rows("SELECT ended_at IS NOT NULL FROM test_runs")

    def test_the_end_is_there_when_everything_left_is_killed(self):
        self.assertEqual(self.ended_after_a_unit_stops(HERE / "record_test.sh"), [(1,)])
        background = self.without(('{ ( record_test_send ended "$at" ); } </dev/null >/dev/null 2>&1 || :',
                                   '( ( record_test_send ended "$at" ) </dev/null >/dev/null 2>&1 & )'))
        self.assertEqual(self.ended_after_a_unit_stops(background), [(0,)], "the control: an end in the background is lost")

    SLOW = f"""import pathlib, runpy, sys, time
pathlib.Path(sys.argv[0] + ".began-" + sys.argv[3]).touch()
time.sleep(0.7)
sys.argv[0] = {str(HERE / 'process_statistics.py')!r}
runpy.run_path(sys.argv[0], run_name="__main__")
"""

    def test_the_end_is_there_when_a_service_is_stopped(self):
        """SIGTERM to all of it, and again to what is left once its first process is gone. Here that is while "ended" runs its
        first child, a slow `date`: whatever it starts has to be past the signals already."""
        slow = self.tmp / "slow"
        slow.mkdir()
        date = subprocess.run(["bash", "-c", "command -v date"], capture_output=True, text=True).stdout.strip()
        (slow / "date").write_text(f'#!/bin/sh\necho >> "$CALLS"\nsleep 0.5\nexec {date} "$@"\n')
        (slow / "date").chmod(0o755)
        for name, before in (("waits", 1), ("runs", 2)):        # the calls of `date` before the end
            for how, change in (("with", ()), ("without", (("|| trap '' HUP INT TERM", "|| :"),))):
                with self.subTest(name, line=how):
                    self.db().execute("DELETE FROM test_runs")
                    place, record, calls = self.tmp / f"place-{name}-{how}", self.without(*change), self.tmp / f"calls-{name}-{how}"
                    if name == "waits":
                        self.hold(place, 20)
                    p = self.start("-c", 'bash "$@"; exit 1', "gate", self.script("lane.sh", LANE, record), place, "bash", "-c", "sleep 15", "probe",
                                   PATH=f"{slow}:{os.environ['PATH']}", CALLS=str(calls))
                    self.settled([("probes", int(name == "runs"), 0)])
                    os.killpg(p.pid, signal.SIGTERM)
                    p.wait(timeout=20)
                    self.until(lambda: len(calls.read_text()) > before, "the end never began")
                    os.killpg(p.pid, signal.SIGTERM)
                    if how == "with":
                        self.settled([("probes", int(name == "runs"), 1)])
                    else:
                        time.sleep(2.5)
                        self.assertEqual(self.rows("SELECT ended_at FROM test_runs"), [(None,)], "the control: the second signal ends the script")

    def until(self, true, what):
        until = time.monotonic() + 15
        while not true():
            self.assertLess(time.monotonic(), until, f"NO VERDICT: {what}")
            time.sleep(0.01)

    def test_a_start_is_saved_when_the_service_is_stopped_just_then(self):
        for how, change in (("with", ()), ("without", (("  trap '' HUP INT TERM\n  local fd", "  local fd"),))):
            with self.subTest(line=how):
                self.db().execute("DELETE FROM test_runs")
                record = self.without(*change, program=self.SLOW)
                p = self.start(self.script("lane.sh", LANE, record), self.tmp / "place", "bash", "-c", "sleep 15", "probe")
                self.until((record.parent / "process_statistics.py.began-started").exists, "the recorder of the start never began")
                os.killpg(p.pid, signal.SIGTERM)
                self.settled([("probes", 1, 1)] if how == "with" else [("probes", 0, 1)])

    EXEC = """#!/usr/bin/env bash
set -eu
. "{record}"
trap 'record_test ended' EXIT
record_test joined "$@"
record_test started
if [ "${{AGAIN:-}}" = "" ]; then sleep 2.2; export AGAIN=1; exec bash "$0" "$@"; fi
sleep 1
"""

    def test_a_script_that_replaces_itself_is_still_the_first_one(self):
        self.run_it(self.script("exec.sh", self.EXEC), "probe")
        self.settled([("probes", 1, 1)])
        queue, running = self.seconds()[0]
        self.assertLessEqual(queue, 1)
        self.assertGreaterEqual(running, 3)
        self.db().execute("DELETE FROM test_runs")
        forgets = self.without(('[ "${PROCESS_STATISTICS_STARTED:-}" != "$$" ] || return 0', ':'))
        self.run_it(self.script("exec.sh", self.EXEC, forgets), "probe")
        self.settled([("probes", 1, 1)])
        self.assertGreaterEqual(self.seconds()[0][0], 2, "the control: the second start moved it")


class Harmless(Case):
    def free_after(self, record):
        """Seconds from the end of a lane whose recorder hangs to its place being free, and its output's end."""
        place = self.tmp / f"place-{record.parent.name}"
        begun = time.monotonic()
        p = self.start(self.script("lane.sh", LANE, record), place, "true")
        p.wait(timeout=60)
        ended = time.monotonic()
        p.stdout.read()
        read = time.monotonic()
        with open(place, "w") as f:
            subprocess.run([sys.executable, "-c", "import fcntl; fcntl.flock(9, fcntl.LOCK_EX)"], pass_fds=(9,), check=True,
                                   preexec_fn=lambda: os.dup2(f.fileno(), 9))
        return ended - begun, read - ended, time.monotonic() - read

    def test_a_recorder_that_hangs_holds_neither_the_place_nor_the_output(self):
        for secs in self.free_after(self.without(program=HANGS)):
            self.assertLess(secs, 6)
        holds = self.without(('eval "exec $fd>&-"', ':'), program=HANGS)
        self.assertGreater(self.free_after(holds)[2], 6, "the control: with its files open it holds the place")
        speaks = self.without(('( ( record_test_send "$event" "$at" ) </dev/null >/dev/null 2>&1 & ) </dev/null >/dev/null 2>&1 || :',
                               '( ( record_test_send "$event" "$at" ) & ) || :'), program=HANGS)
        self.assertGreater(self.free_after(speaks)[1], 6, "the control: with its output open it keeps the reader")

    def test_a_database_that_does_not_answer_costs_five_seconds_and_nothing_else(self):
        db = self.db()
        db.execute("BEGIN IMMEDIATE")
        begun = time.monotonic()
        self.assertEqual(self.run_it(self.script("lane.sh"), self.tmp / "place", "bash", "-c", "exit 4", code=4), "cleaned\n")
        self.assertLess(time.monotonic() - begun, 9)
        db.execute("ROLLBACK")

    def test_whatever_else_hangs_ends_after_five_seconds_too(self):
        config = self.install / ".claude/skills/process-statistics/config.json"
        config.unlink()
        os.mkfifo(config)       # reading it never ends
        begun = time.monotonic()
        self.run_it(self.script("lane.sh"), self.tmp / "place", "bash", "-c", "exit 4", code=4)
        self.assertGreater(time.monotonic() - begun, 4, "it did hang")
        self.assertLess(time.monotonic() - begun, 9)

    def test_a_recorder_that_fails_changes_nothing(self):
        broken = self.without(program="raise SystemExit('broken')\n")
        self.assertEqual(self.run_it(self.script("lane.sh", LANE, broken), self.tmp / "place", "bash", "-c", "exit 4", code=4), "cleaned\n")


if __name__ == "__main__":
    unittest.main()

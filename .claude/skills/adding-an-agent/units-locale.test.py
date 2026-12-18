#!/usr/bin/env python3
"""units-locale.test.py - units.test.py FAILS when its check L cannot run.

THE SUBJECT IS units.test.py's EXIT, run whole, as tests/run-all.sh runs it.
Check L runs the agent-unit block's case guards under a collating en_* UTF-8
locale, the first one `locale -a` lists. A host with none cannot run that
check, and a check that cannot run is a failure, never a pass: a skip line and
an exit from the checks that ran would let the file pass on every host that
lacks the locale, which CI's image did for every run until it carried one.

Two runs, each with a stand-in `locale` first on PATH (units.test.py reads the
list through PATH, so nothing in the subject is patched):
  none  `locale -a` lists C, C.utf8 and POSIX, as a bare ubuntu:26.04 does;
  127   `locale -a` exits 127 with the loader error the host's AppArmor profile
        gives a job's /usr/bin/locale; read as an empty list it would be
        reported as a host with no locale, which sends the reader to the wrong
        fix.
Each must exit 1 with exactly ONE FAIL line: L's, saying the check cannot run,
naming en_US.UTF-8, units.test.py's LOCALE_FIX and the reason its stand-in
gives; no [NOT RUN] line and no ALL CHECKS PASSED. Positive evidence that the
run reached L and the checks around it: L's statement check printed ok for the
agent-unit block, and K, the section after L, printed its first line.

THE JUDGE'S OWN CONTROLS. judge() is shown red, before any run, on three
outputs it must refuse: the skip form (exit 0, a [NOT RUN] line, ALL CHECKS
PASSED); L's FAIL line beside a second FAIL; and exit 1 from a crash with no
FAIL line. A judge green on any of them cannot see the defect this file is
for, and the file exits 3 (NO VERDICT) without running the subject.

Exit codes: 0 both runs failed as they must and every judge control went red;
1 a run did not; 3 NO VERDICT (a judge control stayed green, or units.test.py
is not beside this file).
"""
import importlib.util
import os
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
SUBJECT = os.path.join(HERE, "units.test.py")
LOADER_ERROR = ("locale: error while loading shared libraries: libc.so.6: cannot apply additional memory "
                "protection after relocation: Permission denied")
STANDINS = {
    "none": ("#!/bin/sh\nprintf 'C\\nC.utf8\\nPOSIX\\n'\n", "lists no en_* UTF-8 locale"),
    "127": (f"#!/bin/sh\necho '{LOADER_ERROR}' >&2\nexit 127\n", "locale -a exited 127"),
}
FAILS = []


class NoVerdict(Exception):
    pass


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILS.append(what)


def locale_fix():
    """units.test.py's LOCALE_FIX, the fix its FAIL line names, imported as plists.test.py imports the file."""
    spec = importlib.util.spec_from_file_location("units_test", SUBJECT)
    units = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(units)
    return getattr(units, "LOCALE_FIX", None)


def judge(rc, out, why, fix):
    """What is wrong with a run of units.test.py that had no collating locale."""
    found = []
    fails = [ln for ln in out.splitlines() if ln.startswith("FAIL  ")]
    if rc != 1:
        found.append(f"exit {rc}, not 1")
    if len(fails) != 1:
        found.append(f"{len(fails)} FAIL line(s), not exactly L's one: {fails[:3]}")
    line = fails[0] if len(fails) == 1 else ""
    if fix is None:
        found.append("units.test.py defines no LOCALE_FIX, the fix its FAIL line names")
    for needle in ("L the behavioural check cannot run", "en_US.UTF-8", why, *([fix] if fix else [])):
        if needle not in line:
            found.append(f"the FAIL line does not name {needle!r}: {line!r}")
    if "[NOT RUN]" in out:
        found.append("a [NOT RUN] line: the check was skipped, not failed")
    if "ALL CHECKS PASSED" in out:
        found.append("ALL CHECKS PASSED")
    for reached in ("ok    L the agent-unit block's second line is LC_ALL=C",
                    "K. an opencode agent's credential file"):
        if reached not in out:
            found.append(f"no {reached!r}: the run did not reach the checks around L")
    return found


def main():
    if not os.path.isfile(SUBJECT):
        raise NoVerdict(f"no {SUBJECT}")
    fix = locale_fix()
    why, cfix = STANDINS["none"][1], fix or "<the fix>"
    reached = ("ok    L the agent-unit block's second line is LC_ALL=C\n"
               "K. an opencode agent's credential file, from the auth-file block\n")
    good = f"FAIL  L the behavioural check cannot run: no collating en_* UTF-8 locale (locale -a {why}), en_US.UTF-8: {cfix}\n"
    green = [name for name, rc, out in (
        ("the skip form", 0, reached + "[NOT RUN] no collating en_* UTF-8 locale on this host\nALL CHECKS PASSED\n"),
        ("L's FAIL beside a second FAIL", 1, reached + good + "FAIL  A the agent unit\n2 CHECK(S) FAILED\n"),
        ("a crash", 1, reached + "Traceback (most recent call last):\nOSError: [Errno 122] Disk quota exceeded\n"),
    ) if not judge(rc, out, why, cfix)]
    if green:
        raise NoVerdict(f"judge control(s) stayed green: {', '.join(green)}")
    accepted = judge(1, reached + good + "1 CHECK(S) FAILED\n", why, cfix)
    if accepted:
        raise NoVerdict(f"the judge refuses the one output it must accept: {accepted}")
    print("ok    the judge refuses the skip form, a second FAIL and a crash, and accepts L's FAIL alone")
    with tempfile.TemporaryDirectory(prefix="units-locale-test-") as tmp:
        for name, (script, why) in STANDINS.items():
            d = os.path.join(tmp, name)
            os.mkdir(d)
            with open(os.path.join(d, "locale"), "w") as f:
                f.write(script)
            os.chmod(os.path.join(d, "locale"), 0o755)
            env = {**os.environ, "PATH": d + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin"),
                   "PYTHONDONTWRITEBYTECODE": "1"}
            p = subprocess.run([sys.executable, SUBJECT], env=env, capture_output=True, text=True, timeout=1800,
                               stdin=subprocess.DEVNULL)
            found = judge(p.returncode, p.stdout + p.stderr, why, fix)
            for f in found:
                check(False, f"{name}: " + f)
            check(not found, f"{name}: with a `locale -a` that {why.replace('locale -a ', '')}, units.test.py exits 1 "
                             "with L's FAIL alone, naming en_US.UTF-8 and LOCALE_FIX, and skips nothing")
    print()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except NoVerdict as e:
        print(f"NO VERDICT: {e}")
        sys.exit(3)

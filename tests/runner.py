#!/usr/bin/env python3
"""runner.py - what tests/run-all.sh cannot do in portable bash.

run-all.sh runs under /bin/bash 3.2 (macOS) as well as bash 5, and macOS ships
no GNU `timeout`; bash 3.2 has no associative arrays to look a test up in a
parsed list. Stdlib only.

Usage:
  python3 tests/runner.py timeout <seconds> -- <command> [<arg>...]
      Run <command> as the leader of a new process group and exit with its
      status (128+N when signal N ended it). When <seconds> pass first, send
      SIGTERM to the whole group, SIGKILL after a 10-second grace, and exit 124:
      GNU timeout's contract, plus the kill escalation. A SIGTERM, SIGINT or
      SIGHUP this helper receives is passed on to the group. Exit 127 when the
      command does not exist, 126 when it cannot be executed.

  python3 tests/runner.py platforms <platforms.json> <os> <test>...
      Check the platform list against the discovered <test>s and print one
      line, <path> TAB <only> TAB <reason>, for each test that does not run on
      <os> (linux or macos), in the list's order. The file is
      {"tests": [{"path": ..., "only": "linux"|"macos", "reason": ...}, ...]};
      keys starting with "_" are comments. Exit 1, every finding on stderr as
      "platforms: <finding>", when the file cannot be read or parsed, or an
      entry names no discovered test, repeats a path, has an "only" that is
      neither linux nor macos, has an empty reason, or carries an unknown key.

  python3 tests/runner.py part <k>/<n> <test>...
      Print the <test>s of part <k> of <n>, one per line. A test's part is a
      checksum of its own path, so it depends on no other test and on no list
      somebody has to keep, and no test can be in two parts or in none. Exit 2
      when there is no such part, or no test in it: a job with nothing to run
      must not be green.

  python3 tests/runner.py list <test>...
      Print the <test>s as one line of JSON.

  python3 tests/runner.py together <result> <lists> <test>...
      Whether parts that ran elsewhere make a whole run. <result> is what CI
      says of all of them, and <lists> is {"<part>": "<its line of list>", ...}.
      Exit 1, with every finding, unless the result is "success" and the lists
      name every <test> once and nothing else. Without this check a part that
      never ran, or whose list never arrived, would be a green run with half of
      the tests.
"""

import json
import os
import signal
import subprocess
import sys
import threading
import zlib

GRACE = 10
OSES = ("linux", "macos")
ENTRY_KEYS = {"path", "only", "reason"}


def run_timeout(secs, argv):
    try:
        proc = subprocess.Popen(argv, process_group=0)
    except FileNotFoundError as exc:
        print(f"runner.py: cannot run {argv[0]}: {exc}", file=sys.stderr)
        return 127
    except OSError as exc:
        print(f"runner.py: cannot execute {argv[0]}: {exc}", file=sys.stderr)
        return 126

    def signal_group(sig):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            pass

    def forward(signum, _frame):
        signal_group(signum)

    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, forward)

    timed_out = threading.Event()

    def expire():
        timed_out.set()
        print(f"runner.py: {argv[0]} timed out after {secs:g}s; SIGTERM to process group {proc.pid}",
              file=sys.stderr, flush=True)
        signal_group(signal.SIGTERM)
        try:
            proc.wait(GRACE)
        except subprocess.TimeoutExpired:
            print(f"runner.py: still running after {GRACE}s; SIGKILL to process group {proc.pid}",
                  file=sys.stderr, flush=True)
            signal_group(signal.SIGKILL)

    timer = threading.Timer(secs, expire)
    timer.daemon = True
    timer.start()
    rc = proc.wait()
    timer.cancel()
    if timed_out.is_set():
        # the leader is gone, but a member may still be in its grace period
        signal_group(signal.SIGKILL)
        return 124
    return 128 - rc if rc < 0 else rc


def platform_skips(path, os_name, tests):
    findings = []
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        return [f"{path}: cannot read: {type(exc).__name__}: {exc}"], []
    entries = data.get("tests") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return [f"{path}: no \"tests\" list at the top level"], []
    discovered = set(tests)
    seen, skips = set(), []
    for n, e in enumerate(entries):
        where = f"{path}: tests[{n}]"
        if not isinstance(e, dict):
            findings.append(f"{where}: not an object")
            continue
        bad = []
        test, only, reason = e.get("path"), e.get("only"), e.get("reason")
        if isinstance(test, str):
            where += f" ({test})"
        extra = sorted(k for k in e if k not in ENTRY_KEYS and not k.startswith("_"))
        if extra:
            bad.append(f"unknown key(s) {', '.join(extra)}")
        if not isinstance(test, str) or test not in discovered:
            bad.append("names no discovered test (stale or misspelled path)")
        elif test in seen:
            bad.append("listed twice")
        if only not in OSES:
            bad.append(f"\"only\" must be one of {', '.join(OSES)}")
        if not isinstance(reason, str) or not reason.strip():
            bad.append("has no reason")
        elif "\t" in reason or "\n" in reason:
            bad.append("reason must be one line with no tab")
        if isinstance(test, str):
            seen.add(test)
        findings += [f"{where}: {b}" for b in bad]
        if not bad and only != os_name:
            skips.append((test, only, reason.strip()))
    return findings, skips


def in_part(which, tests):
    """The tests of part "k/n", or None when there is no such part."""
    k, _, n = which.partition("/")
    if not (k.isdecimal() and n.isdecimal() and 1 <= int(k) <= int(n)):
        return None
    return [t for t in tests if zlib.crc32(t.encode()) % int(n) == int(k) - 1]


def gaps(result, lists, tests):
    """What keeps these parts from being one green run of all tests."""
    findings = [] if result == "success" else [f"the parts ended with {result or 'no result'!r}, not with 'success'"]
    ran = []
    try:
        for part, line in json.loads(lists).items():
            names = json.loads(line or "[]")
            if not names:
                findings.append(f"{part} gave no list of its tests")
            ran += names
    except (ValueError, AttributeError, TypeError) as exc:
        return [*findings, f"the lists of the parts cannot be read: {type(exc).__name__}: {exc}"]
    times = {t: ran.count(t) for t in [*tests, *ran]}
    return [*findings, *(f"{t}: no part ran it" for t in tests if not times[t]),
            *(f"{t}: {n} parts ran it" for t, n in times.items() if n > 1),
            *(f"{t}: a part ran it, and it is no test here" for t in dict.fromkeys(ran) if t not in set(tests))]


def main(argv):
    if len(argv) >= 4 and argv[0] == "timeout" and argv[2] == "--":
        try:
            secs = float(argv[1])
        except ValueError:
            secs = -1
        if secs > 0:
            return run_timeout(secs, argv[3:])
    elif len(argv) >= 3 and argv[0] == "platforms":
        findings, skips = platform_skips(argv[1], argv[2], argv[3:])
        for f in findings:
            print(f"platforms: {f}", file=sys.stderr)
        if findings:
            return 1
        for test, only, reason in skips:
            print(f"{test}\t{only}\t{reason}")
        return 0
    elif len(argv) >= 2 and argv[0] == "part":
        mine = in_part(argv[1], argv[2:])
        if not mine:
            print(f"part: {argv[1]!r} is no <k>/<n> with k from 1 to n" if mine is None else f"part: no test is in {argv[1]}", file=sys.stderr)
            return 2
        print("\n".join(mine))
        return 0
    elif argv and argv[0] == "list":
        print(json.dumps(argv[1:]))
        return 0
    elif len(argv) >= 4 and argv[0] == "together":
        findings = gaps(argv[1], argv[2], argv[3:])
        for f in findings:
            print(f"together: {f}", file=sys.stderr)
        if findings:
            return 1
        print(f"== {len(argv) - 3} test(s), each run by one part, and every part is green")
        return 0
    print("usage: runner.py timeout <seconds> -- <command> [<arg>...]\n"
          "       runner.py platforms <platforms.json> <os> <test>...\n"
          "       runner.py part <k>/<n> <test>...\n"
          "       runner.py list <test>...\n"
          "       runner.py together <result> <lists> <test>...", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

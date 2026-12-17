#!/usr/bin/env python3
"""verify-privileges.test.py - verify-privileges.py against fake machines, offline.

Usage: python3 .claude/skills/install-agent-fleet/verify-privileges.test.py
       (tests/run-all.sh discovers and runs it; no real sudo, polkit or systemd)

Each scenario runs the script with a PATH holding ONLY fakes - sudo, pkcheck,
systemctl and id - so the machine running the test can never answer for the
fake one. The fake systemctl serves `show` from a table of units the scenario
writes; the fake sudo answers `-n true` and `-n -l` as the scenario says; the
fake pkcheck answers as polkit does for an unprivileged caller (exit 0
authorized, 1 not, 2 needs authentication with its polkit.result line, 127 an
error); the fake id names the agents user `ada` and its groups.

The FILES are real, because the property under test is real ownership and
access: a protected unit or config is a root-owned file every Linux and macOS
machine has (/etc/passwd, /etc/hosts, /etc/services), and the protected fleet
checkout a root-owned tree they all have (/etc/pam.d), named by a host settings
file the test writes (FLEET_HOST_CONFIG: the machine's own is never read); an
exposed one is a file this test creates, which this user owns. So the test must not run as root (root
may write every path, and the protected half would mean nothing): as root, or
when one of those files is not root-owned, it is NO VERDICT.

What it proves:
  1. Everything protected: exit 0, PROTECTED, a line per fact.
  2. Each FAIL of the ruling: `sudo -n true` succeeds; `sudo -n -l` lists a
     command; the user is in group sudo; polkit authorizes unit management with
     no password or with the user's own; a unit file, a drop-in or the config
     the user can write, OWNS (read-only by mode, still the owner's to chmod), or
     can create in a directory it may write; a session unit that is not a system
     unit, or runs as another user. Each exits 1 and its line names the path or
     the fact.
  3. The watchdog's program in a tree the user owns FAILs, exit 1, and so does
     a fleet checkout the user owns, or reaches through a directory it may
     write (a link it can replace), and an identities file the user owns or
     may create; no host settings is NO VERDICT. The protected checkout's
     owner is root, whose identities file sits in a home this user cannot
     search: unreachable, so ok.
  4. --no-admin: the same findings print UNPROTECTED, exit 4; a sudo finding
     still FAILs (that form is for a user with no sudo at all).
  5. Nothing measured is never green: systemctl that does not answer, a pkcheck
     error, pkcheck absent with polkit installed, a watchdog unit naming no
     config - exit 3, NO VERDICT.
  6. An absent watchdog unit is n/a (the person may decline one), exit 0.
  7. Under launchd (FLEET_SERVICE_BACKEND=launchd, the fleet's fake launchctl,
     FLEET_LAUNCHD_SYSTEM_DIR and a temp HOME): the host checks ask no polkit;
     the session and the watchdog as LaunchDaemons with UserName ada, their
     plists, config, program and tmux out of ada's reach, are all ok; a plist ada
     owns, a job with no UserName (root), a config ada owns FAIL; the session
     only as a LaunchAgent in ada's own domain, or not loaded at all, FAILs
     (UNPROTECTED with --no-admin, end to end through the script, and still
     FAIL with --sudo-by-choice); an absent watchdog is n/a; launchctl giving no
     answer is NO VERDICT. Every other scenario runs under
     FLEET_SERVICE_BACKEND=systemd, so this file reads the same on macOS.
  8. --sudo-by-choice, the operator's chosen sudo, through ONE fake sudo in all
     three forms; the fake answers -k as sudo does, ignoring a password typed
     earlier (FAKE_SUDO_CACHED). Without the flag that sudo FAILs exactly as in
     2, exit 1, nothing ACCEPTED, sudo asked without -k, one verdict line and no
     rule line; a cached password FAILs too; and an abbreviation that worked
     before the flag existed (--agen) still does. With it: each sudo fact, asked
     with -k, is ACCEPTED (`true` alone, or with the listing and the group), the
     `==` line saying every ok line below is the user's access without sudo is
     printed once, between the sudo rows and the rest, every other check still
     runs, and the one verdict line, the last, is `== SUDO ACCEPTED: ...`, exit
     5, with no `== PROTECTED` anywhere. A finding that is not a sudo one keeps
     its FAIL under the flag (a writable unit file, an owned checkout, a unit
     running as root: exit 1), and NO VERDICT still outranks the acceptance
     (exit 3). With the flag and no passwordless sudo to root - none at all, a
     password typed minutes ago for a password-only rule, a sudo group that
     asks for a password, a narrower NOPASSWD grant, a listed password-only
     rule, sudo not installed - the run is REFUSED, exit 2, prints no verdict
     line and asks polkit and systemd nothing. With --no-admin the flag is a
     usage error, exit 2, and so is any prefix of it; neither runs anything.
  9. An opencode agent (its session unit's Environment= sets
     FLEET_AGENT_HARNESS=opencode): the output is the Claude agent's of the same
     world, line for line, with its tmux line replaced in place by exactly
     `n/a         ada: runs on opencode; its watchdog starts no program by name`
     and the tally one ok fewer, exit 0, and no PATH resolved. Where a tmux ada
     owns FAILs the Claude agent, the opencode one is still n/a, exit 0: the
     check is replaced, not passed. Its config, unit file and program still FAIL
     (UNPROTECTED with --no-admin). `FLEET_AGENT_HARNESS=claude-code` is
     byte-identical to a unit naming none, and opencode named only by the
     WATCHDOG unit changes nothing. A value fleetlib.services.harness_of()
     refuses (`OpenCode`, empty, `codex`) is NO VERDICT in its words, exit 3,
     with neither n/a nor a tmux line, and so is a harness that rule accepts and
     the script has no line for (the wrapper widening services.HARNESSES with
     TEST_HARNESSES); an EnvironmentFile on the opencode agent's watchdog is NO
     VERDICT beside the n/a. With two agents, the opencode one checked first,
     the Claude one keeps its tmux line, both when its session unit names no
     harness and when it is not loaded.
 10. A unit's Environment= is fleetlib.services.environment_of's, read
     strictly: a config path with a space, one double-quoted word as systemd
     prints it, is read whole (ok, exit 0); an unbalanced quote in the
     watchdog's or the session's Environment= is NO VERDICT, exit 3, never a
     traceback, on inputs whose whitespace guess would have read PROTECTED.
     Every one of those also passes on a parse the script keeps of its own,
     so the spaced-path world is run once more with services.environment_of
     swapped for a whitespace guess (TEST_WHITESPACE_PARSE), and must then
     lose the config: a script that ignores the swap is a FAIL, a second
     parse of the same text.

THE LAUNCHD PROTECTED CASE NEEDS ROOT-OWNED PLISTS, which a test that must not
run as root cannot make. So that one case runs the launchd checks in this
process, with fleetlib's changeable() answering "cannot change" for one fixture
directory standing in for root's (/Library/LaunchDaemons and the watchdog's
config, program, interpreter and tmux) and the real rule everywhere else;
changeable() itself is fleetlib's, tested there. Its control is the exposed
cases beside it, on the real rule: a plist in a directory ada owns must FAIL.
The interpreter is a stand-in too, never /opt/homebrew/bin/python3: the
script checks the interpreter, and a real Homebrew belongs to whoever
installed it, which on a developer's Mac is the user running this test.

THE WATCHDOG'S TMUX NEEDS A ROOT-OWNED tmux, which a test that must not run as root
cannot make and macOS does not have at all. So every run of the script goes through
a wrapper (WRAPPER) that loads it and answers "cannot change" for ONE directory,
World.tmux_bin, which holds a tmux stand-in, and keeps the real rule everywhere else.
The fake systemctl's `show-environment` gives the system manager's PATH as that
directory first, so every protected world here reaches a protected tmux.
verify-privileges-path.test.py owns the tmux and PATH checks; its exposed cases are
real files on the real rule.

THE CONTROLS. "Protected" is an absence of findings, and it proves something
only if the same run sees a presence: the owned-but-read-only config must FAIL
naming ownership (a check by `test -w` alone passes it, which is why the
fixture is built read-only: os.access is asserted False on it first), the
writable unit file must FAIL, and the owned checkout must FAIL. If any does
not, the run is NO VERDICT. Section 8's refusals are an absence too (no
ACCEPTED, no verdict), and a fake sudo that never answered yes would produce
them for nothing: so the default-form run of the very sudo section 8 accepts
must print both its rows as succeeding, and the accepted run's call log must
show the fake sudo asked about `true`, or the run is NO VERDICT; that it was
asked with -k is the subject, checked as such. The control asks only
that the fake's yes REACHED the script; the status the script gives it is the
subject, a check of its own, so a default form that stopped failing sudo is a
FAIL and never mistaken for a broken fake. Section 9's opencode agent shows no
tmux line, an absence too, which a script that stopped checking tmux for EVERY
agent would also print: so a Claude agent in the same world must print exactly
one tmux line and resolve the watchdog's PATH, and a tmux ada owns must FAIL
that Claude agent, or the run is NO VERDICT.

Exit codes: 0 pass; 1 a check failed; 3 NO VERDICT.
"""

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(os.path.realpath(__file__)).parent
SCRIPT = HERE / "verify-privileges.py"
PROTECTED = ["/etc/passwd", "/etc/hosts", "/etc/services", "/etc/pam.d"]
CHECKOUT = "/etc/pam.d"
failures, noverdict = [], []

FAKE = r'''#!PYTHON
import json, os, sys
name = os.path.basename(sys.argv[0])
args = sys.argv[1:]
E = os.environ
with open(E["FAKE_LOG"], "a") as f:
    f.write(json.dumps([name] + args) + "\n")
if name == "id":
    print(E.get("FAKE_GROUPS", "ada") if args == ["-nG"] else "ada")
elif name == "sudo":
    # -k ignores a cached credential: FAKE_SUDO_CACHED=yes is a password typed
    # minutes ago for a password-only rule, which answers yes only without -k.
    cached = E.get("FAKE_SUDO_CACHED") == "yes" and "-k" not in args
    args = [a for a in args if a != "-k"]
    if args == ["-n", "true"]:
        if E.get("FAKE_SUDO_TRUE") == "yes" or cached:
            sys.exit(0)
        sys.stderr.write("sudo: a password is required\n")
        sys.exit(1)
    if args == ["-n", "-l"]:
        if E.get("FAKE_SUDO_LIST") == "rules":
            print("User ada may run the following commands on fakehost:\n    (root) NOPASSWD: /usr/bin/systemctl")
            sys.exit(0)
        if E.get("FAKE_SUDO_LIST") == "pwrules" or cached:
            # A sudo that lists a password-only rule without asking for the password.
            print("User ada may run the following commands on fakehost:\n    (ALL : ALL) ALL")
            sys.exit(0)
        sys.stderr.write("sudo: a password is required\n")
        sys.exit(1)
    sys.exit(97)
elif name == "pkcheck":
    if "--detail" in args:
        sys.stderr.write("Only trusted callers (e.g. uid 0 or an action owner) can use CheckAuthorization() and pass details\n")
        sys.exit(127)
    how = E.get("FAKE_PKCHECK", "auth_admin")
    if how == "yes":
        sys.exit(0)
    if how == "no":
        sys.exit(1)
    if how == "error":
        sys.stderr.write("Error checking for authorization: GDBus.Error\n")
        sys.exit(127)
    print("polkit\\56result=" + how)
    sys.stderr.write("Authorization requires authentication and -u wasn't passed.\n")
    sys.exit(2)
elif name == "systemctl":
    if E.get("FAKE_SYSTEMCTL") == "down":
        sys.stderr.write("System has not been booted with systemd as init system (PID 1). Can't operate.\n")
        sys.exit(1)
    if args == ["show-environment"]:
        # The system manager's environment block: FAKE_MANAGER_PATH is its PATH,
        # "-" none at all, "fail" a manager that does not answer.
        how = E.get("FAKE_MANAGER_PATH", "-")
        if how == "fail":
            sys.stderr.write("Failed to get environment: Connection timed out\n")
            sys.exit(1)
        print("LANG=C.UTF-8")
        if how != "-":
            print("PATH=" + how)
        sys.exit(0)
    if args[:1] != ["show"] or "--user" in args:
        sys.exit(98)
    units = json.loads(open(E["FAKE_UNITS"]).read())
    unit = args[-1]
    props = units.get(unit, {"LoadState": "not-found"})
    want = [args[i + 1] for i, a in enumerate(args) if a == "-p"]
    for p in want:
        print(p + "=" + props.get(p, ""))
'''


# Runs the script with fleetlib's changeable() answering "cannot change" for the one
# directory standing in for a root-owned tmux's (argv[2]) and the real rule elsewhere.
WRAPPER = r'''import importlib.util, os, sys
script, standin = sys.argv[1], os.path.realpath(sys.argv[2])
sys.argv = [script] + sys.argv[3:]
spec = importlib.util.spec_from_file_location("verify_privileges", script)
vp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vp)
if os.environ.get("TEST_HARNESSES"):  # a harness the fleet's rule accepts and the script has no line for
    vp.services.HARNESSES = tuple(os.environ["TEST_HARNESSES"].split(","))
if os.environ.get("TEST_WHITESPACE_PARSE"):  # section 10: the fleet's parse replaced by a whitespace guess
    vp.services.environment_of = lambda text, strict=False: dict(w.partition("=")[::2] for w in text.split())
real = vp.changeable
vp.changeable = lambda q: None if (os.path.realpath(q) + os.sep).startswith(standin + os.sep) else real(q)
sys.exit(vp.main())
'''
TMUX_STANDIN = "#!/bin/sh\necho 'tmux 9.9-stand-in'\n"


def check(cond, what):
    print(("ok    " if cond else "FAIL  ") + what)
    if not cond:
        failures.append(what)


def unit(user="ada", frag="/etc/passwd", dropins="", env="", argv=""):
    u = {"LoadState": "loaded", "FragmentPath": frag, "DropInPaths": dropins, "User": user, "Environment": env}
    if argv:
        u["ExecStart"] = "{ path=%s ; argv[]=%s ; ignore_errors=no ; start_time=[n/a] ; pid=0 }" % (
            argv.split()[0], argv)
    return u


def protected_units(**override):
    units = {
        "claude-agent-ada.service": unit(),
        "claude-agent-ada-stall-watchdog.service": unit(
            dropins="/etc/hosts", env="TMUX_TMPDIR=/run/claude-tmux-ada STALL_WATCHDOG_CONFIG=/etc/hosts",
            argv="/usr/bin/python3 /etc/services"),
        "polkit.service": {"LoadState": "loaded"},
    }
    for name, props in override.items():
        if props is None:
            units.pop(name, None)
        else:
            units[name] = dict(units[name], **props)
    return units


class World:
    def __init__(self, base):
        self.dir = base
        self.bin = base / "bin"
        self.bin.mkdir()
        for n in ("id", "sudo", "pkcheck", "systemctl"):
            (self.bin / n).write_text(FAKE.replace("PYTHON", sys.executable))
            (self.bin / n).chmod(0o755)
        self.log = base / "calls.jsonl"
        # The exposed fixtures: a file this user may write, and one it may not
        # write but owns, in a directory it may not write either.
        self.writable = base / "unit.service"
        self.writable.write_text("[Service]\n")
        ro = base / "ro"
        ro.mkdir()
        self.owned = ro / "stall-watchdog.json"
        self.owned.write_text("{}\n")
        self.owned.chmod(0o444)
        ro.chmod(0o555)
        self.absent_here = base / "absent.json"
        # The exposed checkouts: a tree this user owns (read-only, as an install
        # leaves it), and the protected tree reached through a link in a
        # directory this user may write, which it could replace.
        self.own_checkout = base / "own-fleet"
        (self.own_checkout / "bin").mkdir(parents=True)
        (self.own_checkout / "bin" / "fleet").write_text("#!/bin/sh\n")
        for q in (self.own_checkout / "bin" / "fleet", self.own_checkout / "bin", self.own_checkout):
            q.chmod(0o555 if q.is_dir() else 0o444)
        self.linked_checkout = base / "fleet-link"
        self.linked_checkout.symlink_to(CHECKOUT)
        # The stand-in for a root-owned directory holding the tmux the watchdog runs
        # (the module docstring, THE WATCHDOG'S TMUX), and the wrapper that treats it so.
        self.tmux_bin = base / "root-standin-bin"
        self.tmux_bin.mkdir()
        (self.tmux_bin / "tmux").write_text(TMUX_STANDIN)
        (self.tmux_bin / "tmux").chmod(0o755)
        self.wrapper = base / "as-root-standin.py"
        self.wrapper.write_text(WRAPPER)

    def run(self, *args, units=None, no_pkcheck=False, no_sudo=False, checkout=CHECKOUT, **env):
        if self.log.exists():
            self.log.unlink()
        table = self.dir / "units.json"
        table.write_text(json.dumps(protected_units() if units is None else units))
        if no_pkcheck:
            (self.bin / "pkcheck").rename(self.bin / "pkcheck.off")
        if no_sudo:
            (self.bin / "sudo").rename(self.bin / "sudo.off")
        host = self.dir / "host.json"
        if checkout is None:
            host.unlink(missing_ok=True)
        else:
            host.write_text(json.dumps({"schema": 1, "agents_root": str(self.dir), "fleet_checkout": str(checkout),
                                        "claims_dir": str(self.dir / "claims")}))
        e = {"PATH": str(self.bin), "FAKE_LOG": str(self.log), "FAKE_UNITS": str(table), "LANG": "C",
             "FLEET_HOST_CONFIG": str(host), "FLEET_SERVICE_BACKEND": "systemd",
             "FAKE_MANAGER_PATH": f"{self.tmux_bin}:/usr/bin:/bin"}
        e.update(env)
        try:
            r = subprocess.run([sys.executable, str(self.wrapper), str(SCRIPT), str(self.tmux_bin), *args],
                               capture_output=True, text=True, env=e, stdin=subprocess.DEVNULL, timeout=120)
        finally:
            if no_pkcheck:
                (self.bin / "pkcheck.off").rename(self.bin / "pkcheck")
            if no_sudo:
                (self.bin / "sudo.off").rename(self.bin / "sudo")
        calls = [json.loads(l) for l in self.log.read_text().splitlines()] if self.log.exists() else []
        return r, calls

    def cleanup(self):
        (self.dir / "ro").chmod(0o755)
        for q in (self.own_checkout, self.own_checkout / "bin"):
            q.chmod(0o755)


def line(r, status, *words):
    """Whether one output line starts with `status` and holds every word."""
    return any(l.startswith(status + " ") and all(w in l for w in words) for l in r.stdout.splitlines())


def tail(r):
    return (r.stdout + r.stderr).strip()[-400:]


def scenarios(w):
    wd = "claude-agent-ada-stall-watchdog.service"
    sess = "claude-agent-ada.service"

    r, calls = w.run("--agent", "ada")
    check(r.returncode == 0 and "== PROTECTED" in r.stdout,
          f"everything protected: exit 0, PROTECTED (got {r.returncode}: {tail(r)})")
    check(line(r, "ok", "sudo -n true") and line(r, "ok", "polkit") and line(r, "ok", "/etc/passwd")
          and line(r, "ok", "/etc/hosts") and line(r, "ok", "/etc/services")
          and line(r, "ok", "fleet checkout", CHECKOUT),
          "the protected run prints a line per fact: sudo, polkit, checkout, unit file, drop-in, config, program")
    pk = [c for c in calls if c[0] == "pkcheck"]
    check(pk and all("--detail" not in c for c in pk)
          and {c[c.index("--action-id") + 1] for c in pk} == {"org.freedesktop.systemd1.manage-units",
                                                             "org.freedesktop.systemd1.manage-unit-files"},
          f"polkit is asked about manage-units and manage-unit-files, with no --detail ({pk})")
    check(not any(c[0] == "systemctl" and c[1:2] != ["show"] and c[1:] != ["show-environment"] for c in calls)
          and not any(c[0] == "sudo" and c[1:] not in (["-n", "true"], ["-n", "-l"]) for c in calls),
          "the run only reads: systemctl show and show-environment, sudo -n true, sudo -n -l")

    for env, what in ((dict(FAKE_SUDO_TRUE="yes"), "sudo -n true succeeds"),
                      (dict(FAKE_SUDO_LIST="rules"), "sudo -n -l lists a command"),
                      (dict(FAKE_GROUPS="ada sudo"), "ada is in group sudo"),
                      (dict(FAKE_PKCHECK="yes"), "polkit authorizes unit management with no password"),
                      (dict(FAKE_PKCHECK="auth_self"), "polkit lets ada authenticate as itself")):
        r, _ = w.run("--agent", "ada", **env)
        check(r.returncode == 1 and line(r, "FAIL"), f"{what}: FAIL, exit 1 (got {r.returncode}: {tail(r)})")
    r, _ = w.run("--agent", "ada", FAKE_PKCHECK="no")
    check(r.returncode == 0 and line(r, "ok", "polkit"), f"polkit exit 1 (not authorized) is ok (got {r.returncode})")

    cases = [
        ("the watchdog unit file is writable", protected_units(**{wd: {"FragmentPath": str(w.writable)}}),
         ("may write", str(w.writable))),
        ("a drop-in is writable", protected_units(**{wd: {"DropInPaths": f"/etc/hosts {w.writable}"}}),
         ("may write", str(w.writable))),
        ("the config is read-only but owned", protected_units(**{wd: {"Environment": f"STALL_WATCHDOG_CONFIG={w.owned}"}}),
         ("owns", str(w.owned))),
        ("the config is absent in a directory ada may write",
         protected_units(**{wd: {"Environment": f"STALL_WATCHDOG_CONFIG={w.absent_here}"}}),
         ("may write", str(w.dir))),
        ("the session unit file is writable", protected_units(**{sess: {"FragmentPath": str(w.writable)}}),
         ("may write", str(w.writable))),
        ("the session unit is not a system unit", protected_units(**{sess: None}), ("not a system unit",)),
        ("the session unit runs as root", protected_units(**{sess: {"User": ""}}), ("runs as root",)),
        ("the watchdog runs as another user", protected_units(**{wd: {"User": "alan"}}), ("runs as alan",)),
    ]
    reds = {}
    for what, units, words in cases:
        r, _ = w.run("--agent", "ada", units=units)
        reds[what] = r.returncode == 1 and line(r, "FAIL", *words)
        check(reds[what], f"{what}: FAIL naming {words}, exit 1 (got {r.returncode}: {tail(r)})")
        r, _ = w.run("--agent", "ada", "--no-admin", units=units)
        if "runs as" in words[0]:
            # A unit running as anyone but the agents user is never a form's
            # trade-off: as root it IS root for the agent.
            check(r.returncode == 1 and line(r, "FAIL", *words),
                  f"--no-admin, {what}: still FAIL, exit 1 (got {r.returncode}: {tail(r)})")
        else:
            check(r.returncode == 4 and line(r, "UNPROTECTED", *words) and not line(r, "FAIL"),
                  f"--no-admin, {what}: UNPROTECTED, exit 4 (got {r.returncode}: {tail(r)})")
    if not reds["the config is read-only but owned"] or not reds["the watchdog unit file is writable"]:
        noverdict.append("an exposed fixture did not FAIL, so the protected run's PASS proves nothing")

    r, _ = w.run("--agent", "ada", units=protected_units(**{wd: {"ExecStart": "{ path=/usr/bin/python3 ; argv[]=/usr/bin/python3 %s ; ignore_errors=no }" % w.owned}}))
    check(r.returncode == 1 and line(r, "FAIL", "owns", str(w.owned), "the program the watchdog runs"),
          f"the watchdog's program in a tree ada owns FAILs, exit 1 (got {r.returncode}: {tail(r)})")
    r, _ = w.run(checkout=w.own_checkout)
    reds["the checkout is ada's"] = r.returncode == 1 and line(r, "FAIL", "owns", str(w.own_checkout))
    check(reds["the checkout is ada's"],
          f"a fleet checkout ada owns, read-only, FAILs naming ownership, exit 1 (got {r.returncode}: {tail(r)})")
    r, _ = w.run(checkout=w.linked_checkout)
    check(r.returncode == 1 and line(r, "FAIL", str(w.linked_checkout)),
          f"the protected tree reached through a link ada could replace FAILs, exit 1 (got {r.returncode}: {tail(r)})")
    r, _ = w.run("--no-admin", checkout=w.own_checkout)
    check(r.returncode == 4 and line(r, "UNPROTECTED", "owns", str(w.own_checkout)),
          f"--no-admin, an owned checkout is UNPROTECTED, exit 4 (got {r.returncode}: {tail(r)})")
    r, _ = w.run()
    check(line(r, "ok", "the identities fleet upgrade trusts"),
          f"the protected checkout's owner's identities file is out of ada's reach: ok ({tail(r)})")
    for what, ids, words in (("an identities file ada owns", w.owned, ("owns", str(w.owned))),
                             ("an identities file ada may create", w.absent_here, ("may write", "absent.json"))):
        r, _ = w.run("--identities", ids)
        reds[what] = r.returncode == 1 and line(r, "FAIL", *words, "the identities fleet upgrade trusts")
        check(reds[what], f"{what}: FAIL, exit 1 (got {r.returncode}: {tail(r)})")
    r, _ = w.run("--no-admin", "--identities", w.owned)
    check(r.returncode == 4 and line(r, "UNPROTECTED", "owns", str(w.owned)),
          f"--no-admin, an owned identities file is UNPROTECTED, exit 4 (got {r.returncode}: {tail(r)})")
    r, _ = w.run(checkout=None)
    check(r.returncode == 3 and line(r, "NO VERDICT", "fleet_checkout"),
          f"no host settings: the checkout cannot be checked, NO VERDICT, exit 3 (got {r.returncode}: {tail(r)})")
    if not reds["the checkout is ada's"]:
        noverdict.append("the owned checkout did not FAIL, so the protected checkout's ok proves nothing")
    r, _ = w.run("--agent", "ada", units=protected_units(**{wd: None}))
    check(r.returncode == 0 and line(r, "n/a", wd), f"no watchdog unit is n/a, exit 0 (got {r.returncode})")
    absent ="/etc/agent-fleet-verify-test-absent/stall-watchdog.json"
    r2, _ = w.run("--agent", "ada", units=protected_units(**{wd: {"Environment": f"STALL_WATCHDOG_CONFIG={absent}"}}))
    check(r2.returncode == 0 and line(r2, "ok", absent), f"an absent config ada cannot create is ok (got {r2.returncode})")

    for what, kw in (("a watchdog unit naming no config", dict(units=protected_units(**{wd: {"Environment": "TMUX_TMPDIR=/run/x"}}))),
                     ("systemctl does not answer", dict(FAKE_SYSTEMCTL="down")),
                     ("pkcheck errs", dict(FAKE_PKCHECK="error")),
                     ("pkcheck absent, polkit installed", dict(no_pkcheck=True))):
        r, _ = w.run("--agent", "ada", **kw)
        check(r.returncode == 3 and line(r, "NO VERDICT") and "== NO VERDICT" in r.stdout,
              f"{what}: NO VERDICT, exit 3 (got {r.returncode}: {tail(r)})")
    r, _ = w.run("--agent", "ada", units=protected_units(**{"polkit.service": None}), no_pkcheck=True)
    check(r.returncode == 0 and line(r, "ok", "no polkit"), f"no pkcheck and no polkit.service is ok (got {r.returncode})")
    r, _ = w.run("--agent", "ada", FAKE_SUDO_TRUE="yes", FAKE_SYSTEMCTL="down")
    check(r.returncode == 1, f"a FAIL outranks a NO VERDICT elsewhere: exit 1 (got {r.returncode})")

    r, _ = w.run("--agent", "ada", "--no-admin", units={})
    check(r.returncode == 4 and line(r, "UNPROTECTED", "not a system unit") and line(r, "n/a", wd)
          and "== UNPROTECTED" in r.stdout,
          f"--no-admin with user units and no watchdog: UNPROTECTED, exit 4 (got {r.returncode}: {tail(r)})")
    r, _ = w.run("--agent", "ada", "--no-admin", units={}, FAKE_SUDO_TRUE="yes")
    check(r.returncode == 1 and line(r, "FAIL", "sudo -n true"),
          f"--no-admin still FAILs a user with sudo: that form is for a user with none (got {r.returncode})")
    r, calls = w.run()
    check(r.returncode == 0 and not any(c[0] == "systemctl" and "claude-agent" in " ".join(c) for c in calls),
          f"no --agent: the host-level checks only, exit 0 (got {r.returncode}: {tail(r)})")
    for bad in (["--agent", "Ada!"], ["--agent"], ["--bogus"]):
        r, _ = w.run(*bad)
        check(r.returncode == 2, f"{' '.join(bad)} is refused, exit 2 (got {r.returncode})")


def verdicts(r):
    """Every `== ` line but the banner: the run's verdict lines, and the --sudo-by-choice rule line."""
    return [l for l in r.stdout.splitlines() if l.startswith("== ") and not l.startswith("== verify-privileges:")]


def sudo_scenarios(w):
    """Section 8 of the docstring: --sudo-by-choice."""
    wd, sess = "claude-agent-ada-stall-watchdog.service", "claude-agent-ada.service"
    sudo = dict(FAKE_SUDO_TRUE="yes", FAKE_SUDO_LIST="rules")

    def one_verdict(r, start):
        """The run's verdict lines, the rule line aside, are exactly one, its last line,
        starting `start`: no `== PROTECTED` slipped in before it, and no rule line in a
        run without the flag."""
        rest = [l for l in verdicts(r) if not l.startswith("== with sudo")]
        out = r.stdout.splitlines()
        return len(rest) == 1 and rest[0].startswith(start) and out and out[-1] == rest[0]

    # The control is the instrument: this fake sudo's yes reaches the script, both rows,
    # whatever status the script gives them. That the default form gives FAIL is the
    # subject, checked as such: a default form that stopped failing sudo is a FAIL here,
    # never a NO VERDICT, which would send the reader to fix the fake.
    r, _ = w.run("--agent", "ada", **sudo)
    if not ("sudo -n true succeeds" in r.stdout and "sudo -n -l lists commands" in r.stdout):
        noverdict.append("the fake sudo's yes never reached the script, so no --sudo-by-choice case proves anything")
    check(r.returncode == 1 and line(r, "FAIL", "sudo -n true succeeds") and line(r, "FAIL", "sudo -n -l lists")
          and not line(r, "ACCEPTED") and one_verdict(r, "== FAIL") and "WITHOUT sudo" not in r.stdout,
          f"no flag, sudo: FAIL as without --sudo-by-choice, exit 1, nothing ACCEPTED, no rule line "
          f"(got {r.returncode}: {tail(r)})")
    # Read from the calls the fake sudo logged, never from stdout, where every path
    # under the random temp directory can hold "-k".
    r, calls = w.run("--agent", "ada")
    asked = [c for c in calls if c[:1] == ["sudo"]]
    check(r.returncode == 0 and one_verdict(r, "== PROTECTED") and "WITHOUT sudo" not in r.stdout
          and asked and not any("-k" in c for c in asked),
          f"no flag, no sudo: PROTECTED alone, no rule line, sudo asked without -k "
          f"(got {r.returncode}: {tail(r)}; sudo calls {asked})")
    r, _ = w.run("--agen", "ada")
    check(r.returncode == 0 and one_verdict(r, "== PROTECTED"),
          f"an abbreviation that worked before the flag existed still does: --agen ada, exit 0 "
          f"(got {r.returncode}: {tail(r)})")

    r, calls = w.run("--agent", "ada", "--sudo-by-choice", **sudo)
    out = r.stdout.splitlines()
    last = out[-1] if out else ""
    check(r.returncode == 5 and one_verdict(r, "== SUDO ACCEPTED: ") and "root-equivalent" in last
          and "PROTECTED" not in last and not line(r, "FAIL") and "--sudo-by-choice" in out[0],
          f"--sudo-by-choice, sudo: the one verdict line is SUDO ACCEPTED, root-equivalent, exit 5, no FAIL "
          f"(got {r.returncode}: {tail(r)})")
    check(line(r, "ACCEPTED", "sudo -n -k true succeeds") and line(r, "ACCEPTED", "sudo -n -k -l lists"),
          f"--sudo-by-choice: each sudo fact, asked with -k, is an ACCEPTED line ({tail(r)})")
    rule = [i for i, l in enumerate(out) if l.startswith("== with sudo")]
    polkit = [i for i, l in enumerate(out) if l.startswith("ok ") and "polkit" in l]
    check(len(rule) == 1 and "WITHOUT sudo" in out[rule[0]] and r.stdout.count("WITHOUT sudo") == 1
          and polkit and out[rule[0] - 1].startswith("ok ") and "groups" in out[rule[0] - 1] and rule[0] < polkit[0],
          f"--sudo-by-choice: the rule is said once, after the sudo rows and before the rest ({r.stdout[-900:]})")
    check(line(r, "ok", "fleet checkout", CHECKOUT) and line(r, "ok", "/etc/passwd") and line(r, "ok", "/etc/hosts")
          and line(r, "ok", "/etc/services") and len(polkit) == 2,
          f"--sudo-by-choice: every other check still runs, as ok lines ({tail(r)})")
    # The instrument question is whether the run reached the fake sudo at all; whether
    # it asked with -k is the subject, a check of its own.
    if not any(c[0] == "sudo" and c[-1] == "true" for c in calls):
        noverdict.append("the --sudo-by-choice run never asked the fake sudo, so its acceptance was not measured")
    check(["sudo", "-n", "-k", "true"] in calls and ["sudo", "-n", "-k", "-l"] in calls
          and ["sudo", "-n", "true"] not in calls,
          f"--sudo-by-choice asks sudo with -k, so a password typed earlier counts for nothing ({calls})")

    for env, what in ((dict(FAKE_SUDO_TRUE="yes"), "sudo -n -k true alone"),
                      (dict(sudo, FAKE_GROUPS="ada sudo"), "both, and group sudo")):
        r, _ = w.run("--sudo-by-choice", **env)
        check(r.returncode == 5 and one_verdict(r, "== SUDO ACCEPTED") and not line(r, "FAIL")
              and ("group" not in what or line(r, "ACCEPTED", "group sudo")),
              f"--sudo-by-choice, {what}: SUDO ACCEPTED, exit 5 (got {r.returncode}: {tail(r)})")

    # A cached password for a password-only rule: the default form sees a sudo it can use
    # now and FAILs it; the chosen form asks with -k, sees none, and refuses.
    r, _ = w.run(FAKE_SUDO_CACHED="yes")
    check(r.returncode == 1 and line(r, "FAIL", "sudo -n true succeeds"),
          f"no flag, a cached password: FAIL, exit 1 (got {r.returncode}: {tail(r)})")
    for kw, what, words in ((dict(), "no sudo at all", "sudo -n -k true is refused"),
                            (dict(FAKE_SUDO_CACHED="yes"), "a password typed minutes ago, for a password-only rule",
                             "sudo -n -k true is refused"),
                            (dict(FAKE_GROUPS="ada sudo"), "only group sudo, which asks for a password",
                             "group sudo alone asks for a password"),
                            (dict(FAKE_SUDO_LIST="rules"), "a narrower grant: one NOPASSWD command, no root",
                             "narrower grant"),
                            (dict(FAKE_SUDO_LIST="pwrules"), "a listing of a password-only rule", "narrower grant"),
                            (dict(no_sudo=True), "sudo not installed", "sudo is not installed")):
        r, calls = w.run("--agent", "ada", "--sudo-by-choice", **kw)
        # `id -nG` logged is the evidence the run reached the last sudo row: without it an
        # empty log would pass "nothing past the sudo rows asked" for nothing.
        check(r.returncode == 2 and "REFUSED: --sudo-by-choice" in r.stdout and words in r.stdout
              and not verdicts(r) and "ACCEPTED:" not in r.stdout and ["id", "-nG"] in calls
              and not any(c[0] in ("pkcheck", "systemctl") for c in calls),
              f"--sudo-by-choice, {what}: REFUSED, exit 2, no verdict line, nothing past the sudo rows asked "
              f"(got {r.returncode}: {tail(r)}; {calls})")

    r, calls = w.run("--sudo-by-choice", "--no-admin", **sudo)
    check(r.returncode == 2 and "not allowed with" in r.stderr and not calls,
          f"--sudo-by-choice with --no-admin: usage, exit 2, nothing run (got {r.returncode}: {tail(r)}; {calls})")
    for prefix in ("--sudo", "--sudo-by-choic", "--s"):
        r, calls = w.run(prefix, **sudo)
        check(r.returncode == 2 and "spelled out in full" in r.stderr and not calls,
              f"{prefix}, a prefix argparse would take for the flag: usage, exit 2, nothing run "
              f"(got {r.returncode}: {tail(r)}; {calls})")

    for what, kw, words in (("a writable watchdog unit file", dict(units=protected_units(**{wd: {"FragmentPath": str(w.writable)}})),
                             ("may write", str(w.writable))),
                            ("a fleet checkout ada owns", dict(checkout=w.own_checkout), ("owns", str(w.own_checkout))),
                            ("the session unit running as root", dict(units=protected_units(**{sess: {"User": ""}})),
                             ("runs as root",))):
        r, _ = w.run("--agent", "ada", "--sudo-by-choice", **kw, **sudo)
        check(r.returncode == 1 and line(r, "FAIL", *words) and line(r, "ACCEPTED", "sudo -n -k true")
              and one_verdict(r, "== FAIL"),
              f"--sudo-by-choice, {what}: still FAIL, exit 1, beside the ACCEPTED sudo (got {r.returncode}: {tail(r)})")
    r, _ = w.run("--agent", "ada", "--sudo-by-choice", FAKE_SYSTEMCTL="down", **sudo)
    check(r.returncode == 3 and one_verdict(r, "== NO VERDICT") and "SUDO ACCEPTED" not in r.stdout,
          f"--sudo-by-choice, systemctl not answering: NO VERDICT outranks the acceptance, exit 3 "
          f"(got {r.returncode}: {tail(r)})")


def opencode_scenarios(w):
    """Section 9 of the docstring: an agent whose session unit sets FLEET_AGENT_HARNESS=opencode."""
    wd, sess = "claude-agent-ada-stall-watchdog.service", "claude-agent-ada.service"
    # Exactly the line the script prints: say()'s status column is 12 wide.
    na = "n/a         ada: runs on opencode; its watchdog starts no program by name"
    tmux = "watchdog's tmux"
    # Both agents' units as adding-an-agent renders them: the watchdog of either names
    # only its config (an opencode agent's carries no TMUX_TMPDIR), so the ONLY
    # difference between the two worlds is the session unit's harness.
    claude_env = "CLAUDE_CONFIG_DIR=/x FLEET_AGENT_AUTH=token"
    oc_env = "CLAUDE_CONFIG_DIR=/x FLEET_AGENT_HARNESS=opencode FLEET_OPENCODE_PORT=4096 FLEET_AGENT_AUTH=api-key"

    def units(session_env, **override):
        return protected_units(**dict({sess: {"Environment": session_env},
                                       wd: {"Environment": "STALL_WATCHDOG_CONFIG=/etc/hosts"}}, **override))

    def tally_one_ok_fewer(verdict):
        """The verdict line with its ok count one lower (an n/a line is not counted)."""
        new, n = re.subn(r"\b(\d+) ok\b", lambda m: f"{int(m.group(1)) - 1} ok", verdict, count=1)
        return new if n else None

    # THE CONTROL: a Claude agent in the same world reaches its tmux line, and resolves
    # the PATH it is looked up on. Without it, an opencode run with no tmux line proves
    # nothing: a script that stopped checking tmux for every agent prints that too.
    rc, rc_calls = w.run("--agent", "ada", units=units(claude_env))
    ctl = rc.stdout.splitlines()
    at = [i for i, l in enumerate(ctl) if l.startswith("ok ") and tmux in l]
    resolved = ["systemctl", "show-environment"] in rc_calls
    if len(at) != 1 or not resolved:
        noverdict.append(f"section 9: the Claude control printed {len(at)} tmux line(s) (PATH resolved: {resolved}), "
                         "so the opencode agent's missing one proves nothing")
    check(rc.returncode == 0 and "== PROTECTED" in rc.stdout and len(at) == 1 and na not in ctl,
          f"opencode control: a Claude agent in the same world is PROTECTED with one tmux line and no n/a "
          f"(got {rc.returncode}: {tail(rc)})")

    r, calls = w.run("--agent", "ada", units=units(oc_env))
    out = r.stdout.splitlines()
    want = list(ctl)
    if len(at) == 1:
        want[at[0]] = na
        want[-1] = tally_one_ok_fewer(ctl[-1])
    check(r.returncode == 0 and out == want and out.count(na) == 1 and not any(tmux in l for l in out),
          f"opencode: the Claude output with its tmux line replaced in place by exactly {na!r}, every other line the "
          f"same, the tally one ok fewer, exit 0 (got {r.returncode}: {r.stdout[-700:]})")
    # An absence in the call log: it counts only beside the evidence that this run's log
    # recorded both units being read.
    shown = {c[-1] for c in calls if c[:2] == ["systemctl", "show"]}
    check({sess, wd} <= shown and ["systemctl", "show-environment"] not in calls,
          f"opencode: both units read, and the watchdog's PATH never resolved, so no tmux is looked up ({calls})")

    r, _ = w.run("--agent", "ada", units=units(claude_env + " FLEET_AGENT_HARNESS=claude-code"))
    check((r.returncode, r.stdout, r.stderr) == (rc.returncode, rc.stdout, rc.stderr),
          f"FLEET_AGENT_HARNESS=claude-code: byte-identical to the unit naming none (got {r.returncode}: {tail(r)})")
    r, _ = w.run("--agent", "ada", units=units(claude_env, **{wd: {"Environment": "STALL_WATCHDOG_CONFIG=/etc/hosts "
                                                                                  "FLEET_AGENT_HARNESS=opencode"}}))
    check((r.returncode, r.stdout) == (rc.returncode, rc.stdout),
          f"the harness is the SESSION unit's: opencode named by the watchdog unit alone changes nothing "
          f"(got {r.returncode}: {tail(r)})")

    # The tmux check is replaced, not passed: where it FAILs a Claude agent (a tmux in a
    # directory ada owns, first on the PATH), the opencode agent reads n/a, exit 0.
    mine = w.dir / "ada-bin"
    mine.mkdir()
    (mine / "tmux").write_text(TMUX_STANDIN)
    (mine / "tmux").chmod(0o755)
    path = f"{mine}:{w.tmux_bin}:/usr/bin"
    rc2, _ = w.run("--agent", "ada", units=units(claude_env), FAKE_MANAGER_PATH=path)
    red = rc2.returncode == 1 and line(rc2, "FAIL", "the tmux the watchdog runs", str(mine))
    if not red:
        noverdict.append("section 9: a tmux ada owns did not FAIL the Claude agent, so the opencode agent's n/a "
                         "there proves nothing")
    r, _ = w.run("--agent", "ada", units=units(oc_env), FAKE_MANAGER_PATH=path)
    check(red and r.returncode == 0 and na in r.stdout.splitlines() and not line(r, "FAIL"),
          f"opencode, where a tmux ada owns FAILs the Claude agent (exit {rc2.returncode}): n/a, exit 0 "
          f"(got {r.returncode}: {tail(r)})")

    # Every other check still judges an opencode agent's watchdog.
    for what, override, words in (("the watchdog's config is ada's", {wd: {"Environment": f"STALL_WATCHDOG_CONFIG={w.owned}"}},
                                   ("owns", str(w.owned), "the watchdog's config")),
                                  ("the watchdog unit file is writable", {wd: {"FragmentPath": str(w.writable)}},
                                   ("may write", str(w.writable))),
                                  ("the watchdog's program is ada's", {wd: {"ExecStart": "{ path=/usr/bin/python3 ; "
                                   "argv[]=/usr/bin/python3 %s ; ignore_errors=no }" % w.owned}},
                                   ("owns", str(w.owned), "the program the watchdog runs"))):
        r, _ = w.run("--agent", "ada", units=units(oc_env, **override))
        check(r.returncode == 1 and line(r, "FAIL", *words) and r.stdout.splitlines().count(na) == 1,
              f"opencode, {what}: still FAIL, exit 1, beside the one n/a (got {r.returncode}: {tail(r)})")
    r, _ = w.run("--agent", "ada", "--no-admin", units=units(oc_env, **{wd: {"Environment": f"STALL_WATCHDOG_CONFIG={w.owned}"}}))
    check(r.returncode == 4 and line(r, "UNPROTECTED", "owns", str(w.owned)) and na in r.stdout.splitlines(),
          f"opencode, --no-admin, the config ada's: UNPROTECTED, exit 4 (got {r.returncode}: {tail(r)})")

    # NOTHING UNMEASURED IS GREEN: an unknown harness, and an EnvironmentFile that would
    # override the watchdog's Environment=, are NO VERDICT, never n/a or a tmux line.
    for value in ("OpenCode", "", "codex"):
        r, _ = w.run("--agent", "ada", units=units(f"CLAUDE_CONFIG_DIR=/x FLEET_AGENT_HARNESS={value}"))
        check(r.returncode == 3 and line(r, "NO VERDICT", f"unknown harness {value!r} in {sess}", "cannot be known")
              and "== NO VERDICT" in r.stdout and na not in r.stdout and tmux not in r.stdout,
              f"FLEET_AGENT_HARNESS={value!r}: NO VERDICT in fleetlib.services.harness_of()'s words, no n/a, "
              f"no tmux line, exit 3 (got {r.returncode}: {tail(r)})")
    r, _ = w.run("--agent", "ada", units=units("CLAUDE_CONFIG_DIR=/x FLEET_AGENT_HARNESS=codex"),
                 TEST_HARNESSES="claude-code,opencode,codex")
    check(r.returncode == 3 and line(r, "NO VERDICT", "runs the harness 'codex'", "this check does not know")
          and na not in r.stdout and tmux not in r.stdout,
          f"a harness the fleet's rule accepts but this check has no line for: NO VERDICT, exit 3 "
          f"(got {r.returncode}: {tail(r)})")
    r, _ = w.run("--agent", "ada", units=units(oc_env, **{wd: {"EnvironmentFiles": "/etc/hosts (ignore_errors=no)"}}))
    check(r.returncode == 3 and line(r, "NO VERDICT", "EnvironmentFile", "/etc/hosts", "override")
          and na in r.stdout.splitlines() and "== NO VERDICT" in r.stdout,
          f"opencode, the watchdog names an EnvironmentFile: n/a, then NO VERDICT naming it, exit 3 "
          f"(got {r.returncode}: {tail(r)})")

    # The harness is per agent: an opencode agent checked FIRST leaves the next one's tmux
    # check alone, whether that one's session unit names no harness or cannot be read
    # at all (where only a default carried over from the first agent would show).
    two = units(claude_env)
    two.update({"claude-agent-bob.service": unit(env=oc_env),
                "claude-agent-bob-stall-watchdog.service": unit(dropins="/etc/hosts", env="STALL_WATCHDOG_CONFIG=/etc/hosts",
                                                                argv="/usr/bin/python3 /etc/services")})
    unread = {k: v for k, v in two.items() if k != sess}
    for what, table, code in (("names none", two, 0), ("is not loaded", unread, 1)):
        r, _ = w.run("--agent", "bob", "--agent", "ada", units=table)
        got = r.stdout.splitlines()
        check(r.returncode == code and na.replace("ada:", "bob:") in got and na not in got
              and line(r, "ok", "ada:", tmux) and not line(r, "ok", "bob:", tmux)
              and (code == 0 or line(r, "FAIL", sess, "not a system unit")),
              f"two agents, the opencode one first, then one whose session unit {what}: bob reads n/a, ada keeps its "
              f"tmux line, exit {code} (got {r.returncode}: {r.stdout[-900:]})")


def environment_scenarios(w):
    """Section 10 of the docstring: a unit's Environment= is fleetlib.services.environment_of's, read strictly."""
    wd, sess = "claude-agent-ada-stall-watchdog.service", "claude-agent-ada.service"
    spaced = "/etc/agent fleet verify test/stall-watchdog.json"  # absent, under root's /etc: ada cannot create it
    r, _ = w.run("--agent", "ada", units=protected_units(**{wd: {"Environment": f'"STALL_WATCHDOG_CONFIG={spaced}" '
                                                                                "TMUX_TMPDIR=/run/x"}}))
    check(r.returncode == 0 and line(r, "ok", "the watchdog's config", spaced),
          f"a config path with a space, one double-quoted word as systemd prints it, is read whole: ok, exit 0 "
          f"(got {r.returncode}: {tail(r)})")
    # The same world with fleetlib.services.environment_of swapped for a whitespace guess must lose the key:
    # every case in this section also passes on a parse of the script's own, so this is what says it has none.
    r, _ = w.run("--agent", "ada", TEST_WHITESPACE_PARSE="1",
                 units=protected_units(**{wd: {"Environment": f'"STALL_WATCHDOG_CONFIG={spaced}" TMUX_TMPDIR=/run/x'}}))
    check(line(r, "NO VERDICT", wd, "names no STALL_WATCHDOG_CONFIG") and spaced not in r.stdout,
          f"the script reads Environment= through services.environment_of: with it swapped for a whitespace "
          f"guess, the quoted config is lost (got {r.returncode}: {tail(r)})")
    # Not shell words. Each is built so the whitespace guess would read PROTECTED (or opencode's n/a):
    # strictness is what makes it NO VERDICT, and no traceback is ever the answer.
    for what, override, words in (
            ("the watchdog's", {wd: {"Environment": "STALL_WATCHDOG_CONFIG=/etc/hosts 'X=1"}}, (wd,)),
            ("the session's", {sess: {"Environment": "FLEET_AGENT_HARNESS=opencode 'X=1"}}, (sess, "watchdog runs"))):
        r, _ = w.run("--agent", "ada", units=protected_units(**override))
        check(r.returncode == 3 and line(r, "NO VERDICT", *words, "Environment= does not parse")
              and "== NO VERDICT" in r.stdout and "Traceback" not in r.stderr and "opencode;" not in r.stdout,
              f"{what} Environment= with an unbalanced quote: NO VERDICT, exit 3, no traceback "
              f"(got {r.returncode}: {tail(r)})")


FAKE_LAUNCHCTL = HERE.parents[2] / "tests" / "fixtures" / "launchd" / "fake-launchctl"


def launchd_scenarios(base, w):
    """Section 7 of the docstring."""
    import importlib.util
    import plistlib
    prot, home, mine = base / "root-standin", base / "lhome", base / "mine"
    sysdir = prot / "LaunchDaemons"
    for d in (sysdir, home / "Library" / "LaunchAgents", mine):
        d.mkdir(parents=True)
    cfg_p, prog_p, py_p = prot / "stall-watchdog.json", prot / "watchdog.py", prot / "python3"
    cfg_p.write_text("{}\n")
    prog_p.write_text("# watchdog\n")
    py_p.write_text("# interpreter\n")
    # The watchdog's PATH reaches a tmux in the stand-in for root's directory.
    (prot / "bin").mkdir()
    (prot / "bin" / "tmux").write_text(TMUX_STANDIN)
    (prot / "bin" / "tmux").chmod(0o755)
    state, calls = base / "launchd.json", base / "launchctl.calls"
    env = {"FLEET_SERVICE_BACKEND": "launchd", "FLEET_LAUNCHCTL": str(FAKE_LAUNCHCTL),
           "FAKE_LAUNCHD_STATE": str(state), "FAKE_LAUNCHD_CALLS": str(calls),
           "FLEET_LAUNCHD_SYSTEM_DIR": str(sysdir), "HOME": str(home), "FLEET_HOST_CONFIG": str(base / "host.json")}
    domain = f"gui/{os.getuid()}"

    def job(where, label, user="ada", cfg=None, prog=None):
        d = {"Label": label, "ProgramArguments": [str(py_p), str(prog or prog_p)],
             "RunAtLoad": True, "KeepAlive": True}
        if user:
            d["UserName"] = user
        if "stall-watchdog" in label:
            d["EnvironmentVariables"] = {"STALL_WATCHDOG_CONFIG": str(cfg or cfg_p),
                                         "PATH": f"{prot / 'bin'}:/usr/bin:/bin:/usr/sbin:/sbin"}
        path = where / f"{label}.plist"
        with open(path, "wb") as f:
            plistlib.dump(d, f)
        return path

    def world(**jobs):
        """Load the named jobs in the fake launchd: {label: (domain, plist)}."""
        if state.exists():
            state.unlink()
        for label, (dom, path) in jobs.items():
            subprocess.run([str(FAKE_LAUNCHCTL), "bootstrap", dom, str(path)], env=dict(os.environ, **env),
                           check=True, capture_output=True)

    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        spec = importlib.util.spec_from_file_location("verify_privileges", SCRIPT)
        vp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(vp)
        real = vp.changeable
        root = os.path.realpath(prot)
        vp.changeable = lambda q: None if os.path.realpath(q).startswith(root + os.sep) else real(q)
        S, W = "com.agent-fleet.session.ada", "com.agent-fleet.stall-watchdog.ada"

        def checks(guard="FAIL"):
            vp.lines.clear()
            vp.launchd_agent_checks("ada", "ada", guard)
            return list(vp.lines)

        def has(got, status, *words):
            return any(s == status and all(x in text for x in words) for s, text in got)

        world(**{S: ("system", job(sysdir, S)), W: ("system", job(sysdir, W))})
        got = checks()
        check(not any(s != "ok" for s, _ in got) and len(got) == 5 and has(got, "ok", str(sysdir / f"{S}.plist"))
              and has(got, "ok", "the watchdog's config", str(cfg_p)) and has(got, "ok", "watchdog's program", str(prog_p))
              and has(got, "ok", "watchdog's tmux", str(prot / "bin" / "tmux")),
              f"launchd: both LaunchDaemons with UserName ada, out of ada's reach: five ok lines ({got})")
        exposed = job(mine, S)
        world(**{S: ("system", exposed), W: ("system", job(sysdir, W))})
        got = checks()
        red = has(got, "FAIL", str(exposed), S)
        check(red, f"launchd: a session plist in a directory ada owns FAILs naming it ({got})")
        world(**{S: ("system", job(sysdir, S, user=None)), W: ("system", job(sysdir, W))})
        got = checks()
        check(has(got, "FAIL", S, "runs as root"), f"launchd: a job with no UserName runs as root: FAIL ({got})")
        world(**{S: ("system", job(sysdir, S)), W: ("system", job(sysdir, W, cfg=w.owned))})
        got = checks()
        check(has(got, "FAIL", "owns", str(w.owned), "the watchdog's config"),
              f"launchd: a watchdog config ada owns FAILs ({got})")
        world(**{S: (domain, job(home / "Library" / "LaunchAgents", S))})
        got = checks()
        check(has(got, "FAIL", S, "LaunchAgent", domain) and has(got, "n/a", W),
              f"launchd: the session only as a LaunchAgent in ada's own domain FAILs; no watchdog is n/a ({got})")
        got = checks("UNPROTECTED")
        check(has(got, "UNPROTECTED", S, "LaunchAgent"), f"launchd, no administrator: the LaunchAgent is UNPROTECTED ({got})")
        world()
        got = checks()
        check(has(got, "FAIL", S, "not loaded in launchd's system domain"),
              f"launchd: no session job at all FAILs ({got})")
        bad = base / "bad-print.txt"
        bad.write_text("Bad request.\nlaunchctl: an unexpected error\n")
        state.write_text(json.dumps({"canned": {f"print system/{S}": {"file": str(bad), "exit": 5}}}))
        got = checks()
        check(has(got, "NO VERDICT", S), f"launchd: launchctl giving no answer is NO VERDICT ({got})")
        if not red:
            noverdict.append("launchd: the exposed session plist did not FAIL, so the protected case proves nothing")
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # End to end through the script, no stand-in: the wiring picks the launchd half.
    world(**{"com.agent-fleet.session.ada": (domain, job(home / "Library" / "LaunchAgents", "com.agent-fleet.session.ada"))})
    for args, code, status in ((["--agent", "ada"], 1, "FAIL"), (["--agent", "ada", "--no-admin"], 4, "UNPROTECTED")):
        # The fake launchctl is a python3 script: the interpreter's directory comes
        # AFTER the fakes, which still answer for sudo, id and pkcheck.
        r, fake_calls = w.run(*args, PATH=f"{w.bin}:{os.path.dirname(sys.executable)}",
                              **{k: v for k, v in env.items() if k != "FLEET_HOST_CONFIG"})
        check(r.returncode == code and line(r, status, "com.agent-fleet.session.ada", "LaunchAgent")
              and line(r, "ok", "launchd: only root") and not any(c[0] == "pkcheck" for c in fake_calls),
              f"launchd end to end {' '.join(args)}: {status}, exit {code}, no polkit asked (got {r.returncode}: {tail(r)})")
    r, _ = w.run("--agent", "ada", "--sudo-by-choice", FAKE_SUDO_TRUE="yes", PATH=f"{w.bin}:{os.path.dirname(sys.executable)}",
                 **{k: v for k, v in env.items() if k != "FLEET_HOST_CONFIG"})
    check(r.returncode == 1 and line(r, "FAIL", "com.agent-fleet.session.ada", "LaunchAgent")
          and line(r, "ACCEPTED", "sudo -n -k true") and line(r, "ok", "launchd: only root"),
          f"launchd end to end --sudo-by-choice: the LaunchAgent session still FAILs beside the ACCEPTED sudo, exit 1 "
          f"(got {r.returncode}: {tail(r)})")


def main():
    if os.geteuid() == 0:
        print("NO VERDICT: run as root, which may write every path; the protected half would mean nothing")
        return 3
    bad = [p for p in PROTECTED if not os.path.exists(p) or os.stat(p).st_uid != 0]
    if bad:
        print(f"NO VERDICT: the root-owned fixtures are missing or not root's here: {bad}")
        return 3
    with tempfile.TemporaryDirectory(prefix="verify-privileges-test-") as tmp:
        w = World(Path(tmp))
        try:
            if os.access(w.owned, os.W_OK):
                noverdict.append(f"{w.owned} is writable by mode, so it cannot show ownership being caught")
            scenarios(w)
            sudo_scenarios(w)
            opencode_scenarios(w)
            environment_scenarios(w)
            launchd_scenarios(Path(tmp) / "launchd", w)
        finally:
            w.cleanup()
    if noverdict:
        print("NO VERDICT: " + "; ".join(noverdict))
        return 3
    if failures:
        print(f"FAIL: {len(failures)} check(s) failed")
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())

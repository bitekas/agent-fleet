"""Tests for fleetlib.hostrecord: the record, its lock and its log, the fleet-admin
check, and the command helpers.

Every property has its control: a case is a function of the module, test_<case>
runs it on hostrecord.py, and test_control_<n>_<case> on the same source with that
property removed (MUTANTS), which must fail with the marker that names it. A mutant
that passes, or fails for another reason, is NO VERDICT. fleet-shutdown's test runs
the same code through a real command line, killed writers and racing agents included.
"""

import fcntl
import json
import os
import sys
import types
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from fleetlib import EnvironmentFault, Refused, hostrecord  # noqa: E402
from fleetlib._testkit import MINIMAL, IsolatedTest, make_install, write_json  # noqa: E402

SOURCE = Path(hostrecord.__file__)
PERSON = "slack:UEXAMPLE99"
OWN_SESSION = [sys.executable, "-c", "import os, sys; sys.exit(os.getsid(0) != os.getpid())"]


def expect(ok, what):
    if not ok:
        raise AssertionError(what)


def raises(cls, fn, *args):
    """The message `fn(*args)` fails with, or "" when it did not raise a `cls`."""
    try:
        fn(*args)
    except cls as e:
        return str(e)
    except Exception:  # noqa: BLE001 - another failure is not the one the case is about
        pass
    return ""


def check(rec):
    rec["id"], rec["agents"].items()


# --------------------------------------------------------------------- the cases

def one_directory(hr, t):
    d = hr.state_dir("some-skill")
    expect(d == t.tmp / "claims/some-skill" and d.stat().st_mode & 0o777 == 0o700,
           "each skill has a directory of its own, for this user only")
    expect(hr.state_dir("some-skill") == d, "and gets it again")


def one_lock(hr, t):
    d = hr.state_dir("some-skill")
    with hr.locked(d):
        with open(d / ".lock", "a") as other:
            try:
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
    raise AssertionError("a second holder of the lock is kept out")


def unreadable_is_no_verdict(hr, t):
    d = hr.state_dir("some-skill")
    expect(hr.load(d, check) is None, "no record reads as none")
    for text in ("{", "[]", '{"id": "x"}', '{"id": "x", "agents": 3}'):
        (d / "open.json").write_text(text)
        said = raises(EnvironmentFault, hr.load, d, check)
        expect("is not a some-skill record" in said, f"a broken record is no verdict: {text}")
    (d / "open.json").write_text('{"id": "x", "agents": {}}')
    expect(hr.load(d, check) == {"id": "x", "agents": {}}, "a whole one is read")


def half_written(hr, t):
    d = hr.state_dir("some-skill")
    hr.save(d, {"id": "x", "agents": {"ada": 1}})
    t.assertTrue(raises(TypeError, hr.save, d, {"id": "y", "agents": object()}))
    real = os.write
    try:
        os.write = lambda fd, data: (real(fd, bytes(data)[:5]), 1 / 0)
        raises(ZeroDivisionError, hr.save, d, {"id": "y", "agents": {}})
    finally:
        os.write = real
    try:
        rec = hr.load(d, check)
    except EnvironmentFault:
        rec = None
    expect(rec == {"id": "x", "agents": {"ada": 1}}, "a write cut short leaves the record as it was")


def closing(hr, t):
    d = hr.state_dir("some-skill")
    hr.save(d, {"id": "x", "agents": {}})
    (d / ".open.json.ada.1.cafe.tmp").write_text("left by a killed writer")
    hr.close(d, {"id": "x", "agents": {}}, "finished")
    line = json.loads((d / "closed.jsonl").read_text())
    expect((line["id"], line["outcome"], line["closed_by"]) == ("x", "finished", "ada"),
           "the log says how it ended and who closed it")
    expect(sorted(p.name for p in d.iterdir()) == ["closed.jsonl"], "and nothing else is left")


def another_boot(hr, t):
    expect(hr.boot() == "boot-one", "the boot's id is the kernel's")
    (t.tmp / "proc/sys/kernel/random/boot_id").unlink()
    expect("cannot be read" in raises(EnvironmentFault, hr.boot), "an unreadable boot id is no verdict")


def only_fleet_admins(hr, t):
    expect(hr.admin("--by", PERSON) == "Ada Example", "an admin is known by name")
    for who in ("slack:UEXAMPLE98", "Ada Example", PERSON.lower()):
        expect("--by " + who + " is not a fleet admin" in raises(Refused, hr.admin, "--by", who),
               "nobody else is an admin")
    make_install(t.tmp / "install", {**MINIMAL, "fleet_admins": []})
    expect("is empty" in raises(Refused, hr.admin, "--by", PERSON), "an empty list refuses, naming the key")


def commands(hr, t):
    expect(hr.run([sys.executable, "-c", ""]) is None, "a command that worked has no reason")
    said = hr.run([sys.executable, "-c", "import sys; sys.exit('no such thing')"])
    expect(said == "exit 1: no such thing", "a failure says why")
    expect("FileNotFoundError" in (hr.run([str(t.tmp / "none")]) or ""), "as does a command that is not there")
    expect(hr.run(OWN_SESSION) is None, "a command never reaches the agent's terminal")


def lines_for_a_person(hr, t):
    units = [("a.service", "system"), ("b.service", "user"), ("c.service", "system")]
    expect(hr.by_hand("start", units) == "sudo systemctl start a.service c.service; "
           "systemctl --user start b.service", "one systemctl line per scope")
    os.environ["FLEET_SERVICE_BACKEND"] = "launchd"
    expect(hr.by_hand("start", [("x.a", "system"), ("x.b", "system")]) == "sudo launchctl kickstart system/x.a; "
           "sudo launchctl kickstart system/x.b", "launchctl takes one label at a time")
    expect(hr.person("cannot", "no command", "sudo thing") == "PERSON: cannot: no command. A person runs: sudo thing",
           "the line holds the command")


MUTANTS = [
    # case, the text removed, what replaces it, the marker
    (one_directory, "d.mkdir(mode=0o700, exist_ok=True)", "d.mkdir(mode=0o755, exist_ok=True)", "for this user only"),
    (one_lock, "    return claim_module()._DirLock(str(d))\n",
     "    import contextlib\n    return contextlib.nullcontext()\n", "a second holder"),
    (unreadable_is_no_verdict, "        check(rec)\n", "", "a broken record is no verdict"),
    (half_written, "    tmp = claim_module()._write_tmp(str(d), RECORD, caller(), json.dumps(rec, indent=1).encode())\n"
     "    os.replace(tmp, d / RECORD)\n",
     "    data = json.dumps(rec, indent=1).encode()\n"
     "    os.write(os.open(d / RECORD, os.O_WRONLY | os.O_TRUNC | os.O_CREAT), data)\n", "leaves the record as it was"),
    (closing, "        tmp.unlink(missing_ok=True)\n", "        pass\n", "nothing else is left"),
    (closing, "\"outcome\": outcome, ", "\"outcome\": \"finished by hand\", ", "how it ended"),
    (another_boot, "    if not b:\n", "    if False:\n", "an unreadable boot id"),
    (only_fleet_admins, "        if x[\"id\"] == value:\n", "        if True:\n", "nobody else is an admin"),
    (only_fleet_admins, "    if not admins:\n", "    if False:\n", "naming the key"),
    (commands, "start_new_session=True", "start_new_session=False", "never reaches the agent's terminal"),
    (commands, "    return None if p.returncode == 0 else", "    return None if True else", "a failure says why"),
    (lines_for_a_person, "    if services.backend() == \"launchd\":\n", "    if False:\n", "one label at a time"),
]


class HostRecordTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        (self.tmp / "claims").mkdir(mode=0o700)
        (self.tmp / "agents/ada/.claude").mkdir(parents=True)
        (self.tmp / "proc/sys/kernel/random").mkdir(parents=True)
        (self.tmp / "proc/sys/kernel/random/boot_id").write_text("boot-one\n")
        write_json(self.tmp / "host.json", {"schema": 1, "agents_root": str(self.tmp / "agents"),
                                            "fleet_checkout": str(self.tmp / "fleet"),
                                            "claims_dir": str(self.tmp / "claims")})
        make_install(self.tmp / "install", {**MINIMAL, "fleet_admins": [{"name": "Ada Example", "id": PERSON}]})
        os.environ.update(FLEET_HOST_CONFIG=str(self.tmp / "host.json"), FLEET_CONTEXT_ROOT=str(self.tmp / "install"),
                          CLAUDE_CONFIG_DIR=str(self.tmp / "agents/ada/.claude"), FLEET_PROC=str(self.tmp / "proc"),
                          FLEET_SERVICE_BACKEND="systemd")

    def mutant(self, old, new):
        text = SOURCE.read_text(encoding="utf-8")
        self.assertEqual(text.count(old), 1, f"NO VERDICT: the text a control removes occurs once: {old!r}")
        module = types.ModuleType("fleetlib.hostrecord_mutant")
        module.__package__ = "fleetlib"
        exec(compile(text.replace(old, new), str(SOURCE), "exec"), module.__dict__)
        return module


def add(n, case, old, new, marker):
    def test(self):
        case(hostrecord, self)

    def control(self):
        try:
            case(self.mutant(old, new), self)
        except AssertionError as e:
            self.assertIn(marker, str(e), f"NO VERDICT: the control of {case.__name__} failed for another reason")
        else:
            self.fail(f"NO VERDICT: {case.__name__} passes without the property it is about")
    setattr(HostRecordTest, f"test_{case.__name__}", test)
    setattr(HostRecordTest, f"test_control_{n:02}_{case.__name__}", control)


for number, row in enumerate(MUTANTS):
    add(number, *row)

if __name__ == "__main__":
    unittest.main()

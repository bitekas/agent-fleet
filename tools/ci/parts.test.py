#!/usr/bin/env python3
"""Teeth for the CI's tests in parts: tests/run-all.sh --part and --together, and what tests/runner.py decides for them.

Run: python3 tools/ci/parts.test.py [-k <name>]   (tests/run-all.sh runs it)

THE QUIET FAILURE of tests in parts is a green run in which a test ran nowhere. So the parts are shown to be every test once for many
sets of names, and the last word is shown to be red for each way in which a list can be short. The runs are real ones, of small tests
in a tree of their own.
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
import runner  # noqa: E402

PASSES, FAILS = "import sys\nsys.exit(0)\n", "import sys\nsys.exit(1)\n"


class Parts(unittest.TestCase):
    def test_every_test_is_in_one_part(self):
        for number in range(1, 5):
            for much in range(21):
                names = [f"bin/a-{much}-{k}.test.py" for k in range(much)]
                found = [runner.in_part(f"{k}/{number}", names) for k in range(1, number + 1)]
                self.assertEqual(sorted(t for part in found for t in part), sorted(names))

    def test_a_new_test_moves_no_other_one(self):
        names = [f"lib/{k}.test.py" for k in range(40)]
        before = runner.in_part("1/2", names)
        self.assertTrue(0 < len(before) < 40, "a part with nothing in it proves nothing")
        self.assertEqual([t for t in runner.in_part("1/2", ["bin/new.test.sh", *names]) if t in names], before)

    def test_no_such_part(self):
        for which in ("3/2", "0/2", "1", "1/0", "-1/2", "a/2", "1/b", "", "1/2/2"):
            with self.subTest(which):
                self.assertIsNone(runner.in_part(which, ["a", "b"]))

    def test_what_makes_a_run_whole(self):
        two = {"part-1": '["a", "c"]', "part-2": '["b"]'}
        for result, lists, finding in (("success", two, None), ("failure", two, "ended with 'failure'"), ("cancelled", two, "ended with 'cancelled'"), ("skipped", {}, "ended with 'skipped'"), ("", two, "no result"),
                                       ("success", {**two, "part-2": ""}, "part-2 gave no list"), ("success", {**two, "part-2": "[]"}, "part-2 gave no list"), ("success", {"part-1": two["part-1"]}, "b: no part ran it"), ("success", {}, "a: no part ran it"),
                                       ("success", {**two, "part-2": '["b", "a"]'}, "a: 2 parts ran it"), ("success", {**two, "part-2": '["b", "d"]'}, "d: a part ran it, and it is no test here"),
                                       ("success", {**two, "part-2": '["b", "b"]'}, "b: 2 parts ran it"), ("success", {**two, "part-2": '["b"'}, "cannot be read")):
            with self.subTest(f"{result} {lists}"):
                found = runner.gaps(result, json.dumps(lists), ["a", "b", "c"])
                self.assertEqual(any(finding in f for f in found) if finding else found, bool(finding) or [], found)
        self.assertTrue(runner.gaps("success", "", ["a"]) and runner.gaps("success", "null", ["a"]), "GitHub gives an empty value for a job without outputs")


class Runs(unittest.TestCase):
    """run-all.sh in a tree of its own, with a test for the other system among the small ones."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="parts-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / "tests").mkdir()
        for name in ("run-all.sh", "runner.py"):
            shutil.copy(REPO / "tests" / name, self.root / "tests" / name)
        self.names = [f"bin/t{k}.test.py" for k in range(6)]
        (self.root / "bin").mkdir()
        for name in self.names:
            (self.root / name).write_text(PASSES)
        self.assertEqual([len(runner.in_part(f"{k}/2", self.names)) for k in (1, 2)], [3, 3], "both parts have to have some, or this proves nothing")
        other = "macos" if sys.platform == "linux" else "linux"
        self.skipped = runner.in_part("1/2", self.names)[0]
        (self.root / "tests/platforms.json").write_text(json.dumps({"tests": [{"path": self.skipped, "only": other, "reason": "invented"}]}))

    def run_all(self, *arguments):
        said = subprocess.run(["bash", str(self.root / "tests/run-all.sh"), *arguments], capture_output=True, text=True, timeout=120)
        return said.returncode, said.stdout + said.stderr

    def part(self, which):
        file = self.root / f"list-{which.replace('/', '-')}"
        code, text = self.run_all("--part", which, str(file))
        return code, text, file.read_text() if file.exists() else None

    def said(self, what, name, text):
        """Whether the run said this of this test. How long it took is the machine's affair."""
        return re.search(rf"^{what}  \d+s  {re.escape(name)}(?!\S)", text, re.M) is not None

    def test_two_parts_are_a_whole_run(self):
        lists = {}
        for k in (1, 2):
            code, text, lists[f"part-{k}"] = self.part(f"{k}/2")
            mine = runner.in_part(f"{k}/2", self.names)
            self.assertEqual((code, json.loads(lists[f"part-{k}"])), (0, mine), text)
            self.assertEqual([n for n in self.names if self.said("PASS", n, text)], [n for n in mine if n != self.skipped], text)
            self.assertIn(f"{int(k == 1)} skipped, 0 failed, 0 not run", text)
        code, text = self.run_all("--together", "success", json.dumps(lists))
        self.assertEqual((code, "== 6 test(s), each run by one part, and every part is green" in text), (0, True), text)
        # the same lists, after a test has come that no part ran
        (self.root / "bin/new.test.py").write_text(PASSES)
        code, text = self.run_all("--together", "success", json.dumps(lists))
        self.assertEqual((code, "bin/new.test.py: no part ran it" in text), (1, True), text)

    def test_a_red_part_gives_no_list(self):
        red = runner.in_part("2/2", self.names)[1]
        (self.root / red).write_text(FAILS)
        code, text, given = self.part("2/2")
        self.assertEqual((code, self.said("FAIL", red, text), given), (1, True, None), text)
        self.assertEqual(self.part("1/2")[0], 0, "and it is nothing to the other one")

    def test_a_part_with_nothing_to_run_is_no_verdict(self):
        for which in ("3/2", "0/2", "nonsense"):
            with self.subTest(which):
                code, text, given = self.part(which)
                self.assertEqual((code, "NO VERDICT" in text, given), (2, True, None), text)
        for name in runner.in_part("2/2", self.names):
            (self.root / name).unlink()
        code, text, given = self.part("2/2")
        self.assertEqual((code, "no test is in 2/2" in text, given), (2, True, None), text)

    def test_a_mistyped_call_runs_nothing(self):
        for arguments in (("--part",), ("--part", "1/2"), ("--together", "success"), ("--prat", "1/2", "x"), ("bin/t0.test.py",)):
            with self.subTest(arguments):
                code, text = self.run_all(*arguments)
                self.assertEqual((code, "usage: run-all.sh" in text, "PASS" in text), (2, True, False), text)

    def test_without_a_part_it_is_every_test(self):
        code, text = self.run_all()
        self.assertEqual((code, "== 6 discovered, 5 ran (0 with a SKIPPED part), 1 skipped, 0 failed, 0 not run" in text), (0, True), text)


if __name__ == "__main__":
    unittest.main()

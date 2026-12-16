"""Tests for fleetlib.configkeys: the key set a config.example.json states.

Two halves. The first holds compare() to its rules on small planted examples:
each refusal (a required key missing, an unknown key, half a group, a malformed
marker) is a case that must go red, beside the cases that must stay green (a
group left out whole, a nested group, an install's own `_` keys). The second
sweeps every config.example.json in this tree: each marker parses, the example
is a complete install of itself, each group can be left out whole, half of a
group cannot, and every key outside the groups is required - removed alone, it
is reported missing.

KNOWN_GROUPS is the sweep's positive control: a reader that saw no marker would
agree with every example, so the sweep must find these groups first. It also
pins what those examples promise an install it may leave out (a shared
checkout's two keys, a live copy that does not exist, a device suite): deleting
one of those markers reds it here, where it would otherwise make the key
required again with nothing to show for it.
"""

import copy
import json
import os
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from fleetlib import FleetError, configkeys  # noqa: E402

REPO = Path(os.path.realpath(__file__)).parents[2]
SKILLS = REPO / ".claude" / "skills"

# skill -> the groups its example must carry, each as its sorted dotted prefixes.
KNOWN_GROUPS = {
    "worktree-workflow": [("repo.root", "repo.worktrees_dir"), ("environments.live_copy",)],
    "repo-and-environments": [("repo.root", "repo.worktrees_dir"), ("environments.live_copy",)],
    "definition-of-done": [("repo.worktrees_dir",)],
    "e2e-suite": [("e2e.device",), ("e2e.instrument_fault",)],
}

EXAMPLE = {
    "_comment": "documentation",
    "req": {"a": 1, "b": [1, 2], "_comment": "x"},
    "repo": {"_optional": ["root", "dir"], "root": "/r", "dir": "/d", "branch": "main"},
    "block": {"_optional": True, "x": 1, "inner": {"_optional": ["y"], "y": 2, "z": 3}},
    "empty": {},
}
FULL = {"req": {"a": 0, "b": []}, "repo": {"root": "/x", "dir": "/y", "branch": "m"},
        "block": {"x": 0, "inner": {"y": 0, "z": 0}}, "empty": {}}


def without(obj, *paths):
    """A copy of obj with each key removed: a dotted string, or a tuple of names
    for a key whose name holds a dot (a unit name, `.claude-2`)."""
    out = copy.deepcopy(obj)
    for path in paths:
        *parents, last = path.split(".") if isinstance(path, str) else path
        node = out
        for p in parents:
            node = node[p]
        del node[last]
    return out


def dotted_groups(example):
    return [tuple(sorted(".".join(p) for p in g)) for g in configkeys.groups(example)]


class CompareTest(unittest.TestCase):
    def test_a_complete_install_has_no_finding(self):
        self.assertEqual(configkeys.compare(EXAMPLE, FULL), ([], []))

    def test_a_list_group_left_out_whole_is_no_finding(self):
        self.assertEqual(configkeys.compare(EXAMPLE, without(FULL, "repo.root", "repo.dir")), ([], []))

    def test_a_block_left_out_whole_is_no_finding(self):
        self.assertEqual(configkeys.compare(EXAMPLE, without(FULL, "block")), ([], []))

    def test_a_nested_group_left_out_inside_a_present_block(self):
        self.assertEqual(configkeys.compare(EXAMPLE, without(FULL, "block.inner.y")), ([], []))

    def test_a_required_key_missing_is_reported(self):
        self.assertEqual(configkeys.compare(EXAMPLE, without(FULL, "repo.branch")), (["repo.branch"], []))
        self.assertEqual(configkeys.compare(EXAMPLE, without(FULL, "req")), (["req.a", "req.b"], []))

    def test_a_required_key_missing_beside_a_group_left_out(self):
        got = configkeys.compare(EXAMPLE, without(FULL, "repo.root", "repo.dir", "repo.branch"))
        self.assertEqual(got, (["repo.branch"], []), "leaving the group out excuses the group alone")

    def test_half_a_group_misses_the_rest(self):
        self.assertEqual(configkeys.compare(EXAMPLE, without(FULL, "repo.dir")), (["repo.dir"], []))
        self.assertEqual(configkeys.compare(EXAMPLE, without(FULL, "repo.root")), (["repo.root"], []))
        self.assertEqual(configkeys.compare(EXAMPLE, without(FULL, "block.x")), (["block.x"], []),
                         "a present optional block is held complete")

    def test_a_required_key_inside_a_present_block_stays_required(self):
        self.assertEqual(configkeys.compare(EXAMPLE, without(FULL, "block.inner.z")), (["block.inner.z"], []))

    def test_an_unknown_key_is_reported(self):
        extra = copy.deepcopy(FULL)
        extra["repo"]["worktree_dir"] = "/typo"
        self.assertEqual(configkeys.compare(EXAMPLE, extra), ([], ["repo.worktree_dir"]))

    def test_the_install_underscore_keys_are_documentation(self):
        commented = copy.deepcopy(FULL)
        commented["_comment"] = ["x"]
        commented["repo"]["_optional"] = ["branch"]
        self.assertEqual(configkeys.compare(EXAMPLE, commented), ([], []))
        self.assertEqual(configkeys.compare(EXAMPLE, without(commented, "repo.branch")), (["repo.branch"], []),
                         "an install's own _optional excuses nothing")

    def test_an_empty_object_is_a_key(self):
        self.assertEqual(configkeys.compare(EXAMPLE, without(FULL, "empty")), (["empty"], []))

    def test_keys_and_groups(self):
        self.assertEqual(configkeys.keys({"a": {"b": 1, "_c": 2}, "d": [{"e": 1}]}), {("a", "b"), ("d",)})
        self.assertEqual(dotted_groups(EXAMPLE), [("repo.dir", "repo.root"), ("block",), ("block.inner.y",)])


class MalformedMarkerTest(unittest.TestCase):
    def refused(self, example, text):
        with self.assertRaises(FleetError) as cm:
            configkeys.compare(example, {})
        self.assertIn(text, str(cm.exception))
        with self.assertRaises(FleetError):
            configkeys.groups(example)

    def test_a_name_the_object_does_not_carry(self):
        self.refused({"repo": {"_optional": ["worktree_dir"], "worktrees_dir": "/d"}},
                     "`repo._optional` names 'worktree_dir', which is not a key of `repo`")

    def test_a_documentation_key_named(self):
        self.refused({"repo": {"_optional": ["_comment"], "_comment": "x", "a": 1}}, "names '_comment'")

    def test_neither_true_nor_a_list(self):
        for bad in (False, "root", {"root": True}, None, 1):
            self.refused({"repo": {"_optional": bad, "root": "/r"}}, "is true or a non-empty list")

    def test_an_empty_list(self):
        self.refused({"repo": {"_optional": [], "root": "/r"}}, "non-empty list")

    def test_a_name_repeated(self):
        self.refused({"repo": {"_optional": ["root", "root"], "root": "/r"}}, "names a key twice")

    def test_true_on_the_top_level(self):
        self.refused({"_optional": True, "a": 1}, "the top level is the whole file")


class RealExamplesTest(unittest.TestCase):
    """Every config.example.json in this tree, read through the same functions."""

    @classmethod
    def setUpClass(cls):
        cls.examples = {p.parent.name: json.loads(p.read_text(encoding="utf-8"))
                        for p in sorted(SKILLS.glob("*/config.example.json"))}

    def test_the_sweep_reads_the_markers_it_must_find(self):
        self.assertGreaterEqual(len(self.examples), len(KNOWN_GROUPS), sorted(self.examples))
        for skill, want in KNOWN_GROUPS.items():
            self.assertIn(skill, self.examples, f"{skill} ships no config.example.json")
            got = dotted_groups(self.examples[skill])
            for g in want:
                self.assertIn(g, got, f"{skill}: its example no longer marks {g} optional")

    def test_every_example_is_a_complete_install_of_itself(self):
        for skill, ex in self.examples.items():
            with self.subTest(skill=skill):
                self.assertEqual(configkeys.compare(ex, ex), ([], []))

    def test_every_group_can_be_left_out_whole_and_not_by_half(self):
        for skill, ex in self.examples.items():
            for g in configkeys.groups(ex):
                with self.subTest(skill=skill, group=g):
                    self.assertEqual(configkeys.compare(ex, without(ex, *g)), ([], []))
                    if len(g) > 1:
                        self.assertEqual(configkeys.compare(ex, without(ex, g[0])), ([".".join(g[0])], []))

    def test_every_key_outside_the_groups_is_required(self):
        checked = 0
        for skill, ex in self.examples.items():
            covered = [p for g in configkeys.groups(ex) for p in g]
            for key in sorted(configkeys.keys(ex)):
                if any(key[:len(p)] == p for p in covered):
                    continue
                with self.subTest(skill=skill, key=key):
                    missing, _ = configkeys.compare(ex, without(ex, key))
                    self.assertIn(".".join(key), missing)
                checked += 1
        self.assertGreater(checked, 100, "the sweep removed too few required keys to mean anything")


if __name__ == "__main__":
    unittest.main()

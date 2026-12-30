"""Tests for fleetlib.configkeys: the key set a config.example.json states.

Two halves. The first holds compare() and trimmed() to their rules on small
planted examples: each refusal (a required key missing, an unknown key, half a
group, a malformed example) is a case that must go red, beside the cases that
must stay green (a group left out whole, a nested group, an install's own `_`
keys). The second sweeps every config.example.json in this tree: each parses as
an example, is a complete install of itself, can lose each group whole and not
half of one, and is still recognised by trimmed() once a group is cut.

KNOWN_GROUPS is written by hand on purpose: it is the census of every optional
group in the tree, held EQUAL to what the sweep reads. That makes it the sweep's
positive control (a reader that saw no marker would agree with every example),
and it makes both directions of a contract change a deliberate edit here:
deleting a marker makes a key required again, and adding one lets an install
leave out a key a script may need, and neither reds anything else. The sweep's
"every key outside the groups is required" exercises compare() on every real
shape (lists, dotted names, nesting); given the groups it holds by construction,
so it is not what pins them - this census is.
"""

import copy
import json
import os
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from fleetlib import FleetError, configkeys, manifest  # noqa: E402

REPO = Path(os.path.realpath(__file__)).parents[2]
SKILLS = REPO / ".claude" / "skills"

# skill -> the groups its example must carry, each as its sorted dotted prefixes.
KNOWN_GROUPS = {
    "worktree-workflow": [("repo.root", "repo.worktrees_dir"), ("environments.live_copy",)],
    "repo-and-environments": [("repo.root", "repo.worktrees_dir"), ("environments.live_copy",)],
    "definition-of-done": [("repo.worktrees_dir",)],
    "e2e-suite": [("e2e.device",), ("e2e.instrument_fault",)],
    "soft-restart": [("health_agent",)],
    "task-tracker": [("notion",), ("other",), ("status_options",),
                     ("fields.request_link", "fields.request_wording"), ("statistics_fields",)],
    "process-statistics": [("copied_fields",), ("finder_of_a_bug",), ("landed_work",), ("lines_of_code",), ("machines",), ("page",),
                           ("page.waiting_for_a_tester",), ("server_releases",)],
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

    def test_a_value_standing_where_the_example_has_an_object(self):
        for stand_in in ({}, "x", None):
            with self.subTest(stand_in=stand_in):
                cfg = copy.deepcopy(FULL)
                cfg["repo"] = stand_in
                self.assertEqual(configkeys.compare(EXAMPLE, cfg), (["repo.branch"], []),
                                 "reported by the required keys it lacks, never as unknown")

    def test_keys_and_groups(self):
        self.assertEqual(configkeys.keys({"a": {"b": 1, "_c": 2}, "d": [{"e": 1}]}), {("a", "b"), ("d",)})
        self.assertEqual(dotted_groups(EXAMPLE), [("repo.dir", "repo.root"), ("block",), ("block.inner.y",)])


class TrimmedTest(unittest.TestCase):
    def test_a_group_the_install_leaves_out_is_cut_from_the_example(self):
        got = configkeys.trimmed(EXAMPLE, without(FULL, "repo.root", "repo.dir", "block"))
        self.assertEqual(got, {"req": {"a": 1, "b": [1, 2]}, "repo": {"branch": "main"}, "empty": {}})

    def test_a_group_the_install_carries_even_in_part_is_kept(self):
        got = configkeys.trimmed(EXAMPLE, without(FULL, "repo.dir"))
        self.assertEqual(got["repo"], {"root": "/r", "dir": "/d", "branch": "main"})

    def test_a_nested_group_inside_a_group_left_out(self):
        got = configkeys.trimmed(EXAMPLE, without(FULL, "block"))
        self.assertNotIn("block", got)
        got = configkeys.trimmed(EXAMPLE, without(FULL, "block.inner.y"))
        self.assertEqual(got["block"], {"x": 1, "inner": {"z": 3}})

    def test_the_example_is_not_changed(self):
        before = copy.deepcopy(EXAMPLE)
        configkeys.trimmed(EXAMPLE, {})
        self.assertEqual(EXAMPLE, before)

    def test_documentation_inside_a_list_is_dropped_as_strip_comments_drops_it(self):
        ex = {"a": [{"_comment": "x", "v": 1}], "b": 2}
        self.assertEqual(configkeys.trimmed(ex, {}), {"a": [{"v": 1}], "b": 2})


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

    def test_groups_that_cover_every_key(self):
        why = "every key is in an `_optional` group"
        self.refused({"_optional": True, "a": 1}, why)
        self.refused({"_optional": ["a", "b"], "a": 1, "b": 2}, why)
        self.refused({"only": {"_optional": True, "a": 1}}, why)
        self.refused({"x": {"_optional": ["a"], "a": 1}, "y": {"_optional": True, "b": 2}}, why)

    def test_a_marker_inside_a_list(self):
        for ex in ({"a": [{"_optional": "garbage", "x": 1}], "b": 1},
                   {"a": [{"_optional": ["x"], "x": 1}], "b": 1},
                   {"a": [[{"n": {"_optional": True, "x": 1}}]], "b": 1}):
            with self.subTest(example=ex):
                self.refused(ex, "is a list, which is one value")


class RealExamplesTest(unittest.TestCase):
    """Every config.example.json in this tree, read through the same functions."""

    @classmethod
    def setUpClass(cls):
        cls.examples = {p.parent.name: json.loads(p.read_text(encoding="utf-8"))
                        for p in sorted(SKILLS.glob("*/config.example.json"))}

    def test_the_groups_are_exactly_the_census(self):
        for skill in KNOWN_GROUPS:
            self.assertIn(skill, self.examples, f"{skill} ships no config.example.json")
        marked = {skill for skill, ex in self.examples.items() if configkeys.groups(ex)}
        self.assertEqual(marked, set(KNOWN_GROUPS), "the examples that carry an _optional marker")
        for skill, want in KNOWN_GROUPS.items():
            with self.subTest(skill=skill):
                self.assertEqual(sorted(dotted_groups(self.examples[skill])), sorted(want))

    def test_a_cut_example_is_still_recognised_as_the_example(self):
        for skill, ex in self.examples.items():
            for g in configkeys.groups(ex):
                with self.subTest(skill=skill, group=g):
                    cut = without(ex, *g)
                    self.assertEqual(configkeys.trimmed(ex, cut), manifest.strip_comments(cut))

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
        self.assertGreater(checked, 100, "the sweep found too few keys: did the glob reach the examples?")


if __name__ == "__main__":
    unittest.main()

"""Tests for fleetlib.frontmatter: the subset it reads, the body it returns, and
that every refusal is a ValueError naming its line.

The empty-list-item case (`  -  `, a dash and spaces) is the one a parser of
this shape gets wrong: the item pattern takes the spaces, the strip leaves an
empty value, and a scalar reader that looks at its first character raises
IndexError, which no caller catches - a gate crashes instead of naming the
file. Its test carries a REGIME CONTROL: the same key with a real item must
parse, so the refusal is proven to come from the item being empty and not from
the list branch never being reached. Remove that control and the test passes
for a parser that refuses every list.
"""

import os
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from fleetlib import frontmatter  # noqa: E402
from fleetlib import opencode_home  # noqa: E402


def doc(*lines):
    return "\n".join(["---", *lines, "---", ""])


class SubsetTest(unittest.TestCase):
    def test_every_form_the_subset_reads(self):
        fm, body = frontmatter.parse(doc(
            "name: zz",
            "version: 2",
            "description: >-",
            "  Folded: with a colon, and",
            "",
            "  a blank line.",
            "literal: |",
            "  one",
            "    two",
            "summary: 'Quoted: it''s fine'",
            "quoted: \"two: quoted \\u00e9\"",
            "tags:",
            "  - one",
            "  - \"two: quoted\"",
            "empty:",
            "# a comment line",
            "requires_install: false",
        ) + "# Body\n")
        self.assertEqual(fm, {
            "name": "zz", "version": "2",
            "description": "Folded: with a colon, and  a blank line.",
            "literal": "one\n  two",
            "summary": "Quoted: it's fine",
            "quoted": "two: quoted \u00e9",
            "tags": ["one", "two: quoted"],
            "empty": None,
            "requires_install": "false",
        })
        self.assertEqual(body, "# Body\n")

    def test_the_body_is_every_character_after_the_closing_line(self):
        for text, body in (("---\na: b\n---\n\n# x\n\n", "\n# x\n\n"), ("---\na: b\n---\n", ""),
                           ("---\na: b\n---", ""), ("---\n---\nno line break at the end", "no line break at the end"),
                           ("---\na: b\n---\n---\n", "---\n")):
            self.assertEqual(frontmatter.parse(text)[1], body, f"input {text!r}")

    def test_a_number_may_start_with_a_dash(self):
        self.assertEqual(frontmatter.parse(doc("a: -1"))[0], {"a": "-1"})


class RefusalTest(unittest.TestCase):
    def refused(self, text, reason):
        with self.assertRaises(ValueError) as cm:
            frontmatter.parse(text)
        self.assertIn(reason, str(cm.exception), f"input {text!r}")
        return str(cm.exception)

    def test_every_refusal_is_a_value_error_naming_its_line(self):
        for text, reason in (
            ("x\n", "line 1: the frontmatter must open with '---'"),
            ("---\na: b\n", "never closed"),
            (doc("\ta: 1"), "line 2: a tab in the indentation"),
            (doc("  a: 1"), "line 2: not a top-level 'key: value' line"),
            (doc("a: 1", "a: 2"), "line 3: the key 'a' again"),
            (doc("a: >"), "line 2: the block scalar 'a' has no content"),
            (doc("a: |", "    x", "  y"), "line 2: the block scalar 'a' is less indented"),
            (doc("a: plain", "  continued"), "line 2: the plain scalar 'a' continues on the next line"),
            (doc("a:", "  b: c"), "line 2: 'a' is followed by something other than '- item' lines"),
            (doc("a: \"\\x\""), "line 2: a double-quoted scalar the parser cannot read"),
            (doc("a: \"1\" x"), "line 2: a double-quoted scalar the parser cannot read"),
            (doc("a: 'it's'"), "line 2: a single-quoted scalar the parser cannot read"),
            (doc("a: [x]"), "line 2: a value starting with '[' is outside the subset"),
            (doc("a: {b: c}"), "line 2: a value starting with '{' is outside the subset"),
            (doc("a: b: c"), "line 2: plain scalar contains ': '"),
            (doc("a: b:"), "line 2: plain scalar contains ': '"),
            (doc("a: b #c"), "line 2: plain scalar contains ' #'"),
        ):
            self.refused(text, reason)

    def test_an_empty_list_item_is_a_value_error(self):
        # REGIME CONTROL: the same key with a real item parses, so the list
        # branch is reached and a refusal below is about the empty item.
        self.assertEqual(frontmatter.parse(doc("a:", "  - x"))[0], {"a": ["x"]})
        for item in ("  -  ", "  -   ", "    -  "):
            self.refused(doc("a:", item), "line 2: an empty list item")
            self.refused(doc("a:", "  - x", item), "line 2: an empty list item")
        # A dash and ONE space is not an item at all (the pattern needs a
        # character after "- "): a different refusal, from the list branch.
        self.refused(doc("a:", "  - "), "something other than '- item' lines")


class CallersTest(unittest.TestCase):
    def test_the_charter_renderer_reads_this_parser(self):
        # The gates' side is proven by the frontmatter gate's own control, which
        # plants an empty list item and needs this parser's reason back.
        self.assertIs(opencode_home.parse_frontmatter, frontmatter.parse)


if __name__ == "__main__":
    unittest.main()

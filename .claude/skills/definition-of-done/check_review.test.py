#!/usr/bin/env python3
"""Regression guard for check_review.py.

Offline. Every case builds a throwaway git repository, runs the REAL script in
it as a subprocess and asserts the exit code and the exact set of findings, so a
run that is red for another reason fails the test. The config is the fleet's
fixture install (tests/fixtures/install), through FLEET_CONTEXT_ROOT.

The negative controls. A refusal is one change to a repository the same test
first (or then) shows to PASS; a commit that passes has a twin that differs in
the one thing that lets it pass, and is refused. So neither a checker that
refuses everything nor one that refuses nothing gets through any test here.

Records are made by filling in technical-review.template.md itself: a template
the checker can no longer read turns the whole file red.

Run: python3 .claude/skills/definition-of-done/check_review.test.py
"""
import os
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path

HERE = Path(os.path.realpath(__file__)).parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parents[2] / "lib"))
from fleetlib._testkit import (FIXTURE_INSTALL, REPO, IsolatedTest,  # noqa: E402
                               make_install, read_json, write_json)

SCRIPT = HERE / "check_review.py"
TEMPLATE = (HERE / "technical-review.template.md").read_text(encoding="utf-8")
CONFIG = Path(".claude/skills/definition-of-done/config.json")
RECORD = "docs/reviews/task.md"
PLAN_ROW = "| 1 | | | DECLINED or ACCEPTED | |"
CODE_ROW = "| 1 | | DECLINED or ACCEPTED | |"


def replace(text, old, new, count=1):
    assert text.count(old) == count, "%d of %r, expected %d" % (text.count(old), old, count)
    return text.replace(old, new)


def filled(base, *commits, template=TEMPLATE):
    """The template, filled in: read at `base`, accepted at the last commit."""
    rounds = ["| %d | `%s` | DECLINED | the lock is not released |" % (i, c)
              for i, c in enumerate(commits[:-1], 1)]
    rounds.append("| %d | `%s` | ACCEPTED | none |" % (len(commits), commits[-1]))
    text = replace(template, "<agent and subagent id>", "Ada, sub-11aa")
    text = replace(text, "<subagent id: the same one for both parts>", "sub-22bb")
    text = replace(text, PLAN_ROW, "| 1 | one lock per file | `%s` | ACCEPTED | the root cause |" % base)
    text = replace(text, CODE_ROW, "\n".join(rounds))
    return text.replace("- [ ]", "- [x]").replace("- Evidence:", "- Evidence: src/app.test.py, test_lock")


def line_of(text, needle):
    return next(i for i, line in enumerate(text.split("\n"), 1) if needle in line)


class Project:
    """A repository whose `main` holds one landed commit, `base`."""

    def __init__(self, root):
        self.root = root
        root.mkdir()
        self.git("init", "-q", "-b", "main")
        self.base = self.commit({"src/app.py": "a = 1\n\n\n\nz = 1\n", "docs/guide.md": "guide\n"})
        self.land()

    def git(self, *args, ok=(0,), **env):
        p = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True,
                           env={**os.environ, **env})
        assert p.returncode in ok, "git %s: %s%s" % (args, p.stdout, p.stderr)
        return p.stdout.strip()

    def commit(self, files, message="feat: work", hours_ago=0, email="ada@example.com"):
        for name, body in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.unlink(missing_ok=True) if body is None else path.write_text(body, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message, GIT_AUTHOR_EMAIL=email,
                 GIT_COMMITTER_DATE="@%d +0000" % (time.time() - hours_ago * 3600))
        return self.git("rev-parse", "HEAD")

    def land(self):
        """What is checked out is now what the landing branch holds."""
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def branch(self, name, start):
        self.git("checkout", "-q", "-b", name, start)

    def merge(self, *names, ok=(0,)):
        self.git("merge", "-q", "--no-ff", "--no-edit", *names, ok=ok)
        return self.git("rev-parse", "HEAD")

    def review(self, base, *commits, name="task"):
        self.commit({"docs/reviews/%s.md" % name: filled(base, *commits)}, "docs: review")

    def task(self, name, start, files=None):
        """A branch with one code commit and its accepted record; the commit."""
        self.branch(name, start)
        sha = self.commit(files or {"src/%s.py" % name: "x = 1\n"}, "feat: %s" % name)
        self.review(start, sha, name=name)
        return sha


class ReviewTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        # An agent's session sets PYTHONDONTWRITEBYTECODE, which would hide a run that writes.
        for k in [k for k in os.environ if k.startswith("GIT_") or k == "PYTHONDONTWRITEBYTECODE"]:
            del os.environ[k]
        os.environ.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                           "GIT_AUTHOR_NAME": "Ada", "GIT_AUTHOR_EMAIL": "ada@example.com",
                           "GIT_COMMITTER_NAME": "Ada", "GIT_COMMITTER_EMAIL": "ada@example.com",
                           "FLEET_CONTEXT_ROOT": str(FIXTURE_INSTALL)})
        self.p = Project(self.tmp / "project")

    def run_script(self, *args, script=SCRIPT, cwd=None):
        p = subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True,
                           cwd=cwd or self.p.root)
        return p.returncode, p.stdout, p.stderr

    def passes(self, *args, owed=0, **kw):
        rc, out, err = self.run_script(*args, **kw)
        self.assertEqual(rc, 0, out + err)
        self.assertRegex(out, r"(?m)^PASS \w+\.\.\w+: \d+ commit\(s\) checked; %d review\(s\) owed" % owed)
        self.assertEqual(len(re.findall(r"(?m)^OWED ", out)), owed, out)
        return out

    def refused(self, *expected, args=(), **kw):
        """Exactly these findings: each a tuple of texts one finding holds."""
        rc, out, err = self.run_script(*args, **kw)
        self.assertEqual(rc, 1, out + err)
        *findings, last = [l for l in out.splitlines() if not l.startswith("OWED ")]
        self.assertRegex(last, r"^FINDINGS .*: %d - not passed$" % len(expected))
        self.assertEqual(len(findings), len(expected), out)
        for texts in expected:
            self.assertEqual(len([f for f in findings if all(t in f for t in texts)]), 1,
                             "%s in:\n%s" % (texts, out))
        return out

    def no_verdict(self, text, *args, **kw):
        rc, out, err = self.run_script(*args, **kw)
        self.assertEqual(rc, 2, out + err)
        self.assertIn(text, out + err)
        self.assertNotIn("PASS", out + err)

    # -- every commit of the range --

    def test_a_reviewed_branch_passes_and_the_same_code_unreviewed_does_not(self):
        p = self.p
        p.branch("one", p.base)
        first = p.commit({"src/one.py": "x = 1\n"}, "feat: one")
        second = p.commit({"src/two.py": "x = 1\n"}, "feat: two")
        self.refused((first[:12], '"feat: one"', "no accepted review covers it", "changes src/one.py:"),
                     (second[:12], "changes src/two.py:"))
        p.review(p.base, second)
        self.passes()
        self.passes("--range", "%s..one" % p.base)

    def test_a_commit_after_the_accepted_one_needs_another_round(self):
        p = self.p
        first = p.task("one", p.base)
        self.passes()
        late = p.commit({"src/one.py": "x = 2\n"}, "fix: late")
        self.refused((late[:12], "src/one.py"))
        p.review(p.base, first, late, name="one")
        self.passes()

    def test_text_needs_no_review_and_one_other_file_beside_it_does(self):
        p = self.p
        p.commit({"docs/guide.md": "new\n", "docs/a/b.md": "new\n", "docs/reviews/shot.txt": "new\n"})
        self.passes()
        sha = p.commit({"docs/guide.md": "newer\n", "docs/build.py": "x = 1\n"})
        self.refused((sha[:12], "changes docs/build.py:"))

    def test_code_moved_into_a_text_file_still_counts_as_changed(self):
        p = self.p
        p.git("mv", "src/app.py", "docs/app.md")
        self.refused((p.commit({})[:12], "changes src/app.py:"))

    def test_only_ci_may_commit_code_without_a_review(self):
        p = self.p
        p.commit({"src/version.py": "v = 2\n"}, email="CI@example.com")
        self.passes()
        sha = p.commit({"src/version.py": "v = 3\n"}, email="ada@example.com")
        self.refused((sha[:12], "src/version.py"))

    # -- merges --

    def diverge(self, ours, theirs):
        """A reviewed branch that changes `ours`, and a landed change `theirs`."""
        p = self.p
        p.task("one", p.base, ours)
        p.git("checkout", "-q", "main")
        p.commit(theirs)
        p.land()
        p.git("checkout", "-q", "one")

    def test_a_merge_git_makes_alone_passes_and_an_addition_to_it_does_not(self):
        p = self.p
        self.diverge({"src/app.py": "a = 2\n\n\n\nz = 1\n"}, {"src/app.py": "a = 1\n\n\n\nz = 2\n"})
        p.merge("main")
        self.passes()
        (p.root / "src/app.py").write_text("a = 2\n\nb = 3\n\nz = 2\n")
        p.git("commit", "-q", "-a", "--amend", "--no-edit")
        self.refused((p.git("rev-parse", "HEAD")[:12], "changes src/app.py:"))

    def test_a_conflict_resolved_by_hand_needs_a_review(self):
        p = self.p
        self.diverge({"src/app.py": "a = 2\n"}, {"src/app.py": "a = 3\n"})
        p.merge("main", ok=(1,))
        merge = p.commit({"src/app.py": "a = 4\n"}, "chore: merge main")
        self.refused((merge[:12], "changes src/app.py:"))
        p.review(p.base, merge, name="one")
        self.passes()

    def test_a_conflict_whose_resolution_is_the_tree_git_left_is_still_by_hand(self):
        p = self.p
        self.diverge({"src/app.py": "a = 2\n"}, {"src/app.py": None})
        p.merge("main", ok=(1,))
        merge = p.commit({}, "chore: keep the file main deleted")
        left = p.git("merge-tree", "--write-tree", merge + "^1", merge + "^2", ok=(1,)).split()[0]
        self.assertEqual(left, p.git("rev-parse", merge + "^{tree}"), "the case this test is named for")
        self.refused((merge[:12], "changes src/app.py:"))

    def test_a_conflict_that_names_no_file_is_still_by_hand(self):
        """One side splits a directory in two, the other adds a file to it."""
        p = self.p
        p.base = p.commit({"a/%d.py" % i: "x = %d\n" % i for i in range(4)})
        p.land()
        split = {"a/%d.py" % i: None for i in range(4)}
        split.update({"%s/%d.py" % ("bbcc"[i], i): "x = %d\n" % i for i in range(4)})
        self.diverge(split, {"a/new.py": "y = 1\n"})
        p.merge("main", ok=(1,))
        self.refused((p.commit({}, "chore: merge main")[:12], "changes (a renamed directory):"))

    def test_a_conflict_in_text_alone_is_a_change_to_text(self):
        p = self.p
        self.diverge({"src/one.py": "x = 1\n", "docs/guide.md": "one\n"}, {"docs/guide.md": "two\n"})
        p.merge("main", ok=(1,))
        p.commit({"docs/guide.md": "one and two\n"}, "chore: merge main")
        self.passes()

    def test_a_merge_of_three_is_not_taken_on_trust(self):
        p = self.p
        for name in ("one", "two"):
            p.task(name, p.base)
        p.branch("join", p.base)
        self.refused((p.merge("one", "two")[:12], "changes src/one.py, src/two.py:"))

    # -- what one record covers --

    def test_a_branch_that_joins_tasks_needs_each_ones_record(self):
        p = self.p
        p.task("one", p.base)
        p.branch("two", p.base)
        two = p.commit({"src/two.py": "x = 1\n"}, "feat: two")
        p.branch("join", p.base)
        p.merge("one")
        p.merge("two")
        self.refused((two[:12], "changes src/two.py:"))
        p.git("checkout", "-q", "two")
        p.review(p.base, two, name="two")
        p.git("checkout", "-q", "join")
        p.merge("two")
        self.passes()

    def other_task_then_mine(self, combine):
        """An unreviewed commit of another task, and a task of mine that holds
        it. Only the other commit is refused, until its own record is there."""
        p = self.p
        p.branch("other", p.base)
        other = p.commit({"src/other.py": "x = 1\n"}, "feat: other")
        combine(p, other)
        self.refused((other[:12], "changes src/other.py:"))
        p.review(p.base, other, name="other")
        self.passes()

    def test_a_record_does_not_cover_the_branch_its_task_was_cut_from(self):
        self.other_task_then_mine(lambda p, other: p.task("mine", other))

    def test_a_record_does_not_cover_what_a_merge_brought_in(self):
        def combine(p, other):
            p.branch("mine", p.base)
            p.commit({"src/mine.py": "x = 1\n"})
            p.merge("other")
            p.review(p.base, p.commit({"src/mine.py": "x = 2\n"}), name="mine")
        self.other_task_then_mine(combine)

    def test_a_fix_on_a_joined_branch_does_not_cover_what_was_joined(self):
        def combine(p, other):
            p.branch("join", p.base)
            p.task("fix", p.merge("other"))
        self.other_task_then_mine(combine)

    def test_a_round_covers_no_commit_the_accepted_one_left_behind(self):
        p = self.p
        p.branch("other", p.base)
        other = p.commit({"src/other.py": "x = 1\n"})
        p.branch("mine", p.base)
        p.review(p.base, other, p.commit({"src/mine.py": "x = 1\n"}), name="mine")
        self.passes()
        p.merge("other")
        self.refused((other[:12], "changes src/other.py:"))

    # -- the record --

    def test_what_a_record_is_refused_for(self):
        p = self.p
        p.branch("one", p.base)
        sha = p.commit({"src/one.py": "x = 1\n"})
        good = filled(p.base, sha)
        plan = "| 1 | one lock per file | `%s` | ACCEPTED | the root cause |" % p.base
        code = "| 1 | `%s` | ACCEPTED | none |" % sha
        rule = "- [x] **Generic, and adjustable by parameters.**\n"
        proof = "  - Evidence: src/app.test.py, test_lock\n"
        ghost = "deadbeefdeadbeef"
        cases = [  # (what, the text to change, its new text, the finding, a text on the finding's line)
            ("no architecture round", plan + "\n", "", "last architecture round reads ``", "## 1."),
            ("an architecture declined", plan, replace(plan, "ACCEPTED", "DECLINED"),
             "last architecture round reads `DECLINED`", "one lock per file"),
            ("an architecture declined after it was accepted", plan,
             plan + "\n| 2 | no lock | `%s` | DECLINED | it races |" % sha,
             "last architecture round reads `DECLINED`", "| it races |"),
            ("a qualified verdict", plan, replace(plan, "ACCEPTED", "ACCEPTED for now"),
             "last architecture round reads `ACCEPTED for now`", "one lock per file"),
            ("an architecture read at no commit", plan, replace(plan, p.base, ghost),
             "Read at commit `%s`" % ("`%s`" % ghost), "one lock per file"),
            ("no code round", code + "\n", "", "last code round reads ``", "## 2."),
            ("code declined last", code, code + "\n| 2 | `%s` | DECLINED | none |" % sha,
             "last code round reads `DECLINED`", "| 2 | `"),
            ("an accepted commit that does not resolve", code, replace(code, sha, ghost),
             "is not a commit of this clone", ghost),
            ("an open finding", code, replace(code, "none", "the lock leaks"),
             "Open findings reads `the lock leaks`", "the lock leaks"),
            ("open findings left blank", code, replace(code, " none ", " "),
             "Open findings reads ``", "| 1 | `%s" % sha),
            ("an open box", rule, replace(rule, "[x]", "[ ]"), "open box: `**Generic", "**Generic"),
            ("a box with no evidence", rule + proof, rule + "  - Evidence:\n", "no evidence for `**Generic", "**Generic"),
            ("a box with no evidence line", rule + proof, rule, "no evidence for `**Generic", "**Generic"),
            ("a paragraph that is no box's evidence", proof + "\n## 4.", "  - Evidence:\n\nAll good.\n\n## 4.",
             "no evidence for `**No name or structure", "**No name or structure"),
            ("a hard rule left out", rule + proof, "", "missing or reworded: copy it", "## 3."),
            ("a hard rule weakened", "at least the two client versions", "the client version",
             "missing or reworded: copy it", "## 3."),
            ("the expert is the implementer", "sub-22bb", "Ada", "expert (Ada) is the implementer", "| Technical expert |"),
            ("the expert is the implementing subagent", "sub-22bb", "`SUB-11aa`",
             "expert (SUB-11aa) is the implementer", "| Technical expert |"),
            ("one of two experts is the implementer", "sub-22bb", "sub-22bb, sub-11aa",
             "expert (sub-11aa) is the implementer", "| Technical expert |"),
            ("no expert named", "sub-22bb", "<subagent id>", "`Technical expert` names nobody", "| Technical expert |"),
            ("no implementer named", "Ada, sub-11aa", "", "`Implemented by` names nobody", "| Implemented by |"),
        ]
        for what, old, new, finding, where in cases:
            with self.subTest(what):
                text = replace(good, old, new)
                p.commit({RECORD: text})
                # The record's own finding, and its code: a refused record covers nothing.
                self.refused(("%s:%d: " % (RECORD, line_of(text, where)), finding), (sha[:12], "src/one.py"))
        for what, old, new in [("nothing changed", rule, rule),
                               ("evidence on the lines below", proof[2:], "- Evidence:\n    - src/app.test.py,\n"),
                               ("a second expert who took over", "sub-22bb", "sub-22bb, sub-33cc"),
                               ("an id that only begins like the implementer's", "sub-22bb", "sub-11"),
                               ("a rule wrapped at another column", "at least the two", "at least the\n      two")]:
            with self.subTest("passes: " + what):
                p.commit({RECORD: good.replace(old, new)})
                self.passes()

    def test_an_unfilled_template_is_refused_not_unreadable(self):
        self.p.commit({RECORD: TEMPLATE})
        rc, out, err = self.run_script()
        self.assertEqual(rc, 1, out + err)
        self.assertIn("last architecture round reads `DECLINED or ACCEPTED`", out)
        self.assertIn("open box: ", out)

    def test_the_hard_rules_are_read_from_the_template(self):
        """A fleet tree whose template has one more rule: a record without it is
        refused there and passes here; one that landed before it still counts."""
        p = self.p
        skill = self.tmp / "fleet/.claude/skills/definition-of-done"
        skill.mkdir(parents=True)
        (self.tmp / "fleet/lib").symlink_to(REPO / "lib")
        for name in ("check_review.py", "check_checklist.py"):
            (skill / name).write_bytes((HERE / name).read_bytes())
        more = replace(TEMPLATE, "## 4. Considered", "- [ ] **No new global.**\n  - Evidence:\n\n## 4. Considered")
        (skill / "technical-review.template.md").write_text(more)
        other = skill / "check_review.py"
        sha = p.commit({"src/fix.py": "x = 1\n"}, "fix: live\n\nReview: owed", hours_ago=30)
        p.review(p.base, sha)
        self.passes()
        self.refused(("**No new global.**", "missing or reworded"), (sha[:12],), script=other)
        p.land()
        p.commit({"docs/guide.md": "new\n"})
        self.passes(script=other)
        p.commit({RECORD: filled(p.base, sha, template=more)})
        self.passes(script=other)
        (skill / "technical-review.template.md").write_text(TEMPLATE.replace("- [ ]", "-"))
        self.no_verdict("no hard rule found", script=other)
        # Only this copy is new enough to show it: a host's fleet tree is read-only.
        self.assertEqual(len(list(skill.iterdir())), 3, "a run wrote into the skill directory")

    # -- `Review: owed` --

    def owe(self, hours_ago, message="fix: live\n\nReview: owed"):
        """An urgent fix on the landing branch, and a reviewed task after it."""
        sha = self.p.commit({"src/fix.py": "x = 1\n"}, message, hours_ago=hours_ago)
        self.p.land()
        self.p.commit({"docs/guide.md": "new\n"})
        return sha

    def test_an_owed_review_is_listed_for_a_day_and_then_refused(self):
        p = self.p
        sha = p.commit({"src/fix.py": "x = 1\n"}, "fix: live\n\nReview: owed", hours_ago=23)
        self.assertIn("OWED %s" % sha[:12], self.passes(owed=1))
        p.git("reset", "-q", "--hard", p.base)
        sha = p.commit({"src/fix.py": "x = 1\n"}, "fix: live\n\nReview: owed", hours_ago=25)
        self.refused((sha[:12], "overdue", "src/fix.py"))
        p.review(p.base, sha)
        self.passes()

    def test_an_owed_review_follows_its_commit_onto_the_landing_branch(self):
        sha = self.owe(23)
        self.assertIn("OWED %s" % sha[:12], self.passes(owed=1))

    def test_an_overdue_review_refuses_every_other_landing_until_a_record_names_it(self):
        p = self.p
        sha = self.owe(25)
        self.refused((sha[:12], "overdue"))
        p.commit({RECORD: filled(p.base, sha).replace("ACCEPTED", "DECLINED")})
        p.land()
        p.commit({"docs/guide.md": "newer\n"})
        self.refused((sha[:12], "overdue"))  # that record landed all the same, and pays nothing
        p.review(sha, sha)  # read at the fix itself, as it had landed
        self.passes()
        p.land()
        p.commit({"docs/guide.md": "newest\n"})
        self.passes()

    def test_another_tasks_record_does_not_pay_an_owed_review(self):
        p = self.p
        sha = self.owe(25)
        # Its branch holds the fix, and its architecture was read before the fix.
        mine = p.commit({"src/mine.py": "x = 1\n"})
        p.review(p.base, mine, name="mine")
        self.refused((sha[:12], "overdue"))
        p.review(p.base, sha, mine, name="mine")
        self.passes()

    def test_how_far_back_an_owed_review_is_looked_for(self):
        sha = self.owe(29 * 24)
        for i in range(8):  # commits with an older date on top hide nothing
            self.p.commit({"docs/guide.md": "%d\n" % i}, hours_ago=60 * 24)
        self.refused((sha[:12], "overdue"))
        self.p = Project(self.tmp / "older")
        self.owe(31 * 24)
        self.passes()

    def test_a_commit_dated_in_the_future_buys_no_time(self):
        self.refused((self.owe(-48)[:12], "overdue"))

    def test_the_marker_is_a_line_of_its_own(self):
        p = self.p
        sha = p.commit({"src/fix.py": "x = 1\n"}, "fix: live\n\nSays why Review: owed exists.")
        self.refused((sha[:12], "no accepted review covers it"))
        p.git("reset", "-q", "--hard", p.base)
        p.commit({"docs/guide.md": "new\n"}, "docs: live\n\nReview: owed")
        self.passes()  # text owes no review, whatever it says

    # -- no verdict --

    def test_what_cannot_be_judged_is_no_verdict(self):
        p = self.p
        self.no_verdict("holds no commit")
        p.task("one", p.base)
        self.passes()
        for spec in ("main", "main...one", "main..", "0000000000000000000000000000000000000000..one"):
            with self.subTest(spec):
                self.no_verdict("does not name two commits", "--range", spec)
        self.no_verdict("is not inside a git checkout", cwd=self.tmp)
        p.git("clone", "-q", "--depth", "3", "file://%s" % p.root, str(self.tmp / "shallow"))
        self.no_verdict("this clone is shallow", "--range", "HEAD~1..HEAD", cwd=self.tmp / "shallow")
        p.commit({"docs/reviews/notes.md": "# Notes\n"})
        self.no_verdict("docs/reviews/notes.md: missing section(s)")

    def test_a_config_it_cannot_use_is_no_verdict(self):
        p = self.p
        p.task("one", p.base)
        # The project is its own install here, as it is in CI: no variable names one.
        del os.environ["FLEET_CONTEXT_ROOT"]
        config = make_install(p.root) / CONFIG
        cfg = read_json(FIXTURE_INSTALL / CONFIG)
        write_json(config, cfg)
        self.passes()
        write_json(config, {**cfg, "repo": {"landing_branch": "trunk"}})
        self.no_verdict("the range origin/trunk..HEAD does not name")
        for key, value in [("dir", "."), ("dir", "../x"), ("dir", ""), ("text_paths", "docs"),
                           ("text_paths", [""]), ("ci_authors", None)]:
            with self.subTest(key=key, value=value):
                write_json(config, {**cfg, "review": {**cfg["review"], key: value}})
                self.no_verdict("no usable review.%s" % key)
        write_json(config, {k: v for k, v in cfg.items() if k != "review"})
        self.no_verdict("no usable review.dir")

    # -- the install --

    def test_the_text_paths_of_the_example_config_are_every_md_file_under_docs(self):
        paths = read_json(HERE / "config.example.json")["review"]["text_paths"]
        self.p.commit({"docs/a/b.md": "x\n", "docs/a/b.py": "x\n"})
        self.assertEqual(self.p.git("ls-files", "--", *paths).split(), ["docs/a/b.md", "docs/guide.md"])

    def test_the_pre_push_hook_of_the_install_section_refuses_and_lets_through(self):
        p = self.p
        block = re.search(r"```bash\n(#!/usr/bin/env bash\n# pre-push.*?)```",
                          (HERE / "SKILL.md").read_text(encoding="utf-8"), re.DOTALL).group(1)
        hook = p.root / ".git/hooks/pre-push"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text(replace(block, "<fleet checkout>", str(REPO)))
        hook.chmod(0o755)
        p.git("init", "-q", "--bare", str(self.tmp / "origin.git"))
        p.git("remote", "add", "origin", str(self.tmp / "origin.git"))
        p.git("push", "-q", "--no-verify", "origin", "main")
        p.branch("one", p.base)
        sha = p.commit({"src/one.py": "x = 1\n"})
        p.git("push", "-q", "origin", "one")            # another branch is not the landing branch
        p.git("push", "-q", "origin", "one:main", ok=(1,))
        self.assertEqual(p.git("ls-remote", "origin", "refs/heads/main").split()[0], p.base)
        p.review(p.base, sha)
        # From a linked worktree, where git gives a hook another GIT_DIR.
        p.git("worktree", "add", "-q", "--detach", str(self.tmp / "linked"), "one")
        p.git("-C", str(self.tmp / "linked"), "push", "-q", "origin", "HEAD:main")
        self.assertEqual(p.git("ls-remote", "origin", "refs/heads/main").split()[0], p.git("rev-parse", "one"))

    def test_it_runs_through_a_skill_link(self):
        self.p.task("one", self.p.base)
        (self.tmp / "link").symlink_to(HERE)
        self.passes(script=self.tmp / "link/check_review.py")


if __name__ == "__main__":
    unittest.main()

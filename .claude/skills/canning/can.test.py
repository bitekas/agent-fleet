#!/usr/bin/env python3
"""Tests for can.py: the four modes through the real command line, their exit
codes and their lines, against an invented agent home in a temporary directory.

Every case builds its own agents root under tempfile.mkdtemp(): a host.json
naming it (FLEET_HOST_CONFIG), an agent home `ada` whose config directory is a
copy of fixtures/config (CLAUDE_CONFIG_DIR), and CLAUDE_CODE_SESSION_ID set to
the fixture's session. Nothing outside that directory is read or written, and
it is removed when the case ends.

fixtures/config PINS THE SUBAGENT LAYOUT can.py reads (Claude Code's own,
measured as SKILL.md section 4 says): the session transcript at
projects/<slug>/<session>.jsonl, and beside it <session>/subagents/ holding
agent-<id>.jsonl and agent-<id>.meta.json for every subagent at every depth,
one flat directory. The tree has three depths: a0..01 at depth 1 with
`finished` ABSENT (a running subagent), a0..02 at depth 2 with `finished:
false` (one that died with an earlier process), a0..03 at depth 3 with
`finished` absent, two with `finished: true` (counted, never listed), the
extra keys a real meta carries (toolUseId, model, isFork: ignored), and the
non-agent entry `model-calls/` (ignored). Change the layout and these cases red
by name.

THREE CONTROLS HOLD THIS FILE UP. Each is a case, not a comment, and each
removal leaves a suite that passes while measuring nothing:

  1. EVERY REFUSAL STARTS FROM A GREEN. A verify case first fills the can and
     requires VERIFIED, then breaks exactly one thing and requires INCOMPLETE
     with the finding that names THAT thing. Without the green, a verify that
     refused everything would pass every refusal case; without the named
     finding, a verify that refused for another reason would.
  2. "none" HAS ITS OWN POSITIVE CASE. The missing-layout case requires
     NO VERDICT and no empty list; test_empty_subagents_dir_reads_none requires
     that the same instrument CAN say none when the directory is there and
     empty. A can.py that printed NO VERDICT for everything would pass the
     first alone.
  3. EVERY REMOVAL CASE CHECKS THE VICTIM SURVIVED. A refused close asserts the
     directory it was pointed at, or the symlink's target, is still there; the
     successful close asserts that a file outside the can, reached through a
     symlink inside it, is still there. Exit 2 alone cannot see a refusal that
     deleted first and complained after.

Run: python3 .claude/skills/canning/can.test.py   (exit 0 only when every case passes)
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(os.path.realpath(__file__)).parent
SCRIPT = HERE / "can.py"
FIXTURE_CONFIG = HERE / "fixtures" / "config"
SID = "00000000-0000-4000-8000-000000000001"
PROJECT = "projects/-example-agents-ada-project"
SCRUB = ("FLEET_CONTEXT_ROOT", "FLEET_HOST_CONFIG", "FLEET_SECRETS_DIR", "CLAUDE_CONFIG_DIR",
         "CLAUDE_CODE_SESSION_ID", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
         "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR")
QUESTION = "slack:channel:C0EXAMPLE01:1767000000.000100"
OTHER_QUESTION = "slack:channel:C0EXAMPLE02:1767000000.000200"
FILL_RE = re.compile(r"<fill[^>]*>")


class CanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="can-test-")))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for d in (self.tmp, *self.tmp.parents):
            if os.path.lexists(d / ".git"):
                self.fail(f"the temporary root {self.tmp} lies inside the git tree {d}; "
                          "point TMPDIR outside any checkout")
        self.agents = self.tmp / "agents"
        self.home = self.agents / "ada"
        self.config = self.home / ".claude"
        shutil.copytree(FIXTURE_CONFIG, self.config)
        (self.home / "state").mkdir()
        self.cans = self.home / "state" / "cans"
        self.subagents = self.config / PROJECT / SID / "subagents"
        host = self.tmp / "host.json"
        host.write_text(json.dumps({"schema": 1, "agents_root": str(self.agents),
                                    "fleet_checkout": str(self.tmp / "fleet"),
                                    "claims_dir": str(self.tmp / "claims")}), encoding="utf-8")
        (self.tmp / "userhome").mkdir()
        (self.tmp / "gitconfig").write_text("", encoding="utf-8")
        self.env = {k: v for k, v in os.environ.items() if k not in SCRUB}
        self.env.update({"FLEET_HOST_CONFIG": str(host), "CLAUDE_CONFIG_DIR": str(self.config),
                         "CLAUDE_CODE_SESSION_ID": SID, "HOME": str(self.tmp / "userhome"),
                         "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(self.tmp / "gitconfig"),
                         "PYTHONDONTWRITEBYTECODE": "1"})

    # ------------------------------------------------------------ helpers

    def can(self, *args, env=None):
        return subprocess.run([sys.executable, "-B", str(SCRIPT), *map(str, args)],
                              capture_output=True, text=True, env=env or self.env,
                              cwd=str(self.tmp), timeout=120)

    def ok(self, r, code=0):
        self.assertEqual(r.returncode, code, f"exit {r.returncode}\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}")
        return r

    def new(self, slug="example-task", *extra, level="task"):
        r = self.ok(self.can("new", slug, "--level", level, *extra))
        first = r.stdout.splitlines()[0]
        self.assertTrue(first.startswith("CAN "), r.stdout)
        return Path(first[4:]), r.stdout

    def text(self, can_dir):
        return (can_dir / "can.md").read_text(encoding="utf-8")

    def section(self, can_dir, name):
        m = re.search(r"^## " + re.escape(name) + r"\n(.*?)(?=^## |\Z)", self.text(can_dir), re.M | re.S)
        self.assertIsNotNone(m, f"no section {name}")
        return m.group(1)

    def fill(self, can_dir, statuses=None, waiting=QUESTION):
        """Replace every placeholder: a subagent's status from `statuses` (default
        stale), its note written into agents/ for a stopped one, `waiting on`
        naming `waiting`, everything else filled with plain text."""
        statuses = statuses or {}
        out, cur = [], None
        for line in self.text(can_dir).split("\n"):
            m = re.match(r"- id: (\S+)", line)
            if m:
                cur = m.group(1)
            if "<fill" in line:
                key = line.strip().split(":", 1)[0]
                status = statuses.get(cur, "stale")
                if key == "status":
                    value = status
                elif key == "note":
                    if status == "stopped":
                        (can_dir / "agents" / f"{cur}.md").write_text("a note\n", encoding="utf-8")
                        value = f"agents/{cur}.md"
                    else:
                        value = f"none - {status}"
                elif key == "waiting on":
                    value = f"Ada Example; {waiting}; OFF Ada Example until 2026-12-21T08:00Z (outside hours)"
                else:
                    value = "filled by the test"
                line = FILL_RE.sub(value, line)
            out.append(line)
        (can_dir / "can.md").write_text("\n".join(out), encoding="utf-8")

    def edit(self, can_dir, old, new):
        t = self.text(can_dir)
        self.assertEqual(t.count(old), 1, f"{old!r} occurs {t.count(old)} times")
        (can_dir / "can.md").write_text(t.replace(old, new), encoding="utf-8")

    def verified(self, can_dir):
        r = self.ok(self.can("verify", can_dir))
        self.assertEqual(r.stdout.strip(), f"VERIFIED {can_dir}")

    def incomplete(self, can_dir, needle):
        r = self.ok(self.can("verify", can_dir), 1)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], f"INCOMPLETE {can_dir}")
        self.assertTrue(any(needle in line for line in lines[1:]), f"no finding with {needle!r}:\n{r.stdout}")
        self.assertTrue(all(line.startswith("- ") for line in lines[1:]), r.stdout)
        return lines[1:]

    def git(self, cwd, *args):
        r = subprocess.run(["git", "-C", str(cwd), "-c", "user.name=Ada Example",
                            "-c", "user.email=ada@example.com", "-c", "commit.gpgsign=false", *args],
                           capture_output=True, text=True, env=self.env, timeout=60)
        self.assertEqual(r.returncode, 0, f"git {args}: {r.stderr}")
        return r.stdout.strip()

    def repo(self, name="repo", upstream=True):
        repo = self.tmp / name
        repo.mkdir()
        self.git(repo, "init", "-q", "-b", "main")
        (repo / "a.txt").write_text("one\n", encoding="utf-8")
        self.git(repo, "add", "a.txt")
        self.git(repo, "commit", "-q", "-m", "one")
        if upstream:
            remote = self.tmp / f"{name}-remote.git"
            self.git(self.tmp, "init", "-q", "--bare", "-b", "main", str(remote))
            self.git(repo, "remote", "add", "origin", str(remote))
            self.git(repo, "push", "-q", "-u", "origin", "main")
        return repo

    # ------------------------------------------------------- new: inventory

    def test_new_lists_unfinished_candidates_and_counts_finished(self):
        can_dir, out = self.new()
        self.assertEqual(can_dir.parent, self.cans)
        self.assertRegex(can_dir.name, r"^\d{8}T\d{4}Z-example-task$")
        self.assertTrue((can_dir / "files").is_dir() and (can_dir / "agents").is_dir())
        self.assertIn("subagents: 3 unfinished, 2 finished", out.splitlines())
        self.assertIn(f"session: {SID}", out.splitlines())
        sub = self.section(can_dir, "Subagents")
        ids = re.findall(r"^- id: (\S+)$", sub, re.M)
        self.assertEqual(ids, ["a0000000000000001", "a0000000000000002", "a0000000000000003"],
                         "the unfinished ones (finished absent or false), by depth, and no finished one")
        expect = {"a0000000000000001": ("software-engineer", "Build the example widget", "root", 1),
                  "a0000000000000002": ("qa-engineer", "Test the example widget", "a0000000000000001", 2),
                  "a0000000000000003": ("Explore", "Find the example config", "a0000000000000002", 3)}
        for aid, (typ, desc, parent, depth) in expect.items():
            block = re.search(r"^- id: " + aid + r"\n((?:  .*\n)+)", sub, re.M).group(1)
            self.assertIn(f"  type: {typ}\n", block)
            self.assertIn(f"  description: {desc}\n", block)
            self.assertIn(f"  parent: {parent}\n", block)
            self.assertIn(f"  depth: {depth}\n", block)
            self.assertIn(f"  transcript: {self.subagents}/agent-{aid}.jsonl\n", block)
            self.assertIn("  status: <fill", block)
            self.assertIn("  note: <fill", block)
        self.assertIn(f"Finished: 2, not listed; their transcripts are in {self.subagents}.", sub)
        self.assertNotIn("model-calls", sub)
        header = self.text(can_dir).split("\n\n", 1)[0].splitlines()
        self.assertEqual([h.split(":", 1)[0] for h in header],
                         ["level", "created", "agent", "session", "transcript", "requester",
                          "request", "waiting on", "why"])
        self.assertIn("level: task", header)
        self.assertIn("agent: ada", header)
        self.assertIn(f"transcript: {self.config}/{PROJECT}/{SID}.jsonl", header)
        self.assertRegex(header[1], r"^created: \d{4}-\d\d-\d\dT\d\d:\d\dZ$")

    def test_every_placeholder_is_one_bracket_pair(self):
        """A hint holding '<' or '>' has no unambiguous end, so a partial edit
        could leave half a placeholder that verify no longer sees."""
        for level in ("task", "agent"):
            can_dir, _ = self.new(f"brackets-{level}", level=level)
            for ph in re.findall(r"<fill[^\n]*?>", self.text(can_dir)):
                self.assertRegex(ph, r"^<fill(: [^<>\n]*)?>$")

    def test_task_sections_and_agent_sections(self):
        task, _ = self.new("sections-task")
        agent, _ = self.new("sections-agent", level="agent")
        self.assertEqual(re.findall(r"^## (.+)$", self.text(task), re.M),
                         ["Task", "Where it stands", "Worktrees", "Processes", "Files", "Subagents",
                          "Waits and timers", "Owed", "Restore"])
        self.assertEqual(re.findall(r"^## (.+)$", self.text(agent), re.M),
                         ["Why", "Task cans", "Followers and monitors", "Scheduled tasks", "Claims",
                          "Owed", "Hold intake", "Restore"])
        self.assertIn(f"- {task.name}: <fill", self.section(agent, "Task cans"))

    def test_missing_layout_prints_no_verdict_never_an_empty_list(self):
        shutil.rmtree(self.subagents)
        can_dir, out = self.new()
        self.assertTrue(any(line.startswith("subagents: NO VERDICT: no ") for line in out.splitlines()), out)
        sub = self.section(can_dir, "Subagents")
        self.assertIn("subagents: NO VERDICT:", sub)
        self.assertIn("<fill", sub, "the agent must list the tree by hand, so verify refuses until it does")
        self.assertNotIn("none:", sub)
        self.assertNotRegex(sub, r"^- id:", "a missing layout lists nothing as if it were the tree")

    def test_unset_session_is_no_verdict_for_session_transcript_and_subagents(self):
        env = dict(self.env)
        del env["CLAUDE_CODE_SESSION_ID"]
        r = self.ok(self.can("new", "no-session", "--level", "task", env=env))
        for key in ("session", "transcript", "subagents"):
            self.assertIn(f"{key}: NO VERDICT: CLAUDE_CODE_SESSION_ID is unset", r.stdout.splitlines())
        can_dir = Path(r.stdout.splitlines()[0][4:])
        self.assertRegex(self.text(can_dir), r"(?m)^session: <fill")
        self.assertRegex(self.text(can_dir), r"(?m)^transcript: <fill")

    def test_no_transcript_is_no_verdict(self):
        env = dict(self.env, CLAUDE_CODE_SESSION_ID="00000000-0000-4000-8000-0000000000ff")
        r = self.ok(self.can("new", "other-session", "--level", "task", env=env))
        self.assertTrue(any(line.startswith("transcript: NO VERDICT: no transcript matches")
                            for line in r.stdout.splitlines()), r.stdout)
        self.assertTrue(any(line.startswith("subagents: NO VERDICT:") for line in r.stdout.splitlines()))

    def test_empty_subagents_dir_reads_none(self):
        """Control for the missing-layout and unknown-entry cases: the instrument
        CAN say none, for an empty directory and for one holding only the entry
        measured as not a subagent. Without it, an inventory that never said none
        would pass every NO VERDICT test."""
        shutil.rmtree(self.subagents)
        self.subagents.mkdir()
        can_dir, out = self.new()
        self.assertIn("subagents: none (0 finished)", out.splitlines())
        sub = self.section(can_dir, "Subagents")
        self.assertTrue(sub.strip().startswith("none:"), sub)
        self.assertNotIn("<fill", sub)
        (self.subagents / "model-calls").mkdir()
        (self.subagents / "model-calls" / "example.json").write_text("{}", encoding="utf-8")
        _, out = self.new("model-calls-only")
        self.assertIn("subagents: none (0 finished)", out.splitlines())

    def test_a_meta_that_does_not_parse_is_no_verdict_for_that_entry(self):
        (self.subagents / "agent-a0000000000000009.meta.json").write_text("{not json", encoding="utf-8")
        (self.subagents / "agent-a0000000000000008.jsonl").write_text("{}\n", encoding="utf-8")
        meta = json.loads((self.subagents / "agent-a0000000000000001.meta.json").read_text())
        del meta["spawnDepth"]
        (self.subagents / "agent-a0000000000000007.meta.json").write_text(json.dumps(meta))
        can_dir, out = self.new()
        lines = out.splitlines()
        self.assertTrue(any(line.startswith("subagent a0000000000000009: NO VERDICT: "
                                            "agent-a0000000000000009.meta.json does not parse")
                            for line in lines), out)
        self.assertIn("subagent a0000000000000008: NO VERDICT: agent-a0000000000000008.jsonl has no "
                      "agent-a0000000000000008.meta.json beside it", lines)
        self.assertIn("subagent a0000000000000007: NO VERDICT: agent-a0000000000000007.meta.json has no "
                      "spawnDepth of 1 or more", lines)
        sub = self.section(can_dir, "Subagents")
        for aid in ("a0000000000000001", "a0000000000000002", "a0000000000000003",
                    "a0000000000000007", "a0000000000000008", "a0000000000000009"):
            self.assertRegex(sub, r"(?m)^- id: " + aid + "$")
        self.assertRegex(sub, r"(?m)^- id: a0000000000000009\n  NO VERDICT: ")

    def test_an_agent_entry_in_an_unknown_form_is_no_verdict_not_none(self):
        """A renamed meta in a directory that is still there must not read as none."""
        shutil.rmtree(self.subagents)
        self.subagents.mkdir()
        (self.subagents / "model-calls").mkdir()
        (self.subagents / "agent-a0000000000000006.json").write_text("{}", encoding="utf-8")
        can_dir, out = self.new()
        lines = out.splitlines()
        self.assertNotIn("subagents: none (0 finished)", lines)
        self.assertTrue(any(line.startswith("subagent agent-a0000000000000006.json: NO VERDICT: ")
                            for line in lines), out)
        self.assertIn("<fill", self.section(can_dir, "Subagents"))

    def test_a_renamed_file_prefix_is_no_verdict_not_none(self):
        """Every subagent's files renamed to another prefix leave a directory with
        no agent- entry at all: skipping what it does not know, the inventory
        would read that as none."""
        shutil.rmtree(self.subagents)
        self.subagents.mkdir()
        (self.subagents / "model-calls").mkdir()
        for name in ("subagent-a0000000000000006.meta.json", "subagent-a0000000000000006.jsonl"):
            (self.subagents / name).write_text("{}\n", encoding="utf-8")
        can_dir, out = self.new()
        lines = out.splitlines()
        self.assertNotIn("subagents: none (0 finished)", lines)
        for name in ("subagent-a0000000000000006.meta.json", "subagent-a0000000000000006.jsonl"):
            self.assertTrue(any(line.startswith(f"subagent {name}: NO VERDICT: {name} is not an entry this "
                                                f"inventory knows") for line in lines), out)
        self.assertFalse(any(line.startswith("subagent model-calls:") for line in lines), out)
        sub = self.section(can_dir, "Subagents")
        self.assertRegex(sub, r"(?m)^- id: subagent-a0000000000000006\.jsonl\n  NO VERDICT: ")
        self.assertIn("<fill", sub)

    # ------------------------------------------------------- new: worktrees

    def test_new_worktree_records_path_branch_head_upstream_and_uncommitted(self):
        repo = self.repo()
        head = self.git(repo, "rev-parse", "HEAD")
        (repo / "a.txt").write_text("two\n", encoding="utf-8")
        (repo / "new.txt").write_text("untracked\n", encoding="utf-8")
        bare = self.repo("bare-upstream", upstream=False)
        can_dir, out = self.new("worktrees", "--worktree", repo / ".", "--worktree", bare)
        wt = self.section(can_dir, "Worktrees")
        self.assertIn(f"- path: {repo}\n  branch: main\n  HEAD: {head}\n  upstream: origin/main {head}\n"
                      f"  uncommitted: 2 paths\n  what the uncommitted work is: <fill>\n", wt)
        bare_head = self.git(bare, "rev-parse", "HEAD")
        self.assertIn(f"- path: {bare}\n  branch: main\n  HEAD: {bare_head}\n  upstream: none\n"
                      f"  uncommitted: 0 paths\n", wt)
        self.assertIn(f"worktree: {repo} main {head} uncommitted 2", out.splitlines())

    def test_new_refuses_a_worktree_that_is_not_one_and_creates_nothing(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        for bad in (plain, self.tmp / "absent"):
            r = self.ok(self.can("new", "bad-worktree", "--level", "task", "--worktree", bad), 2)
            self.assertTrue(r.stderr.startswith("refusing: --worktree"), r.stderr)
        self.assertFalse(self.cans.exists() and any(self.cans.iterdir()))

    # ------------------------------------------------------------ new: naming

    def test_new_twice_in_the_same_minute_does_not_overwrite_the_first(self):
        for _ in range(3):
            first, _ = self.new("same-slug")
            (first / "can.md").write_text("the first can\n", encoding="utf-8")
            r = self.can("new", "same-slug", "--level", "task")
            if r.returncode == 0:  # the minute rolled over between the two: try again
                second = Path(r.stdout.splitlines()[0][4:])
                self.assertNotEqual(second, first)
                self.assertEqual((first / "can.md").read_text(), "the first can\n")
                shutil.rmtree(first)
                shutil.rmtree(second)
                continue
            self.ok(r, 2)
            self.assertIn("already exists", r.stderr)
            self.assertEqual((first / "can.md").read_text(), "the first can\n")
            break
        else:
            self.fail("three minute boundaries in a row: no verdict on the same-minute refusal")
        target = self.cans / "20261218T0230Z-explicit"
        self.new("explicit", "--dir", target)
        (target / "can.md").write_text("the first can\n", encoding="utf-8")
        self.ok(self.can("new", "explicit", "--level", "task", "--dir", target), 2)
        self.assertEqual((target / "can.md").read_text(), "the first can\n")

    def test_new_dir_must_be_a_can_name_directly_inside_cans(self):
        self.cans.mkdir()
        outside = self.tmp / "20261218T0230Z-outside"
        cases = {
            outside: "is not directly inside",
            self.cans / "20261218T0230Z-x" / "20261218T0230Z-nested": "is not directly inside",
            self.cans / ".." / "20261218T0230Z-dotdot": "is not directly inside",
            self.cans: "already exists",
            self.cans / "not-a-can-name": "is not <YYYYMMDDTHHMMZ>-<slug>",
            self.cans / "20261218T0230Z-other-slug": "names the slug 'other-slug'",
        }
        for path, why in cases.items():
            r = self.ok(self.can("new", "x", "--level", "task", "--dir", path), 2)
            self.assertIn(why, r.stderr, path)
        self.assertFalse(outside.exists())
        self.assertEqual(list(self.cans.iterdir()), [])
        for slug in ("Upper", "has space", "../up", "-lead", ""):
            self.ok(self.can("new", slug, "--level", "task"), 2)

    # ---------------------------------------------------------------- verify

    def test_verify_passes_a_filled_can(self):
        can_dir, _ = self.new()
        r = self.ok(self.can("verify", can_dir), 1)  # a fresh can is never complete
        self.assertIn("a <fill> left", r.stdout)
        self.fill(can_dir)
        self.verified(can_dir)

    def test_verify_refuses_a_fill_left(self):
        can_dir, _ = self.new()
        self.fill(can_dir)
        self.verified(can_dir)
        self.edit(can_dir, "## Owed\n\nfilled by the test", "## Owed\n\n<fill: what is owed>")
        self.incomplete(can_dir, "a <fill> left: <fill: what is owed>")

    def test_verify_refuses_a_moved_head(self):
        repo = self.repo()
        can_dir, _ = self.new("moved-head", "--worktree", repo)
        self.fill(can_dir)
        self.verified(can_dir)
        (repo / "a.txt").write_text("moved\n", encoding="utf-8")
        self.git(repo, "commit", "-q", "-am", "moved")
        self.incomplete(can_dir, f"worktree {repo}: HEAD moved")

    def test_verify_refuses_a_missing_worktree(self):
        repo = self.repo()
        can_dir, _ = self.new("gone-worktree", "--worktree", repo)
        self.fill(can_dir)
        self.verified(can_dir)
        shutil.rmtree(repo)
        self.incomplete(can_dir, f"worktree {repo} is missing")

    def test_verify_refuses_a_missing_note_named_in_subagents(self):
        can_dir, _ = self.new()
        self.fill(can_dir, statuses={"a0000000000000001": "stopped", "a0000000000000003": "stopped"})
        self.verified(can_dir)
        (can_dir / "agents" / "a0000000000000003.md").unlink()
        self.incomplete(can_dir, "subagent a0000000000000003: note agents/a0000000000000003.md is missing")

    def test_verify_refuses_a_stopped_subagent_without_a_note(self):
        can_dir, _ = self.new()
        self.fill(can_dir, statuses={"a0000000000000001": "stopped"})
        self.verified(can_dir)
        self.edit(can_dir, "note: agents/a0000000000000001.md", "note: none")
        self.incomplete(can_dir, "subagent a0000000000000001 is stopped")

    def test_verify_refuses_a_status_outside_the_list(self):
        can_dir, _ = self.new()
        self.fill(can_dir)
        self.verified(can_dir)
        t = self.text(can_dir).replace("status: stale", "status: running", 1)
        (can_dir / "can.md").write_text(t, encoding="utf-8")
        self.incomplete(can_dir, "status 'running' is not one of")

    def test_verify_refuses_a_missing_copied_file_named_in_files(self):
        can_dir, _ = self.new()
        self.fill(can_dir)
        (can_dir / "files" / "example.log").write_text("copied\n", encoding="utf-8")
        t = self.text(can_dir).replace("## Files\n\nfilled by the test",
                                       "## Files\n\n- /example/tmp/example.log -> files/example.log")
        (can_dir / "can.md").write_text(t, encoding="utf-8")
        self.verified(can_dir)
        (can_dir / "files" / "example.log").unlink()
        self.incomplete(can_dir, "files/example.log is missing")

    def test_verify_refuses_a_missing_referenced_file_named_in_files(self):
        """A referenced file is only named, not copied: gone, the resume cannot
        find it, so verify names it rather than passing the bullet on its form."""
        notes = self.home / "notes" / "example-notes.md"
        notes.parent.mkdir(parents=True)
        notes.write_text("kept\n", encoding="utf-8")
        can_dir, _ = self.new()
        self.fill(can_dir)
        self.edit(can_dir, "## Files\n\nfilled by the test",
                  f"## Files\n\n- {notes} (referenced)\n- `{notes}` (referenced)")
        self.verified(can_dir)
        notes.unlink()
        self.incomplete(can_dir, f"{notes} (referenced) is missing")
        self.assertEqual(2, self.can("verify", can_dir).stdout.count("(referenced) is missing"))
        self.edit(can_dir, f"- `{notes}` (referenced)", "- (referenced)")
        self.incomplete(can_dir, "a (referenced) bullet that names no path")

    def test_verify_refuses_an_agent_can_naming_a_task_can_that_does_not_exist(self):
        task, _ = self.new("the-task")
        self.fill(task)
        agent, out = self.new("account-handover", level="agent")
        self.assertIn("task cans: 1 open", out.splitlines())
        self.fill(agent)
        self.verified(agent)
        self.ok(self.can("close", task, "--outcome", "dropped"))
        self.incomplete(agent, f"names the task can {task.name}, which does not exist")

    def test_verify_refuses_a_missing_section_and_an_empty_one(self):
        can_dir, _ = self.new()
        self.fill(can_dir)
        self.verified(can_dir)
        self.edit(can_dir, "## Owed\n\nfilled by the test\n", "## Owed\n\n\n")
        self.incomplete(can_dir, "'## Owed' is empty")
        self.edit(can_dir, "## Owed\n", "")
        self.incomplete(can_dir, "no '## Owed' section")

    def test_verify_refuses_a_bullet_it_cannot_read(self):
        """A hand-written entry in another form would be skipped, and the HEAD,
        note or file it names would then go unchecked behind a VERIFIED."""
        repo = self.repo()
        can_dir, _ = self.new("hand-written", "--worktree", repo)
        self.fill(can_dir)
        self.verified(can_dir)
        good = self.text(can_dir)
        for section, bullet in (("Worktrees", "- /example/other-worktree on main"),
                                ("Subagents", "- a0000000000000009 stopped, see its note"),
                                ("Files", "- /example/tmp/example.log copied to files")):
            (can_dir / "can.md").write_text(good.replace(f"## {section}\n\n", f"## {section}\n\n{bullet}\n", 1),
                                            encoding="utf-8")
            self.incomplete(can_dir, f"a '## {section}' line verify cannot read")
        notes = self.home / "notes.md"
        notes.write_text("kept\n", encoding="utf-8")
        (can_dir / "can.md").write_text(good.replace("## Files\n\nfilled by the test",
                                                     f"## Files\n\n- {notes} (referenced)"),
                                        encoding="utf-8")
        self.verified(can_dir)

    def test_verify_and_close_refuse_what_is_not_a_can(self):
        self.cans.mkdir()
        for mode in (("verify",), ("close", "--outcome", "dropped")):
            for path in (self.tmp, self.cans, self.cans / "20261218T0230Z-absent"):
                args = [mode[0], path, *mode[1:]]
                self.ok(self.can(*args), 2)

    # ------------------------------------------------------------------ close

    def test_close_logs_one_line_and_removes_the_can_without_following_a_symlink(self):
        can_dir, _ = self.new()
        outside = self.tmp / "outside.txt"
        outside.write_text("keep me\n", encoding="utf-8")
        os.symlink(outside, can_dir / "files" / "link-out")
        os.symlink(self.tmp, can_dir / "agents" / "dir-link-out")
        r = self.ok(self.can("close", can_dir, "--outcome", "restored", "--note", "resumed\nin thread"))
        self.assertEqual(r.stdout.strip(), f"CLOSED {can_dir.name} restored")
        self.assertFalse(os.path.lexists(can_dir))
        self.assertEqual(outside.read_text(), "keep me\n")
        self.assertTrue((self.tmp / "host.json").is_file())
        log = (self.cans / "closed.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(log), 1, log)
        self.assertRegex(log[0], r"^\d{4}-\d\d-\d\dT\d\d:\d\dZ " + re.escape(can_dir.name)
                         + r" restored resumed in thread$")
        self.assertEqual([p.name for p in self.cans.iterdir()], ["closed.log"])

    def test_close_without_a_note_logs_a_dash(self):
        can_dir, _ = self.new()
        self.ok(self.can("close", can_dir, "--outcome", "dropped"))
        line = (self.cans / "closed.log").read_text(encoding="utf-8").strip()
        self.assertTrue(line.endswith(f" {can_dir.name} dropped -"), line)

    def test_a_second_close_is_a_refusal_not_a_crash(self):
        can_dir, _ = self.new()
        self.ok(self.can("close", can_dir, "--outcome", "dropped"))
        r = self.ok(self.can("close", can_dir, "--outcome", "dropped"), 2)
        self.assertIn(f"no can at {can_dir}; closed.log has it:", r.stderr)
        self.assertEqual(len((self.cans / "closed.log").read_text().splitlines()), 1)

    def test_close_refuses_outside_dotdot_symlink_and_the_cans_dir(self):
        can_dir, _ = self.new()
        outside = self.tmp / "20261218T0230Z-outside"
        outside.mkdir()
        link_in = self.cans / "20261218T0231Z-link-in"
        os.symlink(can_dir, link_in)
        link_out = self.cans / "20261218T0232Z-link-out"
        os.symlink(outside, link_out)
        cases = {
            outside: "is not directly inside",
            self.cans / ".." / "state": "is not directly inside",
            can_dir / ".." / ".." / "cans" / ".." / "20261218T0230Z-outside": "is not directly inside",
            can_dir / "..": "the cans directory itself",
            self.cans: "the cans directory itself",
            link_in: "is a symlink",
            str(link_in) + "/": "is a symlink",
            link_out: "is a symlink",
            can_dir / "files": "is not directly inside",
        }
        for path, why in cases.items():
            r = self.ok(self.can("close", path, "--outcome", "dropped"), 2)
            self.assertIn(why, r.stderr, path)
        self.assertTrue((can_dir / "can.md").is_file())
        self.assertTrue(outside.is_dir())
        self.assertTrue(os.path.islink(link_in) and os.path.islink(link_out))
        self.assertTrue((self.home / "state").is_dir())
        self.assertFalse((self.cans / "closed.log").exists())

    # ------------------------------------------------------------------- list

    def test_list_prints_none_with_no_can(self):
        self.assertEqual(self.ok(self.can("list")).stdout.strip(), "NONE")
        self.cans.mkdir()
        (self.cans / "closed.log").write_text("2026-12-18T02:30Z 20261218T0230Z-x dropped -\n")
        self.assertEqual(self.ok(self.can("list")).stdout.strip(), "NONE")

    def test_list_prints_one_line_per_open_can(self):
        a, _ = self.new("first-task")
        b, _ = self.new("second-task", level="agent")
        self.fill(a)
        lines = self.ok(self.can("list")).stdout.splitlines()
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(lines[0].startswith(f"CAN {a} | task | 20"), lines[0])
        self.assertIn(f"| waiting on: Ada Example; {QUESTION}; OFF Ada Example", lines[0])
        self.assertTrue(lines[0].endswith("| why: filled by the test"), lines[0])
        self.assertTrue(lines[1].startswith(f"CAN {b} | agent | 20"), lines[1])

    def test_list_waiting_on_filters_by_address(self):
        a, _ = self.new("waits-on-ada")
        b, _ = self.new("waits-on-ben")
        self.fill(a, waiting=QUESTION)
        self.fill(b, waiting=OTHER_QUESTION)
        r = self.ok(self.can("list", "--waiting-on", QUESTION)).stdout.splitlines()
        self.assertEqual(len(r), 1, r)
        self.assertTrue(r[0].startswith(f"CAN {a} |"))
        conversation = QUESTION.rsplit(":", 1)[0]  # a reply outside the question's thread
        r = self.ok(self.can("list", "--waiting-on", conversation)).stdout.splitlines()
        self.assertEqual([line.split(" | ")[0] for line in r], [f"CAN {a}"])
        legacy = "slack:" + QUESTION.split(":")[2]  # the legacy one-colon form of the channel
        r = self.ok(self.can("list", "--waiting-on", legacy)).stdout.splitlines()
        self.assertEqual([line.split(" | ")[0] for line in r], [f"CAN {a}"])
        r = self.ok(self.can("list", "--waiting-on", "slack:channel:C0EXAMPLE09:1.2")).stdout.strip()
        self.assertEqual(r, "NONE")
        self.ok(self.can("list", "--waiting-on", "not an address"), 2)

    def test_list_shows_an_unreadable_can_even_under_a_filter(self):
        a, _ = self.new("broken")
        (a / "can.md").unlink()
        r = self.ok(self.can("list", "--waiting-on", QUESTION)).stdout.strip()
        self.assertEqual(r, f"CAN {a} | NO VERDICT: it has no can.md")

    # ----------------------------------------------------------- environment

    def test_a_usage_error_is_a_refusal_in_its_own_words(self):
        for args in (("new", "x"), ("new", "x", "--level", "both"), ("close", self.cans / "x"),
                     ("close", self.cans / "x", "--outcome", "kept"), ("nonsense",)):
            r = self.ok(self.can(*args), 2)
            self.assertIn("\nrefusing: ", "\n" + r.stderr, r.stderr)

    def test_no_agent_home_is_no_verdict(self):
        env = dict(self.env)
        del env["CLAUDE_CONFIG_DIR"]
        for args in (("new", "x", "--level", "task"), ("list",), ("verify", self.cans / "x"),
                     ("close", self.cans / "x", "--outcome", "dropped")):
            r = self.ok(self.can(*args, env=env), 3)
            self.assertTrue(r.stderr.startswith("NO VERDICT: CLAUDE_CONFIG_DIR is unset"), r.stderr)
        self.assertFalse(self.cans.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)

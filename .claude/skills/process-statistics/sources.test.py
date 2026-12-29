#!/usr/bin/env python3
"""sources.py: what each reader takes from Git, GitHub, the ledger and the logs, and what it leaves alone. No database and no network.

Git is the real one on repositories that each case makes. GitHub is a small program called `gh` that stands first on PATH: it answers
from a file, notes what it was asked, and refuses anything but reading. Its answers have the fields that these readers use, as GitHub's
documentation names them. The logs have the lines that a harness writes, with invented words. All names, codes, addresses and times are invented.

A READER THAT SKIPS SOMETHING SILENTLY LOOKS LIKE ONE THAT FOUND NOTHING. So where a case says that something is left out, the same case
holds something beside it that has to come through.

Run: python3 .claude/skills/process-statistics/sources.test.py [-k <name>]
"""
import json
import os
import re
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(os.path.realpath(__file__)).parent
sys.path[:0] = [str(HERE), str(HERE.parents[2] / "lib")]
import sources  # noqa: E402
from fleetlib import _testkit  # noqa: E402

START = datetime(2027, 1, 11, 9, 0, tzinfo=timezone.utc)
AGENTS = {"ada", "ben", "cy"}
KINDS = [{"pattern": r"\.lock$", "kind": "not counted"}, {"pattern": "^e2e/", "kind": "e2e tests"}, {"pattern": r"(^|/)attack", "kind": "penetration testing"},
         {"pattern": r"\.test\.", "kind": "unit tests"}, {"pattern": r"\.md$", "kind": "documents and plans"}]
FIRST_LINE = "^([A-Za-z0-9-]+): "
GH = """#!%s
import json, os, sys
with open(os.environ["GH_ASKED"], "a") as f:
    f.write(json.dumps([os.getcwd(), *sys.argv[1:]]) + "\\n")
if sys.argv[1:4] != ["api", "--method", "GET"]:
    sys.exit("this only reads")
with open(os.environ["GH_ANSWERS"]) as f:
    answers = json.load(f)
answer = answers.get(sys.argv[4])
if answer is None:
    sys.exit("gh: Not Found (HTTP 404)")
sys.stdout.write(answer if isinstance(answer, str) else json.dumps(answer))
"""


def at(minutes, seconds=0):
    return START + timedelta(minutes=minutes, seconds=seconds)


def clock(t):
    return t and f"{t:%H:%M:%S}".removesuffix(":00")


class Repository(_testkit.IsolatedTest):
    """A server's repository, and the clone of one agent whose work is in it."""

    def setUp(self):
        super().setUp()
        self.made = 0
        self.server, self.here = self.tmp / "server", self.tmp / "here"
        self.git("init", "-q", "-b", "main", str(self.server), folder=self.tmp)
        self.first = self.commit("first", {"app.py": 2}, folder=self.server)
        self.git("clone", "-q", str(self.server), str(self.here), folder=self.tmp)

    def git(self, *argv, folder=None, author="ada", given=None, **env):
        return subprocess.run(["git", "-c", f"user.name={author}", "-c", "user.email=someone@example.com", "-c", "protocol.file.allow=always", *argv], cwd=folder or self.here, input=given,
                              check=True, capture_output=True, env={**os.environ, **env}).stdout.decode().strip()

    def ask(self, *argv, given=None, **env):
        return self.git(*argv, given=given, **env)

    def commit(self, subject, files=None, *, folder=None, author="ada"):
        """A commit a minute after the last one, that adds so many lines to each of these files."""
        folder, self.made = folder or self.here, self.made + 1
        for name, lines in (files or {}).items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a") as f:
                f.writelines(f"{self.made} {n}\n" for n in range(lines))
        self.git("add", "-A", folder=folder)
        when = f"{int(at(self.made).timestamp())} +0100"
        self.git("commit", "-q", "--allow-empty", "-m", subject, folder=folder, author=author, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
        return self.git("rev-parse", "HEAD", folder=folder)

    def landed(self, *known, branch="main", codes=("7F3", "DARK-12"), pattern=FIRST_LINE):
        return [row for some in sources.landed_lines(self.ask, branch, {self.first, *known}, AGENTS, {*codes}, KINDS, pattern) for row in some]


class Landed(Repository):
    def counted(self, rows):
        return [(r["kind"], r["lines_added"], r["lines_removed"]) for r in rows]

    def test_each_kind_of_a_commit_is_a_row_and_the_first_pattern_decides(self):
        commit = self.commit("Ada: feat: 7F3", {"app.py": 3, "lib/a.py": 1, "a.test.py": 4, "e2e/a.test.py": 5, "e2e/attack.md": 6, "x/attack.py": 7, "notes.md": 8, "x.lock": 9})
        rows = self.landed()
        self.assertEqual({(r["git_commit"], r["committed_at"], r["agent"], r["ticket_codes"]) for r in rows}, {(commit, "2027-01-11 09:02:00", "ada", "7F3")})
        self.assertEqual(sorted(self.counted(rows)), [("documents and plans", 8, 0), ("e2e tests", 11, 0), ("implementation", 4, 0), ("not counted", 9, 0), ("penetration testing", 7, 0), ("unit tests", 4, 0)])

    def test_moved_changed_and_binary_files_and_names_that_nobody_expects(self):
        self.git("config", "diff.renames", "false")         # whoever has this set has the same numbers
        self.commit("a", {"long.py": 30})
        self.git("mv", "long.py", "e2e/moved.py") if (self.here / "e2e").mkdir() is None else None
        (self.here / "picture.png").write_bytes(bytes(range(256)))
        (self.here / "app.py").write_text("another\n")
        odd = self.commit("b", {"with\ttab and\nline.md": 2, "e2e/moved.py": 1, "Ünicode.test.py": 3})
        rows = [r for r in self.landed() if r["git_commit"] == odd]
        self.assertEqual(sorted(self.counted(rows)), [("documents and plans", 2, 0), ("e2e tests", 1, 0), ("implementation", 1, 2), ("unit tests", 3, 0)])

    def test_it_counts_as_git_does_over_the_whole_past(self):
        for n in range(7):
            self.commit(f"change {n}", {f"f{n % 3}.py": n + 1, "e2e/x.py": 1})
        lines = [line.split("\t") for line in self.git("log", "--numstat", "--format=", f"{self.first}..HEAD").splitlines()]
        rows = self.landed()
        self.assertEqual(sum(r["lines_added"] for r in rows), sum(int(a) for a, _, _ in lines))
        self.assertEqual(sum(r["lines_added"] for r in rows), 28 + 7)

    def test_a_commit_without_files_has_a_row_and_its_neighbours_keep_theirs(self):
        commits = [self.commit("Ben: one", {"a.py": 1}), self.commit("Cy: nothing"), self.commit("Ben: nothing either"), self.commit("Ada: two", {"b.md": 2})]
        self.assertEqual([(r["git_commit"], r["agent"], r["kind"], r["lines_added"]) for r in self.landed()],
                         [(commits[0], "ben", "implementation", 1), (commits[1], "cy", "not counted", 0), (commits[2], "ben", "not counted", 0), (commits[3], "ada", "documents and plans", 2)])

    def test_a_merge_has_no_row_and_what_is_known_is_not_asked_for_again(self):
        self.git("checkout", "-q", "-b", "side")
        one = self.commit("side", {"side.py": 1})
        self.git("checkout", "-q", "main")
        two = self.commit("main", {"main.py": 1})
        self.git("merge", "-q", "--no-ff", "-m", "merge", "side")
        self.assertEqual({r["git_commit"] for r in self.landed()}, {one, two})
        self.assertEqual({r["git_commit"] for r in self.landed(one)}, {two})
        self.assertEqual(self.landed(one, two), [])

    def test_portions_leave_no_commit_out(self):
        commits = [self.commit(f"c{n}", {"a.py": 1} if n % 2 else None) for n in range(5)]
        for size in (1, 2, 5, 6):
            with self.subTest(size), mock.patch.object(sources, "AT_ONCE", size):
                some = list(sources.landed_lines(self.ask, "main", {self.first}, AGENTS, set(), KINDS, None))
                self.assertEqual([r["git_commit"] for rows in some for r in rows], commits)
                self.assertEqual(len(some), -(-5 // size))

    def test_who_made_it(self):
        for subject, author, pattern, agent in (("Ben: fix: a", "Somebody Else", FIRST_LINE, "ben"), ("fix: a", "Cy", FIRST_LINE, "cy"), ("fix: a", "Somebody Else", FIRST_LINE, None),
                                                ("Ben: fix: a", "Somebody Else", None, None), ("Ben: fix: a", "ada", None, "ada"), ("Zoe: fix", "ada", FIRST_LINE, "ada"), ("", "ada", FIRST_LINE, "ada")):
            with self.subTest(subject=subject, author=author, pattern=pattern):
                self.assertEqual(sources.made_by(subject, author, AGENTS, pattern), agent)

    def test_the_codes_of_its_first_line_and_no_word_that_only_looks_like_one(self):
        self.commit("feat: 7f3 and DARK-12, 7F3 again, but no 7F33, 9ZZ or DARK-123\n\n7F4 in the text below", {"a.py": 1})
        self.commit("feat: nothing", {"a.py": 1})
        self.assertEqual([r["ticket_codes"] for r in self.landed(codes=("7F3", "DARK-12", "7F4", "DARK-1"))], ["7F3, DARK-12", None])

    def test_fetching_moves_nothing_of_the_agent_whose_repository_it_is(self):
        new = self.commit("landed", {"a.py": 1}, folder=self.server)
        before = self.git("for-each-ref", "--format=%(refname) %(objectname)")
        self.assertNotIn(new, before)
        branch = sources.fetched(self.ask, "origin/main")
        self.assertEqual(self.git("rev-parse", branch), new)
        self.assertEqual(self.git("for-each-ref", "--format=%(refname) %(objectname)", "--exclude=refs/process-statistics"), before)
        self.assertFalse((self.here / ".git/FETCH_HEAD").exists())
        self.assertEqual([r["git_commit"] for r in self.landed(branch=branch)], [new])


class OwnCommits(Repository):
    """Which commits belong to a piece of work, on the branches that agents really make."""

    def cut(self):
        self.git("checkout", "-q", "-b", "work")
        return self.git("rev-parse", "HEAD")

    def others_land(self, name):
        commit = self.commit(name, {f"{name}.py": 1}, folder=self.server, author="ben")
        self.git("fetch", "-q", "origin")
        return commit

    def test_a_branch_that_took_in_the_main_one_twice(self):
        base = self.cut()
        mine = [self.commit("one", {"a.py": 1})]
        theirs = []
        for n in range(2):
            theirs.append(self.others_land(f"other{n}"))
            self.git("merge", "-q", "--no-ff", "-m", "main into the work", "origin/main")
            mine.append(self.commit(f"after {n}", {"a.py": 1}))
        self.assertEqual({*sources.own_commits(self.ask, "HEAD", base)}, {*mine})
        self.assertTrue({*theirs} <= {*self.git("rev-list", "--no-merges", "HEAD", f"^{base}").split()}, "without its own line the work of others would be in it")

    def test_a_branch_that_was_moved_forward_runs_through_what_others_landed(self):
        base = self.cut()
        self.commit("one", {"a.py": 1})
        self.git("push", "-q", "origin", "HEAD:refs/heads/landing")
        self.git("merge", "-q", "--ff-only", "landing", folder=self.server)
        theirs = self.others_land("other")
        self.git("merge", "-q", "--ff-only", "origin/main")
        mine = self.commit("two", {"a.py": 1})
        found = sources.own_commits(self.ask, "HEAD", base)
        self.assertIn(theirs, found, "so the caller has to keep what the work's own agent made")
        self.assertIn(mine, found)

    def test_nothing_was_made_in_a_folder_that_is_where_it_began(self):
        base = self.cut()
        self.assertEqual(sources.own_commits(self.ask, base, base), [])


class Deployed(Repository):
    CFG = {"workflow": "ship it.yml", "branch": "origin/live", "job": "Deploy the server", "version_file": "version.json", "version": "{major}.{minor}", "name": "{major}.{minor}.{build}"}

    def setUp(self):
        super().setUp()
        (self.tmp / "bin").mkdir()
        (self.tmp / "bin/gh").write_text(GH % sys.executable)
        (self.tmp / "bin/gh").chmod(0o755)
        os.environ.update(PATH=f"{self.tmp / 'bin'}:{os.environ['PATH']}", GH_ANSWERS=str(self.tmp / "answers.json"), GH_ASKED=str(self.tmp / "asked"))
        self.answers, self.runs = {}, []

    def version(self, text):
        (self.here / "version.json").write_text(text)
        return self.commit("version")

    def run_of(self, commit, *jobs, link=None, **more):
        """A run of the workflow with these (name, conclusion, the minute it ended)."""
        number = 100 + len(self.runs)
        self.runs.append({"id": number, "head_sha": commit, "conclusion": "failure", "html_url": link or f"https://git.example.com/run/{number}", **more})
        self.answers[f"repos/{{owner}}/{{repo}}/actions/runs/{number}/jobs?filter=all&per_page=100&page=1"] = {
            "jobs": [{"name": name, "conclusion": how, "completed_at": end is not None and f"{at(end):%Y-%m-%dT%H:%M:%SZ}" or None} for name, how, end in jobs]}
        return number

    def released(self, *known, since=None):
        begun = f"&created=%3E%3D{since}" if since else ""
        for page in range(0, len(self.runs) + 1, 100):
            self.answers[f"repos/{{owner}}/{{repo}}/actions/workflows/ship%20it.yml/runs?branch=live{begun}&per_page=100&page={page // 100 + 1}"] = {"workflow_runs": self.runs[page:page + 100]}
        (self.tmp / "answers.json").write_text(json.dumps(self.answers))
        return sources.server_releases(self.here, self.ask, self.CFG, {*known}, since)

    def test_a_run_counts_by_the_job_that_deploys_the_server(self):
        one = self.version('{"major": 1, "minor": 7, "build": 12}')
        red, two = self.commit("red"), self.commit("by hand")
        self.run_of(one, ("Something else", "failure", 5), ("Deploy the server", "success", 9))
        self.run_of(red, ("Something else", "success", 5), ("Deploy the server", "failure", 9), ("Deploy the server ", "success", 9))
        self.run_of(two, ("Deploy the server", "success", 20), event="workflow_dispatch")
        self.assertEqual(self.released(), [
            {"git_commit": one, "server_live_at": "2027-01-11 09:09:00", "link": "https://git.example.com/run/100", "version": "1.7", "name": "1.7.12"},
            {"git_commit": two, "server_live_at": "2027-01-11 09:20:00", "link": "https://git.example.com/run/102", "version": "1.7", "name": "1.7.12"}])

    def test_of_several_deploys_of_one_commit_the_first_green_one_counts(self):
        one = self.commit("a")
        self.run_of(one, ("Deploy the server", "success", 30))
        self.run_of(one, ("Deploy the server", "failure", 4), ("Deploy the server", "success", 11), ("Deploy the server", "success", 14))
        self.assertEqual([(r["server_live_at"], r["link"]) for r in self.released()], [("2027-01-11 09:11:00", "https://git.example.com/run/101")])

    def test_what_is_known_is_not_asked_for_again_and_more_than_a_page_is_read(self):
        one, two = self.commit("a"), self.commit("b")
        for _ in range(100):
            self.run_of(one, ("Deploy the server", "success", 1))
        self.run_of(two, ("Deploy the server", "success", 2))
        self.assertEqual([r["git_commit"] for r in self.released(one)], [two])
        asked = [json.loads(line) for line in (self.tmp / "asked").read_text().splitlines()]
        self.assertEqual(sum("/jobs?" in a[4] for a in asked), 1)
        self.assertEqual({a[0] for a in asked}, {str(self.here)})

    def test_later_copies_ask_for_the_last_days_only(self):
        one = self.commit("a")
        self.run_of(one, ("Deploy the server", "success", 1))
        self.assertEqual(len(self.released(since="2027-01-01")), 1)

    def test_a_version_that_nobody_can_read_leaves_the_commit_as_the_name(self):
        for text in ("{", "[1]", '{"major": 1}', '{"major": "<b>", "minor": 1, "build": 2}', '{"major": {}, "minor": 1, "build": 1}'):
            with self.subTest(text):
                commit = self.version(text)
                self.assertEqual(sources.version_at(self.ask, commit, self.CFG), {"version": None, "name": commit[:9]})
        self.assertEqual(sources.version_at(self.ask, self.first, self.CFG), {"version": None, "name": self.first[:9]}, "a commit without the file")

    def test_a_link_that_is_none_is_left_out_and_so_is_a_commit_that_is_none(self):
        self.run_of(self.commit("a"), ("Deploy the server", "success", 1), link="javascript:alert(1)")
        self.run_of("--output=x", ("Deploy the server", "success", 1))
        self.assertEqual([r["link"] for r in self.released()], [None])

    def test_no_answer_is_an_error_and_never_an_empty_list(self):
        self.run_of(self.commit("a"), ("Deploy the server", "success", 1))
        self.assertEqual(len(self.released()), 1)
        jobs = next(k for k in self.answers if "/jobs?" in k)
        good = self.answers[jobs]
        for answer, words in ((None, "HTTP 404"), ("<html>", "something else than JSON"), ({}, "a form that is not known"), ({"jobs": [{}]}, "a form that is not known"),
                              ({"jobs": [{"name": "Deploy the server", "conclusion": "success", "completed_at": None}]}, "a form that is not known")):
            with self.subTest(words):
                self.answers[jobs] = answer
                with self.assertRaisesRegex(sources.NoAnswer, words):
                    self.released()
        self.answers[jobs] = good
        os.environ["PATH"] = str(self.tmp / "nowhere")
        with self.assertRaisesRegex(sources.NoAnswer, "FileNotFoundError"):
            sources.github(self.here, "x")


class Ledger(_testkit.IsolatedTest):
    def read(self, *rows, since="2027-01-10 00:00:00"):
        file = self.tmp / "ledger.md"
        file.write_text("# Switches\n\n| When | Agent | From | To | Why |\n|---|---|---|---|---|\n" + "".join(f"| {r} |\n" for r in rows) + "\ntext | with | bars | in | it\n")
        return sources.account_switches(file, AGENTS, since)

    def test_a_switch_is_a_row_with_two_accounts_that_differ(self):
        found, unread = self.read("2027-01-11 10:00Z | Ada | one@example.com | two@example.com (free) | used up", "2027-01-11 11:00Z | ada | two@example.com | two@example.com | signed in again",
                                  "2027-01-11 12:00Z | ben | none | one@example.com | first", "2027-01-11 12:30Z | zoe | one@example.com | two@example.com | no agent",
                                  "2027-01-11 13:00Z | ada | two@example.com | nobody free | waits", "2027-01-11 14:00Z | cy | unclear | one@example.com | x")
        self.assertEqual((found, unread), ([{"agent": "ada", "switched_at": "2027-01-11 10:00:00"}, {"agent": "ben", "switched_at": "2027-01-11 12:00:00"}], 0))
        self.assertNotIn("example.com", json.dumps(found))

    def test_a_second_row_for_the_account_it_already_has_is_the_same_switch(self):
        found, _ = self.read("2027-01-11 10:00Z | ada | one@example.com | two@example.com | a", "2027-01-11 10:20Z | ada | one@example.com | two@example.com | written again",
                             "2027-01-11 12:00Z | ada | two@example.com | one@example.com | back")
        self.assertEqual([r["switched_at"] for r in found], ["2027-01-11 10:00:00", "2027-01-11 12:00:00"])

    def test_of_two_times_the_later_one_counts_also_past_midnight(self):
        found, _ = self.read("2027-01-11 10:00-10:07Z | ada | one@example.com | two@example.com | a", "2027-01-11T23:58-00:04Z | ben | one@example.com | two@example.com | a")
        self.assertEqual([r["switched_at"] for r in found], ["2027-01-11 10:07:00", "2027-01-12 00:04:00"])

    def test_a_time_that_cannot_be_read_is_counted_while_it_is_new(self):
        found, unread = self.read("2027-01-11 10:00 ET | ada | one@example.com | two@example.com | a", "2027-01-02 noon | ben | one@example.com | two@example.com | a",
                                  "2027-01-11 11:00Z | cy | one@example.com | two@example.com | a")
        self.assertEqual(([r["agent"] for r in found], unread), (["cy"], 1))

    def test_a_time_that_there_is_none_of_costs_only_its_own_row(self):
        found, unread = self.read("2027-01-11 25:61Z | ada | one@example.com | two@example.com | a", "2027-02-30 10:00Z | ben | one@example.com | two@example.com | a",
                                  "2027-01-11 11:00Z | cy | one@example.com | two@example.com | a")
        self.assertEqual(([r["agent"] for r in found], unread), (["cy"], 2))


class Logs(_testkit.IsolatedTest):
    PATHS = re.compile(r"/invented/([\w-]+)/workspaces/([\w][\w.-]*)", re.A)

    def log(self, *lines, name="agent-a1.jsonl"):
        """Each line is (its time, the rest)."""
        path = self.tmp / name
        with path.open("w") as f:
            for when, rest in lines:
                f.write(json.dumps({"timestamp": f"{when:%Y-%m-%dT%H:%M:%S}.123Z", **rest}) + "\n")
        return path

    def said(self, text="", **more):
        return {"type": "assistant", "message": {"model": "m1", "content": [{"type": "text", "text": text}], **more}}

    def used_up(self, words="You've hit your weekly limit"):
        return {**self.said(words, model="<synthetic>"), "isApiErrorMessage": True, "error": "rate_limit"}

    def broken(self, log, *times):
        """Lines that no reader can take apart, at these times: nested too deep for us, nested too deep for the reader of JSON, and with
        a time that there is none of. Each names another folder before that, and says that the account is used up."""
        with log.open("a") as f:
            for when, more in [*((f"{t:%Y-%m-%dT%H:%M:%S}.000Z", "[" * n + "]" * n) for t, n in zip(times, (3000, 200_000))), ("2027-13-45T25:61:00.000Z", 1), ("0001-01-01T00:00:00+05:00", 1)]:
                f.write('{"type": "assistant", "timestamp": "%s", "isApiErrorMessage": true, "error": "rate_limit", "message": {"content": [{"text": "You\'ve hit your limit in '
                        '/invented/ada/workspaces/other"}, {"input": %s}]}}\n' % (when, more))
        return log

    def in_folder(self, name):
        return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": f"cd /invented/{name.replace('/', '/workspaces/')} && ls"}}]}}


class Places(Logs):
    """The search for the place where the new lines begin."""

    def setUp(self):
        super().setUp()
        for name, value in (("FINE", 2000), ("REPEATED", 6000)):
            patch = mock.patch.object(sources, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def new(self, log, since):
        return sum(t >= since for t in map(sources.written_at, sources.lines_of(log, since)))

    def test_it_finds_every_new_line_and_reads_few_old_ones(self):
        log = self.log(*((at(n), {"n": n, "x": "." * 100}) for n in range(2000)))
        for first in (0, 1, 777, 1999, 2000):
            with self.subTest(first):
                read = list(sources.lines_of(log, at(first)))
                self.assertEqual(self.new(log, at(first)), 2000 - first)
                self.assertLess(len(read) - (2000 - first), 60)
        self.assertEqual(len(list(sources.lines_of(log))), 2000)

    def test_a_piece_of_older_lines_that_stands_there_again_hides_no_new_one(self):
        """After a summary a log holds a piece of older lines once more. Wherever it stands, halving alone could stop behind it."""
        for new_before in range(0, 200, 7):
            with self.subTest(new_before):
                old = [(at(n), {"x": "." * 100}) for n in range(1000)]
                new = [(at(5000 + n), {"x": "." * 100}) for n in range(200)]
                log = self.log(*old, *new[:new_before], *old[500:530], *new[new_before:])
                self.assertEqual(self.new(log, at(5000)), 200)

    def test_without_going_back_such_a_piece_does_hide_some(self):
        """The control of the case above: when this one finds every line too, that one measures nothing."""
        lost = 0
        for new_before in range(0, 200, 7):
            old = [(at(n), {"x": "." * 100}) for n in range(1000)]
            new = [(at(5000 + n), {"x": "." * 100}) for n in range(200)]
            log = self.log(*old, *new[:new_before], *old[500:530], *new[new_before:])
            with mock.patch.object(sources, "REPEATED", 1):     # it goes back one byte, sees no time there and stops
                lost += 200 - self.new(log, at(5000))
        self.assertGreater(lost, 0)

    def test_a_line_that_is_still_being_written_waits_and_a_huge_one_is_passed_over(self):
        log = self.log((at(0), {}), (at(1), {}))
        with log.open("a") as f:
            f.write('{"timestamp": "2027-01-11T09:02:00.0')
        self.assertEqual(len(list(sources.lines_of(log))), 2)
        log = self.log((at(0), {}), (at(1), {"x": "." * 500}), (at(2), {}))
        with mock.patch.object(sources, "LONGEST", 200):
            self.assertEqual([clock(sources.written_at(line)) for line in sources.lines_of(log)], ["09:00", "09:02"])

    def test_since_when_a_log_goes_back(self):
        path = self.tmp / "b.jsonl"
        path.write_text('{"type": "summary"}\n{"timestamp": "2027-01-11T09:05:00.000Z"}\n')
        self.assertEqual(clock(sources.begins_at(path)), "09:05")
        path.write_text('{"type": "summary"}\n')
        self.assertIsNone(sources.begins_at(path))


class Standstills(Logs):
    def stood(self, *lines, since=None):
        found, unknown = sources.standstills([self.log(*lines)], since)
        return [(clock(a), clock(b)) for a, b in found], unknown

    def test_it_lasts_from_the_first_answer_that_says_so_to_the_next_real_one(self):
        self.assertEqual(self.stood((at(0), self.said()), (at(10), self.used_up()), (at(20), self.used_up()), (at(30), {"type": "user"}), (at(40), self.said()), (at(50), self.said()),
                                    (at(60), self.used_up("You\u2019ve reached your limit"))), ([("09:10", "09:40"), ("10:00", None)], 0))

    def test_what_the_harness_writes_itself_ends_none(self):
        self.assertEqual(self.stood((at(10), self.used_up()), (at(15), self.said("No response requested.", model="<synthetic>")), (at(40), self.said())), ([("09:10", "09:40")], 0))

    def test_other_errors_are_none_and_words_that_are_not_known_are_counted(self):
        other = {**self.used_up(), "error": "server_error"}
        self.assertEqual(self.stood((at(10), other), (at(20), self.used_up("Slow down for a moment")), (at(30), self.used_up()), (at(40), self.said())), ([("09:30", "09:40")], 1))

    def test_lines_go_by_their_time_across_logs_and_the_older_ones_are_left_out(self):
        first = self.log((at(40), self.said()), (at(10), self.used_up()), name="one.jsonl")
        second = self.log((at(25), self.said()), (at(60), self.used_up()), name="two.jsonl")
        for since, expected in ((None, [("09:10", "09:25"), ("10:00", None)]), (at(30), [("10:00", None)])):
            with self.subTest(since):
                self.assertEqual([(clock(a), clock(b)) for a, b in sources.standstills([second, first], since)[0]], expected)

    def test_a_person_who_quotes_the_words_is_no_standstill(self):
        quoted = {"type": "user", "isApiErrorMessage": True, "error": "rate_limit", "message": {"content": [{"type": "text", "text": "You've hit your limit"}]}, "said_to": "assistant"}
        self.assertEqual(self.stood((at(10), quoted), (at(20), self.used_up()), (at(30), self.said())), ([("09:20", "09:30")], 0))


    def test_a_line_that_nobody_can_take_apart_costs_only_itself(self):
        log = self.broken(self.log((at(0), self.said())), at(10), at(20))
        self.log((at(30), self.said()), name="two.jsonl")
        self.assertEqual([(clock(a), clock(b)) for a, b in sources.standstills([log, self.tmp / "two.jsonl"])[0]], [("09:10", "09:30")], "the first one is only deep for us")


class Working(Logs):
    HERE = {"ada/dark", "ada/other", "ben/shared"}

    def times(self, *lines, since=START, name="agent-a1.jsonl"):
        return [(folder, clock(a), clock(b)) for folder, a, b in sources.working_times(self.log(*lines, name=name), since, self.PATHS, self.HERE.__contains__)]

    def every(self, begin, end, rest=None):
        return [(at(n), rest or {"type": "user"}) for n in range(begin, end + 1)]

    def test_a_pause_is_no_work_and_five_minutes_are_none(self):
        self.assertEqual(self.times((at(0), self.in_folder("ada/dark")), (at(5), {}), (at(10, 1), {}), (at(12), {})), [("ada/dark", "09:00", "09:05"), ("ada/dark", "09:10:01", "09:12")])

    def test_a_minute_belongs_to_the_folder_that_was_named_last(self):
        self.assertEqual(self.times(*self.every(0, 3), (at(4), self.in_folder("ada/dark")), *self.every(5, 8), (at(9), self.in_folder("ada/other")), *self.every(10, 12)),
                         [("ada/dark", "09:00", "09:09"), ("ada/other", "09:09", "09:12")])

    def test_a_look_into_another_folder_is_no_move(self):
        self.assertEqual(self.times((at(0), self.in_folder("ada/dark")), (at(3), self.in_folder("ben/shared")), (at(3, 59), self.in_folder("ada/dark")), (at(6), {})), [("ada/dark", "09:00", "09:06")])
        self.assertEqual(self.times((at(0), self.in_folder("ada/dark")), (at(3), self.in_folder("ben/shared")), (at(4), self.in_folder("ada/dark")), (at(6), {})),
                         [("ada/dark", "09:00", "09:03"), ("ben/shared", "09:03", "09:04"), ("ada/dark", "09:04", "09:06")])

    def test_a_line_that_names_its_own_folder_among_others_moves_nowhere(self):
        both = self.said("from /invented/ada/workspaces/dark/a.py to /invented/ben/workspaces/shared/a.py")
        self.assertEqual(self.times((at(0), self.in_folder("ada/dark")), (at(2), both), (at(6), {})), [("ada/dark", "09:00", "09:06")])
        self.assertEqual(self.times((at(0), both), (at(2), {})), [("ben/shared", "09:00", "09:02")])

    def test_only_what_the_agent_wrote_itself_moves_it_and_only_to_a_folder_there_is(self):
        told = {"type": "user", "message": {"content": "work in /invented/ada/workspaces/other"}, "said_to": "assistant"}
        self.assertEqual(self.times((at(0), self.in_folder("ada/dark")), (at(1), told), (at(3), self.in_folder("ada/example")), (at(6), {})),
                         [("ada/dark", "09:00", "09:06")])
        self.assertEqual(self.times((at(0), self.in_folder("ada/dark")), (at(3), self.said("It is in /invented/ada/workspaces/other.")), (at(6), {})),
                         [("ada/dark", "09:00", "09:03"), ("ada/other", "09:03", "09:06")], "the full stop is no part of the name")

    def test_a_line_that_nobody_can_take_apart_costs_only_itself(self):
        """Its minute counts, because the agent was at work, and it moves nowhere."""
        log = self.broken(self.log((at(0), self.in_folder("ada/dark")), (at(6), {"type": "user"})), at(2), at(4))
        self.assertEqual([(folder, clock(a), clock(b)) for folder, a, b in sources.working_times(log, START, self.PATHS, self.HERE.__contains__)], [("ada/dark", "09:00", "09:06")])
        self.assertEqual(clock(sources.begins_at(self.broken(self.log(name="new.jsonl"), at(3)))), "09:03")

    def test_a_log_that_names_no_folder_has_hours_all_the_same(self):
        self.assertEqual(self.times(*self.every(0, 3)), [(None, "09:00", "09:03")])
        self.assertEqual((self.times(), self.times((at(0), {}))), ([], []))

    def test_what_was_before_the_first_recorded_step_does_not_count(self):
        self.assertEqual(self.times((at(0), self.in_folder("ada/other")), (at(2), {}), (at(4), self.in_folder("ada/dark")), (at(6), {}), since=at(2)), [("ada/dark", "09:02", "09:06")])

    def test_lines_go_by_their_time_and_not_by_their_place(self):
        """A piece of older lines stands there again, right after a pause that was no work. Read by place it would count hours nobody worked."""
        work = [(at(0), self.in_folder("ada/dark")), *self.every(1, 4)]
        later = self.every(60, 63)
        expected = [("ada/dark", "09:00", "09:04"), ("ada/dark", "10:00", "10:03")]
        self.assertEqual(self.times(*work, *later), expected)
        self.assertEqual(self.times(*work, *later[:1], *work, *later[1:]), expected)

    def test_the_kind_of_an_agent_stands_beside_its_log(self):
        log = self.log((at(0), {}))
        self.assertIsNone(sources.kind_of_agent(log))
        for text, kind in (('{"agentType": "engineer"}', "engineer"), ('{"agentType": "plugin:kind"}', "plugin:kind"), ('{"agentType": "<b>x</b>"}', None), ('{"agentType": 3}', None), ("[]", None), ("{", None), ("[" * 200_000, None)):
            with self.subTest(text[:40]):
                (self.tmp / "agent-a1.meta.json").write_text(text)
                self.assertEqual(sources.kind_of_agent(log), kind)

    def test_which_logs_are_whose(self):
        root = self.tmp / "agents"
        for name in ("ada/.claude/projects/p/one.jsonl", "ada/.claude/projects/p/one/subagents/agent-a7.jsonl", "ben/.claude/projects/q/two/subagents/agent-b1.jsonl", "ben/.claude/projects/q/notes.txt"):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("")
        self.assertEqual([[p.name for p in sources.main_logs(root, a)] for a in ("ada", "ben", "cy")], [["one.jsonl"], [], []])
        self.assertEqual({a: p.name for a, p in sources.subagent_logs(root).items()}, {"a7": "agent-a7.jsonl", "b1": "agent-b1.jsonl"})


if __name__ == "__main__":
    unittest.main()

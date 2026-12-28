#!/usr/bin/env python3
"""Refuse a landing that no technical review covers (SKILL.md, Rule 8).

    check_review.py [--range LANDING..HEAD]

Run it inside the project's checkout: before every push to the landing branch,
and in CI before anything deploys. The default range is
origin/<repo.landing_branch>..HEAD. repo.landing_branch and the `review` block
come from this skill's config.json in the install, the hard rules from
technical-review.template.md beside this script.

EVERY COMMIT OF THE RANGE is one of these, or it is a finding:
    - covered by an accepted review (below);
    - text only: every file it changes matches review.text_paths or is under
      review.dir;
    - authored by one of review.ci_authors;
    - a merge that changes nothing against git's own merge of its two parents
      (git merge-tree). In a merge resolved by hand, only the files that differ
      from that merge or were in conflict count as changed.
A branch that joins several tasks needs no rule of its own: each task's record
covers that task's commits, and the merges are the last kind.

WHAT A REVIEW COVERS: its own task's commits, never another's.
    - Every commit a row of its section 2 names, up to the accepted one.
    - Of the range, what the task's own branch gained after the `Read at commit`
      of the architecture's round 1 (no code of the task is older) up to the
      accepted commit. It follows first parents: a commit that a merge brought
      in belongs to the branch it came from, and needs that task's review.
A commit already on the landing branch is therefore covered only by a record
that names it.

A RECORD is a .md file under review.dir at HEAD. One the range adds or changes
is refused unless both its last architecture round and its last code round are
ACCEPTED, the commits it relies on resolve, nothing is open, every box is ticked
with evidence, every hard rule of the template is there word for word, and the
expert is not the implementer. A refused record covers nothing. One that landed
earlier is read the same way, except that it is not held to the wording of a
template that may have changed since.

`Review: owed`, on a line of its own in a commit message, marks a commit of an
urgent fix that lands before its review. It is listed on every run, and is a
finding once 24 hours have passed since its commit date, until a record names it
in section 2. The run looks through HEAD's whole history, landed commits
included, for commits dated in the last 30 days (OWED_DAYS). Nothing lands while
one is overdue, so only a landing branch that went 29 days without this check
can lose sight of one.

EXIT CODES, as check_checklist.py's: 0 PASS; 1 FINDINGS, each naming a file and
line or a commit, then a FINDINGS line; 2 NO VERDICT, never a pass: a record it
cannot parse, a range that is empty or does not resolve, a shallow clone, a
config or template it cannot use, or a crash.

WHAT IT CANNOT SEE: whether a review was any good, who really wrote a record or
a commit (an author e-mail and an agent's id are text anyone can type), whether
two reviewed branches that merge cleanly work together, a `Read at commit` older
than the point where the task's branch left another task's, and a change to
config.json itself that widens what needs no review.

Stdlib and fleetlib only. It writes nothing but the objects git merge-tree adds.
"""
import argparse
import datetime
import os
import re
import sys
import time

sys.dont_write_bytecode = True  # a host's fleet checkout is a read-only tree
from check_checklist import (HERE, NoVerdict, commit_sha, default_config, git,  # noqa: E402
                             listed, norm_col, read_config, read_tables, run_checker,
                             split_sections)

TEMPLATE = os.path.join(HERE, "technical-review.template.md")
COLUMNS = {
    "header": [["field", "value"]],
    "1": [["round", "proposal", "read at commit", "verdict",
           "what has to change, or why it is accepted"]],
    "2": [["round", "commit", "verdict", "open findings"]],
}
BOXES = "3"
BOX = re.compile(r"^\s*[-*+]\s+\[(.?)\]\s*(.*)$")
EVIDENCE = re.compile(r"^\s*[-*+]\s+Evidence:(.*)$")
NOTHING_OPEN = ("none", "-", "0")
OWED = r"^Review: owed[[:space:]]*$"
OWED_DAYS = 30
DAY = 24 * 3600


def out(root, *args):
    """git's output; a git command that fails is NO VERDICT."""
    rc, text = git(root, *args)
    if rc != 0:
        raise NoVerdict("git %s failed (exit %d)" % (" ".join(args), rc))
    return text


def load_config():
    """(landing branch, record directory, text pathspecs, CI author e-mails)"""
    path = default_config()
    cfg = read_config(path)

    def value(block, key, usable):
        v = cfg.get(block)
        v = v.get(key) if isinstance(v, dict) else None
        if not usable(v):
            raise NoVerdict("config %s has no usable %s.%s: config.example.json says what it holds"
                            % (path, block, key))
        return v

    def text(v):
        return isinstance(v, str) and bool(v.strip())

    def texts(v):
        return isinstance(v, list) and all(text(i) for i in v)

    def below_root(v):
        return text(v) and not os.path.isabs(v) and os.path.normpath(v).split("/")[0] not in (".", "..")

    return (value("repo", "landing_branch", text),
            os.path.normpath(value("review", "dir", below_root)),
            value("review", "text_paths", texts),
            [e.lower() for e in value("review", "ci_authors", texts)])


def read_boxes(lines):
    """Section 3's boxes: (line, ticked?, the rule's words, the evidence)."""
    boxes = []
    for n, line in lines:
        box, evidence = BOX.match(line), EVIDENCE.match(line)
        if box:
            boxes.append((n, box.group(1).lower() == "x", [box.group(2)], []))
        elif boxes and line[:1].isspace():  # the box's own lines are indented under it
            _, _, rule, proof = boxes[-1]
            if evidence:
                proof.append(evidence.group(1) + " ")
            else:
                (proof or rule).append(line)
    return [(n, ticked, " ".join(" ".join(rule).split()), " ".join(proof).strip())
            for n, ticked, rule, proof in boxes]


def read_record(root, text, rules):
    """(findings, the commit the task starts from, section 2's commits)"""
    sections = split_sections(text, list(COLUMNS) + [BOXES], header="technical review")
    (header,), (plan,), (code,) = (read_tables(k, sections[k], want) for k, want in COLUMNS.items())
    top = {k: lines[0][0] for k, lines in sections.items()}
    found = []

    people = {norm_col(row["field"]): (n, row["value"].replace("`", "").strip()) for n, row in header}
    for field in ("implemented by", "technical expert"):
        n, who = people.setdefault(field, (top["header"], ""))
        if not who or who.startswith("<"):
            found.append((n, "`%s` names nobody: write the agent's id" % field.capitalize()))
    maker = people["implemented by"][1]
    n, experts = people["technical expert"]
    for expert in filter(None, (e.strip() for e in experts.split(","))):
        if re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(expert), maker, re.IGNORECASE):
            found.append((n, "the technical expert (%s) is the implementer (%s): another agent "
                             "reviews the change" % (expert, maker)))

    for key, what, rows in (("1", "architecture", plan), ("2", "code", code)):
        n, verdict = (rows[-1][0], rows[-1][1]["verdict"]) if rows else (top[key], "")
        if verdict != "ACCEPTED":
            found.append((n, "the last %s round reads `%s`, not ACCEPTED: the expert reviews until "
                             "it accepts" % (what, verdict)))
    base = commit_sha(root, plan[0][1]["read at commit"]) if plan else None
    if plan and not base:
        found.append((plan[0][0], "Read at commit `%s` is not a commit of this clone: round 1 names "
                                  "the commit the task starts from" % plan[0][1]["read at commit"]))
    commits = [commit_sha(root, row["commit"]) for _, row in code]
    if code:
        n, last = code[-1]
        if not commits[-1]:
            found.append((n, "Commit `%s` is not a commit of this clone: name the exact commit the "
                             "expert accepted, and push it" % last["commit"]))
        if last["open findings"].lower() not in NOTHING_OPEN:
            found.append((n, "Open findings reads `%s`: close them and review again, or write `none`"
                          % last["open findings"]))

    boxes = read_boxes(sections[BOXES])
    for n, ticked, rule, proof in boxes:
        if not ticked:
            found.append((n, "open box: `%s`: the expert ticks it or declines the change" % rule))
        if not proof:
            found.append((n, "no evidence for `%s`: write a file and line, a test by name, or why "
                             "nothing applies" % rule))
    for rule in rules:
        if rule not in [box[2] for box in boxes]:
            found.append((top[BOXES], "hard rule missing or reworded: copy it from "
                                      "technical-review.template.md: `%s`" % rule))
    return found, base, commits


def covered_by(root, base, commits, landing):
    """The commits a review covers (this file's header)."""
    accepted = commits[-1]
    named = [c for c in commits if c and git(root, "merge-base", "--is-ancestor", c, accepted)[0] == 0]
    return named + out(root, "rev-list", "--first-parent", accepted, "^" + base, "^" + landing).split()


def paths(root, *args):
    return set(out(root, "diff-tree", "-r", "-z", "--name-only", "--no-commit-id", *args).split("\0")) - {""}


def files_to_review(root, commit, parents, text):
    """The files a commit changes that are not text, against what git makes of
    its parents by itself: its one parent, or git's own merge of two."""
    against, conflicts = ["--root"], set()
    if len(parents) == 2:
        rc, merged = git(root, "merge-tree", "--write-tree", "-z", "--name-only", "--no-messages", *parents)
        if rc not in (0, 1):
            raise NoVerdict("git merge-tree cannot repeat the merge %s (exit %d): it needs git 2.38 "
                            "or newer" % (commit[:12], rc))
        tree, *names = merged.strip("\0").split("\0")
        against = [tree]
        # Some directory conflicts name no file, and are conflicts all the same.
        conflicts = set(names or ["(a renamed directory)"]) if rc else set()
    elif len(parents) > 2:
        against = parents[:1]  # git repeats no merge of three: all it brought in counts
    changed = paths(root, *against, commit) | conflicts
    return sorted(changed - paths(root, *against, commit, "--", *text))


def main(argv):
    ap = argparse.ArgumentParser(description="Refuse a landing that no technical review covers "
                                             "(see this file's header).")
    ap.add_argument("--range", metavar="LANDING..HEAD",
                    help="the commits to check (default: origin/<repo.landing_branch>..HEAD)")
    spec = ap.parse_args(argv).range
    branch, directory, text, ci_authors = load_config()
    text = text + [":(literal)" + directory]
    with open(TEMPLATE, encoding="utf-8") as f:
        rules = [box[2] for box in read_boxes(split_sections(f.read(), [BOXES])[BOXES])]
    if not rules:
        raise NoVerdict("no hard rule found in section %s of %s" % (BOXES, TEMPLATE))

    rc, root = git(os.getcwd(), "rev-parse", "--show-toplevel")
    if rc != 0:
        raise NoVerdict("%s is not inside a git checkout" % os.getcwd())
    if out(root, "rev-parse", "--is-shallow-repository") == "true":
        raise NoVerdict("this clone is shallow, so what a review covers cannot be read: fetch the "
                        "whole history (`git fetch --unshallow`; in CI, `fetch-depth: 0`)")
    spec = spec or "origin/%s..HEAD" % branch
    ends = [git(root, "rev-parse", "--verify", "-q", end + "^{commit}") for end in spec.split("..")]
    if len(ends) != 2 or any(rc for rc, _ in ends):
        raise NoVerdict("the range %s does not name two commits of this clone: give "
                        "<landing>..<head>, and fetch first" % spec)
    landing, head = (sha for _, sha in ends)
    commits = out(root, "rev-list", head, "^" + landing).split()
    if not commits:
        raise NoVerdict("the range %s holds no commit, so nothing was checked" % spec)

    owed = out(root, "rev-list", "--since-as-filter=%d days ago" % OWED_DAYS, "-i", "-E",
               "--grep=" + OWED, head).split()
    to_check = dict.fromkeys(commits + owed)

    findings, covered, malformed = [], set(), False
    changed = paths(root, landing, head)
    # Of the records that landed earlier, only one that names a commit in question
    # can cover it. Without this every run reads every record there ever was.
    naming = git(root, "grep", "--no-color", "-l", "-z", "-F", *("-e" + sha[:7] for sha in to_check),
                 head, "--", ":(literal)" + directory)[1].split("\0")
    for path in out(root, "ls-tree", "-r", "-z", "--name-only", head, directory + "/").split("\0"):
        if not path.endswith(".md") or not (path in changed or "%s:%s" % (head, path) in naming):
            continue
        try:
            found, base, reviewed = read_record(root, out(root, "cat-file", "blob", head + ":" + path),
                                                rules if path in changed else [])
        except NoVerdict as e:
            if path in changed:
                print("NO VERDICT %s: %s; make it from technical-review.template.md" % (path, e))
                malformed = True
            continue
        if not found:
            covered.update(covered_by(root, base, reviewed, landing))
        elif path in changed:
            findings += ["%s:%d: %s" % (path, n, what) for n, what in sorted(found)]

    waiting = 0
    for sha in to_check:
        if sha in covered:
            continue
        parents, author, at, subject = out(root, "rev-list", "--no-walk", "--no-commit-header",
                                           "--format=%P%x00%ae%x00%ct%x00%s", sha).split("\0")
        files = [] if author.lower() in ci_authors else files_to_review(root, sha, parents.split(), text)
        if not files:
            continue
        name = '%s "%s"' % (sha[:12], subject)
        if sha not in owed:
            findings.append("%s: no accepted review covers it (this script's header says what a review "
                            "covers), and it changes %s: have its task's technical expert review it "
                            "(Rule 8)" % (name, listed(files)))
            continue
        due = datetime.datetime.fromtimestamp(int(at) + DAY, datetime.timezone.utc)
        owing = ("%s: its review is owed by %s, and it changes %s: land an accepted record that "
                 "names this commit in section 2" % (name, due.strftime("%Y-%m-%dT%H:%MZ"), listed(files)))
        if abs(time.time() - int(at)) < DAY:  # a date in the future buys no more time
            waiting += 1
            print("OWED %s" % owing)
        else:
            findings.append("%s; it is overdue, and nothing else lands before that" % owing)

    for finding in findings:
        print(finding)
    where = "%s..%s" % (landing[:12], head[:12])
    if findings:
        print("FINDINGS %s: %d - not passed" % (where, len(findings)))
    elif not malformed:
        print("PASS %s: %d commit(s) checked; %d review(s) owed, looking back %d days"
              % (where, len(commits), waiting, OWED_DAYS))
    return 2 if malformed else 1 if findings else 0


if __name__ == "__main__":
    run_checker(main)

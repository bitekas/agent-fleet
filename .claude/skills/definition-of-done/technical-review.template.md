# Technical review: <task>

<!--
One file per task, at `review.dir/<task-slug>.md`, committed on the task's
branch and landing with it (Rule 8). The technical expert writes it; the agent
that implements the task commits it as it stands and edits nothing in it.
`check_review.py` reads it. Where a second expert took over, the Technical
expert row names both ids, separated by a comma.
-->

| Field | Value |
|---|---|
| Task | <the request, linked> |
| Implemented by | <agent and subagent id> |
| Technical expert | <subagent id: the same one for both parts> |

## 1. Architecture

<!--
One row per round. No code before an ACCEPTED row. Read at commit: round 1 names
the commit the task starts from.
-->

| Round | Proposal | Read at commit | Verdict | What has to change, or why it is accepted |
|---|---|---|---|---|
| 1 | | | DECLINED or ACCEPTED | |

**Root cause** (a bug fix only): `error in implementation` or
`error in architecture`, and the place, as file and line.

## 2. Code

<!--
One row per round. The last row names the accepted commit. Open findings: write
`none` when nothing is open.
-->

| Round | Commit | Verdict | Open findings |
|---|---|---|---|
| 1 | | DECLINED or ACCEPTED | |

## 3. Hard rules

<!--
Every box is ticked, or the change is declined. The rules stay word for word as
they stand here. Behind each: the evidence, a file and line or a test by name. A
rule with nothing to apply to in this change is ticked with the reason ("no
client calls this"); the reason is the expert's, never the implementer's.
-->

- [ ] **The root cause is fixed, never a symptom.** The issue is traced to its
      root, and the root is one of two. An error in the implementation: that
      part of the code is reimplemented. An error in the architecture: the
      codebase is refactored.
  - Evidence:
- [ ] **Backward compatible** with at least the two client versions before this
      one.
  - Evidence:
- [ ] **The number of code paths stays low.** The code is generic and takes all
      possible input. No branch exists for an edge case or a special case.
  - Evidence:
- [ ] **No duplicates.** The change adds no copy of code, and no second way to
      do what the codebase already does.
  - Evidence:
- [ ] **Generic, and adjustable by parameters.**
  - Evidence:
- [ ] **Covered by unit tests.**
  - Evidence:
- [ ] **Covered by end-to-end tests.** A small fix that touches only the server
      needs none: its unit tests cover it, and the evidence says so.
  - Evidence:
- [ ] **Descriptive names** for parameters, variables, functions and classes.
  - Evidence:
- [ ] **No name or structure was kept only to avoid touching it.** Renaming a
      class, a variable or a function, and refactoring for it, is fine at any
      time. A stored field or a public interface follows the second rule.
  - Evidence:

## 4. Considered for every change

<!-- Optional: an open answer here does not decline the change. Both get one. -->

- **Can this change make the codebase shorter?** Counted in operators, not in
  lines: removing comments, formatting or syntax does not count.
  - Answer:
- **Does it leave the code better than it was?** An old bug fixed, a weak design
  improved, a missing test added.
  - Answer:

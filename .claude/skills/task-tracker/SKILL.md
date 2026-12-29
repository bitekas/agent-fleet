---
name: task-tracker
version: 1
description: >
  The install's task tracker: every request that becomes work has one task there,
  and the agent's reply gives that task's code, linked. What is a task and what is
  not, how a code is built and numbered, what each field holds and who fills it,
  what the overview shows, and what to say when the tracker cannot be written. The
  tracker is the install's choice, Notion proposed: config.json maps these field
  names to the tracker's own. task_tracker.py creates or completes a Notion
  tracker, prints the next free code and files a task under it. Load when a person
  asks for work, before filing, moving, dropping or closing a task, and when
  setting a tracker up.
requires_install: true
---

# Task tracker

One list of the work people asked for, which a person can open at any time. The
field names below are this skill's own; `fields` in `config.json` (`fleet where
task-tracker config.json`) says what the install's tracker calls each one, so no
rule here depends on which tracker it is.

## 1. The rule

**An agent that answers a request gives the code of its task, as a link to the
task**: `[7F3](<the task's address>): I start on it now.` It applies when the
install has this tracker (`fleet settings skills` lists `task-tracker`). Without
one it does not apply, and the agent says nothing about a tracker.

- **A request is a task when somebody will change something for it**: code, a
  design, a document, a setting, data. It is one from the moment it is asked,
  also while an approval is pending. A question answered in the reply, a status
  ask or a thank-you is not a task, and its reply carries no code.
- **Search before you file.** When a task already covers the request, the reply
  links that one. Otherwise file a new one (section 5), in the same turn.
- **The code comes from the tracker, never ahead of it.** An acknowledgement
  sent before the task is written carries no code; the next message does.
- **One request, several tasks**: one task per piece that can be merged by
  itself. The reply lists each code, linked.
- **Several requests, one task**: `requested_by` gains each person. The request's
  link and wording stay the first request's, and each later one is a line in the
  body, with its own.
- **Filing grants nothing.** Who may ask for what, and whose approval a request
  needs, is the agent's charter's. A request the charter declines gets no task.
- **When the tracker cannot be written, say so.** The reply says that the task is
  not filed yet and gives no code, promises no version, and the agent files it
  once the tracker answers and then sends the code. A write whose outcome is
  unknown is looked up before it is tried again: it may have landed.

## 2. The code

`<release><type><n>`, for example `7F3`:

- **release**: the minor number of the version the task is filed for: `7` for
  2.7. 3.7 has the same one, and its numbers count on from there. Work that
  belongs to no release takes the install's own prefix instead
  (`code.no_release_prefix`, for example `M`: `MB12`).
- **type**: `F` a feature, `B` a bug, `R` a refactor.
- **n**: one more than the highest number any task with the same release and type
  has. It counts every such task, whatever its version field says now, and it is
  read over every page the tracker returns: the first page alone gives a number
  that is taken.

**A code never changes and is never used again.** A task moved from 2.7 to 2.8
keeps `7F3` and its version field says 2.8. So the code says where a task
started; only the version field says where it lands. For the same reason a task is
never deleted: the tracker no longer shows a deleted one, and its number would be
given out again.

**Two agents filing at once can read the same next number.** `task_tracker.py
new` settles it: it writes the task, reads the code back, and moves its own task
to the next free number when another task holds the same one, before it prints
the code. By hand do the same: give nobody a code that you have not read back as
the only one.

## 3. The fields

**A value nobody knows yet is left empty, never guessed.**

| Field | What it holds | Who fills it, and when |
|---|---|---|
| `code` | section 2 | the agent that files the task |
| `short_description` | the work in one line, in words the requester would use | the agent that files it |
| `description` | the whole of it: what is wrong or wanted, what it should be, and the images | the agent that files it; whoever learns more adds it |
| `requested_by` | the person who asked | the agent that files it |
| `approved_by` | the person who really approved it; in the body, their words and a link to them | the agent that got the approval, when it comes; never before, and never for somebody else |
| `owner` | who does the work, an agent or a person | whoever takes it, when they take it |
| `acceptance_tester` | the person who will try the finished work and accept it | the owner, once that person agreed |
| `status` | `to do`, `merged` or `released`, and nothing else | `to do`: the agent that files it. `merged`: the owner, together with `merged_at` and `merged_to`. `released`: whoever releases the target version, once its users have it |
| `merged_at` | the day it was first merged into the branch its version ships from | the owner, on that day |
| `merged_to` | that branch | the owner, with it |
| `target_version` | the version it is planned for now; empty when it belongs to no release | the agent that files it; whoever moves it |
| `complexity` | low, medium or high: how hard it is to get right | the owner |
| `effort` | low, medium or high: how much work it is | the owner |
| `impact` | low, medium or high: how much changes for the people who use the result | the agent that files it, from the requester's words |
| `request_link` (optional) | a link to the request: the chat message, the email, the ticket | the agent that files it |
| `request_wording` (optional) | the request in the requester's own words | the agent that files it |

- **The three levels are separate questions.** A one-line change to a payment rule
  is high complexity and low effort; renaming a word on eighty screens is low
  complexity and high effort; impact is judged without either. Choose the level
  the owner could defend in one sentence, and leave it empty until there is one.
- **People are plain names**, never the tracker's accounts: a requester or a
  tester may have none.
- **Merged somewhere else as well** (to a release branch first and later to the
  main one, or the other way round): the two fields keep the first merge into the
  branch the version ships from, and every other merge is a line in the body.
- **Merged work taken back out** (a revert): the status returns to `to do`,
  `merged_at` and `merged_to` are emptied, and the body says what was taken out and
  why.
- **The status of work that ships with no release** (a document, say) stays
  `merged`.
- **A tracker may have finer steps of its own.** `status_options` in `config.json`
  says which of them stand for each of the three. Every one of them is read as that
  value, and the first is the one to write when nothing finer is known.
- **Moved to another version**: `target_version` changes, with a line in the body
  saying who asked. The code stays.
- **Dropped**: the task stays. Its `short_description` begins with `Dropped: `,
  `target_version` is emptied, and the body says who dropped it and why. Its status
  stays what it was.
- **Images are in the task itself.** An image that exists only in a chat is
  downloaded from there and uploaded into the body (the transport's and the
  tracker's own skills); a path or a link to it is not an image. When it cannot be
  fetched, the body says so and links the message.
- **The optional two may be missing from an install's tracker, and empty in any
  task.** A request made in a call has a wording and no link. The wording is copied
  as it was written. A secret or somebody's private details in it are left out,
  with `[left out]` in their place.

A field that `config.json` maps to `@body` is kept in the task's body, under a
heading with the field's name.

**An install that measures how long each step takes** (its `skills` lists
`process-statistics`) has seventeen more, named in the block `statistics_fields` of
`config.json`: hours, rounds, lines of code, tokens, models and notes. That skill says what each one means and
fills them every night. **No person and no agent types them**, `new` refuses them, and
the overview does not show them.

## 4. The overview

The list of tasks shows exactly four columns, in this order: the code, the short
description, the target version, the owner. Everything else shows when a task is
opened.

## 5. Writing to it

`task_tracker.py` works on a Notion tracker (`tracker.kind` is `notion`):

```bash
T="${CLAUDE_SKILL_DIR}/task_tracker.py"
python3 "$T" next --version 2.7 --type F      # the next free code; writes nothing
python3 "$T" new --version 2.7 --type F short_description="Dark mode" requested_by="Ada" impact=medium
python3 "$T" new --no-release --type B short_description="The backup job stops"
```

`new` gives the task the status `to do`, and prints the code and the task's link once the code is read back as the only
one, and exits 0 only then. On any other exit the one line it prints says what is
wrong, and whether a task is there already or may be: 1 a finding, 2 refused with
nothing written, 3 no verdict. The body, with its images, and every later change go
through `/notion-workspace`.

**On any other tracker** do the same through that tracker's own skill or tool:
search it, read every page for the highest number, write the task, read the code
back, then reply. `next` and `new` refuse there.

## Install

**Asks for:** which tracker the install uses: propose Notion, and take any other;
for Notion, the page the database goes under, or the existing database to
complete; for any other, its fields' names and, where it can be read by a
command, that command; the prefix for work that belongs to no release; whether
the request's link and wording are kept.

**Writes:** `config.json`, and in the tracker itself the fields and the overview.

**Steps:** `installation/INSTRUCTION.md`, all of it install-wide. For Notion,
`/notion-workspace` is installed first: its token is the one used.
`installation/check` judges `config.json`, and `installation/check --online` reads
the tracker.

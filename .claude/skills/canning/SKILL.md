---
name: canning
version: 1
description: >
  Put a task, or all of an agent's work, away in a can on disk so it can be
  picked up later by this session, a resumed one or a fresh one: where a can
  lives, the can.md manifest and its sections, the recursive stop of a
  subagent tree from an on-disk inventory, what a restore can and cannot get
  back, and can.py, which creates, verifies, lists and closes cans. Load
  before canning a task that waits on an answer, before a handover, a
  soft-restart or a restart saves an agent's work, before restoring from a
  can, and before changing can.py.
requires_install: false
---

# canning

A can is a directory in your own home that holds a written account of a task,
or of your whole work, the state of its code, copies of its temporary files and
a note from every subagent you had started, so the work can be picked up again
quickly by a reader who may have nothing else. This file is the mechanism: the
layout, what each part holds, the order of the stop, the restore and the close.
When to can, and whom to tell, is the rule that sends you here: `/agent`
section 6 for a question nobody answers, and the save step of `/agent-health`,
`/soft-restart`, `/restart` and `/fleet-shutdown` for the agent level.

---

## 1. Where a can lives

`<home>/state/cans/<YYYYMMDDTHHMMZ>-<slug>/`, where `<home>` is your home
directory (`/agent` section 3: the parent of `CLAUDE_CONFIG_DIR`), the stamp is
the UTC minute the can was made, and the slug is lowercase letters, digits and
hyphens. It holds:

- `can.md`, the manifest (section 2);
- `files/`, copies of the task's temporary files;
- `agents/`, one note per subagent, `agents/<subagent id>.md`. A subagent has
  no home of its own: it writes its note into its parent's can, at the path the
  parent names.

`state/cans/closed.log` gets one line per closed can, `<time> <can name>
restored|dropped <note>`.

**Nothing here is configured.** `can.py` derives the place from
`CLAUDE_CONFIG_DIR` and the host settings, the same way every fleet script finds
an agent's home. A can never goes in a working directory, which may be a shared
checkout that another session's bare commit publishes, nor in the session
scratchpad, which a subagent's cleanup can delete whole.

## 2. `can.md`

`can.py new` writes it with every value the machine knows filled in and a
`<fill: what goes here>` placeholder everywhere else; `can.py verify` refuses
the can while one is left. **Every section ends up filled or reading `none`**,
so a reader can tell "nothing" from "never asked".

### The header

`key: value` lines from the top of the file to the first blank line. `can.py`
parses them, so keep the keys as written.

| Key | Holds | Filled by |
|---|---|---|
| `level` | `task` or `agent` | can.py |
| `created` | the UTC minute, `2026-12-18T02:30Z` | can.py |
| `agent` | your home directory's name | can.py |
| `session` | the session id | can.py, or a placeholder when it has no verdict |
| `transcript` | the session transcript's path | can.py, or a placeholder when it has no verdict |
| `requester` | the requester's name and chat id | you |
| `request` | the address of the request (`/chat-transport`, *Address grammar*) | you |
| `waiting on` | one line per person: `<person>; <address of the question>; <verdict at can time>`, or `none` | you |
| `why` | one line | you |

**`waiting on` names the thread the question was asked in**, because that is
what `can.py list --waiting-on` matches when an answer arrives. The verdict is
the line the install's availability check printed for that person, where the
install has that skill, or what you knew at the time.

### Task level

- **Task**: the request verbatim or its address, the definition of done, and
  the paths of the brief and the checklist.
- **Where it stands**: what is done, what remains, and the exact next step - a
  command or an edit, not a direction.
- **Worktrees**: filled by `can.py` for each `--worktree`, in this form; you add
  what the uncommitted work is. A worktree added by hand uses the same form,
  because `verify` reads it:

  ```
  - path: <the worktree's top level>
    branch: <branch, or detached>
    HEAD: <sha, or none on a branch with no commit yet>
    upstream: <upstream name> <sha>, or none
    uncommitted: <n> paths
    what the uncommitted work is: <one line>
  ```

- **Processes**: each process this task started, stopped, with **the exact
  command that started it, byte for byte, the directory it ran in, and the
  address its clients were given**. A process a client has been pointed at
  comes back on the same address: a dev server whose host and port are baked
  into installed builds, relaunched on another port, breaks every client
  holding the old one and nothing reports it. Before a teardown, check whether
  it removes what pins that address (a ports or slot file, a PID or lock file, a
  claim the next start reads) and record what the relaunch needs to take the
  address back. Stop each process with the install's scoped teardown where it
  has one, never a machine-wide kill, which takes down every other session's
  processes for a can that concerns only you.
- **Files**: each temporary file the task holds under the system temp directory
  or the session scratchpad, on its own line in one of three forms: a file
  copied into the can; a file over 100 MB, moved under `state/artifacts/` rather
  than copied; a file already under your home, which is safe where it is and is
  only named. `verify` checks that every bullet is in one of these forms, that
  the path to the right of every `->` exists, and that every referenced path
  exists: a listed file that is gone is one the resume cannot find.

  ```
  - <original path> -> files/<name>
  - <original path> -> <path under state/artifacts/>
  - <path under your home> (referenced)
  ```

- **Subagents**: filled by `can.py` (section 4), then marked by you. Each
  unfinished subagent gets this entry; finished ones are counted, not listed,
  because a long session has hundreds:

  ```
  - id: <subagent id>
    type: <agent type>
    description: <its description>
    parent: <parent id, or root at depth 1>
    depth: <1, 2, ...>
    transcript: <its transcript path>
    status: stale | stopped | drained | stopped without a note | other task
    note: agents/<id>.md, or none - <why>
  ```

  `stale`: not running, it died with an earlier process. `stopped`: it took the
  canning instruction and wrote its note, which is then the only record of its
  state, so `verify` refuses a `stopped` entry without one. `drained`: it was
  minutes from done and you let it finish; put its result in two lines under the
  entry. `stopped without a note`: section 4's 30-minute rule. `other task`: it
  is running for another task, whose own can lists it.
- **Waits and timers**: the blockers rows this task waits on, the ids of its
  scheduled tasks, and each Monitor you stopped with its exact command.
- **Owed**: what the task owes whom, and where.
- **Restore**: the ordered steps for this task (section 6 lists the usual ones).

### Agent level

- **Why**: handover, soft-restart, reboot or fleet shutdown; who asked, and where.
- **Task cans**: `can.py` lists every open task can as `- <can name>: ...`;
  you say whether it was canned now or earlier while waiting on someone.
  `verify` refuses a line naming a can that does not exist.
- **Followers and monitors**: the exact commands that re-arm them.
- **Scheduled tasks**: their ids and pending runs. They live in the scheduler's
  database, so nothing is copied.
- **Claims**: each claim you hold (`/chat-transport`).
- **Owed**: what you owe whom, and where.
- **Hold intake**: what arrived while intake was held.
- **Restore**: followers first, then each task can whose wait has cleared, in
  order; a can still waiting stays canned.

## 3. Canning, in order

**A task:**

1. Commit what you hold yourself on your own branch, or leave it uncommitted
   on disk: either way, before step 2, so the HEAD it records is the one that
   stays.
2. `can.py new <slug> --level task --worktree <path>...`. It prints `CAN <dir>`
   and writes the skeleton.
3. Mark each listed subagent and stop the ones that are this task's (section 4).
4. Stop the task's processes and record each (section 2, Processes), copy its
   temporary files into `files/`, and record its waits and timers.
5. Replace every placeholder, then `can.py verify <dir>` until it prints
   `VERIFIED <dir>`.

**The agent level** (a handover, a soft-restart, a reboot, a fleet shutdown): can
each task in flight first, as above; a task canned earlier while waiting on
someone stays as it is. Then `can.py new <slug> --level agent`, fill it, and verify it.

## 4. Stopping the subagent tree

**The inventory comes from disk, not from the subagents.** Measured 2026-12-18
on Claude Code 2.1.349: every subagent of a session, at every depth, has
`<config dir>/projects/<cwd slug>/<session id>/subagents/agent-<id>.jsonl` and
`agent-<id>.meta.json` in one flat directory, beside the session's own
transcript `<config dir>/projects/<cwd slug>/<session id>.jsonl`. The meta
carries `agentType`, `description`, `spawnDepth`, `parentAgentId` (depth 2 and
below) and `finished`. `CLAUDE_CODE_SESSION_ID` in a subagent's shell is the
root session's id and names the transcript. The directory also holds an entry
that is not a subagent, `model-calls/`, and nothing else was seen there.

**`finished` cannot tell a live subagent from a dead one.** It is `true` once a
subagent finishes; a running one has no `finished` key, and one that died with
an earlier process never becomes `true` (measured: in one long session, 427
`true` and 10 without the key, the live ones among them; a `false` was not
seen there, and is read the same way). So `can.py` lists every subagent whose
`finished` is not `true` as a candidate, and **you mark each one**: you know
which subagents you are running.

**A missing layout is `NO VERDICT`, never an empty list.** The layout is Claude
Code's own and unpublished. An empty list reads as "nothing to stop", and a live
subagent then dies mid-write at the restart. So `can.py` says `none` only when
the subagents directory is there, can be listed, and every entry in it is one
it knows: `agent-<id>.meta.json`, `agent-<id>.jsonl` or `model-calls/`. An
unset `CLAUDE_CODE_SESSION_ID`, a transcript it cannot find, or a session
directory with no `subagents/` is `subagents: NO VERDICT`, and the section
holds a placeholder for the tree you list by hand. A meta that does not parse
or lacks one of the keys above is `NO VERDICT` for that entry, named, and so is
every entry it does not know, whatever its name: a renamed file
(`subagent-<id>.jsonl`, `agent-<id>.info.json`) is the first sign the layout
moved, and skipping it would read as `none`. The other entries are still
listed. A session that never started a subagent has no `subagents/`
directory either, which is why that case reads
`NO VERDICT` too: write `none` by hand. And `none` covers what was on disk at
that moment: a subagent you start after `new`, or one whose files are not
written yet, is yours to add.

**The stop goes by message, recursively.** Send each live subagent of this task
this instruction, with `<can>` replaced by the can's directory:

> Canning: stop at the next safe point. If you have running subagents, send each this same instruction naming its own note path, `<can>/agents/<its id>.md`, and wait for every report. Commit your work in progress on your own branch under the install's commit conventions, and push only if your brief says so. Write your note to `<can>/agents/<your id>.md`: your brief's path or text, what is done, what remains, the exact next step, every file you hold outside your worktree, and every process you started with its exact command and directory. Report the branch, the commit and the note's path, then stop.

- **When you send it, arm a one-shot scheduled task 30 minutes out**
  (`/scheduled-tasks`, `--max-fires 1`). A report not back by then: stop that
  subagent with the harness's task-stop tool and mark it `stopped without a
  note`. Its branch and transcript remain. Never a sleeping wait: it holds the
  turn and dies with the session.
- **A subagent minutes from done may be drained instead**: let it finish, read
  its result, mark it `drained`. Waiting on work that is not minutes from done
  keeps the requester waiting with no deadline: stop that work.
- **Wait for every report before the can is verified.** A subagent still
  running at a restart is killed mid-write, and its next step then exists
  nowhere.

## 5. What "fully save the context" can mean

**Saved:** the written can, which is the only part a restore is guaranteed to
read; the git state (uncommitted work stays on disk in its worktree); the copied
temporary files; each subagent's note and transcript path; the session
transcript's path; every relaunch command.

**Not saved:** the live context window itself. A transcript is the raw record,
searchable but not loadable back into a window (one long session's measured
196 MB on 2026-12-18). Also lost: reasoning nobody wrote down, in-flight tool
calls, process memory, MCP connections. Whatever the next reader needs and
cannot rebuild from the disk goes into `can.md` in words.

## 6. Restoring

What a restore gets depends on what survived:

- **The same session, still running** (an answer arrived while you did other
  work; an account switch inside the session): the window still holds the task
  unless it was compacted, and a stopped subagent is continued with `SendMessage`
  to its id, which the harness documents within a session.
- **The conversation resumed with `--continue`** (a soft-restart, a token
  account switch): the main conversation is back; subagents, Monitors and
  processes are gone. Whether `SendMessage` reaches a subagent id from before
  the restart is UNVERIFIED, so spawn a fresh subagent of the same type whose
  brief is the original brief plus its note, with the old transcript path for
  detail.
- **A new session**: only what is on disk. This is why `verify` refuses an
  unfilled can.

**A task can**, in order:

1. `can.py list`, and read the can's `can.md` whole.
2. Confirm each worktree's branch and HEAD against the can; read the log where
   the HEAD moved.
3. Put each copied file back where the can says, or work from `files/`.
4. Relaunch the processes in order, each on its recorded address.
5. Continue or respawn each subagent from its note.
6. Re-arm the task's Monitors.
7. Post `Resumed <task>` in the request thread.
8. `can.py close <dir> --outcome restored`, last: a can closed before the
   restore is done is a can that no longer exists when the restore fails.

**The agent level**: re-arm the followers first, then restore each task can
whose wait has cleared, in order; a can still waiting stays canned. Close the
agent-level can when its own steps are done.

## 7. `can.py`

```
python3 "${CLAUDE_SKILL_DIR}/can.py" new <slug> --level task|agent [--dir <path>] [--worktree <path>]...
python3 "${CLAUDE_SKILL_DIR}/can.py" verify <dir>
python3 "${CLAUDE_SKILL_DIR}/can.py" list [--waiting-on <address>]
python3 "${CLAUDE_SKILL_DIR}/can.py" close <dir> --outcome restored|dropped [--note <text>]
```

| Mode | Prints, and exits |
|---|---|
| `new` | `CAN <dir>` first, then `session:` and `transcript:` (each a value or `NO VERDICT: <why>`); at the task level `subagents: <n> unfinished, <n> finished`, `subagents: none (<n> finished)` or `subagents: NO VERDICT: <why>`, then `subagent <id>: NO VERDICT: <why>` per unreadable entry and `worktree: <path> <branch> <HEAD> uncommitted <n>` per worktree; at the agent level `task cans: <n> open` or `task cans: none`; last `fill: <n> placeholders ...`. Exit 0. A `NO VERDICT` line here is not a failure of `new`: the can exists, and its section holds a placeholder for what you list by hand. |
| `verify` | `VERIFIED <dir>`, exit 0; or `INCOMPLETE <dir>` and one `- <finding>` line per finding, exit 1: a placeholder left, a header key or section missing or empty, a listed worktree missing or its HEAD not the recorded one, a subagent status outside the list, a note, copied file or referenced file that is not there, a `stopped` subagent with no note, a task can that does not exist, and a bullet in Worktrees, Subagents or Files that is not in its entry form (it would otherwise go unchecked). |
| `list` | one line per open can, oldest first: `CAN <dir> \| <level> \| <created> \| waiting on: <...> \| why: <...>`; `CAN <dir> \| NO VERDICT: <why>` for a can it cannot read, which a filter cannot exclude either; `NONE` when there is none. Exit 0. |
| `close` | `CLOSED <name> <outcome>`, exit 0, after appending one `closed.log` line and removing the directory. |

- **Exit 2 is `refusing: <why>` on stderr, and nothing was created, changed or
  removed**: a bad slug, a `--worktree` that is not a git work tree, `--dir` or
  a can path that is not directly inside `state/cans/` after realpath (a `..`, a
  symlink, `state/cans/` itself), a can name `new` would write over, a second
  `close` of the same can.
- **Exit 3 is `NO VERDICT: <why>` on stderr**: no agent home (`CLAUDE_CONFIG_DIR`
  unset, no host settings), git cannot run, a write failed, or the script
  crashed. **Exit 1 with no `INCOMPLETE` line is a crash, not a finding**:
  handle it as 3.
- **`--dir`** names the can's directory in advance, for a caller that must tell
  you where to can (a handover). It takes the same `<YYYYMMDDTHHMMZ>-<slug>`
  name with the slug you pass, directly inside `state/cans/`, and must not
  exist yet.
- **`--waiting-on <address>`** keeps the cans with a `waiting on` line naming
  that conversation: the same address, or the same conversation with or without
  a thread, so an answer posted outside the question's thread still finds its
  can. The legacy one-colon forms read as the address grammar says.
- **`--note`** is optional; without it the log line ends `-`.

## 8. Traps

- **The written can is the source, never the transcript.** Claude Code deletes
  transcripts after `cleanupPeriodDays`, 30 days by default (text in the 2.1.349
  binary), and a transcript cannot be loaded back into a window anyway. A can
  that points at a transcript for its substance is empty a month later.
- **`finished` lies for a subagent that died with its process**: it never
  becomes `true`, so it reads exactly like a live one. Marking a dead one live
  costs a message nobody answers and a 30-minute wait; marking a live one stale
  lets it die mid-write. Mark from what you know you are running.
- **Delete a can only with `can.py close`, never a shell `rm`.** A variable
  path in an `rm` stops an unattended session at a confirmation prompt nobody
  answers. `close` removes the tree in Python and does not follow a symlink
  inside it, so a link to a file outside the can removes the link and nothing
  else.
- **A HEAD that moves after `new` makes `verify` refuse.** Commit before `new`
  (section 3); when a HEAD moves anyway, record the new one by hand after
  reading what moved it.
- **Every `<fill` in `can.md` is refused, in pasted text too.** A can whose
  task is about this skill can quote the marker; reword the quotation.
- **The header is parsed.** A blank line ends it, so a blank line inside it
  hides every key below it, and `verify` reports each as missing.

## 9. Its test

```bash
python3 "${CLAUDE_SKILL_DIR}/can.test.py"
```

Offline, in a temporary directory it removes: the four modes through the real
command line against an invented agent home whose config directory is a copy of
`fixtures/config`, which pins the subagent layout of section 4. Its header names
the three controls that hold it up; read that before editing it.

## Install

Nothing to install. `can.py` finds the agent's home from `CLAUDE_CONFIG_DIR`
and the host settings every fleet script reads, so it needs no config.

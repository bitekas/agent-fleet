---
name: update-stack
version: 1
description: >
  Update every machine the fleet runs on in one go, and restart it or power it off:
  the CI workers finish their jobs and take no more, every agent saves its work and
  stops, packages, the kernel, Homebrew and, where the install says so, macOS are
  updated, each machine restarts and is proven, and only then do its CI workers get
  jobs again. update.py keeps the one shared record and does the work in a job that
  outlives the session that started it. Load when a person asks to update the
  machines, the host, the CI machines or the kernel, when a fleet shutdown's `next:`
  line names this skill, and when update.py `verify` reports an open update at
  session start.
requires_install: false
---

# update-stack

A fleet admin asks once. The rest is `update.py`: it keeps one record per host
(section 8), and prints in its `next:` line what the caller does now. **The record is
the authority, never a chat message.**

The machines, the CI runners on them and how each is reached, updated and proven are
the install's `config.json` (`fleet where update-stack config.json`). A machine that
should not take part is taken out of it before the start.

## 1. Who may ask

**Only a fleet admin may ask for an update, answer its question, or cancel it.**
The rule and its limits are `/fleet-shutdown` section 1's: take the chat id from the
message itself, never from a display name or from somebody who says that X said so.

## 2. What happens, and who does it

| | Step | Who |
|---|---|---|
| 1 | The CI workers take no more jobs and finish the ones they have. **The agents go on working meanwhile** | `update.py start`, `status` |
| 2 | Every agent cans its work and stops, except the last one | `/fleet-shutdown`, opened with `--first update-stack` |
| 3 | The machines, in this order: guests of the agent host are updated; each remote machine is updated, restarted, proven, and gets its CI work back; the agent host is updated | a detached job, started by the last agent |
| 4 | The agent host restarts, and its guests with it | the last agent, `update.py finish` |
| 5 | The agent host, its guests and whatever was not proven yet are proven, and get their CI work back | the first agent back, `update.py verify` |

The agent host goes last because it carries the agent that would notice another
machine not coming back. With `--end off` every machine is powered off instead, and
step 5 waits until people have switched them on again.

## 3. From the ask to the last message

1. `update.py check` changes nothing. Send its lines to the person: what would be
   updated, what runs now, and what only a person can do. `NOT-READY` names what is in
   the way.
2. ```bash
   python3 "${CLAUDE_SKILL_DIR}/update.py" start --requester <chat id> --post-to <address> --end <restart or off>
   ```
   `--end` is what the person said; ask when the message does not say it.
   `--post-to` is a channel or thread every agent's bot is in, as in `/fleet-shutdown`
   section 2. `--drain-minutes` changes how long CI jobs may take.
3. Go on with your work, and run `update.py status --wait 540` again until it says
   `DRAINED`, in the background where your harness wakes you when a command ends. Each
   look also moves the draining on, so somebody has to look. `ASK` is section 4.
4. Do what its `next:` line says: open the fleet shutdown with the command it prints,
   and follow `/fleet-shutdown` section 3 like every other agent.
5. **The last agent** is sent here by the shutdown's `next:` line. It runs
   `update.py run`, which starts the job only when everyone is saved and every other
   session is down, and then `update.py status --wait 540` until it says something
   other than `UPDATING`. Section 5 is what can go wrong.
6. `UPDATED`: run `update.py finish --dry-run` and post its `message:` line, word for
   word. It says what was updated, when to expect the fleet back, and what to do when
   nobody posts by then: once the machine is down, no agent can say so. Then run
   `update.py finish`. It ends the fleet shutdown and with it the machine: end the turn,
   and do not stop your session.
7. After the boot, section 7.

When an agent was given up (**restart anyway**, `/fleet-shutdown` section 5), pass
`--anyway-by <chat id>` to `run` **and** to both `finish` commands: a check does not
remember the answer.

**The last agent can change while the job runs**, when an agent that was given up saves
after all. The job goes on; the new last agent reads `update.py status` and does what
it says, and `run` answers `RUNNING` instead of starting a second job. When
`shutdown.py status` no longer calls you last, stop as its `next:` says.

## 4. A CI job outlasts the limit

`status` exits 4 with `ASK` once the limit (`drain_minutes`) has passed with a job
still running. **Nothing is stopped until a fleet admin answers**, and silence means
keep waiting. Post the `message:` line once, addressed to the requester, and pass the
answer on. Where `status` prints a `note:` for that machine, its runner could not be
reached, and no job may be running there at all: post the note with the message.

| They say | `update.py answer --by <their chat id> --machine <name> --say` | It does |
|---|---|---|
| wait | `wait` | the same time again |
| cancel the job | `cancel-job` | cancels the job's **whole workflow run** on GitHub, every other job in it too; the run can be started again there |
| leave it out | `leave-out` | gives that machine's workers their work back; it is not updated this time |

**A guest and the agent host are left out together**, because the guest restarts with
its host. No agent has to stop then: the rest is updated while the fleet works, and
`verify` closes the update. A `note:` in the answer names a machine whose workers could
not be given their work back; `verify` tries again, and closes nothing before that.

## 5. When something fails

A failure on one machine never stops the others, and a machine that failed keeps its
CI workers drained. `run` again goes on at the step that failed; a step that is done
is not repeated.

| `status` says | Do |
|---|---|
| `DIED <machine> <step>` | the job is gone. Read its log, then `run` |
| `FAILED <agent host>` | it is not restarted: half-installed packages may not boot. Repair, then `run`; or a fleet admin cancels |
| `FAILED <another machine>` | post the message. Repair, then `run`; or go on without it, `finish`: it stays drained until `verify` proves it |
| `PERSON <machine>` | only a person may do this there. Post the message, which holds the command; when it was run, `run` checks the result |

- What Homebrew or a macOS update could not do is told and does not fail the machine:
  its proof decides.
- The snapshot a guest got before its update is never restored by the script. Where a
  guest is broken, you may.
- A machine that does not come back is told with where its console is. One that will
  never come back is taken out of `config.json`; the next `verify` closes the update
  without it, and prints the labels its runners had.
- The logs are in the directory the `next:` line names, one per machine.

## 6. Cancelling

`update.py cancel --by <chat id>`, and then, when it prints it, the `shutdown.py
cancel` line that brings the agents back. In that order: the fleet shutdown knows
nothing about a machine that is half-way. Where only the shutdown was cancelled, the
update stays open, and `status` names the command that opens a shutdown again.

It is refused while a step is at work. Machines nothing touched get their workers back
at once; every other one is proven first, without a restart. One that is broken stays
drained, and one that cannot be reached holds up no other: `NOT-PROVEN` names both, and
the update stays open until `verify` succeeds.

## 7. Starting again

**At every session start, after `shutdown.py back`, run `update.py verify --wait 540`**,
in the background where your harness allows it.

| It says | Do |
|---|---|
| `NONE` | nothing: an ordinary start |
| `OPEN` | an update is under way and nothing is to be proven yet: go on with your start. **When it says that you opened it**, section 3 step 3 is yours still: the draining moves only while somebody looks |
| `HELD-BY <agent>` | that agent proves the machines: go on with your start |
| `PROVEN` | post its `message:`. Everything is proven, the CI workers take jobs, and the update is closed |
| `NOT-PROVEN <machine>: <why>` | a machine may still be starting, and GitHub shows a runner offline for about two minutes after its machine is back: run it again. Past the machine's `back_minutes`, post the message and repair. While you wait for a person, a scheduled task runs it every ten minutes (`/scheduled-tasks`) |

A machine is proven when it answers with a new boot id, runs its newest kernel with no
package half-installed (Linux), its `proof` commands exit 0 in time, its runners are
online, and, for the agent host, every agent's session is up. **Its workers get jobs
only then.** GitHub can go on showing a runner `online` from before the restart, so for
runners that stay registered one `proof` command counts their processes on the machine
(`config.example.json` has one). A `proof` command that does not answer within two minutes is
`NOT-PROVEN`: on macOS a question on the screen can hold one up for ever.

## 8. `update.py`

| Mode | First line, and exit |
|---|---|
| `check` | `READY`, 0; `NOT-READY`, 1 |
| `start --requester <chat id> --post-to <address> --end restart\|off [--drain-minutes N]` | `OPENED <id>`, 0; `NOT-READY` or `ALREADY-OPEN <id>`, 1 |
| `status [--wait SECS]` | `DRAINING`, `DRAINED`, `UPDATING <machine> <step>`, `UPDATED`, `PROVING`, 0; `ASK <machine>`, 4; `DIED`, `FAILED`, `NONE`, 1; `PERSON`, 5. Then a `note:` per runner that could not be reached, a line per machine and runner, `message:` and `next:` |
| `answer --by <chat id> --machine <name> --say wait\|cancel-job\|leave-out` | `RECORDED`, 0; `CLOSED` when nothing is left to update, 0 |
| `run [--wait SECS] [--anyway-by <chat id>]` | `STARTED <id>` or `RUNNING <id>`, 0; `NOT-DRAINED` or `NOT-ALL-OUT`, 4 |
| `finish [--dry-run] [--wait SECS] [--anyway-by <chat id>]` | what `shutdown.py power-off` says; `NOT-READY <machine>`, 1 |
| `verify [--wait SECS]` | `NONE`, `OPEN <id>`, `PROVEN <id>`, 0; `NOT-PROVEN <machine>: <why>` or `HELD-BY <agent>`, 1 |
| `cancel --by <chat id>` | `CANCELLED <id>`, 0; `NOT-PROVEN <machine>: <why>` or `NONE`, 1 |

- Exit 2 is `refusing: <why>`, and nothing was changed. Exit 3 is `NO VERDICT: <why>`.
  **Exit 1 with no result line is a crash**: read it as 3.
- The record is `<claims_dir>/update-stack/open.json`. It stays open across the restart:
  it alone says which runners are drained and what their labels were.
- GitHub is reached with `gh`, whose account needs admin rights on each repository.

What it updates, by the machine's `update` list:

- `apt`: every package upgrade, new kernels included; it removes nothing and names what
  apt kept back. Never the next Ubuntu release.
- `brew`: every outdated formula but those in `hold`, which are pinned. No casks.
- `macos`: the update offered for the installed major version, never the next major.
  With no `owner_password_file` a person installs it. Not possible on the agent host.

Xcode, the Command Line Tools, simulators, CI job images and the computers that
virtual machines run on are not updated.

## 9. What is UNVERIFIED

update.test.py replaces every machine and GitHub, so these hold only once they were
seen on real ones. Until then, watch the first run, with every console within reach:

- That an online runner whose labels were replaced gets no job, and gets jobs again once
  they are back (`Label` in update.py).
- That a frozen slot supervisor registers no new runner while its job goes on, and that
  the slot works again after it (`Slot`).
- That `softwareupdate` accepts the `owner` and the password on its standard input.
- That a Mac restarted over ssh comes back with its runners' login session.
- That the `proof` command which counts the runners' processes fails until every one is
  back, also while GitHub still shows them `online`.

Each way to drain is one class, so a wrong assumption is repaired in one place. Before a
machine is touched, the job looks once more that its drained runners are idle. **A
workflow that asks for `self-hosted` alone still reaches a runner drained by label**,
because GitHub does not let that label be replaced.

## 10. Its test

```bash
python3 "${CLAUDE_SKILL_DIR}/update.test.py"
```

Offline, in temporary directories, with every command that could reach or change a
machine or GitHub replaced by a stub. Its header says why it cannot reach the host; read
it before editing the test.

## Install

**Asks for:** the machines of the stack, how an agent reaches each and with what
rights, what is updated on each and which formulae are held; the commands that prove a
machine can do its CI jobs, run as the user the jobs run as; the CI runners, by
repository and name, and whether each stays registered or is a one-job slot; how long
CI jobs may take; and where a person opens each machine's console.

**Writes:** `config.json`, all of the above; its comments explain each key. A file that
holds a password is written by the person, readable by the agents user alone, and
`config.json` holds its path.

**Steps:** none beyond writing the file. `fleet-shutdown` is listed beside this skill, and
`restart` where the machines are to restart. `update.py check` then says what is missing.

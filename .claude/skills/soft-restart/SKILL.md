---
name: soft-restart
version: 1
description: >
  Restart your OWN Claude Code session, not the machine, so it runs the Claude
  binary that is already installed, then pick up where it stopped. A running
  session keeps executing the binary it started from, and a stale one resolves
  a model alias to an older model than the installed client offers; the fix is
  this restart, never a model override. Confirms the update from the pane's
  banner AND the running binary, stops intake, cans the agent's work at the
  agent level (the canning skill), posts a heads-up and notifies the fleet's
  health agent when there is one, then types `/exit` into its own pane so the
  service unit relaunches the session, which restores from the can. Load when
  you are asked to soft-restart or to take a pending Claude update, and when a
  session that has just come back finds a soft-restart can.
requires_install: false
---

# soft-restart

Restart this agent's session, and only it, so it runs the Claude binary that is
already installed. A running process keeps executing the file it started from:
an update installs the new version beside it and repoints the `claude` on the
PATH, which the running process never reads again. `/restart` ends the process
by rebooting the machine and every other session with it; soft-restart exits
only this session and lets the agent's service unit start it again.

**A stale binary is a model problem, not a cosmetic one.** Model aliases are
resolved by the client, so a session on an old binary resolves an alias to an
older model than the installed client offers. The fix is this restart. **Never
pin a model with an environment variable or a model override to get around a
stale binary**: the override outlives the problem, hides it from every later
check, and is wrong again at the next update.

**You start it when you are asked to**: by your owner, or by your owner passing
on a flag from the fleet's health check. Nothing in this skill starts a restart
on its own or on a schedule. Whether a request is yours to act on is your
charter's call, not this document's.

Every concrete name below is a key in this skill's `config.json` in the install
context (`fleet where soft-restart config.json` prints its path), written as
`` `service.unit` `` and never as the value. The file serves every agent of the
install, so `service.unit` holds the token `<agent>`: put your own agent name in
its place. The install's `CONTEXT.md` for this skill (`fleet where soft-restart
CONTEXT.md`) is the local layer: section *What CONTEXT.md carries* below.

**Your state directory** is the `state` row of `/agent` section 3, which the
install's `agent` CONTEXT.md maps to a path. The can the returning session reads
lives under it (`/canning` section 1, which says why never in your working
directory and never in the session scratchpad).

Work through the steps in order. `/exit` is typed in step 6 and nowhere else.

## 0. Confirm an update is pending

```bash
python3 "${CLAUDE_SKILL_DIR}/pending_update.py"
```

It takes two readings, independently, and needs both:

- **The banner** on your own pane: `Update installed`, U+00B7, `Restart to
  update`, right-aligned on the line directly above the input box's top rule.
  It reads that line only. The same words anywhere else on the screen are
  conversation text - a quoted capture, this skill under discussion - and say
  nothing about the binary.
- **The binary**: the version your session's claude process is executing, read
  from its executable (`/proc/<pid>/exe` on Linux, where a file the updater has
  since removed reads `<path> (deleted)`; lsof's text entry where there is no
  `/proc`), against the version `claude --version` reports for the installed
  client, which is the one the service starts next.

| Exit | Last line | Meaning | Do |
|---|---|---|---|
| `0` | `PENDING: ...` | banner shown, running binary older than the installed one | continue to step 1 |
| `1` | `NONE: ...` | no banner, running binary is the installed one | stop, and tell the requester there is no update to take: a restart now costs the return time and adopts nothing |
| `3` | `NO VERDICT: ...` | the readings disagree, or one could not be taken; the line says which | stop, post the line in the request thread, and go on only on the requester's explicit go-ahead |
| `2` | `refusing: ...` | not inside a tmux pane, so there is no own pane to read | the session contract is broken (`/self-compact` section 1, its precondition); report it |

**Why both, and why a disagreement stops you.** The banner is what the client
says about itself; the executable is what the process actually runs. A restart
is worth its cost only when the two agree that something newer is installed. A
banner over a binary that is already the installed one means the restart adopts
nothing; a stale binary with no banner means the client and the process disagree
about what is installed, which is a question for a person, not a reason for an
exit nobody is watching.

Exit 1 with no `NONE` line is Python failing to run the file, not an answer: read
the line, not the code. The same check run after the return reads `NONE` with
the new version, and that is step 7's proof that the restart took.

## 1. Stop new intake

- **Take no new request** from here until you are back. One that arrives is
  deferred the way your charter defers any request, so it is in your record of
  open requests when you return.
- **Leave the daemons running.** The scheduler and the chat watcher are separate
  always-on units that keep running through the restart, and their lines wait in
  their logs for the returning session. Their followers - the Monitors that
  carry those lines into your turns - are stopped in step 6 and re-armed in step
  7. Stopping a daemon loses that buffering, which is what makes the restart
  lose nothing.
- **A claim you hold survives the restart**: the claim helper answers
  `ALREADY-YOURS` to the returning session (`/chat-transport`, *Claiming a
  request*). Do not release a claim on work you are about to resume.

## 2-4. Can the agent

This one step holds slots 2 to 4, so steps 5 to 7 keep the numbers other skills
cite (`/self-compact` cites step 6).

**Assume everything this session started ends with it.** Subagents run inside
the session, and on systemd the service's stop kills its whole control group:
every subagent, background command, Monitor and server the session launched ends
at the `/exit`. Whatever survives it elsewhere runs unsupervised, against a
session that no longer exists.

**So can your work at the agent level** (`/canning` section 3): each task in
flight first, then

```bash
python3 "${CLAUDE_SKILL_DIR}/../canning/can.py" new soft-restart --level agent
```

with its `why` header reading `soft-restart from Claude <running> to
<installed>` (step 0's line) and every placeholder filled, then `can.py verify
<dir>` until it prints `VERIFIED <dir>`. `/canning` owns what each part holds;
what this restart adds to it:

- **Subagents** stop by the canning instruction, recursively, each writing its
  note into the can, or are drained when minutes from done (`/canning` section
  4). Every report is waited for before the can is verified: a subagent still
  running at the `/exit` is killed mid-write, and its next step then exists
  nowhere.
- **Every process the `/exit` will end** - a dev server, an emulator, a watch
  loop - goes in the Processes section of the task can whose work started it,
  with its exact command, its directory, the address its clients were given and
  what the relaunch needs to take that address back (`/canning` section 2,
  Processes). One that serves no task in flight gets a task can of its own, so
  nothing the `/exit` ends is left unrecorded. The install's `CONTEXT.md` says
  what pins an address in its stack.
- **The scoped teardown is `stack.teardown_command`**, run in each worktree
  whose servers this session started: it stops that worktree's servers by their
  PID files and removes their runtime artifacts. An empty value means the
  install runs no dev stack: skip the teardown, and still record each process.
  Never a machine-wide `pkill`: that is `/restart`'s move, licensed only by an
  imminent reboot, and here it takes down every other session's stack for a
  restart that concerns only you.
- **A background command or a Monitor** whose result is minutes away may be
  waited for and read instead; otherwise its exact command and directory go in
  the can. A Monitor armed on a result that has not arrived dies with the
  context that would have read it.
- **The `request` header** is the address of the thread the soft-restart was
  asked in (`/chat-transport`, *Address grammar*), where step 7 posts "back";
  **Hold intake** names the record of open requests step 1 defers into.

**Point at the can from where a fresh session looks.** The service relaunches
with `--continue`, which restores this conversation, so the normal return reads
step 7 in its own transcript. When the service starts a fresh session instead,
nothing in it knows a restart happened: add an entry to the record of open
requests your charter reads at session start, naming the can's directory. The
install's `CONTEXT.md` names that record.

Then run `sync`.

## 5. Tell the requester, and notify the health agent

**The heads-up**: one message in the request thread, saying you are
soft-restarting to take Claude `<installed>` and will post there when you are
back, by now plus `return.expected_minutes`, in the time format of `/agent`
section 4:

```bash
python3 "${CLAUDE_SKILL_DIR}/../agent/render_time.py" --at "$(( $(date +%s) + <return.expected_minutes> * 60 ))" --estimate
```

**The health agent notice**, when the fleet has one. `health_agent.address` is
where it takes messages, in the address grammar (`/chat-transport`, *Address
grammar*). An absent `health_agent`, or an empty `health_agent.address`, means
the fleet has none: skip the notice, and the heads-up is the whole of this step.
Skip it too when you are the health agent (`health_agent.name` is you). Otherwise
post ONE message there, through your own transport's posting recipe, carrying:

- which agent and which service unit (`service.unit`), and that this is a
  soft-restart: an intentional `/exit`, not a crash;
- why: the version being adopted, from and to;
- the expected return time, the same one the heads-up gave;
- what "came back" looks like: the unit active, the session at its ready
  prompt, its followers re-armed - and that you will answer this message when you
  are back.

**It is a notification: do not wait for an acknowledgement, and do not abort when
none comes.** What the health agent does with it is up to that agent's owner, and
this skill depends on none of it. A post that fails (your bot is not in that
channel, say) goes in the can and in the "back" message; it does not stop
the restart.

Add each posted message's address, with the return time it announced, to the
can's **Owed** section, since step 7 answers each one, and run `can.py verify
<dir>` again.

## 6. The `/exit`

Reuse the detached sender `/self-compact` owns; this skill keeps no copy of it.
First the dry run, which spawns nothing and prints the pane it would type into -
it must be your own session:

```bash
python3 "${CLAUDE_SKILL_DIR}/../self-compact/compact.py" --message /exit --no-wake --dry-run
```

Then stop every Monitor and background command the session still has running,
your followers included, with the harness's task-stop tool (TaskStop), as the
last thing before the real send: a session with background work running can
meet the `/exit` with an exit dialog instead of exiting (*Failure modes*).
Nothing is lost by it: the daemons behind the followers keep running and buffer
their lines, and step 7 re-arms the followers.

Then, as the LAST tool call of the turn, the real one:

```bash
python3 "${CLAUDE_SKILL_DIR}/../self-compact/compact.py" --message /exit --no-wake
```

- The sender outlives the turn and types `/exit` and Enter into your pane a few
  seconds after the turn ends (`/self-compact` section 1 says why a turn cannot
  type into its own prompt). A turn that runs on past the spawn defeats the
  delay, so end it with one line naming the can's directory and this skill's
  step 7: that line is what the resumed transcript shows next.
- `--no-wake`: there is no turn to wake. The session is replaced by the one the
  service starts, and the service's start handshake types the boot message into
  that one.
- **Only the session that owns the pane runs this** (`/self-compact` section 2).
  A subagent resolves its parent's pane, and an `/exit` from there ends a session
  that is waiting on that very subagent.

What follows is the service unit's own contract, which this skill relies on and
does not change. On systemd the clean exit ends the tmux session, the
`tmux kill-server` at the end of the unit's command takes the tmux server - the
unit's main process - with it, `Restart=always` starts the unit again after
`RestartSec`, the pre-sleep runs,
`claude --update` and then `claude ... --continue` start the session on the
installed binary with this conversation restored, and the start handshake types
the boot message. On macOS the session supervisor exits 1 when the session ends,
and launchd relaunches every exit but 0. **Do not restart the unit yourself
instead**: in the system form the agents user cannot, unless the person gave it
sudo on purpose, and wherever it can - that sudo, or the user form - the
restart kills the turn that issued it, mid-command.

The unit's command ends `claude ... --continue || claude ...`. The process the
`/exit` ends returning 0 ends the shell, and the unit restarts; should it return
non-zero, the shell starts the fresh half in the same pane instead, on the
installed binary but with no conversation and no boot message. Step 2-4's
pointer, and `can.py list`, are what that session finds.

## 7. On return

The session reading this after the restart does these in order, each once:

1. **Re-arm your followers**, as the boot message says, before anything else:
   an unarmed follower is silent and reads as a quiet day.
2. **Confirm the restart took**: step 0's check reads `NONE`, and its running
   version is the one the can's `why` was adopting, or newer (`claude --update`
   takes the latest at relaunch). `PENDING` means the old process is still
   running: the `/exit` did not take (*Failure modes*), and nothing is restored
   into a session that is still to be replaced.
3. **Restore from the agent-level can** (`can.py list` names it; `/canning`
   section 6, the agent level): each task can whose wait has cleared, in order,
   its processes relaunched on their recorded addresses before its subagents are
   continued or respawned from their notes. A task can still waiting on a person
   stays canned. This is the work resumed before "back": a requester told "back"
   tries the server next. A process that cannot get its recorded address back is
   named in the "back" message with the address it is on now, never left for a
   client to discover.
4. **Post "back"** in the request thread, with the version now running; and when
   step 5 notified a health agent, answer that notice the same way, so it can
   stand down. The can's Owed section holds both addresses.
5. **Close the agent-level can** (`can.py close <dir> --outcome restored`), and
   take its entry out of the record of open requests: both are one-shot state,
   not documentation. Close it last: a can closed before the restore is done no
   longer exists when the restore fails.

## Failure modes

- **Step 0 reads `NONE` or `NO VERDICT`**: no restart. Report the line.
- **The `/exit` did not take** - the session is still there at its next turn and
  step 0 still reads `PENDING`. The sender types nothing into an input box that
  already holds text, and a dialog on screen takes the keys; either way the last
  line of its log reads `FAILED` and says why (`/self-compact` section 3 names
  the log). Re-arm your followers first, since step 6 stopped them; then read the
  log and the pane, clear the cause, and send again. Do not post "back", and
  leave the can open and unrestored: it is what the session the `/exit` starts
  restores from.
- **The exit dialog takes the `/exit`.** Claude Code asks before it exits a
  session with background work running: the pane reads `Background work is
  running`, lists what will stop (`1 monitor`), and offers `1. Exit and stop
  tasks`, `2. Move to background and exit` and `3. Stay`, with the cursor on the
  first. That is measured on the double-Ctrl-C exit path (Claude Code 2.1.266,
  `/agent-revive` step 3 and its *Traps*); whether a typed `/exit` raises the same
  dialog has not been measured, and step 6 stops every Monitor and background
  command first so that it has nothing to ask about. Nothing answers the dialog on
  its own, and a stall watchdog's automatic "no" can choose Stay: the restart then
  silently does not happen while the requester waits for "back". The remedy is to
  read the pane and choose `1. Exit and stop tasks`, never `2. Move to background
  and exit`, which by its own label keeps the tasks running after the session that
  owned them is gone.
- **The unsent-feedback-drafts dialog takes the `/exit`.** A session holding
  feedback drafts (`<config dir>/feedback/drafts/`) meets the `/exit` with `You
  have N unsent feedback drafts` / `Enter to review & send {U+00B7} Esc to discard and
  exit` (Claude Code 2.1.286, measured 2026-11-13). Nothing answers it, so the
  session sits there until somebody does. The health agent's remedy: copy the
  draft files out, send Escape (never Enter, which sends the agent's reports to
  Anthropic), and forward the drafts' titles to the agent once it is back.
- **The unit's command has no `tmux kill-server`**: an installed unit older than
  the template. The `/exit` ends the session but not the tmux server whenever
  any other session lives in it (a dev server, an emulator), so the unit stays
  active and never relaunches. The agent is simply gone. The fix is the
  template's command in the installed unit, then a daemon-reload and a unit
  restart by its administrator.
- **The unit does not relaunch, or the new session stalls at a first-run or
  sign-in prompt**: the session cannot report this itself. The return time in the
  heads-up is what tells the requester something is wrong, and the health agent
  notice, where there is one, is what lets that agent step in. `/agent-revive` is
  the procedure for a stalled session.
- **A fresh session starts instead of the resumed one**: step 2-4's
  session-start pointer, and `can.py list`, lead it to the can.
- **A newer version lands while you can**: harmless. `claude --update` takes
  the latest at relaunch, and step 7 reports what is running.
- **A subagent cannot commit** (a hook refuses the work-in-progress commit): its
  note says so and names the uncommitted files, which survive on disk in its
  worktree.

## Difference from `/restart`

| | `/restart` | `/soft-restart` |
|---|---|---|
| Scope | the whole machine | this agent's session |
| Other sessions | restarted with it | untouched |
| For | what needs a boot: new MCP servers, PATH and profile, config | a Claude binary already installed under a running session |
| Ended by | `service.reboot_command` | `/exit` typed into its own pane by the self-compact sender |
| Dev stack | the scoped teardown, then machine-wide `pkill` patterns | the scoped teardown only, each process's command recorded and relaunched |
| Work in flight | canned at the agent level (`/canning`), read back after the boot | canned at the agent level (`/canning`), restored on return |
| Who is told | the user, in chat | the request thread, and the health agent when there is one, before and after |
| Comes back by | the boot starting every unit | the service relaunching on the clean exit |

## What CONTEXT.md carries

The install's `CONTEXT.md` for this skill says, for the agents and people of that
install:

- who may ask an agent to soft-restart, or where the install says so;
- the health agent, when the fleet has one: who it is, how it is reached (what
  `health_agent.address` names, in words), and any precondition of reaching it,
  such as the restarting agent's bot being a member of its channel;
- the record of open requests each agent's charter reads at session start, which
  step 2-4's pointer goes into;
- what pins a dev server's address in its stack, and whether the teardown
  removes it (step 2-4);
- the service shape behind `return.expected_minutes` - the pre-sleep and the
  start timeout - so a reader can derive the number again.

## Measured

- **2026-11-13**, Linux, Claude Code's native install, a session running 2.1.286
  with 2.1.323 installed: the session's claude process is the one child of its
  pane's shell; its `/proc/<pid>/exe` reads `<versions dir>/2.1.286 (deleted)`
  while `claude --version` answers 2.1.323; the pane shows the banner,
  right-aligned, on the line directly above the input box's top rule.

## Its test

```bash
python3 "${CLAUDE_SKILL_DIR}/pending_update.test.py"
```

Offline, with no tmux server, no `ps`, no `/proc` and no claude binary touched:
the banner read on its line and not elsewhere, the session process, both version
readings and their failures, every verdict, the CLI's lines and codes, and that
step 0's table above names each line the script prints. Its header names the two
controls that hold it up; read that before editing it.

## What is NOT here

Whether a request to soft-restart is yours to act on, and who may make one, are
your charter's and the install's `CONTEXT.md`'s. This file is the mechanism and
the order.

## Install

**Asks for:** the agent's service unit, written with the `<agent>` token (the
example carries the fleet's own; on macOS it is the session job's launchd
label); the dev stack's scoped teardown command, or none; the return time to
announce, sized above the service's start timeout; and the health agent's name
and chat address, or none. For `CONTEXT.md`: who may ask for a soft restart,
the health agent and any precondition of reaching it, the record of open
requests a charter reads at session start, what pins an address in the dev
stack, and the service shape behind the return time.

**Writes:** `config.json` and `CONTEXT.md`.

**Steps:** none beyond writing the files above; "What CONTEXT.md carries" says
what `CONTEXT.md` holds. The save is an agent-level can, so `canning` is listed
beside this skill.

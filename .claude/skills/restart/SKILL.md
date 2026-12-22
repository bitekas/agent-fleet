---
name: restart
version: 1
description: >
  Gracefully wind down all in-flight work, persist state to disk in an
  agent-level can (the canning skill), and reboot the machine; the next session
  reads the can back. Rebooting restarts the agent's service unit
  (`service.unit`), so the next session starts fresh - picking up new MCP
  servers, PATH/profile changes, and config edits that only apply on agent
  restart.
requires_install: false
---

# Restart the agent machine

Do the wind-down properly before pulling the trigger; an abrupt reboot mid-write
is how work gets lost. Whether a reboot is authorized at all, and by whom, is the
invoking agent's charter, not this document.

A Claude binary update already installed under a running session needs no
reboot: `/soft-restart` restarts that one session and leaves every other alone.
To restart it with every agent's work saved first, or to shut every agent down, with
the machine or without it, use `/fleet-shutdown`, which runs this skill's
`service.reboot_command` for a restart. To update the machines' packages and restart
them, CI machines included, use `/update-stack`, which goes through that.

Every concrete name below - the service unit, the two commands, the teardown - is
a key in this skill's `config.json` in the install context
(`fleet where restart config.json` prints its path), written as `` `service.unit` ``
and never as the value. The file serves every agent of the install, so
`service.unit` and `service.reattach_command` hold the token `<agent>`: put your
own agent name in its place before using either.

Work through these steps **in order**:

## 1. Stop in-flight work

- Stop every background task you started this session (Bash background jobs,
  Monitors, workflows): use TaskStop / let them be killed, but check
  `TaskList`-style state first so you know what was running.
- Gracefully stop project dev servers: run the scoped teardown
  (`stack.teardown_command`), which kills this worktree's servers via their PID
  files and removes the runtime artifacts they wrote. **An empty
  `stack.teardown_command` means the install runs no dev stack: skip this
  bullet.**
- Kill anything it missed: `pkill -f` on each pattern in
  `stack.stray_process_patterns` (ignore "no process" failures; an empty list
  means skip). These are DELIBERATELY machine-wide - they kill **every other
  worktree's stack and any other session's in-flight run**, which is acceptable
  ONLY because an immediate reboot follows. If the reboot is called off, **say
  so**: those sessions' stacks are gone and their owners have no way to tell that
  from a crash of their own. Never copy this pattern into anything that is not
  about to reboot - the scoped teardown (`stack.teardown_command`), run once per
  worktree, is what a non-rebooting caller wants.

## 2. Persist state to disk

- File edits made via tools are already on disk - but double-check `git status`
  in each repository you worked in and report what is uncommitted in your
  wind-down summary. Do NOT auto-commit; uncommitted work survives a reboot fine,
  the user just needs to know it's there.
- Can your agent state so the next session can resume (`/canning` section 3,
  the agent level): each task in flight first - its subagents stopped by the
  canning instruction, the processes step 1 stopped recorded with the exact
  command that started them - then
  `python3 "${CLAUDE_SKILL_DIR}/../canning/can.py" new reboot --level agent`,
  its `why` naming the reboot and what it is for, every placeholder filled, and
  `can.py verify <dir>` until it prints `VERIFIED <dir>`. The can lives in your
  own `state/cans/`, never in a working directory a repository could commit
  from.
- Run `sync` to flush filesystem buffers.

## 3. Tell the user, then reboot

- Post a short summary in chat: what was stopped, what's uncommitted, the can's
  directory, and a reminder that they re-attach after boot with
  `service.reattach_command` (the service unit `service.unit` relaunches the
  agent automatically at boot).
- Then run `service.reboot_command`. This restarts the machine.

On macOS the agent's session has two forms. With an administrator it is a
LaunchDaemon in launchd's system domain, which launchd loads at boot with nobody
logged in. With no administrator it is a LaunchAgent in the agents user's gui
domain, which exists only once that user is logged in. In both forms the agent's
daemons are LaunchAgents in that gui domain, so a Mac host comes back with its
agents only with automatic login on for the agents user.

## After the reboot (for the NEXT session reading this)

At session start, `can.py list` (`/canning` section 7) shows the agent-level can
step 2 wrote, its `why` naming the reboot. Restore from it (`/canning` section 6,
the agent level: a new session has only what is on disk), or surface it to the
user and leave it open until they decide. Then close it, `can.py close <dir>
--outcome restored`, or `--outcome dropped` when the user drops the work - it is
one-shot state, not documentation, but closing removes it, so never before that
decision.

## Install

**Asks for:** the agent's service unit and reattach command, written with the
`<agent>` token (the example carries the fleet's own; on macOS the unit is the
session job's launchd label); the command that reboots the machine (a wrapper,
so its authorization lives in one place); and the dev stack's scoped teardown
command and the machine-wide process patterns it misses, or none where there is
no dev stack.

**Writes:** `config.json`.

**Steps:** none beyond writing the file above. The save is an agent-level can,
so `canning` is listed beside this skill.

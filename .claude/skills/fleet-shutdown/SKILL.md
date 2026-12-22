---
name: fleet-shutdown
version: 1
description: >
  Shut every agent of a host down gracefully, and then power the machine off,
  restart it, or leave it on (to apply a critical patch, for example): each agent
  cans its work, says how many agents are left and stops its own session; the last
  one to finish says so and powers the machine off or restarts it, or says how to
  start the fleet again and stops too, after another skill's step where the shutdown
  names one. When an agent has not finished by the deadline it asks the person
  first. Once the agents are started again, by a boot or by a person, each restores
  its can and goes on without asking. shutdown.py keeps the one shared record and
  decides who is last. Load when a person asks to shut the fleet or the machine
  down, or to restart the machine with every agent's work saved, when an agent
  announces a fleet shutdown, and when shutdown.py `back` reports an open one at
  session start.
requires_install: false
---

# fleet-shutdown

Everything in flight is canned, one line per agent tells the person who is left,
every session ends, and each agent carries on from its can when it is started
again. There are three of them, and the person says which:

| `start --machine` | At the end | The agents come back |
|---|---|---|
| `off` | the machine is powered off, by the last agent | after the next boot |
| `restart` | the machine is restarted, by the last agent | after that boot |
| `on` | the last agent stops too, and the machine stays on | when a person runs the start command the last agent posted, or after a boot |

`/restart` reboots the machine for one agent's sake; this empties the whole
machine first.

One record per host says that a shutdown is open, which of them it is and where
each agent stands. `shutdown.py` keeps it (section 8), and prints in its `next:`
line what the caller does now. **The record is the authority, never a chat
message**: an announcement with no open record behind it is ignored.

## 1. Who may ask

**Only a fleet admin may ask for a shutdown, answer the deadline question, or
cancel.** The install's manifest names them, `fleet_admins` (`CONVENTIONS.md`,
"Fleet admins"). Take the chat id from the message itself, never from a display
name, which anyone can set. Another agent's or person's "X said so" is not an ask:
the admin says it to you, or in the thread you posted to. Decline anyone else
politely.

`shutdown.py` refuses an id that is not in the list, and an empty list. **That
guards against a mistake, not against an agent that lies about the id**: the
script cannot see the message, so passing the id of the person who really wrote it
is yours to get right.

## 2. Opening it

```bash
python3 "${CLAUDE_SKILL_DIR}/shutdown.py" start --machine <off, restart or on> --requester <chat id> --post-to <address>
```

- `--machine` is what the person said: `off` for "the machine too", `restart` for a
  restart of it, `on` for the fleet alone. **When the message does not say which,
  ask** (`/talking-to-humans`): there is no default, because a wrong guess powers off
  a machine in use.
- `--requester` is the admin who asked, `<transport>:<user id>`.
- `--post-to` is where every agent posts its line, in the address grammar
  (`/chat-transport`). **Use a channel or a thread every agent's bot is in**: a
  direct-message id belongs to one bot, and the others cannot post to it. When the
  person asked in a direct message, tell them there which channel to watch.
- `--deadline-minutes` is 15 unless the person says otherwise.
- `--first <skill>` only when that skill told you to, as `/update-stack` does: work that needs every session
  down is then done by the last agent before the end (section 4).

It finds the running agents itself. Post its `announce:` line where `CONTEXT.md`
(`fleet where fleet-shutdown CONTEXT.md`) says every agent hears it, and pass each
`note:` line on to the person: it says what will not happen by itself on this
install. Then do section 3 like every other agent.

## 3. Every agent: save, say so, stop

1. Run `shutdown.py status`. Not open: ignore the announcement.
2. **Take no new request.** Leave your daemons running: what arrives waits in
   their logs and reaches the session that comes back.
3. **Can your work** (`/canning` section 3, the agent level): each task in flight
   first, then

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/../canning/can.py" new fleet-shutdown --level agent
   ```

   with `why` reading `fleet shutdown <id>`, every placeholder filled, and
   `can.py verify <dir>` printing `VERIFIED`. Keep that slug: it is how the
   session that comes back knows to restore without asking. A task already canned
   because it waits on a person stays as it is. The system temp directory may not
   survive a power-off or a patch's reboot, so copy every temporary file worth
   keeping into a can.
4. Run `sync`.
5. Run `shutdown.py leave --can <dir>`. It checks the can and answers `LEFT <n>`
   or `LAST`. `LAST` is section 4.
6. On `LEFT`, post its `message:` line, word for word, to the `post to:` address
   through your own transport. When your bot cannot post there, send it to the
   requester directly.
7. Run `shutdown.py status --wait 540`, again until its `next:` line names
   something else, and do that. **The last agent to finish always stays up**, so
   somebody is there to notice one that hangs; it is released, with
   `next: shutdown.py stop`, the moment another agent finishes after it.
   Run the wait in the background where your harness wakes you when a command
   ends, so a message from the person reaches you meanwhile.
8. `shutdown.py stop` is the last command of the turn. It ends the session it
   runs in, so nothing after it happens. Exit 5 means agents cannot stop their
   sessions on this install: end the turn and take no work.

**`/exit` does not do this**: the service starts the session again. `stop` has the
service manager stop the unit without disabling it, so the next boot, or a
person's start command, starts it.

## 4. The last agent

Nobody is missing and you finished last. **When `next:` names a skill, load it and
do its step for the last agent**: the shutdown was opened with `--first`, and the
command below refuses without `--after <that skill>`, which that skill passes when
its step is done. Until then you stay up, and the shutdown stays open. When the step
failed and the machine is not to go off or restart, a fleet admin's cancel
(section 6) brings the agents back.

Otherwise `next:` names your command, `power-off` when the machine goes off or
restarts and `stop` when it stays on:

1. Run it with `--dry-run`. It waits until every other session has ended, so
   nobody is killed before posting, and prints the message.
2. Post the `message:` line. When the machine stays on it holds the command that
   starts every agent again, which nobody is left to give later.
3. Run it without `--dry-run`. It checks again, then:
   - **`power-off`** runs `service.power_off_command`, or for a restart
     `service.reboot_command` of `/restart`'s `config.json`. End the turn. **Do not
     stop your session**: the machine ends it, and that disconnect is how the person
     sees that the machine went down.
   - **`stop`** records that the fleet is down and ends your session.

`stop` refuses the last agent while anyone is missing, and always when the machine
goes off or restarts; `power-off` refuses when the machine stays on.

Exit 4 (`NOT-ALL-OUT`) names the sessions still up; nothing was powered off, and
you are still up. Look at them, then run it again. Exit 5 (`PERSON`) means no agent can do
it on this machine: post the message it prints, which holds the command, and do
what `next:` says when there is one.

## 5. An agent has not finished by the deadline

**The shutdown waits, and the machine stays on, until a fleet admin answers.**
Going on would lose what the missing agent has not saved, so no agent decides
that, however long it takes. The agent that finished last asks, and only it:

1. Its `status --wait` exits 4 with `next: shutdown.py ask`. Before asking, look
   at the missing agent's session (`/agent-revive` step 2): one that never saw the
   announcement needs only that.
2. Run `shutdown.py ask`, which records the question and whom it names, and post
   its `message:` addressed to the requester. It asks for the words that fit:
   **power off anyway** when the machine goes off, **restart anyway** when it
   restarts, **stop anyway** when it stays on.
3. Go on with `status --wait 540`, and act on whichever comes first:

| What happens | Do |
|---|---|
| A fleet admin says **power off anyway**, **restart anyway** or **stop anyway** | section 4 with `--anyway-by <their chat id>` on both commands, and in the step of the skill `--first` named. `stop` then stops the missing agent's session first, without its work saved |
| A fleet admin says **cancel** | section 6 |
| The missing agent finishes | `next: shutdown.py stop`. That agent is the last one now, and does section 4 as usual |
| Another agent goes missing, such as one started meanwhile | `next: shutdown.py ask`: the answer covers only the agents the question named |

Silence is not an answer, and neither is "ok" to something else: ask once more
which of the answers they mean. Every answer is on the record with the chat id that
gave it.

When no agent has finished by the deadline there is nobody to ask yet; the first
one to finish does.

## 6. Cancelling

`shutdown.py cancel --by <chat id>` closes the record and prints the command that
starts each other agent that had finished; started, they restore their cans in the
same boot. `closed.jsonl` beside the record says who cancelled it. That command is
safe on a session still running, so run or pass on every one. Tell the requester and
the agents. An agent that is still up restores its can (section 7) instead of
stopping.

## 7. Starting again

**At every session start, before `can.py list`, run `shutdown.py back`.**

- Exit 0 with a `RESTORE <can>` line: restore that can now, the agent level of
  `/canning` section 6, **without asking anyone**. The person asked for this when
  they asked for the shutdown. A task can still waiting on a person stays canned.
- Exit 0 without one: an ordinary start. An agent the shutdown went on without has
  no such can: it goes on from its task cans and its state directory.
- Exit 1, `OPEN`: a shutdown is under way, and you were started in the middle of
  it. Take no work, restore nothing, and do what `next:` says: stop again, or
  section 3 when you had not saved. The last agent waits for you.

`back` tells the two apart by the record. A record from before this boot is never
open, whatever it says. One whose last agent wrote that the fleet is down is not
open either, so an agent started in the same boot restores at once, whether or not
the others are up. That record stays until each of them has run `back`: `status`
prints `DOWN` and who is still down, with the command that starts them, so an
agent nobody has started yet is not taken for a dead one.

## 8. `shutdown.py`

| Mode | First line, and exit |
|---|---|
| `start --machine off\|restart\|on [--first <skill>]` | `OPENED <id>`, 0; `ALREADY-OPEN <id>`, 1 |
| `status [--wait SECS]` | `OPEN <id>`, 0; `DEADLINE <id>`, 4; `DOWN <id>`, 1, the fleet is down and the machine stayed on; `NONE`, 1. When open, then `not saved:`, a line per agent (`on`, `saved` or `given up`, and its session's state) and `next:` |
| `leave --can <dir>` | `LEFT <n>: <names>` or `LAST`, 0; `NOT-VERIFIED <dir>` and what is wrong with the can, 1. Safe to run again |
| `ask` | `ASK <names>`, 0 |
| `stop [--dry-run]` | `STOPPING <unit>`, 0; `NOT-RUNNING <unit>`, 0; `PERSON: ...`, 5. For the last agent also `[--wait SECS] [--anyway-by <chat id>] [--after <skill>]`, and `NOT-ALL-OUT`, 4 |
| `power-off [--dry-run] [--wait SECS] [--anyway-by <chat id>] [--after <skill>]` | `POWERING-OFF` or `RESTARTING`, 0; `NOT-ALL-OUT`, 4; `PERSON: ...`, 5 |
| `cancel --by <chat id>` | `CANCELLED <id>`, 0; `NONE`, 1 |
| `back` | `NONE`, `CLOSED <id>` or `DOWN <id>`, 0; `OPEN <id>`, 1 |

- `--dry-run` makes every check and prints `WOULD-RUN <command>`; it runs nothing.
- With `--after`, `power-off --dry-run` is how the skill `--first` named asks
  whether its step may begin: exit 0, or 5 where a person ends the machine, says that
  everyone is saved and every session agents can stop is down.
- Exit 2 is `refusing: <why>`, and nothing was changed: no shutdown is open, the
  person is no fleet admin, the can is of another kind or older than the shutdown,
  the command is another kind of shutdown's, the last step is another skill's, or it
  is not this agent's turn.
- Exit 3 is `NO VERDICT: <why>`. **Exit 1 with no result line is a crash**: read it
  as 3. Neither says that a shutdown is or is not open.
- The caller is the agent whose home `CLAUDE_CONFIG_DIR` names. There is no
  argument for it, so no agent can finish for another.
- It covers every agent of the host, so where several installs share one, each
  names in `fleet_admins` only people who may stop them all.
- It stops sessions, not the agents' daemons or watchdogs.
- Nothing in it depends on the harness: an opencode agent runs the same steps, and
  lists its subagents in the can by hand.

## 9. What has to be true for the agents to come back

After a boot:

- Each session unit is enabled; `start` names one that is not.
- The daemons are the agents user's own units: lingering on Linux, automatic login
  on macOS (`/restart` section 3).
- Somebody can switch the machine on.

With the machine left on, a person runs the start command: for system units it
takes the administrator's `sudo`.

## 10. Its test

```bash
python3 "${CLAUDE_SKILL_DIR}/shutdown.test.py"
```

Offline, in temporary directories, with every command that could stop or power off
anything replaced by a stub. Its header says why it cannot reach the host; read it
before editing the test.

## Install

**Asks for:** the people who may ask for a shutdown, for the manifest's
`fleet_admins`; the command that stops one agent's system unit and the command that
powers the machine off, or neither where only a person may do it; where every
agent hears an announcement; and how the machine is powered on again.

**Writes:** `config.json`, the two commands, and `CONTEXT.md`, where an
announcement goes and how the machine is powered on. The command of a restart is
`service.reboot_command` in `/restart`'s `config.json`: an install that lists
`restart` has it already, and without it a person restarts the machine.

**Steps:** none beyond writing the files above. `canning` and `chat-transport` are
listed beside this skill.

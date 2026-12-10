---
name: self-compact
version: 1
description: >
  Compact your own context window: the preflight that has to be true before you
  discard context, and the detached sender that types `/compact` into your own
  session after your turn has ended, because a turn cannot type into the prompt
  that is running it, and then types a wake line that starts the first turn after
  the compaction, because the compaction itself starts none. Load when a task is finished and you are about to compact,
  when a compaction has to be scheduled around work still in flight, and before
  changing anything about how the sender reaches the session.
requires_install: false
---

# self-compact

## 1. Why this needs a detached process at all

An agent cannot type `/compact` into its own prompt from inside a turn. The turn is the
thing that is running, and the prompt only accepts a command once it is idle. Whatever
sends that command therefore has to be alive **after** the turn ends, and ending a turn
signals the turn's children, so it cannot be one of them either.

`compact.py` spawns that sender: a process double-forked into its own session and
process group, with its stdio closed and SIGHUP ignored, which waits until the session
is idle with an empty input line, types the message into the agent's own tmux pane,
presses Enter and reads the pane back to confirm the line was taken. The same process
then waits for the compaction to finish and types a second line, the wake line, the
same way. The parent prints the sender's pid and exits immediately, so the agent's turn
is free to end, which is exactly what the sender is waiting for.

**The wake line is what makes "the first turn after the compaction" real.** A
compaction's output is a local command record, not a user turn: when it finishes, the
session sits idle at its prompt and no turn runs. Whether anything else wakes it
depends on the Claude Code build: on some the compaction stops the session's monitors,
so no inbound line arrives to start a turn, and on others they keep running and the
next inbound line starts one with the post-compaction duties undone (section 5). The
wake line is ordinary text, so it is submitted as a user message and starts an ordinary
turn, and that turn is where the post-compaction duties run.

**It escapes the process tree and deliberately not the cgroup.** Where an agent session
runs as a service that kills by control group, a service restart takes down everything
the session spawned no matter what the sender does about its parentage. That is correct
here: the pane the sender types into belongs to the same session, so a sender that
outlived the service would be typing into a pane that no longer exists, or into whatever
took it over. Surviving the TURN is the requirement. Surviving the SERVICE is not one,
and chasing it would be a bug.

**Nothing is passed to it and nothing needs to be.** The caller's own environment is the
credential: `$TMUX` names the socket the session is already connected to, and the pane it
is running in answers "which session am I". `$TMUX_TMPDIR` covers a caller outside tmux.
There is no key, token or session name to hand over.

**Precondition: the agent's Claude Code session runs inside a tmux session started by
its service unit.** That is the fleet's session contract, and it is what makes the
above true: the unit starts tmux (exporting `TMUX_TMPDIR` when it uses a non-default
socket directory) and runs Claude Code in it, so every shell the agent opens is inside
that tmux session and `$TMUX` is already set. A session started directly in a terminal
has no pane to type into, and the script refuses rather than guessing.

## 2. The preflight, which is the part no script can do

Compaction discards context. Everything below is the agent's own judgement before it
runs the script, and none of it is checkable from outside the session:

- **No subagent is in flight.** A result that arrives after compaction lands in a context
  that no longer holds the reason it was commissioned.
- **No background command is still running.** A build, a suite, a capture: wait for it
  and read its result first. Compacting is not a way to stop waiting.
- **No Monitor is armed on work that has not arrived**, and nothing scheduled is about to
  fire into this session with state only the current context can interpret.
- **Nothing is owed to a person.** A report, an answer, a blocker ping: send it first. A
  compaction is invisible to them, so an unsent answer just never arrives.
- **Everything worth keeping is written down.** Whatever the next turn will need has to
  be in a file before the context holding it is summarised: the knowledge base for
  project facts, the agent's own memory for facts about itself, its state directory for
  positions and ledgers, its blockers file for what it is waiting on.

**Only the session that OWNS the pane runs this, and that rule is the whole
protection: there is no guard behind it.** A subagent inherits its parent's `$TMUX`, so
what it resolves is the parent's pane; compacting from a subagent discards the context of
a session that is mid-turn waiting for that very subagent to return.

**Do not add an environment-variable guard for this without reading the variable in
BOTH a root turn and a subagent turn.** The obvious marker is measured and does not
work: `CLAUDE_CODE_CHILD_SESSION` is set to `1` in a subagent's shell and set to `1` in
the pane-owning session's own shell as well, so it marks a Bash tool call rather than a
subagent, and a guard keyed on it refuses the one caller the script exists to serve. The
Claude process's `/proc/<pid>/environ` holds its EXEC-TIME environment and never the
per-tool-call variables the harness injects, so reading it from a subagent infers a fact
about the parent instead of measuring it there. The two session-id variables are not a substitute either: they hold different
namespaces (a local uuid and the hosted session id) and therefore differ in a root turn
too. A guard whose discriminator has not been read on both sides is worse than none,
because it is trusted.

## 3. Running it

```
"${CLAUDE_SKILL_DIR}/compact.py"               # /compact once idle, then the wake line once compacted
"${CLAUDE_SKILL_DIR}/compact.py" --no-wake     # /compact only, nothing wakes the session
"${CLAUDE_SKILL_DIR}/compact.py" --dry-run     # print the resolved target, both sends and the log, spawn nothing
"${CLAUDE_SKILL_DIR}/compact.py" --wake-message "<the install's wake text>"
```

**The install's own wake text, when it has one, is in this skill's `CONTEXT.md` in the
install context** (`fleet where self-compact CONTEXT.md` prints its path), and is passed
with `--wake-message`. Without it the generic default below is typed.

The sender makes two sends, in order, from one process, and **types nothing blind**:

1. The message. At least `--delay` seconds after the spawn, it waits until the session
   is READY - the prompt box is on the pane, no turn is running (no `esc to interrupt`
   beside the box), no dialog is up, and the input line is empty - on two reads in a
   row, a second apart. Then it types the text, confirms the text is in the input line,
   presses Enter, and reads the pane again.
2. The wake line. It waits until the session is ready again AND either the pane
   carries a new `Compacted` line (the compaction finished) or `--wake-delay` seconds
   have passed since the message, whichever comes first, then sends it the same way.

**Every Enter is verified.** After it, the input line must be empty within a few
seconds (the line was submitted, or queued behind a turn). If the text is still there,
the sender waits for the session to be idle and presses Enter again, up to three
Enters per send; when the input ends in an empty row (an Enter that became a newline,
section 4), it presses BSpace first so the line submits as typed. It presses Enter only
into an idle session, never into a running turn. The session ending after the Enter
counts as delivered: that is what `/exit` does.

**A send it cannot confirm fails loudly and types nothing more.** That is: the session
never ready within `--ready-timeout` (default 1800 s per send), the typed text not
showing in the input line, three Enters that did not take, a dialog on the pane after
the Enter, or the input line holding text that is not this send. The sender is
detached, so its exit status reaches nobody; its outcome is in the **sender log**, one
timestamped line per event, and every run ends there with `OK` or `FAILED send <n>
(<name>): <why>`. A failure is also shown on the pane with `tmux display-message`, which
a person attached to it sees. The log is `--log`, by default
`$XDG_STATE_HOME/self-compact/<tmux session>.log` (`~/.local/state` when that is unset);
the spawn prints its path, and the dry run prints it too. **On the first turn after a
compaction, or on any turn where a compaction was expected and no wake line came, read
the log's last line.** `FAILED` means nothing more was typed: read the pane, clear the
cause, and run the sender again.

The pane is read the way `/agent-health` step 2 reads an agent's input line, and for
the reasons measured there: `capture-pane -p -e`; the line is the `U+276F` row directly
under the prompt box's top border (a run of `U+2500` at column 0), never the last
`U+276F` on the screen, which may be the agents panel's cursor; text drawn dim (the
placeholder an empty box shows) is not typed text, to the end of the line when the dim
span is unterminated; NBSP reads as a space.

Options: `--message` (default `/compact`), `--delay` seconds (default 3),
`--wake-message` (default `Compaction done. First: re-arm the monitors your charter
names. Then re-read your charter and the agent rules, pick up what you were holding, and
stand by.` - `compact.test.py` compares this quotation with the script's default),
`--wake-delay` seconds (default 120: the latest the wake line waits after the message
when no new `Compacted` line appears), `--no-wake`, `--ready-timeout` seconds (default
1800), `--log`, `--socket`, `--tmpdir`, `--target`, `--dry-run`.
Exit 0 means the sender is spawned: it prints the sender's pid, unless `--no-wake` a
second line saying when the wake line will be typed, and a last line naming the log. Exit 2 is a
refusal with one line saying why, and it refuses rather than guesses whenever the target
is ambiguous, unreachable, not the caller's own session, the message or the wake line is
empty or carries a newline, either delay is negative, `--ready-timeout` is not
positive, or the log cannot be written. With `--no-wake` the wake
options are not read. An empty `--wake-message` is a refusal rather than a quiet
`--no-wake`: an unset variable expanding to nothing would otherwise drop the one turn
that re-arms the session, with nothing printed.

**A second caller.** `/soft-restart` step 6 runs this sender as `--message /exit
--no-wake`, after the same with `--dry-run`, so a change to those options or to what
the dry run prints is a change to that skill too. Its `/exit` is verified like any
send: the session ending is the delivery, and an exit dialog that takes the Enter ends
the run `FAILED` with no further key pressed.

**Then end the turn.** The sender waits for the session to go idle, so a turn that runs
on after the spawn only delays the send; spawning the sender as the last thing the turn
does keeps that delay to the `--delay` floor.

**After the compaction, the first-turn duties run on the turn the wake line starts.**
Where the compaction ends the session's Monitors - the daemon followers among them; the
daemon services themselves keep running and their lines wait in the logs - that turn is
what re-arms them, and the wake line says so first. A compacted context is not the context
that read the charter, so on that turn the charter and the standing agent rules are read
again from their files rather than from what survived the summary. With `--no-wake`
there is no such turn until something else types into the pane, so use it only when
something else will.

## 4. Traps

- **`--` before the message is load-bearing.** Measured on tmux 3.6: without it,
  `send-keys -l "-bar"` dies with `unknown flag -b` and types nothing, while the caller
  still sees a spawned pid and reads it as delivery. `-l` is equally load-bearing in the
  other direction: it makes the text literal, so `/compact` goes in as eight characters
  rather than as a key sequence.
- **Enter is a second, separate `send-keys` call.** Under `-l` every argument is
  literal, so an `Enter` in the same call types the word.
- **A slash command typed this way runs; it is not left sitting in the completion
  menu.** The revival skill measures the same two-call pattern opening the login menu
  from `/login` on this Claude Code line.
- **A socket path is a unix socket path, capped near 108 bytes.** A `--socket` under a
  deep scratch directory fails with `File name too long`, which reads as a missing server
  rather than as a path problem.
- **An Enter can land as a newline instead of a submit.** Measured on Claude Code
  2.1.337 (section 5): an Enter that arrived as a turn ended left the text in the input
  line with a newline after it. Nothing submits it afterwards: it sits there across every
  later turn, and whatever is typed next is appended behind it and submitted with it as
  one plain message, so a `/compact` typed then is text, not a command. That is why
  every Enter is read back, and why an input that ends in an empty row gets a BSpace
  before the next Enter.
- **An Enter pressed during a running turn is not a delivery.** On Claude Code 2.1.337
  it queues the line, which runs when the turn ends (section 5); the 2.1.339 binary
  carries the hint `enter to interrupt and send`, which would cut the agent's turn short
  instead. The sender therefore presses Enter only into an idle session, whatever the
  build does with the other case.
- **Text already in the input line stops the send.** The sender does not type into it
  and does not clear it, because clearing would throw away whatever a person or another
  tool had half-written there. It waits, within `--ready-timeout`, for the line to empty,
  and fails the run when it does not. The recovery is to read the pane, clear the cause,
  and send again.
- **A wake line typed while the compaction is still running has not been measured.**
  The wake line waits for a new `Compacted` line on the pane; when none appears it falls
  back to `--wake-delay` after the message, still only into a ready session. Whether a
  running compaction draws `esc to interrupt` has not been measured, so a session whose
  compaction outlasts 120 s and draws no `Compacted` line is given a larger
  `--wake-delay`.
- **This skill must never be named after the command it types.** A project skill
  whose name equals a built-in slash command SHADOWS the built-in: typing `/compact` at
  the prompt then loads the skill's own `SKILL.md` as a skill invocation instead of
  running the context compaction, so the sender delivers, the command executes, and
  nothing is compacted. Every visible sign is of success, which is why the name is the
  fix rather than a note. That is what `self-compact` is for, and renaming it to the
  command's own name breaks it silently.
- **Never test with a real `/compact`.** Testing against a live session costs that
  session its context, which is the one failure this skill cannot undo. A bare `cat`
  pane is no target either: it draws no prompt box, so the sender never finds it ready
  and fails the run having typed nothing. `compact_live.test.py` (section 6) is the
  probe: a throwaway tmux server whose pane draws the prompt box and records what is
  submitted, driven by the real `compact.py` with `--message ping`.

## 5. Measured

- **2026-12-10**, tmux 3.6: `compact_live.test.py` - the real sender against a pane
  drawing the prompt box - submits `ping` and then the wake line into an idle box, sends
  no byte while the box shows `esc to interrupt` and both lines once it clears, and,
  when the pane turns the first Enter into a newline, submits `ping` exactly as typed
  after a BSpace and a second Enter. Each run ends `OK` in the sender log.
- **2026-12-10**, Claude Code 2.1.337, read from an agent's transcript: a `/compact`
  typed while the turn that spawned the sender was still running was queued
  (`queue-operation enqueue /compact`) and ran when that turn ended. The session's
  monitors kept running through the compaction: a follower event started a turn 40 s
  after it. The wake line, typed blind 120 s after the message, arrived within a tenth
  of a second of the end of that turn; its Enter did not submit it and left it in the
  input line with a newline after it. It sat there unsubmitted for 2 h 17 min while
  later turns ran, and the next `/compact`, typed behind it, was submitted as the plain
  message `<wake line>` + newline + `/compact`, which compacted nothing.
- **2026-10-01**, Claude Code 2.1.286: `/compact` typed by the sender compacts the
  session and starts no turn; without a wake line the session stays idle, its monitors
  stopped, until something types into the pane.
- **2026-09-13**, Claude Code 2.1.266 on tmux 3.6, the whole loop end to end: `compact.py`
  with its defaults, run from the pane-owning root session, resolves its own pane from
  `$TMUX`; after the turn ends the sender types `/compact` into the idle prompt, Claude
  Code runs the BUILT-IN compaction, and the session comes back with a compaction summary
  and re-reads its charter and the `agent` skill from their files. That summary in the next
  turn is what distinguishes the built-in running from a skill of the same name being
  loaded.
- **2026-09-12**, Claude Code on tmux 3.6: `compact.py --message ping --delay 3`
  resolving its own pane from `$TMUX` delivers `ping` to the session's input box and the
  Enter submits it; the session picks the message up and processes it. This is the whole
  delivery path except that the message is `ping` rather than `/compact`.
- **2026-09-12**: a sender spawned with a 20 s delay is reparented to pid 1 in its own
  session and process group, survives the exit of the shell that launched it, and
  delivers afterwards.
- **2026-09-12, from the pane-owning session**: with a project skill named `compact`
  installed, the delivered `/compact` resolves to that skill and loads its `SKILL.md`
  into the turn; nothing is compacted. A skill's name shadows a built-in slash command
  of the same name, so this skill is `self-compact` and the message it types is
  `/compact`.
- **2026-09-12, read on both sides**: `CLAUDE_CODE_CHILD_SESSION=1` in a subagent turn
  and `CLAUDE_CODE_CHILD_SESSION=1` in the root turn that owns the pane. That is why no
  environment marker gates anything here, and the test carries a regression pin that
  reds by name if one is added.

## 6. Its test

```
python3 "${CLAUDE_SKILL_DIR}/compact.test.py"
```

Offline, no tmux server needed: target resolution from `$TMUX`, from `$TMUX_TMPDIR` and
from the overrides, every refusal (the wake line's and the log's included), the exact
argv and the plan the sender gets (both sends, their order and their waits, with and
without `--no-wake`), the dry run, the pane reading (the input line under the border,
the dim placeholder, the running-turn marker, a dialog), the sender against a simulated
session on a fake clock (a turn running at the send time, the Enter that became a
newline, an Enter that never takes, a session never idle, text already in the input
line, the wake line waiting for idle and falling back to `--wake-delay`, `/exit` ending
the session, an exit dialog), and the double fork exercised against a python callable
rather than tmux. The file's header names the three controls that hold it up and what
each one costs if it is removed. Read that before editing it.

```
python3 "${CLAUDE_SKILL_DIR}/compact_live.test.py"
```

The real sender against a throwaway tmux server, about ten seconds: the cases of the
first 2026-12-10 line in section 5. Exit 3 is NO VERDICT (no tmux, or a pane never drew
its box).

## 7. What is NOT here

**Whether and when to compact is policy and lives with the agent's operating rules**, not
in this file. This skill is the mechanism and the preflight.

## Install

Nothing to install. An install that wants its own wake text writes it in this skill's
CONTEXT.md in the install context (section 3); without one the generic default is typed.

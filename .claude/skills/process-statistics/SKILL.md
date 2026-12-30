---
name: process-statistics
version: 1
description: >
  How long each step of a ticket took, measured as it happens and shown on the
  ticket: writing the plan, its review, building, the code's review, a security review of
  it, writing its tests, tests waiting for a place and running, waiting for people
  and for other agents, all of them in the order they happened, with the lines of
  code each step changed and the tokens it used, and the engineer's model and
  effort. Who records which step with which command, how every number is
  calculated and what it does not mean, how a script in which tests wait reports
  its runs, the nightly run that copies the tickets from Notion and fills
  seventeen fields there, and how the processor, memory and storage of the
  install's machines are measured every 5 minutes, and what an hourly copy adds
  for a page that shows all of it. Load before starting or handing over a plan or code on
  a ticket, before giving a verdict on one, before a security review of one or writing its
  tests, before asking a person or another agent something about a ticket's work, when a ticket
  has to wait until another ticket is finished, when you take on work that has no ticket, and before
  changing a script in which tests queue.
requires_install: true
---

# Process statistics

One database per install, shared by every agent on the host, and one program,
`process_statistics.py` beside this file. **Nobody types a time or a number.** An
agent says what just happened, in the moment it happens; the program reads the
clock. Everything here applies when the install lists `process-statistics` (`fleet
settings skills`). Without it, no agent records anything.

```bash
STATISTICS="${CLAUDE_SKILL_DIR}/process_statistics.py"
```

## 1. Who records what

| Who | When | Command |
|---|---|---|
| whoever makes the worktree | then | a folder name that no work ever had, and the line `tickets: 7F3` in its `workspace.md` (section 2) |
| the engineer | it starts the plan, it starts the code, and after a declined verdict it starts the changes | `record plan-started`, `record code-started` |
| the engineer | each time it hands over, **before** it sends the message | `record plan-ready`, `record code-ready` |
| the expert | a hand-over arrives, **before** it reads it | the same with `--received` |
| the expert | each verdict, **before** it sends it, naming the engineer, and at a no the number of findings | `record plan-accepted`, `plan-declined`, `code-accepted`, `code-declined`, each with `--engineer <id>`, the two declined ones with `--findings <n>` too |
| the security reviewer | it begins the review, and it is through, **before** it sends the result | `record security-review-started`, `record security-review-ready --findings <n>`, and 0 when nothing was found |
| whoever writes tests as work of its own | it begins, and they are written | `record tests-started`, `record tests-ready` |
| whoever asks a person, whoever reads the answer | in the same turn | `record question`, `record answer` (section 4) |
| whoever's work stands still until another agent answers | in the same two turns | `record question --agent <name>`, `record answer` (section 4) |
| whoever sees that a ticket cannot go on until another ticket is finished | then | `record waits-for <that ticket>` (section 4) |
| whoever takes on an errand, which is work without a ticket | when it takes it, and when it is done | with a folder, the line `errand: <what it is about>` in its `workspace.md`; without one, `record errand "<what it is about>"` and `record errand-done <number>` (section 2) |

```bash
python3 "$STATISTICS" record plan-started  --in ~/agents/ada/workspaces/dark-mode
python3 "$STATISTICS" record plan-ready    --in ~/agents/ada/workspaces/dark-mode
python3 "$STATISTICS" record plan-ready    --in ~/agents/ada/workspaces/dark-mode --received
python3 "$STATISTICS" record plan-accepted --in ~/agents/ada/workspaces/dark-mode --engineer a0000000000000001
python3 "$STATISTICS" record code-declined --in ~/agents/ada/workspaces/dark-mode --engineer a0000000000000001 --findings 5
python3 "$STATISTICS" record security-review-started --in ~/agents/ada/workspaces/dark-mode
python3 "$STATISTICS" record security-review-ready   --in ~/agents/ada/workspaces/dark-mode --findings 3
python3 "$STATISTICS" record tests-started --in ~/agents/ada/workspaces/dark-mode
python3 "$STATISTICS" record tests-ready   --in ~/agents/ada/workspaces/dark-mode
```

- **The message that hands over names the folder**, because the other side needs
  it for `--in`. `--engineer` is the engineer's subagent id; its model and its
  effort are read from its log at that moment, because old logs get packed away.
- **A finding is one thing that has to change before the yes**, and in a security review
  one thing that somebody could misuse. A remark that changes nothing is none. A verdict without the
  number is saved, and the answer says how to add it.
- **Writing tests is recorded when it is a stretch of its own**, before or after the
  code or by another agent. Tests written together with the code are implementation.
- **The security reviewer names the folder it reviews**, not its own. Whoever writes tests names the
  folder they are written in.
- **Read the answer.** It says where the clock stands and names a missing step at
  once: `ada/dark-mode (7F3): code ready, round 2 ... The verdict of round 1 is
  missing.` Of a hand-over that both sides recorded it gives the earlier time.
- **Every step is saved**, whatever came before it, except in a folder whose name
  belongs to other work (section 2). Only a second "started" while
  that work is running changes nothing. The first one after a declined verdict is
  not a second one: it parts the time for reading the verdict from the changes.
- **A step recorded by mistake** is taken back: `record withdraw --step 118
  --reason "wrong folder"`, or `--question 17`, `--wait 7` or `--errand 12`. The number is in the answer of
  the command.
- **A step nobody recorded stays missing.** There is no way to type a time
  afterwards: the number would no longer be a measurement.
- **One review over several folders is one command.** An `--engineer` belongs to
  the folders named since the last one: `--in <A> --in <B> --engineer <x> --in <C>
  --engineer <y>`; a second one right after it belongs to the same folders. A
  `--findings` belongs to the one folder right before it: `--in <A> --engineer <x>
  --findings 3 --in <C> --engineer <y> --findings 2`. One number behind two folders is
  refused, because it would count twice.
- **`KEPT` means it is recorded, only not in the database yet.** When the database cannot
  be had, a step waits in a file with its own time, and the next recorded step or the nightly
  run brings it in; where machines are measured (section 7), the next look at them does, within
  5 minutes. Do not record it again. Test runs are kept the same way. A question, an
  answer and a withdrawal are not: run the command again, their times stand in the messages.
- **A failed command never holds up the work.** `NO VERDICT` says what is broken;
  go on, and tell the agent that looks after the nightly run. A refused start says what
  to do instead, and the tests of that folder run as before.

## 2. The assignment, and its tickets

**An assignment is what one engineer builds and one expert accepts.** Its name is
the agent whose home the worktree lies in and the worktree's folder, `ada/dark-mode`. Its `workspace.md` (the `workspace` convention) says
which tickets it is for, on a line of its own:

```
tickets: 7F3, 7B12
```

- **`tickets: none`** means: for no ticket, on purpose. What is recorded there is saved and counts
  for none. The nightly list asks nobody about such a folder, only for the answer of a person
  to an open question.
- **An errand that becomes a ticket needs a new folder**, once a test ran in its own before the
  first step: the ticket would begin with a test and not with its start, so it would get no numbers. The command says so.
- **An errand has one line for the page**, which says what it is about. In a folder it stands in `workspace.md`, and
  another line takes its place with the next hourly copy:

  ```
  tickets: none
  errand: Find out why the nightly copy is slow
  ```

  Without a folder it is a command when you take it and one when it is done, the same for a channel and a private chat:

  ```bash
  python3 "$STATISTICS" record errand "Send the list of open bugs"       # its answer says the number
  python3 "$STATISTICS" record errand-done 12
  python3 "$STATISTICS" record errand-done 12 --at 2027-01-28T16:20Z     # said later than it was done
  python3 "$STATISTICS" record errand "A better line" --number 12        # it takes the place of the old one
  python3 "$STATISTICS" record errand "Check the old links" --helper a0000000000000001       # a helper does it and works in no folder
  python3 "$STATISTICS" record errand --number 12 --helper a0000000000000001     # you took it, and now a helper does it
  ```

  - **Everybody who may open the page reads the line.** No names of people, nothing on how something can be broken, nothing
    from a report about a person. The program refuses what it can see by itself: the names in the table of `/availability`, an
    address, a path or the name of a file, an `@`, a number of 6 digits or more, and anything but 8 to 80 characters. A refused line of
    a folder is in the nightly list. A line that must go from the page: `record withdraw --errand 12 --reason "..."`,
    and it is gone within the hour.
  - **A helper's errand and a folder's need no end**: their logs say it. One that you did yourself and never ended is on the page for 3
    hours with "no end recorded" and counts no hours, and the nightly list asks you once.
  - **One errand is one row.** When it moves into a folder, withdraw it and write the line there. The same line said again
    while it is open is the same errand, so run the command again when its answer says that nothing was saved.
  - **It is in no field of a ticket and in no sum of hours.** Only the page (section 8) shows it, and what you are on meanwhile.
- **Several engineers on one ticket each have a folder of their own**, and their
  hours add up on the ticket. Two engineers in ONE folder have one clock: a second
  "started" looks the same for one who helps and one who takes over.
- **A folder in which several are joined** is an assignment like any other, and its
  line names all their tickets.
- **Only work recorded from its start counts.** A ticket gets numbers when its first
  saved step is "plan started", "code started" or "tests started"; half of a ticket's hours
  would look like a quick ticket. A security review is no start, because it comes after the work. For work that had begun before anybody recorded it, the
  line is `tickets: none`. A line added later to a folder whose first record is
  something else gives it no ticket, and the command says so.
- **A wrong line** is corrected in `workspace.md`, taken out, or made `tickets: none`.
  The next command by hand in that folder moves everything recorded there, or takes
  it off the ticket, and says so. A test run never moves anything, and a line that
  cannot be read or a folder that is gone changes nothing. **Once the code was
  accepted, nothing moves any more**: a ticket code changed in the tracker is the
  one exception, and the nightly run sees to it.
- **A folder's name is for one work, whoever used it.** "Started" in a folder whose name
  is already in the database is an error that saves nothing: `This folder name was already
  used for 7F3. Please make a new folder.` It does not matter which agent used it, nor
  whether that ticket is finished. The same agent goes on in the same folder for the same
  tickets, after a declined verdict and after an accepted one. A folder in which only
  tests ran, for no ticket, is not used. Once the code was accepted, no other step is
  saved there for other tickets either, and a test run there is on no ticket.
- **No worktree**: `--ticket 7F3` instead of `--in`.

**What a step saves besides its time**, without anybody typing it: a commit of the folder as
it was, with what nobody had committed yet; the commit where its branch left the nearest
long-lived one; and, at the next nightly run, the subagent that ran the command, found in
the logs by that very call, so name the folder in it and not `.`. Out of the commits come the
lines of code, right after the step, and out of the subagents' logs the tokens, at night (section
3). A step without them counts all the same. The commit is on no branch and changes nothing in the worktree. Of the files
Git does not know it takes only source code up to 1 MB, never a key or a note.

## 3. The numbers

| Field on the ticket | What it is |
|---|---|
| Plan writing hours | from "started" or a decline to the hand-over |
| Plan review hours | from the hand-over to the verdict |
| Implementation hours, code review hours | the same two for the code |
| Plan review rounds, code review rounds | hand-overs, and verdicts without one |
| Test queue hours, test running hours | what the test runs waited, and what they ran |
| Tests by phase | the same two numbers per kind of test, and which tickets share them |
| Waiting for people hours | from the question to the answer |
| Waiting for people working hours | the part of that inside the asked person's own hours and outside their absences (`/availability`) |
| Lines of code changed | added and removed together, without tests |
| Tokens used | of all four kinds together, by the engineer, the expert, the security reviewer and the helpers they started |
| Engineer models, engineer reasoning effort | every one that built for it |
| Steps in order | what happened, one after the other, each with its length (below) |
| Measurement notes | over how many assignments, and what is missing |

**One rule for every hour:** in one assignment, two things of the same kind side by
side count once (for test runs and questions: once per agent). The assignments of
a ticket are added up, also when they ran side by side: two engineers who both
build from 10:00 to 12:00 are 4 hours.

- **The plan and the code have a clock each**, because building often starts while
  the plan is still in review. So the numbers need not add up to the time that
  passed, and one can be more than it.
- **A hand-over is one "ready" and one "received"**, in either order; the earlier
  one counts, and one of the two is enough. A second one of the same kind before a
  verdict is a new round.
- **An accepted plan starts the code when nobody has the code.** A "code started"
  recorded later takes its place.
- **What does not fit is left out and named**, never estimated: a verdict nobody
  recorded, a test run without an end, a clock that went back.
- **An empty field means "nobody recorded it"**, and the notes say for what. It is
  not 0. A test that did not have to wait is a real 0.00.

**Lines of code and tokens** are measured for every step from its start to its end; the line of
steps shows them there, and the notes hold what the two numbers are made of.

- **A ticket's lines are the difference between its first step and its last**, not the sum of its
  steps: what was written and taken out again is no change.
- **Only what the branch itself changed counts.** What came in by merging a long-lived branch
  or any other is taken out first. Lines that both had changed count as the branch's own.
- **Only files with the ending of source code count**: no lock file, no document, no picture, and
  nothing that `not_counted` names. Tests (`tests`) are counted apart and stand in the notes.
- **After the landing nothing is left to compare**, so a step recorded only then is "not
  known", and the ticket keeps the last numbers from before. What is changed later is added.
- **Tokens have four kinds**: new input, written to the cache, read from it, and output. Reading
  the cache is most of them and costs least, so the sum is a size and no price.
- **Each answer counts once**, in the step that ran when it began. What the engineer uses during a
  review stands beside the expert's, and what it uses while it writes tests goes to that. Tests
  belong to whoever recorded that they began, so a tester beside an engineer takes none of its
  tokens. A security reviewer's go to that review, and nobody else's do. The notes give the sum of each.
- **Nothing counts twice.** What falls into several assignments of one subagent is divided evenly
  among them, and an assignment's lines and tokens evenly among its tickets; the notes name the
  others. In the line of steps an assignment has its whole amounts.
- **A log that is gone is named in the notes** and never counts as 0.

**The steps in order** are worked out from the same records:

```
planning 15m - review 5m - implementation 2h - review 5m - feedback 1m - implementing changes 20m - review 5m - waiting for the e2e resource 30m - e2e 2h
```

- ` - ` parts what came one after the other, ` + ` joins two steps at the same time (the
  plan's review and the building). The parts of a step add up to its hour field.
- **Its tokens and lines stand behind its length**, once per step: `implementation 2h, 40M tokens,
  412 lines added, 95 removed`. A step that is still open has none yet.
- **What ran beside a step stands in its brackets**, each kind once with the time it
  covered there: `implementation 5h (in it: waiting for the e2e resource 30m, e2e 2h,
  lint 3m)`. So sixty checks in a day make one short part. A security review, tests that are being
  written and a wait for another agent stand there in the same way: `review 2h (in it: security review 40m)`.
- **A security review and the writing of tests are in no hour field and have no rounds**, so the hours of
  the plan and the code are the same with and without them.
- **Tests outside every step are parts of their own**, as in the example. Those that
  overlap are one part, from the first start to the last end, and a wait is named only
  while no test ran. More than eight such parts in a row become one: `tests and waiting
  7h (in it: ...)`.
- **"feedback"** is the time from a declined verdict to "code started" (or "plan
  started"). When nobody recorded that start, the line says `feedback and
  implementing changes 30m`, and the notes name it.
- **Time that no step covers is `not measured 40m`.** What is still open has no length,
  only its start: `review (open since 2027-01-11 10:20 UTC)`. So has a test run that
  never reported its end: `e2e (no end recorded)`.
- Lengths are rounded to the minute, and a shorter step is `<1m`. A wait or a gap of
  less than half a minute is not listed.
- **A question is `waiting for a person`** and never says who, because everybody who reads
  the tracker would see how fast a colleague answers. Who it was is in the database. One to an
  agent is `waiting for another agent`, and no hour field holds it.
- **The merge comes last, with its day only**: the tracker holds no time for it.
- **Several assignments have one line each**, with the assignment's name in front. A
  step that repeats is repeated; a long line is stored in pieces of up to 1,000
  characters, parted between two steps.
- It is worked out anew every night, so what was open yesterday has its length today.

**What the numbers do not say.** They are hours on the clock: nights, breaks and
queues are in them, and an engineer who waits for a test may be working on.
Waiting for people is time in which a question was open, not time in which work
stood still. The hours of a review or a test run that serves several tickets count whole on
each, so a column of hours must not be added up over tickets. Tokens of the session that gives out
the work are on no ticket. Tests on other machines (a
shared build machine, CI) are not in them.

## 4. Questions to people and to other agents

```bash
python3 "$STATISTICS" record question --in <folder> --person slack:UEXAMPLE99 --message slack:channel:CEXAMPLE1:1799665200.000100
python3 "$STATISTICS" record answer --question 17 --message slack:channel:CEXAMPLE1:1799681400.000200
python3 "$STATISTICS" record answer --question 17 --dropped      # it is no longer needed
python3 "$STATISTICS" record question --in <folder> --agent ben
python3 "$STATISTICS" record answer --question 18
```

An address is one of the chat-transport grammar with the message's own id at the
end (`/chat-transport`). **The wait runs from message to message**: where that id is
itself a time it is used, so recording late costs nothing; elsewhere the moment of
the command counts. Neither the question nor the answer is stored, only where
they are.

**A question to another agent is recorded only when the work stands still until the
answer.** Handing over to the expert is the review, and waiting for a test's place is
recorded by the queue. The name is that of the agent with a home on this host, and a helper
counts under the agent it works for. `--message` may be left out, for the answer too, when
they stand in no chat. An agent has no working hours, so the whole wait counts.

**A ticket that waits for another ticket** says so once, and nobody has to think of its end:

```bash
python3 "$STATISTICS" record waits-for 7B12 --in <folder>      # the tickets of this folder wait for 7B12
python3 "$STATISTICS" record wait-over 7B12 --in <folder>      # only where they can go on before 7B12 is finished
```

- **It ends when either of the two tickets is finished**, by the merge or by the status in the tracker, whichever is
  known first.
- **When the other ticket is dropped**, the nightly list names the wait to the agent that recorded it, with the
  command to run.
- **It is in no field of the ticket.** Only the page (section 8) shows it, as the reason why nothing happens there.
- **Refused**, with the reason: a ticket that waits for itself, two that would wait for each other, one that isn't in the
  tracker or came there within the last hour, one that is finished or dropped, and the same wait twice.

## 5. Tests

A script in which tests wait for a place reports each run by itself. It loads
`record_test.sh`, whose header is the full contract, and calls one function:

```bash
record_test() { :; }     # a machine without a fleet: nothing happens
record_test_file="$(sed -n 's/.*"fleet_checkout"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' \
  "${FLEET_HOST_CONFIG:-${HOME:-}/.config/agent-fleet/host.json}" 2>/dev/null || :)/.claude/skills/process-statistics/record_test.sh"
if [ -f "$record_test_file" ]; then . "$record_test_file"; fi
```

```bash
trap 'record_test ended' EXIT
record_test joined "$@"          # before it waits; "$@" is the command it will run
record_test started              # the moment it has its place
result=0; "$@" || result=$?      # the check itself
record_test result "$result"     # right after it: 0 is green
record_test gave-up              # instead: where it says that nothing ran
```

- **Every script a check waits in makes the calls**, one inside the other as they
  are. The first one owns the run and records its start in the queue and its end;
  the ones further in only say "started", and the last start counts.
- **The result is said right after the check, and never in the trap**: there a check that
  somebody stopped reads as 0 and would count as green. A run whose script said none has no
  result, which is neither green nor red. Only the script that owns the run says it for the
  run; one further in may make the same call, and it changes nothing. A script with several
  checks says one number, after the last. 129, 130 and 143 are no result either: a check that
  was told to stop ends with them. 75 is saved and counts as no result too: a script ends with
  it to say that nothing ran.
- **One `EXIT` trap.** A second `trap ... EXIT` replaces the first. In a script that
  has one, the call goes into it, **before** the place is given back and before the
  script removes what names it as the holder. While it records, its process is still
  there, and a queue that looks at processes too would start the wrong check.
- **`ended` is the last thing in the cleanup that may take time.** From it on the script and
  whatever it starts ignore HUP, INT and TERM, or a run whose service is stopped would have no end.
- **Several checks one after the other under one place** are one run, and its last start
  counts: the time of the earlier ones is saved as waiting. Such a script gives each
  check a place of its own, or calls `started` only for the first.
- **A lock whose folder was changed records nothing**: the tests of a lock run with a
  folder of their own, inside a real run whose start they would move. The script
  asks for that before it calls `started`: `[ -n "${MY_LOCK_DIR:-}" ] || record_test
  started`.
- **A test of such a script sets `PROCESS_STATISTICS_OFF=1`.**
- **A running script is never edited in place**, because bash reads it from its file
  while it runs. Write the new one beside it and `mv` it over the old one.
- **The kind of test** is the first pattern of `test_phases` (`config.json`) found
  in the command. The command itself is not stored, only a fingerprint of it, which says
  whether two runs ran the same one.
- **Which assignment a run tests** is the worktree it was started in, or for `env -C
  <folder> <command>` that folder. A run started elsewhere has none and is on no
  ticket. Neither has one in a folder whose line names other tickets than were recorded
  for it, until a command by hand has moved them.

## 6. The nightly run

One scheduled task (`/scheduled-tasks`) of ONE agent, which also looks after the
backup and the list:

```bash
python3 "$STATISTICS" fill            # what it would write in the tracker; writes nothing there
python3 "$STATISTICS" fill --apply
python3 "${CLAUDE_SKILL_DIR}/database_container.py" check     # only where the numbers are in that server
```

The agent reports what `check` finds: the server installs its security updates by itself, and nobody
else would notice that they have stopped (`technical/database-container.md`, section 4). `fill` does this:

1. **It checks the database** with the database's own check. When that fails it stops, and
   every good copy stays as it is. Then it brings in the steps, test runs and looks at a machine
   that waited while the database was away. One that cannot be taken is named every night, until
   somebody has looked at its file.
2. **It copies every ticket** from the tracker, all or nothing. The tracker stays the
   original: these fields are only ever read. A field `config.json` no longer finds
   keeps its last values and is listed. With them it copies what only a page shows (section 8).
3. **It backs up** the database, as `backup` does every hour (below).
4. **It counts** the lines that are still missing, while the folder is there, and the
   tokens. A finished assignment is read once more, and after that only together with a later
   one of the same subagent.
5. **It writes the seventeen fields**, only on tickets recorded from their start, and only
   what differs; it names the tickets that have records and no numbers. **Never an empty
   value over a value, never a smaller number over a larger one, never a model or a kind
   of test less**: such a ticket is left alone whole, and listed. "Steps in order" and the
   notes are texts that change with the rest and only must not become empty, and so are
   lines and tokens: code is taken out again, and tokens are divided with a later ticket.
   When it is
   right, because a step was withdrawn or a `tickets:` line corrected, `fill --apply
   --accept-smaller 7F3 7B12` lets those tickets through.
6. **It prints what looks forgotten**, one `FORGOTTEN <agent>: ...` line each: steps,
   security reviews, the writing of tests and questions open longer than `report_after_days`, new
   work whose folder doesn't say its ticket or `none`, tickets recorded from their start that were merged with no
   accepted code, each agent's hours of these days in folders whose ticket nobody has said, and tickets
   that are live though their status does not say so. Work from before is not on it. The agent sends each line to the agent it names.

**The backup**: `process_statistics.py backup` checks the database and copies all of it into one
SQLite file, whatever the database is: `state/process-statistics/2027-01-11T09.sqlite3`, named by
its hour in UTC, in the home of the agent that looks after the nightly run. A timer runs it every
hour (`installation/INSTRUCTION.md`, section 5).

- **What stays:** the newest 24, and the first one of each of the newest 14 days. An older one is
  deleted when a new one is there, and no other file in that folder is touched.
- **When the timer has stopped**, the nightly run lists `the hourly backup has stopped` once the
  newest copy is three hours old.
- **They lie on the same disk as the database**, so they help against a mistake and a broken
  database, not against a broken disk.
- **Room:** every test run takes about 240 bytes, and so does every stretch of a subagent's work where
  the hourly copy runs (section 8; measured 2026-12-29). An install with 5,000 of each a day would have 900 MB a
  copy after a year and 33 GB for all of them. Nothing is thinned out, so look at the folder's size now and then.

**What nobody notices:** a question nobody recorded, a step recorded late, and a
merged ticket whose merge date is empty.

`show 7F3` prints one ticket's numbers and steps, without the tracker. No command
prints the wording of a request, which is the one field that holds a person's own
words.

**Restoring**: `create --from <a backup>` moves aside whichever of the old file, its
`-wal` and its `-shm` are there, then puts the copy in place. Never copy a backup over the file by
hand: SQLite would mix the old `-wal` into it. In MySQL the rows that are there go into such a
file first, and the backup's take their place. After it, run `fill` without `--apply`
and read what it leaves alone.

## 7. The machines

Where `config.json` names `machines`, a timer runs `process_statistics.py measure` every 5 minutes. It
looks at all of them at the same time and saves one row for each in `machine_measurements`, with
the time of the look in UTC. This host is read directly, every other one through ssh. Nothing is
installed or written there.

| | Linux | macOS |
|---|---|---|
| Processor | every kind of time in `/proc/stat` but idle and waiting for a disk, over all cores. Time the host took from a virtual machine ("steal") counts as busy | user, system and nice time of the kernel's own counters, over all cores |
| Memory used | `MemTotal` minus `MemAvailable` | anonymous minus purgeable, plus wired, plus what the compressor occupies. Every page that caches a file counts as free, and pressure doesn't show |
| Storage used | size of the disk minus what a program could still write | the same for the whole APFS container, which all volumes share: more than `df` calls used, which is one volume |

- **No percent is stored.** `machines.machine_use(rows, start, seconds_per_point)` makes the points of a
  graph out of the rows of `store.measurements(start, end)`, for any length of time and any step.
- **The processor's percent is the average since the look before**, normally of 5 minutes. After a
  restart it counts from the start of the machine. There is none at the first look, over more than 11
  minutes, and over less than one.
- **A machine that did not answer has a row** with the reason (`unreachable`, `timed_out`,
  `unreadable_answer`) and no numbers. When nobody looked there is no row. Both are a gap in a graph,
  never a 0. A Mac that sleeps does not answer.
- **A virtual machine shows what it was given**, not the computer below it.
- **While the database is away** the rows wait in files, as steps do (section 1).
- **When the timer has stopped**, `installation/check` is not green after 11 minutes, and the nightly
  run lists `measuring the machines has stopped`. It also lists each machine that has no numbers of
  the last day.
- **Room and time:** 14 MB a year for each machine, in every backup too, and nothing is thinned out.
  The points of two machines take 2 seconds for a whole year and a tenth of one for 30 days (SQLite,
  measured 2026-12-29 with invented rows).
- **From MySQL a backup takes every row through this program**: for each year of two machines about
  5 seconds and 0.4 GB of memory, for five years 27 seconds and 2.2 GB, and the server's own time on
  top (measured 2026-12-29 between two SQLite files).

`measure --dry-run` prints what it sees and saves nothing.

## 8. The page

An install can have a page in the browser that shows its statistics over any days, with the tickets behind each number
and the history of a ticket. `dashboard.py` serves it from inside the container of the MySQL server, and
`technical/database-container.md` and `technical/dashboard.md` say how it is set up, who gets in and what keeps it
closed. It only reads: nothing is recorded, changed or decided on it. What such a page needs besides the
numbers of the tickets is copied by `fill`, with and without `--apply`, and a timer runs `fill`
every hour. No agent has a part in that run, so it costs no tokens, and nothing of this goes to the tracker.

| Stored in | What | Where it comes from |
|---|---|---|
| `tickets` | when it was asked for, the first paragraph of its page, who found a bug, when it was live | the tracker, and for the last one the rule below |
| `landed_lines` | the lines each commit on the main branch added and removed, by kind of file, with its agent, its tickets and the work it was made in | Git |
| `releases` | every green deploy of the server; every version in the stores | GitHub Actions; `record release` |
| `working_times` | when each subagent worked, for which folder, and in which agent's home its log lies | the subagents' logs |
| `errands` | the lines of folders without a ticket, beside the errands that agents recorded themselves | the line `errand:` of their `workspace.md` |
| `account_switches`, `standstills` | when an agent got another account, and when one was used up until the agent went on | the ledger `/agent-revive` names; the agents' own logs |
| `questions` | the ones nobody recorded: a row of an agent's `blockers.md` that names one ticket and one person or agent | those files |
| `folder_tickets` | the tickets of folders in which no step was recorded for one | the line `tickets:` of their `workspace.md`, or a list somebody fills in |
| `ticket_statuses` | since when a ticket has its status: a row each time the copy finds another one than before | the tracker |
| `copies` | up to when each of these tables is complete | the copy itself, last of all |

- **A source that does not answer is named and keeps its last values**, and the others go on. Its time in
  `copies` stays too, so a page can say from when a number is, and never shows a 0 that is none.
- **Work is what a log shows:** an agent worked while no more than 5 minutes passed between two lines
  of its log. A minute belongs to the folder it named last. The hours of the agent that gives out the work are in no log
  of a subagent, so they are not there.
- **A ticket is live** with the first release that holds its last commit with implementation: with the server's
  when it changed nothing but the server, otherwise with the stores', and only when that release has the
  ticket's own version. A note or a test after the release moves no day, and only a ticket without any implementation goes by
  its last commit. Without a commit the day of the merge decides, then the only release of its version. When nobody can
  know the day, there is none.
- **A question from `blockers.md`** begins when the copy first saw its row, or when its message was sent
  if that was since the last copy and at most an hour ago, and ends when the row is gone. So it is right to the hour. What somebody
  recorded counts more. Such a question is in no field of a ticket.

```bash
python3 "$STATISTICS" record release 1.2.0 --live-at 2027-01-28 --commit v1.2.0 --link <address>
python3 "$STATISTICS" record folder-tickets --from <file> --dry-run      # then without --dry-run
```

**`record release`** says since when a version is in the stores, a day or a time with its zone; nothing else can
know it. The same version once more corrects it.

**`record folder-tickets`** is for work from before anybody wrote `tickets:` into its folder. The file is
`{"ada/dark-mode": ["7F3"], "ada/tidy-up": []}`; `[]` means for no ticket, on purpose. It is saved as a whole
or, with one mistake in it, not at all. It takes the name of a deleted folder too, and prints those, because a typing
mistake looks the same. Such a folder has its hours only when its name was saved before the first copy
(`installation/INSTRUCTION.md` section 7). Only a page uses it: a ticket's fields in the tracker keep counting
only what was recorded from its start.

**The page has no way to the database.** Where its folder is there, `<the id>.page` beside the database, each
backup also puts a copy of itself into it (`statistics.sqlite3`), and `page-settings --give` puts what a page cannot see for itself
beside it (`settings.json`): the agents, the people, the time zone and the block `page` of `config.json`, which also says who may open
the page. `installation/check` and the nightly run say when the hourly copy has stopped, when the page's
numbers are older than three hours, and `check` also when its settings are no longer this install's.

---

## Install

**Asks for:** nothing a person must supply beyond the task tracker. It needs
`task-tracker` with a Notion tracker (its database id names this one), and
`availability` for the hours of the people asked. The install decides which agent
runs it at night, which patterns name its kinds of tests, and which fields of its own
tracker are copied beside the ones `task-tracker` maps.

**Writes:** `config.json`; `statistics_fields` in the `config.json` of `task-tracker`,
whose `setup` then adds the seventeen fields in Notion; the database,
`process-statistics/<the tracker's database id>.sqlite3` in the claims directory
(folder mode 700, file mode 600); beside it, only while something waits, the folder
`<the id>.waiting`, and only where the numbers are in MySQL, `<the id>.database.json`, which
says so; one scheduled task; on Linux one timer of the user's systemd for the hourly backup; where
machines are measured, one more timer, or on macOS one LaunchAgent; where a page is wanted, one more timer,
the folder `<the id>.page`, with a copy of the numbers, and one program in the container of the MySQL server.

**Steps:** `installation/INSTRUCTION.md`; no step is per agent.
`installation/check` judges `config.json` and the database, and says which database is in use
and how much waits for it. Where machines are measured, it also judges how old the newest look is, and
where a page is, how old its numbers are.

**SQLite or MySQL:** SQLite is what `create` makes, and it needs nothing else. `move` takes all
numbers into a MySQL server on the same host and back, whenever the install likes
(`installation/INSTRUCTION.md`, section 3). `technical/database-container.md` sets up such a
server in an Incus container.

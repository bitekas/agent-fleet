---
name: availability
version: 1
description: >
  Whether a person is at work right now, and until when, answered by one
  script so no agent does time-zone arithmetic by hand: each person's own
  stated hours (or the install's default hours while they have stated none),
  dated absences kept by one writer agent, and the offline marks any agent
  sets on a person who did not answer. Its formats, every mode and line of
  availability.py, the writer's duty, and the traps. Load before asking
  whether a person is working, before pinging or waiting on a person by
  their hours, before setting or clearing an offline mark, and before
  recording an absence or a person's stated hours.
requires_install: true
---

# availability

One script, `availability.py` beside this file, answers *is this person working
now, and until when?* for every agent, from three sources: the hours table, the
absences file and the offline marks. **Never work out a person's local time by
hand**: ask the script. Which agent writes what, and what an agent does with
the answer (wait, hold, can, remind), is the agent's charter and the install's
rules, never this file.

---

## 1. The three sources

The install's `config.json` (`fleet where availability config.json`) names
them; `config.example.json` beside this file says what each key is.

### The hours table (`hours.file`)

A Markdown file. The script reads **the first table outside a code block whose
header is exactly** `| Person | Chat ids | Time zone | Days | Hours |`; the table
runs to the first blank line, and every other line of the file is prose for
people. `working-hours.example.md` beside this file is the format, with the
grammar of each column under the table: a time zone is an IANA zone, days are a
range (`mon-fri`; `sun-thu` wraps the week) or a comma list, and hours are local
wall-clock ranges `HH:MM-HH:MM`, comma-separated.

- **A row is what that person stated about themselves.** An agent never infers,
  guesses or assigns one: a person who has stated nothing has no row.
- A range whose end is before its start runs past midnight and belongs to the
  day it starts.
- `24:00` is allowed only as an end, and means the midnight that closes the day.
  A range whose end equals its start is refused: it reads as both an empty range
  and a whole day.
- **Ranges that touch, within a day or across midnight, are one span.** So
  `mon-sun` with `00:00-24:00` is a person whose hours never end, the general
  case of someone who wants to be reachable at any hour. No name is special.

### The default hours (`default_hours`)

A person with no row works `default_hours` (`time_zone`, `days`, `hours`, in the
table's grammar) **in every respect**: `check`, the mark, its `ends`. Their own
row replaces it the moment it is written, with nothing to migrate: marks and
absences are keyed by the person (below), not by their hours. **Every line the
script prints about such a person ends ` [default hours]`**, which is how a
caller tells that the hours it was given are the install's and not the person's.

### The absences file (`absences.file`)

JSON, machine-facing, every time ISO 8601 UTC. `absences.example.json` beside
this file is the format. Each entry: `id` (the person's key, then the local
start date, with `-2`, `-3` on a clash), `person`, `kind` (`vacation`, `sick`,
`holiday`, `time-off`, `other`), `from`, `until` (exclusive; `null` is
open-ended), `source` (the address of the message that reported it), `note`,
`from_as_typed` and `until_as_typed` (the add's `--from` and `--until` exactly
as given, which no later write changes),
`ended_by` (the address of every message that ended or corrected it, in order),
and `removed_at` and `removed_by` (set when it was removed: a removed entry stays
as a tombstone that `check` and `list` ignore). **Only `availability.py` writes
it, and only when the caller is the agent named in `absences.writer`**; every
other agent reads it.

### Offline marks (`<claims_dir>/presence/<key>.json`)

Any agent writes them, through the script only. `claims_dir` is the host-wide
claims directory in the host settings (`/chat-transport`, the claims directory),
and the script resolves it through chat-transport's `claim.py`, so the marks and
the claims are always in one directory; `presence/` is created mode 700 by the
first `presence set`. A mark:

```json
{"person": "Ada Example", "since": "2026-12-18T15:00Z", "set_by": "scout",
 "question": "slack:channel:C0EXAMPLE01:1767000000.000100", "ends": "2026-12-18T16:30Z"}
```

**It lives until any agent clears it, or until `ends`.** `ends` is the `until`
that `check` printed as WORKING at the moment the mark was set: the end of the
person's working span, or the start of their next absence. For a person whose
hours never end that is `open`, so `ends` is `null` and the mark lasts until it
is cleared, or until their hours (row or default) gain an end. `check` ignores a
mark past `ends`, or a `null` one whose person's hours now end, and the next
presence write (for any person) deletes it, so the person's next working day
starts unmarked. **A
second `set` while a mark stands keeps the first**, so `set_by` stays the agent
that set it.

**A person's keys.** A name's key is the name casefolded, with every run of
characters that are not letters or digits made one hyphen (`Ada Example` is
`ada-example`); a name matches a row when their keys are equal. A chat id's key
is the chat id lowercased with its `:` made `.` (`slack:UEXAMPLEADA` is
`slack.uexampleada`): a chat id is one person whatever its case, and no two
keys differ only in case, since a key names a file and macOS ignores case in
file names. A person with a row has their name's key and one key per
chat id in the row; a person on the default hours has the key of the name or
chat id they were looked up by. Marks and absences are written under the first
key, which names the mark file and starts every absence id, and found under any
of them, so a row that lists a chat id takes over the marks and absences
recorded under that chat id.

---

## 2. The script

```bash
python3 "${CLAUDE_SKILL_DIR}/availability.py" check "Ada Example"
```

**Every line goes to stdout; the exit code says which kind it is.**

| Invocation | Exit and line |
|---|---|
| `check <person> [--at <ISO with zone>]` | `0 WORKING <person> until <ISO-UTC>\|open`; `1 OFF <person> until <ISO-UTC>\|unknown (<why>)`, where `<why>` is `outside hours`, `absence <id> <kind>`, or `marked offline since <ISO-UTC>, set by <agent>` |
| `worked <person> --from <ISO with zone> --until <ISO with zone>` | `0`, one `WORKED <ISO-UTC> until <ISO-UTC>` line per part of that time inside their hours and outside every absence, by their hours as they stand now; `NONE` when there is none. Offline marks do not count. `3` when `--from` is more than 30 days ago: absences that ended before then have left the file |
| `validate` | `0 VALID`, or `3`, one `NO VERDICT: <finding>` line per finding |
| `absence add <person> --from <d> --until <d>\|open --kind <kind> --source <address> [--note <text>]` | `0 ADDED <entry json>`; `0 UNCHANGED <id>` when an absence of this person from the same `--source` with the same `--from`, `--until` and `--kind` as typed is in the file, live, ended or removed (a replay) |
| `absence end <id> --at <d>\|now --source <address>` | `0 ENDED <entry json>` (its `until` set to `--at`, the source added to `ended_by`); `0 UNCHANGED <id>` when that source already ended it (a replay keeps the end in force); `2 refusing` when it was removed |
| `absence remove <id> --source <address>` | `0 REMOVED <entry json>` (the tombstone); `0 UNCHANGED <id>` when it is already removed |
| `absence list [<person>]` | `0`, one `ABSENCE <id> <kind> <person> from <local ISO> until <local ISO>\|open (<time zone>) source: <address>[ note: <text>]` line per current or future entry, in the person's own zone; `NONE` when there are none. Without `<person>`, an entry it cannot read or place adds a `NO VERDICT: <finding>` line after the others, and the exit is `3`: the list is incomplete |
| `presence set <person> --question <address>` | `0 MARKED <mark json>`; `0 UNCHANGED <person>` when a live mark stands; `0 SKIPPED <person>: outside their hours`; `0 SKIPPED <person>: absence <id> <kind>` |
| `presence clear <person> --source <address>` | `0 CLEARED <mark json>`; `0 UNCHANGED <person>` when there is no live mark |

Every mode also has `2 refusing: <why>` (nothing was written) and
`3 NO VERDICT: <why>` (a file missing, unreadable or malformed, the claims
directory missing, a lock held past 30 seconds, or the script itself failing).
**A defect blocks only what it could concern.** A row that does not parse is a
3 for a name with its Person's key and for each whole id in its Chat ids cell, and a
malformed absence entry for the person it names; every other person still gets
an answer. A row or entry that names nobody readable, an unreadable file, a
missing table or header, and a bad config are a 3 for everyone. `absence add`,
`end` and `remove` work beside a malformed entry they do not touch and keep it
exactly as it is; `absence remove <id>` on a malformed entry deletes it, which is
the writer's repair.
Every line about a person on the default hours ends ` [default hours]`.

- **`<person>`** is a name or a chat id; **pass the chat id whenever you have
  it.** A value holding `:` is a chat id (`<transport>:<user id>`), matched
  exactly against every row's `Chat ids`. Anything else is a name, matched by
  key. Either, matching no row, is a person on the default hours, keyed by what
  was given. A user id typed without its transport (`U0ABC` for `slack:U0ABC`) is
  no verdict (exit 3) naming the chat id to pass, when a row's `Chat ids` holds
  it in any case or, matching no row, it has the user-id shape of a transport
  the install enables. A name matching two rows, or a chat id in two rows, is refused
  (`validate` lists both rows). **Quote a name with a space**: an unquoted second word is refused
  as an extra argument rather than read as a different person.
- **`<d>`** is `YYYY-MM-DD` (the whole day in the person's zone: on `--from` and
  `--at` its start, on `--until` the LAST day off, inclusive), `YYYY-MM-DDTHH:MM`
  (a time on the person's own clock), or ISO 8601 with a zone.
- **`<address>`** is an address in the chat-transport grammar (`/chat-transport`,
  "Address grammar"), checked for its shape. **Every absence write is keyed by
  its `--source`**, the post that asked for it: `add` stores it as `source`,
  `end` in `ended_by`, `remove` as `removed_by`, and the same write from the
  same source again changes nothing. `--source` on `presence clear` is checked
  and not stored.
- **`--at`** judges another instant, for `check` only. A write is always judged
  at the real clock.
- **The caller's name** (the writer check, `set_by`) is its home directory's
  name, the parent of `CLAUDE_CONFIG_DIR` (`/agent` section 3).

### How a verdict is reached

In this order, the first that applies:

1. **Absent**: inside an absence (`from` <= now < `until`). OFF.
2. **Outside hours**: not inside a span. OFF.
3. **Marked**: a mark set at or before now and not past its `ends` (a `null`
   one only while the person's hours never end). OFF, and its `until` is the
   mark's `ends` (`unknown` for `null`).
4. Otherwise WORKING, `until` the end of the current span or the start of the
   next absence, whichever is first; `open` when neither comes within the
   search.

A mark can only turn a WORKING into an OFF, so it never makes a person reachable
outside the hours their row states, even a row written after the mark.

**OFF's `until`** (absent or outside hours) is the first minute inside the
person's hours and outside every absence. **Every search runs 366 days ahead**;
none found prints `unknown`.

**How wall-clock hours become instants.** Each range on each working day starts
at the first instant the person's clock reads its start, and ends at the first
instant it reads its end. When clocks go back, a time that shows twice means its
first showing; when they go forward, a time that never shows means the moment
the clock jumps past it, so a range wholly inside the skipped hour is empty that
night.

---

## 3. The writer's duty

How the agent named in `absences.writer` keeps the two files true. Which agent
that is, and when it runs, is that agent's charter.

**Only the writer's bot is in the announcements channel** (`announcements.address`),
so no other agent wakes on its posts. For each post there:

- **A clear absence** becomes `absence add`, then one line in the post's thread:
  `Recorded: <person> off <first day> to <last day>, <their city> time (<kind>)`.
  An absence with no stated end is recorded `--until open`.
- **A return, a change or a cancellation** becomes `absence end` or `absence
  remove`.
- **A person stating their own time zone, days and hours** becomes that person's
  row, added or replaced (a knowledge-base commit, `/knowledge-base`), and a line
  in the thread repeating the row. **Run
  `validate` after every edit of the hours table**, before committing it: a row
  that does not parse answers `NO VERDICT` for that person, at every hour, until
  it is fixed, and only `validate` lists it.
- **A statement about someone else's hours** is not recorded.
- **An ambiguous post** (which day, how long, whose absence) gets one question in
  the thread (`/talking-to-humans`), and nothing is recorded until it is
  answered.
- **Anything else** is ignored.

An absence another agent hears about elsewhere is sent to the writer as that
message's address; the writer records it with that address as `--source`. **At
session start the writer reads the channel back over its own downtime**: every
add is keyed by its post, its person and its own `--from`, `--until` and
`--kind` exactly as typed, so an add recorded before answers `UNCHANGED`,
whatever happened to the entry or the person's time zone since, and the read-back is safe to repeat, in any order, for as long as the
entry is in the file: an open or future one always, an ended one until 30 days
after its end, a removed one until 30 days after its removal. One post may
announce several absences, of several people or of one. **A post edited to new
dates or a new kind is recorded as `absence remove <old id> --source <post>`,
then `absence add` of the new dates with the same `--source`**; the old id is
the `absence list <person>` line whose `source:` is that post. The edited add
is a new absence, and the old one stays until it is removed. An edit back to
values the post had before answers `UNCHANGED` against that removed entry,
because it cannot be told from a replay; ask in the thread for the dates to be
posted again as a new message, and record that one. **Give a post's dates the
same way every time**: `--from` and `--until` as the post states them, a date as
`YYYY-MM-DD` and a time only when the post gives one, because `2027-02-08` and
`2027-02-08T00:00` are two different adds. Public
holidays count when they are announced there; there is no per-person holiday
calendar.

---

## 4. Traps

- **Time-zone arithmetic by hand.** An offset worked out today and applied to a
  date across a daylight-saving change is an hour wrong, twice a year, in each
  hemisphere at a different time: a person reminded at 8 am who said 9, or a
  task canned while they are at their desk. Every instant comes from the script,
  which takes each boundary from the tz database on its own date.
- **A stale absences file costs one can, never a lost answer.** With the writer
  down, a person back early still reads as absent and a task waiting on them is
  put away; their answer, whenever it comes, still restores it. So a wrong OFF
  is cheap and the writer's read-back at session start repairs the file; nothing
  else needs to chase it.
- **Before a person has a row, their name and their chat id are two people.**
  A mark set through one is not seen through the other, and a chat display name
  need not equal anyone's Person cell. So every agent, the writer included,
  passes the person's chat id whenever it has one; the row the person states
  later lists it, and everything recorded under it carries over.
- **Exit 1 with no `OFF` line is a crash: read it as 3.** Python exits 1 on an
  error it was not given a chance to catch (a copy of the script that does not
  parse), and an OFF read from a crash cans a task on a person who is at work.
  Every error the script does catch is already a 3.
- **A `NO VERDICT` says nothing about the person.** It is neither OFF nor
  WORKING; fix what it names (`validate` lists every finding at once).
- **Renaming a person's row re-keys them.** Their marks and absences stay under
  the old name's key, and their new name starts with neither: record the
  absences again under the new name, and let the old ones lapse.
- **The table's header is load-bearing.** A reworded header, or the table moved
  into a code block (a fence, or four spaces of indent), reads as no table at all, and every `check` returns 3 until
  it is restored: loud on purpose, because a silently skipped table would put
  everyone on the default hours.
- **Write the absences file only through the script.** Every write holds an
  exclusive lock on `<file>.lock` for its whole read-modify-write and replaces
  the file whole; a hand edit racing it is lost, and a hand edit in another
  format makes every `check` a 3.
- **The marks share the claims directory with the claim helper.** Its prune
  deletes only regular files at the directory's top level whose names are claim
  names, so `presence/` is never touched by it; a mark written anywhere else
  there would be outside both tools' rules.

---

## Install

**Asks for:** where the hours table lives (an absolute path; an install keeps it
in its knowledge base), where the absences file lives (an absolute path under the
writer agent's home, in its state directory) and which agent writes it, the
default hours (time zone, days, hours) that stand in for a person with no row,
and the address of the channel where people announce absences.

**Writes:** `config.json`; at `hours.file`, the hours table with its header and
no rows; at `absences.file`, an absences file holding no entries; in the install
manifest, `house_rules.blocker_chase` opened to every day, `00:00` to `23:59`,
because with this skill each person's own hours are the only limit on the
blockers reminder (`/agent` section 6). `installation/check` names any of the
three keys left narrower.

**Steps:** `installation/INSTRUCTION.md`; no step is per agent.
`installation/check` runs `availability.py validate` and reads the window. An
install may also write a CONTEXT.md naming the channel and the writer for
people.

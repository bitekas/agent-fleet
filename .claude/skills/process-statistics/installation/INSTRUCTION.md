# Installing `process-statistics`

One install per project: every step is install-wide, and no step is per agent. When it
is done, `installation/check` exits `0`.

**Two directories.** `CLAUDE_SKILL_DIR` is this skill's directory, which a `SKILL.md`
load substitutes and this file does not; `CTX` is its install context, which holds
`config.json`. Set both, in the install repository:

```bash
CLAUDE_SKILL_DIR=<the directory holding this skill's SKILL.md>
CTX=$(fleet where process-statistics)
mkdir -p "$CTX"
test -e "$CTX/config.json" || install -m 644 "$CLAUDE_SKILL_DIR/config.example.json" "$CTX/config.json"
```

**Dependencies:** `task-tracker`, installed and with a Notion tracker (any other kind
has no database id to name this database by, and `create` says so and stops), and
`availability`, without which the working hours of a wait stay empty.

## 1. config.json

- `report_after_days`: how long a step or a question may be open before the nightly
  list names it.
- `copied_fields`: what the tracker calls four fields that `task-tracker` does not map:
  `blocked` (the person it waits on), `rank` (its place in the release's order),
  `readiness` (how near it is to shipping) and `product_roadmap` (a link to its roadmap
  entry, of which the title is stored). `null` for one the tracker does not have;
  leave the block out when it has none of them.
- `lines_of_code`: `long_lived_branches` are the branches work is cut from or lands on. Each
  step saves which commit the folder has in common with the nearest of them, and nobody
  can find that out once the work has landed. `tests` and `not_counted` are regular
  expressions searched in a file's path: tests are counted apart, and generated code not at
  all (files without the ending of source code never count). Leave the block out and no lines
  are counted. It needs Git 2.43 or newer: with an older one the lines of a branch that merged
  another are not known, and the notes on the ticket name it.
- `test_phases`: the kinds of tests, in the order they are tried. `pattern` is a regular
  expression searched in the command a queue script was given, `phase` the name on the
  ticket. A command no pattern fits is `other`.

## 2. The fields in Notion

Put the block `statistics_fields` into the `config.json` of `task-tracker` (its
`config.example.json` has it), show a person the seventeen names, and after their yes let
that skill create them:

```bash
python3 "$(dirname "$CLAUDE_SKILL_DIR")/task-tracker/task_tracker.py" setup --database "<the database's address>"
```

It prints what it would add and writes nothing; `--apply` adds the fields and reads them
back. No field that is there is changed. Notion keeps the description each field is
created with.

## 3. The database

```bash
python3 "$CLAUDE_SKILL_DIR/process_statistics.py" create
"$CLAUDE_SKILL_DIR/installation/check"
```

`create` refuses when there is one already. No recorded step ever makes one on the way.

**It is SQLite, and that needs nothing else.** The numbers can also be in a MySQL 8.4 server on
the same host, reached through its socket:

```bash
sudo apt-get install python3-pymysql      # the driver, for the python3 every agent runs
python3 "$CLAUDE_SKILL_DIR/process_statistics.py" move --to mysql --connection <file>
python3 "$CLAUDE_SKILL_DIR/process_statistics.py" move --to sqlite
```

- The file holds `{"kind": "mysql", "socket": "/...", "user": "..."}` and nothing else: no host, no
  port and no password. The server lets that user in by the socket alone and gives it every right on
  databases whose names begin with `process_statistics`.
- `move` copies every row with its number, reads all of them back and compares, and only then
  switches. Commands of other agents wait meanwhile, some tenths of a second, and go on in the new
  database. What was there before is kept in a file beside it, whose path it prints.
- Which one is in use stands beside the data, so all agents switch at once. **Each of them must
  already run a version of this skill that knows `move`**, and before an older version runs here again,
  move back to SQLite: an older one says that there is no database, and its steps are not kept.
- While the server is away, steps and test runs wait in files (`SKILL.md` section 1).
- `technical/database-container.md` sets up such a server in an Incus container of its own, and
  writes the file for `--connection`.

## 4. The scripts in which tests wait

Add the calls of `SKILL.md` section 5 to every script in which a check waits for a
place, the outermost and the innermost. Prove each one: run a small check through it,
stop a second one while it waits, and look at both with

```bash
python3 "$CLAUDE_SKILL_DIR/process_statistics.py" show <the ticket of the worktree>
```

The first has a queue time and a running time, the second a queue time only.

## 5. The nightly run

Choose the agent. Run `fill` by hand first, read every line, then `fill --apply`, then
`fill --apply` once more: the second run writes nothing. Then schedule it in that
agent's scheduler (`/scheduled-tasks`), at a quiet hour, with the instruction to send each
`FORGOTTEN` line to the agent it names and to report a run that did not exit `0` or that lists
`the hourly backup has stopped`. Where the numbers are in the server of
`technical/database-container.md`, the same task runs `database_container.py check` and reports what
it finds.

**The hourly backup**, on Linux, as the user the agents run as. The copies go to the home of the
agent just chosen:

```bash
export XDG_RUNTIME_DIR=/run/user/$(id -u)
UNITS="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$UNITS"
for unit in service timer; do
  sed -e "s|<agent-home>|<that agent's home>|" -e "s|<fleet>|${CLAUDE_SKILL_DIR%/.claude/skills/process-statistics}|" \
      "$CLAUDE_SKILL_DIR/installation/process-statistics-backup.$unit.example" > "$UNITS/process-statistics-backup.$unit"
done
systemctl --user daemon-reload
systemctl --user start process-statistics-backup.service       # one now; it must not fail
journalctl --user -u process-statistics-backup.service -n 3    # "BACKED UP to <that home>/state/..."
systemctl --user enable --now process-statistics-backup.timer
```

It runs with nobody logged in, because the user's services linger (`SETUP.md`). An install that
wants no hourly backup leaves this out, and on macOS there is none: the nightly run makes one copy
then. To take the timer away, `systemctl --user disable --now process-statistics-backup.timer` and
delete both files; as long as the timer's file is there, the nightly run looks for its copies.

## 6. Tell the agents

List the skill in the manifest and link it to each agent (`fleet skills`, `fleet link
<agent-name>`). The `agent`, `worktree-workflow` and `definition-of-done` skills say what to
record where the install lists this one. A charter copied from a template before that has
to gain the lines about recording a hand-over and a verdict.

**To take the skill out again**, take it out of the manifest, stop the nightly run and the timer
of the hourly backup (section 5), and move the database, `process-statistics/<the tracker's
database id>.sqlite3` in the claims directory, somewhere else with its `-wal` and `-shm`; from
MySQL, `move --to sqlite` first. As long as it is there, steps and test runs go on being saved, also
without the `config.json`.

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
`availability`, without which the working hours of a wait stay empty, and nobody can record the line
of an errand, because it is compared with the names in that skill's table first.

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
- `machines`: the machines whose processor, memory and storage are measured (section 6). Leave
  the list out and none is.
- `finder_of_a_bug`, `landed_work`, `server_releases` and `page` are for a page of the statistics
  alone (section 7). Leave out the ones that nothing here can fill.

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
`the hourly backup has stopped`, `measuring the machines has stopped`, a machine that `has no
numbers of the last day`, `the hourly copy has stopped`, `the page got its last numbers`, `the page has no numbers` or a table that `is not
complete`. Where the numbers are in the server of `technical/database-container.md`,
the same task runs `database_container.py check` and reports what it finds.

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

## 6. The machines

Only where the install wants to see how busy its machines are. `SKILL.md` section 7 says what is
measured. Each machine is one entry of `machines` in `config.json`:

- `name`: what people read on the graph, so a name for people and no host name. Another name
  begins another line of the graph.
- `storage_path`: a folder on the disk that is meant. For the one the work is on, that is the folder of
  the homes: `/home/` on Linux, `/Users/` on macOS.
- `ssh`: the target `ssh` takes, `builder@build-mac.example.com` or an alias of `~/.ssh/config`. Leave
  it out for this host.

**A machine reached through ssh needs** a key that works without a question, a host key that is known
already, and Python 3.7 or newer at `/usr/bin/python3`; on a Mac that comes with Apple's developer
tools. Take a user without administrator's rights: a look needs none.

```bash
python3 "$CLAUDE_SKILL_DIR/process_statistics.py" measure --dry-run      # one line for each machine, nothing is saved
```

A machine that is not measured is named with the reason, and what ssh said stands beside it. A machine
that is itself a virtual one shows what it was given, not the computer below it.

**The timer**, on Linux, as the user the agents run as. `<agent-home>` is the home of any agent of
this install:

```bash
export XDG_RUNTIME_DIR=/run/user/$(id -u)
UNITS="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$UNITS"
for unit in service timer; do
  sed -e "s|<agent-home>|<that agent's home>|" -e "s|<fleet>|${CLAUDE_SKILL_DIR%/.claude/skills/process-statistics}|" \
      "$CLAUDE_SKILL_DIR/installation/process-statistics-measure.$unit.example" > "$UNITS/process-statistics-measure.$unit"
done
systemctl --user daemon-reload
systemctl --user start process-statistics-measure.service       # one now; it must not fail
journalctl --user -u process-statistics-measure.service -n 9    # one line for each machine
systemctl --user enable --now process-statistics-measure.timer
"$CLAUDE_SKILL_DIR/installation/check"                          # exits 0
```

On macOS it is a LaunchAgent, and its log is `state/process-statistics-measure.log` in that home:

```bash
sed -e "s|<launchd-prefix>|com.agent-fleet|" -e "s|<python>|<the python of host.json, or /opt/homebrew/bin/python3>|" \
    -e "s|<agent-home>|<that agent's home>|" -e "s|<fleet>|${CLAUDE_SKILL_DIR%/.claude/skills/process-statistics}|" \
    "$CLAUDE_SKILL_DIR/installation/process-statistics-measure.plist.example" > ~/Library/LaunchAgents/com.agent-fleet.process-statistics-measure.plist
plutil -lint ~/Library/LaunchAgents/com.agent-fleet.process-statistics-measure.plist     # a placeholder left in does not parse
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.agent-fleet.process-statistics-measure.plist
```

**To stop measuring**, take `machines` out of `config.json`, and then the timer away: `systemctl --user
disable --now process-statistics-measure.timer`, on macOS `launchctl bootout
gui/$(id -u)/com.agent-fleet.process-statistics-measure`, and delete its files. The rows stay.

**Stop it also before an older version of the fleet runs here again**: an older one doesn't know a
look that waits for the database, puts it aside, and nothing brings it in any more.

## 7. The hourly copy, for a page

Only where the install wants a page that shows its statistics (`SKILL.md` section 8). On Linux: the
copy is a timer of systemd. The page needs the hourly backup of section 5 too, because it reads nothing else.

**In `config.json`**, whose example explains every key:

- `landed_work`: the branch where finished work lands, how a commit's first line names its agent, and
  which files are which kind of work. Look at the paths that changed most (`git log --numstat`), and put what no
  one wrote by hand into `not counted`: lock files, generated code, recorded answers.
- `server_releases`: the workflow that deploys the live server and the name of its job, as
  `gh run view <run> --json jobs` prints it. It asks through `gh`, which has to be logged in for this
  user. `files` are the paths that go live with the server.
- `finder_of_a_bug`: the tracker's field for who found a bug, where it has one.
- `page`: the kinds of tests, the agents that review and those that do the security review, the addresses of a ticket and of a
  message, and who may open the page. `may_open` names each person as the page's own way in names him,
  with every address of his devices.
  `dropped_name_pattern` has to fit every beginning that a ticket's name gets here when it is dropped, replaced or
  moved away, because such a ticket keeps its status and would count as open for ever. Let it ask for the whole
  beginning, up to the colon: a bug can be called "Dropped frames while scrolling".
  `waiting_for_a_tester` names the statuses in which finished work waits for the person who tests it. Leave it out when the
  tracker has none: then the page never gives that reason. Add it only when every agent runs a release that knows it.

**Folders from before, right after this release is installed.** Past work needs a list of its folders,
saved before the first copy, and the nightly run of section 5 copies too. A copy counts hours only for a
folder that is there or that the database knows: those of a deleted one go to the folder its agent had named before. A log that
has ended is read once, so that stays. Name every folder the agents worked in, the deleted ones above all;
their names stand in the subagents' logs as `/workspaces/<name>`. `null` is for one that somebody still has to look at, `[]`
for one that is for no ticket, and also for one that is gone and whose ticket nobody knows:

```bash
python3 "$CLAUDE_SKILL_DIR/process_statistics.py" record folder-tickets --from <file> --dry-run    # then without --dry-run
```

It prints the names that have no folder any more: read them, because it cannot tell them from a typing mistake. It
refuses a ticket that came after the last `fill`, so run `fill` once more right before the upgrade.

**The first copy, by hand.** It reads the whole past, which can take a quarter of an hour; later ones take
one or two minutes. Read every line it prints: a table that `is not complete` has a wrong setting, or its
source did not answer.

```bash
python3 "$CLAUDE_SKILL_DIR/process_statistics.py" fill
```

**The timer**, as the user the agents run as. `<agent-home>` is the home of the agent of the nightly run,
because its checkout is the one that asks Git and GitHub:

```bash
export XDG_RUNTIME_DIR=/run/user/$(id -u)
UNITS="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$UNITS"
for unit in service timer; do
  sed -e "s|<agent-home>|<that agent's home>|" -e "s|<fleet>|${CLAUDE_SKILL_DIR%/.claude/skills/process-statistics}|" \
      "$CLAUDE_SKILL_DIR/installation/process-statistics-copy.$unit.example" > "$UNITS/process-statistics-copy.$unit"
done
systemctl --user daemon-reload
systemctl --user start process-statistics-copy.service       # one now; it must not fail
journalctl --user -u process-statistics-copy.service -n 9    # no line says "is not complete"
systemctl --user enable --now process-statistics-copy.timer
```

**The stores:** tell whoever puts a version into them to say so with `record release` (`SKILL.md` section 8).

**The page's settings** go to it with the first command, and again after each change of `config.json`, of the
people's table or of the agents:

```bash
python3 "$CLAUDE_SKILL_DIR/process_statistics.py" page-settings --give     # needs the page's folder
"$CLAUDE_SKILL_DIR/installation/check"                                      # exits 0
```

It reads the `config.json` of the project's own checkout, wherever it is run. A change that hasn't landed there yet goes to the page with
`FLEET_CONTEXT_ROOT=<the worktree with the change>` before the command, and the next `--give` without it takes the change back until it has landed.

**The page itself** runs in the container of the MySQL server: `technical/dashboard.md`, section 2. It makes that folder
too, so begin there and give the settings after it.

**To stop it**, take the page away first (`database_container.py page --remove`), then
`systemctl --user disable --now process-statistics-copy.timer`, and delete both files. The
nightly run goes on copying. Without the page's folder no backup is copied for it.

## 8. Tell the agents

List the skill in the manifest and link it to each agent (`fleet skills`, `fleet link
<agent-name>`). The `agent`, `worktree-workflow` and `definition-of-done` skills say what to
record where the install lists this one. A charter copied from a template before that has
to gain the lines about recording a hand-over and a verdict.

**To take the skill out again**, take it out of the manifest, stop the nightly run and the timers
of the hourly backup (section 5), of the machines (section 6) and of the hourly copy (section 7), and move the database,
`process-statistics/<the tracker's database id>.sqlite3` in the claims directory, somewhere else with
its `-wal` and `-shm`; from MySQL, `move --to sqlite` first. As long as it is there, steps and test runs go on being saved, also
without the `config.json`.

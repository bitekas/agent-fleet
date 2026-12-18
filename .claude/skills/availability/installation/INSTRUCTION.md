# Installing `availability`

Five steps. No step is per agent: the files and the manifest are the install's
and the host's, and every agent reads the same ones. When they are done, `installation/check`
exits `0`.

**Dependencies: none beyond the fleet.** `availability.py` is Python 3.11 or
newer, standard library only (`zoneinfo` reads the system's tz database), plus
the fleet's own `lib/fleetlib`.

**Two directories are named below.** `<skill dir>` is this skill's directory
(the directory the skill was loaded from), which holds the COMMON files.
`$CONTEXT` is this skill's install context, which holds `config.json`:

```bash
CONTEXT=$(fleet where availability)
mkdir -p "$CONTEXT"
```

---

## 1. Decide the values

- **The hours table**: an absolute path in the install's knowledge base (one
  file every agent reads; it holds no dates, so it fits a store that keeps
  none).
- **The writer**: the one agent that records absences and writes the hours
  table's rows, and **the absences file**: an absolute path in that agent's own
  home, under its state directory. Every agent runs as the same user and reads it
  there.
- **The default hours**: the time zone, days and hours that stand in for every
  person who has not stated their own, in the table's grammar
  (`working-hours.example.md`).
- **The announcements channel**: the address (chat-transport grammar) where
  people announce absences and state their hours. Only the writer's bot is a
  member of it.

## 2. Create `config.json`

```bash
install -m 644 "<skill dir>/config.example.json" "$CONTEXT/config.json"
```

`install -m 644`, not `cp`: the fleet tree is read-only and `cp` keeps that
mode. Replace every placeholder with the values from step 1. The placeholders
are refused by `availability.py validate`, so a copy left unfilled reads as not
current rather than answering from invented hours.

## 3. Create the two files

The hours table: the header and its separator, copied from the example twin,
with no rows. Rows come from people, one each, as they state their hours.

```bash
HOURS=$(python3 -c 'import json,os,sys;print(os.path.expanduser(json.load(open(sys.argv[1]))["hours"]["file"]))' "$CONTEXT/config.json")
mkdir -p "$(dirname "$HOURS")"
test -e "$HOURS" || { printf '# Working hours\n\nEach row is what that person stated about themselves.\n\n'; grep -m 2 '^|' "<skill dir>/working-hours.example.md"; } > "$HOURS"
```

The absences file, empty, in the writer's state directory:

```bash
ABSENCES=$(python3 -c 'import json,os,sys;print(os.path.expanduser(json.load(open(sys.argv[1]))["absences"]["file"]))' "$CONTEXT/config.json")
mkdir -p "$(dirname "$ABSENCES")"
test -e "$ABSENCES" || printf '{"absences": []}\n' > "$ABSENCES"
```

Both commands leave an existing file alone: re-running this step never empties
a table people have filled in. A path that uses `$VAR` rather than `~` is
expanded by the script and not by these lines; create such a file by hand.

## 4. Open the blocker-chase window

With `availability` listed, each person's own hours are the only limit on the
blockers reminder (`/agent` section 6), so the install's window must not be a
second one. In the install manifest, `.claude/fleet.json` at the install root
(in the working clone the change is made in), set these three keys of
`house_rules.blocker_chase` and keep its others:

```json
"days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
"start": "00:00",
"end": "23:59"
```

An install whose manifest has no `blocker_chase` adds the object with just these
three keys: a key it leaves out keeps the fleet default (`CONVENTIONS.md`).
Then read the window back as every agent will:

```bash
fleet settings house_rules.blocker_chase    # expect: all seven days, 00:00, 23:59
```

## 5. Check

```bash
python3 "<skill dir>/installation/check"    # expect: OK: installed and current (version N) ...
```

Exit `1` names every finding `availability.py validate` made; fix each and run
it again. Exit `2` means `config.json` is not in `$CONTEXT`.

---

## Verifying the script itself

```bash
python3 "<skill dir>/availability.test.py"
```

Offline and hermetic: every case builds its own host settings, install, hours
table, absences file and claims directory in a temporary directory, and never
reads or writes the real ones.

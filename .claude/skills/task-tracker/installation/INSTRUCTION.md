# Installing `task-tracker`

One install per project: every step is install-wide, and no step is per agent or
per machine. When it is done, `installation/check --online` exits `0`, except on a
tracker no command can read (section 3).

**Two directories.** `CLAUDE_SKILL_DIR` is this skill's directory, which a
`SKILL.md` load substitutes and this file does not; `CTX` is its install context,
which holds `config.json`. Set both, in the install repository:

```bash
CLAUDE_SKILL_DIR=<the directory holding this skill's SKILL.md>
CTX=$(fleet where task-tracker)
mkdir -p "$CTX"
test -e "$CTX/config.json" || install -m 644 "$CLAUDE_SKILL_DIR/config.example.json" "$CTX/config.json"
```

**Dependencies:** none beyond the fleet. For Notion, `/notion-workspace` is
installed first, because its token is the one used.

## 1. Choose the tracker

**Propose Notion**: `task_tracker.py` creates everything there, and agents file
tasks with it. **Any other tracker works**, and a team that already uses one keeps
it: the rules in `SKILL.md` name only this skill's own fields. A person decides.

In `config.json` set:

- `tracker.kind`: `notion` or `other`. Delete the block of the other kind
  (`other` or `notion`).
- `code.no_release_prefix`: one to three capital letters for work that belongs to
  no release.
- `fields`: what the tracker calls each field. The names there are a proposal.
  Leave out `request_link`, `request_wording` or both when the team does not want
  them. A field the tracker cannot hold is `@body`: it is then kept in the task's
  body. The four the overview shows cannot be.
- `statistics_fields`: only when the install takes `process-statistics` too, and only
  for Notion; else delete the block. `setup` creates these fields like the others.
- `status_options`: only for a tracker that has steps of its own. Name every one
  of its options once, under the value it stands for, the one agents write first:
  `{"to do": ["Backlog", "In progress"], "merged": ["In testing"], "released":
  ["Live"]}`. For any other tracker delete the block, and the options are the three
  words themselves.

## 2. Notion

**A person** opens (or makes) the page the tracker goes under and shares it with
the integration, whose capabilities include reading, inserting and updating
content. A database that already exists is shared the same way.

**See what it would do**, which writes nothing:

```bash
python3 "$CLAUDE_SKILL_DIR/task_tracker.py" setup --parent "<the page's address>"
python3 "$CLAUDE_SKILL_DIR/task_tracker.py" setup --database "<the database's address>"   # to complete one that is there
```

Show the person the lines it prints. After their yes, run the same command with
`--apply`. It creates the database, or adds only the fields that are missing, and
makes the view `Overview` with the four columns; then it reads everything back and
prints the values `tracker` and `notion` take in `config.json`. Write them there.
Run it once more: it says that there is nothing to change.

- **It never changes a field that is there.** One of the wrong type stops it before
  it writes. Repair the field in Notion, or map the field to another name.
- **A database that is there has a title field already** (often `Name`), which every
  row shows. Map one of the four overview fields to it, such as
  `"short_description": "Name"`; setup refuses to go on without.
- **A field for people that is a Notion person field is refused**: it holds only
  people with an account, and a requester may have none. Use text or a select.
- **The status of a database that is there** may be a select or Notion's own status
  field. Setup never changes its options: when they are not the three words, map them
  in `status_options`. In a new database setup makes a select.
- **A field somebody adds later** is one the overview does not mention, and
  `installation/check --online` says `NO VERDICT` until setup is run again with
  `--apply`, which hides it there.
- **If it cannot make the view**, a person does: open the database, add a table view
  called `Overview`, and in its property settings show the code, the short
  description, the target version and the owner, in that order, and hide the rest.
  Its id is what follows `?v=` in the view's address: `notion.overview_view_id`.

## 3. Any other tracker

In the tracker, a person (or an agent through the tracker's own skill) creates
one field per row, named as `fields` says:

| Field | Kind: any one of |
|---|---|
| `code`, `short_description`, `description`, `request_wording` | `text` |
| `requested_by`, `approved_by`, `owner`, `acceptance_tester` | `text`, `choice` (one of a list), `choices` (several): never a kind that takes only the tracker's own accounts |
| `status` | `choice`, or `status` (the tracker's own workflow state): the options to do, merged and released, or its own, each named in `status_options` |
| `merged_at` | `date` |
| `merged_to`, `target_version` | `text`, `choice` |
| `complexity`, `effort`, `impact` | `choice`, with exactly low, medium and high |
| `request_link` | `link`, `text` |

A tracker's own title may be the short description, and its own description may be
the description. Then set the list people open to show the code, the short
description, the target version and the owner, in that order and nothing else, and
put its address in `tracker.url`.

**`other.fields_command`** lets `installation/check --online` read the tracker: a
program, run from the install root, that asks the tracker for its fields and
prints them, with the overview's columns in their order (`null` when the tracker
does not tell):

```json
{"fields": {"Code": {"kind": "text"}, "Effort": {"kind": "choice", "options": ["low", "medium", "high"]}},
 "overview": ["Code", "Short description", "Target version", "Owner"]}
```

A field of a kind the table does not name prints that kind's own name. It exits 0
only when the tracker answered. With no such program set it to `null`; the check
then says `NO VERDICT`, and a person compares the fields and the list by eye.

## 4. Prove it

```bash
"$CLAUDE_SKILL_DIR/installation/check"            # config.json
"$CLAUDE_SKILL_DIR/installation/check" --online   # the tracker itself
```

`NO VERDICT` is not a pass: the line says what could not be read. Then list the
skill in the manifest and link it to each agent (`fleet skills`, `fleet link
<agent-name>`). A new agent's charter carries the rule already; an agent that was
there before has it from the `agent` skill.

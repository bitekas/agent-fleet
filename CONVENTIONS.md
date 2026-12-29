# Conventions and house rules

An install tells the fleet how it works through two parts of its install manifest, `<install root>/.claude/fleet.json` (template: `templates/fleet.example.json`): the **conventions slot** and the **house rules**. Agents read both through `fleet settings`; Python code reads them with `fleetlib.manifest.settings(fleetlib.manifest.load(fleetlib.paths.install_root()))`.

## Conventions slot

**A fleet skill that needs a development convention names its key and reads the install's value** with `fleet settings conventions.<key>`. The fleet ships an optional software-development group of skills, defined in `templates/skill-groups.json`, whose skills fill the keys that file names: an install that takes the group points those keys at its skills, and one that does not fills them with skills or documents of its own, or leaves them `null`. The vocabulary is fixed by the fleet:

| Key | What it answers | Read by |
|---|---|---|
| `definition_of_done` | the check a task passes before it is reported complete | the `agent` skill, section 4; the `software-development` skill; the `figma-screen-reference` skill; the `root-orchestrator`, `lead-engineer`, `qa-engineer` and `architect` persona templates |
| `feature_checklist` | where a feature's working checklist lives, re-read after a compaction | the `agent` skill, section 4; the `software-development` skill; the `figma-screen-reference` skill; the `definition-of-done` skill, *The feature checklist*; the `lead-engineer`, `qa-engineer` and `architect` persona templates |
| `branch_naming` | how branches and commit subjects are named | the `agent` skill, section 4; the `software-development` skill; the `definition-of-done` skill, Rule 3; the `adding-an-agent` skill, section 2; the `install-agent-fleet` skill, step 6.7; the `health-doctor`, `root-orchestrator`, `lead-engineer`, `qa-engineer`, `graphic-designer` and `architect` persona templates |
| `workspace` | where and how a write to a repository happens | the `software-development` skill; the `figma-screen-reference` skill; the `adding-an-agent` skill, section 2; the `install-agent-fleet` skill, step 6.7; the `root-orchestrator`, `lead-engineer`, `qa-engineer`, `graphic-designer` and `architect` persona templates |
| `release` | how a release is cut and shipped | the `software-development` skill; the `figma-screen-reference` skill; the `lead-engineer` and `architect` persona templates |
| `environments` | which environments exist and what deploys where | the `software-development` skill; the `lead-engineer` and `architect` persona templates |
| `people_notes` | where the install records standing requests from people, such as how a person wants to receive questions | the `talking-to-humans` skill, rules 1, 4 and 5 |

A value is one of:

- `{"skill": "<name>"}` - load that skill, `<name>` being a skill's directory name and never a path: the install's own `.claude/skills/<name>/SKILL.md`, or a fleet skill the manifest's `skills` lists, such as one of a group's; `fleet settings` refuses a name that is neither, saying which is missing (a fleet skill that `skills` does not list is not linked, which is where an install that declined a group but kept its value stands);
- `{"doc": "<repo-relative path>"}` - read that file; `<placeholders>` such as `<feature-slug>` are allowed inside the path, filled in when it is read (a value that is one `<...>` as a whole with a space inside, such as `<Your Name>`, is the template's placeholder, and the manifest is refused naming its key); `fleet settings` refuses a doc path, placeholders aside, that names no file in the install;
- either of the two with an optional `"section": "<heading or number>"` - read only that part;
- `null`.

**Absent or `null` means the install has no such convention.** The reading skill skips that step and says it skipped it. It never substitutes a default process, and a group's values are not one: an install has them only once its manifest names them.

## House rules

Each rule has a fleet default, applied when the manifest leaves the key out. A manifest that sets part of an object keeps the defaults of the rest (setting only `blocker_chase.tz` keeps the default days and hours); a list (`days`, `cities`) replaces the default list.

| Key | Default | Rule |
|---|---|---|
| `house_rules.questions_per_message` | `1` | the most questions an agent puts to a person in one message; the rule itself is in the `talking-to-humans` skill |
| `house_rules.blocker_chase.every_minutes` | `60` | how often an agent re-asks a person about an open blocker |
| `house_rules.blocker_chase.tz` | `"UTC"` | the time zone of the chase window |
| `house_rules.blocker_chase.days` | `["mon","tue","wed","thu","fri"]` | the days the chase window is open |
| `house_rules.blocker_chase.start` | `"09:00"` | the window opens (24-hour `HH:MM`) |
| `house_rules.blocker_chase.end` | `"18:00"` | the window closes (24-hour `HH:MM`) |
| `house_rules.blocker_chase.wait_minutes` | `10` | minutes from an unanswered question to the agent's check of whether the person is at work: it cans the task when they are not, and holds it when they are |
| `house_rules.blocker_chase.can_minutes` | `60` | minutes from an unanswered question to the can of a task the agent held, which also marks the person offline for every agent |
| `house_rules.state_the_fact` | `true` | write what is true now, not how it came to be; its home is the `agent` skill, section 7 |
| `house_rules.times.cities` | `[{"name": "UTC", "tz": "UTC"}]` | the clocks a reported time is rendered in, in this order; each entry is a `name` the reader sees and an IANA `tz` |
| `house_rules.ascii_skill_prose` | `true` | skill prose is plain ASCII; the rule itself is in the `claude-skill` skill, section 7 |

The `agent` skill's section 7 states each rule once with its key.

**Checked when the manifest loads**, each refused with the offending key named:

- `every_minutes` divides 1440 (a day in minutes);
- `wait_minutes` and `can_minutes` are positive integers, and `can_minutes` is greater than `wait_minutes` (both count from the question, so an equal or smaller `can_minutes` leaves no time to hold the task);
- `blocker_chase.tz` and every city's `tz` load as IANA time zones on the host;
- `days` is a non-empty subset of `mon`, `tue`, `wed`, `thu`, `fri`, `sat`, `sun`, each at most once;
- `start` is before `end`;
- `questions_per_message` is a positive integer; `state_the_fact` and `ascii_skill_prose` are `true` or `false`.

## Fleet updates

One agent of the install checks every week whether a newer fleet release is published and asks a person to apply it; the duty is the `agent` skill's section 9. The manifest names both ends, and `fleet settings fleet_updates` prints them:

| Key | Default | What it is |
|---|---|---|
| `fleet_updates.owner` | `null` | the agent that checks: the install's health doctor (an agent made from `templates/personas/health-doctor.md`) when it has one, else its first agent; `null` means no agent checks |
| `fleet_updates.notify` | `null` | the chat address the ask goes to, in the chat-transport grammar: the person who runs `fleet upgrade` on the host |

`adding-an-agent` writes both with the install's first agent and moves `owner` to a health doctor added later, so exactly one agent asks. **Checked when the manifest loads:** `owner` is `null` or an agent name; `notify` is `null` or an address on a transport `transports.enabled` names, its ids in that transport's shapes.

## Fleet admins

The people who may ask for what affects every agent of the host and the machine itself. The `fleet-shutdown` skill reads them: only a fleet admin may ask for a shutdown, say to go on with an agent's work not saved, or cancel it. So does the `update-stack` skill, for an update of the machines.

| Key | Default | What it is |
|---|---|---|
| `fleet_admins` | `[]` | a list of `{"name", "id"}`: `name` is what a message calls the person; `id` is their chat id, `<transport>:<user id>`, the only part that is compared. Empty means nobody may |

A fleet admin is a role in the install, not the operating system's administrator (`SETUP.md`, "The two users"). **Checked when the manifest loads:** every `id` is on a transport `transports.enabled` names, in that transport's user id shape, and listed once.

## Task tracker

An install has a task tracker when its `skills` lists `task-tracker`; there is no other key for it. Every agent's answer to a request then gives the task's code, linked, and without the skill no agent mentions a tracker. The rule, the code and the fields are the `task-tracker` skill's; which tracker it is, and what it calls each field, is that skill's `config.json`. The `agent` skill, section 4, the `talking-to-humans` skill, rule 10, and every persona template point there.

## Contributing to the fleet

An install whose agents commit to the fleet repository declares `upstream` in its manifest; one whose agents do not leaves it out. Where any install on a host declares it, or the checkout owner's identities file names anyone, `fleet upgrade` refuses a commit not made by a trusted identity as outside work; anywhere else it skips that check and trusts the release tag (`SETUP.md` section 9).

## Adopted projects

A project takes the fleet with `fleet adopt <project>`, which writes its install manifest from the template when it has none and merges one SessionStart hook, the **session check**, into its `.claude/settings.json`. Every adopted project carries the session check, committed with the manifest.

Every session started in the project runs it. It is silent while the fleet is present: the host settings name a fleet checkout, that checkout is at or above `fleet.min_tag`, and every skill in `skills` is linked for the session's config directory (`$CLAUDE_CONFIG_DIR`, else `~/.claude`). Otherwise it puts one notice into the session that names the cause and its remedy: an install request and the shell commands when the fleet is missing, `fleet upgrade <min_tag>` when it is older, `fleet link` when skills are not linked, and for a skill in `skills` that the checkout does not have, both ways out: the name leaves the list (or the clone pulls the change that took it out), or the host moves to a release that has it. An agent reports the notice to the person who runs the host and does not install, upgrade or link the fleet itself.

The hook needs no fleet to speak: on a host without a checkout it prints the missing-fleet notice from plain `sh`. It never stops a session. `fleet status` reports an install whose `.claude/settings.json` lacks it as drift, naming `fleet adopt <install root>`.

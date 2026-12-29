# agent-fleet

A runtime for running several long-running Claude Code agents on one Linux or
macOS host.
Each agent has its own home directory, its own Claude Code config directory and
its own tmux session; it is reachable over chat, woken by a scheduler, rescued
from a prompt nobody is there to answer, and moved to another account before a
usage cap stops it. The fleet ships the machinery and the shared rules; the
organisation that runs the agents supplies its values.

An agent can run on a Claude subscription instead of an API key. Its work then
draws on the plan's usage limits rather than being billed per token, which in a
measured Claude Opus 5.5 session is more than 50 times cheaper than the same
tokens at API prices.

## What a subscription saves

One agent's 24 hours on Claude Opus 5.5, from 2026-11-11 01:21Z to 2026-11-12
01:21Z, its subagents included, signed in to the $200-a-month Ultra plan. Each
token class is priced at its API list price per million tokens, read on
2026-11-13:

| Tokens | Count x price per million = API cost |
|---|---|
| input | 0.007 million x $4 = $0.03 |
| cache writes, 5-minute | 6.762 million x $5 = $33.81 |
| cache writes, 1-hour | 0.729 million x $8 = $5.83 |
| cache reads | 873.464 million x $0.20 = $174.69 |
| output | 2.594 million x $20 = $51.88 |
| **total** | $0.03 + $33.81 + $5.83 + $174.69 + $51.88 = **$266.24** |

The plan's usage screen read 6% of the weekly limit at the start of the window
and 16% at the end: 10 points. The plan costs $200 x 12 / 52 = $46.15 a week,
and 10% of $46.15 = $4.62. The same work cost $266.24 / $4.62 = 58 times less
on the subscription than at API prices. The screen shows whole percents, so
whether it rounds or truncates, the true difference lies between 9 and 11
points: between 11% of $46.15 = $5.08 and 9% of $46.15 = $4.15, which puts the
ratio between $266.24 / $5.08 = 52 and $266.24 / $4.15 = 64.

The API cost prices every response in the window's transcripts, each counted
once; the subscription cost is the weekly-limit points the window used times
the weekly price. Every window measured that way:

| Window | UTC | Model | Weekly-limit points | API cost | Subscription | Ratio |
|---|---|---|---:|---:|---:|---:|
| agent A, 24 hours (above) | 2026-11-11 01:21 to 2026-11-12 01:21 | Opus 5.5 | 6 to 16 = 10 | $266.24 | 10% of $46.15 = $4.62 | 58x |
| agent A, 4.5 days | 2026-11-08 20:21 to 2026-11-13 09:21 | Opus 5.5 | 0 to 20 = 20 | $512.69 | 20% of $46.15 = $9.23 | 56x |
| agent B, 44 hours | 2026-11-11 13:21 to 2026-11-13 09:21 | Opus 5.5 | 0 to 8 = 8 | $197.29 | 8% of $46.15 = $3.69 | 53x |
| agent C, 24 hours | 2026-11-12 10:50 to 2026-11-13 10:54 | Fable 5.2 and Opus 5.5 | 21 to 36 = 15 | $198.29 | 15% of $46.15 = $6.92 | 29x |
| agent C, 54 hours | 2026-11-11 05:12 to 2026-11-13 10:54 | Opus 5.5 and Fable 5.2 | 0 to 36 = 36 | $584.80 | 36% of $46.15 = $16.61 | 35x |

The ratio is the API cost divided by the subscription cost, and agent C's
54-hour window contains its 24-hour one. The ratio moves with the model and the
workload: a day on a mix of Claude Fable 5.2 and Opus 5.5 measured about 30
times (agent C, 24 hours). Subscription use is subject to Anthropic's plan terms
and usage limits.

## Install

On your own computer, install Claude Code, open it - in a checkout of the
project your agents will work in, if you have one - and paste:

```text
Install agent-fleet from https://github.com/bitekas/agent-fleet following its SETUP.md
```

Claude Code follows the `install-agent-fleet` skill. It asks where the fleet
will run (an AWS or Google Cloud instance, or a physical Linux or macOS
machine), and from your computer, over SSH, gets that machine ready, installs
what it needs and the fleet, asks you which of the fleet's skills to install
and only what it cannot find out, follows each chosen skill's install steps,
shows you the change to your project before committing it, and offers to add
your first agent. `SETUP.md`, "What only you do", lists the few steps that stay with you.
Later, say "Upgrade agent-fleet following ~/agent-fleet/SETUP.md".

Without Claude Code, on the machine the fleet will run on, with nothing
installed yet:

```bash
git clone https://github.com/bitekas/agent-fleet.git <agents-root>/fleet
cd <agents-root>/fleet
git checkout --detach <tag>
python3 bin/fleet install --agents-root <agents-root>
```

`<agents-root>` is the directory your agent homes will sit in, `~/agents` by
default, and `<tag>` the newest release. `SETUP.md` is the rest of the way.

## What it ships

- **Skills** every agent loads by name: the standing agent rules, scheduling,
  chat, the stall watchdog, revival and usage health, the knowledge-store
  conventions, and the conventions for writing a skill; and optional groups an
  install takes as one unit each: how agents develop, land and release
  software, and how screens are built from a Figma design (the lists are
  below).
- **Daemons** per agent - a scheduler and one watcher per working chat
  transport - as systemd user units rendered from `systemd/` (launchd
  LaunchAgents on macOS), plus a refresh timer that restarts a daemon whose
  script or config changed.
- **The `fleet` command** (`bin/fleet`): installs the fleet on a host, adopts a
  project as an install (`fleet adopt <project>`: its manifest, and the session
  check that tells every session started there when the fleet is missing,
  outdated or not linked), links each agent's skills, says whether origin
  publishes a newer release and what it changes (`fleet check-update`),
  upgrades and rolls back the host checkout, resolves an install's settings,
  chooses the install's skills and reports each one's install state (`fleet
  skills`), runs every skill's install check, reports drift, and opens an
  agent's Claude Code session in your terminal (`fleet attach <agent>`;
  `--read-only` to watch without typing into it; with no agent, the agents
  whose session is live).
- **Templates** (`templates/`): the install manifest, the optional skill groups
  (`skill-groups.json`), the persona charters (a lead engineer, a health
  doctor, a root orchestrator, a QA engineer, a graphic designer, an
  architect), the agent's system unit and its launchd form,
  and the root of an empty knowledge store.
  `examples/knowledge-base/` is an example store with a handful of generic
  lessons.
- **A commit gate**: hooks and CI that refuse private values, secrets and
  AI-attribution lines (`CONTRIBUTING.md`, `SECURITY.md`).

## The fleet and the install

The fleet holds MECHANISM - what is true for every organisation. An **install**
is the repository an organisation's agents work in, and it holds the VALUES:
names, ids, paths, people, and how that organisation builds and ships software.

| In the fleet (COMMON) | In the install (SPECIFIC) |
|---|---|
| each skill's `SKILL.md`, scripts, tests, `config.example.json`, `installation/INSTRUCTION.md` and `installation/check` | each skill's `CONTEXT.md`, `config.json`, `installation/.install-state.json`, `override/` and `temporary/`, under `.claude/skills/<skill>/` |
| the conventions vocabulary (`CONVENTIONS.md`), and the optional software-development group of skills that fills some of its keys | its development conventions - definition of done, branch naming, workspace, release, environments, feature checklist - each a skill of that group where the install takes it and the group fills that key, a skill or document of its own, or none |
| house-rule defaults | its house-rule values |
| persona templates | its agents' charters, `.claude/agents/<agent-name>.md` |
| the knowledge-store mechanism and an empty store root | its filled knowledge store |

**The install manifest, `.claude/fleet.json` in the install repository, joins
the two**: the minimum fleet version the install needs, the skills its agents
link, its chat transports, its conventions, its house rules, where its secrets
live, which agent asks whom to apply a newer fleet release (every week, while
one waits), and the identity its agents use when they contribute to the fleet.
`templates/fleet.example.json` is its fill-in form. Fleet scripts find the
manifest through `lib/fleetlib/`; `fleet settings` prints the resolved values
and `fleet where <skill>` prints where a skill's SPECIFIC files live.

**The fleet's development process is optional.** Where a skill needs one - when
is a task done, how is a branch named - it reads a convention key. An install
that takes the software-development group points the keys the group fills at
the group's skills; any other key, and every key of an install that does not
take it, points at a skill or document of the install's own, or is `null`, and
then the install has no such convention: the skill skips that step and says
so.

## The host-checkout model

- **One clone per host**, at `<agents-root>/fleet`, detached at a release tag
  and read-only. Nobody edits it; it moves only with `fleet upgrade <tag>`, and
  back with `fleet upgrade <tag> --rollback`. A file copied out of it keeps the
  read-only mode, so copies are made with `install -m 644`, and removing a clone
  takes `chmod -R u+w <clone>` before the `rm -rf`.
- **Each agent's personal skills directory**,
  `<agents-root>/<agent-name>/.claude/skills/`, holds one symlink per skill
  into the host checkout (`fleet link <agent-name>`). A personal skill outranks
  a project skill of the same name, so removing the links returns an agent to
  whatever its install provides.
- **The daemons and the stall watchdogs run their scripts from the host
  checkout**, so one upgrade reaches every agent: skill text at once, daemons
  at the refresh timer's next run, watchdogs within one cycle.
- **Development happens in worktrees of the host checkout** and lands on
  `main` as `CONTRIBUTING.md` describes; a host takes it when it is tagged.

## Skills

`.claude/skills/SKILLS.md` is the index: what each skill is for and how complete
it is.

- **Installing:** `install-agent-fleet` (from your own computer, over SSH:
  install the fleet on a target machine, adopt a project as its install, and
  upgrade it later), `adding-an-agent`, `safe-box` (a one-time form on
  127.0.0.1 that takes a secret from a person into a file, outside the
  session), `machine-setup` (what keeps a Linux host from breaking the agents
  on it, and a check that judges a host against what the install declares; the
  guides for a CI container, a CI Mac and a VPN).
- **Agent rules and writing:** `agent`, `talking-to-humans`, `knowledge-base`,
  `claude-skill`, `availability` (whether a person is at work now and until
  when, from the hours each person stated, a dated absences file and the
  offline marks agents share), `task-tracker` (one task per request, in Notion
  or any other tracker, whose code and link every reply carries),
  `process-statistics` (how long each step of a ticket took, measured as it
  happens and shown on the ticket, and how busy the install's machines are,
  measured every 5 minutes).
- **Keeping a session running and reachable:** `scheduled-tasks`,
  `stall-watchdog`, `self-compact`, `restart`, `soft-restart` (restart one
  agent's own session onto the Claude binary already installed), `canning`
  (put a task, or all of an agent's work, away in a can and restore it),
  `fleet-shutdown` (can every agent's work, stop them all, power the machine
  off or leave it on, and restore them once they are started again),
  `update-stack` (update the machines the fleet and its CI run on, restart
  them, and give CI its work back once each is proven).
- **Chat:** `chat-transport` (the interface every transport implements, and
  the claim helper that decides which one agent acts on a request several
  could take); `slack-communication` (the working transport);
  `discord-communication` and `telegram-communication` (placeholders with the
  same interface, every operation answering "not implemented").
- **Fleet health:** `agent-health` (the usage sweep and the account handover),
  `agent-revive` (triaging a stuck agent and signing it back in).
- **Integrations:** `google-spreadsheet`, `notion-workspace`,
  `figma-workspace`, `web-hierarchy-server` (a live web page of an agent's
  delegation tree), `rate-graphic` (a model's pre-flight check on a generated
  image).
- **Software development** (optional, taken as one unit; the group is defined
  in `templates/skill-groups.json`, and its skills fill the conventions keys
  that file names):
  [software-development](.claude/skills/software-development/SKILL.md) (the
  practice: short rules with their reasons),
  [definition-of-done](.claude/skills/definition-of-done/SKILL.md),
  [worktree-workflow](.claude/skills/worktree-workflow/SKILL.md),
  [tooling-index](.claude/skills/tooling-index/SKILL.md),
  [architecture-map](.claude/skills/architecture-map/SKILL.md),
  [e2e-suite](.claude/skills/e2e-suite/SKILL.md),
  [repo-and-environments](.claude/skills/repo-and-environments/SKILL.md),
  [release](.claude/skills/release/SKILL.md),
  [device-emulators](.claude/skills/device-emulators/SKILL.md).
- **Design:** [ui-design](.claude/skills/ui-design/SKILL.md) (how UI design
  work is run between people, a design file and a codebase; it pairs with
  software-development, and its install records the design map). The
  figma-screens group below builds on it.
- **Figma screens** (optional, taken as one unit with the skills it requires,
  `figma-workspace` and `ui-design`; the group and its `requires` are
  defined in `templates/skill-groups.json`, and `fleet skills` enforces them):
  [figma-screen-reference](.claude/skills/figma-screen-reference/SKILL.md)
  (extract a screen's design truth from Figma and freeze it before building),
  [figma-implement-screen](.claude/skills/figma-implement-screen/SKILL.md)
  (write the screen from that reference),
  [verify-screen-vs-figma](.claude/skills/verify-screen-vs-figma/SKILL.md)
  (prove the screen matches its design, and what each instrument is blind to).

## Requirements

- Linux with systemd, lingering enabled for the agents' user so their user
  units run with nobody logged in; or macOS (below). tmux; git.
- Python 3.11 or newer, standard library only; the fleet is tested on 3.14.
  There are two exceptions, both optional. The Slack watcher's Socket Mode needs
  `websockets` 15 or newer (`python3-websockets` from apt on a Debian/Ubuntu
  system python, else `slack-communication/installation/requirements.txt`),
  and without it the watcher polls; a watcher not configured for Socket Mode
  needs nothing. `process-statistics` needs PyMySQL (`python3-pymysql`, else its
  `installation/requirements.txt`) where its numbers are in MySQL and not in SQLite.
  Node 22 with npm, for the Node sub-packages `fleet install`
  installs: a skill's, and the pinned opencode in `systemd/opencode`.
- Claude Code, on the agents' user's login PATH.
- `gh`, signed in, for `fleet upgrade`, which reads a tag's CI result through
  it.
- gitleaks at the version `tools/leak-gate/gitleaks.version` pins; `fleet
  install` fetches it.

## macOS hosts

A Mac runs the fleet on Apple Silicon with macOS 13 or newer, its shell
scripts under macOS's own bash 3.2. launchd keeps a user's jobs only while that
user is logged in, so the agents user is the account the Mac logs in
automatically, which is what brings the agents back after a restart, as
lingering does on Linux. With an administrator, each agent's session and stall
watchdog are LaunchDaemons that run as the agents user and that, without sudo,
it can neither stop nor edit; such an agent signs in with a token or an API key
only, since a LaunchDaemon has no window server and no login Keychain.
agent-revive's tap-to-solve share is not on macOS. `SETUP.md`, "A macOS host",
lists every difference and why.

## Documents

- `SETUP.md` - from an empty host to running agents.
- `CONVENTIONS.md` - the conventions slot, the house rules and the
  fleet-update keys, with their defaults.
- `TODO.md` - work that is agreed and not yet done.
- `CHANGELOG.md` - what each release changes for an install, and what it must
  do.
- `CONTRIBUTING.md` - hooks, branches, commit identity, landing, tags, outside
  pull requests.
- `SECURITY.md` - reporting a vulnerability, and the commit gate's threat model.

## Licence

MIT. See `LICENSE`.

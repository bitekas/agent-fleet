# Setting up a fleet

From an empty Linux or macOS host to agents running. Each step names the file
or skill that owns its details; this document is the order they go in, and it
restates none of them. A Mac follows the same steps with the differences "A
macOS host" (in section 1) lists.

Placeholders used below: `<agents-root>` (the directory every agent home sits
in), `<user>` (the agents user, the OS user every agent runs as), `<admin>`
(the administrator; both: "The two users"), `<tag>` (a release tag,
`vX.Y.Z`), `<agent-name>` (an agent's lowercase name), `<home>` (that agent's
home, `<agents-root>/<agent-name>`), `<project-dir>` (the install checkout's
directory name inside every agent home) and `<fleet>` (the fleet checkout:
`/opt/agent-fleet`, the administrator's, on a host with an administrator;
`<agents-root>/fleet` on one without).

## Install with Claude Code

On your own computer, install Claude Code
(https://code.claude.com/docs/en/setup), open it - in a checkout of the project
your agents will work in, if you have one - and paste:

```text
Install agent-fleet from https://github.com/bitekas/agent-fleet following its SETUP.md
```

Claude Code asks where the fleet will run - an AWS or Google Cloud instance, or
a physical Linux or macOS machine - and from your computer, over SSH, gets that
machine ready, installs what it needs and the fleet itself, asks you which of
the fleet's skills to install and only what it cannot find out, one question
at a time, follows each chosen skill's install steps, shows you the change to
your project before it commits anything, and offers to add your first agent.
You never open a session on that machine. Later, say "Upgrade agent-fleet
following ~/agent-fleet/SETUP.md".

**A Claude Code session handed one of those sentences** has none of the fleet's
skills yet. It:

1. clones the repository into `~/agent-fleet` on the machine it runs on, or
   fetches into the clone already there (`git -C ~/agent-fleet fetch --tags
   origin`), and checks out the newest release tag, which `git describe --tags
   --abbrev=0 --match 'v[0-9]*' origin/HEAD` names (a clone `fleet install`
   made read-only moves with `fleet upgrade <tag>` instead, section 9); `git` is all this
   needs, and when it is missing the session installs it, asking first;
2. reads `~/agent-fleet/.claude/skills/install-agent-fleet/SKILL.md` and
   follows it: from its first step to install, its Upgrade section to upgrade.

### What only you do

Installing Claude Code on your computer and pasting the sentence starts it.
After that, these are the only steps that stay with you, each for the reason
given; Claude prompts you for each one when it comes up:

1. **Turn SSH on, on a physical machine where it is off** (the skill's
   `targets/linux.md` or `targets/macos.md` walks you through it). Until SSH
   answers, nothing can reach the machine except someone sitting at it.
2. **A `sudo` password, on a machine whose `sudo` asks for one.** Only you
   know it. It goes to the `sudo -S` invocations that install what the machine
   needs and each agent's system units ("The two users") - and, only if you
   choose it, to the agents user's own sudo grant ("Giving the agents user
   sudo") - and to nothing else.
3. **The Claude sign-in, for each account** (`/adding-an-agent`, option A by
   default). The vendor issues a sign-in to a person, in a browser.
4. **The Slack app and its token** (`/adding-an-agent`): create the app from
   the manifest Claude generates and install it to your workspace. Creating and
   installing an app is a workspace administrator's action in Slack.
5. **Invite the agent's bot to its channel and post the test message**
   (`/adding-an-agent` section 6). Only a member of the channel can invite the
   bot, and only a person's message proves the agent hears the channel.
6. **A vendor's console step, for a skill you chose that needs one**: a token,
   a key or an app made in that vendor's web console, or a grant only its
   administrator gives. Only an account holder there can make it. The skill's
   `## Install` section says what its install asks for; Claude gives you the
   exact steps when the install reaches them, and goes on with the rest
   meanwhile.

That is all, except in two cases, each a secret of its own: a cloud provider's
credential, when the target is a cloud instance (its guide in `targets/` says
how to make one with the least access), and a GitHub token for `gh` on the
target before its first upgrade, because `fleet upgrade` reads a release's CI
result through it. When the project is not on GitHub, or `gh` is not signed in
on your computer, the repository's owner also grants the target read access to
it.

**Every secret comes in one of two ways, your pick each time.** Paste it into
the session: Claude writes it straight to its destination over SSH, keeps it
out of every command line, never repeats it, and it stays in that session's
transcript on your computer. Or type it into `/safe-box`, a one-time form on
127.0.0.1 - on your computer, or on the target through an SSH tunnel Claude
gives you the command for - so Claude never sees it.

Your answers to Claude's questions, and your OK before it installs packages,
commits to your project or pushes, are yours by design. So is the choice to
give the agents user sudo ("Giving the agents user sudo"): Claude never
proposes it, and makes that grant only when you ask for it and confirm once you
have read what it costs.

**Your computer shows the fleet's notice.** The project now carries the session
check (`CONVENTIONS.md`, "Adopted projects"), and a computer that only drives
the install has no fleet, so every Claude Code session you start in the project
there opens with the notice that agent-fleet is missing. That is by design: the
project's workflow depends on the fleet's skills. To have them in your own
sessions too, with Python 3.11 or newer and Node with npm on your computer:

```bash
install -d ~/agents
python3 ~/agent-fleet/bin/fleet install --agents-root ~/agents --units none
~/.local/bin/fleet link --config-dir ~/.claude --install <your checkout of the project>
```

`~/agent-fleet` is then read-only, and moves to a newer release with
`FLEET_CONTEXT_ROOT=<your checkout of the project> fleet upgrade <tag>`: the
upgrade judges the release by the project's deny list, and your checkout is
not under `~/agents`, where it looks for installs.

**Without Claude Code**, on the machine the fleet will run on, with nothing
installed yet:

```bash
git clone https://github.com/bitekas/agent-fleet.git <fleet>
git -C <fleet> checkout --detach <tag>
python3 <fleet>/bin/fleet install --agents-root <agents-root>
```

`<tag>` is the newest release: `git describe --tags --abbrev=0 --match 'v[0-9]*'
origin/HEAD`, run in the clone, prints it. With an administrator ("The two
users") the clone and `--part checkout` are the administrator's and `--part
agents` the agents user's (section 3); with none, one user runs it as it
stands. Sections 1 to 3 say what each line needs and does, and what `--units
refresh` adds; continue with section 4.

## The two users

The agents run Claude Code with every permission prompt off, so whatever their
OS user may do, an agent may do. With sudo that includes becoming root; with a
watchdog unit or config their user may stop or edit, it includes switching off
the one thing that answers for a hung session. A fleet host therefore has two
users:

| User | Who | What it does |
|---|---|---|
| the administrator, `<admin>` | the login with sudo: a cloud image's default user, or the person's own account on a physical machine | installs the prerequisites and creates the agents user (`install-agent-fleet`'s `bootstrap-target.sh`); owns the fleet checkout, `<fleet>` (`/opt/agent-fleet`), outside the agents root, and clones, installs (`fleet install --part checkout`) and upgrades it (`fleet upgrade`) without sudo; installs each agent's session unit and stall watchdog as system units, one printed root command each (`/adding-an-agent`); on an upgrade, re-installs those only when the release changed what they were rendered from (section 9). Its sudo is used for nothing else, except the agents user's own grant where you choose one ("Giving the agents user sudo") |
| the agents user, `<user>` | a dedicated account with a locked password and no sudo (unless you choose otherwise, "Giving the agents user sudo"), which the bootstrap creates with the administrator's SSH keys | owns the agents root (mode 750, in its own group, which the bootstrap adds the administrator to so `fleet upgrade` can read the installs) and every agent home, and only reads the fleet checkout, through its skill links; runs `fleet install --part agents`, `fleet link`, every agent session (through the system units, as `User=`) and the daemons (its own user units, lingering on). Without sudo it can neither change the fleet checkout, nor stop, disable or edit the system units that run and watch its agents, nor the watchdog's config under `/etc/agent-fleet/` |

This applies on every cloud instance, and on a physical machine whenever the
login has sudo. A login with no sudo at all has no administrator: the agents run
as that login, their units are user units it controls, a watchdog needs root
that nobody on the machine has, and the install reports itself UNPROTECTED. On
macOS the same split applies in launchd's terms: the agents user is a standard
account that also logs in automatically, so it has a password, macOS's to keep;
the system units are LaunchDaemons with `UserName` the agents user; and its
agents sign in only with a token or an API key, since a LaunchDaemon has no
window server and no login Keychain (`install-agent-fleet`'s
`targets/macos.md`, section 5).

The check, as the agents user, at the end of an install and of each added
agent - it prints facts, never a secret, and FAILs when the agents user can use
sudo, or change or stop what supervises it:

```bash
python3 <fleet>/.claude/skills/install-agent-fleet/verify-privileges.py --agent <agent-name>
```

`--no-admin` is the form with no administrator, where it reports UNPROTECTED
instead of failing. It FAILs, too, when the agents user can change any file or
directory of the fleet checkout, or a directory above it: the checkout is the
code every agent runs. `--sudo-by-choice` is the form for an agents user you gave
sudo on purpose (below), where that sudo reads ACCEPTED and the verdict is
SUDO ACCEPTED, exit 5, never PROTECTED.

### Giving the agents user sudo

**Not recommended. The fleet's default, and its recommendation, is the split
above: the agents user has no sudo.** Some operators choose otherwise for a
machine that exists only to run the fleet. This is how to do it on purpose, and
what it costs.

**What it is.** The administrator gives the agents user passwordless sudo with
one file naming that user, and changes nothing else. As `<admin>`, with
`<user>` written out:

```bash
printf '%s ALL=(ALL) NOPASSWD: ALL\n' '<user>' > ~/agent-fleet-agents-sudo
sudo sh -c 'mkdir -p /etc/sudoers.d && visudo -cf "$1" && install -m 440 "$1" /etc/sudoers.d/agent-fleet-agents-sudo && { visudo -c || { rm -f /etc/sudoers.d/agent-fleet-agents-sudo; exit 1; }; }' sh ~/agent-fleet-agents-sudo
rm ~/agent-fleet-agents-sudo
```

`visudo -cf` checks the file before it goes in, and nothing installs it unless
that prints `parsed OK`, because a sudoers file that does not parse can stop
`sudo` working for everyone, the administrator included; `visudo -c` then
checks every sudoers file together and prints `parsed OK` for each, and when
it does not, the new file comes out again. The file's name holds no dot: sudo
skips a file in `/etc/sudoers.d/` whose name has one, and the grant then
silently does not exist. `NOPASSWD` is required, not a convenience: the
bootstrap leaves the agents user's password locked on Linux, only the
automatic login uses it on macOS, and nobody is there to type a password for an
agent, so membership of `sudo`, `admin` or `wheel` alone gives a sudo that asks
for one, which no agent can use. The grant is to everything as root; a
narrower one (a few commands) is not this option, because what it costs
depends on each command, and the check below refuses it.

**What it costs.** Every agent runs with every permission prompt off, so with
this grant:

- every agent is root on the machine, not only one that needed it;
- any agent can stop, disable or edit the units that run and supervise it and
  every other agent, the stall watchdog and its config included;
- any agent can change the fleet checkout every agent runs, and the identities
  `fleet upgrade` trusts;
- any agent can read every other user's files and secrets on the machine: the
  administrator's, every other agent's credentials, anything else stored there;
- what an agent does with it outlives the grant: taking the grant back (below)
  does not undo it.

The fleet's protections against a hung or misbehaving session are then
conventions the agents keep, not rules the machine enforces.

**When it is reasonable**: a single-purpose machine or VM that exists only for
the fleet, isolated from other hosts and data, whose agents need root for their
work (installing packages, running containers, managing services), where
waiting for an administrator is not acceptable.

**When it is not**: a shared machine; a machine holding other people's data or
credentials; a host the fleet does not own, such as a work laptop, a build
server or a machine with access to production.

**What still applies**: everything else in this document. The administrator
still installs each agent's system units by the printed root commands, owns the
fleet checkout outside the agents root, and keeps the watchdog's config under
`/etc/agent-fleet/`: an agent then changes those only through a deliberate
`sudo`, never by a stray write, and the layout stays the one the default form
checks. `bootstrap-target.sh` still creates the agents user without sudo and
refuses one that has it (its `agents-sudo` or `agents-user` line reads
UNSUPPORTED), so the grant comes after its `--install`, and a later bootstrap
run needs the grant taken back first (below) and made again after.

**The check** takes `--sudo-by-choice`:

```bash
python3 <fleet>/.claude/skills/install-agent-fleet/verify-privileges.py --sudo-by-choice --agent <agent-name>
```

It asks sudo with `-k`, which ignores a password typed in the last minutes, so
only the `NOPASSWD` grant passes. Each sudo line reads `ACCEPTED`, one line says
that every `ok` after it is the agents user's access without sudo, every other
check keeps its FAIL, and the last line is `== SUDO ACCEPTED: ...`, exit 5:
every agent on the host is root-equivalent. It never ends PROTECTED. When the
agents user has no passwordless sudo to root - no file, a file sudo skipped, a
grant that asks for a password, a narrower grant - it is REFUSED, exit 2, with
no verdict. The flag is spelled out in full, and it records your choice: a FAIL
naming sudo from the check without it is never answered by adding it, and an
agent that meets one asks you whether you gave the agents user sudo on purpose,
because nothing on the host records that you did.

**Taking it back.** As `<admin>`:

```bash
sudo sh -c 'rm /etc/sudoers.d/agent-fleet-agents-sudo && visudo -c'
```

That removes the grant, not what an agent may have done with it. While it had
sudo, any agent could have left itself another way back - a password and a
sudoers rule of its own, a root cron job, a setuid program, a unit, a polkit
rule - and the check, which reads a fixed list of things, sees none of them: a
sudoers rule that asks for a password the agent set itself reads to it as no
sudo at all. So the check without `--sudo-by-choice` exiting 0, PROTECTED (and
with it, REFUSED), says the grant is gone and the fleet's layout is intact; it
does not make the host one the agents could never control. A host that must be
trusted again is rebuilt.

## 1. The host

1. The two users above. On a host with an administrator, `install-agent-fleet`'s
   `bootstrap-target.sh --install --read-back <read-back file> --agents-user
   <user>`, run by `<admin>` through sudo with the skill's step-2 read-back
   message saved in that file (without it it refuses), creates `<user>` and
   every per-user part of steps 2 to 4 for it; every command below that is not
   marked otherwise runs
   as `<user>`.
2. Packages: git, tmux, Python 3.11 or newer (the fleet is tested on 3.14),
   Node 22 with npm, and Claude Code, with `claude` on `<user>`'s login PATH;
   and `gh`, signed in, for `fleet upgrade`, which reads a tag's CI result
   through it. On a host whose agents run the fleet's own tests, also the test
   packages `CONTRIBUTING.md` section 5 lists: the host install's browser
   packages lack `xinput`, `xprop` (package `x11-utils`), `xwd` (`x11-apps`)
   and `convert` (`imagemagick`), and without them the sign-in driver's share
   test ends half A and its address-bar check NO VERDICT (exit 3).
3. Lingering, so the agents' user units run with nobody logged in. As `<user>`:

   ```bash
   loginctl enable-linger
   ```

   systemd's own policy lets a user turn lingering on for themselves; where a
   site policy refuses it, `<admin>` runs `sudo loginctl enable-linger <user>`.

4. The agents root:

   ```bash
   install -d <agents-root>
   ```

   `fleet install` (section 3) creates the claims directory in it,
   `<agents-root>/claims`, mode 700: the one directory per host where the claim
   helper records which agent took a request several could take.

5. The organization secrets directory - the organization's, the project's and
   the infrastructure's credentials - mode 700, beside the agent homes and never
   inside one:

   ```bash
   install -d -m 700 ~/.fleet-secrets
   ```

   The fleet finds it as `$FLEET_SECRETS_DIR`, else the variable the install
   manifest's `secrets.legacy_env` names, else the manifest's
   `secrets.default_dir`, which the template sets to `~/.fleet-secrets`; a
   skill's `config.json` names a credential in it as
   `${FLEET_SECRETS_DIR:-~/.fleet-secrets}/<file>`. An install that keeps the
   directory elsewhere writes that path in `secrets.default_dir` (step 4) and
   as the fallback of every such config path. An agent's own credentials - its
   chat bot token, a service account issued in its name - go in its
   personal-secrets directory instead (`/agent` section 3).

6. On Linux, what keeps the host from breaking the agents: the
   `machine-setup` skill, whose `installation/check` judges the host. The
   bootstrap (step 1) writes needrestart's restart exemption before any
   package on a host with an administrator; where the file is absent, it is
   written first. [admin] Its section 1, automatic security updates with that
   exemption in place, is done before the first agent runs through a night:
   the upgrade window is when a missing exemption restarts the sessions. The
   rest - the environment a unit runs in, the per-user state the agents
   share, `/tmp`, memory and swap, CI runners on the same host, moving a
   fleet to another host - before the agents' work needs it. The same skill
   has the guides for a Mac that runs CI (`technical/macos-ci.md`) and for
   reaching a machine from outside its network (`technical/vpn.md`).

### A macOS host

Every step of this document applies, with these differences.
`install-agent-fleet`'s `targets/macos.md` is how a Mac is reached and made
ready, and `/adding-an-agent` renders and installs each agent's jobs; neither
is restated here.

- **The machine**: Apple Silicon, and macOS 13 or newer (`targets/macos.md`
  section 1 says why). The fleet's shell scripts run under macOS's own
  `/bin/bash` 3.2 and its BSD userland (`CONTRIBUTING.md`, section 5).
- **Python**: Homebrew's `/opt/homebrew/bin/python3`, 3.11 or newer, runs every
  job; macOS's own `/usr/bin/python3` is older. `FLEET_PYTHON` names another
  interpreter, and `fleet install` refuses one older than 3.11.
- **Automatic login instead of lingering** (step 3): the agents' daemons are
  jobs in launchd's per-user domain, which exists only while that user is
  logged in at the console. So the agents user is the account the Mac logs in
  automatically, with FileVault off, or a restart waits at the unlock screen
  (`targets/macos.md` sections 4 and 5). `fleet install` refuses a Mac where
  the user has no such domain.
- **The agents root** (step 4) is outside the folders macOS privacy protection
  keeps a launchd job from reading (Desktop, Documents, Downloads and the like);
  `fleet install` refuses one inside them.
- **Jobs instead of units**: the daemons are LaunchAgents rendered from
  `systemd/*.plist.in` (`systemd/README.md`, "macOS: launchd"), and each agent's
  session and stall watchdog are rendered from the plist examples the closing
  checklist names. Every label starts with the host settings' `launchd_prefix`,
  `com.agent-fleet` by default. With an administrator the session and the
  watchdog are LaunchDaemons it installs root-owned, running as the agents user
  ("The two users"); `fleet status` and the checks read launchd.
- **Sign-in**: an agent whose session is a LaunchDaemon signs in only with a
  long-lived token or an API key, since a LaunchDaemon has no window server and
  no login Keychain: `/adding-an-agent` refuses a full login for it, and
  `/agent-revive` switches its account by token.

Not on macOS, and why:

- **agent-revive's tap-to-solve share**: x11vnc shares an X11 display, which
  macOS does not have. `share` exits 2 there, naming the human route
  (`/agent-revive` step 7e).
- **The stall watchdog's sandbox** (`ProtectSystem`, `ProtectHome`,
  `ReadWritePaths`, `NoNewPrivileges`): launchd has no namespacing. The watchdog
  runs as the agent's user, the boundary its session already has.
- **Restart back-off**: launchd waits a fixed 10 seconds before it restarts a
  daemon that exited, where its systemd unit backs off from 10 seconds to 5
  minutes.
- **A process's environment**: macOS shows another process's arguments, never
  its environment, so a daemon's config is verified from its job definition
  (`launchctl print`), not from the process.

## 2. The agent home layout

Every agent home is `<agents-root>/<agent-name>/`, laid out as `/agent` section
3 describes: personal secrets, workspaces, playground, config, state,
artifacts, blockers, and the agent's own checkout of the install repository.
`/adding-an-agent` creates one per agent in step 7.

## 3. Clone and install the fleet

With an administrator, the checkout is the administrator's and outside the
agents root (`bootstrap-target.sh` made `/opt/agent-fleet` for it), and each user
runs its own part; `fleet install` refuses a part run by the wrong user, and
the agents part a checkout the agents user could change:

```bash
# as <admin>:
git clone https://github.com/bitekas/agent-fleet.git /opt/agent-fleet
git -C /opt/agent-fleet checkout --detach <tag>
/opt/agent-fleet/bin/fleet install --agents-root <agents-root> --part checkout
# as <user>:
/opt/agent-fleet/bin/fleet install --agents-root <agents-root> --part agents --units refresh
```

With no administrator, one user runs both parts at once:

```bash
git clone https://github.com/bitekas/agent-fleet.git <agents-root>/fleet
git -C <agents-root>/fleet checkout --detach <tag>
<agents-root>/fleet/bin/fleet install --agents-root <agents-root> --units refresh
```

`--part checkout` enables the commit hooks on the checkout, runs `npm ci` in
each of its Node sub-packages (every directory holding a tracked
`package-lock.json`: a skill's, and the pinned opencode in `systemd/opencode`)
and makes the tracked files and directories read-only, and, the first time,
writes the identities `fleet upgrade` trusts (below); `--part agents` creates
the claims directory and renders the units. Every part writes its own user's
host settings and `~/.local/bin` (below), so the administrator, who runs
`fleet upgrade`, has `fleet` and the pinned gitleaks the upgrade's leak check
runs as much as the agents user has.

**The identities `fleet upgrade` trusts** for its outside-work refusal are
`~/.config/agent-fleet/identities.json` of the checkout's owner (beside its host
settings), never an install manifest, which the agents user may edit. The first
`fleet install --part checkout` (or `--part all`) writes it from the installs'
`upstream.identity` it can read, and `fleet identities --add <email>`, as the
checkout's owner, adds one: on a new host, before any agent exists, add the
install manifest's `upstream.identity.email` that way. A manifest identity the
file lacks is ignored, and the upgrade names it. With no file, one user owning
both the checkout and the agents root trusts the manifests, as nothing there
could keep the agents from editing either; with an administrator a contributing
host's upgrade is refused until the file exists (section 9). Nothing the fleet runs writes into the
checkout: Python writes no bytecode there (`PYTHONDONTWRITEBYTECODE` in every
unit and in `fleet`'s own runs).

`fleet install` creates the claims directory when it is absent, writes the
host settings file (`~/.config/agent-fleet/host.json`: agents root, fleet
checkout, claims directory), enables the commit hooks on the checkout, makes
its tracked files and directories read-only, installs its Node sub-packages
(above), fetches gitleaks at the pinned version into `~/.local/bin`, links
`~/.local/bin/fleet`, removes any other link there to the checkout's
`bin/<the link's own name>` (a command the fleet does not have), and renders
the user units `--units` names: `refresh` the refresh timer, which it enables; `all`
also the daemons' unit templates, which need an agent home holding its checkout
of the install repository, so `/adding-an-agent` runs it with the first agent
(step 7); `none` nothing. It never writes under /etc, it refuses to run from a
linked worktree, and running it again prints `nothing changed`.

Last, it asks your own login shell, started as a fresh login starts it,
whether `fleet` finds this checkout's command. When it does not - Ubuntu's
default `~/.profile` puts `~/.local/bin` on the PATH only if it existed at
login, macOS's profiles never do - it exits 1 with a `FINDING:` line ending in
the exact command that adds the line to the profile your shell reads (for
bash on Ubuntu, `printf '%s\n' 'export PATH="$HOME/.local/bin:$PATH"' >>
~/.profile`); run it, log in again, and `fleet` is found. When a fresh login
finds it and the shell you ran the install from does not yet, a `NOTE:` says
so: a new login finds it. The profile is yours, so install never edits it.
`fleet status` reports the same check as a row.

The read-only checkout has two consequences:

- **A copy keeps the mode of its source**, so a `cp` out of the checkout is a
  0444 file that the first edit, or the first daemon write, refuses. Every copy
  step here and in the skills' instructions sets the mode instead:
  `install -m 644 <src> <dst>` for a file people edit, `install -m 600` for a
  daemon config or anything else only its owner reads.
- **Removing a clone** - a trial clone, a retired host - needs its write bits
  back first: `chmod -R u+w <clone> && rm -rf <clone>`.

## 4. The install manifest

The install repository is the one the agents work in; every agent home holds a
checkout of it at `<project-dir>`. **It is a git repository**: the fleet finds
the manifest as `.claude/fleet.json` at the top of the git work tree it runs in
(from outside one, through the agent's `CLAUDE_CONFIG_DIR`), so a plain
directory holding the file resolves nothing. If your agents have no repository
yet, `git init` one. A repository takes the fleet by being adopted, from its
top level:

```bash
fleet adopt .
```

`fleet adopt <project>` writes `.claude/fleet.json` from
`templates/fleet.example.json` when the repository has none, and never over an
existing one. It merges the fleet's session check into `.claude/settings.json`,
keeping every key and hook already there, and refuses a settings file that is
not valid JSON. A repeat prints `nothing changed`. The session check is a
SessionStart hook: every session started in the repository runs it, and it puts
one notice into the session when the fleet is missing on the host, older than
the manifest's `fleet.min_tag`, or not linked for the session's config
directory, and nothing otherwise (`CONVENTIONS.md`, "Adopted projects"). An
interactive session runs it once the folder's workspace trust dialog is
accepted; a `claude -p` session runs it at once.

Replace every value of the manifest except `skills`, which `fleet skills` sets
(below); each `_comment` says what it is. Then, from that checkout,
`fleet settings` prints the resolved settings with the fleet defaults applied.
`fleet settings` refuses a manifest with an unknown, mistyped or missing key, a
value still in the template's placeholder form (one `<...>` with a space
inside), or a convention or `upstream.deny_list` that names a file that is not
there (a convention skill is the checkout's own `.claude/skills/<name>/SKILL.md`,
or a fleet skill that `skills` lists and the fleet has; a doc path holding a
`<placeholder>` is not followed), by naming the key.

- **`skills`** is the fleet skills your agents link. Set `transports` first:
  `fleet skills` reads the required skills from `transports.enabled`. Then
  choose them with `fleet skills` (section 5, "Choose the skills") before you
  run `fleet settings`, which accepts a convention naming a fleet skill only
  once `skills` lists it.
- **`conventions`** is the slot for your development process (`CONVENTIONS.md`).
  For a skill group you take, set each key the group's `conventions` names
  (`templates/skill-groups.json`) to that value; a group whose `conventions` is
  empty, such as figma-screens, sets none. Any other key, or one you keep your
  own, points at one of your own skills or documents, or is left `null`: then
  you have no such convention, and the skills that read it skip that step and
  say so.
- **`house_rules`** are the fleet's writing and cadence defaults; change only
  what you want different (`CONVENTIONS.md`).
- **`upstream`** matters only if your agents contribute to the fleet:
  `deny_list` names your private deny list for the commit gate, or is `null`
  when you have no private values.
- **`fleet_updates`** names the one agent that checks every week for a newer
  fleet release (`owner`) and the chat address of the person it asks to apply
  one (`notify`). Leave both `null`: `/adding-an-agent` writes them with your
  first agent (section 7).
- **`fleet_admins`** names the people who may shut the whole fleet down,
  with or without its machine (`/fleet-shutdown`), or have the machines updated
  (`/update-stack`), each by `name` and chat `id` (`<transport>:<user id>`). Left
  empty, nobody may.

Commit `.claude/fleet.json` and `.claude/settings.json` in the install
repository. They are the install's, and they stay there.

## 5. The skills, and each one's install

Every command here runs on the fleet's host, from a checkout of the install
repository there: a skill's check, and a "Record the install" step, measure the
machine they run on.

**Choose the skills.** `fleet skills` lists every skill of the fleet: whether
the install selects it (`yes`, `no`, or `required` for `chat-transport` and
each enabled transport's skill), what its install takes (`nothing`, `values`
or `steps`) and, for a selected skill, its state. Set the selection one of two
ways:

```bash
fleet skills --ask                           # on a terminal: one prompt per skill, a skill group as one
fleet skills --select <name>,<name>,<name>   # the whole list, in that order
```

`--ask` asks for every skill that is not required, and for each group of
`templates/skill-groups.json` as one item, each answer defaulting to the
current selection; without a terminal it refuses. A group with a `requires`
list there, such as figma-screens, is offered only when your answers take
every skill it requires, and otherwise one line says which are missing: when
you answer no to a skill the group requires, the group's selected skills leave
the selection too, and that line names them. `--ask` refuses, before any
prompt, a manifest that already takes a group's skill without what that group
requires; fix that with `--select`. Either way only the manifest's `skills`
changes, a name the fleet has no skill for, a list without a required skill,
or a list taking a group's skill without the skills that group requires is
refused with nothing changed, and the `## Install` section of each skill it
added is printed. A group you take also fills conventions keys, which you set
by hand (section 4). A selected skill of a group with `requires` reads `not
configured` until each skill it requires is itself configured, or has nothing
to install, the line naming which.

**Install each selected skill** that `fleet skills` reports neither
`configured` nor `nothing to install`, by the `## Install` section at the end
of its `SKILL.md`:

- **Asks for** is what you supply: each value, credential or choice.
- **Writes** names every file the install writes. A `CONTEXT.md` or
  `config.json` named with no other place is in the skill's install context,
  which `fleet where <skill>` prints (`<install root>/.claude/skills/<skill>/`).
  A `config.json` is the skill's `config.example.json`, copied with `install -m
  644` and every placeholder replaced; a `CONTEXT.md` is prose, holding what
  the skill's `SKILL.md` says its context holds.
- **Steps** is the skill's `installation/INSTRUCTION.md`, when it has one. Do
  now only its install-wide steps: a step that needs an agent - its home, its
  own credential, its own daemon - waits for section 7, and the instruction
  opens by saying which of its steps those are. A step only a person can do,
  such as a token made in a vendor's console, is that person's, and the rest
  goes on meanwhile.

Do only what is missing: a file already there is kept as it stands, and a
skill whose remaining `not configured` reason is a per-agent leg is not redone
here, because that leg cannot pass before the agent exists: section 7 finishes
it, and `fleet skills <agent-name>` checks it.

`tests/fixtures/install/.claude/skills/<skill>/`, where it exists, holds a
worked `CONTEXT.md` and `config.json` with synthetic values.

**Then run `fleet skills` again**, until it exits 0 or every skill it reports
`not configured` waits only for a per-agent step (section 7) or a person's
step. A skill is `configured` when its `installation/check` exits 0, or, with
no check, when every file its Install section writes is there. Nothing marks a
skill configured by hand: the state is measured again on every run. A skill
taken later goes the same way: `fleet skills --ask`, or `--select` with the
current list and the new names; its Install section; `fleet.min_tag` raised to
a release that carries it; and, once that is committed, `fleet link
<agent-name>` and its per-agent steps for each agent (section 7).

**A daemon's config is not in the install context.** It is one file per agent,
in the agent's config directory, at the name its unit reads, and section 7
writes it: `<home>/config/scheduler.json` for the scheduler,
`<home>/config/<watch.job>.json` for each working chat transport's watcher
(`<home>/config/slack-watch.json` for Slack), and for the stall watchdog
`/etc/agent-fleet/stall-watchdog/<agent-name>.json`, root's, where an
administrator installs it ("The two users"), else
`<home>/config/stall-watchdog.json`. `systemd/README.md`,
"What runs", is the table the daemon units are rendered from, and
`python3 <fleet>/systemd/agent-daemons.py jobs --json` prints it.

A config names a credential's PATH; the credential itself is a file of its own,
mode 600, in a secrets directory, and never in the repository. A skill's install is recorded
by the command its instruction's "Record the install" step gives, which reads
the version from that skill's `SKILL.md`; never write that file by hand.

### The task tracker

With `task-tracker`, every request that becomes work has one task a person can
open, and an agent's reply gives that task's code, linked. Set it up with the
other skills, before the first agent takes work: **propose Notion**, where the
skill's own tool creates the database, its fields and its overview after a dry run
the person has seen; **any other tracker works**, with its fields' names in the
skill's `config.json`. `/task-tracker`'s `installation/INSTRUCTION.md` has both. An
install that wants no tracker leaves the skill out of `skills`, and no agent
mentions one.

### The hours a ticket takes

With `process-statistics`, agents record each step of a ticket as it happens, and a
nightly run writes the hours, the review rounds and the engineer's model on the ticket.
It needs a Notion `task-tracker` and `availability`. Set it up after both, by its
`installation/INSTRUCTION.md`: seventeen fields in the tracker, which a person sees
before they are made, one database per install, a call in every script in which tests
wait, and one scheduled task of one agent. It can also measure how busy the install's
machines are (its section 6), and copy every hour what a page of the statistics shows (its section 7). An install that does not want it leaves the
skill out of `skills`, and no agent records anything.

## 6. The knowledge store

Install `/knowledge-base` by its `installation/INSTRUCTION.md`: the store root
is a directory outside every agent home and its own git repository, never
nested inside another checkout, holding `templates/knowledge-store/index.md` as
its only file. `examples/knowledge-base/` shows what a filled store looks like;
nothing from it is copied in.

## 7. Add each agent

Load `/adding-an-agent` in a Claude Code session and follow it, once per agent;
it acts on the host over SSH, or on the machine it runs on. It is the authority
for every step of adding one: the interview, the charter from a template in
`templates/personas/`, the home, the empty config directory and its sign-in (a
long-lived token from `claude setup-token` by default, which makes model
requests only - Remote Control needs the full-login option; an agent on the
opencode harness signs in with its provider's API key), every secret taken
in without being printed, the chat app, the daemon configs, the per-agent steps
of the skills section 5 installed (each one's Install section says which),
`fleet link`, the daemon user units, the agent's own unit from
`templates/claude-agent.service.example` (on macOS
`templates/claude-agent.plist.example`; an opencode agent's, Linux only, from
`templates/opencode-agent.service.example`) and its stall watchdog from
`/stall-watchdog` (system units the administrator installs, "The two users"),
the health check, the privilege check, and a test message that proves the
agent hears its channel. With the install's first agent it also writes
`fleet_updates` (section 4), and it moves `fleet_updates.owner` to a health
doctor added later.

## 8. Check until clean

```bash
fleet check-all <agent-name>   # every linked skill's installation/check, one table
fleet status <agent-name>      # links, tag, session check, charter step pointers, daemons, watchdog; exit 1 on any drift
fleet skills <agent-name>      # each selected skill's install state, a skill with no check included; exit 1 while one is not configured
```

Repeat for every agent until each table is clean, `fleet status` exits 0,
`fleet skills <agent-name>` exits 0 or reports `not configured` only for a
person's step,
and the privilege check ("The two users") exits 0 - or 4, UNPROTECTED, on a
host with no administrator, or 5, SUDO ACCEPTED, on one whose agents user you
gave sudo ("Giving the agents user sudo").

To see an agent's own screen, run `fleet attach <agent-name>` as the agents
user: it opens the agent's Claude Code session in your terminal, and what you
type goes into its prompt; `--read-only` watches without sending a key. Detach
with the tmux prefix then `d` (`Ctrl-b d` by default). With no agent it lists
the agents whose session is live.

`fleet status` reads this machine's systemd - the user's manager and the
system's, read-only - whatever `HOME` it runs under; on macOS, launchd's user
and system domains. A trial install on a host that already runs a fleet
therefore reports that host's units of the same names.

## 9. Upgrading

```bash
fleet check-update               # UP-TO-DATE <tag> (exit 0), or UPDATE <tag> -> <newer> (exit 1) and what changed
fleet upgrade <tag>              # refuses a dirty checkout, an untagged or failing commit
fleet upgrade <tag> --rollback   # to an older tag
```

`fleet check-update` changes nothing. It compares the release the checkout is
on with the newest release origin publishes and, when there is a newer one,
prints the command that applies it and that release's `CHANGELOG.md` entries
since yours; any user may run it. It ends `NO VERDICT: <why>` (exit 3) when it
cannot tell, never `UP-TO-DATE`. The install's `fleet_updates.owner` agent runs
it every week and asks `fleet_updates.notify` to upgrade while a newer release
waits (the `agent` skill, section 9).

Run it at a login shell of the checkout's owner, where `fleet install` put
`fleet` (section 3). A command sent over SSH (`ssh <host> '<command>'`) runs
without the login profile, so there it is `<fleet>/bin/fleet upgrade <tag>`.
It needs no environment variable when the installs are under the agents
root: its leak check judges the release's commits in one run by the private
deny lists of every install there (`upstream.deny_list`) together, printing
which `deny#` lines are whose, and by the public patterns alone only where no
install has a list (each sets it to null or declares no `upstream`), saying
which. No install in sight (one outside the agents root is named with
`FLEET_CONTEXT_ROOT=<its checkout>`), an agent home holding two installs, a
list the gate refuses on its own (no entry) or the checkout's owner cannot
read, or an install that declares `upstream` without `deny_list` stops it with
nothing changed.

The upgrade runs the code of the release the checkout is on, so a checkout at
v5.0.0 or older takes one upgrade the long way, as the checkout's owner: that
release finds no deny list from a plain login, and its `--part checkout`
installs neither `fleet` nor gitleaks for the administrator. Up to v5.0.2 the
upgrade also writes the checkout with your shell's umask, so run it from a
shell with the default umask 022: under 077 every file it changes is closed to
the agents user until a `chmod -R go+rX`. Later releases set the umask
themselves.

```bash
mkdir -p ~/.local/bin && bash <fleet>/tools/leak-gate/install-gitleaks.sh ~/.local/bin
f=$(mktemp) && awk 1 <each install's deny list> > "$f"
FLEET_LEAK_DENY_FILE="$f" <fleet>/bin/fleet upgrade <tag>
rm -f "$f"
<fleet>/bin/fleet install --agents-root <agents-root> --part checkout
```

`mktemp` makes a file only you can read, which the joined private values
need. `awk 1` joins the lists line by line (`upstream.deny_list` in each
install's `.claude/fleet.json`, relative to the install). On a host whose
installs have no list, the joined file is one random line, which no file can
hold: `printf 'sub:%s\n' "$(openssl rand -hex 16)" > "$f"`. A fixed line
written here would match this guide itself. With no administrator the last
line has no `--part checkout`. It ends with a
`FINDING:` when your login shell does not find `fleet` (section 3); after the
line it names and a new login, `fleet upgrade <tag>` is the whole command.

Skill text takes effect at once in every running session, daemons at the
refresh timer's next run, and watchdogs within one cycle; no session restarts.
`fleet upgrade` runs as the checkout's owner - the administrator, or with no
administrator the one user - and refuses anyone else, naming the owner; it needs
no root. It reads every install's manifest under the agents root, so the
administrator must be able to read that directory (it says so, changing
nothing, when it cannot). An install's `fleet.min_tag` is read from its manifest
as it stands: an edited floor can only make an upgrade go on or stop, and the
person runs it. On a host whose agents contribute to the fleet (an install
declares `upstream`, or the identities file names anyone) it refuses a commit
whose author or committer is not a trusted identity, as outside work for the
repository owner to review, and refuses outright while it trusts no identity,
naming `fleet identities --add`. A host whose agents do not contribute skips
that check, saying so, and trusts the release tag: annotated, published on
origin, on `main`, CI green and clean in the leak backstop. Its one root step is
the administrator's, and only when the release changed a file the system units
were rendered from - `templates/claude-agent.service.example`,
`templates/opencode-agent.service.example`, or the stall watchdog's unit
example or `config.example.json`; on macOS
`templates/claude-agent.plist.example` or the watchdog's plist example or its
`installation/render-plist.py` in their place: re-render each agent's unit
or watchdog by `/adding-an-agent` section 5 step 6 or 7 and install it with the
root command that prints. A unit installed again restarts nothing; its new
shape applies at the next restart.
`fleet status` reports a link in the `~/.local/bin` of the user running it
to a command the upgraded checkout does not have as drift, naming that user's
`fleet install` line, which removes it: the administrator's
`--part checkout`, the agents user's `--part agents`, or with no
administrator the one user's `fleet install --agents-root <agents-root>`. The
same line, run after an upgrade, also fetches gitleaks again when the release
pinned another version.
For a MAJOR tag, try one agent first: `fleet link <agent-name> --from <a worktree
at the tag>` and `fleet pin-daemons <agent-name> --from <same>`, then upgrade
the host and return that agent with `fleet link <agent-name>` and
`fleet pin-daemons <agent-name> --clear`.

## Closing checklist

Every placeholder an install fills, by file. Tick a line when the file holds a
real value for every key it names, except a key its line says keeps the
example's value or stays out of the file.

**`.claude/fleet.json`**, from `templates/fleet.example.json`:

- [ ] `schema`
- [ ] `fleet.repo`, `fleet.min_tag`
- [ ] `skills`
- [ ] `transports.enabled`, `transports.default`
- [ ] `conventions.definition_of_done`, `conventions.feature_checklist`,
      `conventions.branch_naming`, `conventions.workspace`,
      `conventions.release`, `conventions.environments`,
      `conventions.people_notes`
- [ ] `house_rules.questions_per_message`
- [ ] `house_rules.blocker_chase.every_minutes`, `house_rules.blocker_chase.tz`,
      `house_rules.blocker_chase.days`, `house_rules.blocker_chase.start`,
      `house_rules.blocker_chase.end`, `house_rules.blocker_chase.wait_minutes`,
      `house_rules.blocker_chase.can_minutes`
- [ ] `house_rules.state_the_fact`
- [ ] `house_rules.times.cities[].name`, `house_rules.times.cities[].tz`
- [ ] `house_rules.ascii_skill_prose`
- [ ] `secrets.legacy_env`, `secrets.default_dir`
- [ ] `upstream.identity.name`, `upstream.identity.email`,
      `upstream.deny_list`, `upstream.outside_pr_reviewer`
- [ ] `fleet_updates.owner`, `fleet_updates.notify` - keep the example's null
      until the first agent: /adding-an-agent writes both (section 7)
- [ ] `fleet_admins` - one entry per person, their name and chat id; an empty
      list means nobody may shut the fleet down

**Each skill's `config.json`**, from that skill's `config.example.json`, for
every skill in the manifest's `skills` that ships one: every key the example
carries outside its `_`-prefixed keys (`_comment`, `_optional`), one line per
skill, and for a key the example marks `_optional`, when it is left out.

- [ ] `adding-an-agent` - none: it needs no config.
- [ ] `agent-revive` - `fleet.agents_home`, `fleet.tmux.tmpdir`,
      `fleet.tmux.target`, `fleet.systemd_unit`, `fleet.daemons[].name`,
      `fleet.daemons[].pattern`, `accounts.pool_file`, `accounts.lease_file`,
      `accounts.ledger_file`, `accounts.handover_ledger_file`,
      `accounts.tokens_dir`, `accounts.profiles_dir`,
      `accounts.exclude[].username`, `accounts.exclude[].reason`,
      `recovery.mailbox`, `share.vnc_port`, `share.web_port`,
      `share.funnel_port`, `share.novnc_dir`, `share.page`, `share.minutes`,
      `share.tailscale`
- [ ] `architecture-map` - `design.packages_dir`
- [ ] `availability` - `hours.file`, `absences.file`, `absences.writer`,
      `default_hours.time_zone`, `default_hours.days`, `default_hours.hours`,
      `announcements.address`
- [ ] `definition-of-done` - `repo.landing_branch`,
      `repo.dev_stack_command`, `repo.deploy_command`, `e2e.runner`,
      `e2e.specs_dir`, `process.consistency_scan_prompt`, `checklist.dir`,
      `checklist.waivers`, `checklist.permalink_pattern`, `review.dir`,
      `review.text_paths`, `review.ci_authors`; for an install with
      a shared checkout `repo.worktrees_dir`, and for one without, that key
      left out; for a project whose
      screens are built from a design file `figma.file_key`,
      `figma.pages.current`, `figma.pages.incoming`,
      `figma.deletion_marker_prefix`, `figma.in_build_marker_prefix` and
      `figma.registry_probe` (null when it has no registry probe), and for one
      without, `figma.file_key` null
- [ ] `device-emulators` - `project.name`, `project.artifact_prefix`,
      `platforms.enabled`, `build.script`, `build.dev_script`,
      `build.dev_client_service`, `build.env_config_script`,
      `build.default_env`, `build.method_metro`, `build.method_embedded`,
      `build.ports_artifact`, `build.metro_port_key`, `ios.sim_artifact`,
      `ios.device_type`, `ios.device_type_id`, `ios.dev_menu_onboarding_key`,
      `ios.xcode_min_major`, `ios.sweep_extra_device_types[].name`,
      `ios.sweep_extra_device_types[].id`, `ios.remote.host`,
      `ios.remote.user`, `ios.remote.workdir`, `android.hypervisor_probe`,
      `android.apk_artifact`, `android.aab_artifact`, `android.avd.default`,
      `android.avd.compat`, `android.sweep_short_screen.size`,
      `android.sweep_short_screen.density`, `android.jdk_min_major`,
      `keystore.dir`, `metro.host_cmd`, `ci.eas_token_env`,
      `docs.build_machine_components`, `device_e2e.driver`,
      `device_e2e.driver_path`, `device_e2e.runner`, `device_e2e.flows_dir`
- [ ] `e2e-suite` - `e2e.runner`, `e2e.specs_dir`, `e2e.projects.parallel`,
      `e2e.projects.serial`, `e2e.projects.exclusive`, `e2e.verdict.pass`,
      `e2e.verdict.fail`, `e2e.exclusive_tag.tag`, `e2e.workers_env_var.name`,
      `e2e.workers_env_var.default`, `e2e.artifacts.root`,
      `e2e.artifacts.root_env_var`, `e2e.lock.dir_env_var`,
      `e2e.lock.dir_default`, `e2e.lock.lock_file`, `e2e.lock.holders_dir`,
      `e2e.lock.timeout_env_var`, `e2e.lock.timeout_default_s`,
      `e2e.lock.heartbeat_env_var`, `e2e.lock.heartbeat_default_s`,
      `e2e.lock.timeout_exit_code`, `e2e.lock.share_flag`,
      `e2e.lock.share_workers_env_var`, `e2e.lock.share_workers_default`,
      `e2e.lock.library`, `e2e.ports.slot_artifact`, `app.navigation_calls`,
      `app.route_table`, `checks.commands`; optional, each block whole or not
      at all: `e2e.device.runner`, `e2e.device.flows_dir`, `e2e.device.driver`,
      `e2e.instrument_fault.marker`, `e2e.instrument_fault.declaration_module`,
      `e2e.instrument_fault.classifier`, `e2e.instrument_fault.teeth`,
      `e2e.instrument_fault.remeasure_workers`
- [ ] `figma-implement-screen` - `design.frame_width`,
      `design.frame_height`, `design.content_column_cap_pt`,
      `naming.screen_slug_template`, `naming.scale_fn`,
      `paths.screen_assets_dir_template`,
      `paths.component_assets_dir_template`, `paths.app_assets_dir`,
      `paths.theme_module`, `paths.routes_module`, `paths.ui_practices_doc`,
      `paths.content_column`, `paths.du_oracle`,
      `paths.truth_baseline_template`, `stack.flat_feed_env`,
      `exemplars.divergence_code_site`, `exemplars.divergence_config_site`,
      `exemplars.anchor`
- [ ] `figma-screen-reference` - `figma.file_key`, `figma.file_url_slug`,
      `figma.pages.incoming`, `figma.pages.current`, `figma.pages.drafts`,
      `figma.pages.scratchpad`, `figma.sections.canonical_name`,
      `figma.sections.current_final`, `figma.sections.incoming_final`,
      `figma.design_system_file_key`, `figma.design_font`,
      `figma.screen_width_px`, `figma.retired_file_keys`, `mcp.endpoint`,
      `mcp.credentials_path`, `repo.screens_dir`, `artifacts.dir`,
      `artifacts.tools_dir`, `artifacts.tree_schema`,
      `artifacts.baseline_suffix`, `artifacts.tamper_test`,
      `artifacts.cache_root`, `numbering.registry`
- [ ] `figma-workspace` - `files[].alias`, `files[].key`,
      `mcp.connector_name`, `tokens.read.path`, `tokens.write.path`,
      `tokens.content.path`, `names.token`, `names.cache_hours`,
      `post.prefix`, `state.dir`
- [ ] `fleet-shutdown` - `service.stop_command` (keeps its <unit> token, which
      the script fills) and `service.power_off_command`, each an empty string
      where the agents user has no sudo
- [ ] `google-spreadsheet` - `identity.agent`, `identity.subject_template`,
      `credential.key_path`, `api.sheets_base`, `api.drive_base`,
      `scopes.sheets`, `scopes.drive`
- [ ] `knowledge-base` - `store.root`
- [ ] `machine-setup` - `restart_exemption.units`,
      `restart_exemption.containers`, `tmp.min_size_gib`, `tmp.min_inodes`,
      `swap.min_gib`, `tmp_sweep.timer`
- [ ] `notion-workspace` - `workspace.name`, `workspace.id`,
      `mcp.connector_name`, `mcp.acts_as.name`, `mcp.acts_as.email`,
      `mcp.acts_as.user_id`, `bot.name`, `bot.user_id`, `bot.owner_user_id`,
      `token.path`, `oauth.credentials_path`, `oauth.redirect_uri`
- [ ] `rate-graphic` - `ratings_log.path`,
      `credentials.service_account_key_path`, `secret.name`, `secret.project`,
      `api.base`
- [ ] `release` - `repo.landing_branch`, `repo.release_branch`,
      `repo.rc_branch_prefix`, `release.version_file`,
      `release.design_packages_dir`
- [ ] `repo-and-environments` - `environments.selector_var`,
      `environments.dev_machine`, `environments.shared_dev`, `environments.live`,
      `environments.live_copy` (omitted where the install has no such
      environment), `repo.slug`, `repo.landing_branch`,
      `repo.default_branch`, `branches.<branch>`; for an install with a shared
      checkout `repo.root` and `repo.worktrees_dir`, and for one without, both
      left out
- [ ] `restart` - `service.unit`, `service.reattach_command` (each keeps its
      <agent> token, which the reading agent fills),
      `service.reboot_command`, `stack.teardown_command`,
      `stack.stray_process_patterns`
- [ ] `scheduled-tasks`, one file per agent - required:
      `owner.claude_config_dir`, `db.path`, `defaults.tz`; optional, both or
      neither: `requester.directory_file`, `requester.directory_key`; every
      other key stays out of the file, because the scheduler carries its default:
      `db.busy_timeout_secs`, `loop.tick_secs`,
      `loop.max_active_tasks`, `loop.max_fires_per_tick`,
      `loop.resync_lag_secs`, `eval.timeout_secs`, `eval.max_errors`,
      `eval.max_due_slots`, `emit.max_line_chars`, `emit.reason_chars`,
      `emit.requester_chars`, `emit.title_chars`, `emit.min_interval_secs`,
      `emit.replay_grace_secs`, `emit.replay_max`,
      `emit.alert_min_interval_secs`, `requester.id_pattern`,
      `add.simulate_days`, `add.fires_per_day_warn`,
      `retention.auto_archive_days`, `retention.runs_per_task`,
      `retention.purge_days`
- [ ] `slack-communication` - `workspace.domain`, `workspace.team_id`,
      `bot.user_id`, `bot.handle`, `bot.display_name`, `token.path`,
      `owner.claude_config_dir`, `state.dir`, `state.prefix`, `poll.poll_secs`,
      `poll.sweep_secs`, `poll.sweep_budget`, `poll.rediscover_secs`,
      `poll.recent_join_window_secs`, `poll.dm_baseline_window_secs`,
      `socket.app_token_path`, `socket.poll_secs`,
      `slack.api_base`, `known_users.<user-id>`
- [ ] `soft-restart` - `service.unit` (keeps its <agent> token, which the
      reading agent fills),
      `stack.teardown_command`, `return.expected_minutes`; for a fleet with
      a health agent `health_agent.name` and `health_agent.address`, and
      for one without, that block left out
- [ ] `stall-watchdog`, one file per agent - `tmux.tmpdir`, `tmux.target`,
      `stall.stall_secs`, `stall.poll_secs`, `stall.idle_tail_lines`,
      `stall.known_prompts[].name`, `stall.known_prompts[].match`,
      `stall.known_prompts[].keys`, `stall.known_prompts[].notice`,
      `state.dir`, `state.prefix`, `owner.claude_config_dir`; keep the
      example's value unless the terminal UI changed: `stall.prompt_patterns`,
      `stall.idle_patterns`, `action.deny_key`, `action.notice`; for an agent
      on the opencode harness, `capture.kind` set to opencode, `opencode.url`,
      `opencode.password_file` and `opencode.session_file`, with the tmux keys
      left out (the stall-watchdog skill, "On an opencode agent")
- [ ] `task-tracker` - `tracker.kind`, `tracker.url`,
      `code.no_release_prefix`; for Notion `notion.database_id` and
      `notion.overview_view_id`, for any other tracker `other.fields_command`,
      the other block left out; for a tracker with status steps of its own
      `status_options.to do`, `status_options.merged` and
      `status_options.released`; what the tracker calls each field:
      `fields.code`, `fields.short_description`, `fields.description`,
      `fields.requested_by`, `fields.approved_by`, `fields.owner`,
      `fields.acceptance_tester`, `fields.status`, `fields.merged_at`,
      `fields.merged_to`,
      `fields.target_version`, `fields.complexity`, `fields.effort`,
      `fields.impact`, and where they are kept `fields.request_link` and
      `fields.request_wording`;
      where the hours of a ticket are measured
      `statistics_fields.engineer_models`,
      `statistics_fields.engineer_reasoning_effort`,
      `statistics_fields.plan_writing_hours`,
      `statistics_fields.plan_review_hours`,
      `statistics_fields.plan_review_rounds`,
      `statistics_fields.implementation_hours`,
      `statistics_fields.code_review_hours`,
      `statistics_fields.code_review_rounds`,
      `statistics_fields.test_queue_hours`,
      `statistics_fields.test_running_hours`, `statistics_fields.tests_by_phase`,
      `statistics_fields.steps_in_order`,
      `statistics_fields.lines_of_code_changed`, `statistics_fields.tokens_used`,
      `statistics_fields.waiting_for_people_hours`,
      `statistics_fields.waiting_for_people_working_hours` and
      `statistics_fields.measurement_notes`
- [ ] `process-statistics` - `report_after_days`, `test_phases[].pattern`,
      `test_phases[].phase`, where lines of code are counted
      `lines_of_code.long_lived_branches`, `lines_of_code.tests` and
      `lines_of_code.not_counted`, and where the tracker has them
      `copied_fields.blocked`, `copied_fields.rank`, `copied_fields.readiness`,
      `copied_fields.product_roadmap`, where machines are measured
      `machines[].name`, `machines[].storage_path`, `machines[].ssh`, and where a page
      of the statistics is wanted `finder_of_a_bug.found_by`, `landed_work.branch`,
      `landed_work.agent_in_first_line`, `landed_work.kinds[].pattern`,
      `landed_work.kinds[].kind`, `server_releases.workflow`, `server_releases.branch`,
      `server_releases.job`, `server_releases.version_file`, `server_releases.version`,
      `server_releases.name`, `server_releases.files`, `page.bug_code_pattern`,
      `page.dropped_name_pattern`,
      `page.kinds_of_tests.e2e`, `page.kinds_of_tests.unit`, `page.kinds_of_tests.phones`,
      `page.kinds_of_tests.attacks`, `page.planted_mistakes`,
      `page.reviewing_agent_kinds`, `page.attacking_agent_kinds`,
      `page.waiting_for_a_tester.statuses`, `page.ticket_link`,
      `page.message_link`, `page.may_open[].name`, `page.may_open[].devices`
- [ ] `tooling-index` - `packages.ecosystem`, `packages.add_command`,
      `packages.fix_command`, `packages.doctor_command`, `tooling.scratch_dir`
- [ ] `update-stack` - `drain_minutes`; per machine `machines[].name`,
      `machines[].reach`, `machines[].os`, `machines[].root`,
      `machines[].update`, `machines[].proof`, `machines[].console`, and
      where they apply `machines[].guest`, `machines[].before`,
      `machines[].brew`, `machines[].hold`, `machines[].owner`,
      `machines[].owner_password_file`, `machines[].back_minutes`; per CI
      runner `runners[].repo`, `runners[].name`, `runners[].machine`,
      `runners[].drain`, `runners[].unit` for a one-job slot
- [ ] `verify-screen-vs-figma` - `figma.file_key`, `figma.pages.current`,
      `figma.pages.incoming`, `figma.pages.scratchpad`,
      `repo.landing_branch`, `paths.oracle_dir`, `paths.screen_configs_dir`,
      `paths.dependency_root`, `paths.frame_registry`
- [ ] `web-hierarchy-server` - `server.host`, `server.cap_kb`,
      `server.preferred_ip_prefix`, `transcripts.config_dir`,
      `transcripts.projects_subdir`, `identities.file`, `packages.repo_root`,
      `packages.dir_pattern`, `labels.root_owner`,
      `fleet.by_config_dir.<config-dir-key>`, `servers.<unit-name>.config_dir`,
      `servers.<unit-name>.port`
- [ ] `worktree-workflow` - `repo.landing_branch`, `repo.install_command`,
      `repo.dev_stack_command`, `environments.dev_machine`,
      `environments.shared_dev`, `environments.live`, `environments.live_copy`
      (omitted where the install has no such environment), `naming.branch`,
      `naming.subject`, `naming.slug_case`, `naming.types.<type>`; for an
      install with a shared checkout `repo.root` and `repo.worktrees_dir`, and
      for one without, both left out

**Each charter**, `.claude/agents/<agent-name>.md`, from a persona template:

- [ ] the five the `/adding-an-agent` interview fills: `<agent-name>`,
      `<Agent-Name>`, `<agent-role>`, `<agent-voice>`, `<answers-to>`
- [ ] the ones each template's opening comment lists, filled by hand:
      `<transport-skill>`, `<watch-job>` (every template); `<peer-agents>`,
      `<escalation-order>` (lead engineer); `<revive-channel>`,
      `<agents-root>` (health doctor); `<agents-channel>`, `<intake-agents>`,
      `<agents-root>` (root orchestrator); `<peer-agents>` (QA engineer,
      graphic designer); `<peer-agents>`, `<review-requesters>`,
      `<design-home>` (architect)

**Each agent's session unit**, from `templates/claude-agent.service.example`:

- [ ] `<agent-name>`, `<Agent-Name>`, `<agents-root>`, `<fleet>`,
      `<project-dir>`, `<watch-job>`, `<watch-config-env>`, `<uid>`,
      `<agents-user>`, `<auth-mode>`

**Each opencode agent's session unit**, from `templates/opencode-agent.service.example`:

- [ ] `<agent-name>`, `<Agent-Name>`, `<agents-root>`, `<fleet>`,
      `<project-dir>`, `<watch-job>`, `<watch-config-env>`, `<agents-user>`,
      `<port>`, `<model>`, `<variant>`, `<spend-limits>`

**On macOS, each agent's session job**, from `templates/claude-agent.plist.example`,
by `/adding-an-agent` section 5 step 6, through the stall-watchdog skill's
`installation/render-plist.py --job session`:

- [ ] `<launchd-prefix>`, `<agent-name>`, `<Agent-Name>`, `<agents-root>`,
      `<fleet>`, `<project-dir>`, `<watch-job>`, `<watch-config-env>`,
      `<auth-mode>`, `<python>`, `<path>`, which the renderer derives from where
      tmux, `claude` and `<python>` are and follows with `/opt/homebrew/bin`,
      `/usr/local/bin` and the system directories, and in the system form
      `<agents-user>`
- [ ] `<uid>` stays: it is only in the opening comment, which the step does
      not fill

**Each agent's stall-watchdog unit**, from `.claude/skills/stall-watchdog/installation/agent-stall-watchdog.service.example`:

- [ ] `<agent>`, `<user>`, `<checkout>`, `<fleet>`, `<agents-root>`,
      `<state dir>`, `<tmux-dir>`

**On macOS, each agent's stall-watchdog job**, from `.claude/skills/stall-watchdog/installation/agent-stall-watchdog.plist.example`,
by `/adding-an-agent` section 5 step 7, through the skill's `installation/render-plist.py`:

- [ ] `<launchd-prefix>`, `<agent>`, `<user>`, `<checkout>`, `<fleet>`,
      `<agents-root>`, `<state dir>`, `<tmux-dir>`, `<python>`, and `<path>`,
      which the renderer derives from where tmux and `<python>` are
- [ ] `<rendered>`, `<uid>` stay: they are only in the opening comment's
      commands, which the rendered file does not keep

**The unit of the process statistics' hourly backup**, from `.claude/skills/process-statistics/installation/process-statistics-backup.service.example`,
by the `sed` in its `installation/INSTRUCTION.md` section 5:

- [ ] `<agent-home>`, `<fleet>`

**The unit of the process statistics' hourly copy for a page**, from `.claude/skills/process-statistics/installation/process-statistics-copy.service.example`,
by the `sed` in its `installation/INSTRUCTION.md` section 7:

- [ ] `<agent-home>`, `<fleet>`

**The unit that measures the machines**, from `.claude/skills/process-statistics/installation/process-statistics-measure.service.example`,
by the `sed` in its `installation/INSTRUCTION.md` section 6:

- [ ] `<agent-home>`, `<fleet>`

**On macOS, the job that measures the machines**, from `.claude/skills/process-statistics/installation/process-statistics-measure.plist.example`,
by the `sed` in its `installation/INSTRUCTION.md` section 6:

- [ ] `<launchd-prefix>`, `<python>`, `<fleet>`, `<agent-home>`

**Each agent's web-hierarchy-server unit**, from `.claude/skills/web-hierarchy-server/installation/web-hierarchy-server.service.example`,
by the `sed` in its `installation/INSTRUCTION.md` step 3:

- [ ] `YOUR_USER`, `AGENTS_ROOT`, `YOUR_AGENT`, `PORT`,
      `/path/to/your/install-checkout`, `/path/to/your/fleet`, `agent N`

**On macOS, each agent's web-hierarchy-server job**, from `.claude/skills/web-hierarchy-server/installation/web-hierarchy-server.plist.example`,
by the `sed` in its `installation/INSTRUCTION.md` step 3:

- [ ] `<launchd-prefix>`, `<n>`, `<agents-root>`, `<agent>`,
      `<install-checkout>`, `<fleet>`, `<port>`
- [ ] `<rendered>` stays: it is only in the opening comment's install
      commands, which the `sed` does not fill

**The proof that none is left**, with a check that is first seen to find one:

```bash
command grep -nE '<[A-Za-z][A-Za-z0-9-]*>' <agents-root>/fleet/templates/personas/lead-engineer.md | head -3   # MUST print lines
command grep -nE '<[A-Za-z][A-Za-z0-9-]*>' .claude/agents/*.md                                                # must print nothing
```

If the first line prints nothing the pattern is blind, and the silence of the
second means nothing: fix the pattern before trusting it. Run the second line
over each filled unit file the same way - for the stall-watchdog unit with
`'<[A-Za-z][A-Za-z0-9 -]*>'`, whose `<state dir>` holds a space, and for the
web-hierarchy-server unit by grepping for each of its tokens above, which carry
no angle brackets. A filled plist is proved by `plutil -lint <file>` instead,
which refuses a placeholder left outside a comment, an unclosed tag to the XML
parser (the render steps named above run it); its first check is the same
command over the unfilled example, which must fail. Then read each
`config.json` against its example: a placeholder
value there is a string such as `your-restart-command` or
`<absolute path to the pool file>`, which no single pattern finds. An `<agent>`
token that the example's comment says the reading script or agent fills
(agent-revive's `fleet` block, restart's `service.unit` and
`service.reattach_command`, soft-restart's `service.unit`) stays, and so does
fleet-shutdown's `<unit>`.

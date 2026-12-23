---
name: machine-setup
version: 1
description: >
  Set up, check or move a Linux HOST that runs an agent fleet: the traps such
  a host sets for agent sessions, their daemons and the CI runners beside them,
  each with its symptom, cause, set-up and check - automatic security updates
  with the needrestart exemption written first, the environment a unit runs in
  versus an agent's shell, the per-user state agents share, /tmp bytes, inodes
  and its sweep, memory and swap, CI runners on an agent host, and moving a
  fleet to another host; and the playbook for a CI container, an Incus system
  container that holds the ceilings with one throwaway Docker runner per job
  inside it. Also the guide that turns a Mac, physical, virtual or rented, into
  a CI machine that builds and signs apps, and the choice and set-up of a VPN
  to reach any of these machines. Its installation/check judges a Linux host
  read-only against the values the install declares. Load when preparing or
  auditing a host, before setting up CI on one or on a Mac, when a machine must
  be reached from outside its network, after an agent session restarted by itself, a full /tmp or an
  OOM kill, and before moving agents to another machine; not for ordinary work
  in a repository.
requires_install: true
---

# machine-setup

A Linux fleet host runs every agent as a long-lived session under its own system
unit, each agent's daemons as user units of the agents user, and often builds,
test runs and CI runners beside them. Each section below is a trap such a host
sets: what you see, why, what to set up, and the check that proves it. Two
guides reach further: `technical/macos-ci.md` sets up a Mac that runs CI and no
agents (section 7), and `technical/vpn.md` is how any of these machines is
reached from outside its network.
`SETUP.md` section 1 is the order a host is set up in; its step 6 is this skill.
`installation/check` judges a host against the values the install declares in
this skill's `config.json` (section 9). `[admin]` marks a step that needs root.

Covered elsewhere, and not restated:

- lingering, so the daemons run with nobody logged in: `SETUP.md` section 1,
  step 3;
- who holds sudo, and why the agents user has none: `SETUP.md`, "The two users";
- the session unit's start timeout, update pre-sleep and ready-wait before the
  boot message: `templates/claude-agent.service.example`;
- a session hung on a prompt nobody answers: `/stall-watchdog`;
- a long-lived process an agent starts dies with the agent's unit, so it runs
  as a transient user service: `device-emulators`, "The route";
- a daemon log is never edited, moved or truncated: `systemd/README.md`,
  "Refresh";
- the `kvm` group for emulators: `device-emulators`' installation;
- the host's size: `install-agent-fleet`'s `targets/linux.md`, section 4;
- Claude Code's `rm` guard, and signalling a process group:
  `examples/knowledge-base/machine/`.

## 1. Automatic security updates, with the restart exemption first [admin]

**Set up** automatic security updates: on Debian or Ubuntu, `unattended-upgrades`
with the distribution's default origins. Automatic reboot stays off
(`Unattended-Upgrade::Automatic-Reboot "false"`, the default): a reboot ends
every session, so it happens when the operator schedules it, and
`/var/run/reboot-required` says one is due.

**Symptom without the exemption**: a session restarts by itself in the upgrade
window on a host that did not reboot, or a CI job ends `Canceled`. The journal
shows a clean `Stopping`/`Started`, no crash, seconds after a library's
`upgrade` line in `/var/log/dpkg.log`.

**Cause**: after an upgrade, `needrestart` restarts every service still mapping
an upgraded library. A session unit and its stall watchdog are ordinary
services to it, and the restart kills the session's subagents, background
commands and the turn in flight. A CI runner restarted mid-job cancels the job.
A process inside a container maps to its container, which needrestart can
restart whole. It never restarts a user unit (`agent-sched@<agent-name>`,
`agent-<watch-job>@<agent-name>`) itself; it reaches them only through their
manager, `user@<uid>.service`.

**The exemption is written before needrestart is installed**, or at once where
the image already has it, so no upgrade ever runs without it.
`install-agent-fleet`'s `bootstrap-target.sh` does that on every Linux host
with an administrator that it prepares: its `--install` writes
`/etc/needrestart/conf.d/agent-fleet.conf` before it installs any package, its
`--check` lists the file `MISSING` until then, and a file there whose entries
differ, comments and blank lines aside, is `UNSUPPORTED` and never
overwritten. The file holds one entry per unit whose restart kills work, each
`0` (never restart automatically): agent sessions and their stall watchdogs
(`^claude-agent-`), the user managers and needrestart's re-exec of them,
GitHub runners (`^actions\.runner\.`), and every container, a CI job in one
included. Its text has one home, that script's `restart_exemption_conf`, which
`--print-restart-exemption` prints. On a host with no administrator the
bootstrap reads it `n/a`: nothing there may write `/etc/needrestart/conf.d`,
the agents run as user units under `user@<uid>.service`, and needrestart's own
`needrestart.conf` already defers that. On a host the bootstrap did not
prepare, or prepared before it wrote this file, write it from the fleet
checkout:

```bash
sh <fleet>/.claude/skills/install-agent-fleet/bootstrap-target.sh --print-restart-exemption > ~/agent-fleet.conf &&
  sudo install -D -m 0644 ~/agent-fleet.conf /etc/needrestart/conf.d/agent-fleet.conf && rm ~/agent-fleet.conf
```

That file is the fleet's, so it is never edited. Where this install runs CI
runner units other than GitHub's, their entries go in a file of its own beside
it, which needrestart reads the same way:

```bash
sudo install -D -m 0644 /dev/stdin /etc/needrestart/conf.d/agent-fleet-ci.conf <<'CONF'
$nrconf{override_rc}{qr(^<ci-runner-unit-prefix>)} = 0;
1;
CONF
```

Then needrestart and unattended upgrades are installed:

```bash
sudo env DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l apt-get install -y needrestart unattended-upgrades
```

Each file is Perl, evaluated in sorted order after `needrestart.conf`'s own
defaults; a file whose name does not end in `.conf` is never read. needrestart
takes the first regex that matches, in sorted order, so every entry stays `0`.
`NEEDRESTART_MODE=l` makes the install itself list instead of restart. The
protected units keep the old library until a deliberate restart. Adding
`$nrconf{restart} = 'l';` to the install's own file is the stricter form:
needrestart then restarts nothing on its own, and no daemon takes a library
fix until a deliberate `sudo needrestart -r a`, which still honours the
overrides, or a reboot. A
package's own maintainer script can restart its daemon on upgrade outside
needrestart (`grep -n restart /var/lib/dpkg/info/<package>.postinst`); where
that restart kills work, name the package in
`Unattended-Upgrade::Package-Blacklist` and upgrade it between jobs.

**Check**: needrestart's own override selection, replayed over the installed
config. Each protected unit reads `deferred` and the control `RESTARTED`. A
control that reads `deferred` means the replay is broken: no verdict.
`installation/check` runs this replay for every agent unit installed on the
host, a future agent's units, the agents user's manager, and the CI runner
units and containers the install names (`restart_exemption.units`,
`restart_exemption.containers`); by hand:

```bash
perl -e 'our(%nrconf,$LOGPREF); eval do{local(@ARGV,$/)="/etc/needrestart/needrestart.conf";<>}; die $@ if $@; for $u (@ARGV){($k)=grep{$u=~$_} sort keys %{$nrconf{override_rc}}; print "$u: ", (defined $k && !$nrconf{override_rc}{$k} ? "deferred" : "RESTARTED"), "\n"}' \
  claude-agent-<agent-name>.service claude-agent-<agent-name>-stall-watchdog.service \
  user@<uid>.service <ci-runner-unit> cron.service
sudo unattended-upgrade --dry-run --debug 2>&1 | grep 'Allowed origins'
apt-config dump | grep -E 'Periodic::(Update-Package-Lists|Unattended-Upgrade) '   # both "1"
```

`sudo needrestart -b` cannot verify the exemption: batch mode lists an exempt
unit exactly like one it will restart. List mode, `sudo needrestart -r l -l`,
puts an exempt unit under `Service restarts being deferred:`, but only while it
maps an outdated library, so on a fresh host it lists nothing and the replay is
the check.

## 2. A unit does not run in the agent's shell

**Symptom**: a host job - a timer, a daemon, a unit's start command - passes
when an agent runs it from its shell and fails under its unit, or passes there
and measures the wrong thing.

**Cause**: an agent's shell is not a unit's environment.

- Claude Code's shell can define `find` and `grep` as functions that run its
  own bundled tools; a unit runs `/usr/bin/find` and `/usr/bin/grep`, which
  accept and reject different expressions (`type find grep` shows which).
- A unit gets systemd's bare `PATH` and no login profile, so a version
  manager's `node` is not on it: the command exits 127.
- A unit runs under the C locale, where a bracket set of multibyte characters
  matches single bytes, so one glyph in a pattern answers for another.
- With `DBUS_SESSION_BUS_ADDRESS` in its environment, Chromium's browser
  process rewrites `/proc/<pid>/cmdline` into one space-joined string, so a
  check that finds it by an argv element finds it in one environment and not
  in the other: match the joined command line.
- Coreutils can be uutils (Ubuntu 25.10 and newer; `readlink -f /usr/bin/mkdir`
  says), whose `mkdir` was measured on 2026-09-10 not to be an atomic
  test-and-set: a lock is `flock` or a `set -C` redirect, never `mkdir`.

**Set up**: a host script pins `PATH` and `LC_ALL`, calls the tools it depends
on by absolute path, and asserts the implementation it assumes
(`/usr/bin/find --version`). A version-managed toolchain reaches a unit through
`bash -lc` or an explicit `PATH`.

**Check**: run the command in the unit's environment. A run that passes there
proves something only once the same run has failed with the pinned dependency
taken away, such as the toolchain's directory left off `PATH`:

```bash
env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C HOME="$HOME" <command>
```

Ask systemd about each unit by name: `systemctl is-active 'claude-agent-*'`
matches only loaded units, so an agent whose unit never started is missing from
the output rather than `inactive`, and `systemctl is-enabled` refuses a glob.

## 3. One OS user runs every agent, so per-user state is shared

**Symptom**: one agent's action changes another's. Commits name the wrong
author; a cloud CLI login made by one agent repoints every session; a tool's
"stop all daemons" command kills another agent's build or a CI job; one agent's
package install deletes a browser another tool uses.

**Cause**: `~/.gitconfig`, a CLI's config directory, a build tool's daemon
registry and a per-user cache are one copy for every agent, and for any CI
runner running as the same user. A clone's `.git/config` is one copy for all
its worktrees.

**Set up**:

- Each agent's commit identity comes from its unit's environment [admin]: a
  drop-in `/etc/systemd/system/claude-agent-<agent-name>.service.d/git-identity.conf`
  whose `[Service]` section sets `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`,
  `GIT_COMMITTER_NAME` and `GIT_COMMITTER_EMAIL` by `Environment=` lines,
  then `daemon-reload`; it applies from the session's next start.
  `git config user.name` in any worktree of a shared clone rewrites the
  clone's `.git/config`, and with it every worktree's author.
- A CLI whose login is per-user state runs with a config directory of its own
  for the call and an explicit credential: `CLOUDSDK_CONFIG="$(mktemp -d)"` for
  gcloud, an empty `XDG_CONFIG_HOME` for a tool that keeps its login there. An
  auth error saying there are no credentials while one was given is a cached
  login outranking it.
- A tool that must keep a download owns its cache directory: any Playwright
  install garbage-collects the shared `~/.cache/ms-playwright`, so such a tool
  sets `PLAYWRIGHT_BROWSERS_PATH` to its own folder.
- No "stop all" command of a shared tool (`gradle --stop`): stop one
  process, proven idle and proven yours, by its pid.

**Check**:

```bash
systemctl show claude-agent-<agent-name>.service -p Environment | tr ' ' '\n' | grep -c '^GIT_'   # 4
```

## 4. /tmp is shared, and a tmpfs /tmp is memory with two limits

**Symptom**: `ENOSPC: no space left on device` while `df -h /tmp` shows tens of
gigabytes free; a CI job fails in its install phase; files kept in `/tmp` are
gone after a reboot; swap grows as `/tmp` grows.

**Cause**: every session, build and CI runner on the host writes the one
`/tmp`. A tmpfs has a fixed inode count (`nr_inodes`) besides its size, and
either one runs out; caches keyed on a worktree path, one per worktree, eat the
inodes. Its pages live in RAM and swap, so a full `/tmp` is memory the builds
cannot have, and it is empty after every boot.

**Set up** [admin]: both limits sized for the scratch the fleet measurably
uses (`tmp.min_size_gib`, `tmp.min_inodes`), with RAM plus swap behind the
size, in a drop-in for `tmp.mount`:

```bash
sudo install -D -m 0644 /dev/stdin /etc/systemd/system/tmp.mount.d/size.conf <<'CONF'
[Mount]
Options=mode=1777,strictatime,nosuid,nodev,size=<size>,nr_inodes=<inodes>
CONF
```

`nr_inodes` does not grow with `size`: a large `/tmp` needs it raised in the
same change. The drop-in applies at the next boot, or at once with
`sudo systemctl daemon-reload` and
`sudo mount -o remount,size=<size>,nr_inodes=<inodes> /tmp`. Nothing worth
keeping stays in a tmpfs `/tmp`: a task copies its artifacts to a persistent
home before it ends.

**Check**:

```bash
findmnt -no FSTYPE,OPTIONS /tmp; df -h /tmp; df -i /tmp
du --inodes -x -d1 /tmp | sort -rn | head   # what holds the inodes
```

## 5. Nothing removes /tmp scratch unless it is scheduled

**Symptom**: `/tmp` gathers tens of thousands of top-level entries, and the
system's own cleanup removes almost none.

**Cause**: `systemd-tmpfiles-clean` removes an entry only when every one of its
times is past the age (10 days for `/tmp`), and on a `strictatime` mount any
read or directory walk renews its access time. Default temp names
(`tmp.XXXXXXXXXX`, `tmpXXXXXXXX`) say nothing about their owner, so no sweep
can select them safely.

**Set up**:

- A daily sweep, as the agents user and with no root, of the named bases and
  prefixes the fleet's tools create, past an age. It refuses to run unless
  `/tmp` is the tmpfs it expects, selects only the user's own entries
  (`find -user`), never crosses a mount (`-xdev`) or follows a symlink, and
  defaults to a dry run.
- It runs from a user timer (`tmp_sweep.timer`) with an explicit zone and
  `Persistent=true`
  (`OnCalendar=*-*-* 05:00:00 <zone>`): cron cannot follow a zone's clock change
  and drops a firing missed while the host was off.
- The script and its units live in a repository of their own, never in a
  project checkout, whose branch of the day would run against all of `/tmp`.
- A heavy run creates its own directory, points `TMPDIR` at it and removes it
  on exit, so its scratch never takes a default name.

**Check**: `Persistent=true` stamps a timer's `LAST` when it is first enabled,
before the job has ever run, so read the service's own start:

```bash
XDG_RUNTIME_DIR=/run/user/<uid> systemctl --user show <sweep>.service -p ExecMainStartTimestamp -p ExecMainStatus
```

## 6. Memory and swap: sized for the heaviest run, OOM read on the host

**Symptom**: the kernel kills an agent's session; a test run dies `Killed`
partway; idle build daemons sit in swap.

**Cause**: the sessions, their builds, emulators and test runs, and any CI on
the host share one RAM. A build tool that leaves a resident daemon (Gradle,
Kotlin) holds gigabytes, paged out, after every build. A test suite whose
emulators hold workers and threads for the whole run peaks far above its
average. A tmpfs counts against the memory of the cgroup that writes it.

**Set up** [admin]:

- Swap sized for the measured peak of the heaviest run plus the sessions,
  never a rule of thumb (`swap.min_gib`; `fallocate`, `mkswap`, `swapon`, and
  an fstab line).
- The build entry point turns a resident daemon off (`org.gradle.daemon=false`)
  rather than each caller remembering to.
- A ceiling on CI that leaves the agents headroom (section 7), and a pids limit
  from the measured peak: the pids controller counts threads.
- On a machine that runs Incus (the agent host with its CI container, or the
  machine a virtual agent host runs on), `incus.service` outlives an OOM kill
  inside it: `sudo systemctl edit incus.service`, and in the editor:

  ```ini
  [Service]
  OOMPolicy=continue
  ```

  systemd's default is `stop`: when the kernel kills one process of the unit
  for memory, systemd ends the unit, the Incus daemon with it. `continue` logs
  the kill and leaves the rest running.

**Check**, and when something died `Killed`, read the host's kernel log, not a
container's, which reads empty:

```bash
swapon --show; free -g
systemctl show incus.service -p OOMPolicy          # where Incus runs: OOMPolicy=continue
sudo dmesg -T | grep -iE 'out of memory|oom-kill'   # oom_memcg= names the cgroup whose limit ran out
```

`Out of memory` without `CONSTRAINT_MEMCG` is the host itself running out.

## 7. CI runners on an agent host

**Symptom**: a runner restarted mid-job cancels the job; a job fills or reads
what the agents use; a killed runner stays offline.

**Cause**: a runner on the agent host shares its RAM, CPU and `/tmp`, and under
the agents' user also their homes and caches. GitHub's `svc.sh` writes a unit
with no `Restart=` and with `KillMode=process`, so a stop can leave job
processes running.

**Set up** [admin]:

- A dedicated user with no sudo and a group of its own, and a drop-in on the
  runner's unit, which applies to every job process it starts. The limits
  leave the agents headroom; the rest hides the agents' homes, processes and
  scratch from a job:

  ```ini
  [Service]
  Restart=always
  CPUQuota=<percent>
  MemoryHigh=<size>
  MemoryMax=<size>
  MemorySwapMax=<size>
  TasksMax=<count>
  PrivateTmp=yes
  PrivateIPC=yes
  TemporaryFileSystem=/dev/shm:mode=1777
  ProtectProc=invisible
  ProtectHome=tmpfs
  BindPaths=<runner-home>
  ProtectSystem=strict
  ReadWritePaths=<runner-home> <tool-cache>
  NoNewPrivileges=yes
  ```

  None of these fence the network: a job reaches every service listening on
  the host. The CI container below does.
- Not `RestrictSUIDSGID=` (GNU tar then cannot create a nested directory, so
  `actions/setup-node` and `actions/setup-python` cannot extract), not
  `ProtectClock=` (its device allow-list blocks `/dev/ptmx`, so tmux cannot
  open a terminal), and not `PrivateDevices=`, which still binds the host's
  `/dev/shm` and so buys nothing.
- The runner's unit in the needrestart exemption (section 1): a GitHub
  runner's and every container are in the fleet's file, any other runner unit
  goes in the install's own file beside it.
- Each runner registered on one host only: a runner registered on two hosts
  takes jobs on both.

**Check**:

```bash
systemctl show <runner-unit> -p Restart -p MemoryMax -p TasksMax
ps -u <runner-user>   # after a stop: nothing left
```

**A CI container instead.** Where a job must not reach the host's services,
the local network or the tailnet, or must start from a clean filesystem, the
runners run in an unprivileged Incus system container on the host, which holds
the ceilings, with Docker inside it and one throwaway runner container per job,
registered for that one job and removed with it. `technical/ci-container.md` is
its playbook, from the host's prerequisites to the cut-over, with what each
container chooses (name, ceilings, slots, per-job caps, labels, job image,
repository) apart from the mechanism every one shares. The container goes in
`restart_exemption.containers`, and the check judges its ceilings (section 9).

**A Mac instead.** Building and signing an iOS or macOS app, and running a
project's macOS tests, need a Mac of their own, which runs no agents.
`technical/macos-ci.md` is its playbook, written as a conversation with the
person who has the Mac: physical, virtual or in the cloud, from the first start
to a signed build. The Mac is persistent, so accounts, a job hook and checks of
the disk do the separating that a throwaway container does here. Its headings
mark each step not yet proven on a real machine.

## 8. Moving a fleet to another host

**Symptom**: on the new host a session receives its whole old scheduler and
chat log again as new lines; skills and daemons fail on old paths, some with
`Permission denied` rather than `No such file`; an agent runs on both hosts at
once; packages the old host had are missing.

**Cause**:

- Much of a host is outside the homes: units and drop-ins under
  `/etc/systemd/system`, the needrestart exemption, sudoers, group
  memberships, swap, the `/tmp` drop-in, a VPN daemon's state directory, tool
  caches outside the homes.
- A package list made with `apt-mark showmanual` leaves out what a
  metapackage pulled in, which can be `tmux`, `git`, `perl`, `needrestart` and
  `unattended-upgrades`.
- A follower cursor records the old file's inode, so on the new host the
  follower takes the log for a replaced one and delivers it from byte 0;
  `agent-daemons.py --install` keeps a cursor it finds.
- Absolute paths sit in configs, units, skill links and stored task text, and
  paths derived from the uid (`/run/user/<uid>`) change with it. Claude Code
  keys a project's conversations by its encoded working directory and its
  trust flag in `.claude.json` by the path. An old path can exist on the new
  host as another user's directory.
- A fresh clone has none of the gitignored state, the worktree registry or the
  clone's own config.

**Set up**, in this order:

1. Recreate the system state on the new host before any agent starts, the
   needrestart exemption first (section 1), from an explicit package list.
2. Stop the agent's units and daemons before its final copy: a scheduler
   database copied while it runs can be torn.
3. Copy each home whole, git state included, with
   `rsync -aHAX --numeric-ids` (`-S` for sparse emulator images); then a
   checksum dry run that lists no difference, and a list, never a delete, of
   files only the target has.
4. Move every `<home>/state/daemons/*.log.cursor` aside before anything arms a
   follower: with no cursor a follower starts at the log's end.
5. Rewrite old paths in configs, units, links and live task text with a tool
   that dry-runs first; records and logs keep the text that was true when they
   were written. Copy, never move, the conversation folder to its new encoded
   name, and rename its `.claude.json` key. Run `git worktree repair`, and keep
   `core.hooksPath` relative.
6. Cut over each agent once: its units stopped and disabled on the old host
   before it starts on the new one, and from then on only the new copy of any
   state both hosts could write is written. Disable or deregister the old
   host's CI runners.

`/adding-an-agent` run over a moved home writes the stall watchdog's config
fresh from the example: keep the old file and restore its tuned keys.

**Check**, and on the new host each moved agent's skill checks before it
starts: a package the old host had and the new one lacks fails nothing loudly
(a Slack watcher without `websockets` runs polling, logging `socket off`),
and the check of the skill that needs the package names it:

```bash
ls <home>/state/daemons/*.log.cursor            # none, before the first start
rsync -aHAX --numeric-ids -c -n -i <old>/ <new>/ | grep -cv '^\.d\.\.t'   # 0
fleet check-all <agent-name>                    # every row clean
```

## 9. Checking a host

```bash
python3 <fleet>/.claude/skills/machine-setup/installation/check
```

It judges a Linux host, never a CI Mac, whose guide carries its own checks. It
reads; it changes nothing on the host. It prints one row per leg, then its
verdict as the last line, and exits as every fleet check does: `0` set up and
current, `1` a leg it could not judge or a host with no current record (the
line says which), `2` a leg that fails. `fleet check-all` runs it with the rest.

| Row | Judges | Needs root |
|---|---|---|
| `restart-exemption` | section 1's replay, with its control | no: needrestart's config is world-readable; an unreadable one is NO VERDICT naming the `sudo` form |
| `automatic-updates` | unattended upgrades on, both apt timers enabled | no |
| `automatic-reboot` | `Unattended-Upgrade::Automatic-Reboot` not `true` | no |
| `tmp-limits` | `/tmp`'s size and inode count against `tmp.min_size_gib`, `tmp.min_inodes` | no |
| `tmp-sweep` | `tmp_sweep.timer` enabled and waiting in the agents user's manager | run as the agents user; another user's run is NO VERDICT naming the command |
| `swap` | swap total against `swap.min_gib` | no |
| `cpus-online` | every present CPU online: a CPU hot-added to a running VM guest stays offline until onlined (`technical/ci-container.md` section 8); ADVISORY where SMT is off or `maxcpus=` is set | no |
| `ci-ceilings` | each container in `restart_exemption.containers` that runs on the host has a memory, task and CPU ceiling, and two or more leave the agents memory and a CPU together (`technical/ci-container.md` step 4.4); one that does not run here is named, not judged; ADVISORY whenever an undeclared container runs, which it judges neither alone nor together with the declared ones | no: the cgroup limit files are world-readable |
| `lingering` | lingering on for the agents user, the owner of the agents root | no |
| `test-tools` | advisory: `xwd`, `xinput`, `xprop`, `convert`, which the fleet's own tests need (`SETUP.md` section 1, step 2) | no |
| `reboot-pending` | advisory: `/var/run/reboot-required` and the packages it names | no |

An advisory row never changes the exit. The check is the host's inventory: it
reads every value from the machine each time, and nothing in this skill's
files records what one host has.

## Install

**Asks for:** the `/tmp` size and inode count and the swap this install's hosts
need, measured from the heaviest run; the CI runner units and containers on
its hosts that needrestart must never restart; the name of the user timer that
sweeps `/tmp`.

**Writes:** `config.json`, and `installation/.install-state.json` with one
entry per host. On each host, as root: `/etc/needrestart/conf.d/agent-fleet.conf`
only where it is absent - `install-agent-fleet`'s `bootstrap-target.sh` writes
it on every Linux host with an administrator that it prepares (section 1) -
the install's own `/etc/needrestart/conf.d/agent-fleet-ci.conf` when it runs
CI runner units the fleet's file does not cover,
`/etc/systemd/system/tmp.mount.d/size.conf`, a swap file and its fstab line.

**Steps:** `installation/INSTRUCTION.md`; none of its steps is per agent, and
its steps 2 to 5 are per host.

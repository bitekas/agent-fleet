# A CI container on a fleet host

The playbook for running a repository's Linux CI jobs on a fleet host, fenced
from the agents: one unprivileged Incus system container that is the wall and
holds the ceilings, Docker inside it, and per slot a supervisor that starts one
throwaway runner container for exactly one job, then removes the container and
its registration. `SKILL.md` section 7 says when to choose this form over a
runner unit on the host. When the host is not on the agent's own network,
`vpn.md` comes first. Read sections 1 and 2 before the first step, and
section 5 before writing the files it describes; sections 3, 4, 6 and 7 are
the steps, in order, each with its command, what it prints when it worked, and
its check. Section 8 is what to re-check after a host reboot or a change to
its CPUs.

Conventions in every command below:

- `[admin]` marks a step that needs root on the host. Membership in the
  `incus-admin` group is root on the host too, so every `incus` command is an
  `[admin]` command, whoever runs it.
- A command runs on the host unless it starts `incus exec <ci> --`, which runs
  it in the container, as root.
- Commands that name the slots name `@1 @2`, the two slots the first
  container runs; with another `<n-slots>` they list each one, and the
  install script's slot list and its capacity check, which assume two, are
  changed to match (section 5.5).
- **Every `incus exec` whose command reads no input ends in `</dev/null`.**
  `incus exec` hands the caller's stdin to the command, which is how the
  delivery and token steps pipe a file in; any other command would read input
  meant for something else, such as the lines of a loop around it.

| Placeholder | What it is |
|---|---|
| `<ci>` | the CI container's name, in Incus's default project, whose cgroups on the host are `lxc.payload.<ci>` and `lxc.monitor.<ci>` |
| `<n-slots>` | how many jobs run at once |
| `<owner>/<repo>` | the repository the runners register to |
| `<label>` | the label the workflows' `runs-on` names |
| `<prefix>` | the runner name prefix: each runner is `<prefix>-<slot>-<8 hex>` |
| `<runner-user>` | the unprivileged user a job runs as, in the job image |
| `<image-repo>` | the local repository name of the job image |
| `<src-dir>` | the directory of the repository that holds this container's machinery |

## 1. The shape

```
fleet host                       the agents' sessions and daemons, the swap file, the host's /tmp
`- <ci>                          unprivileged Incus system container, security.nesting=true;
   |                             limits.cpu, limits.memory, limits.memory.swap, limits.processes
   |- dockerd                    builds and stores the job image; there is no registry
   |- <ci>-firewall.service      the network fence for every job's bridge
   |- <ci>-runner@<slot>.service one supervisor per slot: one job container at a time,
   |                             on the slot's own Docker network
   `- <ci>-prune-images.timer    daily: images other than the current and the previous removed
```

Each slot's supervisor loops:

1. it asks GitHub for a just-in-time runner registration, good for exactly one
   job;
2. it starts ONE container from the job image with it (`docker run --rm`);
3. the runner inside takes one job, runs it and exits, and `--rm` removes the
   container;
4. the supervisor makes sure the registration is gone, and starts the next
   iteration.

Nothing carries over from one job to the next: a new container from read-only
image layers, a new single-use registration, a clean filesystem. The price is
that every job starts cold and pays its downloads and builds in full; what a
job cannot wait for goes into the image (section 5.2).

What each boundary stops, and what holds it:

| Boundary | What it stops | What holds it |
|---|---|---|
| job to `<ci>` | a job reaching the supervisors, the token or the other slot | the job container has no capability, `no-new-privileges`, no Docker socket, no host mount and a network of its own |
| `<ci>` to the host | a job's memory, CPUs or tasks reaching the agents; the container's root acting as the host's root | the container's ceilings (step 4.4); an unprivileged container's root is a high, powerless uid on the host (step 4.3) |
| the network | a job reaching the host, the agents' services, the local network, the tailnet or the other slot | the fence in `<ci>` (section 5.1) |

**A container, not a VM.** Its limits are cgroup ceilings on the host's own
kernel, never reservations: what CI does not use stays the agents'. The shared
kernel is also why a job's OOM kill is read in the host's kernel log, never in
the container's (`SKILL.md` section 6).

## 2. What is chosen per container, and what is fixed

A second container with another toolchain is these values filled in again; the
mechanism does not change.

| Chosen per container | Where it is set | How it is chosen |
|---|---|---|
| the name `<ci>` | `incus launch` (step 4.1); this skill's `restart_exemption.containers` | it names the slot units, the paths `/opt/<ci>` and `/etc/<ci>` in the container, and the container for needrestart and `installation/check`; a slot's bridge name, the bridge prefix and the slot number, fits Linux's 15-character interface names |
| the container's ceilings: `limits.cpu`, `limits.memory`, `limits.memory.swap`, `limits.processes` | `incus config set` (step 4.4) | from the slots and the per-job caps, below the host's own |
| the slot count `<n-slots>` | the slot units enabled (step 7.5), and the install script's capacity check (section 5.5) | how many jobs may run at once inside the ceilings |
| the per-job caps: CPUs, RAM, RAM plus swap, tasks | the supervisor's `docker run` (section 5.3) | each from the heaviest job's measured peak (step 7.3) |
| the job backstop `RUN_MAX` and the idle recycle `IDLE_MAX` | the supervisor | `RUN_MAX` above the longest job timeout (section 5.3) |
| the repository `<owner>/<repo>`, its runner group, the labels, `<prefix>` | the supervisor | the labels the workflows name, plus `self-hosted`, `Linux` and `X64` |
| the token | `/etc/<ci>/runner-supervisor.token` | scoped to that one repository (section 5.4) |
| the job image: base image, packages, toolchain, `<runner-user>`, tool cache, environment | the image's Dockerfile (section 5.2) | what the jobs run, every download pinned |

Fixed, whatever the values: the unprivileged container with nesting; Docker
with `no-new-privileges` and rotated logs; one Docker network per slot; the
fence's rules; the supervisor's loop, its startup cleanup and its token
handling; the `docker run` flags that drop privileges; the image's build,
rollout, rollback and prune; and the order of the steps.

**Where the values live.** The machinery - the supervisor, the firewall
script, the image tool, an install script, their units and the job image's
Dockerfile - lives in `<src-dir>` of the repository whose CI it serves, and
reaches the container by commit (step 6.1). Every value above except the
container's own ceilings is a constant in those files, changed by a commit and
a re-delivery; the ceilings are the container's Incus configuration. A
repository that has no machinery yet starts from a copy of agent-fleet's own
`.github/runners/`, the instance that runs this repository's Linux checks, and
changes the values above, the names derived from `<ci>` (the units, `/opt/<ci>`,
`/etc/<ci>`, the firewall's chains, the image repository, the prefix of the
supervisor's test variables) and the image's toolchain; the mechanism stays as
it is. The
container carries what it runs, so its values are read from it, never written
down beside it; this skill's `config.json` names only the container, in
`restart_exemption.containers`:

```bash
incus config show <ci> </dev/null | grep -E 'limits\.|security\.'
incus exec <ci> -- cat /opt/<ci>/src/<src-dir>/SOURCE_COMMIT </dev/null   # the commit delivered (ls -A /opt/<ci>/src: <src-dir> may start with a dot)
incus exec <ci> -- grep -E '^(REPO|LABELS|NAME_PREFIX|CPUS|MEMORY|MEMORY_SWAP|PIDS)=' /opt/<ci>/supervisor.sh </dev/null
incus exec <ci> -- /opt/<ci>/image.sh status </dev/null
```

## 3. The host, once

### 3.1 Incus [admin]

Install the distribution's `incus` package, then `sudo incus admin init`,
answering for:

- **one storage pool**: a block device of its own, or a loop file on the host's
  root filesystem, whose image lives under `/var/lib/incus/disks/`; the
  container this playbook was proven on runs on a btrfs pool in a loop file.
  Every job's writable layer and every image lives in it, so a job that fails
  with
  `ENOSPC` ran out of the pool, which `incus exec <ci> -- df -h / </dev/null`
  reads, never out of the host's `/tmp`.
- **one NAT bridge** on a subnet of its own, distinct from the host's uplink.
- **no network API** (`core.https_address` left unset): the API stays on the
  unix socket, reachable only through `incus-admin`.

Check: step 4.1 launches a container on it.

### 3.2 Swap for the jobs [admin]

The container's swap allowance (step 4.4) is drawn from the host's swap, so the
host has it before any job needs it; `SKILL.md` section 6 sizes the host's
total. The file is on the host's own filesystem, never inside the Incus pool's
image. On ext4 a file made by `fallocate` is a valid swap file; on btrfs it
also needs `chattr +C` before any data is written, and no compression:

```bash
sudo fallocate -l <size>G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
grep -q "^/swapfile " /etc/fstab || echo "/swapfile none swap sw 0 0" | sudo tee -a /etc/fstab
```

Check that it is on now and that a boot turns it on: systemd builds a swap unit
from the fstab line, once `sudo systemctl daemon-reload` has run after the line
was added, and `swap.target` lists it.

```bash
swapon --show; systemctl list-dependencies swap.target --plain
```

### 3.3 needrestart and Incus [admin]

The fleet's exemption (`SKILL.md` section 1) holds
`$nrconf{override_cont}{qr(.)} = 0;`. needrestart maps a process inside a
container to the container and restarts it whole, with `incus restart`, which
kills every job in it. Name the container in `restart_exemption.containers`, so
`installation/check` replays its name.

Incus's own units:

- `incus-startup.service` is a oneshot whose stop runs `incusd shutdown`,
  which shuts every instance down, and every job with it. The `incus-base`
  package's maintainer script only ever starts it, never restarts it.
- The same maintainer script restarts `incus.service` on every upgrade,
  outside needrestart, and no needrestart entry stops it
  (`grep -n restart /var/lib/dpkg/info/incus-base.postinst`). The unit has no
  `ExecStop` and runs with `KillMode=process`, and each container runs in
  cgroups of its own, `lxc.monitor.<ci>` and `lxc.payload.<ci>`, outside the
  unit: systemd stopping it signals `incusd` alone, never a container's
  process (`systemctl cat incus.service`).
- needrestart restarts only a unit with a process mapping an upgraded library,
  so it never selects the oneshot. It can select `incus.service`, which the
  fleet's exemption does not name. An install that wants no restart of
  `incusd` but the maintainer script's adds
  `$nrconf{override_rc}{qr(^incus)} = 0;` to its own CI file
  (`agent-fleet-ci.conf`, `SKILL.md` section 1).

Check, once the container runs (step 4.1); `installation/check`'s
`restart-exemption` row replays the container's name:

```bash
systemctl show incus.service -p KillMode                     # KillMode=process
systemctl cat incus-startup.service | grep ExecStop          # /usr/libexec/incus/shutdown
ls -d /sys/fs/cgroup/lxc.monitor.<ci> /sys/fs/cgroup/lxc.payload.<ci>
```

### 3.4 The host's own network fence, where it has one

The host routes everything the container sends, so a host that fences its own
traffic to private ranges, with an nftables `output` and `forward` chain,
filters the container's traffic in `forward`. The container takes its address,
its DNS and its gateway from the Incus bridge's dnsmasq on the host, and every
reply from the internet is forwarded to it after Incus un-NATs it, so such a
fence accepts the bridge's subnet out of the bridge in both chains: without
`output` the container and every job lose DNS, without `forward` the internet.
A fence that accepts only listed subnets fails closed, so a new bridge's
subnet joins the list before its first container. Such a fence keeps the
container itself off the local network and leaves it the internet; it does not
touch the tailnet's range (`100.64.0.0/10`), and the container reached the
host's own tailnet address (measured 2026-12-14). The fence inside the
container (section 5.1) filters the jobs, never the container's own traffic,
and leaves a job the internet alone.

**A second CI container on the same host.** `incus launch` with the default
profile (step 4.1) puts it on the bridge the first one uses, whose subnet such a
fence already accepts: the host's fence needs no change. The two containers
then share one subnet, which the host's fence allows, and the fence inside
each container (section 5.1) filters only that container's jobs: the second
container's own processes reach the first one's address, and its jobs do not
(step 7.1's last row, measured 2026-12-16; the reverse direction was not
measured). A container that must not reach the other one even from its own
root gets a bridge of its own, whose subnet joins the host's fence first.

Check:

```bash
incus exec <ci> -- getent hosts github.com </dev/null       # resolves
```

## 4. The container

### 4.1 Launch [admin]

```bash
incus launch images:ubuntu/26.04 <ci> -c security.nesting=true -c security.idmap.isolated=true \
  -c security.syscalls.intercept.mknod=true -c security.syscalls.intercept.setxattr=true </dev/null
i=0; until incus exec <ci> -- bash -c 'getent hosts archive.ubuntu.com >/dev/null' </dev/null; do
  i=$((i + 1)); [ "$i" -lt 60 ] || { echo "no DNS in <ci> after 120 s: step 3.4"; break; }; sleep 2; done
incus config get <ci> security.privileged </dev/null         # prints nothing, or false
```

- `security.nesting=true` lets the container run a container runtime of its
  own.
- `security.idmap.isolated=true` gives the container a uid range of its own on
  the host (65536 ids). Without it every unprivileged container shares Incus's
  default map, so the root of one is the same host uid as the root of another,
  and a process escaping either owns the other's files; step 4.3 reads the
  ranges. Set on a running container it applies at its next restart, after
  which Docker inside ran unchanged (measured 2026-12-16).
- **Starting a container moves the others.** Incus load-balances every
  instance whose `limits.cpu` is a count across the host's CPUs whenever one
  starts or stops, so launching or restarting `<ci>` re-places the CPU set of
  every other counted container on the host, live, with its configuration and
  its jobs untouched (a second container's launch and its restart each moved the
  first one's set, measured 2026-12-16). Step 4.4 reads the sets once every
  container has its ceilings.
- The two `security.syscalls.intercept` keys make Incus handle `mknod`,
  `mknodat` and `setxattr` for the container, which lets its root create the
  limited set of device nodes and set the restricted extended attributes Incus
  allows. The playbook launches with both; it has not been measured without
  them.
- Never `security.privileged=true`: it removes the uid boundary step 4.3
  proves.
- No device is passed in, `/dev/kvm` included, so a job can build for Android
  but cannot boot a hardware-accelerated emulator. Passing `/dev/kvm` through
  both layers is not part of this playbook.

### 4.2 Docker [admin]

```bash
incus exec <ci> -- bash -c 'export DEBIAN_FRONTEND=noninteractive; apt-get update -qq && apt-get install -y -qq docker.io jq curl >/dev/null 2>&1; docker --version' </dev/null
printf '%s\n' '{' '  "no-new-privileges": true,' '  "log-driver": "local",' '  "log-opts": { "max-size": "20m", "max-file": "3" }' '}' | incus exec <ci> -- tee /etc/docker/daemon.json >/dev/null
incus exec <ci> -- systemctl restart docker </dev/null
incus exec <ci> -- docker run --rm hello-world </dev/null 2>&1 | grep -E 'Hello from Docker|rror'
incus exec <ci> -- docker info </dev/null 2>/dev/null | grep -E 'Storage Driver|Cgroup'
```

It prints `Hello from Docker!`, and Docker reports the systemd cgroup driver on
cgroup v2. `no-new-privileges` holds for every container the daemon starts, so
a setuid binary in a job gains nothing; the `local` log driver with rotation
keeps a chatty container from filling the pool. The install script (step 6.1)
adds `docker-buildx` and `iptables` where they are missing.

### 4.3 Prove the uid boundary [admin]

```bash
incus exec <ci> -- docker run -d --name ns-test alpine sleep 301 </dev/null
incus exec <ci> -- ps -o uid=,cmd= -C sleep </dev/null       # uid 0
ps -o uid=,cmd= -C sleep | grep 'sleep 301$'                  # the same sleep: uid 1000000 or more
incus exec <ci> -- docker rm -f ns-test </dev/null
incus config get <ci> volatile.idmap.current </dev/null      # "Hostid": the range's first host uid
```

The same `sleep 301` is uid 0 inside the container and a uid of 1000000 or more
on the host; `volatile.idmap.current` names the range. The agents run `sleep`
too, at their own uids, so the check greps for a duration nothing else uses.
Run the check from the host: inside the container `ps` only ever shows uid 0,
which proves nothing. A `sleep 301` at uid 0 on the host means the container is
privileged: stop and recreate it. With more than one CI container on the host,
each one's `Hostid` differs; two that read the same `Hostid` share their root,
and the one launched without `security.idmap.isolated=true` gets it set and is
restarted. A container on Incus's default map declares a range of 1000000000
ids from that `Hostid`, so an isolated container's range lies inside it on
paper while the ids a container actually uses stay below 65536; only isolating
every container makes the ranges disjoint.

### 4.4 The ceilings [admin]

```bash
incus config set <ci> limits.cpu=<cpus> limits.memory=<ram>GiB limits.memory.swap=<swap>GiB limits.processes=<tasks> </dev/null
```

All four apply to a running container. They are sized from the per-job caps
(section 5.3), which are sized from measured peaks (step 7.3), for
`<n-slots>` jobs at once:

- `limits.cpu` at least one job's `--cpus`, and below the host's count;
- `limits.memory.swap` at least `<n-slots>` times a job's swap (`--memory-swap`
  less `--memory`), and the host's swap at least that plus what the agents
  need;
- `limits.processes` at least `<n-slots>` times a job's `--pids-limit`, plus
  room for the container's own tasks;
- `limits.memory` below the host's RAM; the slots' `--memory` may add up to
  more than it.

The install script refuses a container too small for its slots (section 5.5),
and `installation/check` fails one with no memory, task or CPU ceiling (row
`ci-ceilings`); it does not read the swap allowance, which the install script
does.

**A second CI container on the same host** adds to the first, and the agents
need headroom from all of them together: the containers' `limits.memory`
summed stays below the host's RAM, and their swap allowances summed fit the
host's swap beside what the agents need. With `limits.cpu` a count, Incus
load-balances every unpinned instance across the host's CPUs and rebalances
whenever one starts or stops, an instance's `limits.cpu` changes or a CPU is
added, so a second container may be placed on exactly the CPUs the first one
left to the agents. A range or list
(`limits.cpu=0-7`) pins a container to those CPUs instead. Read every CI
container's set and keep CPUs outside all of them; row `ci-ceilings` judges
the declared containers together as well as alone, and reads ADVISORY naming a
running container the install does not declare, which it judges neither way.
So the FIRST container is sized for every CI container the host will run: one
sized alone, just below the host's RAM and CPU count, leaves a second no room
without shrinking the first (58 and 16 GiB on a 62.7 GiB host, and 24 and 8
CPUs on 32, failed both halves of the row; 58 and 4 GiB with 24 and 6 CPUs
pass it, measured 2026-12-16):

```bash
cat /sys/fs/cgroup/lxc.payload.*/cpuset.cpus.effective /sys/fs/cgroup/lxc.payload.*/memory.max
```

**Changing a ceiling later** repeats this step with the slots stopped, in
this order: the per-job caps change in the supervisor by a commit (section
5.3); the slots stop; the ceilings are set with the command above; Docker
restarts when `limits.cpu` changed (below); the re-delivery and the install
script (step 6.1) then judge the caps and the ceilings together and refuse a
mismatch; and the heaviest job is measured again at the new caps (step 7.3).
The slots stop first because both changes reach a running job: a smaller
`limits.memory` takes effect at once, the kernel reclaiming the container's
page cache and then swapping or killing what does not fit (the `anon` line of
the container's `memory.stat` is what has to fit), and the Docker restart
kills every job. A `limits.cpu` change also re-places every other unpinned
instance while it runs: its CPU set moves under its processes, which keep
running with the same pids, and its count stays the same, so its Docker needs
no restart (measured 2026-12-16: one container lowered from 8 to 6 CPUs moved
6 of the other's 24 CPUs, whose idle runner processes followed with no
restart). The sets are read again afterwards, with the command above.

Why each holds:

- **`limits.cpu` as a count pins the container to that many of the host's
  CPUs**, which Incus picks: the container's cgroup carries a CPU set and no
  quota. The count stays below the host's, so the agents keep CPUs no job can
  take. A job's `--cpus` is a CFS quota inside that set, a ceiling like the
  RAM: one busy slot may use up to its cap, and busy slots share the set.
- **What a job reads as its CPU count depends on the API it asks** (measured
  2026-12-14, a job capped at 16 CPUs in a 24-CPU container on a 32-CPU host):
  `nproc`, Node's `os.availableParallelism()` and Java's
  `availableProcessors()` give the quota, 16; Python's
  `len(os.sched_getaffinity(0))` gives the container's set, 24;
  `getconf _NPROCESSORS_ONLN`, Node's `os.cpus().length` and Python's
  `os.cpu_count()` give the host's, 32. A tool that sizes its workers from the
  host's count oversubscribes the quota, so a job sets its worker counts
  explicitly.
- **`dockerd` keeps the CPU count it saw when it started**, and refuses a
  `--cpus` above it: `range of CPUs is from 0.01 to 8.00`, measured 2026-12-14
  after the container was raised from 8 to 16 CPUs. Docker installed in step
  4.2 counted the host's CPUs, so it is restarted now, and again after any
  later `limits.cpu` change; the two numbers the last command prints are
  equal. On a first build there is no slot yet:

  ```bash
  incus exec <ci> -- systemctl restart docker </dev/null
  ```

  Once slots exist (step 6.1 on), they are stopped first, because a Docker
  restart kills every running job:

  ```bash
  incus exec <ci> -- bash -c "systemctl stop <ci>-runner@1 <ci>-runner@2 && systemctl restart docker" </dev/null
  incus exec <ci> -- bash -c "echo NCPU=\$(docker info --format {{.NCPU}}) nproc=\$(nproc)" </dev/null
  ```

- **`limits.memory` is a ceiling, not a reservation, and so is each job's
  `--memory`.** The slots' caps may add up to more than the container's RAM;
  when the jobs together reach it, the kernel swaps pages out of all of them.
- **Docker's `--memory-swap` is RAM and swap together**: a job gets
  `--memory-swap` less `--memory` of swap, and the two set equal mean no swap.
- **`limits.memory.swap` is a size.** Left unset, its default `true` leaves the
  container's `memory.swap.max` at 0, and no job gets any swap whatever
  `--memory-swap` says (Incus 6.0.5, measured 2026-12-14).
- **A tmpfs is charged to the memory cgroup that writes it**, so a job's `/tmp`
  stays on its container's writable layer: no `--tmpfs`.
- **The pids controller counts threads, not processes.** A job's
  `--pids-limit` comes from its measured peak task count with a margin, and
  `limits.processes` covers `<n-slots>` of those and the container's own tasks:
  `dockerd`, `containerd` and its shims, `systemd` and the supervisors held
  about 100 while idle (measured 2026-12-14).

Check, from the host and then inside the container:

```bash
cat /sys/fs/cgroup/lxc.payload.<ci>/memory.max /sys/fs/cgroup/lxc.payload.<ci>/memory.swap.max \
  /sys/fs/cgroup/lxc.payload.<ci>/pids.max /sys/fs/cgroup/lxc.payload.<ci>/cpuset.cpus.effective
incus exec <ci> -- cat /sys/fs/cgroup/memory.swap.max </dev/null     # not 0
incus exec <ci> -- grep SwapTotal /proc/meminfo </dev/null           # not 0
```

The container's `SwapTotal` is the host's swap capped by the allowance, so it
reads 0 when the host's swap file is off even with the allowance set: the two
readings fail separately, and both are read. `installation/check` judges the
ceilings from the host every run, row `ci-ceilings` (`SKILL.md` section 9).

**When memory runs out**, the kernel reclaims page cache, then moves
anonymous memory to swap; only when the swap that cgroup may use is full too
does it kill a process inside the cgroup that ran out, and which cgroup that is
decides what breaks:

- **a job's own `--memory`**: a process of that job only, normally its
  largest; the step that ran it fails, and the other slots are untouched.
- **the container's `limits.memory`, reached by the slots together**: the
  kernel swaps from every job, so all of them slow down, and with the
  container's swap full the largest process anywhere in the container is
  killed, which can belong to any job.
- **the host's**, when the container and the agents together exhaust it: a
  process anywhere on the host, an agent's included.

The kernel's `oom-kill:` line names the cgroup that ran out (`oom_memcg=`): a
job's ends in `docker-<id>.scope`, the container's is `lxc.payload.<ci>`.
Paging runs at the disk's speed (measured 2026-12-14 on one host: about 135
MiB/s each way, 226 s to read 40 GiB back), so a job that holds more than its
RAM finishes, slower.

**When tasks run out** it looks different: no `oom-kill:` line, and no log. A
fork or thread creation is refused (the host's kernel log reads
`fork rejected by pids controller`), the job's runner itself can die, its
container exits, and GitHub reports the runner lost communication, with no log
of the step that was running (measured 2026-12-14). `pids.peak` in the job's
`docker-<id>.scope` cgroup, read while it runs, is the number the cap is sized
from.

### 4.5 Nothing in the container upgrades by itself

The `images:ubuntu/26.04` image carries neither `unattended-upgrades` nor
`needrestart` (measured 2026-12-16), so nothing in the container upgrades or
restarts by itself; its packages, Docker and iptables among them, are upgraded
deliberately, with the slots stopped: `/update-stack` does it, with the agent host's
own update. If automatic upgrades are ever added
inside, the needrestart exemption is written there first: `dockerd`,
`containerd` and the slot units are ordinary services to it, and a restart of
`dockerd` kills every job. A job's own packages come from the image, and a
rebuild (step 6.3) upgrades them.

```bash
incus exec <ci> -- dpkg-query -W needrestart unattended-upgrades </dev/null   # no packages found
```

### 4.6 What the container does to a unit's hardening

The image's systemd generator, `/etc/systemd/system-generators/lxc`, writes
`/run/systemd/system/service.d/zzz-lxc-service.conf` at every boot: a drop-in
for every service. Under systemd 259 in an unprivileged container it sets
`ProcSubset=all`, `ProtectProc=default`, `ProtectControlGroups=no`,
`ProtectKernelTunables=no`, `NoNewPrivileges=no` and `PrivateNetwork=no`, and
empties `LoadCredential=` and `ImportCredential=` (read 2026-12-16). So inside
the container a unit's `NoNewPrivileges=true` and its `LoadCredential=` do
nothing, and nothing logs it. `SetCredential=` still works, and writes the
secret into a unit file. Two consequences: a script reads its secret from a
root-only file itself (section 5.4), and what a job may not do is enforced by
Docker (`--cap-drop ALL`, `no-new-privileges`), never by the slot unit. The
unit file is not the effective value; `systemctl show` is:

```bash
incus exec <ci> -- systemctl show <ci>-runner@1 -p NoNewPrivileges -p ProtectKernelTunables </dev/null   # both =no
```

## 5. The machinery: what the files in `<src-dir>` do

Read this before writing or adapting the files; step 6.1 delivers them. In a
repository whose own gates read every shell script and every committed line, as
agent-fleet's `portable-shell` and `leak` gates do, each Linux-only line of the
machinery carries the repository's Linux-only mark (the machinery runs only in
the Linux container), and no committed line names a home directory or a slot
unit's instance name written out (the template's name, the slot number and
`.service`), which the `leak` gate's public pattern reads as an e-mail
address: the runner lives outside any home
(`/opt/actions-runner`), and a script builds an instance name from the slot
number.

### 5.1 The fence

A script run as root by a oneshot unit, before Docker:

```ini
[Unit]
Description=CI containers: egress firewall (DOCKER-USER / INPUT rules)
Before=docker.service
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/opt/<ci>/firewall.sh start
ExecReload=/opt/<ci>/firewall.sh start
ExecStop=/opt/<ci>/firewall.sh stop

[Install]
WantedBy=multi-user.target
```

It filters everything that enters the container from a job bridge, matched by
the bridge prefix (`iptables -i <bridge-prefix>+`), with two chains of its own,
each reached by one jump inserted first:

- **forwarded traffic** (`DOCKER-USER` to the egress chain): replies
  (`ESTABLISHED,RELATED`) returned; DNS on udp and tcp 53 to the container's
  own resolvers returned; everything to `10.0.0.0/8`, `172.16.0.0/12`,
  `192.168.0.0/16`, `169.254.0.0/16`, `100.64.0.0/10` (a tailnet's range),
  `127.0.0.0/8` and the container's default gateway dropped, and for IPv6
  `fc00::/7`, `fe80::/10` and `::1`; the rest returned, which is the internet.
- **traffic to the container itself** (`INPUT` to the input chain): replies
  accepted, everything else dropped. `DOCKER-USER` never sees it.

It reads the resolvers and the gateway when it runs, so after the container's
network configuration changes, the firewall unit is restarted. Its `status`
mode exits 0 only when both jumps hold.

- **One Docker network per slot, never one network with `enable_icc=false`.**
  Docker refuses `enable_icc=false` in an unprivileged Incus container (`stat
  /proc/sys/net/bridge/bridge-nf-call-iptables: no such file or directory`,
  measured 2026-12-14): there is no `br_netfilter`, so traffic between two
  ports of one bridge never reaches iptables. With a bridge per slot and at
  most one container on it, any path from one job to another is routed
  through the container, where the egress chain drops it (`172.16.0.0/12`),
  and Docker's own isolation between networks drops it as well.
- **A job's DNS does not cross the egress chain.** It goes through Docker's
  embedded resolver (`127.0.0.11`), which forwards from the container's own
  namespace: the allow rule's packet counters stayed 0 across lookups, and
  lookups kept working with port 53 dropped above it (measured 2026-12-14). The
  rule lets a job query the resolver directly, and stays first.
- **The fence leaves the internet open.** A job can send anything it was given
  to any public address; what protects a secret is which workflows receive it.

### 5.2 The job image

A Dockerfile in `<src-dir>`, built inside the container by the image tool (step
6.3). Each rule below carries what breaks without it:

- **Pinned:** the base image by digest, and every download by exact version
  and checksum. An unpinned download is a different job image on every build.
- **A version `ARG` is declared right above the layer that uses it**, and the
  source commit's `ARG` last: a changed `ARG` invalidates every `RUN` after its
  declaration, so a misplaced one rebuilds the whole image for a one-tool bump.
- **The runner refuses to run as root**, so the image ends as `<runner-user>`,
  with `ENV USER=<runner-user>`: Docker sets `HOME` from the passwd entry, never
  `USER`.
- **Root installs what the system owns, the job user what the tools look for
  in its home.** System packages, gems, standalone binaries, the runner's
  `bin/installdependencies.sh` and a browser's system libraries need root. An
  SDK a build tool may extend later, browser builds and a local service's own
  downloads go in as `<runner-user>`, into the paths the tools look in for
  that user; a directory root makes that a job writes later (the Node tool
  cache) is `chown`ed to it.
- **The job environment is the image's `ENV`** (`JAVA_HOME`, an SDK's home,
  `PATH`). Neither the runner nor a systemd unit reads a login profile, and the
  image's `ENV` is what the runner, every step, and a `docker run <image> bash`
  used to inspect the image all inherit.
- **The tool cache is `/opt/hostedtoolcache`, named by `RUNNER_TOOL_CACHE` in
  the `ENV`**, the first variable the runner reads for it, and by
  `AGENT_TOOLSDIRECTORY` too where the workflows use `actions/setup-python`:
  its Linux builds are compiled for that prefix and fail anywhere else
  (`CONTRIBUTING.md` section 9). A Node
  placed at `/opt/hostedtoolcache/node/<version>/x64` with its `x64.complete`
  marker beside it is found by `actions/setup-node` without a download.
- **Nothing persists from one job to the next, the tool cache included.** A
  workflow written for a long-lived runner, one that lets a setup action or a
  browser download fill the cache once and reuses it, downloads again in
  every job here. What it must not download every time is baked into the
  image's cache, and a version bump of it is an image rebuild.
- **`WORKDIR` is the runner's directory** at the end of the image: the
  supervisor starts `./run.sh`, a relative path.
- **What a job cannot wait for is in the image.** A container starts empty and
  nothing survives a job, so a cold job downloads every tool it does not find,
  in every run: a service that fetches its own downloads on first start can
  miss the readiness window it is started in, and a browser is downloaded
  again by every run that needs one. Browsers, a local service's downloads
  and SDK components are baked in, at the paths the tools look in for
  `<runner-user>`; a job's npm packages and build dependencies are not,
  because they change with every commit.
- **An Android SDK** goes in as `<runner-user>` at the path the build scripts
  default to, named by `ANDROID_HOME` in the `ENV`, with its licences accepted
  during the build (`yes | sdkmanager --licenses`) and every component the
  build asks for installed by `sdkmanager --install`. The directory stays
  writable, so the Android Gradle Plugin can still fetch a component the image
  lacks: slower, never broken. The JDK that plugin supports is `JAVA_HOME` and
  first on `PATH`. Some command-line tools releases ship `sdkmanager` as a
  shim that downloads a larger tool under `~/.android` on first run; the layer
  that runs it removes that download again, since a job never needs it.
- **No sudo** (`no-new-privileges` makes it unusable), and **no Docker client
  or socket** for a job.
- **The host's AppArmor profiles reach into a job.** The container's own
  Incus profile carries a bare `file,` rule, so a job's `exec` of a binary
  enters any profile of the HOST that attaches to that binary's resolved path.
  That profile cannot name the libraries overlayfs maps from outside the job's
  root, and the loader fails: `cannot apply additional memory protection after
  relocation: Permission denied`, exit 127, with neither Docker's
  `docker-default` nor `--security-opt apparmor=unconfined` making a
  difference (measured 2026-12-14 and 2026-12-16). The host's kernel log names
  the profile, with no `namespace=` field (a profile of the container's own
  would carry one) and the reason `Failed name lookup - disconnected path`:

  ```bash
  sudo journalctl -k --since -10min | grep 'apparmor="DENIED"' | grep -o 'profile="[^"]*"\|namespace="[^"]*"\|info="[^"]*"' | sort | uniq -c
  ```

  Disabling the container's own profiles changes nothing (measured
  2026-12-16). The image moves each such binary the repository runs to a path
  no profile names (`dpkg-divert --local --rename --divert <new path> --add
  <path>`) and leaves a link at its own path: AppArmor attaches by the
  resolved path, so the link runs for every caller. A copy ahead on `PATH`
  misses a caller that pins `PATH`, as a test that runs its fakes with
  `PATH=<fakes>:/usr/bin:/bin` does. For a binary that is itself a link (uutils'
  `who` links into a multicall directory) the resolved path is the link's
  target, so the target is what moves. The binaries
  at risk are measured: each name `ls /etc/apparmor.d` lists ON THE HOST that
  is a command in the image, run in a job container, is broken where its
  output carries that loader error; a profile's file name is not always every
  binary it takes (the `hostname` profile also takes `domainname` and its
  family). On an Ubuntu 26.04 host that was `hostname`, `locale`, `lsblk`,
  `systemd-detect-virt` and `who` (measured 2026-12-16). The sweep runs again
  after a change to the host's `apparmor` package, which can add a profile.
- **A job's `/dev/shm` is Docker's 64 MiB**, and the supervisor passes no
  `--shm-size`: Playwright starts Chromium with `--disable-dev-shm-usage`, and
  Xvfb's shared memory is System V IPC, which does not live in `/dev/shm`. A
  browser test suite run that way passed at 64 MiB, and `/dev/shm` read 0 MiB
  used throughout (measured 2026-12-16). A repository whose browser starts
  without that switch measures `/dev/shm` in a job while its tests run, and
  only then adds `--shm-size`, a tmpfs charged to the job's own memory.
- **The runner version is the image's.** GitHub stops accepting a runner
  version some time after a newer one is released, and a runner it considers
  outdated updates itself at startup, in every container, before it takes a
  job; the version and its checksum are bumped and the image rebuilt when
  actions/runner releases.
- **The image is built and kept in the container's Docker store; there is no
  registry.** A rebuilt container, or the same CI on another host, builds the
  image again. A locally built image has no repository digest, so the image
  file names a tag or an image ID.

The image tool has one mode per job: `build` tags
`<image-repo>:ci-linux-<YYYY.MM.DD>-<commit, 9 hex>` and refuses a tag that
exists, since a tag names one build for its whole life; `rollout <tag>` makes
it the image of the next container of every slot, a running job keeping its
own, and moves the old value to the previous-image file; `rollback` swaps the
two; `prune`, from the daily timer, removes every other tag, dangling images
and build cache unused for a week, and refuses to remove anything when the
image file does not resolve; `status` prints both and the local images.

### 5.3 The supervisor and its slot unit

One supervisor per slot, as root (the Docker socket is root-equivalent). Its
per-container values are constants at its top: the repository, the runner
group id, the labels, the runner name prefix, the network and bridge
prefixes, the per-job caps (CPUs, RAM, RAM plus swap, tasks), `RUN_MAX` and
`IDLE_MAX`. In a loop:

1. Resolve the image file. An image not in the local store is refused before
   a registration is minted, because Docker would try a pull and fail.
2. `POST /repos/<owner>/<repo>/actions/runners/generate-jitconfig` with the
   name `<prefix>-<slot>-<8 hex>`, the runner group (id 1, the Default group:
   a configuration minted with it for an organisation's repository, measured
   2026-12-14, and for a user's repository, whose runner listing shows no
   group, measured 2026-12-16; a refused one is `generate-jitconfig failed` in
   the slot's journal), the
   labels and `work_folder: "_work"`. A just-in-time runner gets exactly the
   labels given and nothing else, so `self-hosted`, `Linux` and `X64` are
   listed beside `<label>`.
3. Write `ACTIONS_RUNNER_INPUT_JITCONFIG=<blob>` to a mode-600 file in the
   unit's private `RuntimeDirectory`, and start the job container:

   ```bash
   docker run -d --rm --init --name <ci>-<slot>-<8 hex> --label <ci>.slot=<slot> \
     --network <ci>-<slot> \
     --memory <ram> --memory-swap <ram-plus-swap> --cpus <cpus> --pids-limit <tasks> \
     --cap-drop ALL --security-opt no-new-privileges \
     --log-driver json-file --log-opt max-size=10m --log-opt max-file=2 \
     --env-file <runtime-dir>/jit-<slot>.env <image> ./run.sh
   ```

   No host mount, no Docker socket, no host network. `--init` puts a reaper at
   PID 1 for the processes a job's tools orphan. The container's log is only
   the runner's own lines, which the supervisor reads.
4. Every 10 s: a container that exited is gone (`--rm`); `Running job:` in
   `docker logs` means the job started; a job running past `RUN_MAX` gets
   `docker stop -t 30`; a container idle past `IDLE_MAX` is recycled, unless a
   job has just been assigned, read from the log line, then the API's `busy`
   flag, then the log line again. An unused registration is replaced once a
   day; a busy one, or an API that does not answer, is left for the next look.
5. Remove the container if it is still there, the env file, and the
   registration (`DELETE /repos/<owner>/<repo>/actions/runners/<id>`). The
   registration outlives the runner that ran its job: the DELETE succeeded
   after every job in the slots' journals (read 2026-12-16). A 404, a
   registration already gone, is not an error.
6. A container that ended within 20 s backs the slot off 30 s, so a bad image
   or a refused configuration never becomes a hot loop.

On start it removes the containers its slot left behind (`docker ps -aq
--filter label=<ci>.slot=<slot>`) and deletes its slot's offline registrations
named `<prefix>-<slot>-*`. **The dash after the slot is load-bearing**: it
keeps slot 1 from matching slot 10, and from matching a runner registered by
hand as `<prefix>-1`. A `TERM` stops its container (30 s) and cleans up as in
step 5. `--slot N` takes 1 to 99 (the bridge name), `--dry-run` prints the
request and the `docker run` with every secret masked and creates nothing, and
`--prepare` checks the fence and creates the slot's network. Its API URL,
image file, token file and timings can be overridden from the environment,
which systemd never sets, so a test drives the real loop against a stub API and
a stub image.

- **`RUN_MAX` is a backstop above GitHub's own timeout, never the timeout
  itself**: the longest `timeout-minutes` of a job on `<label>`, plus the
  cancellation timeout during which a cancelled job still runs its
  `if: always()` steps, plus a margin. Raising a job's `timeout-minutes` past
  it means raising `RUN_MAX`, or the supervisor kills the job first.
- **The fence is checked before any container starts**: both jumps must hold,
  or the slot refuses. `iptables -C` is classified by its MESSAGE, never its
  exit code: iptables-nft 1.8.11 exits 2 `Chain '...' does not exist` with the
  firewall stopped, 1 `Bad rule (does a matching rule exist in that chain?)`
  with a jump gone, and also 1 `Failed to initialize nft: Address family not
  supported by protocol` when it cannot run at all (measured 2026-12-14). The
  message says which, so nobody hunts a missing rule when the check is
  broken.
- **Every API call carries the token in a curl configuration read from a
  pipe** (`curl -K <(printf 'header = "Authorization: Bearer %s"\n' ...)`),
  never on a command line, in the environment or in a log line.

The slot unit, `/etc/systemd/system/<ci>-runner@.service`; the instance name is
the slot:

```ini
[Unit]
Description=CI runner supervisor, slot %i (one throwaway container per job)
Wants=network-online.target
After=network-online.target docker.service <ci>-firewall.service
Requires=docker.service <ci>-firewall.service

[Service]
Type=simple
ExecStart=/opt/<ci>/supervisor.sh --slot %i
KillMode=mixed
TimeoutStopSec=120
Restart=always
RestartSec=10
RuntimeDirectory=<ci>-runner-%i
RuntimeDirectoryMode=0700
ProtectSystem=full
ProtectHome=true
PrivateTmp=true
ProtectKernelModules=true
ProtectClock=true
ProtectHostname=true
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
RestrictRealtime=true
LockPersonality=true

[Install]
WantedBy=multi-user.target
```

- `Requires=` the firewall unit, so a stopped fence stops the slots.
- `KillMode=mixed`: the `TERM` reaches the supervisor alone, which stops its
  container and deletes the registration within `TimeoutStopSec`.
- `AF_NETLINK`: iptables-nft talks netlink; without it the fence check cannot
  run and no container starts.
- Not set, on purpose: `PrivateNetwork=`, `PrivateDevices=`, `ProtectProc=`
  and `SystemCallFilter=`. The Docker client needs the socket, the network and
  a normal `/proc`.
- A job runs under `dockerd`, outside this unit, so none of its directives
  reaches a job: `SKILL.md` section 7's warnings about `RestrictSUIDSGID=` and
  `ProtectClock=` concern a runner unit whose jobs are its own children.
- `NoNewPrivileges=`, `ProtectKernelTunables=`, `ProtectControlGroups=` and
  `LoadCredential=` are left out: inside the container they do nothing (step
  4.6), and a unit that carries them reads as hardened where it is not.

The prune unit is a oneshot of the image tool's `prune`, `Requires=` and
`After=docker.service`; its timer runs `OnCalendar=daily` with
`RandomizedDelaySec=1h` and `Persistent=true`.

### 5.4 The token

A fine-grained personal access token, its repository access ONLY
`<owner>/<repo>`, with the repository permission **Administration: Read and
write**: `generate-jitconfig`, the runner listing at start and the runner
deletion all need it, and nothing else is needed. A second container serving
another repository gets a token of its own.

It lives in the container as `/etc/<ci>/runner-supervisor.token`, owned by
root, mode 600. The supervisor reads it once, at start, and refuses unless it
is a regular file (not a link) owned by root with mode 600 and not empty; its
journal names the finding and never the content, and says which source a start
used. The just-in-time blob is single-use, and the runner removes it from its
own environment before any job step runs, so a job never sees it. ACCEPTED:
root in the container can read the token file and a running job container's
blob (`docker inspect`, `/proc/<pid>/environ`).

### 5.5 The install script

Run as root from the delivered copy, idempotent, re-run after every delivery:

- it installs `docker.io`, `docker-buildx`, `iptables`, `jq` and `curl` where
  missing, the scripts to `/opt/<ci>/` (mode 755) and the units to
  `/etc/systemd/system/`, then `daemon-reload`, and makes `/etc/<ci>` root-only
  (mode 700) for the token file (step 6.2) and the image files, without writing
  either;
- it enables the firewall unit and starts or reloads it, then refuses unless
  `firewall.sh status` holds;
- it refuses, naming the command to run, when the container cannot hold its
  slots: the swap allowance (`/sys/fs/cgroup/memory.swap.max`) or the swap the
  container sees (`SwapTotal`) is less than `<n-slots>` times the per-job swap,
  `pids.max` is less than `<n-slots>` times the per-job tasks plus 2000, Docker's
  `NCPU` differs from `nproc`, or a slot's `--cpus` exceeds `NCPU`. The sizes
  are read from the supervisor it installed; the first container's script
  writes the two as a literal 2, in this check and in the slot units it
  reports on. A swap file's first page is its header, so a file made at the
  declared size shows 4 KiB less: compare in MiB, rounded up;
- it enables and starts NO slot and NOT the prune timer: a started slot
  registers a runner that takes real jobs, so that is the cut-over (step 7.5).

## 6. Install, token, image

### 6.1 Deliver and install [admin]

From a checkout of the commit to install, on the host:

```bash
c=$(git rev-parse HEAD)
git archive --format=tar --add-virtual-file="<src-dir>/SOURCE_COMMIT:$c" "$c" <src-dir> \
  | incus exec <ci> -- bash -c "rm -rf /opt/<ci>/src && mkdir -p /opt/<ci>/src && tar -x -C /opt/<ci>/src"
incus exec <ci> -- /opt/<ci>/src/<src-dir>/install.sh </dev/null
```

`git archive` of a commit, never of a working tree, is what makes
`SOURCE_COMMIT` true. The install script prints the firewall's state, the
capacity it read, each slot unit's state, the image file and whether a token
file is present; a refusal exits 1 naming the command to run.

### 6.2 The token [admin]

From a file only you can read, without the token touching a command line, the
environment or a terminal. First that it answers, through a curl configuration
on a pipe:

```bash
printf 'header = "Authorization: Bearer %s"\n' "$(tr -d '[:space:]' < <token-file>)" \
  | curl -sS -o /dev/null -w '%{http_code}' -K - -H 'Accept: application/vnd.github+json' \
    https://api.github.com/repos/<owner>/<repo>/actions/runners                  # 200
```

Then into the container, root-only from its first byte (step 6.1 made
`/etc/<ci>`), and the hash prefixes compared, never the token printed:

```bash
tr -d '[:space:]' < <token-file> | incus exec <ci> -- sh -c 'umask 077; cat > /etc/<ci>/runner-supervisor.token; chown root:root /etc/<ci>/runner-supervisor.token; chmod 600 /etc/<ci>/runner-supervisor.token'
tr -d '[:space:]' < <token-file> | sha256sum | cut -c1-12
incus exec <ci> -- sh -c 'sha256sum < /etc/<ci>/runner-supervisor.token' </dev/null | cut -c1-12   # the same
```

What happens to `<token-file>` then is an install choice: a staging copy made
only for this step is shredded (`shred -u <token-file>`); a copy kept in the
host's secrets store, readable by its owner alone (mode 600), stays there for
another runner host of the same repository or a later re-copy. To rotate the token:
replace the file, then restart each slot while it has no job (step 7.3 says
how to tell). A token with an expiry date gets a scheduled reminder before it
(`/scheduled-tasks`): an expired token stops every slot at its next
registration.

### 6.3 Build and roll out the image [admin]

```bash
incus exec <ci> -- /opt/<ci>/src/<src-dir>/image.sh build </dev/null
incus exec <ci> -- /opt/<ci>/image.sh rollout <tag printed by build> </dev/null
incus exec <ci> -- /opt/<ci>/supervisor.sh --slot 1 --dry-run </dev/null
```

The dry run prints the request body, the `docker run` line and the timing,
every secret masked, and creates nothing; it is the one place the per-job caps
are read back in full.

Then the supervisor's own test, which drives the real loop with the real Docker
and the real fence against a stub API and a stub image, and needs no token:

```bash
incus exec <ci> -- /opt/<ci>/src/<src-dir>/supervisor.test.sh </dev/null   # supervisor.test.sh: PASS (<n> cases)
```

Exit 2 is NO VERDICT, an instrument or machine fault (no Docker, no fence, the
stub image not built), never a pass.

## 7. Prove it, then cut over

### 7.1 Prove the fence

The supervisor's `--prepare` checks the fence and creates a slot's network, and
starts nothing:

```bash
incus exec <ci> -- /opt/<ci>/supervisor.sh --slot 1 --prepare </dev/null   # firewall rules in place; network <ci>-1 ... exists
```

From a container started with the supervisor's exact flags on that network
(the `docker run` line `--dry-run` prints in step 6.3, without `--env-file`
and with a shell or a test program in place of `./run.sh`: no registration
is minted), probe each target
below, and pair every probe with the same one from `<ci>` itself, which shows
the target is alive, and with the firewall stopped, which shows the block is
the fence's:

| Target | from `<ci>` | from the job container | firewall stopped |
|---|---|---|---|
| a public HTTPS endpoint, by name | resolves, answers | resolves, answers | |
| the host on the Incus bridge | open | blocked | open |
| the host's uplink address | open | blocked | open |
| the host's tailnet address | open | blocked | open |
| a listener on `<ci>`'s own address | open | blocked | open |
| the same listener through the slot's bridge gateway | open | blocked | open |
| the other slot's container | open | blocked | blocked, by Docker's isolation between networks |
| another CI container on the same Incus bridge (a closed port: a refusal is an answer) | refused, so reachable | blocked | refused, so reachable |

The rules and the verdicts hold after `systemctl restart docker` in the
container (measured 2026-12-14), and with the firewall stopped a slot refuses
to start a container. The last row applies with a second CI container on the
host (step 3.4); a probe of a closed port tells reachable (refused at once)
from blocked (no answer within the timeout), so it needs no listener in the
other container.

### 7.2 Start the slots on a test label

Before the first slot registers, the repository's Actions settings hold an
outside contributor's run until it is approved, and give a job's
`GITHUB_TOKEN` read-only by default (Settings, Actions, General); a slot runs
whatever workflow file the event carries (section 9). Both read back:

```bash
gh api repos/<owner>/<repo>/actions/permissions/fork-pr-contributor-approval   # "approval_policy":"all_external_contributors"
gh api repos/<owner>/<repo>/actions/permissions/workflow                       # "default_workflow_permissions":"read"
```

Swap the installed supervisor's labels for a TEST label, so no real job lands
on an unproven slot, keeping the delivered copy beside it, then START the
slots without enabling them:

```bash
incus exec <ci> -- bash -c 'cp -p /opt/<ci>/supervisor.sh /opt/<ci>/supervisor.sh.delivered && sed -i "s/^LABELS=.*/LABELS='"'"'[\"self-hosted\",\"Linux\",\"X64\",\"<test-label>\"]'"'"'/" /opt/<ci>/supervisor.sh && grep -n "^LABELS=" /opt/<ci>/supervisor.sh && bash -n /opt/<ci>/supervisor.sh && echo syntax-ok' </dev/null   # linux-only: GNU sed in the Linux container
incus exec <ci> -- systemctl is-active <ci>-firewall docker </dev/null
incus exec <ci> -- systemctl start <ci>-runner@1 <ci>-runner@2 </dev/null
incus exec <ci> -- journalctl -u '<ci>-runner@*' -n 12 --no-pager -o cat </dev/null
gh api repos/<owner>/<repo>/actions/runners --jq '.runners[] | "\(.name) \(.status) \(.busy)"'
```

Healthy: each slot logs `starting <ci>-<slot>-<hex> from <image>`, and the API
lists `<n-slots>` runners `<prefix>-<slot>-<hex>`, `online`, not busy.

### 7.3 The acceptance runs

On a branch whose workflows name the test label, dispatch the heaviest
workflow and one run of every other kind of job that will run here; each passes
whole. A repository whose own gate pins the label sets a workflow may name (as
agent-fleet's `workflow-safety` gate does) gets the test set admitted on that
branch too, beside the real one; the branch is never landed and is deleted
after the runs. It is pushed only once the slots are online: a push triggers
its workflows at once, and a job whose labels no online runner carries waits
queued, up to 24 hours. Which runner took each job comes from the jobs API:

```bash
gh api repos/<owner>/<repo>/actions/runs/<run id>/jobs -q '.jobs[] | "\(.name) \(.runner_name) \(.conclusion)"'
```

**A green run whose jobs were skipped, or ran on another runner, proves nothing
about the slots**: a path filter or a `runs-on` the slots do not carry makes a
green run with no job here. Every job counted carries a `<prefix>-<slot>-<hex>`
runner name.

While the heaviest run is going, measure what sizes the per-job caps: `incus
exec <ci> -- docker stats --no-stream </dev/null` for a moment's reading, and
the job container's own cgroup inside the container,
`/sys/fs/cgroup/system.slice/docker-<full id>.scope`, whose `memory.peak`,
`memory.swap.peak` and `pids.peak` are high-water marks; `memory.peak` counts
the job's page cache too, which the kernel drops under the cap, and the `anon`
line of its `memory.stat` is what it can only swap out. The cgroup goes with
the container, so they
are read repeatedly while the job runs, and the last reading is the run's
peak. A cap below a job's peak is found only by the job dying partway through
(the OOM line, or for tasks the lost runner, in section 4.4), never by
anything refusing to start.

- **Keep the host quiet during acceptance.** The jobs share the host's CPUs
  and disk: a timing-sensitive suite went red during a large copy on the same
  host and green on a quiet re-run (2026-12-15).
- **Never restart a slot under a running job.** A restart stops the slot's
  container and the job in it, and the run stays `in_progress` on GitHub until
  it is force-cancelled (2026-12-14). Cancel the run, wait for it to close,
  then restart. A job is running when `docker logs` of the slot's container
  (`docker ps --filter label=<ci>.slot=<slot>`) shows `Running job:`.

### 7.4 The real label

The install script puts the delivered supervisor, which carries the real
`<label>`, back over the test copy; then each slot is restarted while it has no
job:

```bash
incus exec <ci> -- /opt/<ci>/src/<src-dir>/install.sh </dev/null
incus exec <ci> -- grep -n '^LABELS=' /opt/<ci>/supervisor.sh </dev/null    # the real <label>
incus exec <ci> -- systemctl restart <ci>-runner@<slot> </dev/null         # each slot, idle
incus exec <ci> -- rm -f /opt/<ci>/supervisor.sh.delivered </dev/null      # step 7.2's copy, no longer needed
```

### 7.5 Cut over

1. Stop and disable the old runners' services on the old host, before or as
   the slots are enabled: **any other runner carrying `<label>` keeps taking
   jobs beside the slots.** Disabled, not deregistered, keeps the rollback one
   command; GitHub removes a self-hosted runner that has been offline for 14
   days.
2. Enable the slots and the prune timer:

   ```bash
   incus exec <ci> -- systemctl enable --now <ci>-prune-images.timer <ci>-runner@1 <ci>-runner@2 </dev/null
   ```

3. Confirm on the landing branch: one real run passes, its jobs on
   `<prefix>-<slot>-<hex>` runners (step 7.3's jobs API).

**Never two runners with the same name.** Just-in-time names carry 8 random
hex, and the dash after the slot keeps a runner registered by hand out of the
startup cleanup; a runner registered on two hosts takes jobs on both
(`SKILL.md` section 7).

**Rollback**: on the old host, enable and start its runner services again; in
the container, `systemctl disable --now <ci>-runner@1 <ci>-runner@2` stops each
slot's container, and any job in it, and deletes its registration.

## 8. After a host reboot, or a change to its CPUs

Each of these is read again after a host reboot, and the CPU line after any
change to a VM host's CPUs, because each can come back different:

```bash
cat /sys/devices/system/cpu/online /sys/devices/system/cpu/present    # the same list
swapon --show                                                         # every swap file
incus info <ci> </dev/null | grep -E '^Status'                        # RUNNING
incus exec <ci> -- systemctl is-active <ci>-firewall docker <ci>-runner@1 <ci>-runner@2 </dev/null
incus exec <ci> -- bash -c "echo NCPU=\$(docker info --format {{.NCPU}}) nproc=\$(nproc)" </dev/null
python3 <fleet>/.claude/skills/machine-setup/installation/check
```

- **CPUs.** A CPU hot-added to a running VM guest comes up present but
  offline, and stays so until onlined
  (`sudo sh -c 'echo 1 > /sys/devices/system/cpu/cpu<N>/online'`), measured
  2026-12-14 on an Incus VM guest; the udev rule Ubuntu ships for it,
  `40-vm-hotadd.rules`, applies to Hyper-V and Xen guests only. Row
  `cpus-online` of the check judges it.
- **The container.** With `boot.autostart` unset, Incus restores each
  instance's last state when it starts: a container running at shutdown starts
  again, and one that was stopped stays stopped. The `Status` line above is
  the check: row `ci-ceilings` names a declared container that is not
  running here and passes, because the install's other hosts run other
  containers.
- **swap and `/tmp`**: rows `swap` and `tmp-limits`; the container's swap
  allowance draws on the host's swap (step 3.2).
- **The fences**: the host's own, where it has one (step 3.4), and the
  container's firewall unit, which starts before Docker.

## 9. What is and is not isolated

Isolated between jobs: the filesystem (a fresh container from read-only
layers), processes, the registration (single-use), privileges (no
capabilities, `no-new-privileges`), and the network to everything private and
to the other slots.

Not isolated:

- **The internet** (section 5.1).
- **Code from any branch**: a runner runs workflow code from any branch pushed
  to the repository. A fork's pull request runs the fork's OWN workflow files,
  so a job condition that keeps forks off, and a trigger list without
  `pull_request`, bind only the workflows on the repository's branches: a
  fork's copy can drop the one and add the other back. On a public repository the
  lock that holds is the repository's Actions setting that requires approval
  before an outside contributor's run starts (step 7.2), and the rule is never
  to approve one for a fork; `CONTRIBUTING.md` section 9 states it for this
  repository.
- **The kernel and the hardware**: every slot shares the host's kernel, CPU
  caches, memory bandwidth, swap and disk; ceilings are not reservations, so
  busy slots slow each other and the agents.
- **Disk space**: a job container's writable layer has no quota on this
  storage; a runaway job is bounded by `RUN_MAX` and by the pool.
- **Root in the container**: it can read the token file and a running job's
  blob (section 5.4).

**Where a job writes `/tmp`.** Three different `/tmp`s are in play: the host's,
which the agents share and no job writes, so a full host `/tmp` fails no CI job
and freeing it fixes none; the container's own tmpfs, which no job writes
either, only what runs in the container itself, and which fills by bytes or by
inodes like the host's (`SKILL.md` section 4); and a job's, which is part of
its container's writable layer, on the pool, gone with the container. A job
run directly in the container, as a process rather than in a container of its
own, writes the container's tmpfs and leaves there what it does not remove.

```bash
incus exec <ci> -- df -h /tmp </dev/null; incus exec <ci> -- df -i /tmp </dev/null
```

**Nothing a job leaves on disk can be read after it ends**: what a workflow
does not upload as an artifact is deleted with its container, and so is the
container's own log.

## 10. Troubleshooting

| Symptom (a slot's journal, unless marked) | Meaning |
|---|---|
| `refusing to start containers` | the fence is not in place, or its check cannot run: the message says which (section 5.3); `firewall.sh status` |
| `refusing to start` naming the token file | the token file is missing, empty, a link, not root's, or not mode 600: install it again (step 6.2) |
| `generate-jitconfig failed (N in a row)` | the token (expired, wrong permission), the network, or GitHub |
| `range of CPUs is from 0.01 to N.00` | `dockerd` started before `limits.cpu` was raised: restart Docker, slots stopped (step 4.4) |
| `image ... is not in the local store` | the image file names an image never built here, or pruned: `image.sh status` |
| `ended (exited) after` under 20 s, then `backing off` | the container died at once: a bad image, or a runner refusing its configuration; or the job really was that short |
| (in a job) `runner lost communication`, no log, the slot's container gone | the job's task cap: the host's kernel log reads `fork rejected by pids controller` (section 4.4, when tasks run out) |
| `the job passed <RUN_MAX>s, stopping it` | a job outlived `RUN_MAX`: GitHub's own timeout should have ended it first |
| `idle for <IDLE_MAX>s, recycling` | normal: an unused registration is replaced once a day |
| (in a job) a step dies `Killed`, processes vanish mid-run | an OOM kill: read the HOST's kernel log, `sudo dmesg -T \| grep -iE 'out of memory\|oom-kill'`, and its `oom_memcg=` (section 4.4); then check the swap is there, `swapon --show` on the host and the container's `memory.swap.max` |
| (in a job) a run is far slower than usual, and `vmstat 5` on the host shows `si`/`so` busy | the jobs hold more than their RAM and are paging at the disk's speed |
| (in a job) `cannot apply additional memory protection after relocation` | a host AppArmor profile attached to that binary's resolved path; the host's kernel log names it (section 5.2) |
| (in a job) `ENOSPC` | the Incus pool is full: `incus exec <ci> -- df -h / </dev/null` |
| (on GitHub) a run stuck `in_progress` after a slot restart | its container is gone: force-cancel the run (step 7.3) |

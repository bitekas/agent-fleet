#!/usr/bin/env bash
# Puts the throwaway-runner machinery in place inside the Incus container fleet-ci (the playbook
# .claude/skills/machine-setup/technical/ci-container.md, sections 5.5 and 6.1). Root. Idempotent: run it again after
# every delivery of a new .github/runners/.
#
#   install.sh
#
# Run from the delivered copy of .github/runners/ (it installs the files beside it):
#   - the packages it needs: docker.io, docker-buildx, iptables, jq, curl (apt, only when missing);
#   - /opt/fleet-ci/{supervisor.sh,firewall.sh,image.sh};
#   - /etc/systemd/system/{fleet-ci-runner@.service,fleet-ci-firewall.service,fleet-ci-prune-images.service,
#     fleet-ci-prune-images.timer}, then daemon-reload;
#   - /etc/fleet-ci/ (mode 700: the token file in it is the operator's, mode 600, never written here);
#   - the firewall: enabled and (re)applied, then a check that its two jumps hold (`firewall.sh status`);
#   - fleet-ci's AppArmor profiles that break a job's binaries: disabled, and unloaded (see APPARMOR_DISABLE);
#   - a check that fleet-ci can hold its TWO slots: swap for both (limits.memory.swap, and the swap fleet-ci sees),
#     tasks for both (limits.processes), Docker's CPU count equal to fleet-ci's, and a slot's CPUS within it, against
#     the sizes in the installed supervisor.sh. None can be set from in here, so a shortfall exits 1 naming the command.
# It enables and starts NO slot and NOT the prune timer: a started slot registers a runner that takes real jobs, so that
# is the cut-over (step 7.5).
set -euo pipefail

[[ $(id -u) -eq 0 ]] || { echo "install.sh: run as root" >&2; exit 1; }
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
SCRIPTS=(supervisor.sh firewall.sh image.sh)
UNITS=(fleet-ci-runner@.service fleet-ci-firewall.service fleet-ci-prune-images.service fleet-ci-prune-images.timer)
SLOTS=2
for f in "${SCRIPTS[@]}" "${UNITS[@]}"; do
    [[ -f "$HERE/$f" ]] || { echo "install.sh: $HERE/$f is missing; run this from a delivered copy of .github/runners/" >&2; exit 1; }
done

missing=""
command -v docker > /dev/null || missing="$missing docker.io"
docker buildx version > /dev/null 2>&1 || missing="$missing docker-buildx"
command -v iptables > /dev/null || missing="$missing iptables"
command -v jq > /dev/null || missing="$missing jq"
command -v curl > /dev/null || missing="$missing curl"
if [[ -n "$missing" ]]; then
    echo "installing:$missing"
    apt-get update -qq
    # shellcheck disable=SC2086
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq $missing
fi

install -d -m 755 /opt/fleet-ci
install -d -m 700 /etc/fleet-ci
for f in "${SCRIPTS[@]}"; do install -m 755 "$HERE/$f" "/opt/fleet-ci/$f"; done
for f in "${UNITS[@]}"; do install -m 644 "$HERE/$f" "/etc/systemd/system/$f"; done
systemctl daemon-reload
echo "installed /opt/fleet-ci/{${SCRIPTS[*]}} and ${#UNITS[@]} units"

systemctl enable fleet-ci-firewall.service > /dev/null 2>&1
if systemctl is-active --quiet fleet-ci-firewall.service; then
    systemctl reload fleet-ci-firewall.service
else
    systemctl start fleet-ci-firewall.service
fi
echo "firewall: $(systemctl is-enabled fleet-ci-firewall.service), $(systemctl is-active fleet-ci-firewall.service)"

if /opt/fleet-ci/firewall.sh status > /dev/null 2>&1; then echo "firewall rules: in place"; else
    echo "install.sh: the firewall rules are NOT in place after starting fleet-ci-firewall.service" >&2; exit 1; fi

# APPARMOR PROFILES THAT BREAK A JOB. fleet-ci's own AppArmor profiles attach to a binary by its path, and a job's exec
# of that path transitions into the profile from Docker's docker-default, which cannot then map the job's libraries:
# the loader fails with "cannot apply additional memory protection after relocation", exit 127. A copy of the binary
# ahead on PATH does not reach a caller that pins PATH (agent-revive's installation check tests run `hostname` with
# PATH=<fakes>:<python>:/usr/bin:/bin). These profiles confine nothing fleet-ci needs, so each one measured to break a
# job binary is disabled the distribution's way: a link in /etc/apparmor.d/disable/ keeps it unloaded at boot, and
# apparmor_parser -R unloads it now. Measured on Ubuntu 26.04 (2026-12-16); after an apparmor package change in
# fleet-ci, the playbook's sweep (section 5.2) is run again and this list follows it.
APPARMOR_DISABLE=(hostname locale lsblk systemd-detect-virt who)
loaded() { grep -q "^$1 (" /sys/kernel/security/apparmor/profiles; }
for p in "${APPARMOR_DISABLE[@]}"; do
    [[ -f "/etc/apparmor.d/$p" ]] || continue
    [[ -e "/etc/apparmor.d/disable/$p" ]] || ln -s "/etc/apparmor.d/$p" "/etc/apparmor.d/disable/$p"
    if loaded "$p"; then apparmor_parser -R "/etc/apparmor.d/$p"; fi
    if loaded "$p"; then echo "install.sh: the AppArmor profile $p is still loaded after apparmor_parser -R" >&2; exit 1; fi
done
echo "AppArmor profiles that break a job: disabled (${APPARMOR_DISABLE[*]})"

# CAPACITY FOR THE SLOTS. Two readings for swap, because they fail separately:
#   - /sys/fs/cgroup/memory.swap.max is fleet-ci's own swap allowance, limits.memory.swap; with that key unset (its
#     default, `true`) it reads 0, and no job gets swap whatever --memory-swap says;
#   - SwapTotal in /proc/meminfo is what fleet-ci sees: the host's swap capped by that allowance, so it reads 0 when the
#     host's swap file is off even with the allowance set.
# Both must cover SLOTS x (MEMORY_SWAP - MEMORY). A swap file's first page is its header, so a file made at the
# declared size shows 4 KiB less: the comparison is in MiB, rounded up. Tasks: pids.max must cover SLOTS x PIDS and the
# rest of fleet-ci (dockerd, containerd and its shims, systemd, the supervisors: about 100 tasks idle), given 2000.
sv=/opt/fleet-ci/supervisor.sh
size_mib() {
    local v
    v=$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')
    case $v in
        *g) echo $(( ${v%g} * 1024 )) ;;
        *m) echo "${v%m}" ;;
        *) echo "install.sh: cannot read the size '$1' in $sv" >&2; return 1 ;;
    esac
}
mem=$(size_mib "$(sed -n 's/^MEMORY=//p' "$sv")") && memswap=$(size_mib "$(sed -n 's/^MEMORY_SWAP=//p' "$sv")") || exit 1
pids=$(sed -n 's/^PIDS=//p' "$sv")
[[ $pids =~ ^[0-9]+$ ]] || { echo "install.sh: cannot read PIDS in $sv" >&2; exit 1; }
need_swap=$(( SLOTS * (memswap - mem) )); need_pids=$(( SLOTS * pids + 2000 ))
allow=$(cat /sys/fs/cgroup/memory.swap.max); if [[ $allow == max ]]; then allow_mib=$need_swap; else allow_mib=$(( allow >> 20 )); fi
seen_mib=$(( ($(awk '/^SwapTotal:/{print $2}' /proc/meminfo) + 1023) / 1024 ))
tasks=$(cat /sys/fs/cgroup/pids.max); [[ $tasks == max ]] && tasks=$need_pids
echo "capacity for $SLOTS slots: swap allowed ${allow_mib} MiB, swap seen ${seen_mib} MiB, need ${need_swap} MiB; tasks ${tasks}, need ${need_pids}"
short=0
if (( allow_mib < need_swap )); then short=1
    echo "install.sh: fleet-ci may use $allow_mib MiB of swap; $SLOTS slots need $need_swap. On the host: incus config set fleet-ci limits.memory.swap=$(( (need_swap + 1023) / 1024 ))GiB" >&2; fi
if (( allow_mib >= need_swap && seen_mib < need_swap )); then short=1
    echo "install.sh: fleet-ci sees $seen_mib MiB of swap; $SLOTS slots need $need_swap. The host's swap file is off or too small (the playbook, step 3.2)" >&2; fi
if (( tasks < need_pids )); then short=1
    echo "install.sh: fleet-ci may run $tasks tasks; $SLOTS slots need $need_pids. On the host: incus config set fleet-ci limits.processes=$need_pids" >&2; fi
# CPUs. dockerd keeps the CPU count it saw when it started (NCPU) and refuses a --cpus above it, so NCPU must equal
# fleet-ci's own count, and a slot's CPUS must fit in it, or every slot fails at its first docker run.
cpus=$(sed -n 's/^CPUS=//p' "$sv")
[[ $cpus =~ ^[0-9]+$ ]] || { echo "install.sh: cannot read CPUS in $sv" >&2; exit 1; }
ncpu=$(docker info --format '{{.NCPU}}' 2> /dev/null)
[[ $ncpu =~ ^[0-9]+$ ]] || { echo "install.sh: docker info did not answer; is dockerd running?" >&2; exit 1; }
here=$(nproc)
echo "CPUs: Docker counts $ncpu, fleet-ci has $here, a slot may use $cpus"
if (( ncpu != here )); then short=1
    echo "install.sh: Docker counts $ncpu CPUs but fleet-ci has $here: dockerd keeps the count it saw when it started. Stop both slots, then: systemctl restart docker" >&2
elif (( cpus > ncpu )); then short=1
    echo "install.sh: a slot's CPUS=$cpus is more than fleet-ci's $ncpu CPUs, and docker run --cpus would refuse it. On the host: incus config set fleet-ci limits.cpu=$cpus (or more), then restart Docker here" >&2; fi
(( short == 0 )) || exit 1

for s in $(seq 1 "$SLOTS"); do units="${units:-} fleet-ci-runner@$s.service"; done
for unit in $units fleet-ci-prune-images.timer; do
    echo "$unit: $(systemctl is-enabled "$unit" 2> /dev/null || true), $(systemctl is-active "$unit" 2> /dev/null || true)"
done
echo "image file: $(/opt/fleet-ci/image.sh resolve 2>&1 || true)"
tok=/etc/fleet-ci/runner-supervisor.token
if [[ -s $tok ]]; then
    echo "token file: present, mode $(stat -c %a $tok), owner $(stat -c %U $tok)"   # linux-only: runs in the Linux CI container
else
    echo "token file: absent"
fi

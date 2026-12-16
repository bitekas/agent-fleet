#!/usr/bin/env python3
"""Regression guard for machine-setup/installation/check.

Runs the real check as a subprocess against a copy of the fleet's FIXTURE
INSTALL (tests/fixtures/install) in a temporary directory, with a planted host:
MACHINE_SETUP_SYSROOT points the check's file reads at a fixture tree
(needrestart's config, /tmp, /proc/meminfo, /proc/mounts, /proc/cmdline,
/sys/devices/system/cpu, /sys/fs/cgroup, /var/run/reboot-required), and FAKE
systemctl, apt-config, unattended-upgrade, loginctl and X tools sit on a PATH
that holds nothing else, except the real perl, which the replay must be. Fleet
host settings, HOME and the agents root are temporary too. Nothing outside the
temporary directory is read as the host or written.

WHAT THIS PINS - every row of the check goes red on a planted fault, and the
same harness first shows each row green, so a red below is about the fault:

  - restart-exemption: PASS on the layout SKILL.md section 1 gives - the
    exemption install-agent-fleet's bootstrap-target.sh writes, read from its
    --print-restart-exemption, and the install's CI runner entry in a file of
    its own beside it; FAIL with no needrestart configuration at all, without
    the ^claude-agent- entry (an installed agent unit and a future agent's both
    named), without the container entry, without the CI file (the runner unit
    named), and on a drop-in that does not evaluate, its fix naming the fleet's
    file where that file is absent and a file of the install's own where it is
    there; PASS on conf.d alone with
    needrestart not installed yet (the exemption written first);
    NO VERDICT on a catch-all entry that makes the control read deferred, and
    on a drop-in this user cannot read (skipped when run as root, who can).
  - automatic-updates: FAIL with Unattended-Upgrade "0", with an
    unattended-upgrade that will not run, and with an apt timer disabled;
    NO VERDICT where apt-config does not run.
  - automatic-reboot: FAIL with Automatic-Reboot "true".
  - tmp-limits: FAIL with tmp.min_size_gib above the real total of the planted
    /tmp, and with tmp.min_inodes above its inode total.
  - tmp-sweep: FAIL with the timer disabled; NO VERDICT when the agents root
    belongs to another user (the check cannot read that user's manager).
  - swap: FAIL below swap.min_gib; PASS one header page under it (a swap file
    made at exactly the declared size); NO VERDICT on a meminfo with no SwapTotal.
  - cpus-online: FAIL with two present CPUs offline; ADVISORY with them
    offline under SMT off and under maxcpus= (offline by design), the exit
    staying 0; NO VERDICT with no present list.
  - ci-ceilings: FAIL with memory.max at max and at the host's RAM, with
    pids.max at max, with no CPU quota over every online CPU, with two
    containers whose memory together reaches the host's, and with two whose
    CPU sets together cover every online CPU; PASS with every online CPU but a
    quota, with two containers that together leave the agents memory and
    CPUs, with the declared container not running here (saying it judged
    nothing), and with a declared name that is a prefix of the running one;
    ADVISORY, exit 0, with the declared name absent while another container
    runs undeclared, and with a second container running undeclared beside
    the declared one (which together over-commit the host's RAM, so a PASS
    there would hide them); NO VERDICT with an empty online CPU list, with the
    container's monitor but no
    lxc.payload.<name> (the layout control), with a limit file missing, and on
    a host with no cgroup v2. Each of the row's guards was removed in turn and
    the case naming it went red alone.
  - lingering: FAIL with Linger=no, and for a user logind does not know.
  - test-tools and reboot-pending: ADVISORY on a missing xwd and on a pending
    reboot, and the exit stays 0: an advisory row never changes the verdict.
  - The verdict: exit 0 OK with this host recorded; exit 1 STALE with no record
    and with an older one; exit 1 NO VERDICT with no install context; exit 2
    NOT INSTALLED with no config.json and with a config missing a key.
  - realpath, never abspath: run through a symlinked skill directory, the check
    still finds fleetlib and its own SKILL.md.

NOT COVERED: the darwin branch on Linux (sys.platform decides it; on macOS this
file runs that case alone), and a real needrestart run, which would need root
and a library upgrade - the replay mirrors /usr/sbin/needrestart's selection,
which SKILL.md section 1 says how to confirm by hand.

EXIT: 0 every case as expected, 1 a case failed (each named), 3 NO VERDICT -
the baseline green case did not come out green, so no red below it means
anything, or the installer's exemption could not be read or cut as a case
needs.
"""

import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
CHECK = os.path.join(HERE, "check")
SKILL = os.path.dirname(HERE)
FLEET = os.path.dirname(os.path.dirname(os.path.dirname(SKILL)))
FIXTURE = os.path.join(FLEET, "tests", "fixtures", "install")
REAL_PERL = shutil.which("perl")

T = os.path.realpath(tempfile.mkdtemp(prefix="machine-setup-check-test-"))
results = {"ok": 0, "fail": 0}

# The exemption's one home is the installer: main() reads its text into
# FLEET_CONF. The install's own CI runner entry goes in a file beside it.
BOOTSTRAP = os.path.join(FLEET, ".claude", "skills", "install-agent-fleet", "bootstrap-target.sh")
FLEET_CONF = []
CI_CONF = "$nrconf{override_rc}{qr(^ci-runner-)} = 0;\n1;\n"
APT_ON = """APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
Unattended-Upgrade::Allowed-Origins:: "Example:stable-security";"""


def check(name, cond, detail=""):
    results["ok" if cond else "fail"] += 1
    print(f"{'ok  ' if cond else 'FAIL'} - {name}" + ("" if cond else f": {detail}"))


def write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if mode is not None:
        os.chmod(path, mode)


def fakebin(omit=()):
    """A PATH directory of builtin-only fakes, each reading its behaviour from
    the environment, plus the real perl."""
    d = tempfile.mkdtemp(dir=T, prefix="bin-")
    tools = {
        "systemctl": r"""case "$*" in
  "list-unit-files --no-legend --plain claude-agent-*.service") printf '%s\n' "$FAKE_AGENT_UNITS" ;;
  "is-enabled apt-daily.timer apt-daily-upgrade.timer") printf '%s\n' ${FAKE_APT_TIMERS:-enabled enabled} ;;
  "--user is-enabled "*) printf '%s\n' "${FAKE_SWEEP_ENABLED:-enabled}" ;;
  "--user is-active "*) printf '%s\n' "${FAKE_SWEEP_ACTIVE:-active}" ;;
  "--user show "*) printf '%s\n' "Tue 2026-01-13 05:00:01 UTC" ;;
  *) printf 'unexpected systemctl %s\n' "$*" >&2; exit 9 ;;
esac""",
        "apt-config": r"""[ "$1" = dump ] && [ -z "$FAKE_APT_FAILS" ] || exit 100
printf '%s\n' "$FAKE_APT" """,
        "unattended-upgrade": r"""exit "${FAKE_UU_RC:-0}" """,
        "loginctl": r"""case "${FAKE_LINGER:-yes}" in
  nouser) printf 'Failed to look up user %s: No such process\n' "$2" >&2; exit 1 ;;
  *) printf '%s\n' "${FAKE_LINGER:-yes}" ;;
esac""",
        # X tools with no display start and then fail: present, exit non-zero.
        "xwd": "exit 1", "xinput": "exit 1", "xprop": "exit 1", "convert": "exit 0",
    }
    for name, body in tools.items():
        if name not in omit:
            write(os.path.join(d, name), "#!/bin/sh\n" + body + "\n", 0o755)
    os.symlink(REAL_PERL, os.path.join(d, "perl"))
    return d


def fleet_conf(drop=None):
    """The installer's exemption, or that text without the one line holding <drop>."""
    lines = FLEET_CONF[0].splitlines(keepends=True)
    kept = [ln for ln in lines if drop is None or drop not in ln]
    if len(kept) != len(lines) - (drop is not None):
        print(f"NO VERDICT: the installer's exemption has no single line holding {drop!r}, so that case cannot be "
              "planted")
        sys.exit(3)
    return "".join(kept)


# The CI container's cgroup on the planted host: a ceiling on each of memory
# (8 GiB against a 16,000,000 kB host), tasks and CPUs (2 of the 4 online).
PAYLOAD = {"memory.max": str(8 * 1024 ** 3), "pids.max": "4000", "cpu.max": "max 100000",
           "cpuset.cpus.effective": "1-2"}


def sysroot(dropin=True, ci=CI_CONF, main=True, swap_kb=8 * 1024 * 1024, reboot=None, extra_conf=None,
            present="0-3", online="0-3", smt="notsupported", cmdline="BOOT_IMAGE=/vmlinuz ro quiet",
            cgroup2=True, payload=None, payload_name="ci-box", cgroup_dirs=(), more=None):
    """A planted host; dropin=True is the installer's exemption, None none.
    present/online None leaves that CPU list out; payload overrides PAYLOAD's
    files (a value of None leaves that file out), payload=False plants no
    container; cgroup_dirs are other cgroup directories at the top; more maps
    the name of each further running container to its files, over PAYLOAD's."""
    root = tempfile.mkdtemp(dir=T, prefix="root-")
    confd = os.path.join(root, "etc", "needrestart", "conf.d")
    os.makedirs(confd)
    if dropin is True:
        dropin = fleet_conf()
    if dropin is not None:
        write(os.path.join(confd, "agent-fleet.conf"), dropin)
    if ci is not None:
        write(os.path.join(confd, "agent-fleet-ci.conf"), ci)
    if extra_conf:
        write(os.path.join(confd, "zz-extra.conf"), extra_conf)
    if main:
        # needrestart.conf's own shape: stock entries, then the conf.d include.
        write(os.path.join(root, "etc", "needrestart", "needrestart.conf"),
              "$nrconf{override_rc} = { qr(^dbus) => 0, qr(^user@\\d+\\.service) => 0 };\n"
              f"if(-d q({confd})) {{ foreach my $fn (sort <{confd}/*.conf>) "
              "{ eval do { local(@ARGV, $/) = $fn; <>}; die \"Error parsing $fn: $@\" if($@); } }\n")
    os.makedirs(os.path.join(root, "tmp"))
    write(os.path.join(root, "proc", "meminfo"),
          "MemTotal:       16000000 kB\n" + (f"SwapTotal:      {swap_kb} kB\n" if swap_kb is not None else ""))
    write(os.path.join(root, "proc", "mounts"), "tmpfs /tmp tmpfs rw,nosuid,nodev 0 0\n")
    if reboot is not None:
        write(os.path.join(root, "var", "run", "reboot-required"), "*** System restart required ***\n")
        write(os.path.join(root, "var", "run", "reboot-required.pkgs"), reboot)
    write(os.path.join(root, "proc", "cmdline"), cmdline + "\n")
    cpu = os.path.join(root, "sys", "devices", "system", "cpu")
    for name, value in (("present", present), ("online", online), ("smt/control", smt)):
        if value is not None:
            write(os.path.join(cpu, name), value + "\n")
    cg = os.path.join(root, "sys", "fs", "cgroup")
    os.makedirs(cg)
    if cgroup2:
        write(os.path.join(cg, "cgroup.controllers"), "cpuset cpu io memory pids\n")
    for d in cgroup_dirs:
        os.makedirs(os.path.join(cg, d))
    planted = {} if payload is False else {payload_name: payload or {}}
    planted.update(more or {})
    for cname, over in planted.items():
        for name, value in dict(PAYLOAD, **over).items():
            if value is not None:
                write(os.path.join(cg, f"lxc.payload.{cname}", name), value + "\n")
        os.makedirs(os.path.join(cg, f"lxc.monitor.{cname}"), exist_ok=True)
    return root


def install(config=None, record=True, version=None):
    """A copy of the fixture install with this skill's context filled in."""
    inst = tempfile.mkdtemp(dir=T, prefix="install-")
    shutil.copytree(os.path.join(FIXTURE, ".claude"), os.path.join(inst, ".claude"), dirs_exist_ok=True)
    ctx = os.path.join(inst, ".claude", "skills", "machine-setup")
    shutil.rmtree(ctx, ignore_errors=True)
    os.makedirs(os.path.join(ctx, "installation"))
    if config is not False:
        write(os.path.join(ctx, "config.json"), json.dumps(config or base_config()))
    if record:
        v = version if version is not None else declared()
        write(os.path.join(ctx, "installation", ".install-state.json"),
              json.dumps({"hosts": {socket.gethostname(): {"version": v, "by": "INSTRUCTION.md"}}}))
    return inst


def declared():
    with open(os.path.join(SKILL, "SKILL.md"), encoding="utf-8") as f:
        for ln in f:
            if ln.startswith("version:"):
                return int(ln.split(":")[1])
    return 0


def base_config(**over):
    cfg = {"restart_exemption": {"units": ["ci-runner-1.service"], "containers": ["ci-box"]},
           "tmp": {"min_size_gib": 0, "min_inodes": 0}, "swap": {"min_gib": 4},
           "tmp_sweep": {"timer": "fixture-sweep.timer"}}
    for k, v in over.items():
        cfg[k] = v
    return cfg


def host_settings(owner_root=None):
    agents = owner_root or os.path.join(T, "agents")
    os.makedirs(agents, exist_ok=True)
    path = os.path.join(T, f"host-{abs(hash(agents))}.json")
    write(path, json.dumps({"schema": 1, "agents_root": agents, "fleet_checkout": FLEET,
                            "claims_dir": os.path.join(T, "claims")}))
    return path


HOME = os.path.join(T, "home")
os.makedirs(HOME, exist_ok=True)


def run(inst, root, bindir, check_path=CHECK, host=None, **env_extra):
    env = {"PATH": bindir, "HOME": HOME, "PYTHONDONTWRITEBYTECODE": "1",
           "FLEET_CONTEXT_ROOT": inst, "MACHINE_SETUP_SYSROOT": root,
           "FLEET_HOST_CONFIG": host or host_settings(),
           "FAKE_AGENT_UNITS": "claude-agent-ada.service enabled enabled", "FAKE_APT": APT_ON}
    env.update({k: str(v) for k, v in env_extra.items()})
    p = subprocess.run([sys.executable, check_path], cwd=inst, env=env, capture_output=True,
                       text=True, timeout=120, stdin=subprocess.DEVNULL)
    lines = [ln for ln in p.stdout.splitlines() if ln.strip()]
    rows = {}
    for ln in lines[:-1]:
        parts = ln.split(None, 2) if not ln.startswith("NO VERDICT") else ["NO VERDICT"] + ln[len("NO VERDICT"):].split(None, 1)
        if len(parts) >= 2:
            rows[parts[1]] = (parts[0], parts[2] if len(parts) > 2 else "")
    return p.returncode, rows, (lines[-1] if lines else p.stderr.strip())


def row_is(rows, name, state):
    return rows.get(name, ("missing", ""))[0] == state


def main():
    if not sys.platform.startswith("linux"):
        p = subprocess.run([sys.executable, CHECK], capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL, env={**os.environ, "FLEET_CONTEXT_ROOT": FIXTURE})
        check("off Linux the check is NO VERDICT, exit 1, saying it judges a Linux host",
              p.returncode == 1 and p.stdout.strip().startswith("NO VERDICT") and "Linux" in p.stdout,
              f"rc={p.returncode} out={p.stdout!r}")
        return finish()
    if not REAL_PERL:
        print("NO VERDICT: no perl on this machine; the replay this test drives is Perl")
        sys.exit(3)
    p = subprocess.run(["sh", BOOTSTRAP, "--print-restart-exemption"], capture_output=True, text=True, timeout=60,
                       stdin=subprocess.DEVNULL)
    if p.returncode != 0 or "$nrconf{override_rc}" not in p.stdout:
        print(f"NO VERDICT: {BOOTSTRAP} --print-restart-exemption printed no exemption "
              f"(exit {p.returncode}: {p.stderr.strip()[:200]}), so no host can be planted with it")
        sys.exit(3)
    FLEET_CONF[:] = [p.stdout]

    BIN = fakebin()
    # ---- the baseline: every row green, this host recorded -> exit 0 ----------
    rc, rows, last = run(install(), sysroot(), BIN)
    judged = ("restart-exemption", "automatic-updates", "automatic-reboot", "tmp-limits",
              "tmp-sweep", "swap", "cpus-online", "ci-ceilings", "lingering", "test-tools", "reboot-pending")
    green = rc == 0 and last.startswith("OK:") and all(row_is(rows, r, "PASS") for r in judged)
    if not green:
        print(f"NO VERDICT: the baseline host did not come out green (rc={rc}, last={last!r}, rows={rows}); "
              "no red case below could mean anything")
        sys.exit(3)
    check("baseline: every row PASS and OK, exit 0", True)

    def red(name, row, state, code, inst=None, root=None, bindir=None, host=None, needle="", **env):
        rc, rows, last = run(inst or install(), root or sysroot(), bindir or BIN, host=host, **env)
        detail = rows.get(row, ("missing", ""))[1]
        check(name, row_is(rows, row, state) and rc == code and needle in detail,
              f"rc={rc} row={rows.get(row)} last={last!r}")

    # ---- restart-exemption ---------------------------------------------------
    red("no needrestart configuration at all: restart-exemption FAIL, exit 2",
        "restart-exemption", "FAIL", 2, root=sysroot(dropin=None, ci=None, main=False),
        needle="no needrestart configuration")
    red("the exemption without ^claude-agent-: FAIL naming the installed and the future agent unit",
        "restart-exemption", "FAIL", 2, root=sysroot(dropin=fleet_conf(drop="qr(^claude-agent-)")),
        needle="claude-agent-ada.service")
    red("the exemption without ^claude-agent-: FAIL telling the install to use a file of its own, never the fleet's",
        "restart-exemption", "FAIL", 2, root=sysroot(dropin=fleet_conf(drop="qr(^claude-agent-)")),
        needle="in a file of this install's own beside agent-fleet.conf, never in it")
    red("needrestart installed, no fleet exemption: FAIL telling the install to write the fleet's file",
        "restart-exemption", "FAIL", 2, root=sysroot(dropin=None), needle="write the fleet's exemption")
    red("the exemption without its container entry: FAIL naming the CI container",
        "restart-exemption", "FAIL", 2, root=sysroot(dropin=fleet_conf(drop="override_cont")), needle="ci-box")
    red("without the install's own CI file beside it: FAIL naming the CI runner unit",
        "restart-exemption", "FAIL", 2, root=sysroot(ci=None), needle="ci-runner-1.service")
    red("a drop-in that does not evaluate: FAIL, it does not load",
        "restart-exemption", "FAIL", 2, root=sysroot(dropin="this is not perl {{{\n1;\n"), needle="does not load")
    red("needrestart not installed yet, the exemption in conf.d: PASS, saying so",
        "restart-exemption", "PASS", 0, root=sysroot(main=False), needle="not installed yet")
    red("a catch-all override_rc entry: the control reads deferred, NO VERDICT, exit 1",
        "restart-exemption", "NO VERDICT", 1, root=sysroot(extra_conf="$nrconf{override_rc}{qr(.)} = 0;\n1;\n"),
        needle="control")
    if os.geteuid() != 0:
        r = sysroot()
        os.chmod(os.path.join(r, "etc", "needrestart", "conf.d", "agent-fleet.conf"), 0)
        red("a drop-in this user cannot read: NO VERDICT naming sudo, never a FAIL",
            "restart-exemption", "NO VERDICT", 1, root=r, needle="sudo")
        os.chmod(os.path.join(r, "etc", "needrestart", "conf.d", "agent-fleet.conf"), stat.S_IRUSR | stat.S_IWUSR)
    else:
        print("skip - the unreadable drop-in case: root reads every file")

    # ---- automatic-updates / automatic-reboot ---------------------------------
    red("Unattended-Upgrade \"0\": automatic-updates FAIL",
        "automatic-updates", "FAIL", 2, FAKE_APT=APT_ON.replace('Unattended-Upgrade "1"', 'Unattended-Upgrade "0"'),
        needle="Unattended-Upgrade")
    red("an unattended-upgrade that will not run: FAIL",
        "automatic-updates", "FAIL", 2, FAKE_UU_RC=1, needle="does not run")
    red("an apt timer disabled: FAIL naming the timers",
        "automatic-updates", "FAIL", 2, FAKE_APT_TIMERS="enabled disabled", needle="apt-daily")
    red("apt-config does not run: automatic-updates NO VERDICT",
        "automatic-updates", "NO VERDICT", 1, FAKE_APT_FAILS=1, needle="apt host")
    red("Automatic-Reboot \"true\": automatic-reboot FAIL",
        "automatic-reboot", "FAIL", 2, FAKE_APT=APT_ON + '\nUnattended-Upgrade::Automatic-Reboot "true";',
        needle="ends every session")

    # ---- tmp-limits ------------------------------------------------------------
    root = sysroot()
    st = os.statvfs(os.path.join(root, "tmp"))
    big = int(st.f_blocks * st.f_frsize / 1024 ** 3) + 10
    red("tmp.min_size_gib above the planted /tmp's total: tmp-limits FAIL",
        "tmp-limits", "FAIL", 2, inst=install(base_config(tmp={"min_size_gib": big, "min_inodes": 0})),
        root=root, needle="tmp.min_size_gib")
    if st.f_files:
        red("tmp.min_inodes above the planted /tmp's inode total: tmp-limits FAIL",
            "tmp-limits", "FAIL", 2, inst=install(base_config(tmp={"min_size_gib": 0, "min_inodes": st.f_files + 1})),
            root=root, needle="tmp.min_inodes")
    else:
        print("skip - the inode case: this filesystem reports no fixed inode count")

    # ---- tmp-sweep -------------------------------------------------------------
    red("the sweep timer disabled: tmp-sweep FAIL", "tmp-sweep", "FAIL", 2, FAKE_SWEEP_ENABLED="disabled",
        needle="fixture-sweep.timer")
    if os.geteuid() != 0:
        red("an agents root owned by another user: tmp-sweep NO VERDICT naming the command",
            "tmp-sweep", "NO VERDICT", 1, host=host_settings(owner_root="/"), needle="run as")
    else:
        print("skip - the other-user sweep case: run as root, / is this user's")

    # ---- swap ------------------------------------------------------------------
    red("swap below swap.min_gib: FAIL", "swap", "FAIL", 2, root=sysroot(swap_kb=1024 * 1024), needle="swap.min_gib")
    red("swap one header page under swap.min_gib: PASS, a file made at the declared size",
        "swap", "PASS", 0, root=sysroot(swap_kb=4 * 1024 * 1024 - 4), needle="GiB of swap")
    red("a meminfo with no SwapTotal: swap NO VERDICT", "swap", "NO VERDICT", 1, root=sysroot(swap_kb=None),
        needle="SwapTotal")

    # ---- cpus-online -----------------------------------------------------------
    # with CPUs 2-3 offline the container's effective set is what is online of it
    ONE_CPU = {"cpuset.cpus.effective": "1"}
    red("two present CPUs offline: cpus-online FAIL naming them and the onlining command",
        "cpus-online", "FAIL", 2, root=sysroot(online="0-1", payload=ONE_CPU), needle="CPUs 2,3 of 4")
    red("CPUs offline with SMT off: ADVISORY, the exit stays 0",
        "cpus-online", "ADVISORY", 0, root=sysroot(online="0-1", payload=ONE_CPU, smt="off"), needle="SMT is off")
    red("CPUs offline under maxcpus=: ADVISORY naming it, the exit stays 0",
        "cpus-online", "ADVISORY", 0, root=sysroot(online="0-1", payload=ONE_CPU, cmdline="ro maxcpus=2"), needle="maxcpus=2")
    red("no present CPU list: cpus-online NO VERDICT", "cpus-online", "NO VERDICT", 1,
        root=sysroot(present=None), needle="cannot be read")

    # ---- ci-ceilings -----------------------------------------------------------
    red("the CI container with no memory ceiling: ci-ceilings FAIL", "ci-ceilings", "FAIL", 2,
        root=sysroot(payload={"memory.max": "max"}), needle="no ceiling on memory")
    red("a memory ceiling at the host's RAM: ci-ceilings FAIL, it leaves the agents nothing", "ci-ceilings", "FAIL", 2,
        root=sysroot(payload={"memory.max": str(16000000 * 1024)}), needle="no ceiling on memory")
    red("the CI container with no task ceiling: ci-ceilings FAIL", "ci-ceilings", "FAIL", 2,
        root=sysroot(payload={"pids.max": "max"}), needle="tasks (pids.max max)")
    red("no CPU quota and every online CPU in its set: ci-ceilings FAIL", "ci-ceilings", "FAIL", 2,
        root=sysroot(payload={"cpuset.cpus.effective": "0-3"}), needle="no ceiling on CPUs")
    red("every online CPU in its set but a quota: ci-ceilings PASS, the quota is the ceiling", "ci-ceilings", "PASS", 0,
        root=sysroot(payload={"cpuset.cpus.effective": "0-3", "cpu.max": "200000 100000"}), needle="a quota of 2 CPUs")
    red("the declared container not running here: PASS that says it judged nothing", "ci-ceilings", "PASS", 0,
        root=sysroot(payload=False), needle="nothing to judge: ci-box does not run")
    red("a declared name that is a prefix of the running one: judged apart, never matched", "ci-ceilings", "PASS", 0,
        inst=install(base_config(restart_exemption={"units": ["ci-runner-1.service"], "containers": ["ci", "ci-box"]})),
        needle="not running here: ci")
    red("the container's monitor but no lxc.payload.<name>: NO VERDICT, never a pass", "ci-ceilings", "NO VERDICT", 1,
        root=sysroot(payload=False, cgroup_dirs=("lxc.monitor.ci-box",)), needle="no lxc.payload.ci-box")
    two = install(base_config(restart_exemption={"units": ["ci-runner-1.service"], "containers": ["ci-box", "ci-two"]}))
    small = str(1024 ** 3)
    red("two containers each under the host's RAM, together over it: ci-ceilings FAIL", "ci-ceilings", "FAIL", 2,
        inst=two, root=sysroot(more={"ci-two": {}}), needle="together may hold 16.0 GiB")
    red("two containers whose CPU sets together cover every online CPU: ci-ceilings FAIL", "ci-ceilings", "FAIL", 2,
        inst=two, root=sysroot(more={"ci-two": {"memory.max": small, "cpuset.cpus.effective": "0,3"}}),
        needle="together can occupy all 4 online CPUs")
    red("two containers sharing two of four CPUs, memory under the host's: ci-ceilings PASS", "ci-ceilings", "PASS", 0,
        inst=two, root=sysroot(more={"ci-two": {"memory.max": small}}), needle="ci-two 1.0 GiB")
    red("the declared name absent and another container running undeclared: ADVISORY naming both, exit 0",
        "ci-ceilings", "ADVISORY", 0,
        inst=install(base_config(restart_exemption={"units": ["ci-runner-1.service"], "containers": ["ci-bx"]})),
        needle="ci-bx does not run here, and ci-box runs undeclared")
    red("a second container running undeclared beside the declared one: ADVISORY naming it, exit 0",
        "ci-ceilings", "ADVISORY", 0, root=sysroot(more={"ci-two": {}}),
        needle="ci-two runs undeclared: its ceilings are judged neither alone nor together")
    red("an empty online CPU list: ci-ceilings NO VERDICT, never a CPU judgment against zero CPUs",
        "ci-ceilings", "NO VERDICT", 2, root=sysroot(online=""), needle="online CPU list is empty")
    red("a limit file missing: ci-ceilings NO VERDICT naming the directory", "ci-ceilings", "NO VERDICT", 1,
        root=sysroot(payload={"pids.max": None}), needle="lxc.payload.ci-box")
    red("not a cgroup v2 host: ci-ceilings NO VERDICT", "ci-ceilings", "NO VERDICT", 1,
        root=sysroot(cgroup2=False), needle="cgroup v2")

    # ---- lingering -------------------------------------------------------------
    red("Linger=no: lingering FAIL", "lingering", "FAIL", 2, FAKE_LINGER="no", needle="enable-linger")
    red("a user logind does not know: lingering FAIL", "lingering", "FAIL", 2, FAKE_LINGER="nouser",
        needle="enable-linger")

    # ---- advisory rows never change the exit ----------------------------------
    red("xwd missing: test-tools ADVISORY, the exit stays 0", "test-tools", "ADVISORY", 0,
        bindir=fakebin(omit=("xwd",)), needle="xwd (x11-apps)")
    red("a reboot due: reboot-pending ADVISORY naming the packages, the exit stays 0",
        "reboot-pending", "ADVISORY", 0, root=sysroot(reboot="linux-image-example\n"), needle="linux-image-example")

    # ---- the verdict -----------------------------------------------------------
    rc, rows, last = run(install(record=False), sysroot(), BIN)
    check("every row PASS but no record for this host: STALE, exit 1", rc == 1 and last.startswith("STALE"),
          f"rc={rc} last={last!r}")
    rc, rows, last = run(install(version=declared() - 1), sysroot(), BIN)
    check("an older recorded version: STALE naming both versions, exit 1",
          rc == 1 and last.startswith("STALE") and f"declares {declared()}" in last, f"rc={rc} last={last!r}")
    empty = tempfile.mkdtemp(dir=T, prefix="nothing-")
    rc, rows, last = run(empty, sysroot(), BIN)
    check("no install context: NO VERDICT, exit 1, nothing looked at", rc == 1 and last.startswith("NO VERDICT"),
          f"rc={rc} last={last!r}")
    rc, rows, last = run(install(config=False), sysroot(), BIN)
    check("no config.json: NOT INSTALLED naming the install command, exit 2",
          rc == 2 and last.startswith("NOT INSTALLED") and "install -m 644" in last, f"rc={rc} last={last!r}")
    bad = base_config()
    del bad["tmp_sweep"]
    rc, rows, last = run(install(config=bad), sysroot(), BIN)
    check("a config without tmp_sweep.timer: NOT INSTALLED naming the key, exit 2",
          rc == 2 and "tmp_sweep.timer" in last, f"rc={rc} last={last!r}")

    # ---- realpath: through a symlinked skill directory --------------------------
    link = os.path.join(T, "linked-skill")
    os.symlink(SKILL, link)
    rc, rows, last = run(install(), sysroot(), BIN, check_path=os.path.join(link, "installation", "check"))
    check("run through a symlinked skill directory: still OK, exit 0", rc == 0 and last.startswith("OK:"),
          f"rc={rc} last={last!r}")
    return finish()


def finish():
    shutil.rmtree(T, ignore_errors=True)
    print(f"\npassed {results['ok']}, failed {results['fail']}")
    if results["fail"]:
        sys.exit(1)
    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(T, ignore_errors=True)

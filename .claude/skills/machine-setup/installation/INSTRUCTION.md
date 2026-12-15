# Setting up a host with machine-setup

None of these steps is per agent: step 1 is once per install, steps 2 to 5 once
per host, before its first agent runs through a night. Steps 2 to 4 need root
([admin]). Each step names the `SKILL.md` section that holds its command and its
reason; the commands live there, once. Run `installation/check` (beside this
file) at any point: it reads, changes nothing, and names what is still missing.

`config.json` and `installation/.install-state.json` are the INSTALL's files:
they live in the skill's install context, which `fleet where machine-setup`
prints.

## 1. Declare what the hosts need

```bash
CTX="$(fleet where machine-setup)"
mkdir -p "$CTX/installation"
install -m 644 config.example.json "$CTX/config.json"   # then edit it
```

`install -m 644`, not `cp`: the fleet tree is read-only and `cp` keeps that
mode. Replace every value; each key's `_comment` says what it is. The sizes are
measured from the heaviest run the install's hosts carry, never guessed.

## 2. [admin] The restart exemption, then automatic updates

`SKILL.md` section 1. The fleet's exemption,
`/etc/needrestart/conf.d/agent-fleet.conf`, is written by
`install-agent-fleet`'s `bootstrap-target.sh` on a host with an administrator;
where the file is absent, write it first with the command there. When
`restart_exemption.units` names a
CI runner unit that `^actions\.runner\.` does not match, write this install's
own file beside it, one `override_rc` line per such unit name prefix; the
fleet's file already defers every container, `restart_exemption.containers`
included. Then install `needrestart` and `unattended-upgrades` with the
command there. Automatic reboot stays at its default, off.

## 3. [admin] /tmp

`SKILL.md` section 4: the `tmp.mount` drop-in with `size=` and `nr_inodes=` at
least `tmp.min_size_gib` and `tmp.min_inodes`, applied by a remount or at the
next boot.

## 4. [admin] Swap

`SKILL.md` section 6: a swap file of at least `swap.min_gib` GiB, and its fstab
line so it survives a reboot.

## 5. The /tmp sweep and lingering, as the agents user

`SKILL.md` section 5: the install's own sweep, enabled as the user timer
`tmp_sweep.timer` names. Lingering: `SETUP.md` section 1, step 3.

## 6. Record the host

Write this host's entry in `installation/.install-state.json` in the install
context (`$CTX` above), keyed by host, so `check` can tell set-up-and-current
from stale on every machine the committed file travels to. Run from this
skill's directory:

```bash
python3 - SKILL.md "$CTX/installation/.install-state.json" <<'PY'
import json, re, socket, sys, time, pathlib
skill, state = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
v = int(re.search(r"^version:\s*(\d+)$", skill.read_text(), re.M).group(1))
doc = json.loads(state.read_text()) if state.exists() else {}
doc.setdefault("hosts", {})[socket.gethostname()] = {
    "version": v, "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "by": "INSTRUCTION.md"}
state.parent.mkdir(parents=True, exist_ok=True)
state.write_text(json.dumps(doc, indent=2) + "\n")
print("recorded version", v, "on", socket.gethostname())
PY
```

## 7. Check until it exits 0

Run `installation/check` as the agents user, so its `tmp-sweep` row can read
that user's timer. Every FAIL row names its section; a NO VERDICT row names the
command that can judge it. The `test-tools` and `reboot-pending` rows are
advisory and never change the exit.

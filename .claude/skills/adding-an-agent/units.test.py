#!/usr/bin/env python3
"""units.test.py - the seven target blocks of SKILL.md, run as written.

Offline: no systemctl, no sudo, no tmux server, no claude, no opencode, no real
unit, no write outside a temp directory. It READS /etc/systemd/system's
claude-agent-*.service files once (check P), because the port block reads them.
Prints one line per check and ALL CHECKS PASSED, or names every failure.

THE SUBJECT IS THE TEXT OF SKILL.md. Each block is found by its fence info
string (`bash auth-file`, `bash take-lease`, `bash first-run`, `bash
status-line`, `bash opencode-port`, `bash agent-unit`, `bash watchdog-unit`),
its FIRST line is filled with synthetic values exactly as the skill tells Claude
to fill it, and the block runs under bash, as `ssh <target> bash -s` runs it. A
copy of the commands kept here would stay green while the skill's own lines
drifted; reading the skill is what makes this test about the skill. A first line
that still holds a placeholder after the fill is a hand-filled value this test
does not know: NO VERDICT, never a guess. Check L also reads the `bash
agent-plist` block's second line, without running it; plists.test.py runs it.

THE TWO HARNESSES. The agent-unit, watchdog-unit and auth-file blocks keep ONE
body for Claude Code and opencode and take the harness's values on their first
line: `harness=`, `port=`, `model=`, `variant=`, `limits=`, `keyvar=`. Every
check below that names no harness runs with the Claude Code defaults
(`harness=claude-code`, the rest empty), which must render exactly what the
blocks rendered before they knew of opencode: those checks are the proof that
the opencode values change nothing for a Claude Code agent.

WHAT EACH CHECK IS FOR

A. The agent unit (templates/claude-agent.service.example through the
   `agent-unit` block), in both forms (`form=system` and `form=user`). The
   block's own control grep prints a count above 0 and its second grep prints
   nothing - no placeholder and no `#system: `/`#user: ` form marker left;
   `systemd-analyze verify` exits 0, in the scope of the form; TMUX_TMPDIR,
   RuntimeDirectory and the boot handshake's T= all name
   %t/claude-tmux-<agent>, so the session's socket directory follows whichever
   service manager runs the unit (a literal path in one of them is a session the
   watchdog and the handshake cannot reach); the user form installs to
   default.target with no User= line and prints no root command, and the system
   form carries exactly User=<the agents user> and WantedBy=multi-user.target
   and prints ONE `sudo sh -c` that installs the rendered file to
   /etc/systemd/system, reloads and starts it with --no-block; it records the
   sign-in mode and reads the credential file, required (no `-`), and sets
   PYTHONDONTWRITEBYTECODE=1 for the whole session; and the boot
   message holds none of the characters the template forbids in it. `verify`
   sees an ODD number of apostrophes and passes an even number, so the message
   check is the only thing here that sees the even case.
   A also runs the block in the system form with display names outside
   question 1's grammar (A-Z a-z 0-9, space and `-`, not empty): a backslash
   before `n` followed by `ExecStartPre=+/usr/bin/id`, which the `sed` writes as
   a line of its own that systemd runs as root; `Ada$HOME`, whose `$` is literal
   inside the first line's quotes, so the guard sees it; and the empty name.
   Each must exit 1 with the name guard's own NOT RENDERED line, print no root
   command and write no unit. `Ada Lovelace-2` renders and verifies, its boot
   message naming it. Controls C41-C43 remove the guard; C50 drops the space
   from its set, which only the admitted name's run can see.
B. The watchdog unit (the stall-watchdog example through the `watchdog-unit`
   block), in both forms. It prints EXACTLY ONE line, and that line is ONE `sudo
   sh -c` whose commands are, in the system form, the install of the staged
   config to /etc/agent-fleet/stall-watchdog/<agent>.json (root-owned, where the
   agents user cannot change it), and in both the install of the rendered file,
   `daemon-reload` and `enable --now`, with the staged config and the rendered
   file the only paths outside /etc/systemd/system and /etc/agent-fleet; the
   rendered unit has no placeholder, names the session's tmux directory (the
   system form's /run/claude-tmux-<agent>, the user form's
   /run/user/<uid>/claude-tmux-<agent>) in TMUX_TMPDIR and ReadWritePaths and
   the form's config path in STALL_WATCHDOG_CONFIG, and passes `systemd-analyze
   verify` as a system unit; the staged config is mode 600 and names the same
   directory, the session target and the state directory; the state directory
   exists, mode 700.
D. The first run (`first-run` block), against a fake tmux that records what it
   is asked to start. The session is started on its own socket, in the agent's
   checkout, with exactly the unit's environment: `env -i`, the agent's config
   directory, the credential file sourced, `claude` through `bash -l` with the
   unit's flags. For `token` an onboarding-complete .claude.json is seeded, for
   `login` none, and an existing one is never overwritten.
E. The credential file (`auth-file` block), read the way the agent-health and
   agent-revive skills read it: `pool_pick.py --read-auth-file` must name the
   auth mode and the account from the header, and the shell's `set -a; .`, what
   the first run does, must set the variable to exactly the handed-over value -
   with or without a trailing newline, as safe-box and a paste each leave it.
   The file is mode 600 and the bare copy is removed; `login` gets an empty file;
   a token with no account is refused and nothing is written. Reading the file
   through F15's own reader is the coupling: a header this block writes and that
   reader cannot parse reds here, not at the first account switch.
G. The lease (`take-lease` block), against a pool fixture pool_pick.py reads
   through AGENT_REVIVE_CONFIG. Two agents and ONE account, held by grace: the
   block passes --share, and the lease names both, the agent's credential file
   is the account's token file (header and mode 600), and the block prints
   "2 agents share account x". Two accounts, one free: the free one is taken,
   unshared, and nothing is printed about sharing. Without --share the take of
   a held account is refused, which control C16 plants in the block's own text.
F. The status line (`status-line` block): the token agent's settings get
   usage_statusline.py as their statusLine, every other key kept, an older status
   line replaced, a missing file created, and a file that is not valid JSON left
   exactly as it was.
O. The opencode agent unit (templates/opencode-agent.service.example through
   the same `agent-unit` block, `harness=opencode`), in both forms, once with
   `variant=high limits='total=2300'` and once with both empty. Everything A
   checks that is not tmux holds (the block's two greps, the root command,
   `systemd-analyze verify`, User=/WantedBy=, no form marker, the required
   EnvironmentFile= naming claude-auth.env, PYTHONDONTWRITEBYTECODE), and: the
   directives stand in the order the design lists them; Environment carries
   FLEET_AGENT_HARNESS=opencode, FLEET_AGENT_AUTH=api-key and the four
   FLEET_OPENCODE_* values exactly as filled, an empty one as `NAME=` with
   nothing after it; ExecStart's argv is `agent-daemons.py opencode <agent>
   --name <display name> --follow sched --follow <watch-job>` (the display name
   holds a space, which is why it is single-quoted in the template); no
   directive line holds a `%` (systemd reads it as a specifier, and `verify`
   accepts a valid one, so only this check sees one planted); there is no tmux
   line, no ExecStartPre and no ExecStartPost; and the restart policy is the
   design's (Restart=always, RestartSec=5, RestartPreventExitStatus=2,
   TimeoutStopSec=30).
   O also runs the block with `limits='total=23|00'`: it must print NOT RENDERED
   naming the value, exit 1 and write no unit. The value reaches a `sed`
   replacement, where `|` ends the expression; the block's `case` guard is what
   refuses it, and control C17 removes that guard. And with `harness=bogus` the
   agent-unit block, and the watchdog-unit block, each print their own NOT
   RENDERED naming the harness and render nothing.
   O runs the block once more for each other value path D adds, in the system
   form, the one that prints a root command: `model` holding a newline before
   `ExecStartPre=+/usr/bin/id`, a trailing newline, a backslash before `n`, and
   a backslash before `|`; `variant='high x'`; and `port='478a0'`. Each must
   exit 1 with its own guard's line, `NOT RENDERED: <name>=<value> holds a
   character outside <set>` naming the whole value, print no root command,
   write no unit in either form's place, and run no word of the value (the
   world puts an `x` first on PATH that leaves a file when it runs). Each value
   reaching the `sed` is a fault the block's later checks do not see: a
   newline ends the `sed` command and leaves an empty unit that the block calls
   rendered; backslash-n writes `ExecStartPre=+/usr/bin/id` as a line of its
   own, which systemd runs as root in a system unit, and the system form prints
   the root command; backslash-pipe writes a `|` into the model, and `478a0`
   is rendered as the port, each with the root command printed; and a space in
   an unquoted value runs the word after it in the operator's shell. Controls
   C31-C36
   remove one guard each and C37 unquotes `variant`. The first newline value
   also holds `=` and `+`, which the set refuses on any line, so only the
   trailing newline sees the model guard turned into a `grep` that reads line
   by line (C39). One more run renders a model holding every class the model
   guard admits, `OpenAI/gpt-6.3_astra:v2`, in the system form with its root
   command; control C40 drops `.` from the guard. No run can see `harness`,
   `port`, `model` or `limits` lose its quotes, because none of their values
   holds a space, so O also reads the rule where it is written: the first line
   single-quotes each of the five once. Control C38 unquotes `port` there.
   O runs A's three refused display names and `Ada Lovelace-2` once more with
   the opencode values, in the system form: the same refusals, and the
   admitted name renders with the unit's Description and ExecStart naming it.
W. The opencode watchdog (`watchdog-unit`, `harness=opencode port=47800`), in
   both forms: B's root command, unchanged; a rendered unit with no
   TMUX_TMPDIR line and no tmux ReadWritePaths= line (the state directory's is
   kept), its STALL_WATCHDOG_CONFIG the form's, and `verify` clean; and a staged
   config, mode 600, whose `capture` is {"kind": "opencode"}, whose `opencode`
   names the server's URL and the agent's password and session files, and
   which has no `tmux` key.
   W runs the block in the system form with `port='478a0'`, which would reach
   the staged config's URL, and `port='47800 x'`, whose `x` would run as a
   command were the port unquoted (the world puts an `x` first on PATH that
   leaves a file when it runs). Each must exit 1 with the port guard's own NOT
   RENDERED line, the agent-unit block's word for word, print no root command,
   write no unit and no staged config, and run no word. Controls C44-C45
   remove the guard, and C46 unquotes `port` with the guard kept, which the
   run sees as the word `x` run. `harness` holds no space in any run, so W
   reads its quoting where it is written: the first line single-quotes
   `harness` and `port` once each. Control C48 unquotes `harness` there.
L. The locale, in two checks. The statement check runs on every host: in the
   agent-unit, watchdog-unit and agent-plist blocks
   the line after the first is exactly `LC_ALL=C`, a plain assignment, and no
   line exports LC_ALL (`export`, `declare -x` or `typeset -x` naming it).
   Without the line, in a UTF-8 locale with bash's `globasciiranges` off (bash
   3.2 has no such option and behaves as off), `[!a-z]` admits `B` and an
   accented letter; exported, C reaches every command the block runs.
   Controls C51, C52 and C49
   remove each block's line, and C53, C54 and C55 put `export LC_ALL=C` in its
   place. The behavioural check runs the agent-unit block under `bash +O
   globasciiranges` with LC_ALL set to the first en_* UTF-8 locale `locale -a`
   lists under which that bash puts `B` inside `[a-z]` (C.UTF-8 does not
   collate), with `variant='B'`: it must be refused, with nothing written.
   Control C47 removes the block's `LC_ALL=C` line and must let `B` through
   under the same locale and shell. The statement check alone cannot tell the
   line's work from its absence, so the behavioural check is required: on a
   host with no such locale, or whose `locale -a` does not run, it cannot run,
   and a check that cannot run FAILS - one FAIL line naming the missing locale,
   why there is none, and LOCALE_FIX, the command that generates it; the run
   exits 1 and every other check still runs. CI's Linux image carries
   en_US.UTF-8 and a `locale` a job can run (the runner contract,
   CONTRIBUTING.md section 9). units-locale.test.py holds that branch: forced
   with a `locale` that lists no such locale and with one that exits 127.
K. The credential file of an opencode agent (`auth-file` with `auth=api-key
   keyvar=OPENAI_API_KEY`): sourcing it sets OPENAI_API_KEY to the handed-over
   value, and pool_pick.py --read-auth-file names "auth": "api-key".
P. The port (`opencode-port` block), against a fake `ss` and an agents user's
   unit directory: it prints the lowest port from 47800 to 47899 that no
   claude-agent-*.service names as FLEET_OPENCODE_PORT and nothing listens on.
   The expected port is computed from the same three sources the block reads,
   /etc/systemd/system's real files included, so the check holds on any host.
   An `ss` that fails makes it print NO PORT and exit 1, never a port read from
   half the sources. On a host with no opencode system unit that run cannot see
   the block stop reading /etc/systemd/system, and this test writes nothing
   there: so P checks the rule's statement (the block names
   /etc/systemd/system/claude-agent-*.service once), and runs the block once
   with that directory replaced by a temporary one whose unit names the port the
   first run picked, which must then be skipped.

THE CONTROLS, AND WHY A GREEN ONE IS NO VERDICT. Each control runs the same
block with ONE fault planted - in a copy of the fleet files, in the block's own
text, or in the agents root it is given - and the checks must name that fault.
A control that comes back with no finding means the check cannot see that
fault, so the run exits 3 (NO VERDICT) instead of reporting a pass it cannot
back:
  C1 a placeholder planted in the agent template       -> the block's grep prints it
  C2 one apostrophe in the boot message                 -> verify exits non-zero
  C3 two apostrophes in the boot message (verify-clean)  -> the message check
  C4 a literal TMUX_TMPDIR instead of %t                -> the %t check
  C5 the watchdog example's TMUX_TMPDIR a literal path  -> NOT RENDERED, no root command
     (the system form's own, which the user form must not take)
  C6 a placeholder planted in the watchdog example      -> NOT RENDERED, no root command
  C7 an agents root holding a space                     -> NOT RENDERED, no root command
  C8 the first run started without `env -i`             -> the command check
  C9 the credential file's account line misspelled      -> the header pool_pick.py reads
  C10 the status-line merge starting from an empty dict -> the kept-keys check
  C11 the system form's User= marker misspelled           -> NOT RENDERED, no root command
  C12 the user form's WantedBy= marker dropped            -> NOT RENDERED (two WantedBy=)
  C13 form= neither system nor user                        -> nothing rendered
  C14 the watchdog example's config variable renamed       -> NOT RENDERED, no root command
  C15 the system form's root command without the config    -> the root-command check
  C16 the take-lease block without its --share             -> the shared-lease check
  C17 the agent-unit block without its `case "$limits"` guard -> O's refusal check
      (the run then writes a unit, or its sed fails; either way no NOT RENDERED)
  C18 the opencode template without its FLEET_OPENCODE_SPEND_LIMITS line -> O
  C19 the agent-unit block picking the Claude template for any harness
      (its harness `case` replaced by the one `src=` line it had)  -> O's bogus check
  C20 the watchdog-unit block's deleting expression AFTER the substitution
      -> W: NOT RENDERED, no root command (the plan's ordering trap)
  C21 the opencode watchdog config keeping its tmux key     -> W's config check
  C22 the auth-file block ignoring keyvar                   -> K: OPENAI_API_KEY unset
  C23 the port block reading no listening port              -> P picks a port in use
  C24 the port block reading no unit file                   -> P picks a port a unit names
  C25 the port block without its `ss` failure guard          -> P picks a port blind
  C26 one --follow dropped from the opencode template        -> O's ExecStart check
  C27 a % specifier planted in the opencode ExecStart        -> O's % check (verify passes it)
  C28 the watchdog-unit block without its harness catch-all  -> the watchdog's bogus check
      (the `if` still refuses, but no longer names the harness)
  C29 the watchdog-unit block keeping the tmux lines for opencode, its count and
      its TMUX_TMPDIR refusal bent to accept them -> W's own tmux check, the one
      line of defence left when the block's guard is what changed
  C30 P's system-units run with the block reading no system unit -> P picks the
      port a system unit names (C24 drops both halves at once, so it cannot
      see the system half go alone)
  C31 the agent-unit block without its `case "$model"` guard, model holding a
      newline before ExecStartPre=+/usr/bin/id             -> O's refusal check
  C32 the same, model holding a trailing newline            -> O's refusal check
  C33 the same, model holding a backslash before `n`        -> O's refusal check
  C34 the same, model holding a backslash before `|`        -> O's refusal check
  C35 without its `case "$variant"` guard, variant='high x' -> O's refusal check
  C36 without its `case "$port"` guard, port='478a0'         -> O's refusal check
      (C31-C36: the run then writes a unit, or its sed fails; either way no
      NOT RENDERED line naming the value)
  C37 the first line writing variant=<variant> unquoted, the guard kept
      -> O's refusal check sees the word x run
  C38 the first line writing port=<port> unquoted            -> O's statement check
  C39 the model guard as a grep, which reads line by line, model holding a
      trailing newline -> O's refusal check (the grep passes each line alone)
  C40 the model guard without `.` in its set -> O's admitted-model run is refused
  C41 the agent-unit block without its `case "$n"` guard, the display name a
      backslash before `n` followed by ExecStartPre=+/usr/bin/id  -> A's refusal check
  C42 the same, the display name `Ada$HOME`                  -> A's refusal check
  C43 the same, the display name empty                       -> A's refusal check
  C44 the watchdog-unit block without its `case "$port"` guard, port='478a0'
      -> W's refusal check (the run writes the unit and the config)
  C45 the same, port='47800 x'                                -> W's refusal check
  C46 the watchdog-unit block's first line writing port=<port> unquoted, the
      guard kept, port='47800 x' -> W's refusal check sees the word x run
  C47 the agent-unit block without its `LC_ALL=C` line, variant='B' under L's
      locale and shell -> L's refusal check (B passes `[!a-z]`); planted only
      where L has its locale, since without one L itself fails
  C48 the watchdog-unit block's first line writing harness=<harness> unquoted
      -> W's statement check
  C49 the agent-plist block without its `LC_ALL=C` line      -> L's statement check
  C50 the agent-unit block's name guard without the space in its set
      -> A's admitted-name run is refused
  C51 the agent-unit block without its `LC_ALL=C` line       -> L's statement check
  C52 the watchdog-unit block without its `LC_ALL=C` line    -> L's statement check
  C53 the agent-unit block with `export LC_ALL=C` in the line's place
      -> L's statement check, its export finding
  C54 the same in the watchdog-unit block                    -> the export finding
  C55 the same in the agent-plist block                      -> the export finding
      (C49, C51-C55 run nothing and bind on every host)

`systemd-analyze verify` checks that every Exec command exists. A host without
/usr/bin/tmux cannot pass the real agent unit for that reason alone, so there
(and only there) the verify reads a copy whose tmux path names a stub, the
rendered unit itself is asserted to name /usr/bin/tmux, and the line printed
says which form was verified. Every other line verify reads is the rendered one.
The opencode unit's one Exec command is /usr/bin/python3, which check B's
watchdog unit already needs, so it is verified as rendered, with no stub.

Exit codes: 0 every check passed and every control went red; 1 a check failed;
3 NO VERDICT (a control stayed green, a block is missing or ambiguous, a first
line kept a placeholder, or systemd-analyze is not installed). A check that
cannot run is a FAIL line and exit 1, never a pass (L with no collating locale).
"""
import glob
import json
import os
import pwd
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
FLEET = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))

# The run imports and runs agent-health's modules from the checkout under test,
# an installed fleet's included, and must leave no __pycache__ in it. Three
# writers reach parse_usage, and each one alone re-creates
# agent-health/__pycache__/: lease_world's in-process import (this line),
# check E's pool_pick.py child (`-B`), and every block's python3, the
# take-lease block's pool_pick.py among them (PYTHONDONTWRITEBYTECODE in
# run_block's environment).
sys.dont_write_bytecode = True
SKILL = os.path.join(HERE, "SKILL.md")
AGENT_TEMPLATE = "templates/claude-agent.service.example"
OC_TEMPLATE = "templates/opencode-agent.service.example"
WD_DIR = ".claude/skills/stall-watchdog"
WD_EXAMPLE = WD_DIR + "/installation/agent-stall-watchdog.service.example"
WD_CONFIG = WD_DIR + "/config.example.json"
PLACEHOLDER = re.compile(r"<[A-Za-z][A-Za-z0-9 -]*>")
UID = os.getuid()
AGENT, DISPLAY, PROJECT = "ada", "Ada Lovelace", "project"
JOB, VAR = "slack-watch", "SLACK_WATCH_CONFIG"
FORBIDDEN = "'$%\\`"     # the boot-message characters the agent template forbids
# A tmux stand-in: one JSON line per call, the argv it was handed. A call without
# FAKE_TMUX_LOG is the stall watchdog's renderer proving `tmux -V` runs under an
# environment of ONLY the job's PATH (plists.test.py): it logs nowhere and exits 0.
ME = pwd.getpwuid(os.getuid()).pw_name
FAKE_TMUX = "#!/usr/bin/env python3\nimport json, os, sys\nwith open(os.environ.get('FAKE_TMUX_LOG', os.devnull), 'a') as f:\n    f.write(json.dumps(sys.argv[1:]) + '\\n')\n"

FAILS = []


class NoVerdict(Exception):
    pass


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILS.append(what)


def block(info):
    """The body of the one fenced block in SKILL.md whose info string is `bash <info>`."""
    text = open(SKILL, encoding="utf-8").read()
    found = re.findall(r"^( *)```bash " + re.escape(info) + r"\n(.*?)^\1```", text, re.M | re.S)
    if len(found) != 1:
        raise NoVerdict(f"SKILL.md has {len(found)} blocks fenced `bash {info}`; expected exactly one")
    indent, body = found[0]
    return "\n".join(line[len(indent):] for line in body.splitlines()) + "\n"


def fill(body, values):
    """Fill the first line only, as the skill says; the rest runs as written."""
    first, rest = body.split("\n", 1)
    for key, value in values.items():
        first = first.replace(f"<{key}>", value)
    if PLACEHOLDER.search(first):
        raise NoVerdict(f"the block's first line still holds {PLACEHOLDER.findall(first)} after the "
                        f"fill: the skill asks for a value this test does not know")
    return first + "\n" + rest


def fleet_copy(tmp, name, mutate=None):
    """A fleet tree holding the three files the blocks read, one of them mutated."""
    root = os.path.join(tmp, name)
    for rel in (AGENT_TEMPLATE, OC_TEMPLATE, WD_EXAMPLE, WD_CONFIG):
        os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
        shutil.copyfile(os.path.join(FLEET, rel), os.path.join(root, rel))
    if mutate:
        rel, old, new = mutate
        path = os.path.join(root, rel)
        text = open(path, encoding="utf-8").read()
        if old not in text:
            raise NoVerdict(f"control {name}: {old!r} is not in {rel}, so the fault cannot be planted")
        open(path, "w", encoding="utf-8").write(text.replace(old, new, 1))
    return root


def world(tmp, name, root_name="agents"):
    """A home, an agents root and a fake tmux of its own for one run."""
    base = os.path.join(tmp, "w-" + name)
    home, agents = os.path.join(base, "home"), os.path.join(base, root_name)
    for d in (home, os.path.join(agents, AGENT, "config"), os.path.join(agents, AGENT, PROJECT),
              os.path.join(agents, AGENT, ".claude"), os.path.join(agents, AGENT, "secrets", "personal"),
              os.path.join(base, "xdg"), os.path.join(base, "bin")):
        os.makedirs(d, exist_ok=True)
    os.chmod(os.path.join(base, "xdg"), 0o700)
    with open(os.path.join(base, "bin", "tmux"), "w") as f:
        f.write(FAKE_TMUX.replace("/usr/bin/env python3", sys.executable, 1))
    os.chmod(os.path.join(base, "bin", "tmux"), 0o755)
    return base, home, agents


def run_block(info, fleet, tmp, name, auth="token", root_name="agents", edit=None, seed=None,
              account="", files=None, form="user", env_extra=None, harness="claude-code", port="",
              model="", variant="", limits="", keyvar="", prepare=None, display=None, bash_opts=()):
    """Run one block as written, its first line filled. The harness values
    default to a Claude Code agent's (harness claude-code, the rest empty), so a
    caller that names none runs the block exactly as it ran before them.
    `prepare(base, home, agents)` adds to the world before the run. `display`
    is the display name the first line is filled with (DISPLAY when None), and
    `bash_opts` go to bash before `-c` (`+O globasciiranges`)."""
    base, home, agents = world(tmp, name, root_name)
    if prepare:
        prepare(base, home, agents)
    if seed is not None:
        with open(os.path.join(agents, AGENT, ".claude", ".claude.json"), "w") as f:
            f.write(seed)
    for rel, text in (files or {}).items():
        with open(os.path.join(agents, AGENT, rel), "w") as f:
            f.write(text)
    body = block(info)
    # `edit` is one (old, new) pair, or a list of them for a fault planted in two places.
    for old, new in ([edit] if isinstance(edit, tuple) else edit or []):
        if old not in body:
            raise NoVerdict(f"control {name}: {old!r} is not in the {info} block, so the fault cannot be planted")
        body = body.replace(old, new, 1)
    body = fill(body, {"agent-name": AGENT, "Agent-Name": DISPLAY if display is None else display, "agents-root": agents,
                       "fleet": fleet, "project-dir": PROJECT, "watch-job": JOB,
                       "watch-config-env": VAR, "auth-mode": auth, "account": account, "unit-form": form,
                       "home": os.path.join(agents, AGENT), "harness": harness, "port": port,
                       "model": model, "variant": variant, "spend-limits": limits,
                       "key-variable": keyvar})
    env = {"PATH": os.path.join(base, "bin") + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin"),
           "HOME": home, "LANG": "C.UTF-8", "FAKE_TMUX_LOG": os.path.join(base, "tmux.log"),
           "PYTHONDONTWRITEBYTECODE": "1"}
    env.update(env_extra or {})
    p = subprocess.run(["bash", *bash_opts, "-c", body], cwd=base, env=env, capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=120)
    return p, base, home, agents


def verify(path, base, user):
    argv = ["systemd-analyze"] + (["--user"] if user else []) + ["verify", path]
    env = dict(os.environ, XDG_RUNTIME_DIR=os.path.join(base, "xdg"))
    p = subprocess.run(argv, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                       timeout=120)
    # The host's own units can warn about themselves; keep the lines about ours.
    noise = [ln for ln in (p.stdout + p.stderr).splitlines() if os.path.basename(path) in ln]
    return p.returncode, noise


def boot_message(text):
    m = re.search(r'send-keys -t \$S "([^"]*)"', text)
    return m.group(1) if m else None


# ------------------------------------------------------------------ A. agent unit

def agent_unit_path(home, agents, form):
    """Where the agent-unit block writes the unit in `form`."""
    if form == "user":
        return os.path.join(home, ".config/systemd/user", f"claude-agent-{AGENT}.service")
    return os.path.join(agents, AGENT, "config", f"claude-agent-{AGENT}.service")


def agent_findings(p, base, home, agents, form="user", harness="claude-code", oc=None, display=None):
    """Every way the agent-unit block's result is wrong, as named strings. `oc`
    is the opencode run's filled values (port, model, variant, limits);
    `display` the display name the run filled (DISPLAY when None)."""
    display = DISPLAY if display is None else display
    out = []
    lines = p.stdout.splitlines()
    unit = agent_unit_path(home, agents, form)
    sudo = [ln for ln in lines if ln.startswith("sudo ")]
    want = [] if form == "user" else [
        f'sudo sh -c "install -m 644 {unit} /etc/systemd/system/claude-agent-{AGENT}.service && '
        f'systemctl daemon-reload && systemctl enable --now --no-block claude-agent-{AGENT}.service"']
    if sudo != want:
        out.append(f"the {form} form's root command is not ONE install + daemon-reload + enable --now "
                   f"--no-block of the rendered unit: {sudo or [ln for ln in lines if 'NOT RENDERED' in ln]}")
    if p.returncode != 0:
        out.append(f"the block exited {p.returncode}: {p.stderr.strip()[-300:]}")
    count = next((int(ln) for ln in lines if ln.strip().isdigit()), None)
    if not count:
        out.append(f"the block's control grep printed {count!r}, not a count above 0: the pattern is blind")
    left = [ln for ln in lines if re.match(r"\d+:", ln)]
    if left:
        out.append(f"placeholder left in the rendered unit: {left[:3]}")
    if f"rendered {unit}" not in lines:
        out.append(f"the block did not print 'rendered {unit}'")
    if not os.path.isfile(unit):
        return out + [f"no rendered unit at {unit}"]
    text = open(unit, encoding="utf-8").read()
    subject = unit
    claude = harness == "claude-code"
    if claude and ("ExecStart=/usr/bin/tmux " not in text or "ExecStop=/usr/bin/tmux " not in text):
        out.append("the rendered unit does not start and stop the session with /usr/bin/tmux")
    # UNITS_TEST_TMUX names the binary whose absence takes the stub path, so the
    # path a CI runner takes can be run on a host that has tmux. The opencode
    # unit's one Exec binary is /usr/bin/python3, which check B's watchdog unit
    # already needs with no stub, so it takes none either.
    if claude and not os.access(os.environ.get("UNITS_TEST_TMUX", "/usr/bin/tmux"), os.X_OK):
        stub = os.path.join(base, "stub-tmux")
        with open(stub, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(stub, 0o755)
        subject = os.path.join(base, f"claude-agent-{AGENT}.service")
        with open(subject, "w", encoding="utf-8") as f:
            f.write(text.replace("/usr/bin/tmux", stub))
        print(f"      (no /usr/bin/tmux on this host: verify reads a copy with {stub} in its place)")
    rc, noise = verify(subject, base, user=(form == "user"))
    if rc != 0:
        out.append(f"systemd-analyze verify exited {rc} ({form} scope): {noise[:4]}")
    want = f"%t/claude-tmux-{AGENT}"
    if claude and f"\nEnvironment=TMUX_TMPDIR={want}\n" not in text:
        out.append(f"TMUX_TMPDIR is not {want}")
    if claude and f"\nRuntimeDirectory=claude-tmux-{AGENT}\n" not in text:
        out.append(f"RuntimeDirectory is not claude-tmux-{AGENT}")
    if claude and f"bash -c 'T={want};" not in text:
        out.append(f"the boot handshake's T= is not {want}")
    wanted = re.findall(r"^WantedBy=(.*)$", text, re.M)
    users = re.findall(r"^User=(.*)$", text, re.M)
    if form == "user" and (wanted != ["default.target"] or users):
        out.append(f"WantedBy={wanted}, User={users}: not a user unit (default.target, no User=)")
    if form == "system" and (wanted != ["multi-user.target"] or users != [ME]):
        out.append(f"WantedBy={wanted}, User={users}: not the system form (multi-user.target, User={ME})")
    if re.search(r"^#(user|system): ", text, re.M):
        out.append("a #user: or #system: form marker is left in the rendered unit")
    if claude and not re.search(r"^Environment=FLEET_AGENT_AUTH=token$", text, re.M):
        out.append("no Environment=FLEET_AGENT_AUTH=token line: the sign-in mode is not recorded")
    if not re.search(r"^Environment=PYTHONDONTWRITEBYTECODE=1$", text, re.M):
        out.append("no Environment=PYTHONDONTWRITEBYTECODE=1 line: the session's Python may write "
                   "bytecode into the read-only fleet checkout")
    cred = os.path.join(agents, AGENT, "secrets", "personal", "claude-auth.env")
    if not re.search("^EnvironmentFile=" + re.escape(cred) + "$", text, re.M):
        out.append(f"no required EnvironmentFile={cred} line")
    if not claude:
        return out + opencode_findings(text, agents, form, oc, display)
    msg = boot_message(text)
    if msg is None:
        out.append("no boot message (send-keys -t $S \"...\") in ExecStartPost")
    else:
        if not msg.startswith(f"You are {display},") or not msg.endswith("your charter names."):
            out.append(f"the boot message is not whole: {msg[:40]!r} ... {msg[-30:]!r}")
        bad = sorted(set(c for c in msg if c in FORBIDDEN))
        if bad:
            out.append(f"the boot message holds forbidden character(s) {bad}")
    return out


# ------------------------------------------------------- O. the opencode agent unit

# The opencode unit's directives in design 3.6's order: a section header as
# itself, an Environment= line as `Environment=<NAME>`, any other line as its key.
# User= is the system form's only.
OC_ORDER = ["[Unit]", "Description", "After", "Wants",
            "[Service]", "Type", "User", "WorkingDirectory",
            "Environment=CLAUDE_CONFIG_DIR", "Environment=FLEET_AGENT_HARNESS", "Environment=FLEET_AGENT_AUTH",
            "Environment=FLEET_OPENCODE_PORT", "Environment=FLEET_OPENCODE_MODEL",
            "Environment=FLEET_OPENCODE_VARIANT", "Environment=FLEET_OPENCODE_SPEND_LIMITS", "EnvironmentFile",
            "Environment=SCHED_CONFIG", f"Environment={VAR}", "Environment=PYTHONDONTWRITEBYTECODE",
            "Environment=PYTHONUNBUFFERED",
            "ExecStart", "Restart", "RestartSec", "RestartPreventExitStatus", "TimeoutStopSec",
            "[Install]", "WantedBy"]
OC_PORT, OC_MODEL = "47800", "openai/example-model"


def opencode_findings(text, agents, form, oc, display=DISPLAY):
    """What an opencode unit must carry beyond what every agent unit carries.
    `oc` holds the values the run filled: fleet, port, model, variant, limits;
    `display` the display name it filled."""
    out = []
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
    keys = []
    for ln in lines:
        key, _, value = ln.partition("=")
        keys.append(ln if ln.startswith("[") else
                    "Environment=" + value.split("=", 1)[0] if key == "Environment" else key)
    order = [k for k in OC_ORDER if form == "system" or k != "User"]
    if keys != order:
        out.append(f"the directives are not design 3.6's, in its order: {keys} (want {order})")
    home = os.path.join(agents, AGENT)
    for name, value in (("FLEET_AGENT_HARNESS", "opencode"), ("FLEET_AGENT_AUTH", "api-key"),
                        ("FLEET_OPENCODE_PORT", oc["port"]), ("FLEET_OPENCODE_MODEL", oc["model"]),
                        ("FLEET_OPENCODE_VARIANT", oc["variant"]),
                        ("FLEET_OPENCODE_SPEND_LIMITS", oc["limits"]),
                        ("CLAUDE_CONFIG_DIR", f"{home}/.claude"),
                        ("SCHED_CONFIG", f"{home}/config/scheduler.json"),
                        (VAR, f"{home}/config/{JOB}.json"), ("PYTHONUNBUFFERED", "1")):
        n = len(re.findall("^" + re.escape(f"Environment={name}={value}") + "$", text, re.M))
        if n != 1:
            out.append(f"no single Environment={name}={value} line (found {n})")
    for line in (f"Description={display} - a long-running opencode agent (own home, own server)",
                 f"WorkingDirectory={home}/{PROJECT}", "Type=simple", "Restart=always", "RestartSec=5",
                 "RestartPreventExitStatus=2", "TimeoutStopSec=30"):
        if not re.search("^" + re.escape(line) + "$", text, re.M):
            out.append(f"no {line} line")
    execs = re.findall(r"^ExecStart=(.*)$", text, re.M)
    want = ["/usr/bin/python3", f"{oc['fleet']}/systemd/agent-daemons.py", "opencode", AGENT,
            "--name", display, "--follow", "sched", "--follow", JOB]
    try:
        argv = shlex.split(execs[0]) if len(execs) == 1 else None
    except ValueError:
        argv = None
    if argv != want:
        out.append(f"ExecStart is not agent-daemons.py opencode {AGENT} --name '{display}' --follow sched "
                   f"--follow {JOB}: {execs}")
    pct = [ln for ln in lines if "%" in ln]
    if pct:
        out.append(f"a directive line holds a percent sign, which systemd reads as a specifier: {pct[:2]}")
    for key in ("TMUX_TMPDIR", "RuntimeDirectory", "ExecStartPre", "ExecStartPost", "ExecStop"):
        if re.search(rf"^(Environment=)?{key}=", text, re.M):
            out.append(f"the opencode unit has a {key} line: it runs no tmux and no boot handshake")
    return out


def refusal_findings(p, needle, written):
    """A block run that must refuse: exit 1, a line starting `NOT RENDERED:
    <needle>`, no root command, and none of the paths `written` created. The
    needle may span lines: a refused value holding a newline is echoed across
    two, and the line must still name all of it."""
    out = []
    if p.returncode != 1:
        out.append(f"the block exited {p.returncode}, not 1")
    if "\nNOT RENDERED: " + needle not in "\n" + p.stdout:
        out.append(f"the block did not print NOT RENDERED: {needle!r} ...: "
                   f"{(p.stdout + p.stderr).strip()[-300:]!r}")
    if any(ln.startswith("sudo ") for ln in p.stdout.splitlines()):
        out.append("the block printed a root command")
    out += [f"a file was written at {path}" for path in written if os.path.exists(path)]
    return out


# The values path D adds besides `limits`, each refused by its own guard before
# the block's sed (design 3.10): the set each guard's refusal line names, and
# one run per value that reached the sed unguarded. A label, the field, the value.
# The first model value also holds `=` and `+`, which the set refuses on any
# line, so it is refused by a guard that reads line by line too; the trailing
# newline (a pasted answer) is the value whose ONE character outside the set is
# the newline, the only run that sees the guard turned into a `grep` (C39).
OC_SETS = {"port": "0-9", "model": "A-Z a-z 0-9 . _ : / -", "variant": "a-z"}
OC_REFUSALS = [
    ("model-newline", "model", "openai/gpt-6.3-astra\nExecStartPre=+/usr/bin/id"),
    ("model-trailing-newline", "model", "openai/gpt-6.3-astra\n"),
    ("model-backslash-n", "model", "openai/gpt-6.3-astra\\nExecStartPre=+/usr/bin/id"),
    ("model-backslash-pipe", "model", "openai/gpt\\|x"),
    ("variant-space", "variant", "high x"),
    ("port-letter", "port", "478a0"),
]
# A model holding every class the set admits, which must render: a guard
# narrower than its set refuses a real model id (`openai/gpt-6.3-astra` holds a
# `.`), and the O runs' OC_MODEL holds no `.`, `_`, `:` or capital.
OC_ADMITTED_MODEL = "OpenAI/gpt-6.3_astra:v2"
# The first line's values every system-form run here starts from; a run replaces one.
OC_SYSTEM_RUN = dict(auth="api-key", harness="opencode", form="system", port=OC_PORT,
                     model=OC_MODEL, variant="high", limits="total=2300")
# The model guard as a grep, which reads line by line (C39's fault).
OC_MODEL_GUARD = ('case "$model" in *[!A-Za-z0-9._:/-]*) echo "NOT RENDERED: model=$model holds a character '
                  'outside A-Z a-z 0-9 . _ : / -"; exit 1 ;; esac')
OC_MODEL_GREP = ("if printf '%s\\n' \"$model\" | grep -q '[^A-Za-z0-9._:/-]'; then echo \"NOT RENDERED: "
                 "model=$model holds a character outside A-Z a-z 0-9 . _ : / -\"; exit 1; fi")


def word_world(base, home, agents):
    """An `x` first on the block's PATH that leaves `x.ran` beside itself when it
    runs: `variant='high x'` names it, so a value that is not quoted on the first
    line is seen running its second word as a command."""
    with open(os.path.join(base, "bin", "x"), "w") as f:
        f.write('#!/bin/sh\n: > "$0.ran"\n')
    os.chmod(os.path.join(base, "bin", "x"), 0o755)


def oc_refusal_findings(p, base, home, agents, field, value):
    """The refusal of one OC_REFUSALS run: exit 1, the field's own guard line
    naming the whole value and its set, no root command, no unit in either
    form's place, and no word of the value run as a command."""
    needle = f"{field}={value} holds a character outside {OC_SETS[field]}"
    out = refusal_findings(p, needle, [agent_unit_path(home, agents, f) for f in ("system", "user")])
    if os.path.exists(os.path.join(base, "bin", "x.ran")):
        out.append("the word x of a value ran as a command in the operator's shell")
    return out


# The values each block's first line single-quotes: (variable, placeholder).
QUOTED = {"agent-unit": (("harness", "harness"), ("port", "port"), ("model", "model"), ("variant", "variant"),
                         ("limits", "spend-limits")),
          "watchdog-unit": (("harness", "harness"), ("port", "port"))}


def quoting_findings(body, info="agent-unit"):
    """The first line's statement that each value QUOTED names for `info` is
    single-quoted. Only `variant='high x'` and the watchdog's `port='47800 x'`
    hold a space, so no run sees `harness`, the agent unit's `port`, `model` or
    `limits` lose its quotes: the rule is read where it is written."""
    first = body.split("\n", 1)[0]
    out = []
    for name, ph in QUOTED[info]:
        n = len(re.findall(rf"(?<!\S){name}='<{ph}>'(?!\S)", first))
        if n != 1:
            out.append(f"the {info} block's first line does not write {name}='<{ph}>' once (found {n}): "
                       "a space in an unquoted value runs a word in the operator's shell")
    return out


# The blocks whose second line is `LC_ALL=C`, a plain assignment: it keeps every
# bracket range in their guards ASCII whatever the operator's locale (design
# 3.10). This statement check is the half of L that reads all three blocks; the
# agent-unit block's line is also run under a collating locale, which every
# host running this file must have (LOCALE_FIX generates one on Ubuntu, and
# CI's image carries it).
LC_ALL_BLOCKS = ("agent-unit", "watchdog-unit", "agent-plist")
LC_ALL_EXPORT = re.compile(r"(?:\bexport\b|\b(?:declare|typeset)\s+-[A-Za-z]*x)[^#]*\bLC_ALL\b")
LOCALE_FIX = ("sudo apt-get install -y locales && sudo localedef -i en_US -f UTF-8 en_US.UTF-8 "
              "(the runner contract, CONTRIBUTING.md section 9)")


def lc_all_findings(info, body):
    """The block's line after its first is exactly `LC_ALL=C`, and no line
    exports LC_ALL (`export`, `declare -x` or `typeset -x` naming it):
    exported, C would reach every command the block runs."""
    out = []
    lines = body.split("\n")
    if lines[1:2] != ["LC_ALL=C"]:
        out.append(f"the {info} block's second line is {lines[1:2]}, not exactly LC_ALL=C (a plain assignment, "
                   "not exported): its guards' ranges follow the operator's locale")
    exported = [ln for ln in lines if LC_ALL_EXPORT.search(ln)]
    if exported:
        out.append(f"the {info} block exports LC_ALL ({exported[0].strip()!r}): C reaches every command it runs")
    return out


# The display name's guard, as the agent-unit and agent-plist blocks carry it,
# and question 1's grammar it enforces. Refused: a backslash before n followed by
# a unit line (the sed writes the line of its own), a dollar sign (literal inside
# the first line's quotes, so the guard sees it), and the empty name.
NAME_GUARD = ('case "$n" in ""|*[!A-Za-z0-9\\ -]*) echo "NOT RENDERED: n=$n is empty or holds a character '
              "outside question 1's A-Z a-z 0-9 space -\"; exit 1 ;; esac")
NAME_REFUSALS = [("name-backslash-n", "Ada\\nExecStartPre=+/usr/bin/id"), ("name-dollar", "Ada$HOME"),
                 ("name-empty", "")]
NAME_ADMITTED = "Ada Lovelace-2"


def name_refusal_findings(p, value, written):
    """A run that must refuse display name `value`: exit 1, the guard's own line
    naming it, no root command, none of `written`."""
    return refusal_findings(p, f"n={value} is empty or holds a character outside question 1's "
                               "A-Z a-z 0-9 space -", written)


# The watchdog-unit block's port guard, the agent-unit block's word for word.
WD_PORT_REFUSALS = [("wd-port-letter", "478a0"), ("wd-port-space", "47800 x")]


def wd_port_findings(p, base, agents, value):
    """The watchdog-unit block's refusal of port `value`: exit 1, the port
    guard's line, no root command, no unit and no staged config, no word run."""
    cfgdir = os.path.join(agents, AGENT, "config")
    out = refusal_findings(p, f"port={value} holds a character outside 0-9",
                           [os.path.join(cfgdir, f"claude-agent-{AGENT}-stall-watchdog.service"),
                            os.path.join(cfgdir, "stall-watchdog.json")])
    if os.path.exists(os.path.join(base, "bin", "x.ran")):
        out.append("the word x of a value ran as a command in the operator's shell")
    return out


def collating_locale():
    """The first `en_*` UTF-8 locale `locale -a` lists under which bash with
    `globasciiranges` off puts `B` inside `[a-z]`, and why there is none."""
    try:
        p = subprocess.run(["locale", "-a"], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"locale -a did not run: {e}"
    if p.returncode:
        # Read as an empty list, a `locale` that cannot run (a job container's
        # AppArmor exit 127) would be reported as a host with no locale.
        tail = (p.stderr.strip().splitlines() or ["no message"])[-1]
        return None, f"locale -a exited {p.returncode}: {tail}"
    listed = p.stdout.split()
    for loc in (ln for ln in listed if re.fullmatch(r"en_\S*\.utf-?8", ln, re.I)):
        p = subprocess.run(["bash", "+O", "globasciiranges", "-c", 'case B in [a-z]) echo inside ;; esac'],
                           env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": loc},
                           capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        if p.stdout.strip() == "inside":
            return loc, ""
    return None, "locale -a lists no en_* UTF-8 locale whose ranges collate (C.UTF-8 does not)"


# ------------------------------------------------------------------- P. the port

# A stand-in for `ss -ltnH`: two listeners in the block's range, one on IPv6, as
# iproute2 prints them; with SS_FAIL set it fails the way a missing ss does.
FAKE_SS = ("#!/bin/sh\n[ -n \"$SS_FAIL\" ] && exit 1\n"
           "printf 'LISTEN 0 4096 127.0.0.1:47801 0.0.0.0:*\\n'\n"
           "printf 'LISTEN 0 4096 [::1]:47802 [::]:*\\n'\n")
SS_PORTS = {47801, 47802}
USER_UNIT_PORT = 47800


def port_world(base, home, agents):
    """The fake ss on the block's PATH, and a user unit of another agent's that
    names USER_UNIT_PORT."""
    with open(os.path.join(base, "bin", "ss"), "w") as f:
        f.write(FAKE_SS)
    os.chmod(os.path.join(base, "bin", "ss"), 0o755)
    d = os.path.join(home, ".config", "systemd", "user")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "claude-agent-grace.service"), "w") as f:
        f.write(f"[Service]\nEnvironment=FLEET_AGENT_HARNESS=opencode\n"
                f"Environment=FLEET_OPENCODE_PORT={USER_UNIT_PORT}\n")


SYSTEM_UNITS = "/etc/systemd/system/claude-agent-*.service"
SYSTEM_UNIT_PORT = 47803


def system_units_world(tmp):
    """A stand-in for /etc/systemd/system holding one opencode agent's unit that
    names SYSTEM_UNIT_PORT, the port the block picks when it reads no system unit
    (the user unit and the fake ss take 47800-47802)."""
    d = os.path.join(tmp, "port-system-units")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "claude-agent-hopper.service"), "w") as f:
        f.write(f"[Service]\nEnvironment=FLEET_AGENT_HARNESS=opencode\n"
                f"Environment=FLEET_OPENCODE_PORT={SYSTEM_UNIT_PORT}\n")
    return d


def expected_port():
    """The lowest port the block may print: none a unit names - the host's real
    system units included, read the way the block reads them - and none the fake
    ss shows."""
    taken = set(SS_PORTS) | {USER_UNIT_PORT}
    for path in glob.glob("/etc/systemd/system/claude-agent-*.service"):
        try:
            text = open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        taken |= {int(v) for v in re.findall(r"^Environment=FLEET_OPENCODE_PORT=([0-9]+)$", text, re.M)}
    return next((p for p in range(47800, 47900) if p not in taken), None)


def port_findings(p, want):
    out = []
    lines = [ln for ln in p.stdout.splitlines() if ln.strip()]
    if p.returncode != 0 or lines != [f"port {want}"]:
        out.append(f"the port block printed {lines} (exit {p.returncode}), not 'port {want}': "
                   f"{p.stderr.strip()[-200:]}")
    return out


def port_fail_findings(p):
    lines = [ln for ln in p.stdout.splitlines() if ln.strip()]
    if (p.returncode != 1 or not any(ln.startswith("NO PORT: ss -ltnH failed") for ln in lines)
            or any(ln.startswith("port ") for ln in lines)):
        return [f"with ss failing the port block printed {lines} (exit {p.returncode}), not NO PORT naming ss"]
    return []


OC_KEY = "sk-FAKE-openai-stand-in-not-a-key"


# --------------------------------------------------------------- B. watchdog unit

def watchdog_findings(p, base, agents, form="user", harness="claude-code", port=""):
    out = []
    claude = harness == "claude-code"
    name = f"claude-agent-{AGENT}-stall-watchdog.service"
    rendered = os.path.join(agents, AGENT, "config", name)
    cfg = os.path.join(agents, AGENT, "config", "stall-watchdog.json")
    state = os.path.join(agents, AGENT, "state", "stall-watchdog")
    if form == "user":
        tmux_dir, named, put = f"/run/user/{UID}/claude-tmux-{AGENT}", cfg, []
    else:
        named = f"/etc/agent-fleet/stall-watchdog/{AGENT}.json"
        tmux_dir, put = f"/run/claude-tmux-{AGENT}", [["install", "-D", "-m", "644", cfg, named]]
    if p.returncode != 0:
        out.append(f"the block exited {p.returncode}: {p.stderr.strip()[-300:]}")
    lines = [ln for ln in p.stdout.splitlines() if ln.strip()]
    sudo = [ln for ln in lines if ln.startswith("sudo ")]
    if lines != sudo or len(sudo) != 1:
        return out + [f"the block printed {len(lines)} line(s), {len(sudo)} of them root commands, not ONE "
                      f"sudo line: {lines[:3]}"]
    outer = shlex.split(sudo[0])
    if outer[:3] != ["sudo", "sh", "-c"] or len(outer) != 4:
        return out + [f"the root command is not ONE `sudo sh -c \"...\"`: {sudo[0]}"]
    parts = [shlex.split(part) for part in outer[3].split(" && ")]
    want = put + [["install", "-m", "644", rendered, f"/etc/systemd/system/{name}"],
                  ["systemctl", "daemon-reload"],
                  ["systemctl", "enable", "--now", name]]
    if parts != want:
        out.append(f"the root command is not {'the config install + ' if put else ''}install + daemon-reload + "
                   f"enable --now of the rendered file: {sudo[0]}")
    paths = [t for part in parts for t in part
             if t.startswith("/") and not t.startswith(("/etc/systemd/system/", "/etc/agent-fleet/"))]
    if paths != ([cfg] if put else []) + [rendered]:
        out.append(f"the root command names {paths}, not only the staged config and the rendered file")
    if not os.path.isfile(rendered):
        return out + [f"no rendered unit at {rendered}"]
    text = open(rendered, encoding="utf-8").read()
    left = PLACEHOLDER.findall(text)
    if left:
        out.append(f"placeholder left in the rendered watchdog unit: {left[:3]}")
    lines = ((f"Environment=TMUX_TMPDIR={tmux_dir}", f"ReadWritePaths={tmux_dir}") if claude else ()) + (
        f"ReadWritePaths={state}", f"Environment=STALL_WATCHDOG_CONFIG={named}")
    for line in lines:
        if not re.search("^" + re.escape(line) + "$", text, re.M):
            out.append(f"the rendered watchdog unit has no line {line}")
    if not claude:
        # An opencode agent has no tmux directory: no line may name one, and the
        # state directory is the one path the watchdog writes.
        tmux = re.findall(r"^Environment=TMUX_TMPDIR=.*$", text, re.M)
        others = [ln for ln in re.findall(r"^ReadWritePaths=.*$", text, re.M) if ln != f"ReadWritePaths={state}"]
        if tmux or others:
            out.append(f"the opencode watchdog unit still names a tmux directory: {tmux + others}")
    rc, noise = verify(rendered, base, user=False)
    if rc != 0:
        out.append(f"systemd-analyze verify exited {rc}: {noise[:4]}")
    try:
        c = json.load(open(cfg, encoding="utf-8"))
        if claude:
            got = (c["tmux"]["tmpdir"], c["tmux"]["target"], c["state"]["dir"])
            if got != (tmux_dir, f"claude-{AGENT}:0", state):
                out.append(f"the config names {got}, not {(tmux_dir, f'claude-{AGENT}:0', state)}")
        else:
            home = os.path.join(agents, AGENT)
            want = {"url": f"http://127.0.0.1:{port}",
                    "password_file": f"{home}/secrets/personal/opencode-password",
                    "session_file": f"{home}/state/opencode/session-id"}
            if c.get("capture") != {"kind": "opencode"}:
                out.append(f"the config's capture is {c.get('capture')}, not {{'kind': 'opencode'}}")
            if c.get("opencode") != want:
                out.append(f"the config's opencode object is {c.get('opencode')}, not {want}")
            if "tmux" in c:
                out.append("the opencode config keeps a tmux key")
            if c["state"]["dir"] != state:
                out.append(f"the config's state.dir is {c['state']['dir']}, not {state}")
        if stat.S_IMODE(os.stat(cfg).st_mode) != 0o600:
            out.append(f"the config is mode {oct(stat.S_IMODE(os.stat(cfg).st_mode))}, not 0o600")
    except (OSError, ValueError, KeyError) as e:
        out.append(f"the config is unreadable: {e}")
    if not os.path.isdir(state) or stat.S_IMODE(os.stat(state).st_mode) != 0o700:
        out.append(f"the state directory {state} is missing or not mode 700")
    return out


# ---------------------------------------------------------------- D. first run

def first_run_findings(p, base, home, agents, auth, seeded=None):
    out = []
    if p.returncode != 0:
        out.append(f"the block exited {p.returncode}: {p.stderr.strip()[-300:]}")
    adir = os.path.join(agents, AGENT)
    try:
        calls = [json.loads(ln) for ln in open(os.path.join(base, "tmux.log"))]
    except OSError:
        calls = []
    cmd = (f"env -i HOME={home} TERM=tmux-256color PATH=/usr/bin:/bin CLAUDE_CONFIG_DIR={adir}/.claude "
           f"/bin/bash -lc 'set -a; . {adir}/secrets/personal/claude-auth.env; set +a; "
           f"claude --dangerously-skip-permissions --name {AGENT} --agent {AGENT}'")
    want = [["-L", f"add-{AGENT}", "new-session", "-d", "-s", "signin", "-c", f"{adir}/{PROJECT}", cmd]]
    if calls != want:
        out.append(f"the first run started {calls}, not the unit's environment and flags: {want}")
    cj = os.path.join(adir, ".claude", ".claude.json")
    have = open(cj).read() if os.path.exists(cj) else None
    expect = seeded if seeded is not None else (
        '{"hasCompletedOnboarding": true}\n' if auth == "token" else None)
    if have != expect:
        out.append(f"{auth}: .claude.json is {have!r}, expected {expect!r}")
    return out


# ----------------------------------------------------------- E. the credential file

POOL_PICK = os.path.join(FLEET, ".claude", "skills", "agent-health", "pool_pick.py")
STATUSLINE = os.path.join(FLEET, ".claude", "skills", "agent-health", "usage_statusline.py")
VALUE = "sk-ant-oat01-stand-in-not-a-token"


def auth_file_findings(p, agents, auth, account, value, var=None):
    """The auth-file block's result, read the way /agent-health and /agent-revive
    read it: pool_pick.py --read-auth-file for the header, and the shell's own
    `set -a; .` (what the first run does) for the variable. `var` is the
    variable the key must be in, when it is not the auth mode's own."""
    out = []
    personal = os.path.join(agents, AGENT, "secrets", "personal")
    dst, src = os.path.join(personal, "claude-auth.env"), os.path.join(personal, "claude-credential")
    if p.returncode != 0:
        out.append(f"the block exited {p.returncode}: {p.stderr.strip()[-300:]}")
    if "NOT WRITTEN" in p.stdout:
        return out + [f"{auth}: the block refused: {p.stdout.strip()[:200]}"]
    if not os.path.isfile(dst):
        return out + [f"{auth}: no credential file at {dst}"]
    mode = stat.S_IMODE(os.stat(dst).st_mode)
    if mode != 0o600:
        out.append(f"{auth}: the credential file is mode {oct(mode)}, not 0o600")
    if auth == "login":
        if os.path.getsize(dst) != 0:
            out.append("login: the credential file is not empty")
        return out
    if os.path.exists(src):
        out.append(f"{auth}: the handed-over copy {src} was not removed")
    r = subprocess.run([sys.executable, "-B", POOL_PICK, "--read-auth-file", dst], capture_output=True,
                       text=True, stdin=subprocess.DEVNULL, timeout=60)
    try:
        head = json.loads(r.stdout)
    except ValueError:
        head = None
    want = {"file": dst, "auth": auth, "account": account or None}
    if r.returncode != 0 or head != want:
        out.append(f"{auth}: pool_pick.py --read-auth-file reads {head} (exit {r.returncode}), not {want}")
    var = var or ("CLAUDE_CODE_OAUTH_TOKEN" if auth == "token" else "ANTHROPIC_API_KEY")
    s = subprocess.run(["bash", "-c", f'set -a; . "$1"; set +a; printf %s "${{{var}}}"', "x", dst],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    if s.stdout != value:
        out.append(f"{auth}: sourcing the file does not set {var} to the handed-over value")
    return out


# ------------------------------------------------------------------ G. the lease

TOKEN = "sk-ant-oat01-stand-in-not-a-token"


def lease_world(tmp, name, accounts, leases):
    """A pool of `accounts` (each with a token file), its leases and an empty
    ledger, and the environment that points pool_pick.py at them."""
    sys.path.insert(0, os.path.dirname(POOL_PICK))
    import parse_usage  # noqa: E402 - agent-health's own ledger preamble
    d = os.path.join(tmp, "pool-" + name)
    os.makedirs(d)
    pool = []
    for a in accounts:
        tf = os.path.join(d, a + ".token")
        with open(tf, "w") as f:
            f.write(f"# fleet-auth: token\n# fleet-account: {a}\nCLAUDE_CODE_OAUTH_TOKEN={TOKEN}\n")
        os.chmod(tf, 0o600)
        pool.append({"username": a, "token_file": tf})
    for f, v in (("pool.json", pool), ("leases.json", leases)):
        with open(os.path.join(d, f), "w") as fh:
            json.dump(v, fh)
    with open(os.path.join(d, "agents.md"), "w") as fh:
        fh.write(parse_usage.LEDGER_PREAMBLE)
    cfg = os.path.join(d, "config.json")
    with open(cfg, "w") as fh:
        json.dump({"accounts": {"pool_file": "pool.json", "lease_file": "leases.json",
                                "ledger_file": "agents.md"}}, fh)
    return {"AGENT_REVIVE_CONFIG": cfg}, os.path.join(d, "leases.json")


def lease_findings(p, agents, lease_path, account, holders, shared):
    out = []
    try:
        lease = json.load(open(lease_path)).get(account) or {}
    except (OSError, ValueError) as e:
        return [f"the lease file is unreadable: {e}"]
    got = sorted(lease.get("agents") or ([lease["agent"]] if lease.get("agent") else []))
    if got != holders:
        out.append(f"the lease on {account} names {got}, not {holders} "
                   f"(exit {p.returncode}: {(p.stdout + p.stderr).strip()[-300:]})")
    dst = os.path.join(agents, AGENT, "secrets", "personal", "claude-auth.env")
    try:
        text = open(dst).read()
        if f"# fleet-account: {account}\n" not in text or stat.S_IMODE(os.stat(dst).st_mode) != 0o600:
            out.append(f"the credential file is not {account}'s token file at mode 600")
    except OSError:
        out.append(f"no credential file at {dst}")
    if p.returncode != 0:
        out.append(f"the block exited {p.returncode}")
    line = f"{len(holders)} agents share account {account}"
    if shared and line not in p.stdout:
        out.append(f"the block did not print '{line}': the share would be silent")
    if not shared and "agents share account" in p.stdout:
        out.append("the block printed a share for an account nobody shares")
    return out


# --------------------------------------------------------------- F. the status line

def status_line_findings(p, agents, before, fleet):
    out = []
    path = os.path.join(agents, AGENT, ".claude", "settings.json")
    want_cmd = os.path.join(fleet, ".claude", "skills", "agent-health", "usage_statusline.py")
    if p.returncode != 0 or "statusLine set" not in p.stdout:
        return out + [f"the block did not set the status line (exit {p.returncode}): {(p.stdout + p.stderr).strip()[-200:]}"]
    try:
        d = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError) as e:
        return out + [f"settings.json is unreadable after the merge: {e}"]
    if d.get("statusLine") != {"type": "command", "command": want_cmd}:
        out.append(f"statusLine is {d.get('statusLine')}, not the command {want_cmd}")
    kept = {k: v for k, v in (before or {}).items() if k != "statusLine"}
    lost = {k: v for k, v in kept.items() if d.get(k) != v}
    if lost:
        out.append(f"the merge lost other keys of settings.json: {sorted(lost)}")
    return out


# ------------------------------------------------------------------------- main

def main():
    if not shutil.which("systemd-analyze"):
        raise NoVerdict("systemd-analyze is not installed: no unit can be verified here")
    with tempfile.TemporaryDirectory(prefix="fleet-units-test-") as tmp:
        print("A. the agent unit, rendered by the skill's agent-unit block, in both forms")
        for form in ("system", "user"):
            p, base, home, agents = run_block("agent-unit", FLEET, tmp, "agent-" + form, form=form)
            found = agent_findings(p, base, home, agents, form)
            for f in found:
                check(False, f"A {form}: " + f)
            check(not found, f"A {form}: the agent unit renders, verifies as a {form} unit, keeps one tmux "
                             "directory through %t and reads its credential file")
        # The template's STATEMENT of the two lines /agent-revive and /agent-health
        # read (tmux_triage.sh's auth facts): the rendered checks above see their
        # values, this sees the lines themselves, one each.
        tmpl = open(os.path.join(FLEET, AGENT_TEMPLATE), encoding="utf-8").read()
        for line in ("Environment=FLEET_AGENT_AUTH=<auth-mode>",
                     "EnvironmentFile=<agents-root>/<agent-name>/secrets/personal/claude-auth.env"):
            n = len(re.findall("^" + re.escape(line) + "$", tmpl, re.M))
            check(n == 1, f"A the template carries `{line}` exactly once (found {n})")
        # The display name, which every path fills and the sed writes into the
        # unit: question 1's grammar, enforced by the block's own guard.
        for label, value in NAME_REFUSALS:
            p, base, home, agents = run_block("agent-unit", FLEET, tmp, "agent-" + label, form="system", display=value)
            found = name_refusal_findings(p, value, [agent_unit_path(home, agents, f) for f in ("system", "user")])
            for f in found:
                check(False, f"A n={value!r}: " + f)
            check(not found, f"A n={value!r} is refused before the sed, in the system form: NOT RENDERED naming it, "
                             "exit 1, no unit, no root command")
        p, base, home, agents = run_block("agent-unit", FLEET, tmp, "agent-name-ok", form="system", display=NAME_ADMITTED)
        found = agent_findings(p, base, home, agents, "system", display=NAME_ADMITTED)
        for f in found:
            check(False, f"A n={NAME_ADMITTED!r}: " + f)
        check(not found, f"A n={NAME_ADMITTED!r}, letters, a space, a hyphen and a digit, renders and verifies in the "
                         "system form with its root command")

        print("B. the watchdog unit and the one root command, from the watchdog-unit block, in both forms")
        for form in ("system", "user"):
            p, base, _, agents = run_block("watchdog-unit", FLEET, tmp, "watchdog-" + form, form=form)
            found = watchdog_findings(p, base, agents, form)
            for f in found:
                check(False, f"B {form}: " + f)
            check(not found, f"B {form}: one sudo line naming only the staged files, a unit that verifies "
                             f"and points at the {form} form's tmux directory and config")

        print("D. the first run, from the first-run block, against a fake tmux")
        for auth, seed, label in (("token", None, "token seeds onboarding"),
                                  ("login", None, "login seeds nothing"),
                                  ("api-key", None, "api-key seeds nothing"),
                                  ("token", '{"keep": 1}\n', "an existing .claude.json is kept")):
            p, base, home, agents = run_block("first-run", FLEET, tmp, f"first-{auth}-{seed is not None}",
                                              auth=auth, seed=seed)
            found = first_run_findings(p, base, home, agents, auth, seeded=seed)
            for f in found:
                check(False, "D " + f)
            check(not found, f"D {label}, and the session starts with the unit's environment and flags")

        print("E. the credential file, from the auth-file block, read by pool_pick.py --read-auth-file")
        for auth, account, value, label in (
                ("token", "ada-account", VALUE, "token, written as safe-box writes it (no newline)"),
                ("token", "ada-account", VALUE + "\n", "token, pasted with a trailing newline"),
                ("api-key", "", "sk-ant-api03-stand-in-not-a-key", "api-key, no account line"),
                ("login", "", None, "login, an empty file")):
            files = {} if value is None else {"secrets/personal/claude-credential": value}
            p, base, home, agents = run_block("auth-file", FLEET, tmp, f"auth-{label[:12]}-{len(value or '')}",
                                              auth=auth, account=account, files=files)
            found = auth_file_findings(p, agents, auth, account, (value or "").rstrip("\n"))
            for f in found:
                check(False, "E " + f)
            check(not found, f"E {label}: header, mode 600, the variable set, the bare copy removed")
        p, base, home, agents = run_block("auth-file", FLEET, tmp, "auth-noaccount", auth="token",
                                          files={"secrets/personal/claude-credential": VALUE})
        dst = os.path.join(agents, AGENT, "secrets", "personal", "claude-auth.env")
        check("NOT WRITTEN" in p.stdout and not os.path.exists(dst)
              and os.path.exists(os.path.join(agents, AGENT, "secrets", "personal", "claude-credential")),
              "E a token with no account is refused: no credential file, the handed-over copy kept")

        print("G. the lease, from the take-lease block, against a pool fixture")
        x, y = "x@example.com", "y@example.com"
        for name, accounts, holders, account, shared in (
                ("lease-share", [x], ["ada", "grace"], x, True),
                ("lease-free", [x, y], ["ada"], y, False)):
            env, lp = lease_world(tmp, name, accounts, {x: {"agent": "grace", "since": "2026-11-01T00:00Z"}})
            p, base, home, agents = run_block("take-lease", FLEET, tmp, name, env_extra=env)
            found = lease_findings(p, agents, lp, account, holders, shared)
            for f in found:
                check(False, "G " + f)
            check(not found, "G " + ("one account for two agents: taken as a SHARED lease naming both, "
                                     "the token installed, the share printed" if shared else
                                     "a free account: taken unshared, nothing printed about sharing"))

        print("F. the token agent's status line, from the status-line block")
        for before, label in (({"skipDangerousModePermissionPrompt": True}, "merged into the first run's settings"),
                              (None, "a settings file created"),
                              ({"statusLine": {"type": "command", "command": "/x"}, "a": 1},
                               "an older status line replaced, other keys kept")):
            files = {} if before is None else {".claude/settings.json": json.dumps(before)}
            p, base, home, agents = run_block("status-line", FLEET, tmp, f"sl-{len(json.dumps(before))}",
                                              files=files)
            found = status_line_findings(p, agents, before, FLEET)
            for f in found:
                check(False, "F " + f)
            check(not found, f"F {label}")
        p, base, home, agents = run_block("status-line", FLEET, tmp, "sl-broken",
                                          files={".claude/settings.json": "{not json"})
        left = open(os.path.join(agents, AGENT, ".claude", "settings.json")).read()
        check("statusLine set" not in p.stdout and left == "{not json",
              "F a settings file that is not valid JSON stops the block with nothing written")

        print("O. the opencode agent unit, from the same agent-unit block, in both forms")
        for form in ("system", "user"):
            for variant, limits in (("high", "total=2300"), ("", "")):
                oc = dict(fleet=FLEET, port=OC_PORT, model=OC_MODEL, variant=variant, limits=limits)
                p, base, home, agents = run_block("agent-unit", FLEET, tmp, f"oc-{form}-{variant or 'none'}",
                                                  form=form, auth="api-key", harness="opencode", port=OC_PORT,
                                                  model=OC_MODEL, variant=variant, limits=limits)
                found = agent_findings(p, base, home, agents, form, "opencode", oc)
                for f in found:
                    check(False, f"O {form} variant={variant!r} limits={limits!r}: " + f)
                check(not found, f"O {form} form, variant={variant!r} limits={limits!r}: the design's directives "
                                 "in its order, verified, the five values as filled, agent-daemons.py opencode with "
                                 "two --follow, no %, no tmux")
        p, base, home, agents = run_block("agent-unit", FLEET, tmp, "oc-limits-pipe", auth="api-key",
                                          harness="opencode", port=OC_PORT, model=OC_MODEL, limits="total=23|00")
        found = refusal_findings(p, "limits=total=23|00 ", [agent_unit_path(home, agents, "user")])
        for f in found:
            check(False, "O limits='total=23|00': " + f)
        check(not found, "O limits='total=23|00' is refused before the sed: NOT RENDERED, exit 1, no unit")
        oc = dict(OC_SYSTEM_RUN, model=OC_ADMITTED_MODEL)
        p, base, home, agents = run_block("agent-unit", FLEET, tmp, "oc-model-set", **oc)
        found = agent_findings(p, base, home, agents, "system", "opencode", dict(oc, fleet=FLEET))
        for f in found:
            check(False, f"O model={OC_ADMITTED_MODEL!r}: " + f)
        check(not found, f"O model={OC_ADMITTED_MODEL!r}, every class the model guard admits, renders and verifies "
                         "in the system form with its root command")
        for label, field, value in OC_REFUSALS:
            p, base, home, agents = run_block("agent-unit", FLEET, tmp, "oc-refuse-" + label, prepare=word_world,
                                              **dict(OC_SYSTEM_RUN, **{field: value}))
            found = oc_refusal_findings(p, base, home, agents, field, value)
            for f in found:
                check(False, f"O {field}={value!r}: " + f)
            check(not found, f"O {field}={value!r} is refused before the sed by its own guard, in the system form: "
                             "NOT RENDERED naming it, exit 1, no unit, no root command, no word run")
        found = quoting_findings(block("agent-unit"))
        for f in found:
            check(False, "O " + f)
        check(not found, "O the agent-unit block's first line single-quotes harness, port, model, variant and limits")
        for label, value in NAME_REFUSALS:
            p, base, home, agents = run_block("agent-unit", FLEET, tmp, "oc-" + label, display=value, **OC_SYSTEM_RUN)
            found = name_refusal_findings(p, value, [agent_unit_path(home, agents, f) for f in ("system", "user")])
            for f in found:
                check(False, f"O n={value!r}: " + f)
            check(not found, f"O n={value!r} is refused before the sed, in the system form: NOT RENDERED naming it, "
                             "exit 1, no unit, no root command")
        p, base, home, agents = run_block("agent-unit", FLEET, tmp, "oc-name-ok", display=NAME_ADMITTED, **OC_SYSTEM_RUN)
        found = agent_findings(p, base, home, agents, "system", "opencode", dict(OC_SYSTEM_RUN, fleet=FLEET),
                               display=NAME_ADMITTED)
        for f in found:
            check(False, f"O n={NAME_ADMITTED!r}: " + f)
        check(not found, f"O n={NAME_ADMITTED!r} renders and verifies in the system form, its ExecStart naming it")
        p, base, home, agents = run_block("agent-unit", FLEET, tmp, "bogus-unit", harness="bogus")
        found = refusal_findings(p, "harness=bogus ", [agent_unit_path(home, agents, "user")])
        for f in found:
            check(False, "O agent-unit harness=bogus: " + f)
        check(not found, "O agent-unit with harness=bogus: NOT RENDERED naming the harness, exit 1, no unit")
        p, base, home, agents = run_block("watchdog-unit", FLEET, tmp, "bogus-watchdog", harness="bogus")
        cfgdir = os.path.join(agents, AGENT, "config")
        found = refusal_findings(p, "harness=bogus ", [os.path.join(cfgdir, f"claude-agent-{AGENT}-stall-watchdog.service"),
                                                       os.path.join(cfgdir, "stall-watchdog.json")])
        for f in found:
            check(False, "O watchdog-unit harness=bogus: " + f)
        check(not found, "O watchdog-unit with harness=bogus: NOT RENDERED naming the harness, exit 1, "
                         "no unit and no config")

        print("W. the opencode watchdog, from the same watchdog-unit block, in both forms")
        for form in ("system", "user"):
            p, base, _, agents = run_block("watchdog-unit", FLEET, tmp, "oc-watchdog-" + form, form=form,
                                           harness="opencode", port=OC_PORT)
            found = watchdog_findings(p, base, agents, form, "opencode", OC_PORT)
            for f in found:
                check(False, f"W {form}: " + f)
            check(not found, f"W {form}: one sudo line, a unit with no tmux line that verifies, a config with "
                             "capture.kind opencode, the three opencode keys and no tmux key")
        for label, value in WD_PORT_REFUSALS:
            p, base, _, agents = run_block("watchdog-unit", FLEET, tmp, label, form="system", harness="opencode",
                                           port=value, prepare=word_world)
            found = wd_port_findings(p, base, agents, value)
            for f in found:
                check(False, f"W port={value!r}: " + f)
            check(not found, f"W port={value!r} is refused before anything is written: NOT RENDERED naming it, "
                             "exit 1, no unit, no staged config, no root command, no word run")
        found = quoting_findings(block("watchdog-unit"), "watchdog-unit")
        for f in found:
            check(False, "W " + f)
        check(not found, "W the watchdog-unit block's first line single-quotes harness and port")

        print("L. the guards' ranges, whatever the operator's locale")
        for info in LC_ALL_BLOCKS:
            found = lc_all_findings(info, block(info))
            for f in found:
                check(False, "L " + f)
            check(not found, f"L the {info} block's second line is LC_ALL=C and no line exports LC_ALL")
        loc, why = collating_locale()
        if loc is None:
            # Nothing here can tell the line's work from its absence, so neither
            # the check nor C47 can run: a FAIL, never a pass of either. Printing
            # a skip and exiting from the checks that ran would let this file pass
            # on every host without a collating locale (CI's image lacked one).
            check(False, f"L the behavioural check cannot run: no collating en_* UTF-8 locale ({why}), so "
                         f"nothing shows the LC_ALL=C line keeps variant='B' out; generate en_US.UTF-8: {LOCALE_FIX}")
        else:
            p, base, home, agents = run_block("agent-unit", FLEET, tmp, "oc-locale", bash_opts=("+O", "globasciiranges"),
                                              env_extra={"LC_ALL": loc}, **dict(OC_SYSTEM_RUN, variant="B"))
            found = oc_refusal_findings(p, base, home, agents, "variant", "B")
            for f in found:
                check(False, f"L variant='B' under {loc}: " + f)
            check(not found, f"L variant='B' is refused under bash +O globasciiranges and LC_ALL={loc}, where B "
                             "collates inside [a-z]: NOT RENDERED naming it, exit 1, no unit")

        print("K. an opencode agent's credential file, from the auth-file block")
        p, base, home, agents = run_block("auth-file", FLEET, tmp, "auth-openai", auth="api-key",
                                          keyvar="OPENAI_API_KEY",
                                          files={"secrets/personal/claude-credential": OC_KEY})
        found = auth_file_findings(p, agents, "api-key", "", OC_KEY, var="OPENAI_API_KEY")
        for f in found:
            check(False, "K " + f)
        check(not found, "K keyvar=OPENAI_API_KEY: the file sets OPENAI_API_KEY, pool_pick.py reads api-key")

        print("P. the opencode port, from the opencode-port block")
        want = expected_port()
        if want is None:
            raise NoVerdict("every port from 47800 to 47899 is named by a unit of this host or by the fake ss, "
                            "so no answer of the block could be told from a wrong one")
        p, base, home, agents = run_block("opencode-port", FLEET, tmp, "port", prepare=port_world)
        found = port_findings(p, want)
        for f in found:
            check(False, "P " + f)
        check(not found, f"P the lowest port no unit names and nothing listens on: {want}")
        p, base, home, agents = run_block("opencode-port", FLEET, tmp, "port-ss-fails", prepare=port_world,
                                          env_extra={"SS_FAIL": "1"})
        found = port_fail_findings(p)
        for f in found:
            check(False, "P " + f)
        check(not found, "P an ss that fails: NO PORT, exit 1, no port printed")
        # The system half. On a host with no opencode system unit the run above is
        # green whether or not the block reads /etc/systemd/system, and this test
        # writes nothing there. So the rule's statement is checked (the block names
        # that glob, once), and one run reads a temporary directory in its place,
        # holding a unit that names the port the run above picked.
        n = block("opencode-port").count(SYSTEM_UNITS)
        check(n == 1, f"P the port block names the system units as {SYSTEM_UNITS} once (found {n})")
        sysdir = system_units_world(tmp)
        p, base, home, agents = run_block("opencode-port", FLEET, tmp, "port-system", prepare=port_world,
                                          edit=("/etc/systemd/system/", sysdir + "/"))
        found = port_findings(p, SYSTEM_UNIT_PORT + 1)
        for f in found:
            check(False, "P system units: " + f)
        check(not found, f"P a port a system unit names is taken too: {SYSTEM_UNIT_PORT + 1}")

        print("C. controls - each must be seen red, or there is no verdict")
        boot = "You are <Agent-Name>, started by your service"
        # The opencode run the O controls repeat, and its judge, against the fleet
        # copy the fault is planted in.
        oc_run = dict(auth="api-key", harness="opencode", port=OC_PORT, model=OC_MODEL, variant="high",
                      limits="total=2300")

        def oc_judge(p, base, home, agents, fleet):
            return agent_findings(p, base, home, agents, "user", "opencode",
                                  dict(fleet=fleet, port=OC_PORT, model=OC_MODEL, variant="high", limits="total=2300"))
        port_want = want
        sys_units = system_units_world(tmp)
        controls = [
            ("C1", "agent-unit", dict(mutate=(AGENT_TEMPLATE, "[Install]", "# <zz-planted>\n[Install]")),
             "placeholder left"),
            ("C2", "agent-unit", dict(mutate=(AGENT_TEMPLATE, boot, "You are <Agent-Name>s' started by your service")),
             "verify exited"),
            ("C3", "agent-unit", dict(mutate=(AGENT_TEMPLATE, boot, "You are '<Agent-Name>', started by your service")),
             "forbidden character"),
            ("C4", "agent-unit", dict(mutate=(AGENT_TEMPLATE, "Environment=TMUX_TMPDIR=%t/",
                                              "Environment=TMUX_TMPDIR=/run/")), "TMUX_TMPDIR is not"),
            ("C5", "watchdog-unit", dict(mutate=(WD_EXAMPLE, "Environment=TMUX_TMPDIR=<tmux-dir>",
                                                 "Environment=TMUX_TMPDIR=/run/claude-tmux-<agent>")),
             "not ONE sudo line"),
            ("C6", "watchdog-unit", dict(mutate=(WD_EXAMPLE, "[Install]", "# <zz planted>\n[Install]")),
             "not ONE sudo line"),
            ("C7", "watchdog-unit", dict(root_name="agents dir"), "not ONE sudo line"),
            ("C8", "first-run", dict(edit=('"env -i HOME=', '"env HOME=')), "not the unit's environment"),
            ("C9", "auth-file", dict(edit=("'# fleet-account: %s\\n'", "'# fleet-acct: %s\\n'"),
                                     run=dict(auth="token", account="ada-account",
                                              files={"secrets/personal/claude-credential": VALUE})),
             # The reader ran (exit 0) and read the mode, and only the account is
             # missing: a reader that is absent or failing is exit 2, not this.
             "'auth': 'token', 'account': None} (exit 0)"),
            ("C10", "status-line", dict(edit=('d = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}',
                                              'd = {}'),
                                        run=dict(files={".claude/settings.json": '{"skipDangerousModePermissionPrompt": true}'})),
             "lost other keys"),
            ("C11", "agent-unit", dict(mutate=(AGENT_TEMPLATE, "#system: User=", "#sytem: User="),
                                       run=dict(form="system"), refuses="agent"), "root command is not ONE"),
            ("C12", "agent-unit", dict(mutate=(AGENT_TEMPLATE, "#user: WantedBy=default.target",
                                               "WantedBy=default.target"),
                                       run=dict(form="system"), refuses="agent"), "root command is not ONE"),
            ("C13", "agent-unit", dict(run=dict(form="sytem"), expect="system"), "no rendered unit"),
            ("C14", "watchdog-unit", dict(mutate=(WD_EXAMPLE, "Environment=STALL_WATCHDOG_CONFIG=",
                                                  "Environment=STALL_WATCHDOG_CFG="),
                                          run=dict(form="system"), refuses="watchdog"), "not ONE sudo line"),
            ("C15", "watchdog-unit", dict(edit=('put="install -D -m 644 $staged $cfg && "', 'put=""'),
                                          run=dict(form="system")), "root command is not the config install"),
            ("C16", "take-lease", dict(edit=(' ${2:+"$2"} ', ' ')), "names ['grace'], not ['ada', 'grace']"),
            # From here each control names its own judge: (p, base, home, agents, fleet) -> findings.
            ("C17", "agent-unit", dict(edit=('case "$limits" in', 'case "" in'), run=dict(oc_run, limits="total=23|00"),
                                       judge=lambda p, b, h, a, f: refusal_findings(p, "limits=", [agent_unit_path(h, a, "user")])),
             "did not print NOT RENDERED"),
            ("C18", "agent-unit", dict(mutate=(OC_TEMPLATE, "Environment=FLEET_OPENCODE_SPEND_LIMITS=<spend-limits>\n", ""),
                                       run=oc_run, judge=oc_judge),
             "no single Environment=FLEET_OPENCODE_SPEND_LIMITS="),
            ("C19", "agent-unit", dict(edit=('*) echo "NOT RENDERED: harness=$harness is neither claude-code nor opencode"; exit 1 ;;',
                                             '*) src="$fleet/templates/claude-agent.service.example" ;;'),
                                       run=dict(harness="bogus"),
                                       judge=lambda p, b, h, a, f: refusal_findings(p, "harness=bogus ", [agent_unit_path(h, a, "user")])),
             "did not print NOT RENDERED"),
            ("C20", "watchdog-unit", dict(edit=('sed ${cut:+-e "$cut"} -e "s|<tmux-dir>|$dir|g"',
                                                'sed -e "s|<tmux-dir>|$dir|g" ${cut:+-e "$cut"}'),
                                          run=dict(harness="opencode", port=OC_PORT, form="system"),
                                          judge=lambda p, b, h, a, f: watchdog_findings(p, b, a, "system", "opencode", OC_PORT)),
             "not ONE sudo line"),
            ("C21", "watchdog-unit", dict(edit=('(c.pop("tmux"), c.update(', '(c.update('),
                                          run=dict(harness="opencode", port=OC_PORT),
                                          judge=lambda p, b, h, a, f: watchdog_findings(p, b, a, "user", "opencode", OC_PORT)),
             "keeps a tmux key"),
            ("C22", "auth-file", dict(edit=("var=${keyvar:-ANTHROPIC_API_KEY}", "var=ANTHROPIC_API_KEY"),
                                      run=dict(auth="api-key", keyvar="OPENAI_API_KEY",
                                               files={"secrets/personal/claude-credential": OC_KEY}),
                                      judge=lambda p, b, h, a, f: auth_file_findings(p, a, "api-key", "", OC_KEY,
                                                                                     var="OPENAI_API_KEY")),
             "does not set OPENAI_API_KEY"),
            ("C23", "opencode-port", dict(edit=('"$listening" | awk', '"" | awk'), run=dict(prepare=port_world),
                                          judge=lambda p, b, h, a, f: port_findings(p, port_want)), "not 'port"),
            ("C24", "opencode-port", dict(edit=('"$units" | sed', '"" | sed'), run=dict(prepare=port_world),
                                          judge=lambda p, b, h, a, f: port_findings(p, port_want)), "not 'port"),
            ("C25", "opencode-port", dict(edit=("listening=$(ss -ltnH) ||", "listening=$(ss -ltnH); false &&"),
                                          run=dict(prepare=port_world, env_extra={"SS_FAIL": "1"}),
                                          judge=lambda p, b, h, a, f: port_fail_findings(p)), "not NO PORT"),
            ("C26", "agent-unit", dict(mutate=(OC_TEMPLATE, " --follow sched", ""), run=oc_run, judge=oc_judge),
             "ExecStart is not"),
            ("C27", "agent-unit", dict(mutate=(OC_TEMPLATE, "--follow sched", "--follow %n-sched"), run=oc_run,
                                       judge=oc_judge), "percent sign"),
            ("C28", "watchdog-unit", dict(edit=('*) echo "NOT RENDERED: harness=$harness is neither claude-code nor opencode; no root command"; exit 1 ;;',
                                                '*) ;;'),
                                          run=dict(harness="bogus"),
                                          judge=lambda p, b, h, a, f: refusal_findings(p, "harness=bogus ", [])),
             "did not print NOT RENDERED"),
            # C20 reds through the block's own count; this one bypasses that count
            # and the TMUX_TMPDIR refusal, so the block renders the tmux lines and
            # prints its root command, and only this test's own tmux check is left.
            ("C29", "watchdog-unit", dict(edit=[('opencode) cut="/<tmux-dir>/d" want=1', 'opencode) cut= want=3'),
                                                ("! command grep -q '^Environment=TMUX_TMPDIR=' \"$out\"", 'true')],
                                          run=dict(harness="opencode", port=OC_PORT),
                                          judge=lambda p, b, h, a, f: watchdog_findings(p, b, a, "user", "opencode", OC_PORT)),
             "still names a tmux directory"),
            # The system-units run of P, with the one difference that the block no
            # longer reads the directory standing in for /etc/systemd/system.
            ("C30", "opencode-port", dict(edit=[("/etc/systemd/system/", sys_units + "/"),
                                                (sys_units + "/claude-agent-*.service ", "")],
                                          run=dict(prepare=port_world),
                                          judge=lambda p, b, h, a, f: port_findings(p, SYSTEM_UNIT_PORT + 1)),
             "not 'port"),
            # C31-C36: each O refusal run with its own field's guard removed, as
            # C17 removes the one on limits.
            *[(f"C{31 + i}", "agent-unit", dict(edit=(f'case "${field}" in', 'case "" in'),
                                                run=dict(OC_SYSTEM_RUN, prepare=word_world, **{field: value}),
                                                judge=lambda p, b, h, a, f, field=field, value=value:
                                                oc_refusal_findings(p, b, h, a, field, value)),
               "did not print NOT RENDERED")
              for i, (_, field, value) in enumerate(OC_REFUSALS)],
            # The guard kept and the quotes taken off: the word runs before any guard.
            ("C37", "agent-unit", dict(edit=("variant='<variant>'", "variant=<variant>"),
                                       run=dict(OC_SYSTEM_RUN, prepare=word_world, variant="high x"),
                                       judge=lambda p, b, h, a, f: oc_refusal_findings(p, b, h, a, "variant", "high x")),
             "ran as a command"),
            # C38 runs nothing; it follows this list. C39: the model guard as a
            # grep, which passes each line of a value on its own, so the trailing
            # newline reaches the sed.
            ("C39", "agent-unit", dict(edit=(OC_MODEL_GUARD, OC_MODEL_GREP),
                                       run=dict(OC_SYSTEM_RUN, prepare=word_world, model="openai/gpt-6.3-astra\n"),
                                       judge=lambda p, b, h, a, f: oc_refusal_findings(p, b, h, a, "model",
                                                                                       "openai/gpt-6.3-astra\n")),
             "did not print NOT RENDERED"),
            # The model guard one class narrower than its set: a real model id refused.
            ("C40", "agent-unit", dict(edit=("*[!A-Za-z0-9._:/-]*", "*[!A-Za-z0-9_:/-]*"),
                                       run=dict(OC_SYSTEM_RUN, model=OC_ADMITTED_MODEL),
                                       judge=lambda p, b, h, a, f: agent_findings(
                                           p, b, h, a, "system", "opencode",
                                           dict(OC_SYSTEM_RUN, model=OC_ADMITTED_MODEL, fleet=f))),
             "root command is not ONE"),
            # C41-C43: A's display-name runs with the agent-unit block's name guard removed.
            *[(f"C{41 + i}", "agent-unit", dict(edit=(NAME_GUARD, ""), run=dict(form="system", display=value),
                                                judge=lambda p, b, h, a, f, value=value: name_refusal_findings(
                                                    p, value, [agent_unit_path(h, a, x) for x in ("system", "user")])),
               "did not print NOT RENDERED")
              for i, (_, value) in enumerate(NAME_REFUSALS)],
            # C44-C45: W's port runs with the watchdog-unit block's port guard removed.
            *[(f"C{44 + i}", "watchdog-unit", dict(edit=('case "$port" in', 'case "" in'),
                                                   run=dict(form="system", harness="opencode", port=value,
                                                            prepare=word_world),
                                                   judge=lambda p, b, h, a, f, value=value: wd_port_findings(
                                                       p, b, a, value)),
               "did not print NOT RENDERED")
              for i, (_, value) in enumerate(WD_PORT_REFUSALS)],
            # The guard kept and the watchdog's port unquoted: the word runs first.
            ("C46", "watchdog-unit", dict(edit=("port='<port>'", "port=<port>"),
                                          run=dict(form="system", harness="opencode", port="47800 x",
                                                   prepare=word_world),
                                          judge=lambda p, b, h, a, f: wd_port_findings(p, b, a, "47800 x")),
             "ran as a command"),
            # A's admitted name against a guard that lost its space: an over-tight
            # guard refuses a name question 1 allows, and only that run can see it.
            ("C50", "agent-unit", dict(edit=("[!A-Za-z0-9\\ -]", "[!A-Za-z0-9-]"),
                                       run=dict(form="system", display=NAME_ADMITTED),
                                       judge=lambda p, b, h, a, f: agent_findings(p, b, h, a, "system",
                                                                                  display=NAME_ADMITTED)),
             "root command is not ONE"),
            # L's run without the block's LC_ALL=C line: B collates inside [a-z].
            *([("C47", "agent-unit", dict(edit=("LC_ALL=C\n", ""),
                                          run=dict(OC_SYSTEM_RUN, variant="B", bash_opts=("+O", "globasciiranges"),
                                                   env_extra={"LC_ALL": loc}),
                                          judge=lambda p, b, h, a, f: oc_refusal_findings(p, b, h, a, "variant", "B")),
                "did not print NOT RENDERED")] if loc else []),
        ]
        for cid, info, how, needle in controls:
            if info == "watchdog-unit" and needle == "not ONE sudo line":
                how.setdefault("refuses", "watchdog")
        green = []
        for cid, info, how, needle in controls:
            # The credential and status-line blocks read the real tree's
            # agent-health scripts; the unit blocks read a copy a fault is planted in.
            fleet = (FLEET if info in ("auth-file", "status-line", "take-lease", "opencode-port")
                     else fleet_copy(tmp, "fleet-" + cid, how.get("mutate")))
            run = dict(how.get("run", {}))
            if info == "take-lease":
                run["env_extra"], lp = lease_world(tmp, cid, ["x@example.com"],
                                                   {"x@example.com": {"agent": "grace", "since": "2026-11-01T00:00Z"}})
            p, base, home, agents = run_block(info, fleet, tmp, cid, root_name=how.get("root_name", "agents"),
                                              edit=how.get("edit"), **run)
            form = how.get("expect", how.get("run", {}).get("form", "user"))
            judge = how.get("judge")
            found = (judge(p, base, home, agents, fleet) if judge
                     else agent_findings(p, base, home, agents, form) if info == "agent-unit"
                     else watchdog_findings(p, base, agents, form) if info == "watchdog-unit"
                     else auth_file_findings(p, agents, "token", "ada-account", VALUE) if info == "auth-file"
                     else status_line_findings(p, agents, {"skipDangerousModePermissionPrompt": True}, FLEET)
                     if info == "status-line"
                     else lease_findings(p, agents, lp, "x@example.com", ["ada", "grace"], True)
                     if info == "take-lease"
                     else first_run_findings(p, base, home, agents, "token"))
            hit = [f for f in found if needle in f]
            where = (how.get("mutate") or ("block text",))[0] if "root_name" not in how else "agents root"
            print(f"{'red   ' if hit else 'GREEN '}{cid} {where}: {hit[0] if hit else found or 'no finding'}")
            if not hit:
                green.append(cid)
            # A refusal counts only when it names the real rendered file: then the
            # block's variables were set and the refusal is its own checks', not a
            # first line that broke before them.
            unit = {"watchdog": f"claude-agent-{AGENT}-stall-watchdog.service",
                    "agent": f"claude-agent-{AGENT}.service"}.get(how.get("refuses"))
            refused = f"NOT RENDERED: {agents}/{AGENT}/config/{unit} "
            if unit and refused not in p.stdout:
                print(f"GREEN {cid}: no NOT RENDERED line naming {refused.split(': ', 1)[1].strip()}")
                green.append(cid)
        # C38 runs nothing: O's statement check, read on a first line whose `port`
        # is unquoted, which no run sees (no run's port holds a space).
        body, quoted = block("agent-unit"), "port='<port>'"
        if quoted not in body.split("\n", 1)[0]:
            raise NoVerdict(f"control C38: {quoted} is not on the agent-unit block's first line, so the fault "
                            "cannot be planted")
        found = quoting_findings(body.replace(quoted, "port=<port>", 1))
        hit = [f for f in found if quoted in f]
        print(f"{'red   ' if hit else 'GREEN '}C38 block text: {hit[0] if hit else found or 'no finding'}")
        if not hit:
            green.append("C38")
        # C48, C49 and C51-C55 run nothing either: W's statement check with
        # harness unquoted, and L's statement check with each block's LC_ALL=C
        # line removed (C51, C52, C49) and with `export LC_ALL=C` in its place
        # (C53-C55; the needle is the export finding, so each proves that
        # clause, not only the second-line one). These bind on every host, CI's
        # included, where C47 does not run.
        lc_controls = []
        for rm, ex, info in (("C51", "C53", "agent-unit"), ("C52", "C54", "watchdog-unit"),
                             ("C49", "C55", "agent-plist")):
            judge = lambda b, info=info: lc_all_findings(info, b)
            lc_controls += [(rm, info, "\nLC_ALL=C\n", "\n", judge, "not exactly LC_ALL=C"),
                            (ex, info, "\nLC_ALL=C\n", "\nexport LC_ALL=C\n", judge, "exports LC_ALL")]
        for cid, info, old, new, judge, needle in (
                ("C48", "watchdog-unit", "harness='<harness>'", "harness=<harness>",
                 lambda b: quoting_findings(b, "watchdog-unit"), "harness='<harness>'"),
                *lc_controls):
            body = block(info)
            if old not in body:
                raise NoVerdict(f"control {cid}: {old!r} is not in the {info} block, so the fault cannot be planted")
            found = judge(body.replace(old, new, 1))
            hit = [f for f in found if needle in f]
            print(f"{'red   ' if hit else 'GREEN '}{cid} block text: {hit[0] if hit else found or 'no finding'}")
            if not hit:
                green.append(cid)
        if green:
            raise NoVerdict(f"control(s) {', '.join(sorted(set(green)))} stayed green: the checks cannot "
                            f"see that fault, so their passes above mean nothing")
    print()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED")
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except NoVerdict as e:
        print(f"NO VERDICT: {e}")
        sys.exit(3)

# systemd/opencode/ - the opencode harness

An agent on the opencode harness runs opencode in place of Claude Code. Its
session unit runs the session supervisor, `agent-daemons.py opencode`, which
starts the agent's own opencode server on a loopback port, keeps one session in
it, posts every scheduler and chat-watcher line into that session, and keeps the
agent's spend ledger. The agent pays per token on its provider's API key: it has
no plan windows and no account pool, and it can have four spend limits (see
[Spend limits](#spend-limits)). The harness runs on Linux only, on x64 or arm64
with AVX2 and glibc.

| | |
|---|---|
| Supervisor | `python3 <fleet>/systemd/agent-daemons.py opencode <agent> --name '<Agent-Name>' --follow sched --follow <watch-job>`, the session unit's `ExecStart` |
| Facts | `python3 <fleet>/systemd/agent-daemons.py opencode-facts <agent>`: one JSON object; exit 0 when the server answers, 1 when it does not, 2 on a usage error or an agent that is not on opencode |
| Unit | `claude-agent-<agent>.service`, the name every agent's session unit has, from `templates/opencode-agent.service.example` |
| Pin | `package.json` and `package-lock.json` here; the binary is `node_modules/@opencode/cli-linux-<arch>/bin/opencode` in this directory, on no PATH |
| Declared models | `models.json`: each model the fleet runs, keyed `<provider>/<id>`, with opencode's catalog entry and its prices. opencode's own catalog is replaced by an empty one, so these are the only models an agent's server knows, its subagents included |
| Declared providers | `providers.json`: each provider of a declared model, keyed by provider id, with `env`, the variables its key is read from (`OPENAI_API_KEY` for `openai`) |
| Shell | `shell/bash`: the shell the model's commands run in |
| Tests | `python3 systemd/opencode/contract.test.py` (the pinned binary against `fakemodel.py`), `bash systemd/opencode/shell/bash.test.sh`; the unit is rendered by `.claude/skills/adding-an-agent/units.test.py` |
| Selected by | `FLEET_AGENT_HARNESS=opencode` in the session unit's `Environment=`; a unit without it is a Claude Code agent's |

In this file `<home>` is the agent home, `<agents-root>/<agent>`, and `<fleet>`
is the fleet checkout.

## Adding an opencode agent

`adding-an-agent` does it end to end: question 6, choice D. Its steps, in order:

1. **The host.** Linux, x64 or arm64, with AVX2 and glibc; hosts without AVX2
   and musl hosts are not supported. `fleet install` and `fleet upgrade` run
   `npm ci` here, which installs the one platform package that matches the host.
2. **The answers.** The provider; the variable its key goes in, the one
   `providers.json` names for it (for OpenAI, `OPENAI_API_KEY`), because the
   server reads the key from that variable only; the model, `<provider>/<id>`,
   one `models.json` declares;
   the variant, the reasoning level, one of that model's `variants` in
   `models.json`, or empty for none; and the spend limits, or none.
3. **The home, the charter and the daemons**, as for any agent. The charter is
   `<home>/<project-dir>/.claude/agents/<agent>.md`; the supervisor refuses to
   start without it.
4. **The credential file**, `<home>/secrets/personal/claude-auth.env`, mode 600:
   the header line `# fleet-auth: api-key`, then `<KEY VARIABLE>=<key>`. It keeps
   the name every agent's credential file has, because the revival facts read it
   by that name. The supervisor hands its variables to the server and keeps them
   out of the model's shell.
5. **A port**: the lowest from 47800 to 47899 that no `claude-agent-*.service`
   on the host names as `FLEET_OPENCODE_PORT` and that `ss -ltn` does not show.
6. **The session unit**, rendered from `templates/opencode-agent.service.example`
   with the port, the model, the variant and the spend limits. In the system
   form root owns it, so the agent cannot change its own limits.
7. **The stall watchdog**, its config with `capture.kind: opencode` and an
   `opencode` object: `url` `http://127.0.0.1:<port>`, `password_file`
   `<home>/secrets/personal/opencode-password`, `session_file`
   `<home>/state/opencode/session-id`, and no `tmux` key. Its unit has no tmux
   lines. It reads the agent's pending permission asks and forms from the server
   and rejects one nobody answers.
8. **The start and the read-back.** `opencode-facts` must print
   `"answers": true`, a `version` equal to `pinned`, `"problem": null`, and a
   `spend.limit_dollars` holding the limits that were set, within 90 s. A null
   `problem` also means every model reading matched the pin.
9. **The provider's own spend cap**, set in the provider's console, is a
   separate and harder stop than the layer's limits.

A start refused for a configuration fault exits 2 and stays stopped, with one
journal line naming the cause: `OPENCODE-CONFIG` (the unit's values, the
charter, the credential file, the spend limits, an unreadable `bridge.json`, a
`session-id` that names no session of this agent) or
`OPENCODE-MODEL refused` (the model did not resolve to the pin). A fault of the
host exits 3 with `OPENCODE-ENVIRONMENT` and the unit tries again every 5 s.

## Paths

Every path the harness uses is the one `lib/fleetlib/opencode.py` `paths()`
names; nothing builds an opencode path itself.

| field | path |
|---|---|
| `credential_file` | `<home>/secrets/personal/claude-auth.env` |
| `password_file` | `<home>/secrets/personal/opencode-password` (mode 600, made by the supervisor at any start that finds it absent). It is sent only to `127.0.0.1:<port>`, and only while every listener there is the caller's own uid: a port another user holds gets no request, and the watchdog's BLIND line and `opencode-facts`' `problem` name the port and both uids |
| `root` | `<home>/state/opencode` |
| `session_file` | `<root>/session-id` (one line: the session id) |
| `bridge_state` | `<root>/bridge.json` (the bridge's state and the spend ledger) |
| `supervisor_pid` | `<root>/supervisor.pid` |
| `lock` | `<root>/supervisor.lock` |
| `shell_env` | `<root>/shell.env` (the model shell's environment, mode 600, no secret in it) |
| `catalog_file` | `<root>/catalog.json` (`{}`: the model catalog the server reads in place of opencode's bundled one, through `OPENCODE_MODELS_PATH`) |
| `xdg_config`, `xdg_data`, `xdg_state`, `xdg_cache` | `<root>/xdg/config`, `<root>/xdg/data`, `<root>/xdg/state`, `<root>/xdg/cache` |
| `tmp`, `pty` | `<root>/tmp`, `<root>/pty` (mode 700) |
| `skills` | `<root>/skills` (the agent's skills, rendered for opencode) |
| `config_file` | `<xdg_config>/opencode/opencode.jsonc` (rendered by the supervisor) |
| `agents_dir` | `<xdg_config>/opencode/agents` (the install's charters, rendered: the agent's own as the primary agent, every other one as a subagent) |
| `database` | `<xdg_data>/opencode/opencode.db` (opencode's sessions and messages) |

The supervisor renders `catalog_file`, `config_file`, `agents_dir`, `skills` and
`shell_env` at every start, writing a file only when its content changed, and
renders `skills` again every 300 s. The rendered files are not edited by hand.

## What the bridge posts

The session id is `ses_fleet_<agent>_<stamp>`, `<stamp>` being the UTC time the
session was made, `%Y%m%dT%H%M%S`. Every message id below names the session it
belongs to by that stamp, and is built from state, never from the time of the
attempt, so a post that is repeated posts the same id.

| post | kind, description | id |
|---|---|---|
| BOOT, at every start: who the agent is, that its charter is its system prompt, that a cut tool call is to be run again | `prompt` | `msg_fleet_<stamp>_boot_<supervisor start, epoch seconds>` |
| a line of a `--follow` job's log | `synthetic`, `<job>` | `msg_fleet_<stamp>_<job>_<born>_<gen>_<offset>` |
| a line the follower makes itself (`DAEMON-BACKLOG`, `DAEMON-FOLLOW`, `DAEMON-ALERT`, `DAEMON-OK`) | `synthetic`, `<job>` | `msg_fleet_<stamp>_<job>_<born>_t<time in ns>` |
| `FLEET-COMPACTED` or `FLEET-COMPACTION-FAILED`, once per finished compaction | `synthetic`, `compaction` | `msg_fleet_<stamp>_compaction_<the compaction record's id without msg_>` |
| `FLEET-PROVIDER-RETRY`, every 15 min while the provider refuses | `synthetic`, `provider` | `msg_fleet_<stamp>_providerretry_<due, epoch seconds>` |
| `FLEET-SPEND-LIMIT`, once per spend hold | `synthetic`, `spend` | `msg_fleet_<stamp>_spendlimit_<the hold's since, epoch seconds>` |
| `FLEET-SPEND-RESUMED`, when a window's hold lifts | `synthetic`, `spend` | `msg_fleet_<stamp>_spendresume_<the hold's since, epoch seconds>` |

`<born>_<gen>_<offset>` comes from the follower's cursor (`<log>.cursor`): when
the cursor was made, how many times it started over on a file, and the byte
offset of the line. Each `--follow` job is delivered with the follower's own
filter and backlog cap, and the supervisor holds the job's `<log>.follow.lock`
for as long as it runs, so no second follower reads that log.

- Every post is a steer: a line that arrives during a turn joins that turn's
  next model step, and lines posted together to an idle session start one turn.
- BOOT goes first, and nothing else is posted until it is done.
- A post the server does not take (unreachable, or a 5xx) is posted again with
  the same id: BOOT and a follower's line after a backoff from 1 s doubling to
  30 s, and every other post at the next pass. The follower's cursor moves only
  once the line is taken. A post answered with a 4xx is logged as
  `OPENCODE-BRIDGE dropped <id>: <status> <body>` and counts as done, because a
  retry would not change the answer and would stop every later line of its job.
- A line posted again after a crash keeps its id: there is no duplicate, only
  one extra wake turn.
- **Holds.** While the provider refuses the key or its quota (the provider hold,
  journal `OPENCODE-HOLD <type>: <message>`) or a spend limit is reached (the
  spend hold), lines are posted to wait in the session's inbox and start no
  turn. The provider hold posts `FLEET-PROVIDER-RETRY` every 15 min, which
  delivers the waiting lines in one turn, and clears on the first turn that
  succeeds. The spend hold is [Spend limits](#spend-limits). Clearing one hold
  never clears the other.

## What opencode does

Measured on opencode 2.5.1 against `fakemodel.py`; `contract.test.py` checks
M1, M5, M6, M7, M9, M10 and M11 again on every pinned version.

- **M1.** The model's shell tool runs `<the configured shell> -c <command>`, with
  the server's whole environment, and shows the model the shell's file name.
  The configured shell is `shell/bash`, which runs the command under the
  agent's own environment instead of the server's.
- **M2.** A command run in the background uses the same shell; its completion
  arrives as a message of its own.
- **M3.** A subagent is a child session with its charter as the system prompt
  and the same shell; its result arrives in the parent as a message that starts
  a turn.
- **M4.** Lines steered in during a turn reach the next model step of that turn
  together; queued items get one model step each, after it.
- **M5.** Several steer lines posted at once to an idle session make one turn.
- **M6.** A pending permission ask blocks the turn with no timeout, and a line
  steered in meanwhile waits. A rejected ask reaches the model as the tool's
  error, carrying the reject message, and the command never runs.
- **M7.** A compaction leaves a message of type `compaction` whose `status` is
  `completed` or `failed`. A failed compaction leaves the session as it was,
  and the turn still ends `succeeded`.
- **M8.** An automatic compaction runs at the start of the turn after usage
  passed the trigger, and the line that started that turn ends up inside the
  summary as history. FLEET-COMPACTED tells the model to look there and handle
  the line.
- **M9.** After the server is stopped mid-turn and started again, the session is
  idle, posted lines wait in its inbox, and the next post that resumes it
  delivers them. The tool call that was cut reaches the model as an error
  saying it was cancelled or interrupted, and its processes end with the server.
- **M10.** With the project config switched off, the checkout's opencode config,
  its `.opencode/agents/` and its `CLAUDE.md` are not read; the rendered config's
  `instructions` and charters are.
- **M11.** A provider 401 ends the turn at once as `provider.auth`; a 429 whose
  body has `type: insufficient_quota` ends it at once as `provider.quota`. Each
  is one request. Any other 429 is retried as a rate limit, so a provider cap
  that answers that way enters no hold: the agent is busy while opencode
  retries, and once it gives up `opencode-facts` shows `problem`
  `the last turn failed: provider.rate-limit: <message>`, with every secret in
  the message written `<redacted>`, and with no message at all when the
  credential file cannot be read.
- **M12.** The `automations` setting makes no difference to the tools the model
  is offered.

## A fresh session

The agent keeps one session for as long as `session-id` names it. A session
whose compactions keep failing (`last_compaction` in `opencode-facts`), or one
grown large (`database_bytes`), is replaced this way, while the agent is idle
(`"busy": false`), because a stop cuts the turn in flight.

System form, the unit stopped and started by the administrator, the file
removed as the agents user:

```bash
sudo systemctl stop claude-agent-<agent>.service
rm <agents-root>/<agent>/state/opencode/session-id
sudo systemctl start claude-agent-<agent>.service
```

User form, as the agents user:

```bash
systemctl --user stop claude-agent-<agent>.service
rm <agents-root>/<agent>/state/opencode/session-id
systemctl --user start claude-agent-<agent>.service
```

The start makes a new session and posts BOOT into it. The old session stays in
opencode's database, and its spend stays counted. The stall watchdog reads
`session-id` at every poll, so it follows. Nothing else is deleted:
`bridge.json` least of all.

## Spend limits

The layer holds an agent whose spend reaches a limit. The figure is opencode's
own estimate, the `cost` of each session in US dollars, computed from the
declared model's prices in `models.json`. It counts every session of the agent,
subagent sessions and compactions included. It is not the provider's bill, and
the provider's own cap, set in its console, is a separate stop.

**The setting** is one line of the session unit:

```
Environment=FLEET_OPENCODE_SPEND_LIMITS=total=2300
```

- Empty, or the line absent: no limit.
- Otherwise a comma-separated list of `<window>=<dollars>`, the window one of
  `daily`, `weekly`, `monthly` and `total`, the amount in US dollars with up to
  seven digits and up to two decimals: `daily=50,total=2300`. No window is
  named twice, and no amount is 0. A window not named has no limit.
- Anything else stops the start with exit 2 and the journal line
  `OPENCODE-CONFIG FLEET_OPENCODE_SPEND_LIMITS: <reason>`, the reason
  `not <window>=<dollars>[,...]`, `<window> named twice` or `<window>=0 holds
  the agent for ever: leave the window out to switch it off`.

**The windows** are calendar windows in UTC: `daily` is the current UTC date;
`weekly` the current ISO week, Monday 00:00 UTC to the next Monday; `monthly`
the current calendar month; `total` everything since the ledger began.

**When it is checked.** Every 5 s, after each batch of lines, and once at every
start, whatever the session is doing. A window is reached when its spend is at
or above its limit.

**What a hold does.**

1. The turn in flight finishes; it is not interrupted.
2. The journal gets one line for each reached window, and the agent gets
   `FLEET-SPEND-LIMIT` once, naming each window, what it spent, its limit and
   when it lifts. That announcing turn runs, so the agent tells the person it
   answers to that it is paused and why.
3. From then on every line waits in the session's inbox and starts no turn,
   BOOT after a restart included, and no `FLEET-PROVIDER-RETRY` is posted.

So the spend past a limit is the rest of the turn in flight, the announcing
turn, and a turn begun between the crossing and the next check.

**How each limit lifts.**

- `daily`, `weekly` and `monthly` lift by themselves at the start of the next
  window. The agent gets `FLEET-SPEND-RESUMED`, which delivers the waiting lines
  in one turn.
- Any limit lifts at once when a person raises its amount, or removes its
  window, and restarts the unit. The restart cuts nothing, because a held agent
  is idle. At the start the ledger is checked against the new limits, and BOOT
  delivers the waiting lines.
- A reached `total` lifts only that way. No command resets a count.

System form. Edit the line in the rendered copy,
`<agents-root>/<agent>/config/claude-agent-<agent>.service`, then the
administrator installs it again with the root command adding-an-agent printed
for it, and restarts it:

```bash
sudo sh -c "install -m 644 <agents-root>/<agent>/config/claude-agent-<agent>.service /etc/systemd/system/claude-agent-<agent>.service && systemctl daemon-reload && systemctl enable --now --no-block claude-agent-<agent>.service"
sudo systemctl restart claude-agent-<agent>.service
```

User form. As the agents user, edit the line in
`~/.config/systemd/user/claude-agent-<agent>.service`, then:

```bash
systemctl --user daemon-reload
systemctl --user restart claude-agent-<agent>.service
```

In the user form the agents user owns the unit. The limits stop a runaway
agent, not one that edits its own files.

**The ledger is `<home>/state/opencode/bridge.json`.** No procedure deletes it.
The supervisor reads it at start and keeps it in memory, so a start that finds
it missing begins a new ledger, which counts every session opencode's database
still holds, in full, on that day: the day's figure, and every window holding
it, take the whole of it, and `total` starts again from what the database
holds. A `bridge.json` that
cannot be parsed stops the start with exit 2 and
`OPENCODE-CONFIG <path>: unreadable: <error>`, and is never replaced. A fresh
session, a compaction, a restart, a crash and a deleted database all keep the
counts.

**The journal** (`journalctl -u claude-agent-<agent>.service` in the system
form, `journalctl --user -u claude-agent-<agent>.service` in the user form):

| line | when |
|---|---|
| `OPENCODE-SPEND limits daily=off weekly=off monthly=off total=2300.00; counted $12.35 since 2026-12-16T09:30:00Z` | every start: each limit, or `off`, and everything counted since the ledger began |
| `OPENCODE-SPEND-HOLD <window>: $<spent> of $<limit> (<period>)` | a window reached, one line per window; the period is `2026-12-17`, `2026-W51`, `2026-12` or `since 2026-12-16T09:30:00Z` |
| `OPENCODE-SPEND-RESUMED: <windows> period ended` | a `daily`, `weekly` or `monthly` hold lifted at a window start: `daily, weekly period ended` |
| `OPENCODE-SPEND-RESUMED: no limit reached at start` | a hold lifted by a raised limit and a restart |
| `OPENCODE-CONFIG FLEET_OPENCODE_SPEND_LIMITS: <reason>` | a setting the start refused |

Dollar amounts have two decimals; times are UTC, to the second, with a `Z`;
windows are always listed in the order daily, weekly, monthly, total.

**`opencode-facts`** shows the ledger:

- `estimated_cost_dollars`: everything counted since the ledger began, the
  `total` window's figure;
- `spend.counting_since`: when the ledger began;
- `spend.daily_dollars`, `spend.weekly_dollars`, `spend.monthly_dollars`: the
  current windows' figures, computed when `opencode-facts` runs;
- `spend.limit_dollars`: the limits the running supervisor enforces, one per
  window, `null` for none;
- `spend.held`: `null`, or `{"limits": [<window>...], "since": "<time>"}`;
- `problem`: during a hold, `spend limit reached: <window> $<spent> of
  $<limit>` for each held window, joined by `; `.

Dollar figures are rounded to 4 decimals. Before the first start writes
`bridge.json`, `estimated_cost_dollars` and `spend` are `null`. `opencode-facts`
reads the ledger and never writes it.

## Upgrading opencode

An opencode upgrade is a fleet release: it changes every version in
`package.json` together and regenerates `package-lock.json`, and it lands only
when `contract.test.py` and the supervisor's end-to-end test pass on the new
binary. Adding a model is a release that adds one entry to `models.json`, and
its provider's entry to `providers.json` when the provider is new, which
`contract.test.py` proves resolves.

`fleet upgrade` installs the new binary (`npm ci` here). A running server keeps
the binary it started with, so each opencode agent runs the new version from its
next start: restart its unit while the agent is idle. Until then
`opencode-facts` shows `version`, the running one, differing from `pinned`, and
a start whose server reports a version other than the pin logs
`OPENCODE-VERSION running <version>, pinned <version>` and goes on.

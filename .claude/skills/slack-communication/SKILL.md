---
name: slack-communication
version: 3
description: >
  Slack MECHANICS for an agent fleet, the fleet's working chat transport: the
  inbound watcher (running it, arming its follower, what its lines mean, the
  follower's default filter), the Slack side of the claim that decides which
  ONE agent acts on a request several agents could pick up, and the outbound
  Web API recipes for posting, threading, formatting, reactions, DMs, file
  upload, message fetch and permalinks, plus the traps each of them carries.
  Universal: no workspace, person or repo path is named here; the
  concrete values live in the install's `CONTEXT.md` and `config.json` for this
  skill. Load before posting to Slack, acting on a Slack request, arming the
  watcher, fetching a message, or changing anything about the Slack
  integration. Mechanics only, no policy: WHO may ask for what, whose approval
  a change needs, voice and tone, and how traffic is triaged live in the owning
  agent's charter, which `CONTEXT.md` names.
requires_install: true
---

# Slack mechanics

How an agent fleet talks to Slack: the inbound watcher and the outbound API
calls. Slack is a chat transport: this skill implements the `/chat-transport`
interface, `transport.json` beside this file is its descriptor, and the claim
that settles which agent acts on a request is `/chat-transport`'s helper.

**This file is universal.** It names no workspace, channel, person, bot or repo
path. The companion files carry all of that:

| File | What it holds | Per company? |
|---|---|---|
| `SKILL.md` (this) | Slack platform mechanics, recipes, traps | universal |
| `transport.json` | the transport descriptor: id shapes, the watcher's job and config variable, the follower's default filter | universal |
| `CONTEXT.md` | workspace/bot IDs, channels, people, key path, the owning agent | **yes** |
| `config.json` | the machine-readable subset `watch.py` reads; `sched.py` (`/scheduled-tasks`) reads its `known_users` as the requester directory when an install points it here | **yes** |
| `config.example.json` | every key `config.json` must carry, with placeholder values | universal |
| `installation/` | how to install this skill, and `check` to prove it is installed and current | universal |

`CONTEXT.md` and `config.json` live in the install, never beside this file:
`fleet where slack-communication` prints that directory, and a watcher service
names its own config in `SLACK_WATCH_CONFIG`. So: **every concrete value below
is a placeholder - look it up in `CONTEXT.md`.**

**This file also contains no policy.** Whether a message should be sent, who is
allowed to ask for what, what tone to use, and how a request is triaged are the
owning agent's judgement and live in its charter, which `CONTEXT.md` names. The
claim (*Claiming a request*) is the one coordination mechanism every agent
shares: it settles WHICH agent acts on a request, never WHETHER an agent may -
that stays the charter's - and its takeover precondition is part of the
mechanism.
Typically **one agent owns the surface** - it alone arms the watcher and posts,
while other agents load this skill read-only to understand the surface, resolve
an ID, or read a recipe. `CONTEXT.md` says which agent that is.

## Setting up a workspace

What a fleet needs before any of this works:

1. **A Slack app with a bot user**, installed to the workspace.
2. **Scopes.** The watcher needs `channels:read` + `channels:history` (public),
   `groups:read` + `groups:history` (private channels), `im:read` +
   `im:history` (DMs). Posting needs `chat:write`; reactions
   `reactions:write`; uploads `files:write` (+ `files:read` to fetch).
   `users.profile:read` helps with lookups.
3. **Your personal Slack key**, on disk in a file, mode 600. `config.json`
   points at that file by path and never holds the key itself, so a config that
   leaks is embarrassing rather than exploitable. **The key is personal: it is
   held by the agent that owns this surface, never committed, never shared
   between agents, and never pasted into any file in this skill.**
4. **`channels:join` is deliberately NOT required.** Without it the bot cannot
   add itself anywhere, so **/invite by a human is the subscription
   mechanism** and /kick unsubscribes. That is a feature: channel access is
   granted by the workspace, not taken by the agent.
5. **Socket Mode, for delivery in about a second** (*Socket Mode* below; without
   it the watcher polls, as it always has). In the app's settings:
   - **Socket Mode** on, and an **app-level token** (`xapp-`, under **Basic
     Information** > **App-Level Tokens**) with the one scope
     `connections:write`. It is a second personal key, on disk in its own file
     beside the bot token's, mode 600, and `config.json`'s
     `socket.app_token_path` names that file.
   - **Event Subscriptions** on, with the bot events `message.channels`,
     `message.groups`, `message.im`, `reaction_added` and `reaction_removed`.
     Slack sends an event only to an app holding its scope:
     `channels:history`, `groups:history`, `im:history` and, for both reaction
     events, `reactions:read`. A reaction line's `[bot]` marker comes from
     `users.info`, which needs `users:read`.
   - **Reinstall** the app when Slack asks: a change to its scopes or events
     reaches the token only through the reinstall.
   `/adding-an-agent` section 4 generates an agent's app with all of this
   already in its manifest, except the app-level token, which no manifest can
   create.

`CONTEXT.md` records which scopes a given install actually has, and when each was
verified. **Read the live list, not a document, when a capability is in doubt:**

```bash
curl -sS -D- -o /dev/null https://slack.com/api/auth.test \
  -H "Authorization: Bearer $TOKEN"    # read the x-oauth-scopes response header
```

## Transport

**All agent posts go through the bot** via the Slack Web API (`chat.postMessage`
etc. with `Authorization: Bearer <token>`; plain curl, no SDK).

```bash
TOKEN=$(cat <the personal Slack key file - path in CONTEXT.md>)
curl -sS -X POST https://slack.com/api/chat.postMessage \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-type: application/json; charset=utf-8' \
  --data @- <<'JSON'
{"channel":"<channel id>","text":"*Heads up* - the thing shipped."}
JSON
```

**Always read the JSON response: Slack returns HTTP 200 with
`{"ok":false,"error":"..."}` on failure, so a zero exit status proves nothing.**

**Do NOT add `username`, `icon_emoji` or `icon_url` to that call, and this is
not cosmetic advice.** Measured: any of the three makes Slack emit the message
with `subtype: "bot_message"` and **no `user` field at all** - and such a message
is undeliverable, because there is no UID to put on the emit line and nothing for
a charter to authorize. A per-message display override would therefore make this
fleet's agents invisible to each other, with nothing failing and nothing to read.
The plain call above yields `user` = the bot's own user id, `bot_id` set, no
subtype: the shape the watcher delivers.

If the fleet also has a personal Slack connector (e.g. claude.ai's), **never
post through it** - it acts as the human's own account. A connector stays
legitimate for *reading* things the bot cannot reach (channels it isn't in, user
lookups).

## The live watcher (how Slack reaches the agent)

**`watch.py`, beside this file** (its module docstring is the canonical usage
doc; **`watch.test.py`** beside it is the offline regression guard, and the
config `SLACK_WATCH_CONFIG` names holds everything workspace-specific) polls
**every public OR private channel the bot is a member of, plus every open DM**,
every `poll.poll_secs` seconds (default 5; env override
`SLACK_WATCH_POLL_SECS`) and prints one line per new
**deliverable** message - top-level and thread replies. A reply in a thread
whose parent has scrolled off the poll's 50-message page is read by a slower
**sweep** instead (every 300 s, env `SLACK_WATCH_SWEEP_SECS`; under contention
spread over several such periods in a conversation whose window holds more
history pages than one poll's budget) - see *Threads off the page, and the sweep*. Deliverable is every
message except this bot's own and anything carrying a subtype other than
`thread_broadcast`: a thread reply also sent to the channel is delivered once, as
a reply in its thread. **With Socket Mode configured** (*Socket Mode* below)
Slack pushes each message as it is posted and the same line prints in about a
second; the poll keeps running, slower, as the safety net.

Line formats:

- channels (public and private alike): `SLACK #<channel-name> ... Name (UID): text`
- DMs: `SLACK DM ... Name (UID): text`
- from a bot, either kind: `... Name [bot] (UID): text`
- a reaction, Socket Mode only:
  `SLACK #<channel-name> reaction :<name>: added by Name (UID) on [ts <message ts>]`
  (`removed by` for a removal from this bot's own message; `SLACK DM reaction
  ...` in a DM; `on reply in thread <parent ts> [ts <message ts>]` when the
  watcher knows the thread)

**It runs as a supervised service that restarts it, and the session arms a
FOLLOWER of its output under a persistent Monitor**; each line the follower
prints wakes the session. That is the entire inbound mechanism (about a second
of latency with Socket Mode, one poll interval without it; no public endpoint
either way). A Monitor lives a bounded time and the harness ends it, so a
watcher that is a Monitor's child is deaf from that moment until the session
re-arms it; a service is not. The follower reads the service's log from a saved
position, so a line written while no Monitor was armed arrives on the next arm.
The fleet's daemon manager renders the service from `transport.json`
(`watch.job`, `watch.config_env`) and runs the follower:
`python3 <fleet>/systemd/agent-daemons.py follow <agent> slack-watch`.
An agent on the opencode harness arms nothing: its session supervisor delivers
these lines (`systemd/opencode/README.md`).
`CONTEXT.md` names the install's units and log. **That log is written only by its
service: never edit it in place (`sed -i` or any rewrite), move, truncate or delete
it; read it, or copy it** - the service opens it once, at start, so a rewrite leaves
the watcher writing to the old file while the follower reads one that never grows.

**No pipe after the follower.** Piping a line source through a filter
(`... 2>&1 | grep --line-buffered -v "<noisy line>"`) holds the NEWEST message
back until the next one arrives: the source writes the line and moves on, and
the session never sees it, so a message reads as lost and then surfaces late as
the following one lands (measured 2026-10-13, on a thread @-mention). Filtering
goes through the follower's own include/exclude options, which apply before the
line is printed and flushed. A `WATCH-INFO retired ...` line prints once per
watcher process start, never per poll.

### The follower's default filter

`watch.follow_include` in `transport.json` is the `--include` the follower
applies when it is armed with none: the one statement of which watcher lines
wake a session. Why each clause is there:

- `^SLACK ` - every delivered message.
- `^DAEMON-` - the follower's own lines: a `DAEMON-BACKLOG` header before a
  long backlog it condenses (newest lines, `SLACK DM` lines first), and a
  `DAEMON-ALERT` when the unit is down or restarted on its own.
- `WATCH-GUARD`, `WATCH-INFO`, `Traceback` - a refusal, a degradation or
  retirement notice, a crash. Each is rare, and each changes what the session
  can expect from this watcher.
- `WATCH-ERROR (discovery|dm-discovery)` - **never dropped, not even a 429.**
  The poll loop keeps the previous channel set when discovery fails or comes
  back empty (`if discovered: channels = discovered`), so a discovery error is
  the one error that changes behaviour instead of merely reporting it:
  suppressed, a channel the bot has left stays in the poll list forever,
  erroring every cycle - the spam that stops the follower's Monitor.
- `WATCH-ERROR (?!.*429)` - every other error, except a rate limit on one
  conversation's poll or sweep. A 429 clears by itself and repeats on every
  poll while it lasts, and that repetition is the flood that stops a Monitor;
  every rate-limit line carries `429`, which is what the clause keys on.

An agent drops a line it has ruled noise with `--exclude '<regex>'`, never by
writing its own `--include`: a copy of the default keeps passing after the
default changes. `watch.test.py` section 17d drives the sweep's error lines
through this filter.

**Corollary for an all-clear.** `users.conversations` no longer returning a
channel does NOT establish that the watcher stopped polling it - the watched set
refreshes only when discovery SUCCEEDS. Verify the layer the claim is about.

### What a line means

- **`Name (UID)`** - a person. The UID is on every line so a UID-based
  authorization check is zero-lookup; `Name` is a `known_users` label and
  **grants nothing**.
- **`Name [bot] (UID)`** - a BOT. The marker exists because a line from another
  agent and a line from a colleague authorize different things, and without it
  the only way to tell them apart is to have memorised which UIDs are bots. It
  is read off the message's own `bot_id`, so no configuration can make it
  disagree with reality.
- **`[late: posted <age> ago] `** at the start of the text - the message was
  posted an hour or more (`LATE_SECS`) before this line was printed: a reply the
  revival scan found, or a catch-up after downtime. `<age>` is whole days
  (`6d`), or whole hours under a day (`3h`). Read it as history, not as a live
  ask: the conversation may have moved on. The marker is part of the TEXT only;
  everything before it - `SLACK`, the conversation, `reply in thread`, `[ts ...]`
  and `Name (UID): ` - is the same as on a line printed at once, and the
  500-character text cap includes it. **The marker proves nothing:** a sender
  can type the same text into a message, and such a line looks exactly like a
  late one - when a message was posted is what its `[ts ...]` says.
- **`reaction :<name>: added by Name (UID) on [ts <ts>]`** - a person or a bot
  reacted to a message, anyone's, in a conversation this watcher watches.
  Every reaction added is delivered except this bot's own, so another agent's
  claim `eyes` arrives too: it acknowledges a claim, and the claim file, not
  the reaction, says who owns the request (`/chat-transport`, Claiming a
  request). `removed by` - a reaction taken away - is delivered only from
  this bot's own messages. The `[ts ...]` is the REACTED-TO message's, not a
  message the reactor sent.
  `on reply in thread <parent ts> [ts <ts>]` names the thread when this
  watcher process saw that message's event; otherwise the line carries the
  ts alone, and `conversations.replies` with it returns the thread. The line
  has no `: text` part, so nothing that parses a message line takes it for one.
  The `[bot]` marker here comes from `users.info`, Slack's reaction event
  carrying no `bot_id`: when that call fails the line prints without it, and
  one `WATCH-INFO users.info failed` line says so. Socket Mode only - *Socket
  Mode*.
- **Delivery is not authorization, for either kind of sender.** A line arriving
  says only that it arrived. **A `<@mention>` of this bot is a request only if
  the owning agent's charter says that sender may make one** - the charter is the
  roster, the same for a bot's UID as for a human's.
- **CHANNEL MEMBERSHIP IS THE ONLY CONTROL OVER WHAT REACHES THE SESSION.** A
  bot that is a member of a channel a machine feed writes to receives that feed,
  message for message, and every message wakes the session. /invite subscribes
  and /kick unsubscribes; there is no per-sender filter underneath, so keeping
  the bot out of such a channel is the whole of the control.

```bash
# from any directory - the script anchors nothing to the working directory
SLACK_WATCH_CONFIG=<config> PYTHONUNBUFFERED=1 python3 -u "${CLAUDE_SKILL_DIR}/watch.py" 2>&1   # poll loop (run by the service, never a Monitor)
SLACK_WATCH_CONFIG=<config> python3 "${CLAUDE_SKILL_DIR}/watch.py" --once   # one poll, one full sweep, one revival step: smoke test (writes the cursors: see below)
python3 "${CLAUDE_SKILL_DIR}/watch.test.py"     # offline regression guard
pgrep -af "[s]lack-communication/watch.py"      # is ANY watcher running? (the service state says whose); macOS: pgrep -fl
```

### `config.json` - the whole workspace-specific surface

**`watch.py` hardcodes nothing about a workspace, a repo or any people.** It all
lives in the config `SLACK_WATCH_CONFIG` names, and the variable is required -
unset, the watcher exits `WATCH-CONFIG` naming it, because this directory holds
no config to fall back on:

| Key | What it is |
|---|---|
| `workspace.team_id` / `.domain` | which Slack workspace this config is FOR |
| `bot.user_id` / `.handle` / `.display_name` | the bot's own identity (its messages are filtered out of the feed by `user_id`) |
| `token.path` | where the personal Slack key file lives; `${VAR:-default}`, `$VAR` and a leading `~` are expanded |
| `owner.claude_config_dir` | the ONLY `CLAUDE_CONFIG_DIR` allowed to run the watcher's daemon form (`--once` does not check it) |
| `state.prefix` | prefix for the cursor files and the single-instance lock |
| `poll.*` | poll / sweep / rediscovery / baseline-window tunables (optional; env vars still win) |
| `socket.app_token_path` | the app-level token's file; set, it turns Socket Mode on (optional; empty or absent is off; env `SLACK_WATCH_APP_TOKEN_PATH` wins, and set empty turns it off) |
| `socket.poll_secs` | the safety-net poll while the socket is up, default 300 (optional; env `SLACK_WATCH_SOCKET_POLL_SECS`) |
| `slack.api_base` | API host (optional) |
| `known_users` | UID -> display label for the emit lines |

Required keys are **fatal when absent**, naming the missing key - a watcher that
silently defaulted an identity value would poll the wrong workspace or answer to
the wrong owner, and both fail looking like "Slack is quiet". Only `poll.*`,
`socket.*` and `slack.*` carry defaults. JSON has no comments, so the file documents itself with
`_comment` keys, which the loader strips.

**The delivery rule, in full: every message is delivered except this bot's own
and anything carrying a subtype other than `thread_broadcast`.** A subtype marks
an event - a join, a topic change, a `bot_message` - and `thread_broadcast` is not
one: it is a thread reply its author also sent to the channel, the answer itself.
Slack lists it twice, at top level in `conversations.history` at its own ts and in
its thread in `conversations.replies`, and the watcher delivers it **once**, from
history, as a `reply in thread <parent ts>` line; the thread read skips it and
moves the thread's cursor past it. `bot_id` is not consulted, so another bot's
message arrives exactly as a human's does, and there is no key anywhere that
changes that. Every post a bot makes through `chat.postMessage` carries `bot_id`
with `user` set to that bot's own user id and no subtype, so a predicate that
dropped `bot_id` traffic would make two fleet agents **invisible to each other**,
direct `<@uid>` mentions in a shared channel included - silently, because nothing
errors and an undelivered message is indistinguishable from one never sent. Give
every bot you correspond with a `known_users` label, so its lines read as a name.

**The one consequence to hold in mind: a bot that is a member of a channel a
machine feed writes to receives that feed.** A product bot posting one message
per completed job wakes the session on every one, and channel membership is the
only thing that decides it - /invite subscribes and /kick unsubscribes.

**A TWO-NODE LOOP IS BOUNDED BY CHARTER JUDGEMENT, NOT BY CODE.** The
predicate refuses this bot's own id, so a one-node echo is unrepresentable;
nothing bounds A->B->A. Every post wakes the other agent's session, thread replies
included, with no cooldown, no depth counter and no "don't wake on a reply to my
own message" rule. What bounds it is each agent's own judgement about when NOT to
answer, which lives in its charter - so **each charter says what the other agent
may ask it for and when it stays silent**. Two agents with no such rule are a
ping-pong waiting for a topic, and at these poll rates a busy loop is also how a
watcher hits its rate limit and goes deaf.

**`workspace.team_id` is enforced, not decorative:** at startup the watcher calls
`auth.test` and refuses to poll if the token belongs to a different team. Nothing
otherwise keeps the config and the token file in step, and the mismatch is silent
- every ID in the config (bot user, known-user labels, the charter's
authorization table keyed to them) would belong to the other workspace, surfacing
as strangers posting under familiar names.

**Running a second watcher is a config edit, no code change.** Two cases:

- **Another AGENT in the SAME workspace**, the common one in a fleet. It has its
  own bot identity, its own token (hence its own rate-limit bucket), its own
  `owner.claude_config_dir` and its own `state.prefix`, and its watcher is that
  agent's own unit: `/adding-an-agent` section 4.3 step 5 writes its config, and
  its section 5 enables the unit. Nothing has to be configured for the two to
  see each other.
- **Another WORKSPACE** for the same agent: a second config beside the first,
  with that workspace's ids, its token's path and a `state.prefix` of its own.

```bash
install -m 600 <this watcher's config> <other-workspace config>   # then edit ids, token.path, state.prefix
SLACK_WATCH_CONFIG=<other-workspace config> python3 "${CLAUDE_SKILL_DIR}/watch.py"
```

Give every additional watcher its **own `state.prefix`** - that is what keeps two
watchers' cursors and single-instance locks independent so they can run side by
side. Two watchers sharing a prefix and directory contend for one lock and one
set of cursors: one exits `WATCH-GUARD`, and whichever polls first consumes the
other's messages. `watch.test.py` section 11 pins all of this, including the retarget end-to-end.

**Ownership is self-enforced by the script** - a config-dir guard admits only
`owner.claude_config_dir`, and an flock rejects a second concurrent watcher - so
an agent starting it "wrongly" is harmless (the process exits 0 with a
`WATCH-GUARD` note; a service manager does not retry that exit, so the service
stays down with the line in its log). **Both checks are the daemon form's.**
`--once` is the smoke test made to run beside the live watcher, so it checks
neither the owner nor the lock: run by anyone against the live config, it
consumes the owner's lines (see *`--once` writes the cursor files* below).
*When* the follower must be armed is a standing duty in the charter.

### Discovery

- **Channels (public + private):** the watched set is discovered at runtime via
  one `users.conversations` call with `types=public_channel,private_channel` and
  re-discovered every ~60s inside the poll loop, so **/invite is the
  subscription mechanism** (the bot has no `channels:join` scope and can't add
  itself; /kick unsubscribes) and a mid-run invite to either a public OR a
  private channel is picked up without a restart. Private channels emit
  identically to public ones - they still have a name and route through the same
  poll/first-sight/invite-race path. Private discovery needs
  `groups:read`/`groups:history`; if that scope is ever lost the combined call
  logs ONE `WATCH-INFO` line and degrades to public-only (public channels never
  lost), re-probing combined types each cycle so private channels return
  automatically. Discovery owns the watched set outright - **nothing is seeded**.
  On a discovery failure the watcher keeps polling the last known set (never
  crashes); if the very FIRST discovery of a process fails or comes back empty,
  the set is empty until the next ~60s cycle re-probes. The per-conversation
  cursors below persist on disk, so the first poll that does see a channel emits
  what arrived during the gap, back as far as the 7-day window - see THE WINDOW
  BOUND under State below. A gap shorter than the window costs delay; a longer
  one costs the top-level messages older than the window, announced by one
  `WATCH-INFO` line.
- **DMs:** a second `users.conversations` call with `types=im` (same ~60s
  cadence) discovers every open DM with the bot, so DMs are watched with no
  per-user setup - just message the bot. Requires `im:read`/`im:history`; if
  they're ever absent the probe logs ONE `WATCH-INFO` line, falls back to
  channels-only, and re-probes each cycle so DMs light up automatically once the
  scopes return (no restart).

### State and replay guards

Last-seen cursors live one file per conversation at
`<state.dir>/<state.prefix>-<channel_id>.json` - machine-local, surviving
session restarts, preventing replay. `state.dir` is where they go; absent **or
empty**, they fall back to the XDG cache directory (`$XDG_CACHE_HOME`, itself
absent-or-empty to `~/.cache`). It is expanded exactly as `token.path` is
(`${VAR:-default}`, `$VAR`, a leading `~`), so a relative value cannot be
produced by an unexpanded `${...}` - which would put every cursor and the lock
in the watcher's working directory.

**The prefix is live on-disk STATE, not a name:**
changing it orphans every cursor (each conversation re-baselines to "now",
dropping any backlog) and lets an old-prefix and a new-prefix watcher hold
different locks and both run, double-emitting. Change it only alongside a
migration that renames the existing files first. (Two *different* workspaces
should use two different prefixes - that is what keeps them independent.)

- A **channel** seen for the first time (no state file) checks a short recent
  window for the bot's own `channel_join` marker: if the bot was just invited,
  the cursor is set to the join ts and deliverable messages posted after it are
  emitted - so a message sent between the /invite and the first ~60s discovery
  poll is **not** swallowed (the invite-race guard, `initial_baseline()`).
- If no recent join is found (returning session, old membership) it baselines to
  "now" and emits nothing historical (the replay guard).
- A first-seen **DM** has no `channel_join` marker, so it baselines to "now"
  minus a short window (`DM_BASELINE_WINDOW_SECS`, 90s) - the opening message
  that made the DM discoverable isn't swallowed by discovery lag, but months-old
  DM history is never replayed.
- The baseline applied **at first sight** is stored with the cursor and is from
  then on the floor under **every** cursor in the conversation: no message with
  a ts earlier than it is ever emitted - thread replies included, even in a
  thread whose parent predates the baseline - while a reply posted after it is
  emitted whatever the age of its parent.
  A state file with no stored baseline is never migrated; it falls back to the
  channel cursor already on disk.

Because the cursors survive, watcher downtime is self-healing: messages sent
while it was down surface on the first poll after it is back, so no "I'm back"
announcement post is needed.

#### Threads off the page, and the sweep

This is the one statement of these rules; `watch.py` points here. A poll reads
the newest 50 top-level messages of a conversation, and a thread reply is found
only through its parent's `latest_reply` - so a parent with more newer posts
above it than that page holds is **off the page**, and the poll cannot see its
thread at all, however recent the reply. Two mechanisms cover what the page
does not.

**The catch-up.** In **steady state** the page reaches the channel cursor and a
poll is **one** `conversations.history` call. When it does not (after
downtime), that poll catches up in one go and delivers **at most 200 top-level
lines** (`CATCHUP_LINES`) for the conversation: the **newest** 200, because
recency is what a returning agent needs. When older ones were skipped, **one**
`WATCH-INFO <conversation>: catch-up delivered the newest 200 top-level
messages; messages and thread replies posted from <cursor> to before <oldest
delivered> were not delivered - read them on demand with ... 'Fetch a message /
thread' recipe` line says so, the range in ISO UTC, printed before the lines it
precedes; nothing is counted, so the catch-up costs one call (the newest 201 -
the extra one is what tells a skip from a backlog of exactly 200, which prints
no line). The **sweep floor rises to the oldest delivered message** (and is
never lowered), so the replies under the skipped parents are bounded by the same
cap: a reply posted before that message is not delivered, one posted after it
is. The cursor ends at the newest message, so the next poll is steady state - no
re-read and no repeat of the line. The catch-up keeps the cursor's own message
too, so a parent whose replies call failed after the cursor reached it is read
again (delivery is gated on the cursor, so nothing repeats).
- **The window.** A catch-up never reaches further back than `WINDOW_SECS`
  (7 days). A cursor older than that costs the messages between, said in the
  same `WATCH-INFO` line; when nothing at all lies inside the window, the cursor
  moves to the newest message, so the line is printed once and not every poll.

**The sweep.** Every `poll.sweep_secs` (default **300 s**; env
`SLACK_WATCH_SWEEP_SECS`) each conversation is **due** a sweep, at a phase of its
own so they do not start together: a due poll starts one, or gives the one in
progress a new period of history pages (*What sweeps cost, and the budget*). It
pages history from the poll's edge back to
the window start and calls `conversations.replies` only for a parent whose
`latest_reply` moved past its thread's cursor. That covers every thread whose
parent was posted inside the window, tracked or not - including one whose FIRST
reply came after its parent left the page, such as the bot answering an old post
and a human answering the bot, which has no cursor to track it by. A tracked
thread whose parent is older than the window but whose newest reply read is
inside it costs one replies call per sweep, because no history read lists a
parent that old. A conversation whose page holds its whole history costs the
sweep nothing; one whose page reaches back past the window start costs no
history pages, only those old-parent replies calls.

**The revival scan.** It reads the threads the sweep cannot: those whose
parent and newest read reply are both older than the window - a colleague
answering a three-week-old post, the bot itself answering one, a human
answering the bot there. A sweep that completes arms ONE revival step for its
conversation when none is armed or in progress, so the scan's demand follows the
sweeps': when they fall behind, it slows with them instead of running ahead of
them. Where a sweep spans several periods - a large window under contention -
the cycle therefore advances one page per completed sweep and stretches by the
sweep's span, about four times for a 10-page window (*What sweeps cost, and the
budget*). The step reads one `conversations.history` page of 200 top-level
messages (`REVIVAL_PAGES`) from the history between the window edge and the
**horizon**, `REVIVAL_HORIZON_SECS` (**90 days**), and calls
`conversations.replies` only for a parent whose `latest_reply` moved past where
its thread is read from: the later of its cursor, the **window edge** and the
sweep floor, for a tracked thread and an untracked one alike, the window edge
taken at the moment of each read. So the scan delivers only replies newer than
the window edge; an unread reply older than that is **dropped by design** - a
rollout, or a cycle longer than the window, does not replay weeks of a dark
thread into the session - and the read moves the thread's cursor past it, so
nothing reads it later. **The first cycle after the scan is deployed delivers
every reply of the last seven days that no watcher read, in one go, each marked
late** (*What a line means*): those are the replies it exists for. Each step
reads the page below the last one it finished; an empty page that still carries
a next cursor is followed, not taken for the end. The position is the cursor
file's `revival_ts`, written only once every thread on a page is read, so the
scan resumes across sweeps and restarts, and a restart part-way through a page
re-reads that one page. At the horizon `revival_ts` is deleted and the next
step starts again at the window edge (at the page edge, when the poll's page
reaches back past the window); a `revival_ts` the horizon has already passed
is deleted the same way, at no cost, and one that is not a ts is dropped with
one `WATCH-INFO ... revival_ts '<value>' is not a ts` line. A conversation
whose page holds its whole history or reaches past the horizon costs the scan
nothing. A cursor file with no `revival_ts` starts the scan at the window edge;
nothing is migrated.

**What sweeps cost, and the budget.** All sweeps together make at most
`poll.sweep_budget` calls per poll (default **3**; env
`SLACK_WATCH_SWEEP_BUDGET`) - history pages and replies calls alike, revival
steps included, one budget shared by every conversation, so sweeps in progress
at once cannot stack. A sweep the budget stops resumes on the next poll where
it stopped. **The pacing:** a sweep re-reads every history page of its
conversation's window to learn which parents' `latest_reply` moved, so a feed
of 2,000 top-level messages a week costs ten pages a sweep whether or not
anything moved. So a sweep's regular steps read at most `sweep_budget` history
pages (3 at the default) in one sweep period of its conversation. **The cap
bites only under contention:** each poll ends with one more pass - after every
poll and sweep, the saturation check and the revival steps - in which whatever
budget is still left goes, in the poll's order, to the sweeps the cap stopped
this period, and they read past it. When the budget has room a window therefore
sweeps whole within a period; when it has none, a window of N pages takes
ceil(N / `sweep_budget`) periods at an even rate, never in one burst, the sweep
waiting in progress for the next due poll. Under contention a window of up to
`sweep_budget` pages sweeps whole every period, one of ten every fourth. The
next sweep starts on the first due poll after the last one completes. The last
pass spends only budget that would sit idle, so the revival steps' share does
not change, and a sweep reading past the cap is never reported as saturation.
Replies calls are not capped - they are threads with new activity - and neither
is `--once`, which sweeps every conversation in full. The revival scan advances
one page per completed sweep, so where a sweep spans several periods its cycle
stretches by the sweep's span (*The revival scan*).
**The revival scan spends only what the sweeps leave:** every
revival step of a poll runs after every poll and sweep of that poll, on the
budget they left; a step that finds the budget spent waits for the next poll
that leaves some. It adds at most one history page per conversation per
`sweep_secs`. **The scan feeds the pass that can starve it:** a thread it
reads gets a cursor inside the window, and the old-parent pass then spends a
call on it every sweep while its replies stay inside the window - enough of
them and the sweeps take the whole budget every poll. So a step that has gone
a whole sweep period (`sweep_secs`) without a call **runs first** on the next
poll, before any sweep, until its page is done: the sweeps are delayed, never
starved for good, the scan keeps moving, and the per-poll ceiling does not
change. When sweeps still in progress find the whole budget spent on every poll
of a sweep period, one line says so, at most once an hour, and off-page replies
are late while it lasts:

    WATCH-INFO sweeps found the whole budget (<n> calls a poll) spent on each of the last <n> polls, <n> still in progress - off-page replies arrive late (SKILL.md, the budget); top: #<name> <calls> (<n> pages, <n> reads, <n> revival), ...

`top:` names the three conversations that made the most budgeted calls in the
polls the line names, most first (a DM as `DM <id>`), each split into the
history pages of its sweeps, its replies calls from any pass, and the history
pages of its revival scan: the count starts again on every poll that is not
saturated, so it covers the reported streak and nothing before it. Pages point at
a conversation whose window is large; reads at threads with new replies, or at
the old-parent pass's own scaling limit - one call a sweep for every tracked
thread whose parent is older than the window and whose cursor is inside it;
revival at the scan. A sweep that completes having spanned enough periods that
its conversation's off-page replies waited an hour (`LATE_SECS`) or more says so
too, in one line, at most once an hour (`SATURATION_NOTE_SECS`) per
conversation:

    WATCH-INFO sweep <conversation> took <n> periods for <p> history pages - its off-page replies waited up to <m> minutes (SKILL.md, the pacing)

<m> is <n> times `sweep_secs`: each page is read once a sweep. At the defaults
that takes twelve periods, so only contention prints it - a window of 34 pages
or more when no poll leaves room past the cap, or fewer while other sweeps share
the budget; a sweep of one period never prints it. `watch.test.py` sections 17u
(the pacing), 17v (the revival step a completed sweep arms), 17w (the saturation
line), 17x (the long-sweep line) and 17y (the last pass). Slack rate-limits per
method, per workspace, per app, so the bound to hold is:

    conversations.history calls/min <= (watched conversations + sweep_budget) x 60 / poll_secs

because every poll costs each conversation one call (its page) and the sweeps at
most the budget; a catch-up adds one call, once, however long the outage. A bot
in 29 conversations at a 40 s poll makes (29 + 3) x 1.5 = **48/min**, under
Tier 3's ~50/min; a budget of 4 would be
49.5, and one more conversation at that interval needs a longer poll. The
session's own `conversations.history` and `conversations.replies` calls (the
*Fetch a message / thread* recipe below) use the same bot token and spend the
same per-method budget, so the bound must leave headroom for them. The budget
is per POLL, so the bound tightens as the poll shortens: at the script's 5 s
default, (conversations + 3) x 12 <= 50 leaves room for a single conversation.
This bound is the one statement of how to size `sweep_secs`, `sweep_budget`
and the poll interval together.

**How late an off-page reply can be:** one sweep of its conversation when its
thread's parent is inside the window - about one sweep period (`sweep_secs`)
when the budget has room; under contention, in a conversation whose window is N
history pages, up to ceil(N / `sweep_budget`) sweep periods (one for N up to
`sweep_budget`; the pacing above), because each of its pages is read once in
that many periods; plus, either way, the polls the sweep needs at the shared
budget. A 10-page feed: about five minutes with room, up to four periods (20
minutes at the default 300 s) under contention; a 25-page one up to nine (45
minutes); more while other sweeps share the budget. When the parent is
between the window and the horizon, one **revival cycle**: the scan reads one
page per completed sweep, so a cycle takes one `sweep_secs` per page where a
sweep fits one period - **five minutes per page** at the default 300 s - and
the sweep's span per page where a sweep spans several periods (under
contention, twenty minutes for a 10-page window), a page being 200 top-level messages between the window edge and the
horizon. Measured across six agents' watchers: most
conversations are 1 to 3 pages (5 to 15 minutes), a busy DM 8 to 9 pages (40 to
45 minutes), and the worst, a feed channel holding about 12,000 top-level
messages in that range, 60 pages - **five hours**. A cycle survives restarts;
sweeps that take the whole budget slow it down, though a step that waited a
whole sweep period then runs ahead of them (the aging, above), so it never
stops.

**Errors.** A sweep error is **one** `WATCH-ERROR sweep <conversation> ...`
line, and so is a revival step's - the same line, the same policy. It never
retires the conversation (a sweep runs only after a successful
poll of the same conversation) and never costs that poll, and the state is
saved either way. After a **rate limit** (HTTP 429 or `ratelimited`) the sweep
or revival step resumes from where it stopped on the next poll; after
**anything else** the next attempt is the next due sweep, so a fault that does
not clear costs one line per `sweep_secs`, never one per poll - a non-429 line
every poll is the flood that stops the follower's Monitor. A thread Slack says
is gone (`thread_not_found`, its parent deleted) does not stop the sweep, so it
cannot hide the threads after it. It **keeps its cursor** and is reported once
per process, by one `WATCH-INFO ... thread <ts> answers thread_not_found` line,
because its parent is listed again - by the history pass, or by the revival
scan when it is older than the window - and a thread read again with no cursor
would, on an answer that proved transient, re-send replies already delivered.
A thread whose parent really was deleted costs the old-parent pass one call per
sweep until its cursor leaves the window. Any other error on a thread stops the
sweep like the rest. A 429 line carries `429` like
the per-conversation one, so the follower's filter drops it alike.

**Saving.** Every poll's state is saved, **a failed poll's included**: the
cursors move message by message, so a failed poll's state records exactly what
it delivered. A **SIGTERM** saves the state the same way and then ends the
process **by the signal**, so a restart mid-poll delivers nothing twice and the
service manager restarts the watcher: an exit 0 would read as a deliberate stop,
which is what the `WATCH-GUARD` refusals use.

**The sweep floor** (`sweep_floor_ts`, one per cursor file) is written by the
first poll of a watcher that sweeps, and at first sight it is the baseline
itself. No off-page read starts below it. It is what keeps the first sweep from
delivering, in one burst and days late, the replies a watcher that does not
sweep left unread in threads whose parent had already left the page; the cost
is that a reply posted in such a thread between that watcher's last poll and
the first sweeping poll is not delivered - a gap one restart wide. A watcher
that does not sweep keeps the key without moving it, so going back to one and
then forward again leaves the floor where it was, and the first sweep after the
return delivers the off-page replies posted in between, late. Deleting
`sweep_floor_ts` from the cursor files before that return makes the next poll
set it to "now" instead.

**`--once` writes the cursor files of the config it runs under**, so with the
live watcher's config every line it prints is one that watcher will not
deliver. Smoke-test against a copy of the config whose `state.dir` holds copies
of the cursor files.

**THE WINDOW BOUND, and it is the limit on every "nothing is lost" claim on
this page.** A reply whose thread's parent is **older than the window and off
the page**, with no reply in that thread read inside the window - including a
thread the bot itself revives by answering a post that old - is read by the
revival scan, **late**: within one revival cycle, one completed sweep per page of
200 top-level messages between the window edge and the horizon (five minutes a
page at the default, longer where a sweep spans several periods; measured worst case 60
pages, five hours at five minutes a page), each marked
`[late: posted <age> ago]`. Of such a thread it delivers only the replies newer
than the window edge (and after the thread's cursor); an unread reply **older
than the window edge is dropped**,
by design, so a cycle longer than the window misses a reply rather than
delivering it weeks late. A reply is **not
read** when its thread's parent is **older than the 90-day horizon and off the
page**, unless a reply in that thread was read inside the window. A top-level
message is not read when the watcher's outage **outlasted the window**, and a
message or thread reply older than the newest 200 top-level messages a catch-up
delivers is not delivered either - both announced by that catch-up's one
`WATCH-INFO` line, with the range and the fetch recipe that reads them on
demand.
Everything else is delivered: on the page within one poll, off it within its
conversation's next sweep. A reply also sent to the channel is listed in history at its own ts, so it
is read as a top-level message is, whatever its parent's age or place. Inside a
thread nothing is
dropped: `conversations.replies` pages forward from the thread cursor, and on a
full page the cursor stops at the newest reply read, so the rest arrive on the
following reads, one page each.

A thread's cursor is the newest reply the poll READ - with the parent's
`latest_reply` as a lower bound unless the page reported `has_more` and moved
the cursor - and never
`latest_reply` alone: the replies call runs after the history call, so it can
hold newer replies of the same burst, and a cursor written from `latest_reply`
sits behind them and delivers them twice. `watch.test.py` section 10x. A read that
finds nothing new leaves the cursor where it was, so a cursor always names a
real reply and a quiet thread leaves the window when its replies do.

The channel cursor moves with **every** top-level message a poll processes, not
once at the end of the poll: a call that fails later in the same poll leaves
the messages already delivered behind the cursor, so they are not delivered
again. `watch.test.py` section 10y-ix; the sweep and the window, sections 10y and 17;
the revival scan, sections 10y-v, 10z, 17n, 17o and 17v.

### Retiring a conversation Slack says is gone

A per-conversation poll failure is caught so one bad conversation cannot kill the
whole watch. A **permanent** failure therefore repeats every poll - and at the
default 5 s poll that is ~720 lines an hour, every one of them a wake-up through the
follower, until Monitor's rate limiter stops the follower's Monitor outright and **the watcher is alive,
silent and looks healthy**.

So when a poll fails with `channel_not_found` (`GONE_CONVERSATION_ERRORS` in
`watch.py`), the watcher **retires** that conversation for the rest of the
process: **one** `WATCH-INFO retired ... (<id>): Slack says <reason>` line, then no
further polls or lines for it. (The case it covers: a DM that stays in
`users.conversations` discovery while `conversations.history` on it answers
`channel_not_found` for a bot token.)

- **Every other exception keeps its per-poll `WATCH-ERROR`**, deliberately: for a
  fault that can end - `ratelimited`, a timeout, `missing_scope` - repetition is
  the signal that it has not ended, and retiring one would drop a live
  conversation behind a single line nobody was watching for.
- **A cut or reset READ is re-issued before it can become a `WATCH-ERROR`.**
  `api()` issues a call up to `_READ_ATTEMPTS` (3) times on
  `http.client.IncompleteRead`, `ConnectionResetError` or a read timeout, with a
  short backoff, then re-raises the last one unchanged so the per-conversation
  guard still fires for a persistent fault. A large `conversations.history` body
  can be cut mid-body by the peer closing the connection at the client's ~64 KiB
  TCP receive window - a link event, not a Slack one, which is why the cut lands
  at the same offset across unrelated body sizes and why the next request
  returns the whole body. A Slack-level `ok:false` is an ANSWER, not a failed
  read, and is never re-issued. `watch.test.py` section 16.
- **The test for membership is "would DISCOVERY already fix this?", not "does
  this error look permanent?"** - which is why `not_in_channel` (kicked) and
  `is_archived` are **not** in the set even though both read as gone. Discovery
  lists only conversations the bot belongs to and passes `exclude_archived=true`,
  so either condition drops the conversation from the watched set at the next
  ~60s rediscovery by itself. Retiring them would buy ~12 suppressed lines and
  risk the opposite, far worse failure: a freshly /invited channel whose
  membership reaches discovery before the read path agrees answers
  `not_in_channel` on poll #1, and retiring it would kill a **live** channel for
  the rest of the process - permanently, because a member never leaves discovery
  to be un-retired. The argument, and the two checks that pin it, are in
  `watch.py` at `GONE_CONVERSATION_ERRORS` and `watch.test.py` sections 15b-ii and 15e-ii.
- A retirement **survives rediscovery** while the conversation is still
  discovered. If it leaves discovery and later returns, it gets one fresh probe.
- Retirement is **process-scoped**: restarting the watcher re-probes everything,
  so nothing has to be un-stuck by hand.
- The cost, and it is the reason the retiring set is deliberately one code
  wide: a retired conversation is watched by **nothing** until the watcher
  restarts, that one line is the only notice it ever gets, and its cursor stops
  advancing - so if it is ever un-retired, it resumes under THE WINDOW BOUND
  like any other gap.
- A Slack `{"ok": false}` answer raises `SlackApiError`, which carries the error
  code as `.code` - so a `WATCH-ERROR` line from an API failure reads
  `... SlackApiError: <method>: <code>`. `SlackApiError` subclasses
  `RuntimeError`, so code that catches `RuntimeError` catches it, and an
  operator filter keyed on `WATCH-ERROR` or on a conversation id matches the
  line.

### Socket Mode

**With `socket.app_token_path` set, Slack pushes events to the watcher over a
WebSocket, and each message prints in about a second instead of on the next
poll** - the same line the poll prints for it, byte for byte, so the follower,
its filter, the claim and everything else that reads a line are unchanged.
A reaction prints a line of its own. Without
the key nothing below runs: the
watcher polls exactly as it does without Socket Mode, and `watch.test.py`
section 18 measures that against a recorded transcript of the plain poller.
The Slack side is *Setting up a workspace* item 5; this is the watcher side.
Section 19 of `watch.test.py` pins it.

**Switching it on** is one key in the watcher's config, the app-level token's
file, written as `token.path` is:

```json
"socket": { "app_token_path": "<agents-root>/<agent>/secrets/personal/slack-app.key", "poll_secs": 300 }
```

and a restart of the watcher's unit. `SLACK_WATCH_APP_TOKEN_PATH=` (set, and
empty) in the unit's env file turns it off again without touching the config. A
path that cannot be read stops the watcher with `WATCH-CONFIG` naming
`socket.app_token_path`, as an unreadable `token.path` does - after one
`WATCH-ERROR config: ...` line the follower passes, so the restart loop is seen.
Socket Mode needs `websockets` 15 or newer for the python the unit runs - on a
Debian/Ubuntu system python the `python3-websockets` package, elsewhere
`installation/requirements.txt`. **Its dependency never stops the watcher**:
missing, older than 15, or with a client that does not take the arguments the
watcher passes (12 and 13 import fine and then never connect), Socket Mode is
OFF, the poll runs at `poll.poll_secs` as without it, one `WATCH-INFO socket:
Socket Mode is off - ...` line at start gives the detail and the fix, and
`WATCH-ERROR socket off: <reason> - polling at the normal interval ...` repeats
once an hour - with no digit in it, so the follower's `(?!.*429)` cannot drop
it. `--once` prints the same lines. A newer websockets is accepted while its
client still takes those arguments. `installation/check` reports, for the
install's config and for every agent's own `slack-watch.json` under its unit's
python, an app token file that is missing, unreadable, empty or not mode 600,
and a websockets Socket Mode cannot use.

**Why the poll stays.** An event Slack sends while no connection is open is not
sent again by anything: Slack refreshes every connection periodically, and a
network drops them. So the history poll runs on, as the safety net, on a slower
cadence:

- with the socket up, every conversation is read once every `socket.poll_secs`
  (default 300 s, rounded to whole `poll.poll_secs`);
- on **every** poll while the socket is down, which is the cadence without
  Socket Mode, so a dead socket costs latency and nothing else;
- on the first poll after each new connection's hello, for the gap the
  reconnect left;
- and a conversation whose first sight has not happened - a new DM, a channel
  the bot was just invited to - on every poll until it has: first sight is the
  poll's, and it is what delivers the messages that made the conversation
  appear (the invite race and the DM window, *State and replay guards*). **The
  first message of a new conversation, and any event between its discovery and
  its first sight, arrive at poll speed**; events deliver from then on.

Only the page read waits for the safety net. Rediscovery keeps its own cadence
(`poll.rediscover_secs`), and sweeps, the revival scan and the per-poll budget
keep theirs: every conversation is swept every `poll.sweep_secs` at its phase,
exactly as without Socket Mode, from the edge its last page read reached - a
reply in a thread whose parent is off the page needs the sweep whatever
delivers the messages.

**Delivered once, across both paths and across restarts.** An event never moves
a cursor: a cursor says "everything up to here is done", and events arrive with
gaps and out of order, so one that moved a cursor would make the poll skip the
message the gap lost. Instead the cursor file's `pushed` records, by ts, each
message an event printed; the poll skips a ts in it, and an event skips a
message the cursors have already passed or `pushed` already holds - a message
Slack sends twice included. The key is (conversation, ts), never Slack's event
id, which a poll result does not carry. An entry leaves once its cursor - the
channel cursor, or its thread's - passes it, or once it is older than the
7-day window; the key leaves with its last entry, so a watcher without Socket
Mode writes the same cursor files as always. A watcher started from a version
without Socket Mode on such a file ignores `pushed` and delivers those messages
once more. A catch-up (*Threads off the page, and the sweep*) counts toward its
200 only the messages no event delivered, reading older pages while delivered
ones fill it, so a busy channel's safety-net poll announces no skip that did
not happen.

**What an event delivers is what the poll delivers.** A `message` event goes
through the poll's own rules: `is_deliverable` (an edit, a delete, a join, this
bot's own post and a webhook post print nothing, as from history), the
first-sight floor, and the cursors. It prints only for a conversation the poll
watches - a channel, a private channel, a DM - so a group-DM (MPIM) event, an
event in a channel not yet discovered and one in a retired conversation print
nothing. Every other event type - `app_mention`, which repeats a message, and
anything unknown - is acknowledged and prints nothing. An upload - a file, a
voice clip - is `subtype: file_share` in its event and a plain message in
history; the event path reads it as history does, so it prints at once, the
poll's line for it. Two differences from the poll remain, by design of push:
**an edit made within the poll interval reaches the session as the ORIGINAL
text** - the event carries what was posted, the edit is a `message_changed`
that prints nothing, and the poll, which would have read the edited text,
skips the message as delivered; and a message deleted within the interval has
already been delivered.

**Reactions are push only.** Every `reaction_added` in a watched
conversation prints one line (*What a line means*), by a person or a bot, on
anyone's message, except a reaction this bot made: its own acknowledgements
would echo back to it. A `reaction_removed` prints only when the reacted-to
message is this bot's (`item_user`). A reaction on a file, and one Slack
re-sends (same event id), print nothing. **The cost: every reaction added in a
channel reaches the session of every agent in it** - each agent's claim `eyes`
included - which is accepted because reactions are made seldom. No poll reads
reactions, so **a reaction made while the socket is down or reconnecting is
never delivered**, and a watcher without Socket Mode delivers none. **A
reaction's thread is named only if this process saw the message's event** -
any reply's, this bot's own included, which it receives as an event and does
not print; after a restart, or for an older message, the line carries the
message's ts alone.

**The connection.** `apps.connections.open` (with the app-level token) returns
the WebSocket URL. Every envelope is acknowledged the moment it is read, before
anything else is done with it, whatever its type: Slack re-sends one it got no
acknowledgement for within 3 s. `hello` marks the connection up; `disconnect`
(`refresh_requested`, `warning`, any reason) and a dropped socket each close
it and open a fresh one. A connection that stayed up a minute or more is
replaced at once; otherwise attempts back off 1, 2, 4 ... seconds, at most 120
(`apps.connections.open` is Tier 1), and a rate-limited open waits as long as
Slack's `Retry-After` says. An OUTAGE runs from a failed attempt to the next
connection that stays up a minute, so a connection that flaps is one outage.
Its lines, each a single line with the cause redacted, never a traceback (the
library's own log goes nowhere):

- `WATCH-INFO socket connected - ...` - once, at the process's first hello;
- `WATCH-INFO socket down - polling every <n>s until it is back; cause: <cause>; next attempt in <s>s`
  - ONCE per outage, as WATCH-INFO and with a rate limit said in words, so the
  follower's filter, which drops a `WATCH-ERROR` carrying `429`, passes it;
- `WATCH-ERROR socket still down, polling at the normal interval: <cause>` -
  once an hour while the outage lasts;
- `WATCH-INFO socket back up after <m> min - ...` - once, when it is back; the
  process's first connection says `socket connected` instead, even after a
  failed start;
- `WATCH-ERROR socket dropped, reconnecting now: <cause>` - a connection that
  had stayed up dropped; at most once an hour, the reconnect being immediate.

The `WATCH-ERROR` lines carry no digit - each digit run of the cause is `#` -
because the follower drops any `WATCH-ERROR` line holding `429`, a minute
count, an errno or a port included;
- `WATCH-ERROR socket: Slack reports <n> open Socket Mode connections ...` - see
  below.

**One connection per app token.** Slack hands each event to ONE of an app's
open connections, so a second process connected with the same token takes part
of the traffic and nothing errors: the messages it took arrive late, from the
poll, and the reactions it took never. The daemon form's lock stops a second
watcher on the same config; an exclusive lock on the token file itself stops
one on a copy of the config on the same machine (it polls instead, with one
`WATCH-INFO socket: another process holds ...` line); `--once` never connects;
and any hello reporting more than one open connection prints the `WATCH-ERROR`
line above, every time - a 2 right after a reconnect can be Slack still closing
the old connection, while one that repeats is another holder. The lock is on
the token file's inode: a token replaced by a RENAME is a new inode, and a
process started after it locks that beside the old holder - so a token is
rotated with the watcher stopped, or written in place. A process refused the
lock does not try again; a restart does.

**The token is never printed.** It is read for the one `apps.connections.open`
call and sent in its header; the URL that call returns carries a one-use ticket
and is never printed either; and the text of every socket error is scrubbed of
both shapes before it reaches a line.

**What it costs.** Events cost no Web API call. A reaction line costs one
`users.info` per reacting user per process. With the socket up the history
bound (*What sweeps cost, and the budget*) divides by
`socket.poll_secs / poll.poll_secs`; while it is down the bound is the one
without Socket Mode, which therefore stays the ceiling to size against.

### Known gaps

- Replies inside a thread whose **parent was deleted** are unreachable (Slack's
  history API can't list orphaned threads).
- **Group DMs (MPIMs) are not delivered**, by the poll or by Socket Mode:
  discovery lists none, so their events print nothing.
- **A reaction is delivered only over Socket Mode**; one made while the socket
  is down or reconnecting is never delivered, a removal only from this bot's own
  message, and its thread is named only if this process saw the message
  (*Socket Mode*).
- With Socket Mode, **the first message of a new conversation, and an event
  between its discovery and its first sight, arrive at poll speed**, and **an
  edit made within the poll interval reaches the session as the original text**
  (*Socket Mode*).
- A reply in a thread whose parent is **older than the 7-day window and off the
  poll's page**, with no reply in that thread read inside the window, arrives
  **late**: the revival scan reads it within one revival cycle, one completed
  sweep per page of 200 top-level messages between the window edge and the
  horizon - one `sweep_secs` (default 300 s) where a sweep fits one period, the
  sweep's span where it spans several periods. Measured: 1 to 3 pages (5 to 15
  minutes) for most conversations, 60 pages (five hours) for the busiest. Sweeps that take
  the whole per-poll budget slow the cycle: the scan spends what they leave,
  and only a step that has waited a whole sweep period runs ahead of them, for
  one page (*What sweeps cost, and the budget*). Of such a thread only the
  replies newer than the window edge arrive, marked late; an unread reply older
  than that is dropped by design, whether or not the thread was read before.
  THE WINDOW BOUND above.
- **A persistent per-thread error pins a conversation's revival scan to one
  page.** When the replies call of a thread on a revival page keeps failing
  with anything but `thread_not_found` or a rate limit, the step stops there
  every time: one `WATCH-ERROR sweep #<channel> SlackApiError:
  conversations.replies: <code>` line per `sweep_secs` (the exception's own
  name and text when it is not a Slack answer), and that conversation's scan
  re-reads the same page and goes no further. The line does not name the
  thread. It clears itself when the error stops, or once that thread's newest
  reply is older than the window edge - at most seven days - because the scan
  then makes no call for it. To clear it sooner: stop the watcher; read the
  stuck page - `conversations.history` with `latest` = the conversation's
  `revival_ts` (its cursor file, `<state.dir>/<state.prefix>-<id>.json`),
  `oldest` = 90 days ago, `limit=200`, as the *Fetch a message / thread*
  recipe calls it; find the parent whose `conversations.replies` call fails;
  set `revival_ts` to that parent's `ts`; start the watcher. The scan resumes
  below it, and the thread is tried again on the next cycle.
- A reply in a thread whose parent is **older than the 90-day horizon and off
  the poll's page** is not read, unless a reply in that thread was read inside
  the window. Answering a post that old does not bring its thread back into
  view.
- A `thread_broadcast` reply is the exception to both: it arrives from history
  within one poll, whatever its parent's age or position.
- **A sweep's position lives in memory only.** A restart part-way through a
  sweep that spans several periods starts it again at its first page: nothing is delivered twice or
  skipped (the thread cursors are on disk), but the pages it had not reached
  wait about one more span. A watcher that restarts more often than a sweep's
  span - a crash loop - can keep the tail of a large window unread until those
  parents leave the window. Any sweep error other than a rate limit does the
  same, in a poll's last pass past the cap as in its regular steps: the sweep's
  position is discarded and the next due poll starts it again at its first page.
- A catch-up delivers at most the **newest 200** top-level messages of a
  conversation; older messages and the replies under them are announced - ISO
  UTC range, no count - in one `WATCH-INFO` line and read on demand with the
  fetch recipe.
- A reply in a thread whose parent is off the poll's page and inside the window
  arrives within one **sweep** of its conversation, not one poll: within about
  300 s when the budget has room, up to ceil(N / `sweep_budget`) times that under
  contention in a conversation whose window is N history pages, plus the polls
  the sweep needs at the shared per-poll budget (*How late an off-page reply can
  be*).
- The bot never sees channels of **other workspaces/orgs** it isn't installed
  in.
- DMs are invisible if the `im:*` scopes are ever dropped.
- A conversation Slack reports **gone** (`channel_not_found`) is
  retired and then watched by nothing until the watcher restarts - one line of
  notice, and no further sign. See *Retiring a conversation Slack says is gone*.
- A bot **kicked and then re-invited** keeps its cursor file, so first sight -
  and with it the baseline - never runs again: what was posted while it was out
  is emitted on the first poll after the re-invite, back to the window start;
  what lies before the window is not read, and one `WATCH-INFO` line says so.
- **A watcher line carries only TEXT.** A message that surfaces with empty text
  usually carries a FILE (audio clip, image) - see the file recipe below.
- The watcher surfaces **every** deliverable message, tagged or not; @-mentions
  of the bot are not a filter it applies.
- **There is no per-sender filter**, so a channel carrying a machine feed
  delivers every one of its messages. Leaving the channel is the remedy; the
  predicate is not.

## Claiming a request

**Every agent in a shared channel receives the same message, so a request more
than one of them could pick up is answered twice unless one claims it first.**
Before ANY visible act on such a request - a reply, a reaction, or starting the
work - claim it. The claim is `/chat-transport`'s transport-neutral helper, and
that skill's *Claiming a request* is the whole rule: what each answer means,
takeover, release, pruning and the one claims directory. What is Slack's is the
key and the acknowledgement.

**The key is the conversation ID and the `ts` of the message that carries the
request.** The watcher line carries the channel's NAME, so the ID comes from
`CONTEXT.md`'s channel table. The `ts` is the line's `[ts ...]`: for a thread
reply that is the reply's own `ts`, never the `reply in thread <ts>` root - one
thread carries many requests.

```bash
python3 "${CLAUDE_SKILL_DIR}/../chat-transport/claim.py" take <channel id> <ts> --agent <your name>
```

Without `--transport` the install's default transport is used; `--transport
slack` names Slack whatever the default. Exit `0` (`CLAIMED`, `ALREADY-YOURS`)
makes you the owner: react `eyes` (*React*), then post your ETA in the thread.
Exit `1` with a `CLAIMED-BY` line means another agent owns it: no reaction, no
reply. Anything else - a `2`, a `3`, or a `1` with no result line - is a fault,
never a win and never a loss.

## Posting

### Post

`chat.postMessage` as in *Transport* above, with `channel` set to the
conversation ID; a top-level post omits `thread_ts`. Read the JSON response
every time - an HTTP 200 carries `{"ok":false}` failures.

### Reply in thread

- Reply in a thread with `"thread_ts": "<parent ts>"`.
- `"reply_broadcast": true` makes the reply ALSO appear in the main channel, for
  an audience wider than the thread. A watcher delivers it once, as a reply in
  its thread (`reply in thread <parent ts> [ts <its own ts>]`), so it reaches
  every agent a plain reply reaches and is claimed by the same key.
- A top-level post omits `thread_ts` entirely.

**When a blocker is released, reply in the thread or threads where it was
raised.** A blocker is released when the person answers, approves or delivers
what the work waited on: the moment its blockers row leaves the table as
resolved (`/agent` section 6). Even when the release arrived in a DM or another
thread, the reply goes to the thread of the question and, when it is a
different one, the thread of the request it held up, and says it is released
and what happens next. A reader of the thread otherwise sees the open question
and never its answer.

**Message-targeting trap:** before
ANY `chat.postMessage` carrying a `thread_ts`, verify the channel id is the one
that thread actually lives in. **Slack does NOT reject a foreign or nonexistent
`thread_ts` - it silently posts the message top-level in whatever channel you
named.** Never fire a message at a thread ts copied from a watcher line without
also copying its channel; and never post through a compound shell command whose
first half hasn't validated the target.

### Formatting

- Slack mrkdwn, not Markdown: `*bold*`, `_italic_`, `` `code` ``, triple-backtick
  blocks, `<https://url|label>` for links.
- **Tag a person with `<@UID>`** - a bare name notifies nobody.
- Emoji by `:shortcode:`.
- Newlines are literal `\n` inside the JSON payload.

### Editing and deleting

The bot can **edit** its own messages (`chat.update`, same `channel` + `ts`) and
**delete** them (`chat.delete`). Editing does not notify anyone, which is what
makes a pinned, continuously-updated status board viable. **`text` is capped at
4,000 characters on `chat.update` and `chat.postMessage` alike** - past it the
call returns `msg_too_long` and nothing changes, so a growing board is trimmed
before the edit, not after the refusal. Deleting a thread
parent orphans its thread - the replies survive but lose context and become
invisible to the watcher (see Known gaps).

**Verifying a cleanup: enumerate the PARENT'S REPLIES, never the channel
history.** `conversations.history` returns only top-level messages, so **thread
replies are invisible to it - including orphaned ones**. A cleanup that deletes
a parent and re-enumerates history therefore reads as "channel empty, all
deletions verified" while the replies are still there, unreachable and
undeleted. Check each parent with `conversations.replies` **before** deleting
it, and confirm afterwards that the call returns `thread_not_found`.

**And never trust a reply `ts` you recorded at post time - read it back.**
A reply `ts` recorded at post time can differ from the one Slack holds (in the
sub-second digits), so `chat.delete` returns `message_not_found` for every reply
while the *parent* deletes fine and history comes back empty: a cleanup that
reports **zero delete failures** and has deleted no reply. Both halves of that
verification are true and neither measures the thing that matters. Parse each `chat.delete` response individually (`{"ok":false,
"error":"message_not_found"}` arrives with HTTP 200 like everything else here),
and treat a `message_not_found` as a finding to investigate, not as "already
gone".

### React

`reactions.add` / `reactions.remove` with `{channel, timestamp, name}` - `name`
is the emoji shortcode without colons (`eyes`, `white_check_mark`, `+1`).
Requires `reactions:write`. **`+1` through a form-encoded body arrives as a
space** (`curl -d name=+1` sends `name= 1` and Slack answers `invalid_name`):
send it as `%2B1`, use a JSON body, or use the alias `thumbsup`.

### Direct message

A DM to a user goes through the same `chat.postMessage` with the **user's ID as
the channel** (`{"channel":"U...", ...}`) - Slack resolves/opens the IM conversation
itself. `conversations.open` with `users:<UID>` is available if you need the IM
channel id explicitly.

### DMs to an Assistant-enabled app - reply INSIDE the open assistant thread

**If the app has Slack's Assistant / AI-app feature enabled, its DMs are not
ordinary IMs.** A DM conversation is organised into **assistant threads** - you
will see `New Assistant Thread` messages from the human in
`conversations.history`. That changes where a reply has to go, and the three
options do NOT behave the same:

| what you send | what the human sees |
|---|---|
| `thread_ts` = **the open assistant thread's ts** | **correct - lands in the chat** |
| no `thread_ts` (top-level) | wrong - does not land in the conversation properly |
| a NEW thread on your own message | wrong - renders as collapsed **"history"**, easy to miss |

**So: take the `thread_ts` from the incoming DM and reply into it.** The watcher
line that surfaced the message carries it. Do not start your own thread, and do
not post top-level.

**Measured with a human on the other end**, both wrong options included.

**Getting the IM channel id:** `chat.postMessage` accepts a **user ID** as
`channel` and resolves it, but `conversations.history` does **not** - it needs the
real `D...` id, or it returns `channel_not_found`. Get it from
`conversations.open` with `{"users":"<UID>"}`.

**Not yet tested:** an agent-INITIATED DM where the human has no assistant thread
open. Prefer replying into the most recent one; if none exists, posting top-level
is the only option available and its behaviour is unverified - say so rather than
assuming it landed.

### Upload a file

Screenshots, packs, any artifact.

**A bot with `files:write` CAN upload files.** This is the delivery path for
screenshot packs and any visual a human needs to react to - there is no need to
route images through an agent session or paste filesystem paths a Slack user
cannot open.

`files.upload` is deprecated. Use the **three-step external flow**:

1. `files.getUploadURLExternal` - **form-encoded**, `{filename, length}` where
   `length` is the byte size. Returns `{upload_url, file_id}`.
2. `POST` the raw bytes to `upload_url` (`Content-Type: application/octet-stream`).
   No auth header on this one - the URL carries its own credential.
3. `files.completeUploadExternal` - **form-encoded**, with `files` as a
   **JSON-encoded string** of `[{id, title}]`, plus `channel_id` and optional
   `initial_comment`. Add `thread_ts` to land it in a thread.

Steps 1 and 3 are form-encoded, like `conversations.replies` - a JSON body gets
the same misleading "missing required field" error. **Several files completed in
ONE step-3 call post as a single message**, which is what you want for a
before/after pack: one notification, one comment, all images together.

The `initial_comment` is a normal mrkdwn message, so `<@UID>` tagging and all
formatting work in it. Prefer putting the explanation there rather than in a
separate post - a bare image drop makes the reader guess what they are looking at.

## Reading

### Fetch a message

**Fetch a message / thread:** `conversations.history`
(`{channel, latest, oldest, inclusive, limit}`) for top-level,
`conversations.replies` (`{channel, ts}`) for a thread. Use these to recover
the full content behind a watcher line - attachments, files, blocks, and
reactions exist only in the API payload, never in the watcher line.

### Permalink

`chat.getPermalink` with `{channel, message_ts}` returns a stable URL - use it
whenever a message needs to be referenced from another channel, a DM, or a repo
doc.

### Users

`users.info` / `users.list` resolve a UID to a profile (email included when the
install has the scope). If the fleet also has a personal Slack connector, its
user-search is the fallback for lookups the bot can't do - `CONTEXT.md` names
it.

### Voice messages and other file attachments

An empty-text watcher line usually means a FILE:

1. Fetch the message via `conversations.history` and read its `files[]`.
2. Slack's own `transcription` field is often `{"status": "none"}` - do not rely
   on it.
3. Download the file with the personal Slack key
   (`curl -H "Authorization: Bearer $TOKEN" <url_private_download>`).
4. Transcribe or interpret it with whatever model access the project has -
   **`CONTEXT.md` names the model and how its key is resolved**, because that is
   project infrastructure, not a Slack mechanic. Model IDs go stale and
   retired models return auth-shaped failures: **if the call 404s, probe the
   model before debugging the key.**

## Probed limitations (don't re-discover these)

- `users.profile.set` on the bot -> `not_allowed_token_type`. **A bot cannot edit
  its own Slack profile**, which is why a live status board has to be a pinned,
  edited message instead.
- `views.publish` (App Home tab) -> `not_enabled` unless the tab is turned on in
  the app config. If it is enabled, a status board can be mirrored there.
- **The bot cannot rename itself** - the display name is a Slack admin action.
  Renaming does not change the underlying handle, and mentions travel on the wire
  as `<@UID>` either way, so nothing keyed on the UID is affected.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Nothing arrives from Slack | The watcher service is not active, or its follower is not armed - check the service state and re-arm the follower (`CONTEXT.md`). Cursors survive, so downtime messages arrive on the first poll, and the follower delivers what the log holds. |
| Service exits 0 with `WATCH-GUARD` and stays down | Wrong `CLAUDE_CONFIG_DIR` for this config's `owner`, or a second watcher (a Monitor-run copy) already holds the flock. Stop the other copy, then start the service. |
| Exits with `WATCH-CONFIG ...` | `SLACK_WATCH_CONFIG` is unset, or the config it names is missing, malformed, missing a required key (it names the key), names a `token.path` that cannot be read (it names the path), or declares a workspace the token doesn't belong to. The unit restarts it, so a fixed config or a token written later is picked up on the next start. The follower's default filter does not pass this line: under the unit the session sees the restarts as `DAEMON-ALERT`, and the line is in the unit's log (`CONTEXT.md` names it). |
| A `WATCH-INFO retired ...` line | That conversation answered `channel_not_found` and is no longer polled by this process - see *Retiring a conversation Slack says is gone*. Expected for a dead DM. If it names a conversation you still expect traffic from, that is the one failure direction this design accepts: restart the watcher (retirement is process-scoped) and report it, because `channel_not_found` is not observed to arrive transiently. |
| A `WATCH-INFO` line about `missing_scope` | A scope (`groups:*` or `im:*`) is absent from the current install; the watcher degrades and re-probes each cycle. Fix = reinstall the app with the scope. |
| A new channel isn't being watched | The bot must be /invited (no `channels:join` scope). Wait one ~60s rediscovery cycle after the invite. |
| A reply landed top-level instead of in its thread | Channel/`thread_ts` mismatch - see the message-targeting trap above. |
| `{"ok":false,"error":"..."}` on an HTTP 200 | Always parse the body; common ones: `channel_not_found` (wrong/guessed ID), `not_in_channel` (bot not invited), `missing_scope`. |
| A thread has gone invisible | Its parent was deleted - orphaned threads can't be listed. Recover via a saved permalink if one exists. |
| A cleanup reported "all deleted", channel still has content | `conversations.history` cannot see thread replies. Verify with `conversations.replies` per parent (expect `thread_not_found`), and parse every `chat.delete` body - see Editing and deleting. |
| Socket Mode configured, messages still arrive at poll speed | No `WATCH-INFO socket connected` in the watcher's log: read its `WATCH-INFO socket down ... cause:` line. `not_allowed_token_type` is the bot token in the app token's file; `invalid_auth` a wrong or revoked token; a refused `apps.connections.open` can also be Socket Mode turned off in the app. Meanwhile the poll delivers at `poll.poll_secs`. |
| `WATCH-ERROR socket off: ...` once an hour | Socket Mode is configured, and the watcher's python has no `websockets` it can use (missing, or older than 15); it polls meanwhile. The watcher's first `WATCH-INFO socket: Socket Mode is off - ...` line names the version and the python. Install `python3-websockets` (Debian/Ubuntu system python) or `installation/requirements.txt` for that python and restart the watcher, or set `SLACK_WATCH_APP_TOKEN_PATH=` (empty) in the unit's env file. `installation/check` reports the same. |
| `WATCH-ERROR config: socket.app_token_path ... cannot be read`, and the unit restarting | The app-level token file is missing or unreadable, and the watcher stops (`WATCH-CONFIG`) until it can read it: write it mode 600 as the agent's user, or empty the key. |
| `WATCH-ERROR socket: Slack reports <n> open Socket Mode connections` | Another process holds this app's token - a watcher on a copied config, or on another machine. Stop it: each event goes to one connection, and reactions it takes are lost. A single 2 right after a reconnect can be the old connection closing. |
| `WATCH-INFO socket: another process holds a Socket Mode connection on the app token` | This watcher found the token file's lock taken and polls instead. Expected for a smoke test on a copied config beside the live watcher; otherwise find the holder. |

## Related

- **This workspace's values** (IDs, channels, people, key path, owning agent):
  `CONTEXT.md` in the install (`fleet where slack-communication`)
- **Watcher:** `watch.py`, `watch.test.py` beside this file; its config is the
  file `SLACK_WATCH_CONFIG` names
- **Descriptor:** `transport.json` beside this file (`/chat-transport`)
- **Claim:** `/chat-transport`, *Claiming a request*
- **Policy, identity, authorization, triage:** the owning agent's charter, named
  in `CONTEXT.md`

## Install

**Asks for:** per agent that talks on Slack: a Slack app installed to the
workspace with the scopes `SKILL.md` "Setting up a workspace" names, and its
bot token, which only a person who can install apps to the workspace can create
and hand over; for Socket Mode, the app's app-level token, from the same
person; that bot's user id, handle and display name; a state directory
and cursor prefix no other watcher on the machine shares. Install-wide: the
workspace's domain and team id, the agent that owns the surface, a display
label for every person and bot the agents correspond with, and optionally the
poll tunables. For `CONTEXT.md`: which workspace and bot, which scopes each
bot has and when they were verified, which channels exist and what each is
for, who the people are and which are authorized and on what basis, where the
policy charter lives, the watcher's units and log, the personal key's path,
and the model that transcribes a voice message and how its key is resolved.

**Writes:** `config.json`, `CONTEXT.md` and `installation/.install-state.json`
(the host it was written on); per agent, the bot token at
`<home>/secrets/personal/slack-bot.key`, for Socket Mode the app-level token at
`<home>/secrets/personal/slack-app.key`, and the watcher config at
`<home>/config/slack-watch.json`, all mode 600. The host's claims directory is
made by `fleet install`; this install only checks it.

**Steps:** `installation/INSTRUCTION.md`: steps 1 to 3 are per agent, and
`/adding-an-agent` section 4 runs them for each agent it adds; the install
context's `config.json` and steps 4, 5 and 7 are install-wide, once. Arming the
watcher is not part of the install. `installation/check` reports the state of
the install context's files.

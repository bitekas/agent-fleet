# A private network to the machine

How an agent and the people reach a CI machine or a fleet host that is not on their own
network. For the agent: it is written as a conversation. Ask one question at a time, skip
what is known already, and give the person only the steps that fit their answer.

`UNPROVEN` in a heading means that nobody has yet run that step, as written, on a real
machine. Vendor prices and limits were read on 2026-12-22: read them again before quoting
them.

| Placeholder | What it is |
|---|---|
| `<machine>` | the machine's address on the private network, then its name there |
| `<name>` | the name the person chose for it |
| `<admin>` | its administrator account |
| `<other>` | another machine on the private network that `<machine>` has no business reaching |

`[person]` needs the person: a browser, an account or a screen. `[admin]` runs on the
machine, with sudo. `[operator]` runs on the agent's own machine.

## 1. Is one needed?

**What the agent checks first, without asking:**

```bash
ssh -o BatchMode=yes -o ConnectTimeout=5 <admin>@<address> true; echo "exit $?"
tailscale status 2>/dev/null | head -5      # is the agent's own machine on a private network already?
```

An address that starts with `10.`, `192.168.` or `172.16.` to `172.31.` works only inside
its own network.

| What it finds | Then |
|---|---|
| SSH answers, and the machine and everyone who needs it stay on that network | no VPN. Give the machine a fixed address: a DHCP reservation in the router |
| SSH answers only while both are in the same building | a VPN |
| the machine is in the cloud with a public address | a VPN, or the public address with SSH only (section 2) |
| the agent's machine is on a private network already | add the machine to that one, never to a second |

**Ask only what is still open, in this order:**

1. "Will anyone, me included, need to reach this machine from outside its own network?"
   No: stop here, no VPN.
2. "Do you already use a VPN for your own machines: A) Tailscale, B) another one, C) no?"
   A: section 4, joining an existing network. B: use that one, installed as a system
   service by its own documentation, then the checks of steps 4.4 and 4.5, which hold for
   any VPN. C: question 3.
3. "Is this for a business or for yourself, and how many people need access?" It decides
   the price and nothing else. Then give the recommendation of section 3.

## 2. The options

| | What it is | Cost | Effort | What it exposes |
|---|---|---|---|---|
| **Tailscale** | an app on each machine; they find each other through the vendor's service, and traffic is encrypted from machine to machine | free for up to 6 people, non-commercial use only; a business pays from 8 USD per person a month. 50 servers are included | minutes; no router or firewall change | nothing on the internet. The vendor's service decides who is in the network, so whoever holds an administrator's login there can let a machine in |
| **ZeroTier** | the same idea from another vendor | free for 10 devices, non-commercial use only; a business pays from 18 USD a month for 10 devices, then 2 USD each | about the same; each device is authorized by hand | the same as Tailscale |
| **WireGuard by itself** | the encrypted tunnel alone, with no vendor | free | highest: a key and a settings file for every machine, by hand, again with each new one; and one machine must be reachable from the internet | one UDP port, which gives no answer to a stranger |
| **the provider's private network** | machines rented from one provider talk over its inner network | often free between its own machines; its way in from outside is priced separately | low between those machines; more for a laptop or an agent elsewhere, which needs the provider's VPN or a machine in between | nothing, until a way in is opened |
| **a public address, SSH only** | no VPN: the machine is on the internet with one open port | free, when it has a public address | low in the cloud; at home, a port opened in the router and an address that can change | the SSH port, to everyone. Keys only, passwords off, and the provider's firewall limited to known addresses |

Sources: <https://tailscale.com/pricing>, <https://www.zerotier.com/pricing/>,
<https://www.wireguard.com/quickstart/>.

## 3. The recommendation: Tailscale

It needs no router change and no public address, it works on macOS and Linux, and it runs
as a system service with nobody logged in. Say it to the person in those words, with the
price that fits question 3.

It is wrong when:

- the person uses another VPN already: a second one gives two places to manage access;
- no outside company may decide who gets in: WireGuard by itself;
- every machine, the agent's included, is with one provider: its private network;
- one cloud machine is reached from one fixed address: the public address, with its
  firewall open to that address only.

## 4. Tailscale, step by step

**A CI Mac gets the command-line version, as a system service. Never the menu-bar app**:
the app needs someone logged in, so after a restart the machine stays unreachable until
somebody logs in at the screen. Tailscale's own table says the same: of the three macOS
versions, only the command-line one, `tailscaled`, runs before login. It has no window,
does not update itself, and Tailscale calls it a choice for administrators.
(<https://tailscale.com/docs/concepts/macos-variants>)

### 4.1 The account [person]

Give only the line that fits question 2.

- **No network yet**: "Open tailscale.com, choose Get Started, and sign in with the account
  you use for work. It asks whether this is for business or personal use." An address at a
  company's own domain starts a 14-day trial, after which a plan is chosen; a public one,
  such as Gmail, gets the free plan.
- **Somebody else's network**: "Ask its owner to invite you, and open the invitation."
  People with an address at the network's own domain can sign in without one.
- **Your own network**: nothing to do.

The agent never asks for this account's password. It needs only a link opened, in step 4.2.

### 4.2 Install, as a system service, and sign in [admin]

**A dead machine of the same name is removed first** (step 4.6), or the new one is listed
as `<name>-1`.

macOS. `brew` runs as the account that owns Homebrew (`stat -f %Su /opt/homebrew/bin/brew`). If the menu-bar app is there, quit it and delete
it first. `macos-ci.md` section 0.2 has these lines in its paste already:

```bash
/opt/homebrew/bin/brew install tailscale
sudo /opt/homebrew/bin/tailscaled install-system-daemon
sudo /opt/homebrew/bin/tailscale up
```

Linux (UNPROVEN). The vendor's script adds its package repository and installs the
package. An install that runs no downloaded script takes the manual steps from
<https://tailscale.com/docs/install/linux>:

```bash
curl -fsSL https://tailscale.com/install.sh -o tailscale-install.sh && sh tailscale-install.sh
sudo systemctl enable --now tailscaled
sudo tailscale up
```

`tailscale up` prints a link and waits. **[person]** "Open this link, sign in, and confirm
that this machine may join." Where the network approves devices one by one, it then shows
**Needs approval** on the Machines page of the admin console, and an administrator selects
**Approve** in its menu.

Check, `[admin]`: `tailscale status --peers=false` prints one line, with the machine's
address, which starts with `100.`, and its name. On the Mac, over SSH, `tailscale` is
`/opt/homebrew/bin/tailscale`. The agent uses the address until step 4.3 has set the name.

### 4.3 The name, and a sign-in that does not expire

1. `[admin]` `sudo tailscale set --hostname=<name>`. On a CI Mac this is one line of a
   larger step, `macos-ci.md` section 0.7, which sets every other name too.
2. **Key expiry off.** A sign-in lasts 180 days by default. When it runs out, the machine
   drops off the network, and only someone who reaches it another way can sign it in
   again. **[person]** "In Tailscale's admin console, open Machines, find `<name>`, open
   the menu at the right of its row, and choose Disable Key Expiry." When an old machine
   of the same name has to go (step 4.6), ask for both in one message.

Check, `[operator]`: `tailscale status` lists `<name>`, not `<name>-1`, and
`ssh <admin>@<machine> true` works by name. The agent checks the
expiry itself, on the machine: `tailscale status --json --peers=false | grep KeyExpiry`
prints a date before the change and nothing after it.

**On a Mac, names work towards it and not from it**: `tailscaled` there does not change the
Mac's DNS settings, so other machines find it by name, while the Mac itself reaches them
by address. A CI machine needs no more.

### 4.4 Who may reach what (UNPROVEN)

**A new network lets every machine reach every other one.** A CI machine runs whatever a
workflow says, so by default a bad job can try the doors of every laptop and server in the
network. Take that away: the CI machine can be reached, and reaches nothing.

**[person]**, an administrator, in the console's Access controls. Rules only allow, never
forbid, so the rule that allows everything is REPLACED by this one, not added to:

```json
"tagOwners": { "tag:ci": ["autogroup:admin"] },
"grants": [
  { "src": ["autogroup:member"], "dst": ["*"], "ip": ["*"] }
]
```

Then Machines, the menu of `<name>`, **Edit tags**, `tag:ci`, Save. A machine with a tag
belongs to no person, and this rule starts connections only from people's machines.

- **Read the existing rules first.** Any other tagged machine also stops reaching out
  under this rule: list them (`tailscale status` shows `tagged-devices` as their owner), and
  give each what it needs in a rule of its own.
- An older network writes the rule as `"acls"` with `"dst": ["*:*"]`. The same line is
  the one to replace.
- To let only some people in, put a group in `src` instead of `autogroup:member`.
- Signing the machine in again as a person removes its tag.

Check both directions, or the rule proves nothing:

```bash
ssh <admin>@<machine> true; echo "exit $?"                                  # operator: 0
ssh <admin>@<machine> 'nc -z -w 5 <other-address> 22'; echo "exit $?"       # not 0; on a Mac -G 5, not -w 5
```

`<other-address>` is the private-network address of `<other>`, and the agent's own machine
must reach its port 22 with the same `nc`. Without that control, a closed port looks like
a working rule.

### 4.5 It works with nobody logged in, and after a restart (UNPROVEN on Linux)

1. `[admin]` Restart: `sudo shutdown -r now`. Nobody touches the screen.
2. `[operator]` After a few minutes: `ssh <admin>@<machine> uptime` answers, and shows
   minutes, not days.
3. On a Mac also `ssh <admin>@<machine> 'sudo launchctl print system/com.tailscale.tailscaled | grep state'`,
   which prints `state = running`: the service is the system's, not a user's. On Linux,
   `systemctl is-enabled tailscaled` prints `enabled`.

A CI Mac logs one account in by itself, so for the menu-bar app this test can pass by luck.
Item 3 is what tells the two apart.

### 4.6 Remove a dead machine (UNPROVEN)

Before a rebuilt machine joins, or its name is taken. `tailscale status` shows the old one
as `offline`. A machine that is online is running somewhere: find it first.

**[person]** "In the admin console, open Machines, find the old one, open the menu at the
right of its row, choose Remove, and confirm." This cannot be mixed up with uninstalling:
uninstalling on the machine leaves its entry in the list.

If the new one joined first, it is `<name>-1`: remove the old one, then run
`sudo tailscale set --hostname=<name>` on the new one. If the console still shows `-1`,
**Edit machine name** in the same menu sets it.

### 4.7 Upkeep

- **Linux** updates it with the system's packages.
- **A Mac** does not update it by itself. The service runs a COPY of the program in
  `/usr/local/bin`, so after `brew upgrade tailscale` the `install-system-daemon` line
  runs again. It stops the service first: run it at the screen or over the local network,
  because an SSH session that goes through Tailscale can be cut in the middle. (Read from
  Tailscale's source, not tried.)

## 5. When it does not work

| Symptom | Meaning |
|---|---|
| reachable until a restart, then only after someone logs in | the menu-bar app instead of the system service (step 4.2) |
| gone after about six months, though the machine runs | the sign-in expired: `sudo tailscale up --force-reauth` at the machine, then step 4.3 |
| the machine is listed as `<name>-1` | an old entry holds the name (step 4.6) |
| `tailscale up` finished, but nothing connects | the device waits for approval (step 4.2), or no rule allows it (step 4.4) |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` | a rebuilt machine under the old name: `ssh-keygen -R <machine>`, once it is certain that it was rebuilt |

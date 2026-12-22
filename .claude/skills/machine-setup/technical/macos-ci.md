# A macOS CI machine

**Before any instruction, ask the person: "Is this Mac A) a physical Mac, B) a
virtual machine on a Mac you own, or C) a Mac in the cloud?"** Step 0 is
different for each, and so are the ways the machine restarts, how its disk is
checked and how it is rebuilt.

This is the playbook for turning a bare Mac into a self-hosted GitHub Actions
machine that builds and signs apps, runs a repository's macOS tests, and comes
back by itself after a restart. It is written as a conversation: the agent asks
the questions of section 0.1, gives the person the one step 0 that fits, and does
the rest itself over SSH. **`UNPROVEN` in a heading means that nobody has yet run that
step, as written, on a real machine**: read what it prints before going on, and correct
the step from what happened. A step without the mark has worked on a real machine, a
macOS 27.3.1 virtual machine, sometimes through a script that does the same with more
checks. `SKILL.md` section 7 says when to choose this form.

The machine is persistent: unlike the CI container (`ci-container.md`), one job
can leave files for the next, so accounts, job hooks and checks do the
separating. Read sections 0 to 2 before the first step. Sections 3 to 14 are the
steps, in order, each with who runs it, its command, what it prints when it
worked, and its check. Section 16 is upkeep, section 17 what to do after the
machine or its host stopped abruptly.

Four rules decide the order:

- **The machine gets its name before anything is registered under one** (section 0.7).
- **The disk is checked as soon as the agent can reach the machine, before Xcode and
  the tools, and again after them.** Only Homebrew, the VPN and the name come first, because the
  agent needs the VPN to get in. A damaged disk loses files without an error, and everything
  installed on it is then suspect (section 17).
- **The rebuild point is made after the checks and before registration**, so it
  holds a proven machine and no runner's credentials.
- **The runners are registered last, and on hold**, under a label no job names. A
  runner that carries the real label takes whatever is queued for it, a release
  included, within seconds.

Conventions in every command below:

- `[person]` needs the person: a screen, a password, an Apple ID or a provider's
  console. `[admin]` runs on the Mac as `<admin>`, with sudo. `[ci]` runs on the
  Mac as the user named in the step, over SSH. `[operator]` runs on the agent's
  own machine, where `gh` is signed in with admin rights on the repository.
- Scripts run under macOS's own `/bin/bash`, which is 3.2, with BSD tools.
- A password or token is typed at a prompt or piped on stdin. It is never
  written in a script, a log or a chat.
- **Never list full command lines on this machine** (`ps aux`, `pgrep -fl`): a
  build tool can carry signing passwords in its arguments. Count processes by
  name: `pgrep -a -x Runner.Worker`.

| Placeholder | What it is |
|---|---|
| `<mac>` | the machine's SSH address: its VPN address until section 0.7, its VPN name after |
| `<name>` | the name the person gives the machine |
| `<host>`, `<vm>` | for a virtual machine: the physical Mac it runs on, and its name in the hypervisor |
| `<admin>` | the administrator account the setup runs as |
| `<brew-owner>` | the account Homebrew belongs to: `<admin>`, or whoever installed it first |
| `<public-key>` | the agent's public SSH key, one line |
| `<ci>` | the standard account that builds apps; the only one that logs in automatically |
| `<test>` | the standard account that runs jobs needing no login session; left out when there are none |
| `<runner-user>` | whichever of `<ci>` and `<test>` a runner belongs to |
| `<runner-dir>` | one runner's directory, in its user's home |
| `<runner>` | that runner's name on GitHub |
| `<service>` | that runner's launchd label, in reverse-DNS form |
| `<owner>/<repo>`, `<label>` | the repository it registers to, and the label the workflows' `runs-on` names |
| `<hold-label>` | a label no workflow names |
| `<xcode-app>` | the installed Xcode's full path, with its version in the name, such as `/Applications/Xcode-<version>.app` |
| `<xip>` | the file name of Xcode's archive |
| `<job-path>` | the PATH a job gets |

## 0. Ask, then step 0

### 0.1 The questions

One at a time, in this order, and only what the person has not said already:

| # | Ask | What the answer changes |
|---|---|---|
| 1 | Is this Mac A) a physical Mac, B) a virtual machine on a Mac you own, or C) a Mac in the cloud? | which step 0 the person gets: 0.4, 0.5 or 0.6 |
| 2 | How far is it: A) I can see its desktop, B) macOS is installing, C) not there yet? | where step 0 starts, and whether the first-start message goes out at once |
| 3 | VM: which program runs it? Cloud: which provider? | the sleep, start and copy steps; in the cloud, the first account and the rebuild point |
| 4 | Which repositories should it run jobs for? | the accounts, Xcode and the tools, all read from their workflows |

The machine's name is asked for later, once it answers (section 0.7).

For a physical Mac that shows a desktop, one more: is it used for anything else? If so,
it is erased first, or its owner accepts that jobs run beside their files and that it
logs in as `<ci>`.

**Not questions, because the flow fixes them**: the agent works through an
administrator account of its own, the Mac joins the VPN (Tailscale, unless the person uses
another one: `vpn.md`), FileVault is off. **Because the
machine answers over SSH**: the macOS version, chip, memory, free space, existing
accounts, Xcode, sleep settings. **Because the repository answers**: which jobs target
macOS, their labels, and the versions they pin.

### 0.2 The normal flow

What the person does, for a physical Mac and for a VM:

1. The first-start screens (section 0.3).
2. Step 0 (section 0.4 or 0.5): for a VM, a check of the drive under it; then create
   `<admin>`, one paste, sign in to the VPN, and send back the last line.
3. The machine's name (section 0.7).
4. Later, only when something asks for an Apple ID, such as the Xcode download (step
   6.1), and for the copy of a VM (section 10).

**Every message to the person is short: what to do, then what to send back.** A reason gets
one line, and only when it changes what they do. Steps have short names: "file check", not a
description of it.

Everything else is the agent's. **The person gets only their own step 0**, with the
real names filled in and nothing about the other kinds; the lines under "For the agent"
stay with the agent.

**The paste.** The person runs it as `<admin>`: over SSH for a VM, at the screen or over
SSH for a physical Mac. It asks for that account's password once or twice:

```bash
(
set -e
step="the administrator check"
trap '[ "$step" = done ] || echo "STOPPED at: $step. Nothing after it ran. Send me the lines above."' EXIT
id -Gn | tr ' ' '\n' | grep -qx admin || { step=done; echo "This account is not an administrator: in System Settings, Users & Groups, open <admin>, turn on 'Allow this user to administer this computer', log out and in, then paste this again."; exit 1; }
step="the home folder"
[ -d ~ ] || sudo createhomedir -c -u <admin>
step="my SSH key"
mkdir -p ~/.ssh
touch ~/.ssh/authorized_keys
grep -qxF '<public-key>' ~/.ssh/authorized_keys || echo '<public-key>' >> ~/.ssh/authorized_keys
chmod 700 ~/.ssh
chmod 600 ~/.ssh/authorized_keys
step="sudo without a password"
echo '<admin> ALL=(ALL) NOPASSWD: ALL' > ~/admin-rule
sudo visudo -cf ~/admin-rule
sudo install -o root -g wheel -m 0440 ~/admin-rule /etc/sudoers.d/<admin>
rm ~/admin-rule
sudo -k
sudo -n true
step="Homebrew"
if [ ! -x /opt/homebrew/bin/brew ]; then
installer="$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
NONINTERACTIVE=1 /bin/bash -c "$installer"
fi
owner="$(stat -f %Su /opt/homebrew/bin/brew)"
echo "Homebrew belongs to the account: $owner"
step="Tailscale"
cd /
sudo -H -u "$owner" /opt/homebrew/bin/brew install tailscale
sudo /opt/homebrew/bin/tailscaled install-system-daemon
sleep 5
step="signing in to Tailscale"
sudo /opt/homebrew/bin/tailscale up
address="$(sudo /opt/homebrew/bin/tailscale ip -4)"
[ -n "$address" ]
step=done
echo "DONE: key, sudo, Homebrew and Tailscale are set up, Homebrew belongs to $owner. Send me this line. Address: $address"
)
```

It is one block in parentheses, so it stops at the first line that fails and the
person's terminal stays open. It prints exactly one closing line, which is what they send
back: `DONE` with the Mac's address, or `STOPPED` with the part that failed. Pasting it
again is safe: it adds the key only when it is missing and replaces the rest.

- **The administrator check comes first**: with a Standard account every `sudo` line fails.
- **The home folder**: an account that has never logged in at the screen can lack it, and
  without it the key has nowhere to go.
- **The sudo rule is checked before it is installed**, because a broken file in that
  directory disables sudo. sudo skips a file there whose name contains a dot, so `<admin>`
  has none. `sudo -k` forgets the typed password, so the line after it proves the rule.
- **Homebrew belongs to whoever installed it first, and works for nobody else.** When it
  is missing, `<admin>` installs it; the installer also fetches Apple's command line
  tools, which takes a while. When it is there already, installed from the person's own
  account for example, the block leaves it, names its owner, and runs `brew` as that
  account. `<brew-owner>` below is the name it prints.
- **Tailscale is the command-line version, as a system service, never the menu-bar app**:
  the app needs someone logged in, and this Mac must answer when nobody is. `vpn.md` has
  the choice of a VPN, the account, who may reach what, and key expiry. With another VPN,
  the last two parts are its own system-service installation and its own address.
- **Never paste it over an SSH session that goes through Tailscale**: installing the
  service stops it first, which can cut the session.

What has been proven: the same commands without the checks, on a macOS virtual machine, by
an administrator. The block's logic, in zsh 5.9 on Linux with stand-ins for the macOS
commands. The block itself has NOT been run on a Mac.

| What the person sees | Meaning, and what to tell them |
|---|---|
| `This account is not an administrator`, or `<admin> is not in the sudoers file` | the account was created as Standard. System Settings, Users & Groups, the info button beside `<admin>`, turn on **Allow this user to administer this computer**. Log `<admin>` out and in (over SSH: `exit`, then connect again), and paste again |
| `Password:` and nothing appears while typing | that is normal: type it and press Return |
| a link, and nothing after it | it waits for the person to open the link and sign in |
| `STOPPED at: Homebrew` | usually the network: check that a web page opens, and paste again |
| `STOPPED at: Tailscale` | the lines above it say why; send them |

Check, `[operator]`: `ssh <admin>@<mac> 'sudo -n true && echo root'` prints `root`, and
again after the restart of step 5.4, with nobody at the screen.

### 0.3 The first-start message

A message of its own, sent as soon as the installer is on the person's screen or
about to be, before step 0: they need it while macOS asks. Physical Mac
and VM; a cloud Mac has no first-start questions.

> These are the screens macOS shows first. The order can differ.
>
> 1. **Language, country**: yours.
> 2. **Network**: yours.
> 3. **Transfer your data**: no, set up as new.
> 4. **Accessibility**: Not Now.
> 5. **Computer account**: your own name and a password. I get my own account later.
> 6. **Apple Account**: Set Up Later, then confirm. You never need one on this Mac.
> 7. **Terms and Conditions**: agree.
> 8. **Location Services**: off, then confirm.
> 9. **Time zone**: pick your city.
> 10. **Analytics**: all off.
> 11. **Screen Time**: Set Up Later.
> 12. **Apple Intelligence**: off.
> 13. **Siri**: off.
> 14. **FileVault**: **off**. With it on, the Mac cannot restart without you, but with it
>     off, whoever holds the Mac can read its disk.
> 15. **Appearance**: either.
> 16. **Software updates**: only download automatically.
>
> Anything else: skip it. Tell me when you see the desktop.

For the agent, what Apple's documentation confirms (read 2026-12-22):

- **Lines 1 to 6 and their order**, then Location Services, Appearance, Apple
  Intelligence and Siri in that order: the macOS 27 set-up guide for a desktop Mac. It
  names the buttons **Not Now** for Accessibility and **Set Up Later** for the Apple
  Account.
- **That these screens exist**, but not where they come: Terms and conditions, App
  Analytics, Screen Time, FileVault, Software update (the deployment guide's list,
  which is alphabetical).
- **Not confirmed**: the country and time zone screens, every other button's wording,
  and the place of lines 7, 9 to 11, 14 and 16. A virtual machine can show fewer
  screens. When the person reports a difference, correct this list.

Nothing depends on lines 8 to 13 and 15: they keep the machine from sharing data it has
no reason to share. Step 5.2 sets line 16's choice again in any case, and the agent
reads FileVault's state over SSH before anything else (`fdesetup status`).

**Xcode is the one thing that needs an Apple ID, and it does not sign this Mac in.** The
person types it into a download tool on the Mac, once, and signs out of it (step 6.1). Say
so separately, when that step comes up, so the two are not confused. Not from the App
Store, which does want this Mac signed in.

### 0.4 A: a physical Mac [person] (UNPROVEN)

> 1. **Create my account**: System Settings, Users & Groups, Add User. Choose
>    **Administrator**, not Standard, and the name `<admin>`. It gives me full control of
>    this Mac.
> 2. **Turn on Remote Login** for `<admin>`: General, Sharing. Also turn on "Allow full
>    disk access for remote users".
> 3. **Log in as `<admin>`**, open Terminal and paste this: *(the paste)*.
> 4. **Open the link it prints** and sign in.
>
> Send me the last line it prints. It starts with DONE or STOPPED.

For the agent:

- **The paste also works from another computer**: `ssh <admin>@<address>`, as the Remote
  Login page shows it.
- **Before step 1**: a Mac that was in use and may be erased starts with System
  Settings, General, Transfer or Reset, Erase All Content and Settings, then the
  first-start message.
- **Sleep and power**: step 5.1 sets both over SSH, the start after a power failure
  included. Prove that one once, with the person: the power out for ten seconds, and SSH
  answers with nobody touching the Mac.
- **Disk**: one layer, the Mac's own SSD. Section 3 checks it.
- **Rebuild point**: none that restores in one piece. Rebuilding is erasing and this
  guide again; what shortens it is the Xcode archive and the scripts, kept elsewhere.
- **A network cable** is better than Wi-Fi. **A laptop** (its model says so) sleeps when
  its lid closes, and its battery hides a power cut: not a CI machine unless there is no
  other.

### 0.5 B: a virtual machine on a Mac you own [person] (UNPROVEN)

> **On the Mac that runs the VM:**
>
> - Disk Utility, View, Show All Devices: run First Aid on the internal disk's container
>   and volumes. If anything fails, stop and tell me.
> - System Settings, Energy: turn on "Prevent automatic sleeping" and "Start up
>   automatically after a power failure".
> - UTM's settings: turn on "Prevent system from sleeping".
>
> **In the VM:**
>
> 1. **Create my account**: System Settings, Users & Groups, Add User. Choose
>    **Administrator**, not Standard, and the name `<admin>`. It gives me full control of
>    this Mac.
> 2. **Turn on Remote Login** for `<admin>`: General, Sharing. Also turn on "Allow full
>    disk access for remote users".
>
> **Back on the Mac that runs the VM:**
>
> 3. In Terminal, run `ssh <admin>@<address>`, with the address the Remote Login page
>    shows. Answer `yes`, type the password of `<admin>`, then paste this: *(the paste)*.
> 4. **Open the link it prints** and sign in.
>
> Send me the last line it prints. It starts with DONE or STOPPED.

For the agent (UTM's documentation, read 2026-12-22; another program's own
documentation answers the same points):

- **Why SSH and not the VM's window**: text copied on `<host>` does not reach a macOS VM
  until clipboard sharing is set up. UNPROVEN: that this route works from start to end.
- **For a person who wants the clipboard anyway**: macOS 15 or later on both sides,
  **Enable Clipboard Sharing** in the VM's Virtualization settings, then **Install Guest
  Tools** from the CD button of the running VM. The setup does not need it.
- **`REMOTE HOST IDENTIFICATION HAS CHANGED`** on `<host>`: an earlier VM had this
  address. `ssh-keygen -R <address>` there, then the line again.
- **`<admin>` never needs to log in at the screen**, as far as the steps show: they use
  its home folder, which the paste makes, and SSH with sudo. It then has no login
  keychain; the one step that needs one, the Xcode download, runs in the person's own
  account (step 6.1). Approving macOS updates needs a secure
  token, a separate thing: `sudo sysadminctl -secureTokenStatus <admin>` shows it.
- **When the VM does not exist yet**, before the first-start message: UTM, a new VM,
  Virtualize, macOS. UTM downloads macOS when no file is chosen. Name the memory,
  processors and disk for the person, from question 4.
- **Starts again by itself**: two machines have to. The VM restarts like any Mac. After
  `<host>` restarts, UTM must be open and must start the VM, and UTM documents no switch
  for that. **Until another way is proven, the person starts the VM after each restart
  of `<host>`: tell them so when the machine is in service.** The way to try is
  `/Applications/UTM.app/Contents/MacOS/utmctl start <vm>` from a login item on
  `<host>`. It needs an account that logs in automatically there, so FileVault off on
  `<host>` too: ask for that only if it is tried. Its proof is a restart of `<host>`
  that nobody touches, after which `<vm>` answers on SSH.
- **Sleep**: the hypervisor pauses the VM when `<host>` sleeps, which looks as if the VM
  slept. The settings of step 5.1 inside the VM cannot prevent it.
- **Quitting UTM**: its default saves the state of a running VM; **Running VMs on quit**
  set to **Request Power Down** shuts the VM down properly instead.
- **Disk**: two layers. Section 3 checks the VM's; only First Aid on `<host>` checks the
  one under it.
- **Rebuild point**: a clone, made with the VM shut down (section 10). UTM's snapshots
  of a macOS VM need macOS 27 on `<host>`.

### 0.6 C: a Mac in the cloud [person] (UNPROVEN)

1. Only if it is not rented yet: rent an Apple silicon Mac with the memory and disk
   that the agent names from question 4, and a macOS version that runs the pinned
   Xcode. The shortest rental is 24 hours at AWS and at Scaleway.
2. Add the agent's public key: AWS, the key pair chosen at launch, and a security
   group that allows SSH from the agent's address only. Scaleway, an SSH key of the
   project. MacStadium, send the agent the user name and address, and put the
   password where the agent takes secrets, never in the chat.
3. Do not sign this Mac in to an Apple Account: nothing in this setup needs it.
4. Leave FileVault off, whatever a security checklist says: a cloud Mac that waits
   for a password at start cannot be reached.
5. Send the address and the user name the provider shows.

The agent does the normal flow itself over SSH: it creates `<admin>` with
`sudo sysadminctl -addUser <admin> -admin -password -`, runs the paste as that account
(section 0.2), sends the person the VPN's sign-in link, and sets the name (section 0.7). The provider's own account
stays the person's. An image can come with Homebrew under another account; the paste
names it and uses it as it is.

For the agent (each provider's documentation, read 2026-12-22; "not found" means
that it was looked for there and is unconfirmed):

| | AWS EC2 Mac | MacStadium, bare metal | Scaleway |
|---|---|---|---|
| first account | `ec2-user`, with sudo; SSH by the key pair, passwords off | administrator; name, address and password in the portal | name, address and sudo password in the console |
| screen | set a password, turn on Screen Sharing, and tunnel port 5900 over SSH | Screen Sharing is off, and port 5900 is blocked from outside: tunnel over SSH | remote desktop from the console, on a port of its own |
| FileVault | "Do not use": the host fails to boot | stops at the unlock screen; from macOS 26 SSH can unlock it | makes the Mac unreachable |
| sleep settings, automatic login | not found: steps 5.1 and 5.4 set both, and the restart proves them | not found: the same | not found: the same |
| after a failure | Dedicated Host auto recovery restarts the instance on another host, for power and network faults; check that it is on | the portal switches power on and off, and Hard Reboot cuts and restores it | after a power fault: not found. A Mac that was shut down restarts within 24 hours |
| never | stop the instance to restart it: that erases the host's internal SSD and blocks the host for up to 4.5 hours. Restart from macOS | Hard Reboot while SSH still answers | shut down from macOS: nothing can switch it on again until it restarts by itself, within 24 hours. The console's Reboot is "similar to pulling the electrical plug" (section 17) |
| what lies under the disk | an EBS volume over the network, not the Mac's own SSD | the Mac's own SSD; a hardware fault is a ticket | the Mac's own SSD |
| rebuild point | yes: an AMI or snapshot of the root volume, put back with a root volume replacement. Private: it holds `<ci>`'s login password | not found for bare metal; backup is the customer's. Factory restore on request | none documented: Reinstall erases everything, then this guide again |
| also | macOS updates on Apple silicon first need volume ownership delegated | a Mac still signed in to an Apple Account cannot be handed back | some system settings are held by the provider's management profile, and there is no macOS Recovery. Xcode is preinstalled: check its version |

Another provider: answer the same rows from its documentation before giving any
step, and tell the person which rows it does not answer.

### 0.7 The machine's name [admin]

**Right after the first connection, before anything else.** A new Mac calls itself after
its first user, such as `<user>s-Virtual-Machine`, and the VPN, SSH and GitHub would all
record that. Until this step is done, the agent uses the Mac's VPN address.

1. **Ask**: "What should this machine be called? Letters, digits and hyphens only." macOS's
   `LocalHostName` allows nothing else. Two hyphens in a row are fine. Past 15 characters,
   the limit of a Windows-network (NetBIOS) name, only that one name may be cut short.
2. **Is it taken?** `[operator]` `tailscale status`. One that is online is a live machine:
   ask for another name. **A dead one is removed BEFORE the name is set here**, or the new
   one is listed as `<name>-1`. It is one visit for the person, both things at once:

   > In Tailscale's admin console, open Machines:
   >
   > 1. The old `<name>`: open its menu, Remove.
   > 2. `<present name>`: open its menu, Disable Key Expiry.
   >
   > Tell me when both are done.

   When no old one exists, only the second. `vpn.md` step 4.3 has the agent's check of it.
3. **Set it everywhere:**

   ```bash
   N=<name>
   case "$N" in ""|-*|*-|*[!A-Za-z0-9-]*) echo "not a valid name: $N";; *)
     sudo scutil --set ComputerName "$N"
     sudo scutil --set LocalHostName "$N"
     sudo scutil --set HostName "$N"
     sudo defaults write /Library/Preferences/SystemConfiguration/com.apple.smb.server NetBIOSName -string "$N"
     sudo /opt/homebrew/bin/tailscale set --hostname="$N";;
   esac
   ```

4. **Read each one back:**

   ```bash
   for k in ComputerName LocalHostName HostName; do echo "$k $(scutil --get $k)"; done
   echo "NetBIOSName $(defaults read /Library/Preferences/SystemConfiguration/com.apple.smb.server NetBIOSName)"
   echo "hostname $(hostname)"
   /opt/homebrew/bin/tailscale status --peers=false
   ```

   Every line shows `<name>`; Tailscale shows it in lower case. A `<name>-1` there means an
   old entry still holds the name. Then `[operator]` `ssh <admin>@<name> true` works, and
   from here on `<mac>` is the name.
5. **What else can hold an old name**, when this machine replaces one or is renamed later:

   | Where | What to do |
   |---|---|
   | `known_hosts` on every machine that connects | `ssh-keygen -R <name>`, once it is certain that this is the new machine; then connect and accept its key |
   | the agent's scripts, SSH settings and notes | search them for the old name |
   | runner names on GitHub | a runner keeps the name it was registered with: remove it and register again (section 11) |
   | the hypervisor's name for the VM | the person's own label; it changes nothing inside |

The names survive a restart (measured 2026-12-22, macOS 27.3.1).

## 1. The shape

```
<host> (only for a VM)           never sleeps, restarts after a power cut; section 0.5: who starts <vm>
`- <mac>
   |- <admin>                    administrator; owns Xcode, and Homebrew unless it was there first; no job ever runs as it
   |- <ci>                       standard, logs in automatically
   |  `- app-build runners       LaunchAgents in its login session, gui/<uid>
   `- <test>                     standard, never logs in at the screen
      `- test runners            LaunchDaemons with UserName <test>, in the system domain
```

**App builds run as LaunchAgents in `<ci>`'s login session.** The obvious form,
a LaunchDaemon that needs no login, breaks them:

- Symptom: a nested `xcodebuild` in an iOS archive dies with
  `Trace/BPT trap: 5`. The crash report in `/Library/Logs/DiagnosticReports`
  reads `_xpc_api_misuse`, called from `xpc_connection_set_target_uid`, called
  from AppSSO's `SOServiceConnection`.
- Cause: a process in the system domain has no login session. When it makes a
  network request, AppSSO addresses the user logged in at the screen instead,
  and libxpc kills a process that targets another user.
- In `gui/<uid>` the same request has no target user, and the same archive
  succeeds (measured 2026-12-21, macOS 27.2.1, Xcode 27.2).

The price is automatic login, and with it FileVault off: macOS does not log in
automatically while FileVault is on. Automatic login keeps the password in
`/etc/kcpassword`, obfuscated and not encrypted, so whoever holds the disk or
has root can read both.

**Jobs that need no login session run as LaunchDaemons under a second user.**
They start at boot, and they cannot read what an app build leaves behind. A user
with no session cannot have a LaunchAgent: `launchctl bootstrap gui/<uid>`
fails with 125 and `user/<uid>` with 5. A test that draws a window or loads a
LaunchAgent cannot run there and must say that it skipped.

**GitHub's `svc.sh install` is not used**: its LaunchAgent has no `KeepAlive`,
and over SSH, with nobody logged in, it fails with `Load failed: 5`.

## 2. What is chosen per machine, and what is fixed

| Chosen per machine | How it is chosen |
|---|---|
| physical, virtual or cloud | question 1. A VM or an AWS instance can be put back in one piece; a VM adds a host that must never sleep |
| runners per user | jobs at once, from the CPUs and memory of the heaviest job; runners of one user share its keychain list, profiles and caches (section 14) |
| versions of Xcode, build tools and the runner | what the workflows and the release lane pin; every download is checked against its published SHA-256 |
| labels | one label per kind of job; a label no workflow names gets no runner |

**`<admin>` is the agents' own account, with passwordless sudo.** This differs from the
fleet's default, where agents have no sudo and a person performs each `[admin]` step. It
buys setup, repair and updates without a person. It costs this: whoever holds the
agents' SSH key, and any agent misled by what it reads, has root on the machine, and with
it the signing material of every job, `<ci>`'s password, and the logs that would show
it. Three limits stay:

- the account is separate, used by the agents only, and no job runs as it;
- the key that opens it is on no other account's `authorized_keys` unless that
  account needs it too;
- the people keep an administrator account of their own, the first one.

An install that does not accept the cost leaves the sudo rule out of the paste, and the
person runs each `[admin]` step as the agent sends it.

Fixed, whatever the values: `<ci>` and `<test>` are standard accounts with no
sudo; only `<ci>` logs in automatically; app builds in the login session; a job
hook before and after every job; and the order of the steps.

## 3. The disk [admin]

What lies under it, and who checks that, depends on question 1: sections 0.4 to
0.6.

### 3.1 The volumes

```bash
for v in / /System/Volumes/Data; do sudo diskutil verifyVolume "$v"; echo "exit $?"; done
log show --last 1d --style compact \
  --predicate 'process == "kernel" AND (senderImagePath CONTAINS[c] "apfs" OR eventMessage CONTAINS[c] "apfs" OR eventMessage CONTAINS[c] "i/o error")' > ~/apfs.log
grep -ciE 'apfs' ~/apfs.log; grep -iE 'corrupt|checksum|i/o error' ~/apfs.log
df -h /System/Volumes/Data
```

It takes well under a minute on a new machine. Prints `appears to be OK` and `exit 0` for each volume, a count of APFS lines
above zero, and no damage line. A count of zero means the filter matched
nothing, so "no errors" proves nothing: no verdict.

**Any damage, such as `Object map is invalid`, ends the setup.** Do not install
on that disk; go to section 17.

### 3.2 A canary for silent loss

`diskutil` reads the file system's structure, not whether the files' contents
survive. Random files with recorded checksums, read again after every later
step, do that. `/var/db/ci-canary` belongs to root, so no job can change it:

```bash
sudo mkdir /var/db/ci-canary && cd /var/db/ci-canary &&
  sudo sh -c 'for i in $(seq 1 64); do dd if=/dev/urandom of=f$i bs=1048576 count=16 2>/dev/null; done
              shasum -a 256 f* > SHA256' && wc -l SHA256
```

Prints `64 SHA256`. Check, now and whenever this guide says "the canary":

```bash
sudo purge; cd /var/db/ci-canary && shasum -a 256 -c --quiet SHA256 && echo unchanged
```

`purge` drops the file cache, so the files are read from the disk.

## 4. The job accounts and SSH

### 4.1 The job accounts [admin]

For `<ci>`, and for `<test>` when there is one. Without `-admin` the account is
a standard one, and `-password -` asks for its password:

```bash
sudo sysadminctl -addUser <runner-user> -fullName "<full name>" -password -
[ -d ~<runner-user> ] || sudo createhomedir -c -u <runner-user>
sudo dseditgroup -o edit -a <runner-user> -t user _developer      # debugger and UI tests, no dialog
if dscl . -read /Groups/com.apple.access_ssh >/dev/null 2>&1; then
  sudo dseditgroup -o edit -a <runner-user> -t user com.apple.access_ssh
fi
```

The group `com.apple.access_ssh` exists only when Remote Login is limited to
chosen users. It is never created by hand: once it exists, everyone outside it
is shut out.

A long random password, kept in a password manager: nobody types it day to day.
The operator's key goes in `~<runner-user>/.ssh/authorized_keys` too, owned by
that user, the directory mode 700 and the file 600.

Check:

```bash
dseditgroup -o checkmember -m <runner-user> admin        # no <runner-user> is NOT a member of admin
sudo -l -U <runner-user>                                 # not allowed to run sudo
```

### 4.2 Keys only [admin] (UNPROVEN)

sshd keeps the first value it reads, and macOS reads `sshd_config.d` first and
in name order, so a low number wins:

```bash
printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\n' |
  sudo tee /etc/ssh/sshd_config.d/010-key-only.conf
sudo sshd -T | grep -E '^(passwordauthentication|kbdinteractiveauthentication) '
```

Prints `no` twice. It applies to the next login: keep this session open until a
second one, by key, has worked. A person who signs in with a password, as step 0 does,
is shut out from here on: their own key goes in first, or they use the screen.

A cloud provider's image can manage this file itself: on AWS, passwords are off
already, and its documentation names the setting to change before touching it.

## 5. Power, updates and login [admin]

### 5.1 Never sleep, start again by itself

```bash
for kv in "sleep 0" "disksleep 0" "displaysleep 0" "standby 0" "powernap 0" \
          "hibernatemode 0" "tcpkeepalive 1" "autorestart 1" "womp 1"; do
  sudo pmset -a $kv 2>/dev/null || echo "unsupported here: $kv"
done
pmset -g | grep -E '^ *(sleep|disksleep|standby|autorestart) '
```

Prints `0` for the first three. `autorestart` (start after a power failure) is
the setting of a physical Mac, or of a VM's host; an `unsupported` line for a key the model does not
have is fine. The `$kv` is unquoted on purpose, and only bash splits it, so run
this in `/bin/bash`, not zsh.

### 5.2 Updates download, and never install themselves

An update that restarts the machine kills the job that is running. The download stays
on, so a planned update (section 16) starts at once:

```bash
P=/Library/Preferences/com.apple.SoftwareUpdate
sudo defaults write $P AutomaticCheckEnabled -bool true
sudo defaults write $P AutomaticDownload -bool true
sudo defaults write $P AutomaticallyInstallMacOSUpdates -bool false
for k in AutomaticCheckEnabled AutomaticDownload AutomaticallyInstallMacOSUpdates; do
  echo "$k $(defaults read $P $k)"
done
```

Prints `1`, `1`, `0`. Security responses and system files are a switch of their own in
System Settings, General, Software Update, which this leaves as it is.

### 5.3 Apple's intermediate certificate

A job in a service does not fetch a missing intermediate certificate, though the
same job from an SSH session does. The symptom is `unable to build chain to
self-signed root`, then `errSecInternalComponent`. Download the Worldwide
Developer Relations certificate that the signing certificate chains through (G3
for current Apple Distribution certificates) from
<https://www.apple.com/certificateauthority/> and compare its SHA-256 with that
page:

```bash
shasum -a 256 AppleWWDRCAG3.cer
sudo security add-certificates -k /Library/Keychains/System.keychain AppleWWDRCAG3.cer
security find-certificate -a -Z /Library/Keychains/System.keychain | grep 'SHA-256'   # the same hash is listed
```

### 5.4 Automatic login for `<ci>`

At the screen: System Settings, Users & Groups, **Automatically log in as**
`<ci>`. By command, with the password read at a prompt:

```bash
fdesetup status                                          # FileVault is Off.
read -rs P && sudo sysadminctl -autologin set -userName <ci> -password "$P"; unset P
```

The password is in the arguments of `sudo` and `sysadminctl` while they run,
which only root and the same user can read. Changing `<ci>`'s password later
breaks automatic login until this step is run again.

**`SACSetAutoLoginPassword error:22`** means that this macOS refused the command (seen on
macOS 27.3.1). Then write the two places macOS reads itself. Save this as `autologin.sh`
and run `sudo /bin/bash autologin.sh <ci>`; the password is typed at its prompt, ASCII
characters only. Writing these two places is proven by a restart; this script around it is
UNPROVEN:

```bash
#!/bin/bash
# autologin.sh <user>: automatic login without sysadminctl. As root; reads the password from the terminal.
[ "$(id -u)" = 0 ] && id "${1:?user}" >/dev/null || exit 1
encode() { # the form macOS keeps it in: XOR with a fixed key, padded with zeros to a multiple of 12
  local key=(125 137 82 35 210 188 221 234 163 185 31) len=${#1} i=0 c n
  n=$(( (len / 12 + 1) * 12 ))
  while [ "$i" -lt "$n" ]; do
    c=0; [ "$i" -lt "$len" ] && c="$(printf '%d' "'${1:$i:1}")"
    printf "\\$(printf '%03o' $(( c ^ key[i % 11] )))"
    i=$((i + 1))
  done
}
IFS= read -rs -p "Password of $1: " P; echo
[ -n "$P" ] && dscl . -authonly "$1" "$P" || { echo "that is not the password of $1"; exit 1; }
( umask 077; encode "$P" > /etc/kcpassword ); P=
chown root:wheel /etc/kcpassword; chmod 600 /etc/kcpassword
defaults write /Library/Preferences/com.apple.loginwindow autoLoginUser "$1"
stat -f '%Su %Lp' /etc/kcpassword      # root 600
```

**Tell the person before the restart**: "I am restarting the Mac. Its screen will then show
`<ci>`'s desktop. Leave it logged in." A virtual machine answered again after about 10
seconds.

Restart, touch nothing, and check:

```bash
defaults read /Library/Preferences/com.apple.loginwindow autoLoginUser   # <ci>
stat -f %Su /dev/console                                                 # <ci>
sudo launchctl print gui/$(id -u <ci>) | head -1                         # its login session exists
ls ~<ci>/Library/Keychains/login.keychain-db                             # made by the first login; signing needs it
```

A first login can show setup questions on the screen. They do not stop the
session or its runners.

**Nobody logs `<ci>` out**: the session ends, and its runners with it. A person
who needs the screen uses fast user switching.

## 6. Xcode

**Order with section 7**: Xcode first when the person's download is ready. When it is not,
the build tools go first and lose no time. Installing Homebrew points `xcode-select` at the
command line tools, so after both, whichever came last, `xcode-select -p` must print
`<xcode-app>/Contents/Developer`.

### 6.1 Get the archive, with xcodes

The version the release lane pins. Apple gives the archive only to an Apple ID, so the
person signs in, once, for one download, and signs out. **The agent never asks for the
Apple ID, its password or the phone code, and never sees them.** No Apple Account stays
on the machine.

1. `[admin]` Install the tool, and check that it knows the version. Listing needs no
   sign-in:

   ```bash
   cd / && sudo -H -u <brew-owner> /opt/homebrew/bin/brew install xcodes
   /opt/homebrew/bin/xcodes list | grep '<version>'      # the version, with its build number
   ```

2. `[person]` In their own terminal, not through the agent. They use **their own account**
   on the Mac, the first one: xcodes keeps the password in that account's login keychain
   until the sign-out, and an account that has never logged in at the screen, as `<admin>`
   may not have, can lack one.

   > Please download Xcode with your Apple ID. Type it yourself; never send it to me. In
   > Terminal, one line at a time:
   >
   > 1. `ssh <your account>@<mac>`
   > 2. `security unlock-keychain ~/Library/Keychains/login.keychain-db`, with the password
   >    of that account.
   > 3. `/opt/homebrew/bin/xcodes download <version> --directory /Users/Shared`, with your
   >    Apple ID, its password and the code on your phone.
   > 4. `/opt/homebrew/bin/xcodes signout`, even if the download failed.
   >
   > Tell me when it is done.

   The first line is not needed in Terminal on that Mac itself. After step 4.2 a password
   no longer opens SSH: they type the lines at the screen, or
   their own key is on their account by then.

3. `[admin]` `ls -l /Users/Shared/*.xip` shows one archive. It belongs to the person, which
   does not matter: root reads it. That the sign-out worked, UNPROVEN, `<person>` being
   their account name:

   ```bash
   sudo -H -u <person> security find-generic-password -s com.robotsandpencils.xcodes 2>&1 | tail -1   # could not be found
   ```

   Whether xcodes also leaves a web session behind is not confirmed: its documentation
   says that `signout` clears the stored name and password.

Keep the archive somewhere else as well: a rebuild then needs no Apple ID.

**Only if xcodes does not work**: the person downloads the `.xip` from Apple's developer
site in a browser on another computer, such as the Mac that runs the VM, and copies it:
`scp ~/Downloads/<xip> <admin>@<address>:/Users/Shared/`, with the Mac's address on the
local network, where several gigabytes go faster than through the VPN.

### 6.2 Install [admin]

About 4 minutes on a virtual machine with 6 processors, the simulator runtime included.

Nothing is put in place before the archive is Apple's and holds the pinned build. The
checksum comes from a published list, such as <https://xcodereleases.com>; when only that
differs, the signature and the build number decide:

```bash
pkgutil --check-signature /Users/Shared/<xip> | head -3          # signed Apple Software
shasum /Users/Shared/<xip>                                       # the published SHA-1
sudo mkdir /Applications/.xcode-stage && cd /Applications/.xcode-stage && sudo xip --expand /Users/Shared/<xip>
/usr/libexec/PlistBuddy -c 'Print :ProductBuildVersion' Xcode.app/Contents/version.plist     # the pinned build
```

Then, under a name that carries the version:

```bash
sudo mv /Applications/.xcode-stage/Xcode.app <xcode-app> && cd / && sudo rmdir /Applications/.xcode-stage
sudo xcode-select -s <xcode-app>/Contents/Developer
sudo xcodebuild -license accept
sudo xcodebuild -runFirstLaunch
sudo DevToolsSecurity -enable
xcodebuild -downloadPlatform iOS                         # the simulator runtime
```

The simulator runtime needs no Apple ID. Without the license, first launch and
`DevToolsSecurity`, a job waits for a dialog nobody sees.

### 6.3 Check every file of it

`xcodebuild -version` can answer from an Xcode that has lost files. `codesign`
compares every file with Apple's signature:

```bash
codesign --verify --deep --strict --verbose=2 <xcode-app> > ~/xcode-verify.log 2>&1; echo "exit $?"   # minutes
grep -c 'file missing' ~/xcode-verify.log; tail -2 ~/xcode-verify.log
```

Prints `exit 0`, `0`, and `satisfies its Designated Requirement`. Anything else:
check the disk (step 3.1) before reinstalling Xcode.

Then, as each runner user, since first launch and permissions can differ:

```bash
xcodebuild -version && xcodebuild -checkFirstLaunchStatus; echo "exit $?"   # the pinned version, exit 0
git --version                                                               # Apple's git, which comes from Xcode
xcrun simctl list runtimes                                                  # the runtime, not "unavailable"
```

## 7. Build tools

**Homebrew belongs to `<brew-owner>`** `[admin]`: every `brew` command runs as that
account, `cd / && sudo -H -u <brew-owner> /opt/homebrew/bin/brew <command>`, and `<ci>`
only runs its tools. A job can then use a tool but not replace it. It is never owned by
`<ci>`. What only `<ci>`'s builds need and what writes to itself, such as the
Android SDK, goes in `<ci>`'s home, after the Homebrew tools: its installer needs Java, which
comes from there. Setting up `<ci>`'s own shell comes after both. Over SSH, `brew` is called by its full path,
`/opt/homebrew/bin/brew`.

- A tool whose exact version the release lane requires is pinned (`brew pin`),
  or the next `brew upgrade` breaks the release.
- Tools for `<test>` that must not come from Homebrew go in a directory of its
  own, first on its job PATH. What this repository's own macOS job expects there
  is in `CONTRIBUTING.md` section 9.

**A job sees no shell profile.** launchd reads none, so `<job-path>` names every
directory in full, ending in `/usr/bin:/bin:/usr/sbin:/sbin`. Check each tool as
the job will find it, `[ci]`, as the runner's user:

```bash
env -i HOME="$HOME" USER="$USER" LANG=en_US.UTF-8 PATH="<job-path>" /bin/bash -c '
  for t in git node xcodebuild <tool>; do printf "%s: " "$t"; command -v "$t" || echo MISSING; done'
```

Then run each one's version command the same way and compare it with the pin.
CocoaPods, for one, fails without a UTF-8 `LANG`.

## 8. The runner's files and its job hook [ci]

### 8.1 Files

Once per runner, as its user. Version and SHA-256 are on the release page of
`actions/runner`; nothing is unpacked before they match:

```bash
mkdir ~/<runner-dir> && cd ~/<runner-dir> &&
  curl -fsSL -o runner.tar.gz https://github.com/actions/runner/releases/download/v<version>/actions-runner-osx-arm64-<version>.tar.gz &&
  echo "<sha256>  runner.tar.gz" | shasum -a 256 -c && tar xzf runner.tar.gz && rm runner.tar.gz
```

Prints `runner.tar.gz: OK`.

### 8.2 The hook (UNPROVEN in this form)

A longer hook with the same rules has worked in real jobs in the login session of a macOS
virtual machine, at their start and end. This shorter one has passed its trial only on
Linux, with stand-ins for `security` and `pgrep`.

It runs before and after every job, as the runner's user. It removes signing
material and the job's workspace and keeps the caches that make builds fast
(DerivedData, package caches, `_work/_tool`). Save it as
`~/<runner-dir>/hooks/clean.sh`, mode 755.

**The hook never opens `~/Downloads`, `~/Desktop` or `~/Documents`, and never searches the
whole home folder.** In the login session macOS asks for permission to open those three, in
a dialog nobody sees, and the job hangs in `Set up runner` until someone clicks. Over SSH it
does not ask. The hook below opens none of them; keep it so when you add to it:

```bash
#!/bin/bash
# Job hook, before and after every job: remove signing material and the job's workspace.
set -u
log() { echo "clean: $*"; }
[ "$(id -u)" != 0 ] || { log "refusing to run as root"; exit 1; }
H="$(cd ~ && pwd -P)"
LOGIN="$H/Library/Keychains/login.keychain-db"

# Keychains and profiles are shared by every runner of this user, so they are touched only when no
# other job runs. -a is required: without it macOS pgrep leaves out its own ancestors, and this hook's
# own Runner.Worker is one, so one other running job would count as none.
workers=$(pgrep -a -u "$(id -u)" -x Runner.Worker | wc -l | tr -d ' ')
if [ "$workers" -gt 1 ]; then
  log "keychains and profiles left alone: another job is running"
else
  # Every keychain on the search list and beside the login keychain, except the login one; none outside this home.
  { security list-keychains -d user 2>/dev/null | sed -e 's/^[[:space:]]*"//' -e 's/"[[:space:]]*$//'
    find "$H/Library/Keychains" -maxdepth 1 -type f \( -name '*.keychain' -o -name '*.keychain-db' \) \
      ! -name metadata.keychain-db 2>/dev/null
  } | sort -u | while IFS= read -r k; do
    case "$k" in
      "$LOGIN"|*/../*) ;;
      "$H"/?*) security delete-keychain "$k" 2>/dev/null && log "deleted keychain $k" ;;
    esac
  done
  if [ -f "$LOGIN" ]; then
    security list-keychains -d user -s "$LOGIN"
    security default-keychain -d user -s "$LOGIN"
  fi
  find "$H/Library/MobileDevice/Provisioning Profiles" "$H/Library/Developer/Xcode/UserData/Provisioning Profiles" \
    -maxdepth 1 -type f \( -name '*.mobileprovision' -o -name '*.provisionprofile' \) -print -delete 2>/dev/null
fi

# Xcode archives, about 2 GB per iOS build, are removed by nothing else.
find "$H/Library/Developer/Xcode/Archives" -mindepth 2 -maxdepth 2 -name '*.xcarchive' -mtime +0 \
  -exec rm -rf {} + 2>/dev/null

# The workspace, only when it lies strictly inside this runner's own work directory.
ws="${GITHUB_WORKSPACE:-}"; rw="${RUNNER_WORKSPACE:-}"
if [ -n "$ws" ] && [ -n "$rw" ] && [ -d "$ws" ]; then
  ws="$(cd "$ws" && pwd -P)"; rw="$(cd "$rw" && pwd -P)"
  case "$ws" in
    "$H"/*/_work/*)
      case "$ws" in
        "$rw"/?*) chmod -R u+w "$ws" 2>/dev/null
                  find "$ws" -mindepth 1 -maxdepth 1 -exec rm -rf {} + 2>/dev/null
                  log "emptied $ws" ;;
        *) log "$ws is not inside $rw: not touched" ;;
      esac ;;
    *) log "$ws is not under a runner's _work: not touched" ;;
  esac
fi
exit 0
```

A hook that exits non-zero before a job fails that job. GitHub sets no time
limit on a hook.

**The hook's trial** (UNPROVEN in this form), before any runner is started. Two things make
it real:

- **It runs in `<ci>`'s login session, started by launchd, never over SSH**: only there does
  macOS ask for permission, as it does in a job.
- **It has the shape of a job**: a process named `Runner.Worker` that is an ANCESTOR of the
  hook, and another beside it. A hook started from a plain shell never meets the `pgrep`
  trap. The keychain half must be skipped while the other one runs, and must run after it.

It deletes keychains and profiles, so it runs only on an idle machine.

1. `[ci]`, as `<ci>`: the stand-in.

   ```bash
   mkdir -p ~/hooktest && cd ~/hooktest
   printf '%s\n' '#include <stdlib.h>' '#include <unistd.h>' \
     'int main(int c, char **v) { if (c > 1) return system(v[1]) != 0; sleep(30); return 0; }' |
     cc -x c -o Runner.Worker -
   ```

   And the script, saved as `~/hooktest/trial.sh`:

   ```bash
   cd ~/hooktest || exit 1
   K="$HOME/Library/Keychains/hooktest.keychain-db"
   H="/bin/bash $HOME/<runner-dir>/hooks/clean.sh"
   security create-keychain -p hooktest "$K"
   ./Runner.Worker & other=$!
   sleep 1
   ./Runner.Worker "$H"; [ -e "$K" ] && echo "1 ok: left alone" || echo "1 WRONG: deleted beside another job"
   kill "$other"; wait "$other" 2>/dev/null
   ./Runner.Worker "$H"; [ -e "$K" ] && echo "2 WRONG: still there" || echo "2 ok: deleted"
   echo "trial ended"
   ```

2. `[ci]` `~/hooktest/trial.plist`, with `<home>` written in full:

   ```xml
   <?xml version="1.0" encoding="UTF-8"?>
   <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
   <plist version="1.0">
   <dict>
     <key>Label</key>             <string>hooktest</string>
     <key>ProgramArguments</key>  <array><string>/bin/bash</string><string><home>/hooktest/trial.sh</string></array>
     <key>RunAtLoad</key>         <true/>
     <key>StandardOutPath</key>   <string><home>/hooktest/trial.log</string>
     <key>StandardErrorPath</key> <string><home>/hooktest/trial.log</string>
   </dict>
   </plist>
   ```

3. `[admin]` Start it in the session, wait up to a minute, and read it:

   ```bash
   U=$(id -u <ci>); L=~<ci>/hooktest/trial.log
   sudo launchctl bootstrap gui/$U ~<ci>/hooktest/trial.plist
   for i in $(seq 1 60); do sudo grep -q 'trial ended' "$L" && break; sleep 1; done
   sudo cat "$L"; sudo launchctl bootout gui/$U/hooktest
   ```

   Prints `1 ok`, `2 ok` and `trial ended`. No `trial ended` means that the hook hangs:
   section 18, "hangs in `Set up runner`".

4. `[ci]` `rm -rf ~/hooktest`.

`<test>` has no login session, and neither do its jobs: for its hook, `/bin/bash
~/hooktest/trial.sh` over SSH takes the place of items 2 and 3.

## 9. Prove the machine before GitHub knows it (items 4 and 5 UNPROVEN)

Nothing is registered yet, so no job can arrive while this runs. On a virtual machine
with 6 processors, item 1 took about a minute, the restart less than one, and reading
everything back about a minute and a half:

1. `[admin]` **File record**: a checksum of every installed file, which the file check
   compares later. Xcode is not in the list: `codesign` covers it. A
   directory that does not exist here is left out, and one that matters, such as the
   Android SDK, is added:

   ```bash
   sudo sh -c 'find -H /opt/homebrew/Cellar /Library/Developer/CommandLineTools /Users/<ci>/<runner-dir> -type f \
     ! -name "*.pyc" ! -path "*/_diag/*" -print0 | xargs -0 shasum -a 256 > /var/db/ci-tools.sha256'
   wc -l /var/db/ci-tools.sha256
   ```

2. `[admin]` **Restart** with nobody at the screen, then step 5.4's check.
3. `[admin]` **Read everything back**: the disk (step 3.1), the canary (step 3.2),
   Xcode (step 6.3), and the **file check**:
   `sudo purge; sudo shasum -a 256 -c --quiet /var/db/ci-tools.sha256 && echo unchanged`.
4. `[ci]`, as `<ci>`: **a real build.** Clone the project, install its dependencies
   and build it for the simulator, unsigned. An install can lose a file and still
   report success, and the package manager's own check (`npm cache verify`) then
   stays clean, because it judges the cache and not the installed copy. Only a
   compile meets the missing file.
5. `[ci]`, as `<test>`: the test suite its runner will run, with `<job-path>`.
6. The hook's trial (step 8.2), and, `[ci]`, one simulator started as `<ci>`:
   `xcrun simctl boot <device> && xcrun simctl bootstatus <device>`, then `shutdown`. Its
   first start took about half a minute.

Any failure stops here. A file lost between items 1 and 3 is the disk: section 17.

## 10. The rebuild point (UNPROVEN on AWS)

Now, and not later: a copy made after registration holds the runners'
credentials, and starting it beside the original puts one runner on two machines.
By the answer to question 1:

- **VM**: `[admin]` `sudo shutdown -h now`, then to the person: "The VM is off. Please
  clone it in UTM, leave the copy off, and start the original. Tell me when it is on." The
  two never run together: to the VPN and to GitHub they are one machine.
- **AWS**: create an AMI of the instance, private to the account.
- **Physical, MacStadium, Scaleway**: no such copy (sections 0.4 and 0.6). Keep the
  Xcode archive and this machine's scripts somewhere else.

The copy holds `<ci>`'s login password, so it is not shared. After the original is
back: item 3 of section 9 again.

## 11. Register, on hold

### 11.1 Look at what GitHub has [operator]

```bash
gh api repos/<owner>/<repo>/actions/runners --jq '.runners[] | "\(.id) \(.name) \(.status) \([.labels[].name] | join(","))"'
```

A machine that no longer exists is listed `offline`: `--replace` below takes over its
name, and `gh api -X DELETE repos/<owner>/<repo>/actions/runners/<id>` removes the
rest. A name that is `online` is running somewhere: find that machine first.

**The hold works only if every macOS job names a custom label.** GitHub gives each
runner `self-hosted`, `macOS` and its architecture, so a job with
`runs-on: self-hosted`, or with only those three, is taken by a runner on hold too.
Read each workflow's `runs-on`; where one is like that, the runner stays stopped
until section 13.

### 11.2 Register each runner [operator]

The token goes from GitHub straight into the command's environment on the Mac:
never on a command line, never in a file. It is valid for one hour; take a fresh
one per runner.

```bash
gh api -X POST repos/<owner>/<repo>/actions/runners/registration-token --jq .token |
  ssh <runner-user>@<mac> 'cd ~/<runner-dir> && IFS= read -r T && [ -n "$T" ] &&
    ACTIONS_RUNNER_INPUT_TOKEN="$T" ./config.sh --unattended --url https://github.com/<owner>/<repo> \
      --name <runner> --labels <hold-label> --work _work --replace'
```

Prints `Runner successfully added`, or `Successfully replaced the runner` where the
name was taken, then `Settings Saved.` Check, with step 11.1's command: the runner is
listed with `<hold-label>` and without `<label>`.

### 11.3 The job's environment [ci]

`config.sh` rewrites `.path` and `.env`, so this comes after every registration
and before the start. The runner reads both only when it starts:

```bash
cd ~/<runner-dir>
printf '%s\n' "<job-path>" > .path
printf '%s\n' "PATH=<job-path>" "LANG=en_US.UTF-8" \
  "ACTIONS_RUNNER_HOOK_JOB_STARTED=$PWD/hooks/clean.sh" \
  "ACTIONS_RUNNER_HOOK_JOB_COMPLETED=$PWD/hooks/clean.sh" > .env
chmod 600 .env; cat .path .env
```

Add what the builds need, such as `JAVA_HOME` and `ANDROID_HOME`.

## 12. Start them, still on hold

**A property list goes into its launchd directory at this step and not
before**: with `RunAtLoad`, it starts the runner at the next login or restart.

### 12.1 App-build runners: LaunchAgents of `<ci>`

`[ci]`, as `<ci>`: write `~/Library/LaunchAgents/<service>.plist`, mode 644:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>                  <string><service></string>
  <key>LimitLoadToSessionType</key> <string>Aqua</string>
  <key>ProgramArguments</key>       <array><string><home>/<runner-dir>/run.sh</string></array>
  <key>WorkingDirectory</key>       <string><home>/<runner-dir></string>
  <key>RunAtLoad</key>              <true/>
  <key>KeepAlive</key>              <true/>
  <key>ProcessType</key>            <string>Interactive</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>LANG</key>   <string>en_US.UTF-8</string>
    <key>LC_ALL</key> <string>en_US.UTF-8</string>
    <key>PATH</key>   <string><job-path></string>
  </dict>
  <key>StandardOutPath</key>        <string><home>/<runner-dir>/service.log</string>
  <key>StandardErrorPath</key>      <string><home>/<runner-dir>/service.log</string>
</dict>
</plist>
```

`<home>` is the user's home directory, written in full: launchd expands neither
`~` nor `$HOME`. `KeepAlive` restarts the runner when it exits, its own updates
included. GitHub's documentation asks a customized service to start `runsvc.sh`
instead of `run.sh`; the form proven here is `run.sh`.

`[admin]`:

```bash
A=~<ci>/Library/LaunchAgents/<service>.plist; U=$(id -u <ci>)
plutil -lint "$A" && sudo launchctl bootstrap gui/$U "$A"
sudo launchctl print gui/$U/<service> | grep -E '^[[:space:]]*(state|pid) ='      # state = running
```

`bootstrap` failing with 125 means `<ci>` is not logged in (step 5.4).

### 12.2 Test runners: LaunchDaemons as `<test>` [admin]

The same file, with these differences, at `/Library/LaunchDaemons/<service>.plist`:

- no `LimitLoadToSessionType`; add `UserName` `<test>`, `GroupName` `staff`, and
  `SessionCreate` true, without which a keychain that a job creates is invisible
  to `codesign`;
- its environment also names `HOME`, `USER`, `LOGNAME` and `TMPDIR`. The value of
  `TMPDIR` is different for every user on every machine, so it is read here and
  never copied from another: `sudo -u <test> getconf DARWIN_USER_TEMP_DIR`.

The file is owned by `root:wheel`, mode 644: whoever can write it can change
`UserName` to root.

```bash
D=/Library/LaunchDaemons/<service>.plist
sudo chown root:wheel "$D" && sudo chmod 644 "$D" && plutil -lint "$D" && sudo launchctl bootstrap system "$D"
sudo launchctl print system/<service> | grep -E '^[[:space:]]*(state|username) ='  # running, <test>
```

### 12.3 They come back by themselves

`Listening for Jobs` in each `service.log` is the proof that a runner is ready; the
status on GitHub lags. Restart with nobody at the screen, then look again: every log has a
new `Listening for Jobs`, and step 11.1's command lists every runner `online`, with
`<hold-label>`. After a restart GitHub can go on showing the status from before it, then
`offline` for up to about three minutes: ask again until every runner reads `online`, and
only then go to section 13.

## 13. Open the runners [operator]

**First, what is waiting.** Everything on this list that names `<label>` starts within
seconds of the next command:

```bash
for s in queued pending in_progress; do
  gh api "repos/<owner>/<repo>/actions/runs?status=$s" --jq '.workflow_runs[] | "\(.status) \(.id) \(.name) \(.head_branch) \(.created_at)"'
done
```

Show the list to the person who owns the releases. A run that must not start now is
cancelled first (`gh run cancel <run-id> -R <owner>/<repo>`).

**Then wait until the status check of step 12.3 passes**, read fresh and not from before
the restart. `offline` for longer than five minutes is a fault: read that runner's
`service.log`. Then, one runner at a time:

```bash
gh api -X POST repos/<owner>/<repo>/actions/runners/<id>/labels -f 'labels[]=<label>' --jq '[.labels[].name]'
gh api -X DELETE repos/<owner>/<repo>/actions/runners/<id>/labels/<hold-label> --jq '[.labels[].name]'
```

The last line lists `<label>` and no `<hold-label>`.

## 14. The last proof: a signed build with a neighbour

1. A job that only prints: `id -un` is the runner's user, `sudo -n true` fails,
   `xcodebuild -version` is the pinned one, and on an app-build runner
   `launchctl managername` prints `Aqua`.
2. A signed app build on one runner **while a short job starts and ends on
   another** runner of `<ci>`. The build succeeds, and the short job's log has the
   hook's line `keychains and profiles left alone`. If no short job fell inside the
   build, it proved nothing: again. A build that runs alone never meets this case. The
   app build's own first hook run cleans up, because no other job runs yet. A first
   signed iPhone build, with empty caches, took 12 and a half minutes on 6 processors.
3. The test job on `<test>`'s runner.

**What the runners of one user share**: the keychain search list, installed
profiles, simulators and package caches. The hook covers the first two. Two
CocoaPods installs at once can collide in its cache with `Errno::ENOENT` on a
`.lock` file: run the job again, and never clear the cache while another job
runs. Nobody makes a signed build by hand as `<ci>` while a runner is on: each
would remove the other's profile.

## 15. Stop, restart, remove

| To | Command |
|---|---|
| see whether a job runs | `sudo pgrep -a -u <runner-user> -x Runner.Worker` prints nothing when idle |
| stop an app-build runner | `sudo launchctl bootout gui/$(id -u <ci>)/<service>` |
| stop a test runner | `sudo launchctl bootout system/<service>` |
| start either | the `launchctl bootstrap` line of section 12 |
| restart after a change to `.env` or `.path` | `sudo launchctl kickstart -k <domain>/<service>`, while idle |
| remove one for good | stop it, delete its property list, then on GitHub `gh api -X DELETE repos/<owner>/<repo>/actions/runners/<id>` |

A stopped runner whose property list is still in place starts again at the next
restart. After a runner died without signing off, GitHub refuses its new session
for about two minutes (`A session for this runner already exists`); it connects
by itself.

To update the whole Mac and restart it, use `/update-stack`: it drains the runners
first, and gives them their labels back once the Mac is proven.

## 16. Upkeep

- **The runner updates itself.** GitHub stops sending jobs to a version that is
  too old, so its updates stay on.
- **macOS, Xcode and pinned tools change on purpose**, with the runners stopped:
  update, then section 9 again, then start. A copy made now holds the runners'
  credentials: keep it switched off, and never run it beside the original.
- **`/update-stack` differs**: it updates macOS and the Homebrew tools it does not hold
  with the runners drained, not stopped, and its own `proof` commands stand for
  section 9. Afterwards take the file record again (section 9, item 1), or the next
  file check reads every upgraded tool as a damaged file.
- **Weekly, while idle**: the disk (step 3.1), the canary, Xcode (step 6.3) and
  the file check (section 9), and the free space. The runner updates its own
  folder: a difference there, and only there, is that update.
- **Shut down through macOS.** Stopping a VM from the hypervisor's window, or
  quitting the hypervisor, can be the abrupt stop of section 17.
- **Trust**: any workflow of the repository runs code as `<runner-user>`. Never
  attach this machine to a public repository whose fork runs start without
  approval.

## 17. After the machine or its host stopped abruptly

A power cut, a crash of the host, a forced quit of the hypervisor or a provider's hard
reboot can damage the disk **while everything still seems to run**: SSH answers, the
runners list, jobs start. The damage appears later and elsewhere. A source file
reads as binary garbage in one build and not in the next, a header is missing
after an install that reported no error, or Xcode's `git` stops working.

1. **Stop the runners first** (section 15). A build made on a damaged disk may be
   wrong without failing: treat what was built since the stop as suspect.
2. **Verify, in this order**: what lies under the disk (sections 0.4 to 0.6: a VM's
   host, a provider's volume), then on the Mac the disk (step 3.1), the canary (step
   3.2), Xcode (step 6.3) and the file check (section 9).
3. **Everything passes**: start the runners.
4. **Anything fails: rebuild, do not repair.**

Why not repair: on a machine whose `diskutil verifyVolume` read `Object map is
invalid`, First Aid ended the hangs and brought no file back. `codesign` then
listed 158 files missing from Xcode, while `npm cache verify` was clean. No tool
lists every file such a disk has lost, so reinstalling what is known to be broken
leaves the rest. Measured 2026-12-22 on a macOS 27.2.1 virtual machine.

To rebuild, by the answer to question 1: a VM from its clone or as a new VM, once the
host's disk passes; an AWS instance from its image; a physical Mac, MacStadium or
Scaleway by erasing or reinstalling. A restored copy passes item 2 before anything
else, then goes on from section 11; an erased machine starts at section 0. Copy from
the damaged disk only what exists nowhere else, and check each file by its content.
Never start the old machine again with its runners in place.

## 18. Troubleshooting

| Symptom | Meaning |
|---|---|
| `is not in the sudoers file` during step 0 | the account is Standard (section 0.2) |
| the machine is listed as `<name>-1` | an old VPN entry holds the name (section 0.7) |
| `Trace/BPT trap: 5` in a nested `xcodebuild` | an app build is running as a LaunchDaemon (section 1) |
| `bootstrap` fails with 125 | the user has no login session (step 5.4) |
| the app-build runners stay offline after a restart, the others return | automatic login failed: FileVault on, or `<ci>`'s password changed (step 5.4) |
| every runner is offline, and SSH fails | the host slept, or the VM did not start with it (section 0.5), or the VPN is a menu-bar app (`vpn.md`); in the cloud, the machine was shut down (section 0.6) |
| `No signing certificate found` or `No profile` in the middle of a build | another job's hook removed them: `pgrep` without `-a` (step 8.2), or a signed build by hand as `<ci>` |
| the same, in a daemon, though the import succeeded | `SessionCreate` is missing (step 12.2) |
| `errSecInternalComponent` after `unable to build chain` | the intermediate certificate (step 5.3) |
| a tool is not found, or is the system's old one | `.path` was rewritten by a registration (step 11.3), or the property list has another PATH |
| a job hangs on a developer tool | a dialog nobody sees: the license, first launch or `DevToolsSecurity` (step 6.2) |
| a job hangs in `Set up runner` | the job hook waits. `sudo pgrep -a -u <ci> -x find` names its child process, and `sudo sample <pid> 3` shows where it stands. A `find` in `open()` on `~/Downloads`, `~/Desktop` or `~/Documents` waits for a permission dialog on the screen: take that folder out of the hook (step 8.2) |
| a job fails in `Set up runner` | the hook exited non-zero: its output is in the job's log |
| a missing header, a corrupt source file, or a failure that moves between runs | the disk, before anything else (section 17) |
| a runner is `online` and takes no job | it is still on hold: `<hold-label>` instead of `<label>` (section 13) |
| `ENOSPC` | Xcode archives, simulators and DerivedData in `<ci>`'s home |

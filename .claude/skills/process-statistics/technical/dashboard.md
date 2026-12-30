# The page of the statistics

For an install that wants to see its statistics in a browser: tasks, lines, tokens, hours of agents, tests, waiting
for people, quality and the machines, over any span of dates, with the tickets behind every number and the
history of each ticket. **An install without a page needs nothing of this.**

`dashboard.py` serves it from inside the container of the MySQL server (`technical/database-container.md`), and
`database_container.py page` puts it there. It only reads.

```bash
SERVER="${CLAUDE_SKILL_DIR}/database_container.py"
python3 "$SERVER" page              # make it, repair it, bring a new version in, or do nothing
python3 "$SERVER" check             # the server and the page
python3 "$SERVER" page --remove     # take it away; the server and the numbers stay
```

## 1. How a number reaches the browser

```
hourly backup  ->  <the id>.page/statistics.sqlite3  ->  dashboard.py in the container  ->  dashboard.sock  ->  Tailscale  ->  browser
                   (a folder of the host)                (reads it whole, adds up)          (on the host)
```

- **The page reads the file of the last backup, never the database.** So its numbers are up to an hour old, and it says
  so when none have come for two hours. Whoever took the page over could change nothing and could not even ask MySQL.
- **Nothing is added up beforehand.** The server reads all rows once into its memory, day by day, and answers every span and
  every filter from there. A new file is read beside the old numbers, which go on answering until it is done.
- **One year of a busy install** (5,000 test runs a day, 110,000 folders, a file of 750 MB) is read in about two minutes, and a month
  in ten seconds. A year takes 220 MB of the page's 400, and 340 MB while a new file is read beside it. An install that records much
  more needs a higher `MemoryMax`, which stands in `database_container.py`. Up to thirty days are answered in a quarter of a second, the
  year in a second and a half.

## 2. Setting it up

It needs the container (`setup` in `technical/database-container.md`), the hourly backup and the hourly copy
(`installation/INSTRUCTION.md`, sections 5 and 7) and the block `page` of `config.json`. An install that keeps its
numbers in SQLite can have a page too: the container then holds an empty MySQL server beside it.

```bash
python3 "$SERVER" page                                                          # as the user the agents run as
python3 "${CLAUDE_SKILL_DIR}/process_statistics.py" page-settings --give
python3 "${CLAUDE_SKILL_DIR}/process_statistics.py" backup
python3 "$SERVER" check
curl --silent --unix-socket <the folder of the container>/dashboard.sock http://page/health
```

The last line has to say `"state": "there"` and `"network": false`. `loading` means that it is still reading.

**The way in, once, by whoever owns the machine,** because it changes a setting of the machine and lets people in. Tailscale
brings the page to the devices of its network and to nobody else, with a certificate, on a port of its own:

```bash
tailscale serve --bg --https=8444 unix:<the folder of the container>/dashboard.sock      # prints the address of the page
tailscale serve --https=8444 off                                                         # closes it at once
```

Take a port that `tailscale serve status` doesn't show, and never `tailscale funnel`, which would open it to the internet.

**Or a Tailscale of the container's own.** Then the page has a name of its own in the network, the port every browser takes
by itself, and nothing to do with what the host brings out. Install Tailscale in the container from its own package source
(its page for this Ubuntu release says how), then:

```bash
incus exec <the container> -- tailscale up --accept-dns=false </dev/null            # prints a link: whoever owns the network opens it
incus exec <the container> -- tailscale serve --bg unix:/run/statistics-page/page.sock </dev/null      # prints the address of the page
incus exec <the container> -- tailscale serve --https=443 off </dev/null                # closes it at once
```

- `check` knows such a Tailscale: it may listen in its own network. Everything it brings out
  beside the page is a finding, and so is a way in from the internet. Give it no `--ssh` and no routes, because `check` can't see those.
- Its updates come with the nightly ones. In a night in which its package source doesn't answer, nothing is updated at
  all, the database's server included, and `check` says so after 14 days.
- `setup` doesn't make it. A container that was made anew has none, so do these steps again, and take the old one out of the network by hand.

**Who may open it** stands in `page.may_open` of `config.json`: each person by the name Tailscale knows him by, with the
address of each of his devices. `page-settings --give` brings a change to the page, and it counts from the next click
on. Somebody on the list whose device isn't sees the address to pass on.

**A logo and a font of its own** go into the folder `look/` beside the two files, as `.svg` and `.woff2`, with a `look.css` that
uses them (`/look/<file>`). They are readable for everybody who may open the page. What that file can set:

```css
@font-face { font-family: Own; src: url(/look/own.woff2) format("woff2"); font-weight: 100 900 }
:root { --f: Own, system-ui, sans-serif }
.brand .logo { display: block; width: 28px; height: 28px; background: url(/look/logo.svg) center / contain no-repeat }
```

## 3. What it answers

| Address, after the first `/` | What |
|---|---|
| nothing, `page.css`, `page.js`, `look/<file>` | the page |
| `start` | the names of agents, versions and tickets, the time zone, the first day of each kind of number |
| `numbers?from=&to=` | every number of the page for these days and for as many days before. `agent`, `version` and `ticket` filter, each as often as needed |
| `behind?number=&part=&from=&to=` | the rows behind one number |
| `ticket?code=` | one ticket with its history. The only answer that holds a person's own words |
| `machines?from=&to=&points=` | the looks at each machine |
| `health` | for the host alone; refused as soon as a request comes through Tailscale |

**Every answer but the last has `page_mark`**, a mark made of the page's three files. The page knows its own. When another one comes, the tab is from before
an upgrade: it loads itself again, once for each new mark, with the days and filters it had. Where that didn't help it says so.

**Three parts of `numbers` go beyond a single number:**

- `in_progress`: every ticket with recorded work that isn't merged, finished or dropped, at the moment of the copy and whatever days are chosen. Each row
  has the fields of the same name in `ticket`: the last step (`step`), when anything of it was last recorded (`last_at`), whether the first
  thing recorded is its start (`start_recorded`), the other tickets that share a folder with it (`together_with`) and the lines on its branch at the last step
  (`size.branch_lines`), `now`, its status at this moment, and `waits_for`, the tickets it waits for. `questions_since` says since when questions are recorded, and `not_worked_out` how many tickets are
  missing because of a broken row.
- `hours`: what the hours of all tickets went into. It only adds up other numbers of the same answer. `waiting_others` and `running_others` are the
  test runs of the kind `other` by the install's own names for them.
- `in_flight`: what each ticket and each errand was doing at up to 2,880 moments of the chosen days, `every` so many minutes. A task has `begins`, the first moment
  at which it is there, `pieces`, pairs of a status and a count of moments, which go on from there, and `waits_for`, `[code, from, to ...]` in moments for each ticket it waited for. The statuses are those of a ticket's `history`. The last
  moment is that of the copy where the days reach it, and then the tickets are those of `in_progress`. An errand is recorded work without a ticket: everything
  in one folder, everything a helper did who worked in none, or what an agent did itself and recorded with two commands, whose minutes are `TAKEN`. The answer
  holds its agent, its times, a key made of the minute it began in, and `line`, which its agent wrote for this page and which `checked_line()` has let through, here once more.
  Folders, commands and questions are words somebody wrote for something else, so none of them is there. `no_end_recorded` marks an errand
  that its agent never ended: it is there for `ERRAND_HOURS` and counts none.

**A ticket on which nothing happens says why**, by the first of these that is true: an agent recorded that it waits for another ticket, and neither of the two is
finished (`ANOTHER`); its status in the tracker is one of `page.waiting_for_a_tester` (`TESTER`; the copy keeps every change it finds, so this can begin up to an hour late, and
before a ticket's first row nobody knows it); its code is accepted, it isn't merged, and nothing else of it is open in any of its folders
(`UPDATE`); no step of it is recorded yet (`NO_STEP`); everything else waits for an agent (`AGENT`). The six sums of these minutes and of `IDLE`, which is left for
errands, are what "idle" was. `working` in `in_progress` and in `in_flight` says on which tickets and errands each agent of the settings was: whose folder a helper worked in
or a test ran in, whose helper worked in no folder, and who had taken an errand itself, at that minute. It is made before anything is filtered, so that no choice of days, versions or tickets makes an agent look free. It says nothing about what
else an agent does itself: nobody records that.

`dashboard_numbers.py` says at each number what counts. From 60 days on, a bar stands for a week. A day counts for a number only when
it was recorded whole, and what nobody recorded is `null` and never 0.

## 4. What keeps it closed

| Against | What |
|---|---|
| a stranger in the network | the name and the address of the device, both written by Tailscale, which throws away what a browser wrote there; each has to come exactly once and be on the list |
| another program on the host | the socket has mode 600 in a folder of mode 700, so nobody else can write these two lines |
| another website in the same browser | only a request of the page itself is answered (`Sec-Fetch-Site`) |
| words from a ticket that are a program | every text is escaped, the browser runs only the page's own file, and it refuses any other way into the page (Trusted Types) |
| somebody who took the server over | no network at all, no way to MySQL's socket or files, also after MySQL has started again, no folder to write into but the one of its socket, which is in its own memory, 400 MB, 16 tasks and a fifth of the usual share of the CPU; and `check` takes from the page only a time, one of four words and a yes or no |
| curiosity | the log holds the time, the address without its parameters, the answer's number and the reason of a refusal; no name, no ticket, no text |

**Tried on a real container**, by a program that ran as the page's own user inside the page's own unit, and beside it once more without
that unit, where most of it worked. Inside it could write into no folder but its socket's, and 600 MB there ended only the page. It could
open no connection, reach neither MySQL's socket nor its files, start no 17th task, and read nothing of another process. A page that is
killed is back within ten seconds, and it starts anew after the nightly updates also when their own check fails. A stop leaves both
socket files on the host; the container starts over them in 2 s. It also starts without the page's folder: then `check` says that the
page doesn't see it, and once the folder is back, `page` shows it to the page again.

## 5. When something is wrong

| What | Do |
|---|---|
| `check` says ``run `page` `` | that repairs it |
| "These numbers are from ..." on the page | the backup or the copy has stopped: `installation/check` says which |
| "This page isn't open for you on this device." | add the address it shows to `page.may_open`, then `page-settings --give` |
| the browser says 502 | the page doesn't run: `python3 "$SERVER" check` |
| anything else | `incus exec <the container> -- journalctl -u statistics-page -n 40 </dev/null` |

**After an upgrade of the fleet** `check` says that the page's program is another one. Run `backup` and `page-settings --give` of
`process_statistics.py` first and then `page`, because a new program refuses numbers or settings that lack something it needs. `setup`
does the same as `page`, where there is one.

**In an unprivileged Incus container the image takes walls away.** Its `/run/systemd/system/service.d/zzz-lxc-service.conf` switches
`NoNewPrivileges`, `PrivateNetwork` and four more off for every service, and nothing says so. Of all such files the last by its name
counts, so these stand in `zzzz-statistics-page.conf`. `check` asks systemd what holds, not what a file says.

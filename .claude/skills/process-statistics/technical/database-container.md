# A MySQL server for the statistics, in a container

For an install that wants MySQL instead of a SQLite file. **An install that keeps SQLite needs
nothing of this page.** `database_container.py`, beside `SKILL.md`, sets up one Incus container with
a MySQL server, checks it and takes it away again. It never touches the data:
`process_statistics.py` makes, copies and moves the databases, whichever server they are in.

```bash
SERVER="${CLAUDE_SKILL_DIR}/database_container.py"
python3 "$SERVER" setup       # make it, repair it, or do nothing when all is well
python3 "$SERVER" check       # changes nothing
python3 "$SERVER" remove
```

The same container can also serve a page that shows the statistics in a browser: `page` puts it there and `page --remove`
takes it away (`technical/dashboard.md`). It has no way to the server beside it.

Each takes `--name` (the container, `fleet-statistics-db`) and `--folder` (what the host keeps of
it, `process-statistics/mysql` in the claims directory). A container knows the folder it was made
with: later runs need no `--folder`, and another one is refused. Exit codes: `0` done, `1` a
finding, `2` refused and nothing changed, `3` no verdict or a fault of the machine.

## 1. What it needs

- **A Linux host with Incus**, set up as in section 3.1 of `ci-container.md` of `machine-setup`: a
  storage pool and a bridge that reaches the internet. Whoever may use `incus` is root on the host,
  so `setup` and `remove` are an administrator's commands, and so is `check`.
- **One user for all of it.** The socket belongs to the user that ran `setup`, and only that user
  gets in: the one the agents run as.
- **The package `python3-pymysql`** on the host, for `check` and for `process_statistics.py`.
- 1 GiB of memory at most and 1.2 GB of disk to begin with. 290 MB of the memory are in use after a
  start and 360 MB after some work; the rest fills with file cache, which the kernel takes back
  (measured 2026-12-29).

## 2. What it makes

| | What | Why |
|---|---|---|
| the system | Ubuntu 26.04 with MySQL 8.4 from Ubuntu's own packages | security updates come from Ubuntu until 2031 |
| the container | unprivileged, with a uid range of its own, and `security.nesting=true` | without nesting, systemd 259 hangs in this image and the network never comes up (measured 2026-12-29) |
| its limits | 1 GiB of memory without swap, one CPU as a share of time, 500 tasks | a ceiling, not a reservation |
| the way in | a Unix socket that Incus carries to the host: `mysql.sock`, mode 600, in a folder of mode 700 | who may open the file may use the numbers, as with a SQLite file |
| the network | the server opens no TCP port | the container has an address, for its updates, and nobody finds anything there |
| the account | `process_statistics`, every right on databases named `process_statistics...`, none elsewhere | no password: the server knows it by the operating system user Incus connects as |
| `connection.json` | the three values `process_statistics.py move` needs, no secret | |

**The one trap of this shape:** an Incus proxy device connects as the container's root, and Ubuntu's
MySQL lets that user in as the server's `root` without a password. So whoever may open the socket
would rule the server. `security.uid` on the device takes that away, and `check` tries every account
of the server through the socket each time. Never take it off the device.

**What limits the disk.** On a btrfs pool Incus can limit one container only by switching on quotas
for the whole pool, which its other containers share. So the server limits itself:

| Capped | At | Not capped |
|---|---|---|
| all tables together | 4 GiB; `check` complains from 80% | the undo log: MySQL shortens it after 1 GiB |
| a SELECT | 30 seconds | what it writes until then: the files it sorts in, and its temporary tables beyond 64 MB of memory |
| `ibtmp1`, one shared file for undoing changes to temporary tables | 512 MB | |
| the redo log | 64 MB; no binary log at all | MySQL's own log file, rotated by the system |
| the system's log | 64 MB | |

Space inside the 4 GiB is used again after rows are deleted, and never given back to the host.

**A large query sorts in `/var/tmp`, on the host's disk, never in `/tmp`.** In this container `/tmp` is memory
and counts towards the 1 GiB. With the sorting there, one query over 200,000 test runs, in an order
it took from no index, made the kernel stop the server. On the disk it takes 7 seconds and 792 MB,
about 4 KB for each row (both measured 2026-12-29).

**The server ends every SELECT after 30 seconds**, with error 3024, and its files are gone at once.
MySQL has no limit for their size, and a query goes on when its client was killed: a join typed by
hand that doesn't fit would fill the host's disk, and stop every container on it. Within 30 seconds it
can write about 15 GB (calculated from 1.4 GB in 3 seconds, measured 2026-12-29). Whoever means to ask
for longer lifts the limit first, for that session alone: `SET SESSION max_execution_time = 0`. This
program does so on each of its connections, because a move and the hourly backup read whole tables.

## 3. Setting it up

```bash
python3 "$SERVER" setup
```

It takes about two minutes (115 seconds with two security updates to install, measured 2026-12-29),
ends with a check, and prints the `move` command that brings the data in. When it fails or is
stopped half-way, run it again: it finishes what is missing.

- **The host's other containers move to other CPUs.** Whenever any container starts or stops, Incus
  places all those anew whose `limits.cpu` is a number. Their number of CPUs, their settings and
  what runs in them stay as they are (measured 2026-12-29 with two others at work). It happens at
  the first `setup` and at a `remove`, never at a `check`.
- **Name the container in `restart_exemption.containers`** of `machine-setup`'s `config.json`, where
  the host has other containers there. Its check names one that nobody declared, adds this one's
  limits to the others', and with the name keeps an automatic restart away from it. The one CPU
  counts there too: all declared containers together must leave the host at least one.
- **It starts with the host**, and so does the socket. A socket file left over from a power cut is
  replaced.

## 4. Updates

**It installs Ubuntu's security updates by itself**, those alone, every night at 01:30 UTC, and
starts the server again so that it runs with them. Nobody has to do anything. Another hour is one
command, always at half past, and later runs of `setup` leave it as it is. Take a quiet one that is not
the nightly run's:

```bash
python3 "$SERVER" setup --update-hour 4
```

- **`check` says on which day every security update was in**, and complains after 14 days without
  one, or when the timer is off. A package that is kept back, on hold or half installed counts as
  missing, so one that can never be installed shows up too, and so does a server that no longer has
  Ubuntu's security updates among its sources. The nightly run's agent runs `check` and reports what
  it finds (`SKILL.md`, section 6): nobody else would notice.
- **What stood in the way**, and trying it again at once:

  ```bash
  incus exec fleet-statistics-db -- journalctl -u security-updates -n 60 </dev/null
  incus exec fleet-statistics-db -- systemctl start security-updates </dev/null
  ```

- **The server is away for some seconds.** A step recorded in that moment waits in a file beside
  the data, with its right time, and is saved with the next one.
- **The container itself is never restarted**, because that moves the host's other containers to
  other CPUs. So its small system services keep an old library until the host's next start. `check`
  looks each time that nothing in it listens on a TCP port, but for a Tailscale of its own where the page has one
  (`technical/dashboard.md`, section 2).
- **There is no snapshot to go back to.** When an update breaks the server, a new one would get the
  same update: put the last backup back into SQLite, as section 5 says for a server that never comes
  back.

## 5. When something is wrong

| What | Do |
|---|---|
| `check` says ``run `setup` `` | that repairs it, and the data stays |
| the container is gone or beyond repair | delete it if it is still there (`incus delete --force fleet-statistics-db`), run `setup`, with the `--folder` it had if that was not the default, then put the last backup back with `process_statistics.py create --from <backup>` |
| the server never comes back, and nobody wants another | delete `process-statistics/<id>.database.json` in the claims directory, then `process_statistics.py create --from <backup>`. The numbers are in SQLite again, and what waits in files comes in with the next step. Only what was recorded between that backup and the server's end is lost (tried 2026-12-29) |
| the tables are nearly full | raise `LARGEST` in the script, a change to the fleet, then `setup`. Once they are full, steps wait in files and come in when there is room again |
| Tailscale in it lets the internet in or brings out something else than the page | somebody changed it: `incus exec fleet-statistics-db -- tailscale serve reset </dev/null` closes all of it, then the way in once more by `technical/dashboard.md`, section 2 |
| something in it listens on a network | nobody of ours starts it: look at it with `incus exec fleet-statistics-db -- ss -ltnp </dev/null` before you stop it |

**To take it away** (and the page with it, where there is one), first move every install's data to SQLite (`process_statistics.py move --to
sqlite`), then `remove`. It is refused while a `<id>.database.json` in the claims directory still
points to this server, and it deletes only a container that this script made. What is in the server
then is gone.

## 6. Going back to an older release

**An older release makes no backup of a MySQL database that holds a table or a field it doesn't know**, because the copy would lose it.
Recording goes on, but the page gets no new numbers. The order matters: every command of the newer release makes them again, also the
one that measures the machines every few minutes. So they go only when the older release is installed.

1. Take the keys out of `config.json` that only the newer one knows (`CHANGELOG.md` names them).
2. Make a backup with the newer one, and copy the file it names to another place. What step 4 deletes is only there, and
   the next backup of the same hour takes that file's name.

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/process_statistics.py" backup
   ```

3. Install the older release: `fleet upgrade <tag> --rollback`.
4. Take away what it doesn't know. The first line prints the name of the database, for the second:

   ```bash
   incus exec fleet-statistics-db -- mysql -e "SHOW DATABASES LIKE 'process%'" </dev/null
   incus exec fleet-statistics-db -- mysql <the database> -e "DROP TABLE errands, ticket_waits, ticket_statuses; ALTER TABLE working_times DROP COLUMN agent" </dev/null
   ```

5. Make a backup with the older one, by the command of step 2. It has to name a file. When it refuses, a command of the newer one was still
   running and made them again: do step 4 once more.
6. Where there is a page, put the older one into the container, by the commands at the end of section 5 of `dashboard.md`: `page-settings --give`
   and `page`. Until then the newer one is there. It reads no file without those tables and stays at its old numbers.

| Going back to a release before | Unknown there |
|---|---|
| v6.6.0 | the tables `errands`, `ticket_waits` and `ticket_statuses`, and `agent` in `working_times` |

The newer release makes them again by itself, empty. `create --from <that file>` brings the rows back, and with them everything else as it
was then. Numbers in SQLite need none of this: there a backup is the whole file.

## 7. Proving on a host that nobody else gets in

`check` proves it from the inside: nothing listens, and every other account is refused. From the
outside, once per host, with the address that `incus list fleet-statistics-db` shows and the folder
of the socket:

```bash
incus exec <another container> -- bash -c 'exec 3<>/dev/tcp/<address>/3306' </dev/null      # Connection refused
sudo -u <another user> ls <folder>                                                          # Permission denied
```

The first probe has to connect when something does listen, or its refusal proves nothing: run
`python3 -m http.server 3999` in this container for a moment, and try port 3999 the same way.
Measured 2026-12-29 from a second container on the same bridge: MySQL's two ports refused, the
control reached.

**Not proven yet: a real restart of the host.** Tried instead, while a client wrote: `kill -9` of the
server, and a forced restart of the container. Both times writing went on after 4 seconds, no
answered write was lost, and no row was half there (measured 2026-12-29). With the proxy killed
first, which leaves its socket file behind like a power cut, the server answered at the old path too.

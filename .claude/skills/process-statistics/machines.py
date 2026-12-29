"""How busy the machines of an install are: processor, memory and storage. `process_statistics.py measure` looks at them through
this module every 5 minutes, and store.py keeps what it saw in `machine_measurements`.

HOW A LOOK WORKS. PROBE is given to a Python on the machine through its standard input, here directly and elsewhere through ssh.
It only reads. Nothing is installed or written there.

A ROW HOLDS WHAT WAS READ, and no percent: a percent follows from the stored numbers, by machine_use() alone, so a mistake in it
can be put right for the past as well.

  * NOT KNOWN IS None, NEVER 0. A machine that did not answer has a row too, with the reason and no number. No row at all means
    that nobody looked.
  * THE REASON IS ONE OF THREE FIXED WORDS. What ssh said has addresses in it, and it goes to the log only.
  * ONE THAT HANGS HOLDS UP NOBODY: all are looked at at the same time, each for LOOK_SECS at most, and each row is handed on
    as soon as it is there.
  * THE PROCESSOR'S NUMBERS ARE THE SYSTEM'S OWN RUNNING COUNTERS, over all cores. Between two looks they give the average of
    that time, where a percent read in one moment would be that moment's. They begin again when the machine restarts, and on a
    Mac when one of the four 32-bit counters behind them is full (6 cores: after 82 days).

What the numbers mean on each system stands in SKILL.md, section 7.
"""
import concurrent.futures
import json
import os
import shlex
import subprocess
import sys
from datetime import datetime, timezone

LOOK_SECS = 40
LONGEST_SECS = 660      # an average over more is no point of a graph with a look every 300 s. One missed look still gives one, two don't
SHORTEST_SECS = 60      # and one over less is the moment that this is not meant to show: two looks at once, or one by hand
FULL = 1.001            # so far a busy time may be over the total: Linux lets the time spent waiting for a disk go down a little, so a machine that is
                        # busy all the time can gain a tick more than its total. A counter that began again is off by far more
LARGEST = 2 ** 53       # up to here every database and every page keeps a number as it is
UNREACHABLE, TIMED_OUT, UNREADABLE = "unreachable", "timed_out", "unreadable_answer"
KEYS = {"name", "ssh", "storage_path"}
NUMBERS = ("seconds_since_start", "processor_core_count", "processor_busy_seconds_counter", "processor_total_seconds_counter",
           "memory_total_bytes", "memory_used_bytes", "storage_total_bytes", "storage_used_bytes")
USED = {"processor_busy_seconds_counter": "processor_total_seconds_counter", "memory_used_bytes": "memory_total_bytes",
        "storage_used_bytes": "storage_total_bytes"}

# Runs on the machine, on Python 3.7 or newer (a Mac's own is 3.9).
PROBE = r'''
import ctypes, json, os, platform, re, subprocess, sys, time

if platform.system() == "Linux":
    with open("/proc/stat") as file:
        user, nice, kernel, idle, disk_wait, interrupt, soft_interrupt, steal = map(int, file.readline().split()[1:9])
    busy = user + nice + kernel + interrupt + soft_interrupt + steal
    total = busy + idle + disk_wait
    with open("/proc/meminfo") as file:
        kibibytes = {line.split(":")[0]: int(line.split()[1]) for line in file}
    memory_total = kibibytes["MemTotal"] * 1024
    memory_used = memory_total - kibibytes["MemAvailable"] * 1024
    since_start = time.clock_gettime(time.CLOCK_BOOTTIME)
elif platform.system() == "Darwin":
    library = ctypes.CDLL(None)
    library.mach_host_self.restype = ctypes.c_uint32
    ticks, count = (ctypes.c_uint32 * 4)(), ctypes.c_uint32(4)
    # 3 is HOST_CPU_LOAD_INFO: user, system, idle, nice
    if library.host_statistics(ctypes.c_uint32(library.mach_host_self()), 3, ticks, ctypes.byref(count)):
        sys.exit("host_statistics gave no processor times")
    busy = ticks[0] + ticks[1] + ticks[3]
    total = busy + ticks[2]
    said = subprocess.run(["/usr/bin/vm_stat"], stdout=subprocess.PIPE, check=True).stdout.decode()
    page = int(re.search(r"page size of (\d+) bytes", said).group(1))
    pages = {name: int(number) for name, number in re.findall(r'^"?([^":]+)"?:\s+(\d+)\.$', said, re.M)}
    memory_total = int(subprocess.run(["/usr/sbin/sysctl", "-n", "hw.memsize"], stdout=subprocess.PIPE, check=True).stdout)
    memory_used = page * (pages["Anonymous pages"] - pages["Pages purgeable"] + pages["Pages wired down"] + pages["Pages occupied by compressor"])
    since_start = time.clock_gettime(time.CLOCK_MONOTONIC_RAW)
else:
    sys.exit("neither Linux nor macOS")

disk = os.statvfs(sys.argv[1])
per_second = os.sysconf("SC_CLK_TCK")
print(json.dumps({
    "seconds_since_start": int(since_start),
    "processor_core_count": os.cpu_count(),
    "processor_busy_seconds_counter": round(busy / per_second, 2),
    "processor_total_seconds_counter": round(total / per_second, 2),
    "memory_total_bytes": memory_total,
    "memory_used_bytes": memory_used,
    "storage_total_bytes": disk.f_blocks * disk.f_frsize,
    "storage_used_bytes": (disk.f_blocks - disk.f_bavail) * disk.f_frsize,
}))
'''


def findings(machines):
    """What is wrong in the list `machines` of config.json."""
    if not isinstance(machines, list) or not machines:
        return ["machines is not a list with at least one machine: leave it out to measure none"]
    found, names = [], []
    for n, m in enumerate(machines, 1):
        if not isinstance(m, dict) or {*m} - {"ssh"} != KEYS - {"ssh"} or not all(isinstance(v, str) and v.strip() for v in m.values()):
            found.append(f'machines entry {n} is not {{"name": a name for people, "storage_path": a folder on the disk that is meant, "ssh": who and where, '
                         'left out for this host}')
            continue
        if not m["storage_path"].startswith("/"):
            found.append(f"machines entry {n}: storage_path does not begin with /")
        if m.get("ssh", "").startswith("-"):
            found.append(f"machines entry {n}: ssh would take its target for an option")
        if m["name"] in names:
            found.append(f"machines names {m['name']!r} twice")
        names.append(m["name"])
    return found


def command_for(machine):
    if "ssh" not in machine:
        return [sys.executable, "-I", "-", machine["storage_path"]]
    # On a Mac without Apple's developer tools /usr/bin/python3 only opens a window that offers them. There `xcode-select -p` fails.
    there = ('if [ "$(uname)" = Darwin ]; then /usr/bin/xcode-select -p >/dev/null || exit 1; fi; '
             f"exec /usr/bin/python3 -I - {shlex.quote(machine['storage_path'])}")
    return ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3",
            "-o", "ClearAllForwardings=yes", "-o", "LogLevel=ERROR", machine["ssh"], there]


def ask(machine):
    """(what it answered, None), or (None, one of the three words)."""
    def log(what):
        print(f"{machine['name']}: {what}", file=sys.stderr)

    try:
        done = subprocess.run(command_for(machine), input=PROBE.encode(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=LOOK_SECS)
    except subprocess.TimeoutExpired:
        log(f"no answer in {LOOK_SECS} s")
        return None, TIMED_OUT
    except OSError as e:
        log(f"{type(e).__name__}: {e}")
        return None, UNREADABLE
    if done.returncode:
        log(f"exit {done.returncode}: {done.stderr.decode(errors='replace').strip()[-300:]}")
        return None, UNREACHABLE if "ssh" in machine and done.returncode == 255 else UNREADABLE
    try:
        said = json.loads(done.stdout)
        answer = {f: said[f] for f in NUMBERS}
        if wrong := [f for f, v in answer.items() if type(v) is not int and not (type(v) is float and f.endswith("_counter")) or not 0 <= v < LARGEST] \
                or [f for f, total in USED.items() if not answer[f] <= answer[total] > 0]:
            raise ValueError(f"{', '.join(wrong)} cannot be right")
        return answer, None
    except (ValueError, KeyError, TypeError, RecursionError) as e:      # the last for thousands of brackets. One odd answer must not cost the others their rows
        log(f"{type(e).__name__}: {e}: {done.stdout[:300]!r}")
        return None, UNREADABLE


def look_at(machines, at):
    """A row for each machine, as store.py keeps it, in the order in which they answer. `at` is the time of the look, for all."""
    with concurrent.futures.ThreadPoolExecutor(len(machines)) as pool:
        looks = {pool.submit(ask, m): m["name"] for m in machines}
        for look in concurrent.futures.as_completed(looks):
            answer, reason = look.result()
            yield {"machine": looks[look], "measured_at": at, "not_measured_because": reason, **(answer or dict.fromkeys(NUMBERS))}


# ------------------------------------------------------------------ from the stored rows to a graph

def moment(row):
    return datetime.fromisoformat(row["measured_at"]).replace(tzinfo=timezone.utc)


def processor_between(before, row):
    """(the seconds from `before`, the last row with numbers or None, to `row`; busy and total seconds of its processor in them,
    or None where no average is known). After a restart they count from the start of the machine."""
    since_start = row["seconds_since_start"]
    elapsed = (moment(row) - moment(before)).total_seconds() if before else LONGEST_SECS + 1
    if since_start <= min(elapsed, LONGEST_SECS):
        busy = total = 0
        elapsed = since_start
    elif elapsed <= LONGEST_SECS:
        busy, total = before["processor_busy_seconds_counter"], before["processor_total_seconds_counter"]
    else:
        return elapsed, None
    busy, total = row["processor_busy_seconds_counter"] - busy, row["processor_total_seconds_counter"] - total
    if not 0 <= busy <= FULL * total > 0:
        return elapsed, None        # a counter began again
    return elapsed, (min(busy, total), total)


def machine_use(rows, start, seconds_per_point):
    """The rows of store.measurements() as points of a graph that begins at `start`: {machine: {the point's number: what it
    was like then}}, the first point has the number 0. A point nobody measured is not in it, and draws as a gap.

    The processor's average in a point belongs to the time BEFORE its looks. So that the first point has one, `rows` begin
    LONGEST_SECS before `start`."""
    use, last = {}, {}
    for row in sorted(rows, key=lambda r: r["measured_at"]):
        if row["not_measured_because"] is not None:
            continue
        name = row["machine"]
        elapsed, processor = processor_between(last.get(name), row)
        if elapsed < SHORTEST_SECS:
            processor = None        # and the next one is measured from the look before this one
        else:
            last[name] = row
        number = int((moment(row) - start).total_seconds() // seconds_per_point)
        if number >= 0:
            use.setdefault(name, {}).setdefault(number, []).append((row, processor))
    return {name: {number: summed_up(looks) for number, looks in points.items()} for name, points in use.items()}


def summed_up(looks):
    newest = looks[-1][0]
    processor = [p for _, p in looks if p]
    point = {"processor_core_count": newest["processor_core_count"],
             "processor_busy_percent": 100 * sum(b for b, _ in processor) / sum(t for _, t in processor) if processor else None,
             "highest_processor_busy_percent": max((100 * b / t for b, t in processor), default=None)}
    for what in ("memory", "storage"):
        used = [row[f"{what}_used_bytes"] for row, _ in looks]
        point |= {f"{what}_total_bytes": newest[f"{what}_total_bytes"], f"{what}_used_bytes": round(sum(used) / len(used)),
                  f"highest_{what}_used_bytes": max(used)}
    return point


def in_words(row, before):
    """One line about one look, for the log. `before`: the rows of the last LONGEST_SECS."""
    if row["not_measured_because"]:
        return f"{row['machine']}: {row['not_measured_because']}"
    use = machine_use([r for r in before if r["machine"] == row["machine"]] + [row], moment(row), 1)[row["machine"]][0]
    percent = use["processor_busy_percent"]
    return (f"{row['machine']}: processor {'not known yet' if percent is None else f'{percent:.1f} %'}, "
            + ", ".join(f"{what} {100 * row[f'{what}_used_bytes'] / row[f'{what}_total_bytes']:.1f} %" for what in ("memory", "storage")))

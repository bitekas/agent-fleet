"""What was recorded while the database was away: one JSON file each, in `<the database's name>.waiting/` beside the data, until
process_statistics.py brings it in.

A step that is not saved has a wrong time for ever, because its time is the moment of the command. So the recorder writes here
what it read at that moment, and nobody types the step again. It is a folder of files and no second database: a file needs
nothing that could be away as well.

  * A FILE IS THERE WHOLE OR NOT AT ALL, and only its owner reads it.
  * ITS NAME BEGINS WITH THE TIME, so their order is the order in which they are brought in.
  * THE FOLDER IS THERE ONLY WHILE SOMETHING IS IN IT, so whoever sees it knows that something waits or was not taken.
  * WHAT CANNOT BE BROUGHT IN IS RENAMED, not deleted: it holds up nobody, and a person can look at it.
"""
import contextlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import store

WAITING, REFUSED = ".json", ".refused"


def folder_of(file):
    return Path(file).with_suffix(".waiting")


def keep(file, facts):
    """Save the facts of one command beside the database `file`. Returns the path."""
    path = folder_of(file) / f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S.%fZ}-{os.getpid()}{WAITING}"
    for left in reversed(range(9)):
        path.parent.mkdir(mode=0o700, exist_ok=True)
        try:
            store.write_whole(path, json.dumps(facts))
            return path
        except FileNotFoundError:       # done() of somebody else took the empty folder away just now
            if not left:
                raise
        except OSError:
            done(path)
            raise


def done(path):
    """It does not wait any more."""
    path.unlink(missing_ok=True)
    with contextlib.suppress(OSError):      # others still wait
        path.parent.rmdir()


def files(file, kind=WAITING):
    """Those that wait, the oldest first, or with REFUSED those that were not taken."""
    return sorted(p for p in folder_of(file).glob(f"[!.]*{kind}"))


def facts_in(path):
    facts = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(facts, dict):
        raise ValueError("no facts")
    return facts


def refuse(path):
    """Put it out of the way. Returns the new path."""
    with contextlib.suppress(OSError):      # somebody else did, or may not: then it is met again
        path.rename(path.with_suffix(REFUSED))
    return path.with_suffix(REFUSED)

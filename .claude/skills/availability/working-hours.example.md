# Working hours

The example twin of an install's hours table (`hours.file`): the same format
with invented people. `availability.py` reads the first table outside a code
fence whose header is exactly the five columns below; every other line of the
file is prose for people.

Each row is what that person stated about themselves: their time zone, their
working days and their hours. Nobody else's word makes a row. A person with no
row works the install's default hours (`default_hours`) until they state their
own.

| Person | Chat ids | Time zone | Days | Hours |
|---|---|---|---|---|
| Ada Example | slack:U0EXAMPLE01 | Europe/Berlin | mon-fri | 09:00-17:30 |
| Ben Example | slack:U0EXAMPLE02 | Asia/Kolkata | mon-fri | 07:00-09:00, 19:00-23:30 |
| Cy Example | slack:U0EXAMPLE03 | America/Chicago | sun-thu | 22:00-06:00 |
| Dee Example | slack:U0EXAMPLE04 | UTC | mon-sun | 00:00-24:00 |

- **Person**: the display name the blockers table's `From` column uses.
- **Chat ids**: `<transport>:<user id>`, comma-separated, matched exactly; empty
  or `-` for none.
- **Time zone**: an IANA zone.
- **Days**: `mon`..`sun`, a range (`mon-fri`; `sun-thu` wraps the week) or a
  comma list (`mon,wed,fri`).
- **Hours**: local wall-clock ranges `HH:MM-HH:MM`, comma-separated. A range
  whose end is before its start runs past midnight and belongs to the day it
  starts (Cy). `24:00` is allowed only as an end. A range whose end equals its
  start is refused. Ranges that touch are one span, so `mon-sun` with
  `00:00-24:00` is a person whose hours never end (Dee).

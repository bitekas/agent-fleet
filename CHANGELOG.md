# Changelog

What each release changes for an install: one `## vMAJOR.MINOR.PATCH` heading per release, newest first, and under it what an install gains from that release and what it must do. `fleet check-update` prints the entries between the release a host is on and the newest one origin publishes, read from this file at the newer release.

## v5.1.0

- `fleet check-update` says whether origin publishes a release newer than the host checkout's, and changes nothing: `UP-TO-DATE <tag>` (exit 0); `UPDATE <tag> -> <newer>`, the `fleet upgrade <newer>` line that applies it and this file's entries since `<tag>` (exit 1); or `NO VERDICT: <why>` (exit 3) when it cannot tell.
- One agent per install asks a person every week to apply a newer fleet release while one waits (the `agent` skill, section 9). The manifest object `fleet_updates` names that agent (`owner`: the install's health doctor, else its first agent) and the chat address it asks (`notify`, the person who runs `fleet upgrade`); both default to `null`, and no agent checks until `owner` is set. `adding-an-agent` writes both with an install's first agent and moves `owner` to a health doctor added later, and every persona template's session-start duties keep the weekly task.
  - To act: an install whose agents exist already sets `fleet_updates.owner` and `fleet_updates.notify` in `.claude/fleet.json` and raises `fleet.min_tag` to `v5.1.0`, because an older fleet refuses the key. A charter written from an earlier template needs no edit: the `agent` skill, which every agent loads at session start, carries the duty.
- The figma-screens skill group: `figma-screen-reference`, `figma-implement-screen` and `verify-screen-vs-figma`, taken with the skills it requires, `figma-workspace` and `ui-design`. A group's `requires` in `templates/skill-groups.json` names the fleet skills its members need, and `fleet skills` enforces it.
- Persona templates for a QA engineer, a graphic designer and an architect.
- On a macOS runner whose user has no GUI login session (a CI runner run as a background-only user), the two tests that need one, the sign-in driver's headful browser launch and the daemons test's real LaunchAgent run, report `SKIPPED` with that reason instead of failing; `tests/run-all.sh` prints a passing test's `SKIPPED` lines and counts them in its summary. Every other platform runs them as before.

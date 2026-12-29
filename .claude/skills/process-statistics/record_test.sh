# shellcheck shell=bash
# record_test.sh - tells /process-statistics when a test run waits, runs and ends.
#
# A file to SOURCE from bash, never to run. It gives one function, which the script in which a check waits for
# its place calls at five moments:
#
#   record_test joined "$@"     before it waits, with the command it will run
#   record_test started         the moment it has its place
#   record_test result "$result"  right after the check, once, with how it ended: 0 is green
#   record_test gave-up         where it gives up waiting and says that nothing ran
#   record_test ended           in its EXIT trap, before the place is given back
#
# The check itself is `result=0; "$@" || result=$?`: under `set -e` a red check alone on its line ends the script there, and
# its result is never said.
#
# SKILL.md, "Tests", says which script makes which call and how a script finds this file.
#
# What it must keep true, and what breaks without it:
#
#   * A TEST RUN NEVER DEPENDS ON IT. It always returns 0, prints nothing, and a recorder that fails or hangs costs
#     at most the 5 seconds after which process_statistics.py ends itself.
#   * THE FIRST SCRIPT OWNS THE RUN. It makes the number (the time and its own process id) and exports it; a script
#     further in finds the number and records only that it started. The last start counts.
#   * THE FIRST SCRIPT KNOWS ITSELF BY ITS PROCESS ID, not by "I made the number": a script that replaces itself
#     with `exec` keeps the id and loses everything else, its EXIT trap too. PROCESS_STATISTICS_STARTED does the same
#     for "started": without it the new copy would record a second start, and all the time before it would count as queue.
#   * "joined", "started" AND "gave-up" GO IN THE BACKGROUND, WITH EVERY FILE CLOSED. An open lock file would hold the
#     place in the queue for the next one, and an open output would keep its reader waiting.
#   * "ended" STAYS IN THE FOREGROUND. What is still in the background when a service unit's command ends is killed, and
#     that run would have no end.
#   * `env -C <folder> <command>` IS A TEST OF THAT FOLDER, and not of the one the script was started in. Without it the
#     hours of a check started from somewhere else would count on another ticket, or on none.
#   * "ended" COMES BEFORE THE PLACE IS GIVEN BACK. Saving takes a moment, and in it the script is still there: a queue
#     that also looks at running processes would see a free place beside a check that runs, and let the wrong one start.
#   * FROM "ended" ON THE SCRIPT IGNORES SIGNALS, or a run whose service is stopped has no end: systemd sends SIGTERM to all of
#     it, and once more to whatever is left as soon as its first process is gone. That is a millisecond later, so this comes
#     before "ended" starts any child. In the first half millisecond nothing can protect it: a run stopped just then has no
#     end, and the notes name it. What the script's cleanup does after "ended" ignores the signals too, so "ended" is the last
#     thing in it that may take time; it ends by its own clock, after 5 seconds at the most. The check itself takes every
#     signal as before. The recorders in the background ignore them as well.
#   * GIVING UP IS SAID BY THE PLACE THAT GIVES UP, never read off an exit code: a check that ran for twenty minutes can
#     end with the same code.
#   * THE RESULT IS SAID BY THE SCRIPT AND NEVER READ IN THE TRAP: there "$?" of a check that somebody stopped is 0, and it
#     would count as green. "result" only keeps the number for "ended", so a run that was stopped before it has none.
#     The signal of a stop can reach the check a moment before the script, which then still says how the check ended:
#     129, 130 and 143 are a check that was told to stop, and no result either.
#   * A SCRIPT WITH SEVERAL CHECKS MAKES ONE NUMBER OF THEM and says it once, after the last. Said after each, a stop in
#     the second would leave the first one's. A script further in may say its own: only the first one sends the end.
#   * THE NUMBER GOES IN THE ENVIRONMENT, not as an option: beside a script that still runs there may be an older program
#     again, and an option which that one does not know would cost the run its end.
#
# PROCESS_STATISTICS_OFF=1 switches it off. A test of a lock or of a queue script sets it, or it would record runs that
# nobody made; and where a test gives a lock a folder of its own, that lock must not call `started`: it sits inside a
# real run, whose start it would move.

record_test_program="$(CDPATH='' cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd -P)/process_statistics.py"
record_test_command=""
record_test_folder=""
record_test_result=""

record_test_send() {
  trap '' HUP INT TERM
  local fd
  for fd in 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
    eval "exec $fd>&-"
  done
  export PROCESS_STATISTICS_RESULT="$record_test_result"
  exec python3 "$record_test_program" record test "$1" --run="$PROCESS_STATISTICS_RUN" --at="$2" --in="${record_test_folder:-$PWD}" \
    --command="$record_test_command"
}

record_test() {
  [ "${PROCESS_STATISTICS_OFF:-}" != 1 ] || return 0
  local event="${1:-}" run="${PROCESS_STATISTICS_RUN:-}" at
  [ "$event" != ended ] || [ "${run##*-}" != "$$" ] || trap '' HUP INT TERM
  [ "$#" -eq 0 ] || shift
  if [ "$event" = result ]; then
    case "${1:-}" in
      129|130|143) record_test_result="" ;;
      [0-9]|[0-9][0-9]|[0-9][0-9][0-9]) record_test_result="$1" ;;
    esac
    return 0
  fi
  at="$(date +%s)"
  case "$event" in
    joined)
      [ -z "${PROCESS_STATISTICS_RUN:-}" ] || return 0
      export PROCESS_STATISTICS_RUN="$at-$$"
      record_test_command="$*"
      if [ "${1:-}" = env ] && [ "${2:-}" = -C ]; then record_test_folder="${3:-}"; fi
      ;;
    started)
      [ "${PROCESS_STATISTICS_STARTED:-}" != "$$" ] || return 0
      export PROCESS_STATISTICS_STARTED="$$"
      ;;
    ended)
      [ "${run##*-}" = "$$" ] || return 0
      # The braces take the shell's own line about a child that a signal ended.
      { ( record_test_send ended "$at" ); } </dev/null >/dev/null 2>&1 || :
      return 0
      ;;
  esac
  [ -n "${PROCESS_STATISTICS_RUN:-}" ] || return 0
  # Two subshells: the outer one ends at once, so the script never has this as a job of its own to wait for.
  ( ( record_test_send "$event" "$at" ) </dev/null >/dev/null 2>&1 & ) </dev/null >/dev/null 2>&1 || :
  return 0
}

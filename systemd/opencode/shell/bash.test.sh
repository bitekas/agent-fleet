#!/usr/bin/env bash
# bash.test.sh - tests for systemd/opencode/shell/bash, the shell an opencode
# agent's model runs its commands in. No opencode, no model, no network: the
# wrapper is driven the way opencode drives it, `<wrapper> -c <command>`, under a
# crafted server-like environment.
#
# Runs under /bin/bash on both CI systems (bash 3.2 on macOS): no mapfile, no
# associative array, no array expansion under set -u.
#
# WHAT EACH PART IS LOAD-BEARING FOR - read before deleting one
# * THE NAMES CHECK (check_names). The wrapper's child must see exactly the
#   records of the environment file, the six pass-through names, and the names
#   bash adds by itself. "Exactly" is the point: a check that only asked "is
#   FLEET_AGENT_HARNESS there" passes on a wrapper that forwards the whole
#   server environment, provider key included. BASH_ADDS is measured on this
#   host (`env -i /bin/bash -c env`), never written by hand, so bash 3.2 and
#   bash 5 each get their own baseline.
# * POSITIVE EVIDENCE THE SUBJECT WAS REACHED. The expected set holds
#   FLEET_AGENT_HARNESS, which only the environment file carries: a run that
#   never reached the wrapper's exec, or never read the file, cannot match it.
# * THE NEGATIVE CONTROL. A copy of the wrapper with `env -i` turned into `env`
#   must FAIL check_names, and fail it because OPENCODE_PASSWORD and
#   OPENAI_API_KEY leaked. If the copy passes, the names check cannot see the
#   one line that keeps the server's secrets out of every model command:
#   ISSUE NO VERDICT (exit 3), whatever the real wrapper did. The mutation's
#   anchor is asserted to occur exactly once, so a reworded wrapper makes the
#   control refuse rather than silently compare two identical files.
# * THE REFUSALS. A missing, unset, unreadable or malformed environment file
#   exits 126 with ONE stderr line and runs nothing. Each case asserts the
#   command did not run (its stdout is empty): a wrapper that printed the
#   line and then ran the command with the server environment would otherwise
#   pass.
#
# Exit codes: 0 every check passed; 1 a check failed (each named on a FAIL
# line); 3 NO VERDICT (the pre-gate failed, or the negative control did not
# fire).

set -uo pipefail
export LC_ALL=C # one collation for sort and comm, whatever the runner's locale

here="$(cd "$(dirname "$0")" && pwd -P)" || { echo "NO VERDICT: cannot resolve the test's directory"; exit 3; }
W="$here/bash"
PASS_NAMES="AGENT AI_AGENT OPENCODE OPENCODE_SESSION_ID OPENCODE_TERMINAL TERM"
fail=0
bad() { printf 'FAIL: %s\n' "$*"; fail=1; }
ok() { printf 'ok    %s\n' "$*"; }

# ---------------------------------------------------------------- pre-gate
[ -f "$W" ] || { echo "NO VERDICT: the wrapper is missing at $W"; exit 3; }
mode="$(stat -c '%a' "$W" 2>/dev/null || stat -f '%Lp' "$W")"
[ "$mode" = "755" ] || bad "the wrapper's mode is $mode, expected 755 (opencode executes it by path)"
head -n 1 "$W" | grep -qx '#!/bin/bash' || bad "the wrapper's first line is not #!/bin/bash"

tmp="$(mktemp -d)" || { echo "NO VERDICT: cannot create a temporary directory"; exit 3; }
trap 'rm -rf -- "${tmp:?}"' EXIT

# The agent's environment file: NUL-separated records, one with spaces and an
# `=` in its value, one empty value; no newline in any value here, so `env`
# output is one line per name (the multi-line value has its own file below).
envfile="$tmp/shell.env"
printf '%s\0' "HOME=$tmp/agents-home" "PATH=/usr/bin:/bin" "FLEET_AGENT_HARNESS=opencode" \
  "SPACED=a b=c  d" "EMPTY=" "FLEET_OPENCODE_URL=http://127.0.0.1:40123" >"$envfile"
FILE_NAMES="EMPTY FLEET_AGENT_HARNESS FLEET_OPENCODE_URL HOME PATH SPACED"

# Runs the wrapper copy $1 the way opencode does, under a server-like
# environment: the secrets and relocations the server holds, the six
# pass-through names, and FLEET_OPENCODE_SHELL_ENV=$2. The rest is the command.
run_as_server() {
  local wrapper="$1" file="$2"
  shift 2
  /usr/bin/env -i PATH=/usr/bin:/bin HOME="$tmp/server-home" \
    OPENCODE_PASSWORD=pw-FAKE-not-a-password OPENAI_API_KEY=sk-FAKE-not-a-key \
    XDG_DATA_HOME="$tmp/xdg-data" XDG_CONFIG_HOME="$tmp/xdg-config" \
    OPENCODE_SESSION_ID=ses_fake OPENCODE_TERMINAL=1 TERM=xterm-fake AGENT=1 AI_AGENT=opencode OPENCODE=1 \
    FLEET_OPENCODE_SHELL_ENV="$file" "$wrapper" "$@"
}

names_of() { # the NAME part of each NAME=value line on stdin, sorted, one per line
  sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' | sort -u
}

# What bash puts into an empty environment by itself (PWD, SHLVL, _ on bash 5).
# The run carries a sentinel: if it shows up, this host's `env -i` does not
# clear, the baseline would absorb whatever leaked, and the names check below
# could not see a leak - NO VERDICT.
BASH_ADDS="$(T4_SENTINEL_NOT_CLEARED=1 /usr/bin/env -i /bin/bash -c env | names_of | tr '\n' ' ')"
case " $BASH_ADDS " in
  *" T4_SENTINEL_NOT_CLEARED "*) echo "NO VERDICT: /usr/bin/env -i did not clear the environment"; exit 3 ;;
  "  ") echo "NO VERDICT: env -i /bin/bash -c env printed no names at all"; exit 3 ;;
esac

expected="$(printf '%s\n' $FILE_NAMES $PASS_NAMES $BASH_ADDS | sort -u)"

# check_names <wrapper>: 0 when its child's environment is exactly the expected
# set; otherwise prints the difference and returns 1.
check_names() {
  local got
  got="$(run_as_server "$1" "$envfile" -c env | names_of)"
  if [ "$got" = "$expected" ]; then return 0; fi
  echo "  unexpected: $(comm -13 <(printf '%s\n' "$expected") <(printf '%s\n' "$got") | tr '\n' ' ')"
  echo "  missing:    $(comm -23 <(printf '%s\n' "$expected") <(printf '%s\n' "$got") | tr '\n' ' ')"
  return 1
}

# ------------------------------------------------------ the negative control
mutant="$tmp/bash-without-env-i"
anchor='exec /usr/bin/env -i '
count="$(grep -c -F -- "$anchor" "$W")"
if [ "$count" != "1" ]; then
  echo "NO VERDICT: the control's anchor '$anchor' occurs $count times in the wrapper, not once"
  exit 3
fi
sed 's#exec /usr/bin/env -i #exec /usr/bin/env #' "$W" >"$mutant" && chmod 755 "$mutant"
if cmp -s "$W" "$mutant"; then
  echo "NO VERDICT: the control's copy is identical to the wrapper"
  exit 3
fi
control_out="$(check_names "$mutant")"
control_rc=$?
leaked_names="$(printf '%s\n' "$control_out" | sed -n 's/^  unexpected: //p')"
leaked=1
for n in OPENAI_API_KEY OPENCODE_PASSWORD; do
  case " $leaked_names " in *" $n "*) ;; *) leaked=0 ;; esac
done
if [ "$control_rc" -eq 0 ] || [ "$leaked" -ne 1 ]; then
  echo "NO VERDICT: the copy without env -i did not fail the names check for the leaked secrets"
  echo "$control_out"
  exit 3
fi
ok "control: a copy without env -i fails the names check, leaking: $leaked_names"

# ------------------------------------------------------------- the subject
if out="$(check_names "$W")"; then
  ok "env shows only the file's records, the pass-through names and bash's own ($BASH_ADDS)"
else
  bad "env through the wrapper is not the file's records plus the pass-through names:"
  echo "$out"
fi

# A pass-through name opencode did not set stays unset: not exported empty.
got="$(/usr/bin/env -i PATH=/usr/bin:/bin OPENAI_API_KEY=sk-FAKE-not-a-key FLEET_OPENCODE_SHELL_ENV="$envfile" \
  "$W" -c env | names_of)"
want="$(printf '%s\n' $FILE_NAMES $BASH_ADDS | sort -u)"
[ "$got" = "$want" ] && ok "with no pass-through name set, none appears" \
  || bad "with no pass-through name set, env showed: $(printf '%s' "$got" | tr '\n' ' ')"

got="$(run_as_server "$W" "$envfile" -c 'printf "[%s]" "$SPACED"')"
[ "$got" = "[a b=c  d]" ] && ok "a value with spaces and an = survives" || bad "SPACED came through as $got"
got="$(run_as_server "$W" "$envfile" -c 'printf "%s" "${EMPTY+set}:$EMPTY"')"
[ "$got" = "set:" ] && ok "an empty value is exported" || bad "EMPTY came through as '$got'"
got="$(run_as_server "$W" "$envfile" -c 'printf "%s|" "$TERM" "$AI_AGENT" "$OPENCODE_SESSION_ID" "$HOME"')"
[ "$got" = "xterm-fake|opencode|ses_fake|$tmp/agents-home|" ] && ok "pass-through values, and HOME from the file" \
  || bad "pass-through or HOME came through as $got"
got="$(run_as_server "$W" "$envfile" -c 'printf "%s|" "$0" "$1" "$2"' zero 'one two' three)"
[ "$got" = "zero|one two|three|" ] && ok "arguments reach /bin/bash unchanged" || bad "arguments came through as $got"
run_as_server "$W" "$envfile" -c 'exit 7'
rc=$?
[ "$rc" = "7" ] && ok "the command's exit status is the wrapper's" || bad "exit 7 came back as $rc"

multi="$tmp/multi.env"
printf 'A=1\0MULTI=line one\nline=two\0LAST=no-trailing-nul' >"$multi"
got="$(run_as_server "$W" "$multi" -c 'printf "%s|" "$A" "$MULTI" "$LAST"')"
[ "$got" = "1|line one
line=two|no-trailing-nul|" ] && ok "a value with a newline survives; a last record with no NUL is read" \
  || bad "multi-line or last record came through as $got"

# refused <label> <file or ''> [unset]: exit 126, one stderr line, nothing run.
refused() {
  local label="$1" file="$2" out err rc lines
  if [ "${3:-}" = "unset" ]; then
    out="$(/usr/bin/env -i PATH=/usr/bin:/bin OPENAI_API_KEY=sk-FAKE-not-a-key "$W" -c 'echo RAN' 2>"$tmp/err")"
  else
    out="$(run_as_server "$W" "$file" -c 'echo RAN' 2>"$tmp/err")"
  fi
  rc=$?
  lines="$(wc -l <"$tmp/err" | tr -d ' ')"
  if [ "$rc" = "126" ] && [ "$lines" = "1" ] && [ -z "$out" ]; then
    ok "$label: exit 126, one stderr line, nothing ran"
  else
    bad "$label: exit $rc, $lines stderr line(s), stdout '$out'"
    sed 's/^/  stderr: /' "$tmp/err"
  fi
}
refused "a missing file" "$tmp/no-such-file"
refused "FLEET_OPENCODE_SHELL_ENV unset" "" unset
mkdir "$tmp/a-directory"
refused "a directory in place of the file" "$tmp/a-directory"
printf 'GOOD=1\0NOEQUALS\0' >"$tmp/noequals.env"
refused "a record with no =" "$tmp/noequals.env"
printf 'GOOD=1\0-u=PATH\0' >"$tmp/dash.env"
refused "a record whose name starts with -" "$tmp/dash.env"
printf 'GOOD=1\0BAD NAME=x\0' >"$tmp/space.env"
refused "a record whose name holds a space" "$tmp/space.env"
if [ "$(id -u)" != "0" ]; then
  printf 'GOOD=1\0' >"$tmp/unreadable.env" && chmod 000 "$tmp/unreadable.env"
  refused "an unreadable file" "$tmp/unreadable.env"
fi

if [ "$fail" -ne 0 ]; then
  echo "== FAIL: systemd/opencode/shell/bash"
  exit 1
fi
echo "== PASS: systemd/opencode/shell/bash"
exit 0

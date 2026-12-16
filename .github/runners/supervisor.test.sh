#!/usr/bin/env bash
# Drives the REAL supervisor.sh loop end to end against a stub GitHub API and a stub runner image, with the real Docker
# daemon, the real docker network and the real firewall check (the playbook
# .claude/skills/machine-setup/technical/ci-container.md, section 5.3). Root, inside the Incus container fleet-ci, after
# install.sh. Contacts nothing outside fleet-ci: the API base is pointed at a closed local port AND curl is a stub, so
# neither alone can let a request reach GitHub. It is not under tests/run-all.sh's discovery roots on purpose: it needs
# root, Docker and the fence, which only the CI container has.
#
#   supervisor.test.sh
#
# Exit: 0 every case passed; 1 a case failed (the supervisor misbehaved); 2 NO VERDICT (the harness could not run a case
# far enough to judge it: not root, no docker, the firewall rules absent, the stub image not built, or the supervisor
# never reached its loop). A 2 is a fault in the instrument or the machine, never a pass.
#
# What each case proves, and what it would cost to delete it:
#   job        a job that runs and exits ends the iteration as "exited", deletes the registration, leaves no container.
#              It runs past 20 s on purpose: a container that ends sooner is treated as one that died at once.
#   timeout    a job past RUN_MAX is stopped ("job timeout"). Without it a wedged job holds a slot for ever.
#   recycle    an idle container past IDLE_MAX whose runner the API reports idle is recycled.
#   busy       an idle-looking container past IDLE_MAX whose runner the API reports BUSY is NOT recycled (a job assigned
#              but not yet logged as "Running job:"). It is the only case that can see that guard go.
#   crash      a container that dies at once is a failed iteration (backoff), not a hot loop, and its registration is
#              still deleted.
#   noimage    an image missing from the local store refuses BEFORE a registration is minted (no POST at all).
#   startup    leftover containers of the slot are removed and only this slot's OFFLINE registrations are deleted: not an
#              online one, not slot 971's (prefix fleet-ci-linux-97- must not match fleet-ci-linux-971-), not the
#              dash-less name fleet-ci-linux-97 (a hand-registered runner's shape).
#   term       SIGTERM during a job stops the container and deletes the registration.
#   token-*    the token file is used when it is root's, mode 600 and not empty, and its token reaches the API; it is
#              refused, with no API call at all, when missing, a symbolic link, mode 644, owned by another uid, or
#              empty. The mode case's refusal is attributed to the mode check by a MUTANT run: the same case against a
#              copy of supervisor.sh with only that check deleted must get past it, or the case is NO VERDICT.
#              The real token file is never consulted: every case points FLEET_CI_TOKEN_FILE at a stub.
# In every case: the token never appears on any curl or docker command line nor in the supervisor's output (the stub
# reads it from curl's -K config, which is the CONTROL that it could have seen it at all), the JIT blob never appears on
# a docker command line, and every `docker run` carries --cap-drop ALL, no-new-privileges and the env file, and a
# --memory-swap above its --memory (swap).
set -uo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
SUP="$HERE/supervisor.sh"
SLOT=97
FAILS=0
nov() { echo "NO VERDICT: $*" >&2; exit 2; }
pass() { echo "  ok   $*"; }
fail() { echo "  FAIL $*"; FAILS=$((FAILS + 1)); }

[[ $(id -u) -eq 0 ]] || nov "run as root"
if ! command -v docker > /dev/null || ! docker info > /dev/null 2>&1; then nov "docker is not usable"; fi
REAL_DOCKER=$(command -v docker)
iptables -C DOCKER-USER -i fleet-ci+ -j FLEET-CI-EGRESS 2> /dev/null || nov "the firewall rules are not installed (systemctl start fleet-ci-firewall)"
[[ -x "$SUP" && -x "$HERE/image.sh" ]] || nov "$SUP or image.sh missing/not executable"

T=$(mktemp -d /tmp/supervisor-test.XXXXXX)
[[ "$T" == /tmp/supervisor-test.* ]] || nov "mktemp gave an unexpected path"
# shellcheck disable=SC2317  # called through the EXIT trap
cleanup() {
    "$REAL_DOCKER" ps -aq --filter "label=fleet-ci.slot=$SLOT" | xargs -r "$REAL_DOCKER" rm -f > /dev/null 2>&1
    "$REAL_DOCKER" image rm fleet-ci-runner:supervisor-test > /dev/null 2>&1
    "$REAL_DOCKER" network rm "fleet-ci-$SLOT" > /dev/null 2>&1
    rm -rf "$T"
}
trap cleanup EXIT
mkdir -p "$T/bin" "$T/img"
# buildx keeps its state under $DOCKER_CONFIG (default ~/.docker); a private one keeps this test's out of root's home
export DOCKER_CONFIG="$T/docker-config"
TOKEN="fake-token-$RANDOM$RANDOM"
mktok() { printf '%s\n' "$TOKEN" > "$1"; chmod "$2" "$1"; chown "$3" "$1"; }
mktok "$T/token-good" 600 0:0

# -- stub curl: logs argv, checks the token arrived through -K, answers like the GitHub API --
{
    printf '#!/usr/bin/env bash\nT=%s\n' "$T"
    cat << 'STUB'
method=GET url="" kfile=""
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
    case "${args[$i]}" in
        -X) method=${args[$((i + 1))]} ;;
        -K) kfile=${args[$((i + 1))]} ;;
    esac
done
url=${args[$((${#args[@]} - 1))]}
auth=missing
if [[ -n "$kfile" ]] && grep -q "Authorization: Bearer $(cat "$T/token-good")" "$kfile" 2> /dev/null; then auth=ok; fi
printf 'argv: %s\n' "$*" >> "$T/curl-argv.log"
printf '%s %s auth=%s\n' "$method" "${url#http://127.0.0.1:9}" "$auth" >> "$T/curl.log"
case "$method $url" in
    "POST "*/generate-jitconfig) printf '{"runner":{"id":4242},"encoded_jit_config":"%s"}\n' "$(cat "$T/jit")" ;;
    "GET "*"/actions/runners?"*) cat "$T/runners.json" ;;
    "GET "*/actions/runners/*) printf '{"id":4242,"busy":%s}\n' "$(cat "$T/busy")" ;;
    "DELETE "*) : ;;
    *) exit 22 ;;
esac
STUB
} > "$T/bin/curl"
# -- stub docker: logs argv, then the real docker --
printf '#!/usr/bin/env bash\nprintf "%%s\\n" "$*" >> %s/docker-argv.log\nexec %s "$@"\n' "$T" "$REAL_DOCKER" > "$T/bin/docker"
chmod 755 "$T/bin/curl" "$T/bin/docker"

# -- stub runner image: ./run.sh acts out the JIT "blob": job <wait> <run> | late <wait> | idle | crash --
cat > "$T/img/run.sh" << 'RUN'
#!/bin/sh
set -- $ACTIONS_RUNNER_INPUT_JITCONFIG
case "$1" in
    job) sleep "$2"; echo "Running job: stub"; sleep "$3"; echo "Job stub completed with result: Succeeded"; exit 0 ;;
    late) sleep "$2"; echo "Running job: stub"; exec sleep 100000 ;;
    idle) exec sleep 100000 ;;
    crash) exit 3 ;;
esac
exit 9
RUN
chmod 755 "$T/img/run.sh"
printf 'FROM alpine:latest\nWORKDIR /w\nCOPY run.sh /w/run.sh\n' > "$T/img/Dockerfile"
"$REAL_DOCKER" buildx build --load -q -t fleet-ci-runner:supervisor-test "$T/img" > /dev/null 2>&1 \
    || nov "could not build the stub image (alpine:latest must be pullable or in the local store)"

SUPV=$SUP   # the supervisor under test; the token-mode mutant swaps it
# run_case <name> <jit> <busy> <runners.json> <image file value> <env...> -- <supervisor args>
run_case() {
    local case=$1 jit=$2 busy=$3 runners=$4 imagev=$5; shift 5
    local envs=()
    while [[ $# -gt 0 && "$1" != "--" ]]; do envs+=("$1"); shift; done
    shift
    printf '%s SECRETMARK-%s\n' "$jit" "$case" > "$T/jit"
    printf '%s\n' "$busy" > "$T/busy"
    printf '%s\n' "$runners" > "$T/runners.json"
    printf '%s\n' "$imagev" > "$T/image"
    : > "$T/curl.log"; : > "$T/curl-argv.log"; : > "$T/docker-argv.log"
    env PATH="$T/bin:$PATH" FLEET_CI_API=http://127.0.0.1:9 FLEET_CI_TOKEN_FILE="$T/token-good" \
        FLEET_CI_IMAGE_FILE="$T/image" FLEET_CI_POLL=1 FLEET_CI_BACKOFF=1 ${envs[@]+"${envs[@]}"} \
        timeout 90 "$SUPV" --slot "$SLOT" "$@" > "$T/$case.out" 2>&1   # linux-only: root in the Linux CI container
    echo $? > "$T/$case.rc"
}
out() { cat "$T/$1.out"; }
has() { grep -qF -- "$2" "$T/$1.out"; }
leftover() { [[ -z "$("$REAL_DOCKER" ps -aq --filter "label=fleet-ci.slot=$SLOT")" ]]; }
reached() { has "$1" "started (slot $SLOT" || { out "$1"; nov "case $1: the supervisor never reached its loop"; }; }
common() {  # the properties every case must hold
    local c=$1
    if grep -qF -- "$TOKEN" "$T/curl-argv.log" "$T/docker-argv.log"; then fail "$c: the token appears on a command line"; fi
    if grep -qF -- "$TOKEN" "$T/$c.out"; then fail "$c: the token appears in the supervisor's output"; fi
    if grep -qF -- "SECRETMARK-$c" "$T/docker-argv.log"; then fail "$c: the JIT blob appears on a docker command line"; fi
    # EVERY `docker run` must carry each flag: a count per flag against the count of runs, never "some line has it"
    local runs n flag
    runs=$(grep -c '^run ' "$T/docker-argv.log")
    for flag in '--cap-drop ALL' '--security-opt no-new-privileges' '--env-file'; do
        n=$(grep '^run ' "$T/docker-argv.log" | grep -cF -- "$flag")
        if [[ "$n" -ne "$runs" ]]; then fail "$c: $((runs - n)) of $runs docker run(s) without $flag"; fi
    done
    # ... and swap: --memory-swap (RAM and swap together) above --memory; equal values take the swap away while every
    # container still starts, so nothing else here would notice. It reads the flags as passed, in whole g.
    local line m s
    while IFS= read -r line; do
        m=$(sed -nE 's/.* --memory ([0-9]+)g( .*|$)/\1/p' <<< "$line"); s=$(sed -nE 's/.* --memory-swap ([0-9]+)g( .*|$)/\1/p' <<< "$line")
        if [[ -z "$m" || -z "$s" ]]; then fail "$c: a docker run without --memory and --memory-swap in g"
        elif (( s <= m )); then fail "$c: a docker run with --memory-swap ${s}g, not above --memory ${m}g: no swap"; fi
    done < <(grep '^run ' "$T/docker-argv.log")
    if grep -q 'auth=missing' "$T/curl.log"; then fail "$c: an API call without the token in its -K config"; fi
    if ! leftover; then fail "$c: a container of slot $SLOT is left behind"; fi
}
EMPTY='{"total_count":0,"runners":[]}'
CASES=0
begin() { CASES=$((CASES + 1)); echo "case $1"; }
I=supervisor-test

begin job
run_case job "job 2 20" false "$EMPTY" "$I" -- --once
reached job
if [[ $(cat "$T/job.rc") -eq 0 ]]; then pass "exit 0"; else fail "job: exit $(cat "$T/job.rc")"; fi
if has job "started a job" && has job "ended (exited)"; then pass "ran and ended as exited"; else fail "job: no started/ended lines"; fi
if grep -q '^POST /repos/bitekas/agent-fleet/actions/runners/generate-jitconfig auth=ok' "$T/curl.log"; then pass "minted with the token from -K (the control: the stub could see it)"; else fail "job: no authorised POST"; fi
if grep -q '^DELETE /repos/bitekas/agent-fleet/actions/runners/4242' "$T/curl.log"; then pass "registration deleted"; else fail "job: no DELETE"; fi
common job

begin timeout
run_case timeout "late 1" false "$EMPTY" "$I" FLEET_CI_RUN_MAX=3 -- --once
reached timeout
if has timeout "the job passed 3s, stopping it" && has timeout "ended (job timeout)"; then pass "stopped at RUN_MAX"; else fail "timeout: not stopped"; fi   # linux-only: the CI container runs this; the gate reads the quoted word as a command
if grep -q '^DELETE .*/4242' "$T/curl.log"; then pass "registration deleted"; else fail "timeout: no DELETE"; fi   # linux-only: the CI container runs this; the gate reads the quoted word as a command
common timeout

begin recycle
run_case recycle "idle" false "$EMPTY" "$I" FLEET_CI_IDLE_MAX=3 -- --once
reached recycle
if has recycle "idle for 3s, recycling" && has recycle "ended (recycled)"; then pass "recycled when idle and not busy"; else fail "recycle: not recycled"; fi
common recycle

begin busy
run_case busy "late 7" true "$EMPTY" "$I" FLEET_CI_IDLE_MAX=2 FLEET_CI_RUN_MAX=2 -- --once
reached busy
if has busy "recycling"; then fail "busy: recycled a runner the API reported busy"; else pass "not recycled while the API says busy"; fi
if grep -q '^GET .*/actions/runners/4242' "$T/curl.log"; then pass "the busy flag was consulted"; else fail "busy: the API busy flag was never read (the guard did not run)"; fi
if has busy "started a job" && has busy "ended (job timeout)"; then pass "the late job then ran"; else fail "busy: the late job never started"; fi
common busy

begin crash
run_case crash "crash" false "$EMPTY" "$I" -- --once
reached crash
if [[ $(cat "$T/crash.rc") -eq 1 ]]; then pass "a fast exit is a failed iteration (exit 1)"; else fail "crash: exit $(cat "$T/crash.rc")"; fi
if grep -q '^DELETE .*/4242' "$T/curl.log"; then pass "registration deleted"; else fail "crash: no DELETE"; fi
common crash

begin noimage
run_case noimage "job 1 1" false "$EMPTY" "no-such-tag-$RANDOM" -- --once
reached noimage
if [[ $(cat "$T/noimage.rc") -eq 1 ]]; then pass "exit 1"; else fail "noimage: exit $(cat "$T/noimage.rc")"; fi
if grep -q '^POST' "$T/curl.log"; then fail "noimage: a registration was minted for an image that is not there"; else pass "no registration minted"; fi
common noimage

begin startup
"$REAL_DOCKER" run -d --label "fleet-ci.slot=$SLOT" --name "fleet-ci-$SLOT-leftover" alpine:latest sleep 600 > /dev/null
RUNNERS='{"total_count":4,"runners":[{"id":501,"name":"fleet-ci-linux-97-dead0001","status":"offline"},{"id":502,"name":"fleet-ci-linux-97-live0001","status":"online"},{"id":503,"name":"fleet-ci-linux-971-dead0001","status":"offline"},{"id":504,"name":"fleet-ci-linux-97","status":"offline"}]}'
run_case startup "job 1 1" false "$RUNNERS" "$I" -- --once
reached startup
if has startup "removing leftover containers of this slot"; then pass "leftover container removed"; else fail "startup: leftover not removed"; fi
if grep -q '^DELETE [^ ]*/runners/501 ' "$T/curl.log"; then pass "offline registration of this slot deleted"; else fail "startup: 501 not deleted"; fi
for id in 502 503 504; do
    if grep -q "^DELETE [^ ]*/runners/$id " "$T/curl.log"; then fail "startup: deleted $id, which is not an offline runner of slot $SLOT"; else pass "kept $id"; fi
done
common startup

begin term
printf '%s SECRETMARK-term\n' "late 1" > "$T/jit"; echo false > "$T/busy"; echo "$EMPTY" > "$T/runners.json"; echo "$I" > "$T/image"
: > "$T/curl.log"; : > "$T/curl-argv.log"; : > "$T/docker-argv.log"
env PATH="$T/bin:$PATH" FLEET_CI_API=http://127.0.0.1:9 FLEET_CI_TOKEN_FILE="$T/token-good" \
    FLEET_CI_IMAGE_FILE="$T/image" FLEET_CI_POLL=1 FLEET_CI_BACKOFF=1 \
    "$SUP" --slot "$SLOT" > "$T/term.out" 2>&1 &
sp=$!
for _ in $(seq 1 30); do has term "started a job" && break; sleep 1; done
reached term
has term "started a job" || { out term; nov "case term: the job never started"; }
kill -TERM "$sp"; wait "$sp"; echo $? > "$T/term.rc"
if [[ $(cat "$T/term.rc") -eq 0 ]] && has term "stopping"; then pass "TERM handled, exit 0"; else fail "term: exit $(cat "$T/term.rc")"; fi
if grep -q '^DELETE .*/4242' "$T/curl.log"; then pass "registration deleted on TERM"; else fail "term: no DELETE"; fi
common term

# -- the token file: stub files only, never the real one --
mktok "$T/token-644" 644 0:0
NOBODY=65534
mktok "$T/token-other" 600 "$NOBODY:$NOBODY"
: > "$T/token-empty"; chmod 600 "$T/token-empty"
ln -s "$T/token-good" "$T/token-link"
# a token case stops at the image check (no such image) once the token is accepted: startup_cleanup's GET is the one API
# call, and the stub's auth=ok proves the token that arrived is the right one
api_ok()   { grep -q '^GET /repos/bitekas/agent-fleet/actions/runners?per_page=100&page=1 auth=ok' "$T/curl.log"; }
no_api()   { [[ ! -s "$T/curl.log" ]]; }
NOIMG="no-such-tag-$RANDOM"

begin token-file
run_case token-file "job 1 1" false "$EMPTY" "$NOIMG" -- --once
if has token-file "token: $T/token-good (root, mode 600)" && api_ok; then pass "the token file is used and its token reaches the API"; else out token-file; fail "token-file: the good file was not used"; fi
common token-file

refused() {  # refused <case> <file> <finding>: exit 1, the finding named, and no API call at all
    local c=$1 file=$2 finding=$3
    begin "$c"
    run_case "$c" "job 1 1" false "$EMPTY" "$I" FLEET_CI_TOKEN_FILE="$file" -- --once
    if [[ $(cat "$T/$c.rc") -eq 1 ]] && has "$c" "$file $finding; refusing to start" && no_api; then
        pass "$finding: exit 1, named, no API call"
    else
        out "$c"; fail "$c: rc $(cat "$T/$c.rc")"
    fi
    common "$c"
}
refused token-missing "$T/absent-token" "does not exist"
refused token-link "$T/token-link" "is a symbolic link, not the file itself"
refused token-mode "$T/token-644" "has mode 644, not 600"
refused token-owner "$T/token-other" "is owned by uid 65534, not root"
refused token-empty "$T/token-empty" "is empty"

begin token-mode-mutant
mkdir -p "$T/mut"; cp "$SUP" "$HERE/image.sh" "$T/mut/"
# shellcheck disable=SC2016  # the literal source line of supervisor.sh, `$mode` and all, not an expansion
MODE_CHECK='    [[ "$mode" == 600 ]] || refuse_token "has mode $mode, not 600"'
[[ $(grep -cxF -- "$MODE_CHECK" "$T/mut/supervisor.sh") -eq 1 ]] || nov "the mode check line is not in supervisor.sh exactly once; the mutant cannot be made"
grep -vxF -- "$MODE_CHECK" "$SUP" > "$T/mut/supervisor.sh"; chmod 755 "$T/mut/supervisor.sh"
SUPV="$T/mut/supervisor.sh"
run_case token-mode-mutant "job 1 1" false "$EMPTY" "$NOIMG" FLEET_CI_TOKEN_FILE="$T/token-644" -- --once
SUPV=$SUP
if has token-mode-mutant "token: $T/token-644" && api_ok; then
    pass "control: with only the mode check deleted the mode-644 file is accepted, so the refusal above is that check's"
else
    out token-mode-mutant; nov "control: the mutant without the mode check still did not accept the mode-644 file, so token-mode's refusal cannot be attributed to the mode check"
fi
common token-mode-mutant

if [[ $FAILS -eq 0 ]]; then echo "supervisor.test.sh: PASS ($CASES cases)"; exit 0; fi
echo "supervisor.test.sh: FAIL ($FAILS failed check(s))"
for f in "$T"/*.out; do echo "--- $f"; cat "$f"; done
exit 1

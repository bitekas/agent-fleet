#!/usr/bin/env bash
# Supervisor of the throwaway Linux CI runners of this repository. Runs as root in the Incus container fleet-ci, one
# instance per slot (systemd: fleet-ci-runner@<slot>.service). The playbook is
# .claude/skills/machine-setup/technical/ci-container.md; this file is its section 5.3 for this repository.
#
# Loop: mint a GitHub just-in-time (JIT) runner configuration, start ONE container from the job image with it, wait for
# the runner inside to take one job and exit, remove the container (`docker run --rm`), make sure the registration is
# gone, repeat. Nothing a job leaves behind reaches the next job: new container, new registration, clean filesystem.
#
#   supervisor.sh --slot N [--once] [--dry-run]
#   supervisor.sh --slot N --prepare
#
#   --slot N    the slot number, 1 to 99 (systemd passes the instance name); part of the runner, container and bridge
#               names
#   --once      one iteration, then exit
#   --dry-run   print the API request and the docker commands with every secret masked; create nothing (implies --once;
#               needs neither the token, docker nor the firewall, but DOES need the image file to resolve)
#   --prepare   check the firewall rules and create the slot's docker network if it is missing, then exit. Exit 0 when
#               both are in place.
#
# THE TOKEN is a fine-grained personal access token whose repository access is this repository only, with the
# repository permission "Administration: Read and write" (generate-jitconfig, the runner listing and the runner deletion
# need it, nothing else). It lives in /etc/fleet-ci/runner-supervisor.token and this script reads that file ITSELF, once,
# at start, refusing unless it is a regular file (not a link) owned by root with mode 600 and not empty: systemd's
# LoadCredential= does nothing in an unprivileged Incus container (the playbook, step 4.6), so the unit carries none.
# The journal names a refusal's finding, never the content. Neither the token nor the JIT blob is ever on a command line
# or in a log line: curl reads its Authorization header from a config on a pipe, docker reads the blob from a mode-600
# env file in the unit's private RuntimeDirectory.
# ACCEPTED: root in fleet-ci can read the token file and a running job's blob (`docker inspect`, /proc/<pid>/environ).
# The blob is single-use, and the runner removes it from its own environment before any job step runs.
#
# THE IMAGE: image.sh (installed beside this script) resolves the image file before EVERY container, so a rollout is
# `image.sh rollout <tag>` and takes effect at the next container of each slot; a running job keeps its image.
#
# TIMING: a container that has not been given a job is idle and costs nothing; it is recycled after IDLE_MAX, never when
# a job has started or has just been assigned (the container's log AND the API's busy flag, read right before the stop).
# From the runner's "Running job:" line on, the job has RUN_MAX.
#
# Test knobs (environment, unset under systemd): FLEET_CI_API, FLEET_CI_IMAGE_FILE, FLEET_CI_TOKEN_FILE,
# FLEET_CI_RUN_MAX, FLEET_CI_IDLE_MAX, FLEET_CI_POLL, FLEET_CI_BACKOFF. supervisor.test.sh drives the real loop through
# them against a stub API and a stub image.
set -euo pipefail

REPO=bitekas/agent-fleet
API=${FLEET_CI_API:-https://api.github.com}
# The Default runner group. generate-jitconfig requires a group id; 1 is the Default group of a repository.
RUNNER_GROUP_ID=1
# A JIT runner gets exactly these labels and nothing else, so the OS and architecture ones are listed beside the label
# the workflows name (.github/workflows/ci.yml, CONTRIBUTING.md section 9).
LABELS='["self-hosted","Linux","X64","agent-fleet-linux"]'
# Runner names are fleet-ci-linux-<slot>-<8 hex>. The dash after the slot is load-bearing for the startup cleanup's
# prefix match: it keeps slot 1 from matching slot 10, and from matching a dash-less name such as fleet-ci-linux-1,
# which a runner registered by hand may carry. No other runner of the repository starts with this prefix.
NAME_PREFIX=fleet-ci-linux
IMAGE_FILE=${FLEET_CI_IMAGE_FILE:-/etc/fleet-ci/image}
TOKEN_FILE=${FLEET_CI_TOKEN_FILE:-/etc/fleet-ci/runner-supervisor.token}
# ONE DOCKER NETWORK PER SLOT (fleet-ci-<slot>, bridge fleet-ci<slot>), with at most one container on it, so two jobs
# never share a bridge. Not enable_icc=false: Docker refuses it in an unprivileged Incus container (no br_netfilter),
# so traffic between two ports of one bridge never reaches iptables. Between two bridges it is routed through fleet-ci,
# where firewall.sh's egress chain drops it (172.16.0.0/12). The firewall matches every such bridge by fleet-ci+.
NETWORK_PREFIX=fleet-ci-
BRIDGE_PREFIX=fleet-ci
# Each job container's caps, for TWO slots in fleet-ci (limits.cpu=6, limits.memory=4GiB, limits.memory.swap=8GiB,
# limits.processes=2 x PIDS + 2000; install.sh checks the swap, the tasks and the CPUs against these).
# CPUS is a CFS quota inside fleet-ci's CPU set, a ceiling: one busy slot may use 3, two share the 6.
# MEMORY is the job's RAM; MEMORY_SWAP is Docker's --memory-swap, RAM AND swap together, so a job gets MEMORY_SWAP less
# MEMORY of swap. Equal values mean no swap. The job with all tests, the heaviest then, peaked at 1085 MiB with its page cache and
# 656 MiB without, and used no swap (measured 2026-12-16 under the runner, at these caps).
# PIDS: the pids controller counts threads, not processes; the cap is the heaviest job's measured pids.peak with a margin
# of about three: the job with all tests peaked at 358 tasks under the runner (measured 2026-12-16).
# A job's /dev/shm stays Docker's 64 MiB: Playwright starts Chromium with --disable-dev-shm-usage, and Xvfb's shared
# memory is System V IPC, not /dev/shm; the browser tests pass at 64 MiB (measured 2026-12-16).
CPUS=3
MEMORY=2g
MEMORY_SWAP=6g
PIDS=1000
# RUN_MAX: seconds from "Running job:". A backstop above GitHub's own timeout, never the timeout itself:
#   45 min  the longest timeout-minutes of a job on this label (ci.yml `test-part`)
# +  5 min  the cancellation timeout during which a cancelled job still runs its `if: always()` steps
# + 15 min  margin
# Raising a job's timeout-minutes means raising this too, or the supervisor kills the job first, without a verdict. The gate
# tests/gates/workflow-safety.test.sh reads the next line and fails when it is less than those 20 minutes above any such job.
RUN_MAX=${FLEET_CI_RUN_MAX:-$((65 * 60))}
IDLE_MAX=${FLEET_CI_IDLE_MAX:-$((23 * 60 * 60))}   # seconds, while no job has been assigned
POLL=${FLEET_CI_POLL:-10}
BACKOFF=${FLEET_CI_BACKOFF:-30}
FAIL_ALERT_AFTER=10                    # consecutive generate-jitconfig failures before an error line goes to the journal
FAIL_ALERT_EVERY=3600                  # ... at most this often (seconds)
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

slot=""
once=0
dry=0
prepare=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --slot) slot=${2:-}; shift 2 ;;
        --once) once=1; shift ;;
        --dry-run) dry=1; once=1; shift ;;
        --prepare) prepare=1; shift ;;
        *) echo "usage: $0 --slot N [--once] [--dry-run] | $0 --slot N --prepare" >&2; exit 2 ;;
    esac
done
# 1-99: the bridge name fleet-ci<slot> must fit the kernel's 15-character interface names
[[ "$slot" =~ ^[1-9][0-9]?$ ]] || { echo "--slot N (a number from 1 to 99) is required" >&2; exit 2; }
NETWORK="$NETWORK_PREFIX$slot"
BRIDGE="$BRIDGE_PREFIX$slot"

log() { printf '%s supervisor[%s]: %s\n' "$(date -u +%FT%TZ)" "$slot" "$*"; }

token=""
if [[ $dry -eq 0 ]]; then
    command -v docker > /dev/null || { echo "docker is not installed" >&2; exit 1; }
    command -v iptables > /dev/null || { echo "iptables is not installed" >&2; exit 1; }
fi
# refuse_token FINDING: the token file cannot be used; says why, never what it holds
refuse_token() { log "ERROR: $TOKEN_FILE $1; refusing to start"; exit 1; }
if [[ $dry -eq 0 && $prepare -eq 0 ]]; then
    [[ -e "$TOKEN_FILE" || -L "$TOKEN_FILE" ]] || refuse_token "does not exist"
    [[ ! -L "$TOKEN_FILE" ]] || refuse_token "is a symbolic link, not the file itself"
    [[ -f "$TOKEN_FILE" ]] || refuse_token "is not a regular file"
    owner=$(stat -c %u "$TOKEN_FILE") || refuse_token "cannot be inspected"   # linux-only: runs in the Linux CI container
    mode=$(stat -c %a "$TOKEN_FILE") || refuse_token "cannot be inspected"    # linux-only: runs in the Linux CI container
    [[ "$owner" == 0 ]] || refuse_token "is owned by uid $owner, not root"
    [[ "$mode" == 600 ]] || refuse_token "has mode $mode, not 600"
    [[ -s "$TOKEN_FILE" ]] || refuse_token "is empty"
    token=$(< "$TOKEN_FILE")
    log "token: $TOKEN_FILE (root, mode 600)"
fi
command -v jq > /dev/null || { echo "jq is not installed" >&2; exit 1; }
command -v curl > /dev/null || { echo "curl is not installed" >&2; exit 1; }
[[ -x "$HERE/image.sh" ]] || { echo "$HERE/image.sh is missing (it resolves the image file)" >&2; exit 1; }

# a private tmpfs directory for the env file (systemd RuntimeDirectory), else a mode-700 temp dir
umask 077
if [[ -n "${RUNTIME_DIRECTORY:-}" ]]; then
    work=${RUNTIME_DIRECTORY%%:*}
else
    work=$(mktemp -d)
    trap 'rm -rf "$work"' EXIT
fi

name=""        # the container name of the current iteration
runner_id=""   # the runner registration of the current iteration
envfile=""
fails=0        # consecutive generate-jitconfig failures
last_alert=0

# api METHOD PATH [JSON-BODY]: prints the response body; returns non-zero on a transport or HTTP error.
# The token travels in a curl config read from a pipe, not on the command line.
api() {
    local method=$1 path=$2 body=${3:-}
    local args=(-sS --fail-with-body --max-time 30 -X "$method"
        -H 'Accept: application/vnd.github+json' -H 'X-GitHub-Api-Version: 2022-11-28')
    if [[ -n "$body" ]]; then args+=(-H 'Content-Type: application/json' --data-binary "$body"); fi
    curl "${args[@]}" -K <(printf 'header = "Authorization: Bearer %s"\n' "$token") "$API$path"
}

delete_runner() {
    # $1 must be numeric before it is put in a URL
    [[ "$1" =~ ^[0-9]+$ ]] || return 1
    api DELETE "/repos/$REPO/actions/runners/$1" > /dev/null 2>&1
}

cleanup_iteration() {
    # the container (normally already gone through --rm), the env file, and the registration if it still exists
    if [[ -n "$name" && $dry -eq 0 ]]; then docker rm -f "$name" > /dev/null 2>&1 || true; fi
    if [[ -n "$envfile" ]]; then rm -f "$envfile"; envfile=""; fi
    if [[ -n "$runner_id" && $dry -eq 0 ]]; then
        # a registration outlives the runner that ran its job, and a 404 (already gone) is not an error
        if delete_runner "$runner_id"; then log "deleted runner registration $runner_id"; fi
    fi
    name=""; runner_id=""
}

on_term() {
    log "stopping"
    if [[ -n "$name" && $dry -eq 0 ]]; then docker stop -t 30 "$name" > /dev/null 2>&1 || true; fi
    cleanup_iteration
    exit 0
}
trap on_term TERM INT

# did the runner in container $1 log that it started a job? (captured first: `docker logs | grep -q` can die of SIGPIPE
# under pipefail)
job_logged() {
    local logs
    logs=$(docker logs "$1" 2>&1 || true)
    [[ "$logs" == *"Running job:"* ]]
}

# sleeps in a way a trapped signal interrupts
nap() { sleep "$1" & wait $! || true; }

# Before the loop: containers a previous (crashed) supervisor of this slot left behind, and offline registrations of
# this slot.
startup_cleanup() {
    local ids id page offline resp
    if [[ $dry -eq 1 ]]; then
        echo "startup: docker ps -aq --filter label=fleet-ci.slot=$slot | xargs docker rm -f"
        echo "startup: GET $API/repos/$REPO/actions/runners (paged), DELETE every offline runner named $NAME_PREFIX-$slot-* (numeric id only)"
        return 0
    fi
    ids=$(docker ps -aq --filter "label=fleet-ci.slot=$slot" 2> /dev/null || true)
    if [[ -n "$ids" ]]; then
        log "removing leftover containers of this slot: $(echo "$ids" | tr '\n' ' ')"
        # shellcheck disable=SC2086
        docker rm -f $ids > /dev/null 2>&1 || true
    fi
    for page in 1 2 3 4 5; do
        resp=$(api GET "/repos/$REPO/actions/runners?per_page=100&page=$page") || { log "startup: could not list runners (not fatal)"; break; }
        offline=$(jq -r --arg prefix "$NAME_PREFIX-$slot-" '.runners[] | select((.name | startswith($prefix)) and .status == "offline") | .id' <<< "$resp") || offline=""
        for id in $offline; do
            if delete_runner "$id"; then log "startup: deleted offline runner $id"; fi
        done
        [[ "$(jq '.runners | length' <<< "$resp")" -ge 100 ]] || break
    done
    return 0
}

# the firewall check, then the slot's docker network (its own bridge, named so the firewall's fleet-ci+ match covers it)
ensure_network() {
    if [[ $dry -eq 1 ]]; then
        echo "firewall: iptables -C DOCKER-USER -i $BRIDGE_PREFIX+ -j FLEET-CI-EGRESS and iptables -C INPUT -i $BRIDGE_PREFIX+ -j FLEET-CI-INPUT must both hold, else no container starts"
        echo "network: docker network create --driver bridge --opt com.docker.network.bridge.name=$BRIDGE $NETWORK   (if missing)"
        return 0
    fi
    # iptables -C exits 0 when the rule exists. A non-zero exit is classified by its MESSAGE, never its code:
    # iptables-nft 1.8.11 exits 2 "Chain '...' does not exist" with the firewall stopped, 1 "Bad rule (does a matching
    # rule exist in that chain?)" with a jump gone, and also 1 "Failed to initialize nft: Address family not supported by
    # protocol" when it cannot run at all (no AF_NETLINK). Either way no container starts; the message says which.
    local chain target rc spec err
    for spec in "DOCKER-USER FLEET-CI-EGRESS" "INPUT FLEET-CI-INPUT"; do
        read -r chain target <<< "$spec"
        rc=0
        err=$(iptables -C "$chain" -i "$BRIDGE_PREFIX+" -j "$target" 2>&1) || rc=$?
        [[ $rc -eq 0 ]] && continue
        if [[ "$err" == *"does not exist"* || "$err" == *"does a matching rule exist"* ]]; then
            log "ERROR: the egress firewall rule $chain -> $target is missing (is fleet-ci-firewall.service running?); refusing to start containers"; return 1
        fi
        log "ERROR: 'iptables -C $chain' could not run (exit $rc): ${err%%$'\n'*}; refusing to start containers"; return 1
    done
    if ! docker network inspect "$NETWORK" > /dev/null 2>&1; then
        docker network create --driver bridge \
            --opt "com.docker.network.bridge.name=$BRIDGE" "$NETWORK" > /dev/null || { log "ERROR: cannot create the docker network $NETWORK"; return 1; }
        log "created docker network $NETWORK"
    fi
}

# One container, start to finish. Returns 0 when it ran a normal course, 1 on any failure (the caller backs off).
# Written with explicit status checks: inside `iteration || ...` bash ignores `set -e`.
iteration() {
    local image image_id="" rand rname body resp jit cid

    image=$("$HERE/image.sh" resolve "$IMAGE_FILE") || { log "ERROR: $IMAGE_FILE does not resolve"; return 1; }
    # an image that is not in the local store would make docker try a pull and fail: refuse BEFORE a registration is
    # minted
    if [[ $dry -eq 0 ]]; then
        image_id=$(docker image inspect --format '{{.Id}}' "$image" 2> /dev/null) || { log "ERROR: image $image is not in the local store; not minting a registration"; return 1; }
    fi

    rand=$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n') || return 1
    rname="$NAME_PREFIX-$slot-$rand"
    name="fleet-ci-$slot-$rand"
    body=$(jq -cn --arg name "$rname" --argjson gid "$RUNNER_GROUP_ID" --argjson labels "$LABELS" \
        '{name: $name, runner_group_id: $gid, labels: $labels, work_folder: "_work"}') || return 1
    envfile="$work/jit-$slot.env"

    # No capabilities, no host mount, no docker socket, no host network; the slot's own network only (firewall.sh).
    local run=(docker run -d --rm --init --name "$name" --label "fleet-ci.slot=$slot"
        --network "$NETWORK"
        --memory "$MEMORY" --memory-swap "$MEMORY_SWAP" --cpus "$CPUS" --pids-limit "$PIDS"
        --cap-drop ALL --security-opt no-new-privileges
        --log-driver json-file --log-opt max-size=10m --log-opt max-file=2
        --env-file "$envfile"
        "$image" ./run.sh)

    if [[ $dry -eq 1 ]]; then
        echo "image: $IMAGE_FILE -> $image"
        echo "POST $API/repos/$REPO/actions/runners/generate-jitconfig"
        echo "  Authorization: Bearer ***"
        echo "  body: $body"
        echo "env file (mode 600, $envfile): ACTIONS_RUNNER_INPUT_JITCONFIG=***"
        echo "  ${run[*]}"
        echo "then every ${POLL}s: no limit while idle (recycle after ${IDLE_MAX}s unless a job started or the runner is busy);"
        echo "  from the log line 'Running job:' on, docker stop after ${RUN_MAX}s"
        echo "afterwards: docker rm -f $name; DELETE $API/repos/$REPO/actions/runners/<id> (404 is fine)"
        name=""
        return 0
    fi

    log "requesting a JIT configuration for $rname"
    if ! resp=$(api POST "/repos/$REPO/actions/runners/generate-jitconfig" "$body"); then
        fails=$((fails + 1))
        log "ERROR: generate-jitconfig failed ($fails in a row)"
        if (( fails >= FAIL_ALERT_AFTER )) && (( last_alert == 0 || SECONDS - last_alert >= FAIL_ALERT_EVERY )); then
            last_alert=$((SECONDS > 0 ? SECONDS : 1))
            logger -p user.err -t fleet-ci-runner "slot $slot: $fails consecutive generate-jitconfig failures: the Linux CI runners cannot start (token, network or GitHub)" || true
        fi
        name=""
        return 1
    fi
    fails=0
    runner_id=$(jq -r '.runner.id // empty' <<< "$resp") || runner_id=""
    jit=$(jq -r '.encoded_jit_config // empty' <<< "$resp") || jit=""
    resp=""
    if [[ -z "$runner_id" || -z "$jit" ]]; then log "ERROR: unexpected generate-jitconfig response"; runner_id=""; name=""; return 1; fi

    if ! printf 'ACTIONS_RUNNER_INPUT_JITCONFIG=%s\n' "$jit" > "$envfile"; then jit=""; log "ERROR: cannot write the env file"; cleanup_iteration; return 1; fi
    jit=""

    log "starting $name from $image (${image_id:7:12}, runner $runner_id)"
    if ! cid=$("${run[@]}" 2>&1); then
        log "ERROR: docker run failed: $cid"; cleanup_iteration; return 1
    fi

    local started=$SECONDS job_started=0 job_at=0 why=""
    while true; do
        nap "$POLL"
        # --rm: a container that exited is gone
        if ! docker inspect -f '{{.State.Running}}' "$name" > /dev/null 2>&1; then why="exited"; break; fi
        if [[ $job_started -eq 0 ]] && job_logged "$name"; then
            job_started=1; job_at=$SECONDS; log "$name started a job"
        fi
        if [[ $job_started -eq 1 ]]; then
            if (( SECONDS - job_at > RUN_MAX )); then
                log "$name: the job passed ${RUN_MAX}s, stopping it"; docker stop -t 30 "$name" > /dev/null 2>&1 || true; why="job timeout"; break   # linux-only: the CI container runs this; the gate reads the quoted word as a command
            fi
        elif (( SECONDS - started > IDLE_MAX )); then
            # idle for IDLE_MAX: recycle, unless a job has just been assigned (log line, then the API's busy flag, then
            # the log line again)
            if job_logged "$name"; then continue; fi
            if [[ "$(api GET "/repos/$REPO/actions/runners/$runner_id" 2> /dev/null | jq -r '.busy' 2> /dev/null)" != "false" ]]; then
                # busy, or the API did not answer: do not risk killing a job; look again next time
                continue
            fi
            if job_logged "$name"; then continue; fi
            log "$name idle for ${IDLE_MAX}s, recycling"; docker stop -t 30 "$name" > /dev/null 2>&1 || true; why="recycled"; break
        fi
    done
    log "container $name ended ($why) after $((SECONDS - started)) s"
    cleanup_iteration
    # a container that dies at once (bad image, refused configuration) must not become a hot loop
    if [[ "$why" == "exited" ]] && (( SECONDS - started < 20 )); then return 1; fi
    return 0
}

if [[ $prepare -eq 1 ]]; then
    if ensure_network; then log "firewall rules in place; network $NETWORK (bridge $BRIDGE) exists"; exit 0; fi
    exit 1
fi

log "started (slot $slot, dry-run=$dry)"
if ! ensure_network; then nap "$BACKOFF"; exit 1; fi   # systemd restarts us (RestartSec)
startup_cleanup
while true; do
    st=0
    iteration || st=$?
    if [[ $st -ne 0 ]]; then
        cleanup_iteration
        if [[ $once -eq 1 ]]; then exit 1; fi
        log "backing off ${BACKOFF}s"
        nap "$BACKOFF"
        continue
    fi
    if [[ $once -eq 1 ]]; then exit 0; fi
done

#!/usr/bin/env bash
# The job image's lifecycle inside the Incus container fleet-ci (the playbook .claude/skills/machine-setup/technical/
# ci-container.md, section 5.2): build it, say which one the runners use, roll forward and back, prune old ones. Root
# (it talks to the Docker daemon). One tool, one mode per job:
#
#   image.sh build [<dir>]       build the Dockerfile in <dir> (default: this script's directory), which must also hold
#                                SOURCE_COMMIT (the full git sha the files came from; the delivery command, the
#                                playbook's step 6.1, writes it). Tags the image
#                                fleet-ci-runner:ci-linux-<YYYY.MM.DD>-<sha, 9 hex> and refuses a tag that already
#                                exists. Changes nothing the runners use: see `rollout`.
#   image.sh resolve [<file>]    print the Docker reference the image file names (default /etc/fleet-ci/image); exit 1
#                                on a missing, empty or malformed file. supervisor.sh calls this before every container,
#                                so this function is the ONE parser of the image file.
#   image.sh rollout <value>     make <value> the image of the NEXT container (running jobs are not touched): the
#                                current value moves to image.previous. Refuses a value that does not resolve to an
#                                image present in the local store.
#   image.sh rollback            swap image and image.previous.
#   image.sh prune               remove every fleet-ci-runner image except the current and the previous one, dangling
#                                images, and build cache unused for 7 days. Refuses to remove anything when the image
#                                file does not resolve. Never forces: an image a container still uses stays. Run daily by
#                                fleet-ci-prune-images.timer.
#   image.sh status              the current and previous values, and the local images.
#
# The image file holds ONE line, in one of three forms:
#   ci-linux-2026.12.16-0123abcde    a tag of the local repository fleet-ci-runner (what `rollout` is normally given)
#   sha256:<64 hex>                  a local image ID
#   fleet-ci-runner@sha256:<64 hex>  a registry digest: resolves only once images come from a registry (a locally
#                                    built image has no repository digest)
set -euo pipefail

IMAGE_REPO=fleet-ci-runner
ETC=/etc/fleet-ci
IMAGE_FILE=${FLEET_CI_IMAGE_FILE:-$ETC/image}
PREVIOUS_FILE=${FLEET_CI_PREVIOUS_FILE:-$ETC/image.previous}
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

die() { echo "image.sh: $*" >&2; exit 1; }

# value -> docker reference; returns 1 (with a message) on a malformed value
ref_of() {
    local v=$1
    if [[ "$v" =~ ^sha256:[0-9a-f]{64}$ ]]; then
        printf '%s\n' "$v"
    elif [[ "$v" =~ ^${IMAGE_REPO}@sha256:[0-9a-f]{64}$ ]]; then
        printf '%s\n' "$v"
    elif [[ "$v" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$ ]]; then
        printf '%s:%s\n' "$IMAGE_REPO" "$v"
    else
        echo "image.sh: '$v' is neither a tag, an image ID (sha256:<64 hex>) nor $IMAGE_REPO@sha256:<64 hex>" >&2
        return 1
    fi
}

# file -> docker reference
resolve_file() {
    local f=$1 v
    [[ -s "$f" ]] || { echo "image.sh: $f is missing or empty" >&2; return 1; }
    v=$(head -n 1 "$f" | tr -d '[:space:]')
    ref_of "$v"
}

# docker reference -> local image ID, or nothing
image_id() { docker image inspect --format '{{.Id}}' "$1" 2> /dev/null || true; }

cmd_build() {
    local dir=${1:-$HERE} commit tag ref started
    [[ -f "$dir/Dockerfile" ]] || die "no Dockerfile in $dir"
    [[ -s "$dir/SOURCE_COMMIT" ]] || die "no SOURCE_COMMIT in $dir: deliver the files with the git archive command of the playbook's step 6.1, which writes it"
    commit=$(tr -d '[:space:]' < "$dir/SOURCE_COMMIT")
    [[ "$commit" =~ ^[0-9a-f]{40}$ ]] || die "SOURCE_COMMIT does not hold a 40-hex git sha"
    docker buildx version > /dev/null 2>&1 || die "docker buildx is not installed (install.sh installs docker-buildx)"
    tag="ci-linux-$(date -u +%Y.%m.%d)-${commit:0:9}"
    ref="$IMAGE_REPO:$tag"
    [[ -z "$(image_id "$ref")" ]] || die "$ref already exists; a tag names one build for its whole life (build again tomorrow, or remove it first with: docker image rm $ref)"
    started=$SECONDS
    echo "building $ref from $dir (commit $commit)"
    docker buildx build --load --progress plain \
        --build-arg "SOURCE_COMMIT=$commit" \
        --tag "$ref" "$dir"
    echo "built $ref in $((SECONDS - started)) s"
    echo "  id:   $(image_id "$ref")"
    echo "  size: $(docker image inspect --format '{{.Size}}' "$ref" | numfmt --to=iec)"
    echo "the runners still use $(head -n 1 "$IMAGE_FILE" 2> /dev/null || echo '<no image file>'); to switch the next containers:"
    echo "  $0 rollout $tag"
}

cmd_resolve() {
    resolve_file "${1:-$IMAGE_FILE}"
}

cmd_rollout() {
    local v=${1:-} ref
    [[ -n "$v" ]] || die "usage: $0 rollout <tag | sha256:<id> | $IMAGE_REPO@sha256:<digest>>"
    ref=$(ref_of "$v") || exit 1
    [[ -n "$(image_id "$ref")" ]] || die "$ref is not in the local image store; build it first"
    install -d -m 755 "$(dirname "$IMAGE_FILE")"
    if [[ -s "$IMAGE_FILE" ]]; then
        if [[ "$(head -n 1 "$IMAGE_FILE" | tr -d '[:space:]')" == "$v" ]]; then echo "already current: $v"; return 0; fi
        cp "$IMAGE_FILE" "$PREVIOUS_FILE.new" && mv "$PREVIOUS_FILE.new" "$PREVIOUS_FILE"
    fi
    printf '%s\n' "$v" > "$IMAGE_FILE.new" && mv "$IMAGE_FILE.new" "$IMAGE_FILE"
    echo "current: $v (the next container of every slot uses it)"
    echo "previous: $(head -n 1 "$PREVIOUS_FILE" 2> /dev/null || echo '<none>')"
}

cmd_rollback() {
    local prev cur
    [[ -s "$PREVIOUS_FILE" ]] || die "$PREVIOUS_FILE is missing or empty: nothing to roll back to"
    prev=$(head -n 1 "$PREVIOUS_FILE" | tr -d '[:space:]')
    [[ -n "$(image_id "$(ref_of "$prev")")" ]] || die "the previous image ($prev) is not in the local store any more"
    cur=$(head -n 1 "$IMAGE_FILE" 2> /dev/null | tr -d '[:space:]' || true)
    printf '%s\n' "$prev" > "$IMAGE_FILE.new" && mv "$IMAGE_FILE.new" "$IMAGE_FILE"
    if [[ -n "$cur" ]]; then printf '%s\n' "$cur" > "$PREVIOUS_FILE.new" && mv "$PREVIOUS_FILE.new" "$PREVIOUS_FILE"; fi
    echo "current: $prev   previous: ${cur:-<none>}"
}

cmd_prune() {
    local cur_ref cur_id prev_id="" id ref removed=0
    cur_ref=$(resolve_file "$IMAGE_FILE") || die "refusing to prune: the image file does not resolve, so the current image is unknown"
    cur_id=$(image_id "$cur_ref")
    [[ -n "$cur_id" ]] || die "refusing to prune: the current image $cur_ref is not in the local store"
    if [[ -s "$PREVIOUS_FILE" ]]; then
        prev_id=$(image_id "$(resolve_file "$PREVIOUS_FILE" 2> /dev/null || echo none)")
    fi
    # every tag of the repository, with its image ID
    while read -r ref id; do
        [[ -n "$ref" ]] || continue
        id=$(image_id "$ref")
        if [[ "$id" == "$cur_id" || ( -n "$prev_id" && "$id" == "$prev_id" ) ]]; then continue; fi
        if docker image rm "$ref" > /dev/null 2>&1; then
            echo "removed $ref"; removed=$((removed + 1))
        else
            echo "kept $ref (in use, or removal refused)"
        fi
    done < <(docker image ls --format '{{.Repository}}:{{.Tag}} {{.ID}}' "$IMAGE_REPO" | grep -v ':<none> ' || true)
    docker image prune -f > /dev/null
    docker buildx prune -f --filter until=168h > /dev/null 2>&1 || echo "build cache prune did not run (docker buildx missing?)"
    echo "pruned: $removed tag(s) removed; kept current ${cur_id:7:12}${prev_id:+ and previous ${prev_id:7:12}}"
}

cmd_status() {
    echo "current:  $(head -n 1 "$IMAGE_FILE" 2> /dev/null || echo '<none>')  -> $(resolve_file "$IMAGE_FILE" 2> /dev/null || echo '<unresolved>')"
    echo "previous: $(head -n 1 "$PREVIOUS_FILE" 2> /dev/null || echo '<none>')"
    docker image ls "$IMAGE_REPO"
}

mode=${1:-}
[[ $# -gt 0 ]] && shift
case "$mode" in
    build) cmd_build "$@" ;;
    resolve) cmd_resolve "$@" ;;
    rollout) cmd_rollout "$@" ;;
    rollback) cmd_rollback ;;
    prune) cmd_prune ;;
    status) cmd_status ;;
    *) echo "usage: $0 build [<dir>] | resolve [<file>] | rollout <value> | rollback | prune | status" >&2; exit 2 ;;
esac

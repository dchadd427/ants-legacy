#!/usr/bin/env bash
# The CI runner of the work repository, on the maintainer's Mac: a Linux GitHub Actions runner in a Docker container on Docker Desktop (every job of the files of .github/workflows says
# `runs-on: [self-hosted, linux, ants-mac]`). docs/private/WORKFLOW_DEPLOY.md, "CI on the maintainer's Mac", is the home of the steps and of what to do when it does not run.
#
#   tools/private/runner_mac.sh start [--count N]   register N runners (default 1: Docker Desktop's 8 GB fit one job at a time) and start their containers. The registration token of the repository (Settings > Actions > Runners >
#                                                   New self-hosted runner) is asked for with nothing shown as you type, or read from the standard input (`pbpaste | tools/private/runner_mac.sh start`);
#                                                   it is never an argument (an argument stays in the shell's history and in the list of processes)
#   tools/private/runner_mac.sh update [--force]    start the containers again from the pinned image (they keep their registration: no token)
#   tools/private/runner_mac.sh stop [--remove]     stop the containers (`start` or Docker Desktop starts them again); --remove deletes them, their volumes (the compiler cache) and builders (the image cache)
#   tools/private/runner_mac.sh status              what runs, what each runner does, and what Docker Desktop gives them
#   tools/private/runner_mac.sh doctor              whether a container sees a file of the Mac in the folders that Docker Desktop shares by default (it must see none), and its memory; exit 1 if wrong
#   tools/private/runner_mac.sh prune               cut the build cache of the runners' builders and of Docker's own to 20 GB each (ANTS_RUNNER_CACHE_CAP), and say what Docker holds (not the compiler cache)
#
# Each runner is a container `ants-ci-runner-K` of the image that tools/private/runner/Dockerfile pins by tag and digest (myoung34/github-runner: Ubuntu 24.04, as the jobs' `ubuntu-latest` was; the
# Docker CLI, buildx and compose are in it) with
#   - the host's Docker socket (the jobs build and run images on Docker Desktop: whoever runs a job runs code with the rights of Docker Desktop's VM and of every folder that it shares, so none is shared:
#     `doctor`; no job mounts a folder of its workspace into a container),
#   - a named volume `ants-ci-work-K` for its work folder and one, `ants-ci-state-K`, for its registration, so that a restart or an update needs no token. The work volume holds the jobs' compiler cache too
#     (`/_work/_ccache`, outside the checkout, which the workflows cap), so that it lives from run to run,
#   - `--restart unless-stopped` (Docker Desktop starts it when it starts), and the labels self-hosted, Linux, the architecture, and ants-mac.
# The jobs build the images with a builder of the runner's own (`ants-builder-ants-mac-K`): Docker's host runs it as the container `buildx_buildkit_ants-builder-ants-mac-K0` with a volume of the same name
# and `_state`, which holds the layer cache and the cache mounts of the Dockerfiles. It stays through `stop` and `update`, and `stop --remove` deletes it.
# The registration token is good for one hour and is used once: it goes to a throwaway container through the environment (never an argument, a file or the log, and `docker run --rm`
# keeps nothing of it), and the containers that stay have none. The jobs are not ephemeral: the image can only register again after each job with a long-lived personal access token,
# which this script does not keep. The runners share no work folder, builder or name, and the workflow's images and containers carry the number of their run: two runs do not meet.
#
# Settings by environment variable: ANTS_RUNNER_IMAGE (default: the image of tools/private/runner/Dockerfile), ANTS_RUNNER_REPO (the address of this repository), ANTS_RUNNER_PLATFORM (empty:
# the Mac's own, arm64 on Apple silicon; linux/amd64 runs the x86-64 build under emulation, slower, and what GitHub's own machines were), ANTS_RUNNER_CACHE_CAP (default 20gb);
# ANTS_RUNNER_HOST_ROOT is for the test only (a stand-in for the Mac's folders that `doctor` looks in).
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
IMAGE="${ANTS_RUNNER_IMAGE:-$(sed -n 's/^FROM[[:space:]]\{1,\}\([^[:space:]]\{1,\}\).*/\1/p' "$here/runner/Dockerfile" 2>/dev/null | head -n 1 || true)}"
REPO_URL="${ANTS_RUNNER_REPO:-https://github.com/dchadd427/ants-server}"
PLATFORM="${ANTS_RUNNER_PLATFORM:-}"
CACHE_CAP="${ANTS_RUNNER_CACHE_CAP:-20gb}"
PREFIX="ants-ci-runner"
LABELS="ants-mac"                       # (the runner adds self-hosted, Linux and the architecture itself)
SHARED_BY_DEFAULT="/Users /Volumes /private /tmp /var/folders"     # (the folders that Docker Desktop for Mac shares until it is told not to)
HOST_ROOT="${ANTS_RUNNER_HOST_ROOT:-}"
MIN_MEMORY=8053063680                   # (bytes, 7.5 GiB: Docker Desktop's 8 GB setting reports about 7.7 GiB, which fits one runner; a 7 GB one reports about 6.75, which does not)
COUNT=1
TOKEN=""
MARKER_TMP=""                           # (the files that `doctor` makes on the Mac to look for, and removes: in /private/tmp and in the user's temporary folder under /var/folders)
MARKER_TEMP=""

die() { echo "runner_mac.sh: $*" >&2; exit 1; }

usage() { sed -n '5,12p' "$0" | sed 's/^# \{0,1\}//'; }

need_docker() {
    [ -n "$IMAGE" ] || die "no runner image: tools/private/runner/Dockerfile has no FROM line, and ANTS_RUNNER_IMAGE is not set"
    command -v docker >/dev/null 2>&1 || die "docker is not installed: install Docker Desktop first"
    docker info >/dev/null 2>&1 || die "Docker Desktop is not running: open it, wait until it says it is running, and run this again"
}

# `${platform[@]+"${platform[@]}"}` is an empty list when there is no platform: the Mac's bash 3.2 stops on an empty array under `set -u` otherwise
set_platform() {
    platform=()
    if [ -n "$PLATFORM" ]; then platform=(--platform "$PLATFORM"); fi
}

names() {                                # the runners that exist, running or not
    docker ps -a --filter "name=^${PREFIX}-[0-9]+\$" --format '{{.Names}}' | sort
}

busy() {                                 # a job is running in this container (its worker process is there)
    docker top "$1" 2>/dev/null | grep -q Runner.Worker
}

is_registered() {                        # the state volume of runner K holds a registration
    docker run --rm --entrypoint test -v "ants-ci-state-$1:/runner-state" "$IMAGE" -f /runner-state/.runner
}

# One throwaway container: the image's own entrypoint registers the runner, saves what it needs to the state volume, and runs `true` instead of the listener.
register() {
    local k="$1"
    local -a platform
    set_platform
    RUNNER_TOKEN="$TOKEN" docker run --rm ${platform[@]+"${platform[@]}"} \
        -e RUNNER_TOKEN -e "REPO_URL=$REPO_URL" -e "RUNNER_NAME=ants-mac-$k" -e "RANDOM_RUNNER_SUFFIX=false" -e "LABELS=$LABELS" \
        -e "CONFIGURED_ACTIONS_RUNNER_FILES_DIR=/runner-state" -e "DISABLE_AUTOMATIC_DEREGISTRATION=true" \
        -v "ants-ci-state-$k:/runner-state" -v "ants-ci-work-$k:/_work" \
        "$IMAGE" true
}

# The container that stays: it has no token, its registration is in the state volume.
launch() {
    local k="$1"
    local -a platform
    set_platform
    docker run -d --restart unless-stopped --name "${PREFIX}-$k" ${platform[@]+"${platform[@]}"} \
        -e "REPO_URL=$REPO_URL" -e "RUNNER_NAME=ants-mac-$k" -e "RANDOM_RUNNER_SUFFIX=false" -e "LABELS=$LABELS" \
        -e "CONFIGURED_ACTIONS_RUNNER_FILES_DIR=/runner-state" -e "DISABLE_AUTOMATIC_DEREGISTRATION=true" \
        -v /var/run/docker.sock:/var/run/docker.sock \
        -v "ants-ci-state-$k:/runner-state" -v "ants-ci-work-$k:/_work" \
        "$IMAGE" >/dev/null
}

# The token, from the keyboard (nothing is shown as you type) or from the standard input; never from the command line.
ask_token() {
    printf 'Registration token (Settings > Actions > Runners > New self-hosted runner; nothing is shown as you type): ' >&2
    IFS= read -rs TOKEN || TOKEN=""
    printf '\n' >&2
    TOKEN="${TOKEN//[[:space:]]/}"
}

cmd_start() {
    local k need_token=""
    while [ $# -gt 0 ]; do
        case "$1" in
            --count) [ $# -ge 2 ] || die "--count needs a number"; COUNT="$2"; shift 2 ;;
            -*) die "unknown option ${1%%=*} (and the token is never an argument)" ;;
            *) die "the token is never an argument (it would stay in the shell's history and in the list of processes): run \`start\` and paste it when asked, or pipe it in: pbpaste | $0 start" ;;
        esac
    done
    case "$COUNT" in [1-4]) ;; *) die "--count is a number from 1 to 4" ;; esac
    if [ "$COUNT" -gt 1 ]; then echo "NOTE: $COUNT runners compile side by side, and Docker Desktop's 8 GB fit one: give it more memory (Settings > Resources > Memory) before the jobs start" >&2; fi
    need_docker
    docker pull "$IMAGE" >/dev/null
    for k in $(seq 1 "$COUNT"); do
        if ! is_registered "$k" 2>/dev/null; then need_token=1; fi
    done
    if [ -n "$need_token" ]; then ask_token; fi
    [ -z "$need_token" ] || [ -n "$TOKEN" ] || die "no token"
    for k in $(seq 1 "$COUNT"); do
        if [ "$(docker ps -a --filter "name=^${PREFIX}-$k\$" --format '{{.Names}}')" = "${PREFIX}-$k" ]; then
            docker start "${PREFIX}-$k" >/dev/null
            echo "runner $k: was there, started"
            continue
        fi
        if ! is_registered "$k" 2>/dev/null; then
            echo "runner $k: registering ..."
            register "$k" >/dev/null || die "runner $k did not register (is the token older than an hour, or the token of another repository?)"
        fi
        launch "$k"
        echo "runner $k: started"
    done
    TOKEN=""
    echo "Done. Settings > Actions > Runners lists ants-mac-1 and the others as Idle within a minute; \`$0 status\` says what each one does, and \`$0 doctor\` what Docker Desktop shares with them."
}

cmd_update() {
    local name k
    need_docker
    [ -n "$(names)" ] || die "there is no runner: start one first"
    for name in $(names); do
        if busy "$name" && [ "${1:-}" != "--force" ]; then die "$name is running a job: wait for it, or pass --force"; fi
    done
    docker pull "$IMAGE" >/dev/null
    for name in $(names); do
        k="${name#"${PREFIX}-"}"
        docker rm -f "$name" >/dev/null
        launch "$k"
        echo "$name: started from the pinned image"
    done
}

# The builder of runner K, removed by the names that Docker's host knows it by (the builder's own configuration is inside the runner's container, which `update` replaces and `stop` stops): the
# container of BuildKit and its volume, which holds the cache.
remove_builder() {
    local node="buildx_buildkit_ants-builder-ants-mac-${1}0"
    if [ -n "$(docker ps -a --filter "name=^${node}\$" --format '{{.Names}}')" ]; then
        docker rm -f "$node" >/dev/null || echo "$node: could not be removed" >&2
    fi
    if [ -n "$(docker volume ls -q --filter "name=^${node}_state\$")" ]; then
        docker volume rm "${node}_state" >/dev/null || echo "${node}_state: could not be removed" >&2
    fi
}

cmd_stop() {
    local name k remove=""
    need_docker
    [ "${1:-}" != "--remove" ] || remove=1
    [ -n "$(names)" ] || { echo "there is no runner container"; return 0; }
    for name in $(names); do
        k="${name#"${PREFIX}-"}"
        if busy "$name"; then echo "$name: is running a job; the job is cancelled" >&2; fi
        if [ -n "$remove" ]; then
            docker rm -f "$name" >/dev/null
            docker volume rm "ants-ci-work-$k" "ants-ci-state-$k" >/dev/null 2>&1 || echo "$name: a volume is in use or already gone" >&2
            remove_builder "$k"
            echo "$name: removed, with its caches (delete the runner on the Runners page of the repository too)"
        else
            docker stop "$name" >/dev/null
            echo "$name: stopped"
        fi
    done
}

cmd_status() {
    local name state
    need_docker
    docker info --format "Docker Desktop: {{.NCPU}} processors and {{.MemTotal}} bytes of memory for all containers (one runner takes the jobs one after another, and 8 GB fit it)"
    [ -n "$(names)" ] || { echo "there is no runner container: \`$0 start\`"; return 0; }
    if [ "$(names | wc -l | tr -d ' ')" -gt 1 ]; then
        echo "NOTE: $(names | wc -l | tr -d ' ') runners are there, and they compile side by side: Docker Desktop's 8 GB fit one (\`stop --remove\`, then \`start\` with no count, makes one)"
    fi
    for name in $(names); do
        state="$(docker inspect --format '{{.State.Status}}, since {{.State.StartedAt}}' "$name")"
        if busy "$name"; then state="$state; RUNNING A JOB"; fi
        echo "$name: $state"
        docker logs --tail 2 "$name" 2>&1 | sed 's/^/    /'
    done
}

# Only a file that make_markers made is removed: its name says so, and any other path, or none, is left alone.
remove_markers() {
    local file
    for file in "$MARKER_TMP" "$MARKER_TEMP"; do
        case "$file" in */ants-doctor.*) rm -f -- "$file" ;; esac
    done
}

make_markers() {
    local temp
    trap remove_markers EXIT
    MARKER_TMP="$(mktemp "$HOST_ROOT/private/tmp/ants-doctor.XXXXXXXX" 2>/dev/null || true)"
    temp="$(getconf DARWIN_USER_TEMP_DIR 2>/dev/null || true)"
    if [ -n "$temp" ]; then MARKER_TEMP="$(mktemp "$HOST_ROOT${temp%/}/ants-doctor.XXXXXXXX" 2>/dev/null || true)"; fi
}

# A file of the Mac that is in the folder $1, as a path below that folder; nothing when none is found. In /private, /tmp and /var/folders it is a marker; in the home folder and in /Volumes, where nothing
# is written, what is there anyway (the home's Library; the link to the startup disk).
host_file() {
    local file="" entry base="$HOST_ROOT$1"
    case "$1" in
        /Users) file="$HOME/Library" ;;
        /Volumes)
            for entry in "$base"/*; do
                if [ -L "$entry" ]; then file="$entry"; break; fi
                if [ -z "$file" ] && [ -e "$entry" ]; then file="$entry"; fi
            done ;;
        /private) file="$MARKER_TMP" ;;
        /tmp) file="$MARKER_TMP"; base="$HOST_ROOT/private/tmp" ;;          # (on a Mac /tmp is /private/tmp)
        /var/folders) file="$MARKER_TEMP" ;;
    esac
    case "$file" in
        "$base"/*) if [ -e "$file" ] || [ -L "$file" ]; then printf '%s' "${file#"$base"/}"; fi ;;
    esac
}

# What a throwaway container says of the one path it is given.
SEES='if [ -e "$1" ] || [ -L "$1" ]; then echo ants-doctor-seen; else echo ants-doctor-hidden; fi'

# A job has the Docker socket, so it can start a container that mounts any folder that Docker Desktop shares and reads or changes what is in it. A mount that works proves nothing: Docker Desktop's VM has
# folders of its own under some of the Mac's names (`/var/folders` mounts with nothing shared, and shows the VM's). So each folder that Docker Desktop for Mac shares until it is told otherwise is mounted
# read only into a throwaway container that looks in it for a file of the Mac: the folder is shared when the file is seen. A mount that is refused, or a file that is not there, is not shared.
cmd_doctor() {
    local path file out bad=0 memory
    need_docker
    make_markers
    for path in $SHARED_BY_DEFAULT; do
        file="$(host_file "$path")"
        if [ -z "$file" ]; then
            echo "WARNING: could not tell whether $path is shared: found no file of the Mac in it to look for"
            bad=1
            continue
        fi
        out="$(docker run --rm --entrypoint sh -v "$path:/x:ro" "$IMAGE" -c "$SEES" sh "/x/$file" 2>&1)" || true
        if grep -qx 'ants-doctor-seen' <<<"$out"; then
            echo "WARNING: $path is shared with Docker Desktop: a job can mount it and read or change everything in it"
            bad=1
        elif grep -qx 'ants-doctor-hidden' <<<"$out"; then
            echo "ok: $path is not shared (a container sees no file of the Mac in it)"
        elif grep -qiE 'mounts denied|not shared|not known to docker' <<<"$out"; then
            echo "ok: $path is not shared"
        else
            echo "WARNING: could not tell whether $path is shared: $(head -n 1 <<<"$out")"
            bad=1
        fi
    done
    remove_markers
    if [ "$bad" = 1 ]; then
        echo "Fix: Docker Desktop > Settings > Resources > File sharing: remove these folders (and share, if anything, only a dedicated empty folder such as ~/ants-runner), then Apply & restart." >&2
    fi
    memory="$(docker info --format '{{.MemTotal}}')"
    if [ "$memory" -lt "$MIN_MEMORY" ]; then
        echo "WARNING: Docker Desktop has $memory bytes of memory; a runner needs 8 GB to compile (Settings > Resources > Memory; 8 GB fits one runner, which takes the jobs one after another)"
        bad=1
    else
        echo "ok: $memory bytes of memory (8 GB fits one runner)"
    fi
    [ "$bad" = 0 ] || return 1
    echo "Docker Desktop shares no folder with the runners, and has the memory."
}

# The same cut that the last step of the web job makes, for the builders of the runners (each has one of its own, in its container's Docker configuration) and for Docker's own.
cmd_prune() {
    local name k
    need_docker
    for name in $(names); do
        k="${name#"${PREFIX}-"}"
        if docker exec "$name" docker buildx prune --builder "ants-builder-ants-mac-$k" --max-used-space "$CACHE_CAP" -f; then
            echo "$name: the cache of its builder is at most $CACHE_CAP"
        else
            echo "$name: knows no builder (a job makes it, or after \`update\` finds the old one and its cache again), or its cache could not be cut" >&2
        fi
    done
    docker builder prune --max-used-space "$CACHE_CAP" -f
    docker system df
    echo "The jobs' compiler cache (/_work/_ccache, in each runner's work volume) keeps to its own cap and is not cut here; \`stop --remove\` deletes it."
}

[ $# -ge 1 ] || { usage >&2; exit 2; }
cmd="$1"
shift
case "$cmd" in
    start) cmd_start "$@" ;;
    update) cmd_update "$@" ;;
    stop) cmd_stop "$@" ;;
    status) cmd_status "$@" ;;
    doctor) cmd_doctor "$@" ;;
    prune) cmd_prune "$@" ;;
    -h|--help|help) usage ;;
    *) die "unknown command $cmd (start, update, stop, status, doctor, prune)" ;;
esac

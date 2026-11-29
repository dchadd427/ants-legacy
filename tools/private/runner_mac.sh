#!/usr/bin/env bash
# The CI runner of the work repository, on the maintainer's Mac: a Linux GitHub Actions runner in a Docker container on Docker Desktop (every job of .github/workflows/ci.yml says
# `runs-on: [self-hosted, linux, ants-mac]`). docs/private/WORKFLOW_DEPLOY.md, "CI on the maintainer's Mac", is the home of the steps and of what to do when it does not run.
#
#   tools/private/runner_mac.sh start [--count N] [TOKEN]   register N runners (default 2) and start their containers. TOKEN is the registration token of the repository
#                                                           (Settings > Actions > Runners > New self-hosted runner); without it the script asks (nothing is shown as you type)
#   tools/private/runner_mac.sh update [--force]            pull the newest image and start the containers again from it (they keep their registration: no token)
#   tools/private/runner_mac.sh stop [--remove]             stop the containers (`start` or Docker Desktop starts them again); --remove deletes them and their volumes
#   tools/private/runner_mac.sh status                      what runs, what each runner does, and what Docker Desktop gives them
#
# Each runner is a container `ants-ci-runner-K` of the image myoung34/github-runner (Ubuntu 24.04, as the jobs' `ubuntu-latest` was; the Docker CLI, buildx and compose are in it) with
#   - the host's Docker socket (the jobs build and run images on Docker Desktop; no job mounts a folder of its workspace into a container),
#   - a named volume `ants-ci-work-K` for its work folder and one, `ants-ci-state-K`, for its registration, so that a restart or an update needs no token,
#   - `--restart unless-stopped` (Docker Desktop starts it when it starts), and the labels self-hosted, Linux, the architecture, and ants-mac.
# The registration token is good for one hour and is used once: it goes to a throwaway container through the environment (never an argument, a file or the log, and `docker run --rm`
# keeps nothing of it), and the containers that stay have none. The jobs are not ephemeral: the image can only register again after each job with a long-lived personal access token,
# which this script does not keep. The runners share no work folder, builder or name, and the workflow's images and containers carry the number of their run: two runs do not meet.
#
# Settings by environment variable: ANTS_RUNNER_IMAGE (default myoung34/github-runner:ubuntu-noble), ANTS_RUNNER_REPO (the address of this repository), ANTS_RUNNER_PLATFORM (empty:
# the Mac's own, arm64 on Apple silicon; linux/amd64 runs the x86-64 build under emulation, slower, and what GitHub's own machines were).
set -euo pipefail

IMAGE="${ANTS_RUNNER_IMAGE:-myoung34/github-runner:ubuntu-noble}"
REPO_URL="${ANTS_RUNNER_REPO:-https://github.com/dchadd427/ants-server}"
PLATFORM="${ANTS_RUNNER_PLATFORM:-}"
PREFIX="ants-ci-runner"
LABELS="ants-mac"                       # (the runner adds self-hosted, Linux and the architecture itself)
COUNT=2
TOKEN=""

die() { echo "runner_mac.sh: $*" >&2; exit 1; }

usage() { sed -n '5,9p' "$0" | sed 's/^# \{0,1\}//'; }

need_docker() {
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

cmd_start() {
    local token_arg="" k need_token=""
    while [ $# -gt 0 ]; do
        case "$1" in
            --count) [ $# -ge 2 ] || die "--count needs a number"; COUNT="$2"; shift 2 ;;
            -*) die "unknown option $1" ;;
            *) [ -z "$token_arg" ] || die "one token only"; token_arg="$1"; shift ;;
        esac
    done
    case "$COUNT" in [1-4]) ;; *) die "--count is a number from 1 to 4" ;; esac
    need_docker
    docker pull "$IMAGE" >/dev/null
    TOKEN="$token_arg"
    for k in $(seq 1 "$COUNT"); do
        if ! is_registered "$k" 2>/dev/null; then need_token=1; fi
    done
    if [ -n "$need_token" ] && [ -z "$TOKEN" ]; then
        printf 'Registration token (Settings > Actions > Runners > New self-hosted runner; nothing is shown as you type): ' >&2
        IFS= read -rs TOKEN || TOKEN=""
        printf '\n' >&2
    fi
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
    echo "Done. Settings > Actions > Runners lists ants-mac-1 and the others as Idle within a minute; \`$0 status\` says what each one does."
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
        echo "$name: started from the newest image"
    done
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
            echo "$name: removed (delete the runner on the Runners page of the repository too)"
        else
            docker stop "$name" >/dev/null
            echo "$name: stopped"
        fi
    done
}

cmd_status() {
    local name state
    need_docker
    docker info --format "Docker Desktop: {{.NCPU}} processors and {{.MemTotal}} bytes of memory for all containers (the runners build side by side: 12 GB or more is advised)"
    [ -n "$(names)" ] || { echo "there is no runner container: \`$0 start\`"; return 0; }
    for name in $(names); do
        state="$(docker inspect --format '{{.State.Status}}, since {{.State.StartedAt}}' "$name")"
        if busy "$name"; then state="$state; RUNNING A JOB"; fi
        echo "$name: $state"
        docker logs --tail 2 "$name" 2>&1 | sed 's/^/    /'
    done
}

[ $# -ge 1 ] || { usage >&2; exit 2; }
cmd="$1"
shift
case "$cmd" in
    start) cmd_start "$@" ;;
    update) cmd_update "$@" ;;
    stop) cmd_stop "$@" ;;
    status) cmd_status "$@" ;;
    -h|--help|help) usage ;;
    *) die "unknown command $cmd (start, update, stop, status)" ;;
esac

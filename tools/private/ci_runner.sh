#!/usr/bin/env bash
# The CI runner of the work repository: a Linux GitHub Actions runner in a Docker container (every job of the files of .github/workflows says `runs-on: [self-hosted, linux, ants-ci]`), on a Linux
# virtual machine that is there for it alone or, as the fallback, on a Mac with Docker Desktop (`uname` tells the script which). The steps: docs/private/WORKFLOW_DEPLOY.md, "CI on the maintainer's runner".
#
#   tools/private/ci_runner.sh start [--count N] [--force]
#                                                   register N runners (default 1) and start their containers; on an Unraid host it refuses without --force. The registration token of the repository
#                                                   (Settings > Actions > Runners > New self-hosted runner) is asked for with nothing shown as you type, or read from the standard input, with or without a
#                                                   final newline (`pbpaste | tools/private/ci_runner.sh start`); it is never an argument (an argument stays in the shell's history and in the list of processes)
#   tools/private/ci_runner.sh update [--force]     start the containers again from the pinned image (they keep their registration: no token)
#   tools/private/ci_runner.sh stop [--remove]      stop the containers (`start` starts them again); --remove deletes them, their volumes (the compiler cache) and builders (the image cache)
#   tools/private/ci_runner.sh status               what runs, what each runner does, and what Docker gives them
#   tools/private/ci_runner.sh doctor               check this host for what a runner must not have and what it needs (below); exit 1 if anything is wrong
#   tools/private/ci_runner.sh prune                cut the build cache of the runners' builders and of Docker's own to 20 GB each (ANTS_RUNNER_CACHE_CAP), and say what Docker holds (not the compiler cache)
#
# `doctor` on Linux: Docker answers; the machine is a virtual machine (systemd-detect-virt), and no Unraid host; no share of the host or of another machine is mounted (/proc/mounts); no folder of the
# host is offered to it by a tag that is not mounted (9p, virtiofs; /sys); it has no disk but the ones that hold / (lsblk); at least 12 GB of memory, and 40 GB of free disk where Docker stores its data.
# On a Mac: no container sees a file of the Mac in the folders that Docker Desktop shares by default, and Docker Desktop has 8 GB. On neither is the network checked: what a job reaches in the local
# network is the network's to limit, and a job, which has the Docker socket, can mount a network share itself.
#
# Each runner is a container `ants-ci-runner-K` of the image that the file runner/Dockerfile beside this script pins by tag and digest (myoung34/github-runner: Ubuntu 24.04, as the jobs'
# `ubuntu-latest` was; the Docker CLI, buildx and compose are in it; the pin names the image's index, so each host takes the build for its own processor) with
#   - the host's Docker socket (the jobs build and run images with it: whoever runs a job runs code with the rights of root on a Linux host, and on a Mac those of Docker Desktop's VM and of every folder
#     that it shares: hence a virtual machine for the runner alone, and no share, `doctor`; no job mounts a folder of its workspace into a container),
#   - a named volume `ants-ci-work-K` for its work folder and one, `ants-ci-state-K`, for its registration, so that a restart or an update needs no token. The work volume holds the jobs' compiler cache too
#     (`/_work/_ccache`, outside the checkout, which the workflows cap), so that it lives from run to run,
#   - `--restart unless-stopped` (Docker starts it when it starts), and the labels self-hosted, Linux, the architecture, and ants-ci.
# GitHub knows runner K as `ants-vm-K` (Linux) or `ants-mac-K` (a Mac), so that a runner of each can be registered at once: a runner that registers under a name that is taken replaces the other.
# The jobs build the images with a builder of the runner's own (`ants-builder-` and the runner's name): Docker's host runs it as the container `buildx_buildkit_ants-builder-NAME0` with a volume of the
# same name and `_state`, which holds the layer cache and the cache mounts of the Dockerfiles. It stays through `stop` and `update`, and `stop --remove` deletes it.
# The registration token is good for one hour and is used once: it goes to a throwaway container through the environment (never an argument, a file or the log, and `docker run --rm`
# keeps nothing of it), and the containers that stay have none. The jobs are not ephemeral: the image can only register again after each job with a long-lived personal access token,
# which this script does not keep. The runners share no work folder, builder or name, and the workflow's images and containers carry the number of their run: two runs do not meet.
#
# The script needs itself and runner/Dockerfile beside it, and no other file. Settings by environment variable: ANTS_RUNNER_NAME_PREFIX (what stands before the -K of a runner's name: set it for the
# `start` that registers, on a second host of one kind; a runner that exists keeps its name), ANTS_RUNNER_IMAGE (default: the image of runner/Dockerfile), ANTS_RUNNER_REPO (the address of this
# repository), ANTS_RUNNER_PLATFORM (empty: the host's own processor; on an Apple-silicon Mac, linux/amd64 runs the x86-64 build under emulation, slower), ANTS_RUNNER_CACHE_CAP (default 20gb);
# ANTS_RUNNER_HOST_ROOT is for the test only (a stand-in for the host's folders and files that `doctor` and `start` look at).
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
IMAGE="${ANTS_RUNNER_IMAGE:-$(sed -n 's/^FROM[[:space:]]\{1,\}\([^[:space:]]\{1,\}\).*/\1/p' "$here/runner/Dockerfile" 2>/dev/null | head -n 1 || true)}"
REPO_URL="${ANTS_RUNNER_REPO:-https://github.com/dchadd427/ants-legacy}"
PLATFORM="${ANTS_RUNNER_PLATFORM:-}"
CACHE_CAP="${ANTS_RUNNER_CACHE_CAP:-20gb}"
PREFIX="ants-ci-runner"
LABELS="ants-ci"                        # (the runner adds self-hosted, Linux and the architecture itself)
KERNEL="$(uname -s)"
case "$KERNEL" in
    Darwin) HOST=mac; NAME_DEFAULT=ants-mac ;;
    Linux) HOST=linux; NAME_DEFAULT=ants-vm ;;
    *) HOST=""; NAME_DEFAULT="" ;;
esac
NAME_PREFIX="${ANTS_RUNNER_NAME_PREFIX:-$NAME_DEFAULT}"
SHARED_BY_DEFAULT="/Users /Volumes /private /tmp /var/folders"     # (the folders that Docker Desktop for Mac shares until it is told not to)
HOST_ROOT="${ANTS_RUNNER_HOST_ROOT:-}"
MIN_MEMORY=8053063680                   # (a Mac; bytes, 7.5 GiB: Docker Desktop's 8 GB setting reports about 7.7 GiB, which fits one runner; a 7 GB one reports about 6.75, which does not)
MIN_MEMORY_LINUX=12348030976            # (bytes, 11.5 GiB: a machine that was given 12 GB reports a little less than that)
MIN_FREE_DISK=40000000000               # (Linux; bytes: 40 GB)
# the types in /proc/mounts of a folder that the host of a virtual machine, or another machine, shares with this one
SHARE_TYPES="9p|virtiofs|cifs|smb3|nfs|nfs4|vboxsf|vmhgfs|fuse[.]vmhgfs-fuse|prl_fs|fuse[.]sshfs"
NOT_CHECKED="NOT checked: what a job can reach in the local network. A job has the Docker socket, so it can mount a network share itself: only the network around this machine can stop it."
COUNT=1
TOKEN=""
MARKER_TMP=""                           # (the files that `doctor` makes on the Mac to look for, and removes: in /private/tmp and in the user's temporary folder under /var/folders)
MARKER_TEMP=""

die() { echo "ci_runner.sh: $*" >&2; exit 1; }

usage() { sed -n '5,14p' "$0" | sed 's/^# \{0,1\}//'; }

need_docker() {
    [ -n "$IMAGE" ] || die "no runner image: $here/runner/Dockerfile is not there or has no FROM line, and ANTS_RUNNER_IMAGE is not set"
    if [ "$HOST" = mac ]; then
        command -v docker >/dev/null 2>&1 || die "docker is not installed: install Docker Desktop first"
        docker info >/dev/null 2>&1 || die "Docker Desktop is not running: open it, wait until it says it is running, and run this again"
    else
        command -v docker >/dev/null 2>&1 || die "docker is not installed: sudo apt-get install -y docker.io docker-buildx"
        docker info >/dev/null 2>&1 || die "Docker does not answer: start it (sudo systemctl start docker), and add your user to the docker group (sudo usermod -aG docker \"\$USER\", then log out and in again)"
    fi
}

is_unraid() {                            # an Unraid server: it names its release in a file and in its kernel's
    [ -e "$HOST_ROOT/etc/unraid-version" ] || uname -r | grep -qi unraid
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

# The name that a runner's container was made with (its registration has the same one); this host's own when the container does not say.
runner_name_of() {
    local name
    name="$(docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$1" 2>/dev/null | sed -n 's/^RUNNER_NAME=//p')" || name=""
    echo "${name:-$NAME_PREFIX-${1#"${PREFIX}-"}}"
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
        -e RUNNER_TOKEN -e "REPO_URL=$REPO_URL" -e "RUNNER_NAME=$NAME_PREFIX-$k" -e "RANDOM_RUNNER_SUFFIX=false" -e "LABELS=$LABELS" \
        -e "CONFIGURED_ACTIONS_RUNNER_FILES_DIR=/runner-state" -e "DISABLE_AUTOMATIC_DEREGISTRATION=true" \
        -v "ants-ci-state-$k:/runner-state" -v "ants-ci-work-$k:/_work" \
        "$IMAGE" true
}

# The container that stays: it has no token, its registration is in the state volume.
launch() {
    local k="$1" runner="$2"
    local -a platform
    set_platform
    docker run -d --restart unless-stopped --name "${PREFIX}-$k" ${platform[@]+"${platform[@]}"} \
        -e "REPO_URL=$REPO_URL" -e "RUNNER_NAME=$runner" -e "RANDOM_RUNNER_SUFFIX=false" -e "LABELS=$LABELS" \
        -e "CONFIGURED_ACTIONS_RUNNER_FILES_DIR=/runner-state" -e "DISABLE_AUTOMATIC_DEREGISTRATION=true" \
        -v /var/run/docker.sock:/var/run/docker.sock \
        -v "ants-ci-state-$k:/runner-state" -v "ants-ci-work-$k:/_work" \
        "$IMAGE" >/dev/null
}

# The token, from the keyboard (nothing is shown as you type) or from the standard input; never from the command line.
ask_token() {
    printf 'Registration token (Settings > Actions > Runners > New self-hosted runner; nothing is shown as you type): ' >&2
    TOKEN=""
    IFS= read -rs TOKEN || true          # (at the end of an input with no final newline, as `pbpaste` writes it, `read` fails and has set the variable all the same)
    printf '\n' >&2
    TOKEN="${TOKEN//[[:space:]]/}"
}

cmd_start() {
    local k need_token="" force=""
    while [ $# -gt 0 ]; do
        case "$1" in
            --force) force=1; shift ;;
            --count) [ $# -ge 2 ] || die "--count needs a number"; COUNT="$2"; shift 2 ;;
            -*) die "unknown option ${1%%=*} (and the token is never an argument)" ;;
            *) die "the token is never an argument (it would stay in the shell's history and in the list of processes): run \`start\` and paste it when asked, or pipe it in: pbpaste | $0 start" ;;
        esac
    done
    case "$COUNT" in [1-4]) ;; *) die "--count is a number from 1 to 4" ;; esac
    if [ "$HOST" = linux ] && [ -z "$force" ] && is_unraid; then
        die "this is an Unraid host: a job has the Docker socket, so it controls the whole server; run the runner in a virtual machine (\`start --force\` starts it here all the same)"
    fi
    if [ "$COUNT" -gt 1 ]; then
        if [ "$HOST" = mac ]; then
            echo "NOTE: $COUNT runners compile side by side, and Docker Desktop's 8 GB fit one: give it more memory (Settings > Resources > Memory) before the jobs start" >&2
        else
            echo "NOTE: $COUNT runners compile side by side, and each job needs the memory of its build again: keep one unless you have measured the jobs on this machine" >&2
        fi
    fi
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
        launch "$k" "$NAME_PREFIX-$k"
        echo "runner $k: started"
    done
    TOKEN=""
    echo "Done. Settings > Actions > Runners lists $(for k in $(names); do runner_name_of "$k"; done | paste -sd ' ' -) as Idle within a minute; \`$0 status\` says what each one does, and \`$0 doctor\` checks this host."
}

cmd_update() {
    local name k runner force=""
    while [ $# -gt 0 ]; do
        case "$1" in
            --force) force=1; shift ;;
            *) die "update takes --force and nothing else, not $1" ;;
        esac
    done
    need_docker
    [ -n "$(names)" ] || die "there is no runner: start one first"
    for name in $(names); do
        if busy "$name" && [ -z "$force" ]; then die "$name is running a job: wait for it, or pass --force"; fi
    done
    docker pull "$IMAGE" >/dev/null
    for name in $(names); do
        k="${name#"${PREFIX}-"}"
        runner="$(runner_name_of "$name")"
        docker rm -f "$name" >/dev/null
        launch "$k" "$runner"
        echo "$name: started from the pinned image"
    done
}

# The builder of the runner named $1, removed by the names that Docker's host knows it by (the builder's own configuration is inside the runner's container, which `update` replaces and `stop` stops): the
# container of BuildKit and its volume, which holds the cache.
remove_builder() {
    local node="buildx_buildkit_ants-builder-${1}0" exact
    exact="$(printf '%s' "$node" | sed 's/[.]/\\./g')"          # (Docker's filter is a regular expression, in which a dot of a runner's name would stand for any character)
    if [ -n "$(docker ps -a --filter "name=^${exact}\$" --format '{{.Names}}')" ]; then
        docker rm -f "$node" >/dev/null || echo "$node: could not be removed" >&2
    fi
    if [ -n "$(docker volume ls -q --filter "name=^${exact}_state\$")" ]; then
        docker volume rm "${node}_state" >/dev/null || echo "${node}_state: could not be removed" >&2
    fi
}

cmd_stop() {
    local name k runner remove=""
    while [ $# -gt 0 ]; do
        case "$1" in
            --remove) remove=1; shift ;;
            *) die "stop takes --remove and nothing else, not $1" ;;
        esac
    done
    need_docker
    [ -n "$(names)" ] || { echo "there is no runner container"; return 0; }
    for name in $(names); do
        k="${name#"${PREFIX}-"}"
        if busy "$name"; then echo "$name: is running a job; the job is cancelled" >&2; fi
        if [ -n "$remove" ]; then
            runner="$(runner_name_of "$name")"
            docker rm -f "$name" >/dev/null
            docker volume rm "ants-ci-work-$k" "ants-ci-state-$k" >/dev/null 2>&1 || echo "$name: a volume is in use or already gone" >&2
            remove_builder "$runner"
            echo "$name: removed, with its caches (delete the runner on the Runners page of the repository too)"
        else
            docker stop "$name" >/dev/null
            echo "$name: stopped"
        fi
    done
}

cmd_status() {
    local name state fit
    need_docker
    if [ "$HOST" = mac ]; then
        docker info --format "Docker Desktop: {{.NCPU}} processors and {{.MemTotal}} bytes of memory for all containers (one runner takes the jobs one after another, and 8 GB fit it)"
        fit="Docker Desktop's 8 GB fit one"
    else
        docker info --format "Docker: {{.NCPU}} processors and {{.MemTotal}} bytes of memory for all containers (one runner takes the jobs one after another)"
        fit="one is the default"
    fi
    [ -n "$(names)" ] || { echo "there is no runner container: \`$0 start\`"; return 0; }
    if [ "$(names | wc -l | tr -d ' ')" -gt 1 ]; then
        echo "NOTE: $(names | wc -l | tr -d ' ') runners are there, and they compile side by side: $fit (\`stop --remove\`, then \`start\` with no count, makes one)"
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
doctor_mac() {
    local path file out bad=0 memory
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
    echo "$NOT_CHECKED"
    [ "$bad" = 0 ] || return 1
    echo "Docker Desktop shares no folder with the runners, and has the memory."
}

# The tags under which the host of a virtual machine offers it a folder, mounted or not (a job, which is root here, can mount any of them): of 9p in the folder of its driver, of virtiofs in its own.
offered_tags() {
    local file tag kind
    for file in "$HOST_ROOT"/sys/bus/virtio/drivers/9pnet_virtio/*/mount_tag "$HOST_ROOT"/sys/fs/virtiofs/*/tag; do
        [ -e "$file" ] || continue                 # (a pattern that matched nothing stays as it is written)
        case "$file" in */mount_tag) kind=9p ;; *) kind=virtiofs ;; esac
        if tag="$(tr -d '\000\n' < "$file" 2>/dev/null)" && [ -n "$tag" ]; then
            printf '%s %s\n' "$kind" "$tag"
        else
            printf '%s (a tag that cannot be read)\n' "$kind"
        fi
    done
}

# Every disk of the machine that does not hold /, a line each (its name and size); fails when it cannot be told. A disk of zram is memory, not a disk that was attached.
other_disks() {
    local root own all
    root="$(findmnt -nvo SOURCE / 2>/dev/null)" && [ -n "$root" ] || return 1
    own="$(lsblk -snro NAME,TYPE "$root" 2>/dev/null | awk '$2 == "disk" { printf "%s ", $1 }')" && [ -n "$own" ] || return 1
    all="$(lsblk -dnro NAME,TYPE,SIZE 2>/dev/null)" && [ -n "$all" ] || return 1
    awk -v own="$own" 'BEGIN { count = split(own, names, " "); for (i = 1; i <= count; i++) holds[names[i]] = 1 } $2 == "disk" && $1 !~ /^zram/ && !($1 in holds) { print $1 " (" $3 ")" }' <<<"$all"
}

# A job has the Docker socket, which is root on this machine: so it must be a virtual machine that holds nothing else and has no folder of its host or of another machine.
doctor_linux() {
    local bad=0 kind shares line memory dir free tags disks
    if is_unraid; then
        echo "WARNING: this is an Unraid host: a job has the Docker socket, so it controls the whole server and everything on its disks (\`start\` refuses here without --force)"
        bad=1
    fi
    if ! command -v systemd-detect-virt >/dev/null 2>&1; then
        echo "WARNING: could not tell whether this is a virtual machine: there is no systemd-detect-virt"
        bad=1
    elif kind="$(systemd-detect-virt --container 2>/dev/null)"; then
        echo "WARNING: this is a container ($kind), not a virtual machine of its own: it shares its host's kernel"
        bad=1
    elif kind="$(systemd-detect-virt --vm 2>/dev/null)"; then
        echo "ok: this is a virtual machine ($kind)"
    else
        echo "WARNING: this is not a virtual machine: a job has the Docker socket, so it controls the whole machine"
        bad=1
    fi
    if shares="$(awk -v types="^($SHARE_TYPES)\$" '$3 ~ types { print $2 " (" $3 ")" }' "$HOST_ROOT/proc/mounts" 2>/dev/null)"; then
        if [ -z "$shares" ]; then
            echo "ok: no share of the host or of another machine is mounted"
        else
            while IFS= read -r line; do
                echo "WARNING: a share is mounted at $line: a job can mount it and read or change everything in it (take it out of the virtual machine's settings and of /etc/fstab, and unmount it)"
            done <<<"$shares"
            bad=1
        fi
    else
        echo "WARNING: could not tell whether a share is mounted: /proc/mounts cannot be read"
        bad=1
    fi
    tags="$(offered_tags)"
    if [ -z "$tags" ]; then
        echo "ok: no folder of the host is offered by a 9p or virtiofs tag"
    else
        while IFS= read -r line; do
            echo "WARNING: the host offers this machine a folder, $line: a job can mount it and read or change everything in it (take it out of the virtual machine's settings)"
        done <<<"$tags"
        bad=1
    fi
    if ! disks="$(other_disks)"; then
        echo "WARNING: could not tell which disks this machine has beside the one that holds / (findmnt and lsblk)"
        bad=1
    elif [ -z "$disks" ]; then
        echo "ok: no disk but the one that holds /"
    else
        while IFS= read -r line; do
            echo "WARNING: a disk that does not hold / is attached, $line: a job can mount it and read or change everything on it (take it out of the virtual machine's settings, unless it was made for the runner alone and is empty)"
        done <<<"$disks"
        bad=1
    fi
    memory="$(docker info --format '{{.MemTotal}}')"
    if [ "$memory" -lt "$MIN_MEMORY_LINUX" ]; then
        echo "WARNING: this machine has $memory bytes of memory; give it at least 12 GB"
        bad=1
    else
        echo "ok: $memory bytes of memory"
    fi
    dir="$(docker info --format '{{.DockerRootDir}}')"
    free="$(df -Pk "$dir" 2>/dev/null | awk 'NR == 2 { print $4 }')" || free=""
    case "$free" in
        ''|*[!0-9]*)
            echo "WARNING: could not tell how much disk is free where Docker stores its data ($dir)"
            bad=1 ;;
        *)
            if [ $((free * 1024)) -lt "$MIN_FREE_DISK" ]; then
                echo "WARNING: $((free * 1024)) bytes are free where Docker stores its data ($dir); a runner and its caches need 40 GB (\`prune\`, or a bigger disk or root volume)"
                bad=1
            else
                echo "ok: $((free * 1024)) bytes free where Docker stores its data ($dir)"
            fi ;;
    esac
    echo "$NOT_CHECKED"
    [ "$bad" = 0 ] || return 1
    echo "A virtual machine with no share mounted or offered by a tag and no other disk, and the memory and the free disk that a runner needs."
}

cmd_doctor() {
    need_docker
    if [ "$HOST" = mac ]; then doctor_mac; else doctor_linux; fi
}

# The same cut that the last step of the web job makes, for the builders of the runners (each has one of its own, in its container's Docker configuration) and for Docker's own.
cmd_prune() {
    local name
    need_docker
    for name in $(names); do
        if docker exec "$name" docker buildx prune --builder "ants-builder-$(runner_name_of "$name")" --max-used-space "$CACHE_CAP" -f; then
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
    -h|--help|help) usage; exit 0 ;;
    start|update|stop|status|doctor|prune) ;;
    *) die "unknown command $cmd (start, update, stop, status, doctor, prune)" ;;
esac
[ -n "$HOST" ] || die "this script runs on Linux or on a Mac, not on $KERNEL"
case "$NAME_PREFIX" in *[!A-Za-z0-9._-]*) die "ANTS_RUNNER_NAME_PREFIX takes letters, digits, dots, dashes and underscores only" ;; esac
case "$cmd" in
    start) cmd_start "$@" ;;
    update) cmd_update "$@" ;;
    stop) cmd_stop "$@" ;;
    status) cmd_status "$@" ;;
    doctor) cmd_doctor "$@" ;;
    prune) cmd_prune "$@" ;;
esac

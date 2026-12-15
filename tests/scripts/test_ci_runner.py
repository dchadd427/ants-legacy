#!/usr/bin/env python3
"""tools/private/ci_runner.sh, the script that starts the CI runners of this repository in Docker containers on a Linux virtual machine or, as the fallback, on a Mac (run by ./run_tests.sh --fast and by the CI).

It is run here against a stand-in `docker` that records what it was asked and answers from a few files, and stand-ins for `uname` (which host it is), `systemd-detect-virt`, `df`, `findmnt` and `lsblk`, so that no Docker, no
network, no GitHub and no machine of either kind is needed. What is held: the registration token (a secret of the person who types it) goes to one throwaway container through the environment and nowhere
else (not an argument, not a file, not the log, not the containers that stay), with or without a final newline; a runner that is registered starts again, and an update replaces its container, without a
token; a count, a missing Docker and a running job are refused or told; the containers have what the workflows' jobs need (the labels, the Docker socket, a work volume and a state volume of their own, the
restart policy); the runners of the two kinds of host have names of their own, and a runner keeps its name; the image is the one that tools/private/runner/Dockerfile pins by digest, and the script and that
file are all that a host needs; one runner is started unless more are asked for; on a Mac `doctor` finds a folder of the Mac whose files a container sees (and not a mount that merely works), removes the
files it made to look for, and warns of less memory than the 8 GB setting gives; on Linux `doctor` warns of a mounted share, of a folder that the host offers by a 9p or virtiofs tag, of a disk that does not
hold /, of a machine that is no virtual machine, of an Unraid host (where `start` refuses unless forced) and of too little memory or disk; on both it says that the network is not checked; `stop` and
`update` do nothing when they are given a word that they do not know; and `prune` cuts the build caches.

Nothing here is public: the exported tree has neither the script nor this test.
"""
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPT = os.path.join(REPO, "tools", "private", "ci_runner.sh")
TOKEN = "AAAA-not-a-real-token-BBBB"
NOT_CHECKED = "NOT checked: what a job can reach in the local network. A job has the Docker socket, so it can mount a network share itself"

# A stand-in for docker. `calls` has one line for each call (its arguments); the other files are what the script may ask about: `registered-K` (the state volume of runner K holds a
# registration), `containers` (one name a line), `busy-NAME` (a job is running in it), `down` (Docker Desktop is not running), `memory` (the bytes of memory that Docker Desktop has), and for the mounts of
# `doctor`: `shared` (the folders that Docker Desktop shares, one a line: the container sees the files of the stand-in Mac in $FAKE_HOST), `vm_folders` (folders of the VM's own: the mount works and
# shows no file of the Mac, as /var/folders does on Docker Desktop with nothing shared), any other mount is refused as Docker Desktop refuses it; `broken` (a mount fails for another reason) and
# `hang` (a probe does not come back: for the test that interrupts the script). The script's own probe is run, on the file that the container would see. `env-NAME` is the name that the container NAME
# was made with.
FAKE_DOCKER = r"""#!/usr/bin/env bash
echo "$*" >> "$FAKE_DIR/calls"
case "$1" in
    info)
        [ ! -e "$FAKE_DIR/down" ] || exit 1
        case "$*" in
            *DockerRootDir}}) echo /var/lib/docker ;;
            *MemTotal}}) cat "$FAKE_DIR/memory" 2>/dev/null || echo 17179869184 ;;
            "info") ;;
            *)                                                                              # (the format that the script asks for, with the processors and the memory that this Docker Desktop has)
                text="${*#info --format }"
                mem="$(cat "$FAKE_DIR/memory" 2>/dev/null || echo 17179869184)"
                text="${text//\{\{.NCPU\}\}/10}"
                echo "${text//\{\{.MemTotal\}\}/$mem}"
                ;;
        esac
        ;;
    pull) ;;
    run)
        all="$*"
        case " $all " in
            *" --entrypoint sh "*)
                [ ! -e "$FAKE_DIR/broken" ] || { echo "docker: Error response from daemon: something else is wrong." >&2; exit 125; }
                if [ -e "$FAKE_DIR/hang" ]; then touch "$FAKE_DIR/probing"; sleep 30; fi
                path="${all#*-v }"; path="${path%%:/x*}"
                if grep -qx -- "$path" "$FAKE_DIR/shared" 2>/dev/null; then folder="$FAKE_HOST$path"
                elif grep -qx -- "$path" "$FAKE_DIR/vm_folders" 2>/dev/null; then folder="$FAKE_DIR/vm$path"
                else echo "docker: Error response from daemon: mounts denied: The path $path is not shared from the host and is not known to Docker." >&2; exit 125; fi
                target="${@: -1}"
                sh -c "${@: -3:1}" sh "$folder${target#/x}"
                exit $?
                ;;
            *" --entrypoint test "*)
                k="${all#*ants-ci-state-}"; k="${k%%:*}"
                [ -e "$FAKE_DIR/registered-$k" ] || exit 1
                ;;
            *" true "*)
                [ -n "${RUNNER_TOKEN:-}" ] || { echo "register: no token" >> "$FAKE_DIR/events"; exit 1; }
                [ "$RUNNER_TOKEN" = "$FAKE_TOKEN" ] && echo "register: the token came in the environment" >> "$FAKE_DIR/events"
                k="${all#*ants-ci-state-}"; k="${k%%:*}"
                touch "$FAKE_DIR/registered-$k"
                ;;
            *" -d "*)
                [ -z "${RUNNER_TOKEN+x}" ] || echo "launch: the container's environment had a token" >> "$FAKE_DIR/events"
                name="${all#*--name }"; name="${name%% *}"
                echo "$name" >> "$FAKE_DIR/containers"
                runner="${all#*-e RUNNER_NAME=}"; echo "${runner%% *}" > "$FAKE_DIR/env-$name"
                ;;
        esac
        ;;
    ps)
        re=".*"
        for a in "$@"; do case "$a" in name=*) re="${a#name=}" ;; esac; done
        [ ! -e "$FAKE_DIR/containers" ] || sort -u "$FAKE_DIR/containers" | grep -E -- "$re"
        ;;
    top) [ ! -e "$FAKE_DIR/busy-$2" ] || echo "root 12 1 0 00:00 ? 00:00:01 /actions-runner/bin/Runner.Worker spawnclient 1 2" ;;
    inspect)
        case "$*" in
            *.Config.Env*) printf 'PATH=/usr/bin\nRUNNER_NAME=%s\nRANDOM_RUNNER_SUFFIX=false\n' "$(cat "$FAKE_DIR/env-${@: -1}" 2>/dev/null)" ;;
            *) echo "running, since 2026-01-01T00:00:00Z" ;;
        esac
        ;;
    logs) echo "Listening for Jobs" ;;
    rm)
        for name in "$@"; do grep -vx -- "$name" "$FAKE_DIR/containers" > "$FAKE_DIR/containers.new" 2>/dev/null; mv "$FAKE_DIR/containers.new" "$FAKE_DIR/containers" 2>/dev/null; done
        ;;
    volume)                                                                                 # (`volumes`: one name a line, what `volume ls` answers from)
        if [ "$2" = ls ]; then
            re=".*"
            for a in "$@"; do case "$a" in name=*) re="${a#name=}" ;; esac; done
            [ ! -e "$FAKE_DIR/volumes" ] || grep -E -- "$re" "$FAKE_DIR/volumes"
        fi
        ;;
    start|stop|exec|builder|system) ;;
    *) echo "the stand-in docker does not know: $*" >&2; exit 99 ;;
esac
exit 0
"""

# The host that the script finds: `uname -s` says $FAKE_OS (a Mac unless a test says Linux) and `uname -r` $FAKE_RELEASE.
FAKE_UNAME = r"""#!/usr/bin/env bash
case "$*" in
    -s) echo "${FAKE_OS:-Darwin}" ;;
    -r) echo "${FAKE_RELEASE:-7.0.0-generic}" ;;
    -m) echo x86_64 ;;
    *) echo "${FAKE_OS:-Darwin}" ;;
esac
"""

# systemd-detect-virt: the files `virt` and `container` name the kind of virtual machine or container; without one it prints `none` and fails, as the real one does.
FAKE_VIRT = r"""#!/usr/bin/env bash
case "$*" in
    --vm) file="$FAKE_DIR/virt" ;;
    --container) file="$FAKE_DIR/container" ;;
    *) echo "the stand-in systemd-detect-virt does not know: $*" >&2; exit 99 ;;
esac
if [ -s "$file" ]; then cat "$file"; exit 0; fi
echo none
exit 1
"""

# df -Pk FOLDER: the free kilobytes of the file `free` (100 GB without it); `df-broken` fails. `df-calls` has the arguments.
FAKE_DF = r"""#!/usr/bin/env bash
echo "$*" >> "$FAKE_DIR/df-calls"
[ ! -e "$FAKE_DIR/df-broken" ] || { echo "df: no such file or directory" >&2; exit 1; }
echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
echo "/dev/vda2 102400000 1000 $(cat "$FAKE_DIR/free" 2>/dev/null || echo 97656250) 1% /"
"""

# findmnt and lsblk, asked as the script asks them: the file `root-source` is what / is mounted from, `lsblk-holds` what is below it (itself down to its disks) and `lsblk-all` every device of the
# machine. A file that is empty is an answer with nothing in it; `findmnt-broken` and `lsblk-broken` fail.
FAKE_FINDMNT = r"""#!/usr/bin/env bash
[ "$*" = "-nvo SOURCE /" ] || { echo "the stand-in findmnt does not know: $*" >&2; exit 99; }
[ ! -e "$FAKE_DIR/findmnt-broken" ] || exit 1
cat "$FAKE_DIR/root-source" 2>/dev/null || echo /dev/mapper/ubuntu--vg-ubuntu--lv
"""

FAKE_LSBLK = r"""#!/usr/bin/env bash
[ ! -e "$FAKE_DIR/lsblk-broken" ] || { echo "lsblk: failed" >&2; exit 1; }
case "$*" in
    "-snro NAME,TYPE $(cat "$FAKE_DIR/root-source" 2>/dev/null || echo /dev/mapper/ubuntu--vg-ubuntu--lv)") cat "$FAKE_DIR/lsblk-holds" 2>/dev/null || printf 'ubuntu--vg-ubuntu--lv lvm\nvda3 part\nvda disk\n' ;;
    "-dnro NAME,TYPE,SIZE") cat "$FAKE_DIR/lsblk-all" 2>/dev/null || printf 'loop0 loop 74M\nsr0 rom 1024M\nvda disk 100G\n' ;;
    *) echo "the stand-in lsblk does not know: $*" >&2; exit 99 ;;
esac
"""

# what /proc/mounts of a Linux machine with no share holds: none of these types is one (the pseudo file system of an NFS server and the one of rpc are none either)
PLAIN_MOUNTS = """/dev/vda2 / ext4 rw,relatime 0 0
proc /proc proc rw,nosuid 0 0
tmpfs /run tmpfs rw,nosuid 0 0
overlay /var/lib/docker/overlay2/abc/merged overlay rw 0 0
lxcfs /var/lib/lxcfs fuse.lxcfs rw 0 0
fusectl /sys/fs/fuse/connections fusectl rw 0 0
nfsd /proc/fs/nfsd nfsd rw 0 0
sunrpc /run/rpc_pipefs rpc_pipefs rw 0 0
/dev/vda1 /boot/efi vfat rw 0 0
"""


class Rig(unittest.TestCase):
    """The stand-ins, the stand-in host and what a test asks of them."""

    HOST_OS = "Darwin"
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fake = os.path.join(self.tmp.name, "fake")
        self.bin = os.path.join(self.tmp.name, "bin")
        self.work = os.path.join(self.tmp.name, "work")
        # the stand-in Mac: the folders that `doctor` looks in, with what a Mac has in them (a home with its Library, the startup disk's link in /Volumes beside a disk image, the two temporary folders)
        self.host = os.path.join(self.tmp.name, "host")
        self.home = os.path.join(self.host, "Users", "someone")
        for folder in (self.fake, self.bin, self.work, os.path.join(self.home, "Library"), os.path.join(self.host, "Volumes", "A disk image"), os.path.join(self.host, "private", "tmp"),
                       os.path.join(self.host, "var", "folders", "ab", "xyz", "T")):
            os.makedirs(folder)
        os.symlink("/", os.path.join(self.host, "Volumes", "Macintosh HD"))
        os.symlink(os.path.join("private", "tmp"), os.path.join(self.host, "tmp"))         # (as on a Mac)
        for name, text in (("docker", FAKE_DOCKER), ("uname", FAKE_UNAME), ("systemd-detect-virt", FAKE_VIRT), ("df", FAKE_DF), ("findmnt", FAKE_FINDMNT), ("lsblk", FAKE_LSBLK),
                           ("getconf", '#!/usr/bin/env bash\n[ "$*" = DARWIN_USER_TEMP_DIR ] && echo /var/folders/ab/xyz/T/\n')):
            with open(os.path.join(self.bin, name), "w", encoding="utf-8") as f:
                f.write(text)
            os.chmod(os.path.join(self.bin, name), 0o755)

    def environment(self, env=None):
        environment = {name: value for name, value in os.environ.items() if not name.startswith("ANTS_RUNNER_")}
        environment.update(PATH=self.bin + os.pathsep + os.environ["PATH"], FAKE_DIR=self.fake, FAKE_TOKEN=TOKEN, FAKE_HOST=self.host, FAKE_OS=self.HOST_OS, ANTS_RUNNER_HOST_ROOT=self.host,
                           HOME=self.home)
        environment.pop("RUNNER_TOKEN", None)
        environment.pop("FAKE_RELEASE", None)
        environment.update(env or {})
        return environment

    def run_script(self, *args, stdin="", env=None, bash=None):
        return subprocess.run([bash or "bash", SCRIPT, *args], input=stdin, capture_output=True, text=True, cwd=self.work, env=self.environment(env), timeout=60)

    def markers_left(self):
        return [os.path.join(folder, name) for folder, _, names in os.walk(self.host) for name in names if name.startswith("ants-doctor.")]

    def lines_of(self, name):
        path = os.path.join(self.fake, name)
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()

    def calls(self):
        return self.lines_of("calls")

    def events(self):
        return self.lines_of("events")

    def touch(self, name, text=""):
        with open(os.path.join(self.fake, name), "w", encoding="utf-8") as f:
            f.write(text)

    def assert_no_token_anywhere(self, *results):
        for done in results:
            self.assertNotIn(TOKEN, done.stdout + done.stderr)
        self.assertFalse([c for c in self.calls() if TOKEN in c], "the token is an argument of a docker call")
        for folder, _, names in os.walk(self.tmp.name):
            for name in names:
                with open(os.path.join(folder, name), "rb") as f:
                    self.assertNotIn(TOKEN.encode(), f.read(), os.path.join(folder, name))

    def containers_started(self):
        return [re.search(r"--name (\S+)", c).group(1) for c in self.calls() if c.startswith("run -d ")]

    def runner_names(self):
        """the names that the containers that stay were made with, in the order of the calls"""
        return [re.search(r"-e RUNNER_NAME=(\S+)", c).group(1) for c in self.calls() if c.startswith("run -d ")]

    def forget_calls(self):
        os.remove(os.path.join(self.fake, "calls"))

    def assert_runner_containers(self, count, prefix="ants-mac"):
        launches = [c for c in self.calls() if c.startswith("run -d ")]
        self.assertEqual(len(launches), count)
        for k, line in enumerate(launches, 1):
            for needle in ("--restart unless-stopped", "--name ants-ci-runner-%d" % k, "-e RUNNER_NAME=%s-%d " % (prefix, k), "-e LABELS=ants-ci ", "-v /var/run/docker.sock:/var/run/docker.sock",
                           "-v ants-ci-state-%d:/runner-state" % k, "-v ants-ci-work-%d:/_work" % k, "-e CONFIGURED_ACTIONS_RUNNER_FILES_DIR=/runner-state", "-e DISABLE_AUTOMATIC_DEREGISTRATION=true"):
                self.assertIn(needle, line)
            self.assertNotIn("RUNNER_TOKEN", line)


@unittest.skipUnless(shutil.which("bash"), "bash is needed")
class TheRunnerScript(Rig):
    """What both kinds of host do the same, and what only a Mac does."""

    def test_the_script_is_executable_and_stops_at_the_first_failure(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))
        self.assertEqual(subprocess.run(["bash", "-n", SCRIPT], capture_output=True).returncode, 0)
        with open(SCRIPT, encoding="utf-8") as f:
            self.assertIn("set -euo pipefail", f.read())

    def test_a_token_from_the_standard_input_registers_the_runner_through_the_environment_and_the_container_that_stays_has_none(self):
        done = self.run_script("start", stdin=TOKEN + "\n")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.events(), ["register: the token came in the environment"])
        self.assertEqual(self.containers_started(), ["ants-ci-runner-1"])                 # (one runner unless more are asked for: the jobs run one after another in Docker Desktop's 8 GB)
        self.assert_runner_containers(1)
        registrations = [c for c in self.calls() if c.startswith("run --rm ") and c.endswith(" true")]
        self.assertEqual(len(registrations), 1)
        for line in registrations:
            self.assertRegex(line, r"(^| )-e RUNNER_TOKEN( |$)")                          # (the name only: the value is the script's environment, not an argument)
            self.assertNotIn("RUNNER_TOKEN=", line)
        self.assert_no_token_anywhere(done)

    def test_a_count_starts_that_many_runners_each_with_a_name_and_volumes_of_its_own(self):
        done = self.run_script("start", "--count", "2", stdin=TOKEN + "\n")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.events(), ["register: the token came in the environment"] * 2)
        self.assertEqual(self.containers_started(), ["ants-ci-runner-1", "ants-ci-runner-2"])
        self.assert_runner_containers(2)
        self.assertIn("Docker Desktop's 8 GB fit one", done.stderr)                        # (more than one runner is told what it needs; the one runner of the default is not)
        self.assertNotIn("8 GB fit one", self.run_script("start", "--count", "1").stderr)
        self.assertEqual(len([c for c in self.calls() if c.startswith("run --rm ") and c.endswith(" true")]), 2)
        self.assert_no_token_anywhere(done)

    def test_a_token_is_never_an_argument_it_is_asked_for_with_nothing_shown_and_taken_from_the_input(self):
        """An argument stays in the shell's history and in the list of processes: a token in the command line is refused before anything starts, and the script says how to give it."""
        done = self.run_script("start", TOKEN)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("never an argument", done.stderr)
        self.assertEqual([c for c in self.calls() if c.startswith("run ") or c.startswith("pull ")], [])
        self.assert_no_token_anywhere(done)
        for args in (("start", "--count", "1", TOKEN), ("start", "--token", TOKEN), ("start", "--token=" + TOKEN)):
            refused = self.run_script(*args)
            self.assertNotEqual(refused.returncode, 0, args)
            self.assert_no_token_anywhere(refused)
        asked = self.run_script("start", "--count", "1", stdin=TOKEN + "\n")
        self.assertEqual(asked.returncode, 0, asked.stdout + asked.stderr)
        self.assertIn("Registration token", asked.stderr)
        self.assertIn("nothing is shown as you type", asked.stderr)
        self.assertEqual(self.events(), ["register: the token came in the environment"])
        self.assertEqual(len([c for c in self.calls() if c.startswith("run -d ")]), 1)
        self.assert_no_token_anywhere(asked)

    def test_a_registered_runner_starts_again_and_a_missing_container_is_made_again_without_a_token(self):
        self.assertEqual(self.run_script("start", stdin=TOKEN + "\n").returncode, 0)
        os.remove(os.path.join(self.fake, "calls"))
        os.remove(os.path.join(self.fake, "events"))
        again = self.run_script("start")                                                  # (no token, no keyboard: it must not ask)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(self.events(), [])
        self.assertEqual([c for c in self.calls() if c.startswith("start ")], ["start ants-ci-runner-1"])
        self.assertEqual([c for c in self.calls() if c.startswith("run -d ")], [])
        os.remove(os.path.join(self.fake, "containers"))                                  # (the containers were deleted, the state volumes were not)
        os.remove(os.path.join(self.fake, "calls"))
        remade = self.run_script("start")
        self.assertEqual(remade.returncode, 0, remade.stdout + remade.stderr)
        self.assertEqual(len([c for c in self.calls() if c.startswith("run -d ")]), 1)
        self.assertEqual(self.events(), [])

    def test_a_runner_that_is_not_registered_and_has_no_token_is_refused_before_anything_starts(self):
        done = self.run_script("start", stdin="")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("no token", done.stderr)
        self.assertEqual([c for c in self.calls() if c.startswith("run -d ") or c.endswith(" true")], [])

    def test_the_count_is_from_one_to_four_and_docker_must_be_running(self):
        for count in ("0", "5", "x"):
            done = self.run_script("start", "--count", count, stdin=TOKEN + "\n")
            self.assertNotEqual(done.returncode, 0, count)
            self.assertIn("--count", done.stderr)
        self.assertEqual([c for c in self.calls() if c.startswith("run ")], [])
        self.touch("down")
        done = self.run_script("start", stdin=TOKEN + "\n")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("Docker Desktop is not running", done.stderr)
        self.assertEqual([c for c in self.calls() if c.startswith("run ")], [])

    def test_a_piped_token_with_no_final_newline_is_not_dropped(self):
        """`pbpaste | ... start` writes the clipboard with no newline at its end: `read` then fails at the end of the input, and the token that it read must stay."""
        done = self.run_script("start", stdin=TOKEN)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.events(), ["register: the token came in the environment"])
        self.assertEqual(self.containers_started(), ["ants-ci-runner-1"])
        self.assert_no_token_anywhere(done)

    def test_an_input_that_ends_with_nothing_in_it_is_no_token(self):
        for stdin in ("", "\n", "   "):
            done = self.run_script("start", stdin=stdin)
            self.assertNotEqual(done.returncode, 0, repr(stdin))
            self.assertIn("no token", done.stderr)
        self.assertEqual([c for c in self.calls() if c.startswith("run -d ") or c.endswith(" true")], [])

    @unittest.skipUnless(sys.platform == "darwin" and os.path.exists("/bin/bash"), "the Mac's own bash (3.2) is the one that the script must run under")
    def test_it_runs_under_the_bash_that_macos_ships(self):
        done = self.run_script("start", "--count", "1", stdin=TOKEN + "\n", bash="/bin/bash")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.run_script("status", bash="/bin/bash").returncode, 0)
        self.assertEqual(self.run_script("doctor", bash="/bin/bash").returncode, 0)
        self.assertEqual(self.run_script("prune", bash="/bin/bash").returncode, 0)
        self.assertEqual(self.run_script("stop", "--remove", bash="/bin/bash").returncode, 0)

    def test_the_platform_is_the_macs_own_unless_it_is_asked_for(self):
        self.assertEqual(self.run_script("start", "--count", "1", stdin=TOKEN + "\n").returncode, 0)
        self.assertFalse([c for c in self.calls() if "--platform" in c])
        self.setUp()
        self.assertEqual(self.run_script("start", "--count", "1", stdin=TOKEN + "\n", env={"ANTS_RUNNER_PLATFORM": "linux/amd64"}).returncode, 0)
        self.assertTrue([c for c in self.calls() if c.startswith("run -d ") and "--platform linux/amd64" in c])

    def test_an_update_replaces_the_containers_without_a_token_and_waits_for_a_job(self):
        self.assertEqual(self.run_script("start", stdin=TOKEN + "\n").returncode, 0)
        os.remove(os.path.join(self.fake, "calls"))
        self.touch("busy-ants-ci-runner-1")
        refused = self.run_script("update")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("running a job", refused.stderr)
        self.assertEqual([c for c in self.calls() if c.startswith("rm ") or c.startswith("run ")], [])
        forced = self.run_script("update", "--force")
        self.assertEqual(forced.returncode, 0, forced.stdout + forced.stderr)
        self.assertEqual(len([c for c in self.calls() if c.startswith("run -d ")]), 1)
        self.assertEqual(len([c for c in self.calls() if c.startswith("pull ")]), 1)
        self.assertNotIn("register: no token", self.events())
        self.assert_no_token_anywhere(refused, forced)

    def test_stop_keeps_the_runners_and_remove_deletes_them_with_their_volumes(self):
        self.assertEqual(self.run_script("start", "--count", "2", stdin=TOKEN + "\n").returncode, 0)
        os.remove(os.path.join(self.fake, "calls"))
        self.assertEqual(self.run_script("stop").returncode, 0)
        self.assertEqual([c for c in self.calls() if c.startswith("stop ")], ["stop ants-ci-runner-1", "stop ants-ci-runner-2"])
        self.assertEqual([c for c in self.calls() if c.startswith("rm ") or c.startswith("volume ")], [])
        self.assertEqual(self.run_script("stop", "--remove").returncode, 0)
        self.assertTrue(any(c.startswith("volume rm ants-ci-work-1 ants-ci-state-1") for c in self.calls()))
        self.assertTrue(any(c.startswith("volume rm ants-ci-work-2 ants-ci-state-2") for c in self.calls()))
        self.assertIn("rm -f ants-ci-runner-1", self.calls())

    def test_remove_deletes_each_runners_builder_with_its_cache_by_the_names_that_the_host_has_and_no_other(self):
        """The builder of a runner is the cache of its images: Docker's host runs it as a container with a volume (buildx names them after the builder, and the builder after the runner, as the job
        "Web images" of ci.yml does). `stop` keeps them; `stop --remove` deletes the ones of its runners, those that exist, from the host (the configuration of the builder is inside a runner's container,
        which an update replaces), and nothing else of Docker's."""
        self.assertEqual(self.run_script("start", "--count", "2", stdin=TOKEN + "\n").returncode, 0)
        names = self.runner_names()
        with open(os.path.join(REPO, ".github", "workflows", "ci.yml"), encoding="utf-8") as f:
            builder = re.search(r'(?m)^          builder="([^"]+)"$', f.read()).group(1)
        boxes = ["buildx_buildkit_%s0" % builder.replace("$safe_runner", name).replace("$RUNNER_NAME", name) for name in names]
        self.assertEqual(boxes, ["buildx_buildkit_ants-builder-ants-mac-10", "buildx_buildkit_ants-builder-ants-mac-20"])
        others = ["buildx_buildkit_someone-else0", "buildx_buildkit_ants-builder-ants-mac-100", "buildx_buildkit_ants-builder-ants-mac-300"]
        with open(os.path.join(self.fake, "containers"), "a", encoding="utf-8") as f:
            f.write("".join(box + "\n" for box in [boxes[0]] + others))
        with open(os.path.join(self.fake, "volumes"), "w", encoding="utf-8") as f:
            f.write("".join(box + "_state\n" for box in [boxes[0]] + others))                  # (runner 2 has run no job of the web images: it has no builder)
        self.assertEqual(self.run_script("stop").returncode, 0)
        self.assertEqual([c for c in self.calls() if "buildx_buildkit" in c], [], "stop keeps the caches")
        done = self.run_script("stop", "--remove")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        removals = [c for c in self.calls() if (c.startswith("rm ") or c.startswith("volume rm ")) and "buildx_buildkit" in c]
        self.assertEqual(removals, ["rm -f " + boxes[0], "volume rm %s_state" % boxes[0]])
        self.assertEqual([c for c in self.calls() if re.search(r"\bprune\b|^buildx ", c)], [])

    def test_stop_and_update_do_nothing_when_they_are_given_a_word_that_they_do_not_know(self):
        """`stop --rmove` must not stop the runners as `stop` does, and a mistyped `update --force` must not look as if it had waited for nothing."""
        self.assertEqual(self.run_script("start", stdin=TOKEN + "\n").returncode, 0)
        for args in (("stop", "--rmove"), ("stop", "--remove", "--now"), ("stop", "now"), ("stop", ""), ("stop", "--force"), ("update", "--forse"), ("update", "--force", "now"),
                     ("update", "--remove"), ("update", "")):
            with self.subTest(args):
                if os.path.exists(os.path.join(self.fake, "calls")):
                    self.forget_calls()
                done = self.run_script(*args)
                self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIn("%s takes %s and nothing else" % (args[0], "--remove" if args[0] == "stop" else "--force"), done.stderr)
                self.assertEqual(self.calls(), [], "nothing of Docker's was asked for, let alone changed")

    def test_removing_a_runner_whose_name_has_a_dot_matches_that_name_only(self):
        """Docker's filter is a regular expression: without the dot escaped, the builder of `second.box` would be taken to be there when only one of `secondXbox` is."""
        self.assertEqual(self.run_script("start", stdin=TOKEN + "\n", env={"ANTS_RUNNER_NAME_PREFIX": "second.box"}).returncode, 0)
        real, like = "buildx_buildkit_ants-builder-second.box-10", "buildx_buildkit_ants-builder-secondXbox-10"
        with open(os.path.join(self.fake, "containers"), "a", encoding="utf-8") as f:
            f.write(like + "\n")
        self.touch("volumes", like + "_state\n")
        self.forget_calls()
        done = self.run_script("stop", "--remove")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual([c for c in self.calls() if (c.startswith("rm ") or c.startswith("volume rm ")) and "buildx_buildkit" in c], [])
        self.assertEqual(self.run_script("start", stdin=TOKEN + "\n", env={"ANTS_RUNNER_NAME_PREFIX": "second.box"}).returncode, 0)
        with open(os.path.join(self.fake, "containers"), "a", encoding="utf-8") as f:
            f.write(real + "\n")
        self.touch("volumes", like + "_state\n" + real + "_state\n")
        self.forget_calls()
        self.assertEqual(self.run_script("stop", "--remove").returncode, 0)
        self.assertEqual([c for c in self.calls() if (c.startswith("rm ") or c.startswith("volume rm ")) and "buildx_buildkit" in c], ["rm -f " + real, "volume rm %s_state" % real])

    def test_status_says_which_runner_has_a_job_and_expects_one_runner(self):
        self.assertEqual(self.run_script("start", stdin=TOKEN + "\n").returncode, 0)
        self.touch("busy-ants-ci-runner-1")
        done = self.run_script("status")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("ants-ci-runner-1: running, since 2026-01-01T00:00:00Z; RUNNING A JOB", done.stdout)
        self.assertIn("one runner takes the jobs one after another, and 8 GB fit it", done.stdout)
        self.assertNotIn("NOTE", done.stdout)
        self.assertEqual(self.run_script("status").returncode, 0)

    def test_status_says_when_there_are_more_runners_than_the_memory_of_docker_desktop_fits(self):
        self.assertEqual(self.run_script("start", "--count", "2", stdin=TOKEN + "\n").returncode, 0)
        done = self.run_script("status")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("ants-ci-runner-2: running, since 2026-01-01T00:00:00Z\n", done.stdout)
        self.assertIn("NOTE: 2 runners are there", done.stdout)

    def test_the_image_is_the_one_that_the_dockerfile_of_the_runner_pins_by_digest_and_every_container_starts_from_it(self):
        with open(os.path.join(REPO, "tools", "private", "runner", "Dockerfile"), encoding="utf-8") as f:
            pinned = re.search(r"(?m)^FROM (\S+)$", f.read()).group(1)
        self.assertRegex(pinned, r"^[a-z0-9._/-]+:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}$")
        self.assertEqual(self.run_script("start", stdin=TOKEN + "\n").returncode, 0)
        pulls = [c for c in self.calls() if c.startswith("pull ")]
        self.assertEqual(pulls, ["pull " + pinned])
        launches = [c for c in self.calls() if c.startswith("run -d ")]
        self.assertEqual(len(launches), 1)
        for line in launches:
            self.assertTrue(line.endswith(" " + pinned), line)
        self.assertEqual(self.run_script("update").returncode, 0)
        self.assertIn("pull " + pinned, self.calls())
        other = self.run_script("update", env={"ANTS_RUNNER_IMAGE": "example/runner:test"})
        self.assertEqual(other.returncode, 0, other.stdout + other.stderr)
        self.assertIn("pull example/runner:test", self.calls())

    SHARED_FOLDERS = ("/Users", "/Volumes", "/private", "/tmp", "/var/folders")

    def probes(self):
        return [c for c in self.calls() if c.startswith("run ") and "--entrypoint sh " in c]

    def test_doctor_passes_when_no_container_sees_a_file_of_the_mac_even_where_the_mount_works(self):
        """Docker Desktop with nothing shared: the mounts of /Users, /Volumes, /private and /tmp are refused, and the one of /var/folders works and shows the VM's own folder of that name."""
        self.touch("vm_folders", "/var/folders\n")
        done = self.run_script("doctor")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        for path in self.SHARED_FOLDERS:
            self.assertIn("ok: %s is not shared" % path, done.stdout)
        self.assertNotIn("WARNING", done.stdout)
        self.assertIn(NOT_CHECKED, done.stdout)
        probes = self.probes()
        self.assertEqual(len(probes), 5)
        for line, mount, target in zip(probes, self.SHARED_FOLDERS, (r"/x/someone/Library", r"/x/Macintosh HD", r"/x/tmp/ants-doctor\.\w+", r"/x/ants-doctor\.\w+", r"/x/ab/xyz/T/ants-doctor\.\w+")):
            self.assertIn(" -v %s:/x:ro " % mount, line)                                  # (read only: the probe changes nothing)
            self.assertRegex(line, " sh %s$" % target)
        self.assertEqual(self.markers_left(), [])

    def test_doctor_warns_of_each_folder_in_which_a_container_sees_a_file_of_the_mac(self):
        for folder in self.SHARED_FOLDERS:
            self.touch("shared", folder + "\n")
            done = self.run_script("doctor")
            self.assertEqual(done.returncode, 1, folder + "\n" + done.stdout + done.stderr)
            self.assertEqual([l.split(" is shared")[0] for l in done.stdout.splitlines() if l.startswith("WARNING: ")], ["WARNING: " + folder])
            self.assertIn("File sharing", done.stderr)
        self.touch("shared", "".join(f + "\n" for f in self.SHARED_FOLDERS))
        every = self.run_script("doctor")
        self.assertEqual(every.returncode, 1)
        self.assertEqual(every.stdout.count("is shared with Docker Desktop"), 5)
        self.assertEqual(self.markers_left(), [])

    def test_doctor_does_not_call_a_folder_unshared_when_it_could_not_look(self):
        self.touch("broken")
        unsure = self.run_script("doctor")
        self.assertEqual(unsure.returncode, 1)
        self.assertEqual(unsure.stdout.count("could not tell whether"), 5)
        self.assertNotIn("is not shared", unsure.stdout)
        self.assertEqual(self.markers_left(), [])
        os.remove(os.path.join(self.fake, "broken"))
        os.rmdir(os.path.join(self.host, "private", "tmp"))                               # (no marker can be made there, and no link or disk is in /Volumes)
        os.remove(os.path.join(self.host, "Volumes", "Macintosh HD"))
        os.rmdir(os.path.join(self.host, "Volumes", "A disk image"))
        with open(os.path.join(self.bin, "getconf"), "w", encoding="utf-8") as f:
            f.write("#!/usr/bin/env bash\nexit 1\n")
        nothing = self.run_script("doctor")
        self.assertEqual(nothing.returncode, 1, nothing.stdout + nothing.stderr)
        for path in ("/Volumes", "/private", "/tmp", "/var/folders"):
            self.assertIn("WARNING: could not tell whether %s is shared: found no file of the Mac" % path, nothing.stdout)
        self.assertIn("ok: /Users is not shared", nothing.stdout)

    def test_doctor_removes_its_markers_when_it_is_interrupted(self):
        self.touch("hang")
        process = subprocess.Popen(["bash", SCRIPT, "doctor"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=self.work, env=self.environment(), start_new_session=True)
        try:
            deadline = time.monotonic() + 30
            while not os.path.exists(os.path.join(self.fake, "probing")):
                self.assertLess(time.monotonic(), deadline, "no probe started")
                time.sleep(0.05)
            self.assertEqual(len(self.markers_left()), 2)                                 # (they are there while the containers look)
            os.killpg(process.pid, signal.SIGTERM)                                        # (the script and its stand-in docker, which have a process group of their own)
            self.assertNotEqual(process.wait(timeout=30), 0)
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        self.assertEqual(self.markers_left(), [])

    def test_doctor_warns_of_memory_that_is_under_what_the_8_gb_setting_gives(self):
        self.touch("vm_folders", "/var/folders\n")
        for memory in ("4294967296", "7516192768"):                                       # (4 GiB; 7 GiB)
            self.touch("memory", memory + "\n")
            small = self.run_script("doctor")
            self.assertEqual(small.returncode, 1, memory + "\n" + small.stdout + small.stderr)
            self.assertIn("needs 8 GB", small.stdout)
        for memory in ("8290136064", "8319438848", "12884901888"):                        # (what Docker Desktop set to 8 GB has reported: about 7.72 GiB; and 12 GiB)
            self.touch("memory", memory + "\n")
            enough = self.run_script("doctor")
            self.assertEqual(enough.returncode, 0, memory + "\n" + enough.stdout + enough.stderr)
            self.assertIn("8 GB fits one runner", enough.stdout)

    def test_prune_cuts_the_cache_of_each_runners_builder_and_of_dockers_own_and_a_runner_without_a_builder_is_no_error(self):
        self.assertEqual(self.run_script("start", "--count", "2", stdin=TOKEN + "\n").returncode, 0)
        os.remove(os.path.join(self.fake, "calls"))
        done = self.run_script("prune")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        calls = self.calls()
        for k in (1, 2):
            self.assertIn("exec ants-ci-runner-%d docker buildx prune --builder ants-builder-ants-mac-%d --max-used-space 20gb -f" % (k, k), calls)
        self.assertIn("builder prune --max-used-space 20gb -f", calls)
        self.assertIn("system df", calls)
        os.remove(os.path.join(self.fake, "calls"))
        self.assertEqual(self.run_script("prune", env={"ANTS_RUNNER_CACHE_CAP": "5gb"}).returncode, 0)
        self.assertIn("builder prune --max-used-space 5gb -f", self.calls())

    def test_no_command_and_an_unknown_command_are_refused_with_the_usage(self):
        none = self.run_script()
        self.assertEqual(none.returncode, 2)
        self.assertIn("ci_runner.sh start", none.stderr)
        self.assertIn("ci_runner.sh prune", none.stderr)
        unknown = self.run_script("restart")
        self.assertNotEqual(unknown.returncode, 0)
        self.assertIn("unknown command", unknown.stderr)
        self.assertEqual(self.calls(), [])

    def test_a_host_that_is_neither_linux_nor_a_mac_is_refused(self):
        done = self.run_script("start", stdin=TOKEN + "\n", env={"FAKE_OS": "FreeBSD"})
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("Linux or on a Mac, not on FreeBSD", done.stderr)
        self.assertEqual(self.calls(), [])

    def test_a_mac_and_a_linux_host_register_runners_with_names_of_their_own_and_one_label(self):
        """A runner that registers under a name that is taken replaces the other one: a Mac and a virtual machine must be able to be registered at once. The jobs ask for one label, which both have."""
        seen = []
        for system, prefix in (("Darwin", "ants-mac"), ("Linux", "ants-vm")):
            self.setUp()
            done = self.run_script("start", "--count", "2", stdin=TOKEN + "\n", env={"FAKE_OS": system})
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            registrations = [c for c in self.calls() if c.startswith("run --rm ") and c.endswith(" true")]
            self.assertEqual([re.search(r"-e RUNNER_NAME=(\S+)", c).group(1) for c in registrations], ["%s-1" % prefix, "%s-2" % prefix])
            for line in registrations:
                self.assertIn("-e LABELS=ants-ci ", line)
            self.assert_runner_containers(2, prefix)
            self.assertIn("%s-1 %s-2" % (prefix, prefix), done.stdout)
            seen += self.runner_names()
        self.assertEqual(len(set(seen)), 4, seen)

    def test_a_variable_names_the_runners_otherwise_and_a_name_that_docker_could_not_take_is_refused(self):
        done = self.run_script("start", stdin=TOKEN + "\n", env={"ANTS_RUNNER_NAME_PREFIX": "second.box_2"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.runner_names(), ["second.box_2-1"])
        self.assertTrue([c for c in self.calls() if c.endswith(" true") and "-e RUNNER_NAME=second.box_2-1 " in c])
        self.setUp()
        for bad in ("two words", "a/b", "x;y"):
            refused = self.run_script("start", stdin=TOKEN + "\n", env={"ANTS_RUNNER_NAME_PREFIX": bad})
            self.assertNotEqual(refused.returncode, 0, bad)
            self.assertIn("ANTS_RUNNER_NAME_PREFIX", refused.stderr)
        self.assertEqual(self.calls(), [])

    def test_a_runner_keeps_the_name_that_it_was_made_with_through_update_prune_and_remove(self):
        """GitHub knows a runner by the name that it registered with, and the jobs name their builder after it: a later command without the variable, or with another one, must not rename the runner,
        and `prune` and `stop --remove` must find its builder."""
        self.assertEqual(self.run_script("start", stdin=TOKEN + "\n", env={"ANTS_RUNNER_NAME_PREFIX": "build-box"}).returncode, 0)
        self.forget_calls()
        updated = self.run_script("update", env={"ANTS_RUNNER_NAME_PREFIX": "another"})
        self.assertEqual(updated.returncode, 0, updated.stdout + updated.stderr)
        self.assertEqual(self.runner_names(), ["build-box-1"])
        self.forget_calls()
        self.assertEqual(self.run_script("prune").returncode, 0)
        self.assertIn("exec ants-ci-runner-1 docker buildx prune --builder ants-builder-build-box-1 --max-used-space 20gb -f", self.calls())
        self.touch("volumes", "buildx_buildkit_ants-builder-build-box-10_state\n")
        self.forget_calls()
        removed = self.run_script("stop", "--remove")
        self.assertEqual(removed.returncode, 0, removed.stdout + removed.stderr)
        self.assertIn("volume rm buildx_buildkit_ants-builder-build-box-10_state", self.calls())

    def test_the_script_and_the_file_that_pins_the_image_are_all_that_a_host_needs(self):
        """A virtual machine gets the two files by a copy: no checkout and no credential of GitHub."""
        copy = os.path.join(self.tmp.name, "copied")
        os.makedirs(os.path.join(copy, "runner"))
        shutil.copy2(SCRIPT, os.path.join(copy, "ci_runner.sh"))
        shutil.copy2(os.path.join(REPO, "tools", "private", "runner", "Dockerfile"), os.path.join(copy, "runner", "Dockerfile"))
        for system in ("Linux", "Darwin"):
            done = subprocess.run([os.path.join(copy, "ci_runner.sh"), "start"], input=TOKEN, capture_output=True, text=True, cwd=copy, env=self.environment({"FAKE_OS": system}), timeout=60)
            self.assertEqual(done.returncode, 0, system + done.stdout + done.stderr)
        with open(os.path.join(REPO, "tools", "private", "runner", "Dockerfile"), encoding="utf-8") as f:
            pinned = re.search(r"(?m)^FROM (\S+)$", f.read()).group(1)
        self.assertIn("pull " + pinned, self.calls())
        os.remove(os.path.join(copy, "runner", "Dockerfile"))
        without = subprocess.run([os.path.join(copy, "ci_runner.sh"), "status"], capture_output=True, text=True, cwd=copy, env=self.environment(), timeout=60)
        self.assertNotEqual(without.returncode, 0)
        self.assertIn("no runner image", without.stderr)


@unittest.skipUnless(shutil.which("bash"), "bash is needed")
class TheRunnerScriptOnALinuxMachine(Rig):
    """What the script does on Linux: the checks of `doctor`, and the Unraid host."""

    HOST_OS = "Linux"

    def setUp(self):
        super().setUp()
        for folder in ("proc", "etc"):
            os.makedirs(os.path.join(self.host, folder))
        self.mounts(PLAIN_MOUNTS)
        self.touch("virt", "kvm\n")

    def mounts(self, text):
        with open(os.path.join(self.host, "proc", "mounts"), "w", encoding="utf-8") as f:
            f.write(text)

    def doctor(self, **env):
        return self.run_script("doctor", env=env or None)

    def warnings(self, done):
        return [line for line in done.stdout.splitlines() if line.startswith("WARNING: ")]

    def assert_one_warning(self, done, needle):
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(len(self.warnings(done)), 1, done.stdout)
        self.assertIn(needle, self.warnings(done)[0])
        self.assertNotIn("A virtual machine with no share mounted", done.stdout)

    def test_a_virtual_machine_with_no_share_and_the_memory_and_disk_passes_and_no_container_is_run(self):
        done = self.doctor()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.warnings(done), [])
        for needle in ("ok: this is a virtual machine (kvm)", "ok: no share of the host or of another machine is mounted", "ok: no folder of the host is offered by a 9p or virtiofs tag",
                       "ok: no disk but the one that holds /", "ok: 17179869184 bytes of memory", "ok: 100000000000 bytes free where Docker stores its data (/var/lib/docker)",
                       "A virtual machine with no share mounted or offered by a tag and no other disk"):
            self.assertIn(needle, done.stdout)
        self.assertIn(NOT_CHECKED, done.stdout)
        self.assertEqual(self.lines_of("df-calls"), ["-Pk /var/lib/docker"])            # (the folder that Docker names)
        self.assertEqual([c for c in self.calls() if c.startswith("run ")], [])
        self.assertEqual(self.markers_left(), [])

    def test_doctor_warns_of_each_kind_of_share_that_is_mounted_and_names_where(self):
        for kind in ("9p", "virtiofs", "cifs", "smb3", "nfs", "nfs4", "vboxsf", "vmhgfs", "fuse.vmhgfs-fuse", "prl_fs", "fuse.sshfs"):
            with self.subTest(kind):
                self.mounts(PLAIN_MOUNTS + "source /mnt/shared-%s %s rw 0 0\n" % (kind.replace(".", "-"), kind))
                self.assert_one_warning(self.doctor(), "a share is mounted at /mnt/shared-%s (%s)" % (kind.replace(".", "-"), kind))
        self.mounts(PLAIN_MOUNTS + "a /mnt/a virtiofs rw 0 0\nb /mnt/b cifs rw 0 0\n")
        both = self.doctor()
        self.assertEqual((both.returncode, len(self.warnings(both))), (1, 2), both.stdout)

    def tag(self, folder, name, text):
        folder = os.path.join(self.host, *folder.split("/"))
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "wb") as f:
            f.write(text)

    def test_doctor_warns_of_a_folder_that_the_host_offers_by_a_tag_although_nothing_is_mounted(self):
        """A share that is attached to the virtual machine and not mounted is in no line of /proc/mounts, and a job, which is root, can mount it. (The 9p driver ends its tag with a zero byte.)"""
        self.tag("sys/bus/virtio/drivers/9pnet_virtio/virtio3", "mount_tag", b"hostshare\0")
        self.assert_one_warning(self.doctor(), "the host offers this machine a folder, 9p hostshare: a job can mount it")
        shutil.rmtree(os.path.join(self.host, "sys"))
        self.tag("sys/fs/virtiofs/0", "tag", b"appdata\n")
        self.assert_one_warning(self.doctor(), "the host offers this machine a folder, virtiofs appdata: ")
        self.tag("sys/bus/virtio/drivers/9pnet_virtio/virtio3", "mount_tag", b"hostshare\0")
        self.tag("sys/bus/virtio/drivers/9pnet_virtio/virtio4", "mount_tag", b"second\0")
        every = self.doctor()
        self.assertEqual(every.returncode, 1)
        self.assertEqual([w.split("a folder, ")[1].split(":")[0] for w in self.warnings(every)], ["9p hostshare", "9p second", "virtiofs appdata"])

    def test_doctor_warns_of_a_tag_that_it_cannot_read(self):
        os.makedirs(os.path.join(self.host, "sys", "fs", "virtiofs", "0", "tag"))          # (a folder where the file would be: it cannot be read as one)
        self.assert_one_warning(self.doctor(), "virtiofs (a tag that cannot be read)")

    def test_a_driver_with_no_device_and_no_folder_at_all_are_no_tag(self):
        os.makedirs(os.path.join(self.host, "sys", "bus", "virtio", "drivers", "9pnet_virtio"))
        os.makedirs(os.path.join(self.host, "sys", "fs", "virtiofs"))
        done = self.doctor()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_doctor_warns_of_every_disk_that_does_not_hold_the_root(self):
        self.touch("lsblk-all", "vda disk 100G\nvdb disk 2T\nsda disk 931.5G\nvda1 part 1G\n")
        done = self.doctor()
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual([w.split("is attached, ")[1].split(":")[0] for w in self.warnings(done)], ["vdb (2T)", "sda (931.5G)"])
        self.touch("lsblk-all", "vda disk 100G\nvdaa disk 2T\n")                              # (a name that begins like the root's disk is another disk)
        self.assert_one_warning(self.doctor(), "a disk that does not hold / is attached, vdaa (2T)")

    def test_every_disk_under_a_root_that_spans_two_holds_it_and_memory_loops_and_drives_are_no_disks(self):
        self.touch("lsblk-holds", "vg-root lvm\nvda3 part\nvda disk\nvg-root lvm\nvdb1 part\nvdb disk\n")
        self.touch("lsblk-all", "vda disk 50G\nvdb disk 50G\nzram0 disk 8G\nloop0 loop 74M\nsr0 rom 1024M\n")
        done = self.doctor()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_doctor_does_not_call_the_disks_fine_when_it_could_not_look(self):
        for name, text in (("findmnt-broken", ""), ("lsblk-broken", ""), ("root-source", ""), ("lsblk-holds", ""), ("lsblk-holds", "overlay lvm\n"), ("lsblk-all", "")):
            with self.subTest("%s %r" % (name, text)):
                self.touch(name, text)
                self.assert_one_warning(self.doctor(), "could not tell which disks this machine has beside the one that holds /")
                os.remove(os.path.join(self.fake, name))
        os.remove(os.path.join(self.bin, "findmnt"))
        if not shutil.which("findmnt"):
            self.assert_one_warning(self.doctor(), "could not tell which disks")

    def test_doctor_says_that_the_network_is_not_checked_after_a_no_too(self):
        os.remove(os.path.join(self.fake, "virt"))
        done = self.doctor()
        self.assertEqual(done.returncode, 1)
        self.assertIn(NOT_CHECKED, done.stdout)

    def test_doctor_does_not_call_the_shares_fine_when_it_could_not_look(self):
        os.remove(os.path.join(self.host, "proc", "mounts"))
        self.assert_one_warning(self.doctor(), "could not tell whether a share is mounted")

    def test_doctor_warns_of_a_machine_that_is_no_virtual_machine(self):
        os.remove(os.path.join(self.fake, "virt"))
        self.assert_one_warning(self.doctor(), "this is not a virtual machine: a job has the Docker socket, so it controls the whole machine")
        self.touch("virt", "kvm\n")
        self.touch("container", "lxc\n")
        self.assert_one_warning(self.doctor(), "this is a container (lxc)")
        os.remove(os.path.join(self.fake, "container"))
        os.remove(os.path.join(self.bin, "systemd-detect-virt"))
        if not shutil.which("systemd-detect-virt"):                                      # (a machine with systemd has the real one on the PATH too)
            self.assert_one_warning(self.doctor(), "could not tell whether this is a virtual machine")

    def test_doctor_wants_12_gb_of_memory(self):
        for memory in ("8319438848", "11811160064"):                                     # (8 GB; 11 GiB)
            self.touch("memory", memory + "\n")
            self.assert_one_warning(self.doctor(), "give it at least 12 GB")
        for memory in ("12348030976", "12570000000", "16777216000"):                      # (the limit; what a machine that was given 12 GB may report; one given 16 GB)
            self.touch("memory", memory + "\n")
            enough = self.doctor()
            self.assertEqual(enough.returncode, 0, memory + enough.stdout)

    def test_doctor_wants_40_gb_free_where_docker_stores_its_data(self):
        self.touch("free", "39062499\n")                                                  # (a kilobyte of 1024 bytes less than 40 GB)
        self.assert_one_warning(self.doctor(), "a runner and its caches need 40 GB")
        self.touch("free", "39062500\n")
        self.assertEqual(self.doctor().returncode, 0)
        self.touch("df-broken")
        self.assert_one_warning(self.doctor(), "could not tell how much disk is free where Docker stores its data (/var/lib/docker)")

    def test_doctor_and_start_say_how_to_make_docker_answer(self):
        self.touch("down")
        for command in ("doctor", "start", "status"):
            done = self.run_script(command, stdin=TOKEN + "\n")
            self.assertEqual(done.returncode, 1, command)
            self.assertIn("Docker does not answer", done.stderr)
            self.assertIn("usermod -aG docker", done.stderr)
            self.assertNotIn("Docker Desktop", done.stderr)
        self.assertEqual([c for c in self.calls() if c.startswith("run ")], [])

    def test_an_unraid_host_is_warned_of_and_start_refuses_it_unless_it_is_forced(self):
        """Unraid is the system of a home server with everything on it: a job with the Docker socket would control it all. It is known by its file and by the name of its kernel's release."""
        os.remove(os.path.join(self.fake, "virt"))
        for sign, env in (("file", None), ("kernel", {"FAKE_RELEASE": "6.12.0-Unraid"})):
            with self.subTest(sign):
                marker = os.path.join(self.host, "etc", "unraid-version")
                if sign == "file":
                    with open(marker, "w", encoding="utf-8") as f:
                        f.write('version="7.0.0"\n')
                warned = self.run_script("doctor", env=env)
                self.assertEqual(warned.returncode, 1)
                self.assertTrue([w for w in self.warnings(warned) if "Unraid" in w], warned.stdout)
                self.assertTrue([w for w in self.warnings(warned) if "not a virtual machine" in w], warned.stdout)
                refused = self.run_script("start", stdin=TOKEN + "\n", env=env)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("Unraid", refused.stderr)
                self.assertIn("--force", refused.stderr)
                self.assertNotIn("Registration token", refused.stderr)
                self.assertEqual([c for c in self.calls() if c.startswith("run ") or c.startswith("pull ")], [])
                self.assert_no_token_anywhere(warned, refused)
                if sign == "file":
                    os.remove(marker)
        with open(os.path.join(self.host, "etc", "unraid-version"), "w", encoding="utf-8") as f:
            f.write('version="7.0.0"\n')
        forced = self.run_script("start", "--force", stdin=TOKEN + "\n")
        self.assertEqual(forced.returncode, 0, forced.stdout + forced.stderr)
        self.assert_runner_containers(1, "ants-vm")

    def test_a_machine_that_is_no_unraid_host_starts_without_force(self):
        done = self.run_script("start", stdin=TOKEN)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assert_runner_containers(1, "ants-vm")
        self.assert_no_token_anywhere(done)

    def test_status_and_the_notes_of_more_runners_say_nothing_of_docker_desktop(self):
        started = self.run_script("start", "--count", "2", stdin=TOKEN + "\n")
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        self.assertIn("NOTE: 2 runners compile side by side", started.stderr)
        done = self.run_script("status")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Docker: 10 processors and 17179869184 bytes of memory for all containers", done.stdout)
        self.assertIn("NOTE: 2 runners are there", done.stdout)
        self.assertNotIn("Docker Desktop", started.stdout + started.stderr + done.stdout + done.stderr)
        self.assertEqual(self.run_script("prune").returncode, 0)
        self.assertIn("exec ants-ci-runner-2 docker buildx prune --builder ants-builder-ants-vm-2 --max-used-space 20gb -f", self.calls())


if __name__ == "__main__":
    unittest.main()

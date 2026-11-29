#!/usr/bin/env python3
"""tools/private/runner_mac.sh, the script that starts the CI runners of this repository in Docker containers on the maintainer's Mac (run by ./run_tests.sh --fast and by the CI).

It is run here against a stand-in `docker` that records what it was asked and answers from a few files, so that no Docker, no network and no GitHub is needed. What is held: the registration token
(a secret of the person who types it) goes to one throwaway container through the environment and nowhere else (not an argument, not a file, not the log, not the containers that stay); a
runner that is registered starts again, and an update replaces its container, without a token; a count, a missing Docker and a running job are refused or told; and the containers have what the
workflow's jobs need (the labels, the Docker socket, a work volume and a state volume of their own, the restart policy).

Nothing here is public: the exported tree has neither the script nor this test.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPT = os.path.join(REPO, "tools", "private", "runner_mac.sh")
TOKEN = "AAAA-not-a-real-token-BBBB"

# A stand-in for docker. `calls` has one line for each call (its arguments); the other files are what the script may ask about: `registered-K` (the state volume of runner K holds a
# registration), `containers` (one name a line), `busy-NAME` (a job is running in it), `down` (Docker Desktop is not running).
FAKE_DOCKER = r"""#!/usr/bin/env bash
echo "$*" >> "$FAKE_DIR/calls"
case "$1" in
    info)
        [ ! -e "$FAKE_DIR/down" ] || exit 1
        [ $# -eq 1 ] || echo "Docker Desktop: 10 processors and 8319438848 bytes of memory"
        ;;
    pull) ;;
    run)
        all="$*"
        case " $all " in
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
                ;;
        esac
        ;;
    ps)
        re=".*"
        for a in "$@"; do case "$a" in name=*) re="${a#name=}" ;; esac; done
        [ ! -e "$FAKE_DIR/containers" ] || sort -u "$FAKE_DIR/containers" | grep -E -- "$re"
        ;;
    top) [ ! -e "$FAKE_DIR/busy-$2" ] || echo "root 12 1 0 00:00 ? 00:00:01 /actions-runner/bin/Runner.Worker spawnclient 1 2" ;;
    inspect) echo "running, since 2026-01-01T00:00:00Z" ;;
    logs) echo "Listening for Jobs" ;;
    rm)
        for name in "$@"; do grep -vx -- "$name" "$FAKE_DIR/containers" > "$FAKE_DIR/containers.new" 2>/dev/null; mv "$FAKE_DIR/containers.new" "$FAKE_DIR/containers" 2>/dev/null; done
        ;;
    start|stop|volume) ;;
    *) echo "the stand-in docker does not know: $*" >&2; exit 99 ;;
esac
exit 0
"""


@unittest.skipUnless(shutil.which("bash"), "bash is needed")
class TheRunnerScript(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fake = os.path.join(self.tmp.name, "fake")
        self.bin = os.path.join(self.tmp.name, "bin")
        self.work = os.path.join(self.tmp.name, "work")
        for folder in (self.fake, self.bin, self.work):
            os.makedirs(folder)
        with open(os.path.join(self.bin, "docker"), "w", encoding="utf-8") as f:
            f.write(FAKE_DOCKER)
        os.chmod(os.path.join(self.bin, "docker"), 0o755)

    def run_script(self, *args, stdin="", env=None, bash=None):
        environment = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], FAKE_DIR=self.fake, FAKE_TOKEN=TOKEN, HOME=self.work)
        environment.pop("RUNNER_TOKEN", None)
        environment.update(env or {})
        return subprocess.run([bash or "bash", SCRIPT, *args], input=stdin, capture_output=True, text=True, cwd=self.work, env=environment, timeout=60)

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

    def test_the_script_is_executable_and_stops_at_the_first_failure(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))
        self.assertEqual(subprocess.run(["bash", "-n", SCRIPT], capture_output=True).returncode, 0)
        with open(SCRIPT, encoding="utf-8") as f:
            self.assertIn("set -euo pipefail", f.read())

    def test_a_token_in_the_argument_registers_the_runners_through_the_environment_and_the_containers_that_stay_have_none(self):
        done = self.run_script("start", TOKEN)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.events(), ["register: the token came in the environment"] * 2)
        launches = [c for c in self.calls() if c.startswith("run -d ")]
        self.assertEqual(len(launches), 2)
        for k, line in enumerate(launches, 1):
            for needle in ("--restart unless-stopped", "--name ants-ci-runner-%d" % k, "-e RUNNER_NAME=ants-mac-%d" % k, "-e LABELS=ants-mac", "-v /var/run/docker.sock:/var/run/docker.sock",
                           "-v ants-ci-state-%d:/runner-state" % k, "-v ants-ci-work-%d:/_work" % k, "-e CONFIGURED_ACTIONS_RUNNER_FILES_DIR=/runner-state", "-e DISABLE_AUTOMATIC_DEREGISTRATION=true"):
                self.assertIn(needle, line)
            self.assertNotIn("RUNNER_TOKEN", line)
        registrations = [c for c in self.calls() if c.startswith("run --rm ") and c.endswith(" true")]
        self.assertEqual(len(registrations), 2)
        for line in registrations:
            self.assertRegex(line, r"(^| )-e RUNNER_TOKEN( |$)")                          # (the name only: the value is the script's environment, not an argument)
            self.assertNotIn("RUNNER_TOKEN=", line)
        self.assert_no_token_anywhere(done)

    def test_without_a_token_the_script_asks_for_it_and_takes_it_from_the_keyboard_only(self):
        done = self.run_script("start", "--count", "1", stdin=TOKEN + "\n")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Registration token", done.stderr)
        self.assertEqual(self.events(), ["register: the token came in the environment"])
        self.assertEqual(len([c for c in self.calls() if c.startswith("run -d ")]), 1)
        self.assert_no_token_anywhere(done)

    def test_a_registered_runner_starts_again_and_a_missing_container_is_made_again_without_a_token(self):
        self.assertEqual(self.run_script("start", TOKEN).returncode, 0)
        os.remove(os.path.join(self.fake, "calls"))
        os.remove(os.path.join(self.fake, "events"))
        again = self.run_script("start")                                                  # (no token, no keyboard: it must not ask)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(self.events(), [])
        self.assertEqual(len([c for c in self.calls() if c.startswith("start ")]), 2)
        self.assertEqual([c for c in self.calls() if c.startswith("run -d ")], [])
        os.remove(os.path.join(self.fake, "containers"))                                  # (the containers were deleted, the state volumes were not)
        os.remove(os.path.join(self.fake, "calls"))
        remade = self.run_script("start")
        self.assertEqual(remade.returncode, 0, remade.stdout + remade.stderr)
        self.assertEqual(len([c for c in self.calls() if c.startswith("run -d ")]), 2)
        self.assertEqual(self.events(), [])

    def test_a_runner_that_is_not_registered_and_has_no_token_is_refused_before_anything_starts(self):
        done = self.run_script("start", stdin="")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("no token", done.stderr)
        self.assertEqual([c for c in self.calls() if c.startswith("run -d ") or c.endswith(" true")], [])

    def test_the_count_is_from_one_to_four_and_docker_must_be_running(self):
        for count in ("0", "5", "x"):
            done = self.run_script("start", "--count", count, TOKEN)
            self.assertNotEqual(done.returncode, 0, count)
            self.assertIn("--count", done.stderr)
        self.assertEqual([c for c in self.calls() if c.startswith("run ")], [])
        self.touch("down")
        done = self.run_script("start", TOKEN)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("Docker Desktop is not running", done.stderr)
        self.assertEqual([c for c in self.calls() if c.startswith("run ")], [])

    @unittest.skipUnless(sys.platform == "darwin" and os.path.exists("/bin/bash"), "the Mac's own bash (3.2) is the one that the script must run under")
    def test_it_runs_under_the_bash_that_macos_ships(self):
        done = self.run_script("start", "--count", "1", TOKEN, bash="/bin/bash")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.run_script("status", bash="/bin/bash").returncode, 0)
        self.assertEqual(self.run_script("stop", "--remove", bash="/bin/bash").returncode, 0)

    def test_the_platform_is_the_macs_own_unless_it_is_asked_for(self):
        self.assertEqual(self.run_script("start", "--count", "1", TOKEN).returncode, 0)
        self.assertFalse([c for c in self.calls() if "--platform" in c])
        self.setUp()
        self.assertEqual(self.run_script("start", "--count", "1", TOKEN, env={"ANTS_RUNNER_PLATFORM": "linux/amd64"}).returncode, 0)
        self.assertTrue([c for c in self.calls() if c.startswith("run -d ") and "--platform linux/amd64" in c])

    def test_an_update_replaces_the_containers_without_a_token_and_waits_for_a_job(self):
        self.assertEqual(self.run_script("start", TOKEN).returncode, 0)
        os.remove(os.path.join(self.fake, "calls"))
        self.touch("busy-ants-ci-runner-2")
        refused = self.run_script("update")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("running a job", refused.stderr)
        self.assertEqual([c for c in self.calls() if c.startswith("rm ") or c.startswith("run ")], [])
        forced = self.run_script("update", "--force")
        self.assertEqual(forced.returncode, 0, forced.stdout + forced.stderr)
        self.assertEqual(len([c for c in self.calls() if c.startswith("run -d ")]), 2)
        self.assertEqual(len([c for c in self.calls() if c.startswith("pull ")]), 1)
        self.assertNotIn("register: no token", self.events())
        self.assert_no_token_anywhere(refused, forced)

    def test_stop_keeps_the_runners_and_remove_deletes_them_with_their_volumes(self):
        self.assertEqual(self.run_script("start", TOKEN).returncode, 0)
        os.remove(os.path.join(self.fake, "calls"))
        self.assertEqual(self.run_script("stop").returncode, 0)
        self.assertEqual([c for c in self.calls() if c.startswith("stop ")], ["stop ants-ci-runner-1", "stop ants-ci-runner-2"])
        self.assertEqual([c for c in self.calls() if c.startswith("rm ") or c.startswith("volume ")], [])
        self.assertEqual(self.run_script("stop", "--remove").returncode, 0)
        self.assertTrue(any(c.startswith("volume rm ants-ci-work-1 ants-ci-state-1") for c in self.calls()))
        self.assertTrue(any(c.startswith("volume rm ants-ci-work-2 ants-ci-state-2") for c in self.calls()))
        self.assertIn("rm -f ants-ci-runner-1", self.calls())

    def test_status_says_which_runner_has_a_job(self):
        self.assertEqual(self.run_script("start", TOKEN).returncode, 0)
        self.touch("busy-ants-ci-runner-1")
        done = self.run_script("status")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("ants-ci-runner-1: running, since 2026-01-01T00:00:00Z; RUNNING A JOB", done.stdout)
        self.assertIn("ants-ci-runner-2: running, since 2026-01-01T00:00:00Z\n", done.stdout)
        self.assertEqual(self.run_script("status").returncode, 0)

    def test_no_command_and_an_unknown_command_are_refused_with_the_usage(self):
        none = self.run_script()
        self.assertEqual(none.returncode, 2)
        self.assertIn("runner_mac.sh start", none.stderr)
        unknown = self.run_script("restart")
        self.assertNotEqual(unknown.returncode, 0)
        self.assertIn("unknown command", unknown.stderr)
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()

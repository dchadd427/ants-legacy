#!/usr/bin/env python3
"""The work repository's own CI workflow keeps its promises (run by ./run_tests.sh --fast and by the CI). The public repository's workflow (the five platforms, as export/overlay/.github/workflows/ci.yml,
and as .github/workflows/ci.yml in the exported tree) is held by tests/scripts/test_ci_workflow.py; its machinery is tests/scripts/ci_workflow.py. The file held here is .github/workflows/ci.yml of this
(private) repository: Linux only, every job on a runner that tools/private/runner_mac.sh starts on the maintainer's Mac (tests/scripts/test_runner_mac.py holds the script), with the quick tier, the dry run of
the export, the game's own tests (what the public workflow runs on Linux: ctest without the `private` label, the tool self-tests, the E2E runner, the start script, the python tests of the public files), the tests that
CMake labels `private`, the server's script suites, the python tests of the files that stay private, and the images. Held as the public file is (the legs, the names, the small jobs that carry the required names,
ctest, the swallowed failures), and by what is its own: the machine of every job, the draft (and the Dependabot pull request) that gets the quick tier only, the actions pinned by commit, the label that picks the ctest
tests and the files that the python slices pick (the private and the public ones together are every test once), the parts of the script suite, and what the Docker legs do so that runners that share one Docker do not
meet (one tag for each leg of each run, and cleanup filters that cannot match another leg's or another run's names).

Nothing here is public: the exported tree has neither this workflow nor this test.
"""
import fnmatch
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ci_workflow as ci  # noqa: E402
from ci_workflow import Workflow, checkouts_that_keep_credentials, legs_of, read, steps_that_run, title  # noqa: E402

WORKFLOW = Workflow(os.path.join(REPO, ".github", "workflows", "ci.yml"))
PUBLIC = Workflow(os.path.join(REPO, "export", "overlay", ".github", "workflows", "ci.yml"))
yaml = ci.yaml

REQUIRED = ("Quick tier", "Export dry run", "Linux (private tests)", "Linux (game tests)", "Web (Docker images)")
AGGREGATES = {"linux": (["linux_tests"], False), "game": (["game_tests"], False), "web": (["web_image", "web_stack"], False)}
TEST_JOBS = ("linux_tests", "game_tests")
DOCKER_JOBS = ("web_image", "web_stack", "image_files")                                           # (the jobs that make images, containers and volumes in the host's Docker)
DEPENDABOT = "dependabot[bot]"
GATE = "github.event_name != 'pull_request' || (!github.event.pull_request.draft && github.actor != 'dependabot[bot]')"
RUNS_ON = ["self-hosted", "linux", "ants-mac"]                       # (the labels that tools/private/runner_mac.sh gives its runners)
EVENTS = (("a draft pull request", "pull_request", True, "alice"), ("a pull request that is ready", "pull_request", False, "alice"), ("a pull request that Dependabot opened or updated", "pull_request", False, DEPENDABOT),
          ("a pull request that a person marked ready after Dependabot opened it", "pull_request", False, "alice"), ("a push", "push", None, "alice"), ("a manual run", "workflow_dispatch", None, "alice"))
PLATFORM_CHECKS = ("Linux (GCC)", "macOS (Apple clang)", "Windows (MSVC 2022)", "Windows (MSVC 2026)")      # (the public repository's, named in the documents that both repositories have)


def code_lines(workflow, job):
    return [l for l in workflow.job_block(job) if not l.lstrip().startswith("#")]


def names_of(workflow):
    return {job: next(re.match(r"^    name: (.*)$", l).group(1) for l in workflow.job_block(job) if re.match(r"^    name: ", l)) for job in workflow.job_ids()}


def problems_of_the_draft(doc):
    """What each event does to each job, by the job's own `if` as GitHub reads it: the quick tier runs for every event; every other job (the small jobs that carry the required names too: they decide with
    always() whatever their needs did) runs for a push, a manual run and a pull request that is ready, and is skipped for a draft, which cannot be merged, and for a pull request that Dependabot opened or updated
    (its weekly pull requests would each take the Mac for an hour: the maintainer marks one ready, and then the actor is a person)."""
    problems = []
    for what, event, draft, actor in EVENTS:
        def lookup(path, event=event, draft=draft, actor=actor):
            values = {"github.event_name": event, "github.event.pull_request.draft": draft, "github.actor": actor}
            if path not in values:
                raise KeyError(path)
            return values[path]
        for job_id, job in doc["jobs"].items():
            for status in (("success", "failure") if job.get("needs") else ("success",)):                  # (the status of a job whose needs failed: always() still runs it)
                runs = ci.truthy(ci.evaluate(str(job.get("if", "success()")), lookup, status))
                expected = job_id == "quick" or event != "pull_request" or (draft is False and actor != DEPENDABOT)
                if status == "failure" and "always()" not in str(job.get("if", "")):
                    expected = False
                if runs != expected:
                    problems.append("%s %s for %s (its needs: %s)" % (job_id, "runs" if runs else "is skipped", what, status))
    return problems


class TheWorkflow(unittest.TestCase):
    """.github/workflows/ci.yml: the jobs, the required names, the machine, what runs when."""

    def test_it_has_the_names_of_the_private_checks_and_no_job_that_decides_what_runs(self):
        self.assertTrue(WORKFLOW.exists)
        names = names_of(WORKFLOW)
        self.assertEqual([names[j] for j in ("quick", "export_dry_run", "linux", "game", "web")], list(REQUIRED))
        self.assertEqual(WORKFLOW.job_ids(), ["quick", "export_dry_run", "linux_tests", "linux", "game_tests", "game", "web_image", "web_stack", "web", "image_files"])
        self.assertNotIn("changes", WORKFLOW.job_ids(), "a path filter would leave a required name waiting for ever: the draft test of each job is the only filter")
        self.assertNotIn("light", WORKFLOW.code().lower())

    def test_every_job_runs_on_the_maintainers_runner_and_on_nothing_else(self):
        for job in WORKFLOW.job_ids():
            self.assertEqual([l for l in WORKFLOW.job_block(job) if l.startswith("    runs-on:")], ["    runs-on: [self-hosted, linux, ants-mac]"], job)
        if yaml:
            for job_id, job in WORKFLOW.doc["jobs"].items():
                self.assertEqual(job["runs-on"], RUNS_ON, job_id)

    def test_the_triggers_and_the_concurrency(self):
        self.assertRegex(WORKFLOW.head(), r"(?m)^on:\n  pull_request:\n(?:    #.*\n)*    types: \[opened, synchronize, reopened, ready_for_review\]\n  push:\n    branches: \[main, home-next\]\n  workflow_dispatch:\n")
        self.assertNotIn("edited", re.search(r"(?m)^    types: .*$", WORKFLOW.head()).group(0), "a new title or text of a pull request would cancel a run that takes an hour: nothing here reads the base branch")
        self.assertNotRegex(WORKFLOW.head(), r"(?m)^  push:\s*$\n  pull_request")                   # no bare `push:` (every branch)
        group = re.search(r"(?m)^concurrency:\n  group: (.+)\n  cancel-in-progress: true\n", WORKFLOW.text)
        self.assertTrue(group, "a newer run of a pull request cancels the older one: the Mac has one run of each")
        self.assertEqual(group.group(1), "ci-${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}")
        for job in WORKFLOW.job_ids():
            self.assertFalse(any(l == "    concurrency:" for l in WORKFLOW.job_block(job)), job)

    @unittest.skipUnless(yaml, "PyYAML is needed")
    def test_a_draft_gets_the_quick_tier_only_and_everything_else_gets_the_whole_set(self):
        self.assertEqual(problems_of_the_draft(WORKFLOW.doc), [])

    def test_every_job_has_a_time_limit_and_the_matrices_do_not_stop_at_the_first_failure(self):
        for job in WORKFLOW.job_ids():
            self.assertTrue(any(re.match(r"^    timeout-minutes: \d+$", l) for l in WORKFLOW.job_block(job)), job)
            if job in ("web_image", "web_stack"):                                            # (measured on the Mac: 5.5 and 4.5 minutes cold; a build that hangs must not hold the one machine for an hour and a half)
                limit = int(next(re.match(r"^    timeout-minutes: (\d+)$", l).group(1) for l in WORKFLOW.job_block(job) if re.match(r"^    timeout-minutes: \d+$", l)))
                self.assertLessEqual(limit, 15, job)
            if any("matrix:" in l for l in WORKFLOW.job_block(job)):
                self.assertTrue(any(l.strip() == "fail-fast: false" for l in WORKFLOW.job_block(job)), job)

    def test_no_deploy_no_secret_no_repository_variable_and_no_more_permissions_than_it_needs(self):
        self.assertNotIn("deploy", WORKFLOW.job_ids())
        code = WORKFLOW.code()
        for word in ("secrets.", "vars.", "webhook", "deploy"):
            self.assertNotIn(word, code.lower())
        self.assertRegex(WORKFLOW.text, r"(?m)^permissions:\n  contents: read\n")
        self.assertNotIn("write", re.findall(r"(?m)^\s+(?:actions|contents|pull-requests|issues|packages|id-token|checks|statuses|deployments): (read|write)$", WORKFLOW.text))
        self.assertEqual(checkouts_that_keep_credentials(WORKFLOW.text), [])
        self.assertGreater(len(re.findall(r"uses: actions/checkout@", WORKFLOW.text)), 5)

    def test_every_action_is_pinned_to_the_commit_of_a_release_that_the_comment_after_it_names(self):
        """A tag can be moved to another commit, and the jobs run with the runner's rights and the host's Docker: every action, first-party or not, names the commit, and the release stands in a comment (the form that
        Dependabot raises: the commit and the comment together; .github/dependabot.yml)."""
        lines = [l for l in WORKFLOW.text.splitlines() if re.match(r"^\s+(- )?uses: ", l)]
        self.assertGreater(len(lines), 10)
        for line in lines:
            self.assertRegex(line.strip(), r"^(- )?uses: [A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40} # v\d+(\.\d+){0,2}$", "an action that is not pinned to a commit with its release in a comment: " + line.strip())
        self.assertEqual(len(re.findall(r"uses: ", WORKFLOW.text)), len(lines), "a `uses:` that is not at the start of a line is one that this check did not read")
        by_release = {}
        for line in lines:
            action, commit, release = re.search(r"uses: ([^@\s]+)@([0-9a-f]{40}) # (\S+)", line).groups()
            by_release.setdefault((action, release), set()).add(commit)
        for key, commits in by_release.items():
            self.assertEqual(len(commits), 1, "one release of %s, two commits: %s" % (key, sorted(commits)))

    def test_the_quick_tier_and_the_dry_run(self):
        self.assertEqual([l.strip() for l in WORKFLOW.job_block("quick") if l.strip().startswith("run: ./run_tests.sh")], ["run: ./run_tests.sh --fast"])
        self.assertIn('        run: bash export/dry_run.sh "$GITHUB_WORKSPACE/public_tree"', WORKFLOW.job_block("export_dry_run"))
        for job in ("quick", "export_dry_run"):                                              # (the python tests of the tree that the job builds configure with the default generator: test_cmake_version reads the files that Makefiles write)
            self.assertNotIn("CMAKE_GENERATOR", "\n".join(WORKFLOW.job_block(job)), job)
        self.assertTrue(os.path.isfile(os.path.join(REPO, "export", "dry_run.sh")))
        self.assertTrue(os.path.isfile(os.path.join(REPO, "export", "make_tree.py")))
        script = read(os.path.join(REPO, "export", "dry_run.sh"))
        steps = ("python3 export/classify.py", "python3 export/check_export.py --links", 'python3 export/make_tree.py "$tree" --git', "python3 export/sync.py --release", "python3 tests/scripts/test_export_first.py",
                 "python3 tests/scripts/test_export_sync.py", "./run_tests.sh --fast")
        for needle in steps:
            self.assertIn(needle, script)
        commands = [script.index("\n" + needle) for needle in steps]
        self.assertEqual(commands, sorted(commands), "the lists, then the links, then the tree, then the release made from it, then the export's own tests, then the tree's quick tier")
        self.assertIn("--dry-run", script[script.index("python3 export/sync.py --release"):].split("\n")[0], "the release is made in a throwaway clone: nothing is left behind")

    def test_the_dry_run_has_git_filter_repo_and_requires_it(self):
        """The first export's test is skipped where git filter-repo is not installed; this job is where it must run, so it installs the package and says that the test must not be skipped."""
        block = "\n".join(code_lines(WORKFLOW, "export_dry_run"))
        self.assertRegex(block, r"apt-get install .* git-filter-repo\b")
        self.assertIn('ANTS_REQUIRE_FILTER_REPO: "1"', block)

    def test_the_jobs_install_what_the_runners_image_lacks_and_github_s_machines_had(self):
        """The runner's image is Ubuntu with the Docker CLI, git, a compiler, python3 and node: CMake is not in it (GitHub's machines had it), and every job that configures a build installs it."""
        for job in ("quick", "export_dry_run", "linux_tests", "game_tests"):
            self.assertRegex("\n".join(code_lines(WORKFLOW, job)), r"apt-get install [^\n]* cmake\b", job)

    def test_the_legs_run_only_the_parts_of_this_repository_and_the_scripts_leg_runs_every_part_of_the_server_script(self):
        block = "\n".join(WORKFLOW.job_block("linux_tests"))
        self.assertEqual(sorted(re.findall(r"(?m)^            part: (\S+)$", block)), ["ctest", "python", "python", "python", "scripts"])
        self.assertEqual(re.findall(r"(?m)^            slice: (\S+)$", block), ["1/3", "2/3", "3/3"])
        self.assertIn('ctest --test-dir build --output-on-failure --timeout 900 --parallel 4 --no-tests=error -L private\n', block + "\n")
        self.assertEqual(block.count("--no-tests=error"), 1)
        self.assertNotIn("test_start_game.sh", block, "the legs of the game's own tests run the start script's suite")
        self.assertNotIn("e2e_runner", block, "... and the E2E runner, the tool self-tests and the players' maps")
        self.assertIn("bash tests/scripts/test_ants_server.sh --list-parts | xargs -P 5 -I{} bash tests/scripts/test_ants_server.sh --part {} || status=1", block)
        parts = subprocess.run(["bash", os.path.join(REPO, "tests", "scripts", "test_ants_server.sh"), "--list-parts"], capture_output=True, text=True).stdout.split()
        self.assertGreaterEqual(len(parts), 6)

    def test_the_game_legs_run_what_the_public_workflow_runs_on_linux_except_what_the_private_legs_run(self):
        block = "\n".join(WORKFLOW.job_block("game_tests"))
        self.assertEqual(sorted(re.findall(r"(?m)^            part: (\S+)$", block)), ["ctest-long", "ctest-lookups", "ctest-rest", "python", "python", "python", "scripts"])
        self.assertEqual(re.findall(r"(?m)^            slice: (\S+)$", block), ["1/3", "2/3", "3/3"])
        block = "\n".join(code_lines(WORKFLOW, "game_tests"))
        self.assertEqual(block.count("--no-tests=error"), 3, "each of the three ctest calls finds a test or fails")
        self.assertIn('-LE private -E "${CTEST_ALONE}|${CTEST_LONG}"', block, "the others: not the private tests (the legs of `linux_tests` run them), not the two lists above")
        for needle in ("build/map_sweep --selftest", "build/bot_arena --selftest", "build/replay_tool --selftest", "build/lvl_tool --selftest", "build/map_sweep Community-Maps", "tools/community_maps.py verify Community-Maps",
                       "build_e2e/e2e_runner --all", "bash tests/scripts/test_start_game.sh", "python3 tools/check_version_consistency.py"):
            self.assertIn(needle, block)
        self.assertNotIn("test_ants_server.sh", block, "the server's script suites are the private legs'")
        self.assertNotRegex(block, r"-L private", "the label that the private leg picks is not picked here")
        self.assertIn("name: game-test-logs-${{ matrix.id }}", block, "the logs of the two test jobs do not share an artifact name")

    @unittest.skipUnless(yaml, "PyYAML is needed")
    def test_the_checks_of_the_legs_the_names_and_the_small_jobs(self):
        doc = WORKFLOW.doc
        self.assertEqual(ci.problems_of_the_legs(doc, TEST_JOBS), [])
        self.assertEqual(ci.problems_of_the_names(doc, REQUIRED), [])
        self.assertEqual(ci.problems_of_the_aggregates(doc, AGGREGATES, systems=("linux", "game", "web")), [])
        self.assertEqual(ci.problems_of_ctest(doc), [])
        ran = {leg["id"]: [title(s) for s in steps_that_run(doc["jobs"]["linux_tests"], leg) if ci.is_test_step(s)] for leg in legs_of(doc["jobs"]["linux_tests"])}
        self.assertEqual(sorted(ran), ["ctest", "python-1", "python-2", "python-3", "scripts"])
        self.assertEqual([len(v) for _, v in sorted(ran.items())], [1, 1, 1, 1, 1])
        game = {leg["id"]: [title(s) for s in steps_that_run(doc["jobs"]["game_tests"], leg) if ci.is_test_step(s)] for leg in legs_of(doc["jobs"]["game_tests"])}
        self.assertEqual(sorted(game), ["ctest-long", "ctest-lookups", "ctest-rest", "python-1", "python-2", "python-3", "scripts"])
        self.assertEqual({k: len(v) for k, v in game.items()}, {"ctest-long": 1, "ctest-lookups": 1, "ctest-rest": 1, "python-1": 1, "python-2": 1, "python-3": 1, "scripts": 3})

    @unittest.skipUnless(yaml and shutil.which("bash"), "PyYAML and bash are needed")
    def test_the_small_jobs_pass_for_exactly_the_results_that_the_rule_lets_through(self):
        self.assertEqual(ci.problems_of_how_the_aggregates_decide(WORKFLOW.doc, AGGREGATES), [])

    @unittest.skipUnless(yaml, "PyYAML is needed")
    def test_no_failure_is_swallowed_in_a_job_a_leg_a_step_or_a_gate(self):
        self.assertEqual(ci.problems_of_swallowed_failures(WORKFLOW.doc, AGGREGATES), [])
        self.assertNotIn("continue-on-error", WORKFLOW.text)

    @unittest.skipUnless(yaml and shutil.which("bash") and shutil.which("python3"), "PyYAML, bash and python3 are needed")
    def test_the_python_slices_of_the_two_test_jobs_are_the_private_and_the_public_test_files_and_together_every_group_once(self):
        """The step's own script of each job is run, with the runner asked for its list instead of the tests: the slices of `linux_tests` are every group of every test file that export/private.txt lists, and no
        group of a file that the public repository has; those of `game_tests` are the groups of the files that the export lists as public; together they are every group of every test file, once."""
        listed = subprocess.run([sys.executable, os.path.join(REPO, "tests", "scripts", "run_python_tests.py"), "--list"], capture_output=True, text=True).stdout.splitlines()
        all_groups = [l.split("\t")[0] for l in listed]
        self.assertGreater(len(all_groups), 200)
        together = []
        for job, kind, word in (("linux_tests", "private", "private python tests"), ("game_tests", "public", "the public files")):
            name, script = WORKFLOW.step_of(job, "run_python_tests.py")
            self.assertIn(word, name.lower(), job)
            script = script.replace("tests/scripts/run_python_tests.py", "tests/scripts/run_python_tests.py --list")
            picked, per_slice = [], []
            for k in (1, 2, 3):
                done = subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=REPO, env=dict(os.environ, SLICE="%d/3" % k), capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                labels = [line.split("\t")[0] for line in done.stdout.splitlines() if "\t" in line]
                per_slice.append(len(labels))
                picked += labels
            self.assertEqual(len(picked), len(set(picked)), "a group in two slices of " + job)
            files = subprocess.run([sys.executable, os.path.join(REPO, "export", "classify.py"), "--list", kind], capture_output=True, text=True).stdout.split()
            modules = {re.sub(r"\.py$", "", os.path.basename(p)) for p in files if re.fullmatch(r"tests/scripts/test_[A-Za-z0-9_]+\.py", p)}
            expected = sorted(label for label in all_groups if label.split(".")[0].split("[")[0] in modules)
            self.assertEqual(sorted(picked), expected, job)
            self.assertGreater(len(picked), 100, job)
            self.assertGreater(min(per_slice), 10, "three slices that each have work: " + job)
            together += picked
        self.assertEqual(sorted(together), sorted(all_groups), "the private and the public slices together are every group once")

    @unittest.skipUnless(shutil.which("cmake") and shutil.which("ctest"), "CMake is needed")
    def test_the_label_that_the_ctest_leg_picks_is_on_every_test_of_the_private_cmake_files_and_on_no_other(self):
        registered = set()
        for folder in ("test_db", "test_ctl", "test_server", "test_app_server"):
            registered |= set(re.findall(r"add_test\(NAME (\w+)", read(os.path.join(REPO, "tests", folder, "CMakeLists.txt"))))
        self.assertGreater(len(registered), 25)
        with tempfile.TemporaryDirectory() as tmp:
            configured = subprocess.run(["cmake", "-S", REPO, "-B", tmp], capture_output=True, text=True)
            if configured.returncode != 0:
                if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("RUNNER_OS") == "Linux":
                    self.fail("CMake did not configure on a Linux machine of the CI:\n" + configured.stdout[-2000:] + configured.stderr[-2000:])
                self.skipTest("this machine cannot configure the project (SDL2?)")
            listed = subprocess.run(["ctest", "--test-dir", tmp, "-N", "-L", "^private$"], capture_output=True, text=True).stdout
            labelled = set(re.findall(r"Test\s+#\d+: (\w+)", listed))
            everything = set(re.findall(r"Test\s+#\d+: (\w+)", subprocess.run(["ctest", "--test-dir", tmp, "-N"], capture_output=True, text=True).stdout))
            if yaml:
                env = WORKFLOW.doc["jobs"]["game_tests"]["env"]
                names = lambda *args: set(re.findall(r"Test\s+#\d+: (\w+)", subprocess.run(["ctest", "--test-dir", tmp, "-N", *args], capture_output=True, text=True).stdout))
                alone, long_ones = names("-R", env["CTEST_ALONE"]), names("-R", env["CTEST_LONG"])
                rest = names("-LE", "private", "-E", "%s|%s" % (env["CTEST_ALONE"], env["CTEST_LONG"]))
        self.assertEqual(labelled, registered, "ctest -L private runs exactly the tests of cmake/private.cmake")
        self.assertGreater(len(everything - labelled), 80, "the game's own tests are not behind the label")
        if yaml:
            self.assertEqual(alone, {"test_engine_lookups"})
            self.assertEqual(len(long_ones), 5, "the five long tests that the game legs name: a renamed one would make the leg find fewer")
            for one, other in ((alone, long_ones), (alone, rest), (long_ones, rest), (alone, labelled), (long_ones, labelled), (rest, labelled)):
                self.assertEqual(one & other, set())
            self.assertEqual(alone | long_ones | rest | labelled, everything, "the private leg and the game legs run every test of the project, each once")


class TheImageLegs(unittest.TestCase):
    """The web image, the server, hub and converter images and the check that a Dockerfile change leaves them as they were: the legs behind "Web (Docker images)". The runners share the host's Docker, so
    what a run makes carries the run's number and the run removes it, and a container is reached by its address, not by a port that the host would publish."""

    def test_the_web_legs_build_the_three_images_and_check_the_stack_file(self):
        image, stack = "\n".join(WORKFLOW.job_block("web_image")), "\n".join(WORKFLOW.job_block("web_stack"))
        block = image + "\n" + stack
        for needle in (" -t ants-beta:ci-$RUN_TAG ", " -f Dockerfile.server -t ants-server:ci-$RUN_TAG ", " -f Dockerfile.hub -t ants-hub:ci-$RUN_TAG .", "nginx -t", "docker compose -f docker-compose.stack.yml config --quiet", ):
            self.assertIn(needle, block)
        self.assertNotIn("--target", block)          # (the images are built whole: the server is the last stage of Dockerfile.server, see the test below)
        # the legs split the work and neither does the other's
        for needle in ("-t ants-beta:ci-", "nginx -t", "web_routes_check.py", "lvl_core_check.js"):
            self.assertIn(needle, image)
            self.assertNotIn(needle, stack)
        for needle in ("Dockerfile.server", "Dockerfile.hub", "docker compose"):
            self.assertIn(needle, stack)
            self.assertNotIn(needle, image)
        self.assertEqual([l for l in WORKFLOW.job_block("web_image") + WORKFLOW.job_block("web_stack") if l.startswith("    needs:")], [], "the two legs start together: neither waits for the other")

    def test_the_image_check_lists_the_map_makers_files(self):
        web = "\n".join(WORKFLOW.job_block("web_image"))
        for script in sorted(os.path.basename(f) for f in glob.glob(os.path.join(REPO, "web", "front", "mapmaker_*.js"))):
            self.assertTrue(("front/" + script) in web, "the image check does not list the map maker's script %s" % script)

    def test_the_images_are_built_by_buildx_with_a_layer_cache_in_a_folder_and_built_whole(self):
        """The cache changes the time and not the image: the same Dockerfile and context, `docker buildx build --load` into the local daemon (so that every later step runs the same image), the cache in a
        folder that the first-party actions/cache keeps (no other action), written to a new folder and swapped in (so that it does not grow), and keyed by the files that the compile layers of the
        Dockerfile read: the files copied before the compile, and nothing that is copied after it (web/, VERSION, web/shell.html, Original-Ants/ and, for the server, tools/ do not recompile the game)."""
        for job, folder, key_files, not_in_key in (
                ("web_image", "web", ("'Dockerfile'", "'.dockerignore'", "'docker/emsdk_warm.cpp'", "'src/**'", "'CMakeLists.txt'", "'cmake/**'", "'include/**'"), ("web/", "VERSION", "Original-Ants", "tools/")),
                ("web_stack", "server", ("'Dockerfile.server'", "'.dockerignore'", "'src/**'", "'third_party/**'", "'CMakeLists.txt'", "'cmake/**'", "'include/**'"), ("web/", "VERSION", "Original-Ants", "tools/"))):
            block = "\n".join(WORKFLOW.job_block(job))
            self.assertIn("--driver docker-container --driver-opt image=moby/buildkit:v0.19.0\n", block, job)      # (a release of the builder, not a moving tag)
            self.assertRegex(block, r"uses: actions/cache@[0-9a-f]{40} # v\d+\n", job)               # (the first-party action that keeps the cache folder, pinned like every action)
            self.assertIn("path: /tmp/docker-cache/%s\n" % folder, block, job)
            self.assertIn("restore-keys: docker-%s-\n" % folder, block, job)
            key = next(l for l in WORKFLOW.job_block(job) if l.strip().startswith("key: docker-%s-" % folder))
            for needle in key_files:
                self.assertIn(needle, key, job)
            for needle in not_in_key:
                self.assertNotIn(needle, key, "%s: the key must not change with %s (the Dockerfile copies it after the compile)" % (job, needle))
            self.assertEqual(re.findall(r"'([^']*)'", key).count("Dockerfile" if job == "web_image" else "Dockerfile.server"), 1, job)
            self.assertIn("--cache-from type=local,src=/tmp/docker-cache/%s" % folder, block, job)
            self.assertIn("--cache-to type=local,dest=/tmp/docker-cache/%s-new,mode=max" % folder, block, job)
            self.assertIn("rm -rf /tmp/docker-cache/%s && mv /tmp/docker-cache/%s-new /tmp/docker-cache/%s" % (folder, folder, folder), block, job)
            for line in WORKFLOW.job_block(job):
                if "docker buildx build" in line:
                    self.assertIn("--load", line, "an image that is not loaded cannot be run by the next step: " + line)
                    self.assertNotIn("--push", line)
                    self.assertNotIn("--platform", line, "the image is the runner's own")
            self.assertNotIn("docker build ", block, "every build of the leg goes through the builder with --load")
            self.assertNotIn("docker/build-push-action", block)
            self.assertNotIn("docker/setup-buildx-action", block)

    def test_each_runner_has_a_builder_of_its_own_that_a_later_run_finds_again(self):
        """A runner is one container that lives from run to run, and the runners share one Docker: a builder named by the runner is made once (a second `create` of a name fails) and is not another runner's."""
        for job in ("web_image", "web_stack"):
            block = "\n".join(code_lines(WORKFLOW, job))
            self.assertIn('builder="ants-builder-$RUNNER_NAME"', block, job)
            self.assertIn('docker buildx inspect "$builder" > /dev/null 2>&1 || docker buildx create --name "$builder" --driver docker-container', block, job)
            self.assertIn('docker buildx use "$builder"', block, job)
            self.assertNotIn("--name ants-builder ", block, job)

    def test_what_a_run_makes_in_the_hosts_docker_carries_its_number_is_reached_by_its_address_and_is_removed_by_the_last_step(self):
        for job in ("web_image", "web_stack"):
            lines = code_lines(WORKFLOW, job)
            block = "\n".join(lines)
            self.assertIn("      RUN_TAG: ${{ github.run_id }}-${{ github.run_attempt }}-${{ github.job }}\n", "\n".join(WORKFLOW.job_block(job)) + "\n", job)
            for line in lines:
                if re.search(r"\bdocker (run|create)\b", line):
                    for name in re.findall(r"--name (\S+)", line) + re.findall(r"\s-v (ants-\S+?):", line):
                        self.assertRegex(name, r"-\$RUN_TAG(-data)?$", "%s: a container or a volume of a run without the run's number: %s" % (job, line.strip()))
                    self.assertNotRegex(line, r"\s-p\s|\s--publish", "%s: a port that is published is the host's, not the runner's: %s" % (job, line.strip()))
                for image in re.findall(r"\bants-(?:beta|server|hub|img)\b(?!-)(?!:ci-\$\{?RUN_TAG)", line):
                    self.fail("%s: an image without the run's number (%s): %s" % (job, image, line.strip()))
            steps = WORKFLOW.steps_of(job)
            self.assertIn("        if: ${{ always() }}", steps[-2], "the step before the last removes what the run made, whatever happened before")
            self.assertTrue(any("xargs -r docker rm -f" in l for l in steps[-2]))
            self.assertTrue(any("docker rmi -f" in l for l in steps[-2]))
            self.assertNotIn(" || true", block)
        routes = "\n".join(WORKFLOW.step_of("web_image", "web_routes_check.py --web")[1].splitlines())
        self.assertIn("{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", routes)
        self.assertNotIn("127.0.0.1", routes)
        self.assertGreaterEqual(routes.count("http://$site/"), 3)

    def test_the_last_step_of_each_docker_job_cuts_the_build_cache_to_a_size_whatever_happened(self):
        """The Mac's disk is what the cache of every build fills: the cache of the runner's own builder (the web legs make one) and Docker's own (what `docker build` of the image check uses) are cut to 20 GB, the
        part that was used last is kept. The flag is `--max-used-space`: the one that BuildKit's own cap is called since `--keep-storage` was renamed (`--reserved-space`, which keeps at least that much)."""
        for job in DOCKER_JOBS:
            last = WORKFLOW.steps_of(job)[-1]
            self.assertIn("        if: ${{ always() }}", last, job)
            commands = [l.strip() for l in last if l.strip().startswith("docker ") or l.strip().startswith("run: docker ")]
            self.assertIn("docker builder prune --max-used-space 20gb -f", [c.replace("run: ", "") for c in commands], job)
            if job != "image_files":                                                           # (the image check builds with the default builder: it makes none)
                self.assertIn('docker buildx prune --builder "ants-builder-$RUNNER_NAME" --max-used-space 20gb -f', commands, job)
            self.assertNotIn("--keep-storage", "\n".join(last), "the flag is renamed; a runner's Docker would warn at every run")
            self.assertNotIn("--all", "\n".join(last), "the internal images of the builder are not pruned")

    def test_the_legs_of_one_run_and_the_runs_of_one_leg_have_names_that_the_cleanup_of_no_other_matches(self):
        """Two legs of a run (`web_image`, `web_stack`, `image_files`) and two runs of a leg (a re-run, a run of another pull request, a second runner if one is started) share the host's Docker: the cleanup of one must not remove what another is using (a
        container that a test of the other leg is asking, an image that it has just built). Each leg has a tag of its own (the run's numbers and the job's name), and each filter of its last steps names what its own steps
        make: here every filter of every leg and run is tried against every name that every other leg and run makes, and against its own (it must take all of them, or something is left behind)."""
        def tag_of(job, run, attempt):
            template = WORKFLOW.doc["jobs"][job]["env"]["RUN_TAG"]
            values = {"github.run_id": run, "github.run_attempt": attempt, "github.job": job}
            return re.sub(r"\$\{\{\s*([\w.]+)\s*\}\}", lambda m: str(values[m.group(1)]), template)

        def expand(text, tag):
            return re.sub(r"\$\{RUN_TAG\}|\$RUN_TAG", tag, text)

        def made(job, tag):
            """(containers, volumes, images) that the steps of the job make, by their names: what `--name`, `-v ants-...:` and `-t ants-...` say, and, for the image check, the names that its script gives"""
            containers, volumes, images = [], [], []
            for line in code_lines(WORKFLOW, job):
                containers += [expand(n, tag) for n in re.findall(r"--name (ants-\S+)", line)]
                volumes += [expand(n, tag) for n in re.findall(r"\s-v (ants-\S+?):", line)]
                images += [expand(n, tag) for n in re.findall(r"\s-t (ants-\S+)", line)]
            if job == "image_files":
                script = read(os.path.join(REPO, "tools", "image_files_diff.sh"))
                removal = next(l for l in script.splitlines() if "docker image rm -f" in l)
                images += ["ants-image-diff-%s-%s" % (tag, suffix) for suffix in re.findall(r'"\$tag-([a-z-]+)"', removal)]
            return containers, volumes, [i if ":" in i else i + ":latest" for i in images]

        def filters(job, tag):
            """(container name regexes, volume name regexes, image reference globs) of the step that removes what the run made"""
            text = next(("\n".join(step) for step in WORKFLOW.steps_of(job) if "Remove this run's" in step[0]), None)
            self.assertIsNotNone(text, job)
            text = expand(text.replace("\\$", "$"), tag)
            return (re.findall(r'docker ps -aq --filter "name=([^"]+)"', text), re.findall(r'docker volume ls -q --filter "name=([^"]+)"', text), re.findall(r'--filter "reference=([^"]+)"', text))

        runs = [(123, 1), (123, 2), (1234, 1), (12, 31), (1, 231), (11, 12), (1, 1)]
        tags = {(job, run, attempt): tag_of(job, run, attempt) for job in DOCKER_JOBS for run, attempt in runs}
        self.assertEqual(len(set(tags.values())), len(tags), "a tag that two legs or two runs share: " + str(sorted(tags.values())))
        for (job, run, attempt), tag in tags.items():
            self.assertRegex(tag, r"^[A-Za-z0-9_.-]+$", "a tag that a container name, a volume name or an image tag cannot have")
            self.assertTrue(tag.startswith("%s-%s-" % (run, attempt)) and tag.endswith("-" + job), "the tag of a leg names the run, the attempt and the job: " + tag)
        for (job_a, run_a, attempt_a), tag_a in tags.items():
            take_containers, take_volumes, take_images = filters(job_a, tag_a)
            self.assertTrue(take_containers or take_volumes or take_images, job_a)
            for (job_b, run_b, attempt_b), tag_b in tags.items():
                containers, volumes, images = made(job_b, tag_b)
                taken = ([c for c in containers if any(re.search(f, c) for f in take_containers)] + [v for v in volumes if any(re.search(f, v) for f in take_volumes)]
                         + [i for i in images if any(fnmatch.fnmatchcase(i, f) for f in take_images)])
                if (job_a, run_a, attempt_a) == (job_b, run_b, attempt_b):
                    self.assertEqual(sorted(taken), sorted(containers + volumes + images), "%s of run %s.%s leaves something behind, or its own filters are not the ones that name its things" % (job_a, run_a, attempt_a))
                else:
                    self.assertEqual(taken, [], "the cleanup of %s (run %s.%s) removes what %s (run %s.%s) makes" % (job_a, run_a, attempt_a, job_b, run_b, attempt_b))

    def test_the_server_is_the_last_stage_of_its_dockerfile_because_the_ci_and_the_stacks_build_it_without_a_target(self):
        stages = re.findall(r"(?m)^FROM\s+\S+\s+AS\s+(\S+)\s*$", read(os.path.join(REPO, "Dockerfile.server")))
        self.assertEqual(stages[-1], "runner")
        for name in ("docker-compose.stack.yml",):
            code = "\n".join(l for l in read(os.path.join(REPO, name)).splitlines() if not l.lstrip().startswith("#"))
            self.assertNotIn("target:", code, name)

    def test_the_image_check_runs_for_a_pull_request_that_changes_a_dockerfile_and_is_behind_no_required_name(self):
        behind = [job for _, (jobs, _) in AGGREGATES.items() for job in jobs]
        self.assertNotIn("image_files", behind)
        block = "\n".join(WORKFLOW.job_block("image_files"))
        self.assertIn("fetch-depth: 0", block)
        self.assertIn('bash tools/image_files_diff.sh --base "$PR_BASE_SHA" --diagnose', block)

    def test_the_emscripten_image_of_the_public_workflow_is_the_one_that_the_dockerfile_builds_with(self):
        pinned = re.search(r"(?m)^FROM (emscripten/emsdk:\S+) AS ", read(os.path.join(REPO, "Dockerfile")))
        used = re.search(r"(?m)^      EMSDK_IMAGE: (\S+)$", PUBLIC.text)
        self.assertTrue(pinned and used)
        self.assertEqual(used.group(1), pinned.group(1), "the public repository's web check builds with the compiler that the site's image is built with")


@unittest.skipUnless(yaml, "PyYAML is needed")
class TheChecksCanFail(unittest.TestCase):
    """The checks above are not vacuous: a copy of the workflow with one breakage in it is judged."""

    def judged(self, old, new, check, job=None):
        """`check` of the workflow with `old` replaced by `new`, which must be in the text once (in the job `job`, when one is named: the two test jobs have steps that read alike)."""
        if job is None:
            self.assertEqual(WORKFLOW.text.count(old), 1, "the text to break is not there exactly once: " + old)
            return check(yaml.safe_load(WORKFLOW.text.replace(old, new)))
        block = "\n".join(WORKFLOW.job_block(job))
        self.assertEqual(block.count(old), 1, "the text to break is not there exactly once in %s: %s" % (job, old))
        return check(yaml.safe_load(WORKFLOW.text.replace(block, block.replace(old, new))))

    def test_a_typo_in_the_part_of_a_step_leaves_a_leg_with_nothing_to_run(self):
        for old, new, word, job in (("matrix.part == 'ctest' }}", "matrix.part == 'ctests' }}", "ctests", "linux_tests"),
                                    ("steps.build.conclusion == 'success' && matrix.part == 'scripts' }}", "steps.build.conclusion == 'success' && matrix.part == 'script' }}", "script", "linux_tests"),
                                    ("matrix.part == 'python' }}\n        env:", "matrix.part == 'pyhton' }}\n        env:", "pyhton", "linux_tests"),
                                    ("matrix.part == 'ctest-long' }}", "matrix.part == 'ctest-longs' }}", "ctest-longs", "game_tests"),
                                    ("steps.build_e2e.conclusion == 'success' && matrix.part == 'scripts' }}", "steps.build_e2e.conclusion == 'success' && matrix.part == 'script' }}", "script", "game_tests"),
                                    ("matrix.part == 'python' }}\n        env:", "matrix.part == 'pyhton' }}\n        env:", "pyhton", "game_tests")):
            with self.subTest(word + " in " + job):
                problems = self.judged(old, new, lambda doc: ci.problems_of_the_legs(doc, TEST_JOBS), job)
                self.assertTrue(any("which no leg has" in p and word in p and p.startswith(job) for p in problems), problems)

    def test_a_ctest_that_may_find_nothing_and_a_name_used_twice_are_found(self):
        old = "--parallel 4 --no-tests=error -L private"
        self.assertTrue(any("a ctest without --no-tests=error" in p for p in self.judged(old, old.replace(" --no-tests=error", ""), ci.problems_of_ctest)))
        problems = self.judged("    name: Export dry run\n", "    name: Quick tier\n", lambda doc: ci.problems_of_the_names(doc, REQUIRED))
        self.assertTrue(any("two checks are named 'Quick tier'" in p or "'Export dry run' is reported 0 times" in p for p in problems), problems)
        problems = self.judged("name: linux-test-logs-${{ matrix.id }}", "name: linux-test-logs", lambda doc: ci.problems_of_the_names(doc, REQUIRED))
        self.assertTrue(any("two legs upload the artifact 'linux-test-logs'" in p for p in problems), problems)

    def test_a_small_job_that_misses_a_leg_or_does_not_always_run_is_found(self):
        problems = self.judged("    needs: [web_image, web_stack]\n", "    needs: [web_image]\n", lambda doc: ci.problems_of_the_aggregates(doc, AGGREGATES, systems=("linux",)))
        self.assertTrue(any(p.startswith("web: needs") for p in problems), problems)
        old = "    if: ${{ always() && (" + GATE + ") }}\n    runs-on: [self-hosted, linux, ants-mac]\n    timeout-minutes: 5\n    steps:\n      - name: Did every Linux job pass?"
        problems = self.judged(old, old.replace("always() && ", ""), lambda doc: ci.problems_of_the_aggregates(doc, AGGREGATES, systems=("linux",)))
        self.assertTrue(any("runs only when its needs passed" in p for p in problems), problems)

    @unittest.skipUnless(shutil.which("bash"), "bash is needed")
    def test_a_small_job_that_passes_what_it_should_not_is_found(self):
        for old, new, word, job in (('[ "$RESULT" = success ] ||', '[ "$RESULT" != cancelled ] ||', "linux passes when", "linux"),
                                    ('[ "$RESULT" = success ] ||', '[ "$RESULT" != cancelled ] ||', "game passes when", "game"),
                                    ('[ "$IMAGE" = success ] && [ "$STACK" = success ] ||', '[ "$IMAGE" = success ] ||', "web passes when", "web")):
            with self.subTest(word):
                problems = self.judged(old, new, lambda doc: ci.problems_of_how_the_aggregates_decide(doc, AGGREGATES, thorough=False), job)
                self.assertTrue(any(p.startswith(word) for p in problems), (word, problems[:3]))

    def test_a_swallowed_failure_is_found(self):
        for old, new, word, job in (("python3 tests/scripts/run_python_tests.py --only \"$only\" --shard \"$SLICE\" || status=1", "python3 tests/scripts/run_python_tests.py --only \"$only\" --shard \"$SLICE\" || true", "linux_tests: 'Private python tests", "linux_tests"),
                                    ("bash tests/scripts/test_ants_server.sh --part {} || status=1", "bash tests/scripts/test_ants_server.sh --part {} || echo failed", "linux_tests: 'Script suites", "linux_tests"),
                                    ("python3 tests/scripts/run_python_tests.py --only \"$only\" --shard \"$SLICE\" || status=1", "python3 tests/scripts/run_python_tests.py --only \"$only\" --shard \"$SLICE\" || true", "game_tests: 'Repository checks", "game_tests"),
                                    ("python3 tools/check_version_consistency.py || status=1", "python3 tools/check_version_consistency.py", "game_tests: 'Repository checks", "game_tests"),
                                    ("        run: build_e2e/e2e_runner --all", "        run: build_e2e/e2e_runner --all || true", "game_tests: 'Opaque-box E2E runner", "game_tests"),
                                    ("bash tests/scripts/test_start_game.sh || status=1", "bash tests/scripts/test_start_game.sh || echo failed", "game_tests: 'Script suites", "game_tests"),
                                    ("        run: ./run_tests.sh --fast", "        run: ./run_tests.sh --fast || true", "quick: 'The quick tier", "quick"),
                                    ("        run: bash export/dry_run.sh \"$GITHUB_WORKSPACE/public_tree\"", "        run: bash export/dry_run.sh \"$GITHUB_WORKSPACE/public_tree\" || exit 0", "export_dry_run: 'Dry run of the export", "export_dry_run"),
                                    ("      - name: Did every Linux job pass?\n", "      - name: Did every Linux job pass?\n        if: ${{ failure() }}\n", "linux: the step 'Did every Linux job pass?' has `if`", "linux"),
                                    ("      - name: Did every game test job pass?\n", "      - name: Did every game test job pass?\n        if: ${{ failure() }}\n", "game: the step 'Did every game test job pass?' has `if`", "game")):
            with self.subTest(word):
                problems = self.judged(old, new, lambda doc: ci.problems_of_swallowed_failures(doc, AGGREGATES), job)
                self.assertTrue(any(p.startswith(word) for p in problems), (word, problems))

    def test_a_job_that_runs_for_a_draft_or_a_quick_tier_that_does_not_run_is_found(self):
        gate = "    if: ${{ " + GATE + " }}\n"
        linux_tests = "    name: Linux tests (${{ matrix.name }})\n    runs-on: [self-hosted, linux, ants-mac]\n"
        game_tests = "    name: Game tests (${{ matrix.name }})\n    runs-on: [self-hosted, linux, ants-mac]\n"
        for old, new, word in ((linux_tests + gate, linux_tests, "linux_tests runs for a draft pull request"),
                               (game_tests + gate, game_tests, "game_tests runs for a draft pull request"),
                               (linux_tests + gate, linux_tests + gate.replace(" && github.actor != 'dependabot[bot]'", ""), "linux_tests runs for a pull request that Dependabot opened or updated"),
                               (game_tests + gate, game_tests + gate.replace("!github.event.pull_request.draft && ", ""), "game_tests runs for a draft pull request"),
                               ("    if: ${{ always() && (" + GATE + ") }}\n    runs-on: [self-hosted, linux, ants-mac]\n    timeout-minutes: 5\n    steps:\n      - name: Did every game test job pass?",
                                "    if: ${{ always() }}\n    runs-on: [self-hosted, linux, ants-mac]\n    timeout-minutes: 5\n    steps:\n      - name: Did every game test job pass?", "game runs for a draft pull request"),
                               ("    if: ${{ always() && (" + GATE + ") }}\n    runs-on: [self-hosted, linux, ants-mac]\n    timeout-minutes: 5\n    steps:\n      - name: Did every Linux job pass?",
                                "    if: ${{ always() }}\n    runs-on: [self-hosted, linux, ants-mac]\n    timeout-minutes: 5\n    steps:\n      - name: Did every Linux job pass?", "linux runs for a draft pull request"),
                               ("  quick:\n    name: Quick tier\n    runs-on: [self-hosted, linux, ants-mac]\n", "  quick:\n    name: Quick tier\n    runs-on: [self-hosted, linux, ants-mac]\n    if: ${{ github.event_name != 'pull_request' }}\n", "quick is skipped for a draft pull request")):
            with self.subTest(word):
                problems = self.judged(old, new, problems_of_the_draft)
                self.assertTrue(any(p.startswith(word) for p in problems), (word, problems))


class ThePublicWorkflowIsNotThisOne(unittest.TestCase):
    """The five platform checks belong to the public repository: this workflow has none of their jobs, and the overlay file that the export puts in that repository's place keeps them."""

    def test_this_workflow_has_no_platform_job_and_the_public_one_has_all_four_platforms(self):
        for job in WORKFLOW.job_ids():
            self.assertNotRegex(job, r"^(macos|windows)", job)
        public = names_of(PUBLIC)
        for name in PLATFORM_CHECKS:
            self.assertIn(name, public.values())
            self.assertNotIn(name, names_of(WORKFLOW).values())


class Documents(unittest.TestCase):
    """What the documents say about the pipeline is what the files do (the documents name them instead of restating them where they can; these are the facts that they must state)."""

    @classmethod
    def setUpClass(cls):
        cls.deploy = read(os.path.join(REPO, "docs", "private", "WORKFLOW_DEPLOY.md"))
        cls.workflow = read(os.path.join(REPO, "docs", "WORKFLOW.md"))
        cls.agents = read(os.path.join(REPO, "AGENTS.md"))
        cls.testing = read(os.path.join(REPO, "docs", "TESTING.md"))
        cls.readme = read(os.path.join(REPO, "export", "README.md"))

    def test_the_required_checks_are_named_where_a_person_decides_about_merging(self):
        for name in REQUIRED:
            self.assertIn(name, self.deploy)
            self.assertIn(name, self.agents)
        for name in PLATFORM_CHECKS:                                                          # (the documents that the public repository has name its checks; the table of docs/TESTING.md has a row for each)
            self.assertIn(name, self.workflow)
            self.assertIn("| " + name + " |", self.testing)
        self.assertIn("(Linux GCC, macOS Apple clang, Windows MSVC 2022, Windows MSVC 2026, Web)", self.agents)   # (AGENTS.md says in short form that those five run in the public repository)

    def test_the_runner_is_documented_where_the_deploy_is_and_the_script_it_names_exists(self):
        self.assertIn("## CI on the maintainer's Mac", self.deploy)
        for needle in ("tools/private/runner_mac.sh start", "tools/private/runner_mac.sh status", "tools/private/runner_mac.sh doctor", "tools/private/runner_mac.sh prune", "`update`", "`stop`", "`stop --remove`", "Docker Desktop", "ants-mac",
                       "File sharing", "~/ants-runner"):
            self.assertIn(needle, self.deploy)
        self.assertTrue(os.access(os.path.join(REPO, "tools", "private", "runner_mac.sh"), os.X_OK))
        self.assertNotIn("cutover/ci.yml", self.readme + self.deploy + self.agents, "the staged workflow is the live one now")

    def test_the_page_of_the_runner_says_one_runner_at_the_8_gb_that_docker_desktop_has_and_the_script_agrees(self):
        """The Mac has 16 GB and Docker Desktop stays at 8: one runner, jobs one after another. The page and the workflow's header say it, and `doctor` of the script warns below the same 8 GB (the script's own
        tests, test_runner_mac.py, hold its default and its threshold)."""
        self.assertNotIn("12 GB or more", self.deploy)
        self.assertNotIn("ants-mac-2", self.deploy)
        self.assertIn("one runner", self.deploy)
        self.assertIn("8 GB", self.deploy)
        self.assertIn("one runner", WORKFLOW.text)
        with open(os.path.join(REPO, "tools", "private", "runner_mac.sh"), encoding="utf-8") as f:
            threshold = int(re.search(r"(?m)^MIN_MEMORY=(\d+)", f.read()).group(1))
        self.assertTrue(7.5e9 < threshold <= 8.2e9, threshold)                              # (Docker Desktop's 8 GB setting reports 8.3 GB and passes; a 7 GB one reports about 7.3 and does not)

    def test_the_documents_and_the_workflow_say_the_same_of_the_required_checks_and_of_the_plan_that_they_need(self):
        """The branch protection of a private repository needs a paid plan: the workflow's header, the page of the runner and the rules of AGENTS.md all say that the five checks are required once the plan allows it, and name them."""
        for name, text in (("ci.yml", WORKFLOW.text), ("WORKFLOW_DEPLOY.md", self.deploy), ("AGENTS.md", self.agents)):
            self.assertIn("once the plan allows it", text, name)
            for check in REQUIRED:
                self.assertIn(check, text, name)
        self.assertNotIn("four required", self.agents + self.deploy)
        self.assertNotIn("four checks", self.deploy)

    def test_the_documents_say_that_ci_does_not_deploy(self):
        self.assertIn("CI does not deploy", self.workflow + self.deploy)
        self.assertIn("automatic update", self.workflow + self.deploy)
        self.assertNotIn("deploy hook", self.testing)

    def test_the_agents_rules_say_what_the_workflow_says(self):
        for needle in ("pull request", "CI is the full gate", "merge commit", "tools/mutate.py", "`./run_tests.sh --asan`, CI has none", "Documents and comments say what and why, briefly"):
            self.assertIn(needle, self.agents)
        for stale in ("Push to `origin main`", "fast-forward", "Mandatory Dual Local", "Mandatory Docker Web Build"):
            self.assertNotIn(stale, self.agents)
            self.assertNotIn(stale, self.workflow + self.deploy)
        self.assertIn("no sanitizer job", self.workflow)

    def test_every_tool_that_the_workflow_page_names_exists(self):
        for path in re.findall(r"`(tools/[a-z_]+\.(?:py|sh))`", self.workflow + self.deploy) + re.findall(r"`(tests/scripts/[a-z_]+\.(?:py|sh))`", self.workflow + self.deploy):
            self.assertTrue(os.path.isfile(os.path.join(REPO, path)), path)


class TheCiMachinesHavePyYAML(unittest.TestCase):
    def test_the_linux_jobs_of_the_ci_check_the_structure_of_the_workflows(self):
        """The checks above are skipped without PyYAML, which would leave the legs unchecked without a word: on the Linux machines of the CI it must be there (the jobs install python3-yaml)."""
        if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("RUNNER_OS") == "Linux":
            self.assertIsNotNone(yaml, "PyYAML is missing on a Linux machine of the CI: the structure of the workflows is not checked")


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""The work repository's own CI workflows keep their promises (run by ./run_tests.sh --fast and by the CI). The public repository's workflow (the five platforms, as export/overlay/.github/workflows/ci.yml, and
as .github/workflows/ci.yml in the exported tree) is held by tests/scripts/test_ci_workflow.py; its machinery is tests/scripts/ci_workflow.py. Two files are held here:

  - the LIVE workflow, .github/workflows/ci.yml: while this repository is public it is the five-platform workflow (main's branch protection needs its five names) with the dry run of the
    export added. Its platform jobs are held by the same checks as the public file's (the legs, the names, the small jobs, ctest, the light answers, the swallowed failures) and are held to be the public
    file's (the same legs, and the jobs that no part of this repository touches word for word); what is its own is held here: the web image legs and the image check, the documents that name the pipeline
  - the STAGED workflow, export/cutover/ci.yml, which never runs (it is not under .github/workflows) and takes the live one's place on the day this repository is made private: Linux only, with the quick tier, the dry run of the export,
    the tests that CMake labels `private`, the server's script suites, the python tests of the private files, and the images. Held as the live one is, and by what its legs run: the label that picks the
    ctest tests, the files that its python slices pick, the parts of the script suite

Nothing here is public: the exported tree has neither workflow of these.
"""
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

LIVE = Workflow(os.path.join(REPO, ".github", "workflows", "ci.yml"))
STAGED = Workflow(os.path.join(REPO, "export", "cutover", "ci.yml"))
PUBLIC = Workflow(os.path.join(REPO, "export", "overlay", ".github", "workflows", "ci.yml"))
yaml = ci.yaml

LIVE_REQUIRED = ("Linux (GCC)", "macOS (Apple clang)", "Windows (MSVC 2022)", "Windows (MSVC 2026)", "Web (Emscripten, Docker image)")
LIVE_AGGREGATES = {"linux": (["linux_tests"], False), "macos": (["macos_tests"], True), "windows_2022": (["windows_tests"], True), "windows_2026": (["windows_tests"], True),
                   "web": (["web_image", "web_stack"], False)}
STAGED_REQUIRED = ("Quick tier", "Export dry run", "Linux (private tests)", "Web (Docker images)")
STAGED_AGGREGATES = {"linux": (["linux_tests"], False), "web": (["web_image", "web_stack"], False)}
# The jobs that the two workflows have word for word (what they run, not the comments above it): the image legs and the check of the images, and the dry run of the export
SHARED_JOBS = ("web_image", "web_stack", "image_files", "export_dry_run")
WORKFLOWS = (("live", LIVE), ("staged", STAGED))


def code_lines(workflow, job):
    return [l for l in workflow.job_block(job) if not l.lstrip().startswith("#")]


def names_of(workflow):
    return {job: next(re.match(r"^    name: (.*)$", l).group(1) for l in workflow.job_block(job) if re.match(r"^    name: ", l)) for job in workflow.job_ids()}


class TheLiveWorkflow(unittest.TestCase):
    """.github/workflows/ci.yml: what main's branch protection needs of it while this repository is public."""

    def test_the_five_required_job_names_and_the_jobs(self):
        names = names_of(LIVE)
        self.assertEqual([names[j] for j in ("linux", "macos", "windows_2022", "windows_2026", "web")], list(LIVE_REQUIRED))
        self.assertEqual(names["windows_tests"], "Windows tests (${{ matrix.name }})")                  # (the legs do not carry a required name)
        self.assertEqual(LIVE.job_ids(), ["changes", "linux_tests", "linux", "macos_tests", "macos", "windows_tests", "windows_2022", "windows_2026", "web_image", "web_stack", "web", "export_dry_run", "image_files"])

    def test_the_dry_run_of_the_export_is_one_job_that_no_required_name_waits_for(self):
        for aggregate, (behind, _) in LIVE_AGGREGATES.items():
            self.assertNotIn("export_dry_run", behind, aggregate)
        block = LIVE.job_block("export_dry_run")
        self.assertEqual([l for l in block if l.startswith("    needs:") or l.startswith("    if:")], [], "it runs for every event, on its own")
        self.assertEqual([l for l in block if l.startswith("    runs-on:")], ["    runs-on: ubuntu-24.04"], "the compiler of the public repository's Linux jobs")
        for name, workflow in WORKFLOWS:                          # (the python tests of the tree that the job builds configure with the default generator: test_cmake_version reads the files that Makefiles write)
            self.assertNotIn("CMAKE_GENERATOR", "\n".join(workflow.job_block("export_dry_run")), name)
        self.assertNotIn("CMAKE_GENERATOR", "\n".join(STAGED.job_block("quick")))
        self.assertIn('        run: bash export/dry_run.sh "$GITHUB_WORKSPACE/public_tree"', block)
        self.assertEqual([l for l in block if "uses:" in l], ["      - uses: actions/checkout@v7", "        uses: actions/cache@v6"])
        self.assertNotIn("Export dry run", LIVE_REQUIRED)

    def test_the_triggers_and_the_concurrency(self):
        for name, workflow in WORKFLOWS:
            with self.subTest(name):
                self.assertRegex(workflow.head(), r"(?m)^on:\n  pull_request:\n(?:    #.*\n)*    types: \[opened, synchronize, reopened, edited\]\n  push:\n    branches: \[main\]\n  workflow_dispatch:\n")
                self.assertNotRegex(workflow.head(), r"(?m)^  push:\s*$\n  pull_request")                   # no bare `push:` (every branch)
                group = re.search(r"(?m)^concurrency:\n  group: (.+)\n  cancel-in-progress: true\n", workflow.text)
                self.assertTrue(group, "a newer run of a pull request cancels the older one")
                self.assertEqual(group.group(1), "ci-${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}")
                for job in workflow.job_ids():
                    self.assertFalse(any(l == "    concurrency:" for l in workflow.job_block(job)), job)

    def test_every_job_has_a_time_limit_and_the_matrices_do_not_stop_at_the_first_failure(self):
        for name, workflow in WORKFLOWS:
            for job in workflow.job_ids():
                self.assertTrue(any(re.match(r"^    timeout-minutes: \d+$", l) for l in workflow.job_block(job)), (name, job))
                if any("matrix:" in l for l in workflow.job_block(job)):
                    self.assertTrue(any(l.strip() == "fail-fast: false" for l in workflow.job_block(job)), (name, job))

    def test_the_legs_run_the_server_script_suites_and_the_export_lists_that_the_public_workflow_leaves_to_this_one(self):
        """The public workflow runs the game's suites only; what only this repository has (the server's end-to-end script, the lists of the export) is run by the legs of the live file, as ./run_tests.sh
        runs it (the staged workflow's legs do it once it has taken the live one's place)."""
        for job in ("linux_tests", "macos_tests"):
            block = "\n".join(LIVE.job_block(job))
            for needle in ("tests/scripts/test_ants_server.sh --list-parts", "tests/scripts/test_ants_server.sh --part"):
                self.assertIn(needle, block, "%s: no step runs `%s`" % (job, needle))
        linux = "\n".join(LIVE.job_block("linux_tests"))
        for needle in ("python3 export/classify.py || status=1", "python3 export/check_export.py || status=1"):
            self.assertIn(needle, linux)

    def test_the_platform_jobs_are_the_public_workflows_apart_from_what_only_this_repository_has(self):
        """The five-platform jobs run here as they run in the public repository: their legs are the public file's (the same ids, names, parts, systems and slices), so that a leg
        that one gets and the other does not is found. The public file's tests (and the live file's, below) hold what each leg does."""
        if not yaml:
            self.skipTest("PyYAML is needed")
        for job in ("linux_tests", "macos_tests"):                                      # (these two also run the server's script suite and the export lists here)
            self.assertEqual(legs_of(LIVE.doc["jobs"][job]), legs_of(PUBLIC.doc["jobs"][job]), job)
            for key in ("runs-on", "needs", "if", "env", "strategy"):
                self.assertEqual(LIVE.doc["jobs"][job].get(key), PUBLIC.doc["jobs"][job].get(key), job + " " + key)
        def without_names(job):                                                          # (the jobs that no part of this repository touches read the same, but for the names of their steps)
            return {k: ([{key: value for key, value in step.items() if key != "name"} for step in v] if k == "steps" else v) for k, v in job.items()}
        for job in ("changes", "linux", "macos", "windows_tests", "windows_2022", "windows_2026"):
            self.assertEqual(without_names(LIVE.doc["jobs"][job]), without_names(PUBLIC.doc["jobs"][job]), "the job %s of the live workflow is not the public workflow's" % job)
        for variable in ("CTEST_ALONE", "CTEST_LONG"):
            self.assertEqual(LIVE.doc["env"][variable], PUBLIC.doc["env"][variable], variable)
        # the Windows list of the long tests has two more, which are the game server's and the application's that run a real room manager
        live_long = set(re.fullmatch(r"\^\((.*)\)\$", LIVE.doc["env"]["CTEST_WINDOWS_LONG"]).group(1).split("|"))
        public_long = set(re.fullmatch(r"\^\((.*)\)\$", PUBLIC.doc["env"]["CTEST_WINDOWS_LONG"]).group(1).split("|"))
        self.assertEqual(live_long - public_long, {"test_network_app", "test_server"})
        self.assertEqual(public_long - live_long, set())


@unittest.skipUnless(yaml, "PyYAML is needed")
class TheLiveWorkflowRuns(unittest.TestCase):
    """The checks of the legs, the names, the small jobs, ctest, the light answers and the swallowed failures, on the live file (the public file's tests run the same ones on theirs)."""

    @classmethod
    def setUpClass(cls):
        cls.doc = LIVE.doc

    def test_the_legs_are_every_part_run_by_steps_that_exist_and_every_leg_runs_a_test(self):
        self.assertEqual(ci.problems_of_the_legs(self.doc), [])

    def test_every_check_and_every_artifact_of_the_logs_has_a_name_of_its_own_and_the_five_required_names_are_reported_once(self):
        self.assertEqual(ci.problems_of_the_names(self.doc, LIVE_REQUIRED), [])

    def test_the_small_jobs_need_every_job_of_their_system_and_run_whatever_the_legs_did(self):
        self.assertEqual(ci.problems_of_the_aggregates(self.doc, LIVE_AGGREGATES), [])

    def test_no_ctest_passes_with_no_test_run(self):
        self.assertEqual(ci.problems_of_ctest(self.doc), [])
        calls = sum(len(re.findall(r"\bctest\b", str(step.get("run", "")))) for job in self.doc["jobs"].values() for step in job.get("steps", []))
        self.assertEqual(calls, 6, "three Linux parts, macOS, two Windows halves")

    @unittest.skipUnless(shutil.which("bash"), "bash is needed")
    def test_the_small_jobs_pass_for_exactly_the_results_that_the_rule_lets_through(self):
        self.assertEqual(ci.problems_of_how_the_aggregates_decide(self.doc, LIVE_AGGREGATES), [])

    def test_the_answer_of_the_first_job_skips_macos_and_the_builds_of_windows_and_nothing_else(self):
        self.assertEqual(ci.problems_of_the_light_checks(self.doc), [])

    def test_no_failure_is_swallowed_in_a_job_a_leg_a_step_or_a_gate(self):
        self.assertEqual(ci.problems_of_swallowed_failures(self.doc, LIVE_AGGREGATES), [])
        self.assertNotIn("continue-on-error", LIVE.text)


class TheImageLegs(unittest.TestCase):
    """The web image, the server, hub and converter images and the check that a Dockerfile change leaves them as they were: the legs behind "Web (Emscripten, Docker image)" now and behind "Web (Docker
    images)" in the staged workflow (they are the same jobs, word for word: TheWorkflowsShareTheirJobs)."""

    def test_the_web_legs_build_the_three_images_and_check_the_stack_file(self):
        for name, workflow in WORKFLOWS:
            with self.subTest(name):
                image, stack = "\n".join(workflow.job_block("web_image")), "\n".join(workflow.job_block("web_stack"))
                block = image + "\n" + stack
                for needle in (" -t ants-beta ", " -f Dockerfile.server -t ants-server ", " -f Dockerfile.hub -t ants-hub .", "nginx -t", "docker compose -f docker-compose.stack.yml config --quiet", ):
                    self.assertIn(needle, block)
                self.assertNotIn("--target", block)          # (the images are built whole: the server is the last stage of Dockerfile.server, see the test below)
                # the legs split the work and neither does the other's
                for needle in ("-t ants-beta ", "nginx -t", "web_routes_check.py", "lvl_core_check.js"):
                    self.assertIn(needle, image)
                    self.assertNotIn(needle, stack)
                for needle in ("Dockerfile.server", "Dockerfile.hub", "docker compose"):
                    self.assertIn(needle, stack)
                    self.assertNotIn(needle, image)
                self.assertEqual([l for l in workflow.job_block("web_image") + workflow.job_block("web_stack") if l.startswith("    needs:")], [], "the two legs start together: neither waits for the other")

    def test_the_image_check_lists_the_map_makers_files(self):
        for name, workflow in WORKFLOWS:
            web = "\n".join(workflow.job_block("web_image"))
            for script in sorted(os.path.basename(f) for f in glob.glob(os.path.join(REPO, "web", "front", "mapmaker_*.js"))):
                self.assertTrue(("front/" + script) in web, "%s: the image check does not list the map maker's script %s" % (name, script))

    def test_the_images_are_built_by_buildx_with_a_layer_cache_in_a_folder_and_built_whole(self):
        """The cache changes the time and not the image: the same Dockerfile and context, `docker buildx build --load` into the local daemon (so that every later step runs the same image), the cache in a
        folder that the first-party actions/cache keeps (no other action), written to a new folder and swapped in (so that it does not grow), and keyed by the files that the compile layers of the
        Dockerfile read: the files copied before the compile, and nothing that is copied after it (web/, VERSION, web/shell.html, Original-Ants/ and, for the server, tools/ do not recompile the game)."""
        for name, workflow in WORKFLOWS:
            for job, folder, dockerfile, key_files, not_in_key in (
                    ("web_image", "web", "", ("'Dockerfile'", "'.dockerignore'", "'docker/emsdk_warm.cpp'", "'src/**'", "'CMakeLists.txt'", "'cmake/**'", "'include/**'"), ("web/", "VERSION", "Original-Ants", "tools/")),
                    ("web_stack", "server", "-f Dockerfile.server ", ("'Dockerfile.server'", "'.dockerignore'", "'src/**'", "'third_party/**'", "'CMakeLists.txt'", "'cmake/**'", "'include/**'"), ("web/", "VERSION", "Original-Ants", "tools/"))):
                where = "%s %s" % (name, job)
                block = "\n".join(workflow.job_block(job))
                self.assertIn("docker buildx create --name ants-builder --driver docker-container --driver-opt image=moby/buildkit:v0.19.0 --use", block, where)      # (a release of the builder, not a moving tag)
                self.assertIn("uses: actions/cache@v6", block, where)
                self.assertIn("path: /tmp/docker-cache/%s\n" % folder, block, where)
                self.assertIn("restore-keys: docker-%s-\n" % folder, block, where)
                key = next(l for l in workflow.job_block(job) if l.strip().startswith("key: docker-%s-" % folder))
                for needle in key_files:
                    self.assertIn(needle, key, where)
                for needle in not_in_key:
                    self.assertNotIn(needle, key, "%s: the key must not change with %s (the Dockerfile copies it after the compile)" % (where, needle))
                self.assertEqual(re.findall(r"'([^']*)'", key).count("Dockerfile" if job == "web_image" else "Dockerfile.server"), 1, where)
                self.assertIn("--cache-from type=local,src=/tmp/docker-cache/%s" % folder, block, where)
                self.assertIn("--cache-to type=local,dest=/tmp/docker-cache/%s-new,mode=max" % folder, block, where)
                self.assertIn("rm -rf /tmp/docker-cache/%s && mv /tmp/docker-cache/%s-new /tmp/docker-cache/%s" % (folder, folder, folder), block, where)
                for line in workflow.job_block(job):
                    if "docker buildx build" in line:
                        self.assertIn("--load", line, "an image that is not loaded cannot be run by the next step: " + line)
                        self.assertNotIn("--push", line)
                        self.assertNotIn("--platform", line, "the image is the runner's own")
                self.assertNotIn("docker build ", block, "every build of the leg goes through the builder with --load")
                self.assertNotIn("docker/build-push-action", block)
                self.assertNotIn("docker/setup-buildx-action", block)

    def test_the_server_is_the_last_stage_of_its_dockerfile_because_the_ci_and_the_stacks_build_it_without_a_target(self):
        stages = re.findall(r"(?m)^FROM\s+\S+\s+AS\s+(\S+)\s*$", read(os.path.join(REPO, "Dockerfile.server")))
        self.assertEqual(stages[-1], "runner")
        for name in ("docker-compose.stack.yml",):
            code = "\n".join(l for l in read(os.path.join(REPO, name)).splitlines() if not l.lstrip().startswith("#"))
            self.assertNotIn("target:", code, name)

    def test_the_image_check_runs_for_a_pull_request_that_changes_a_dockerfile_and_is_behind_no_required_name(self):
        for name, workflow in WORKFLOWS:
            behind = [job for _, (jobs, _) in (LIVE_AGGREGATES if workflow is LIVE else STAGED_AGGREGATES).items() for job in jobs]
            self.assertNotIn("image_files", behind, name)
            block = "\n".join(workflow.job_block("image_files"))
            self.assertIn("fetch-depth: 0", block)
            self.assertIn('bash tools/image_files_diff.sh --base "$PR_BASE_SHA" --diagnose', block)


class TheWorkflowsShareTheirJobs(unittest.TestCase):
    """The staged workflow's image jobs and its dry run are the live ones, word for word (the comments apart): the live file is the one that runs and that people edit until the staged one takes its place, so a change to
    one of these jobs that the staged file did not get would be lost then."""

    def test_the_image_jobs_and_the_dry_run_are_the_same_in_both(self):
        for job in SHARED_JOBS:
            self.assertEqual(code_lines(LIVE, job), code_lines(STAGED, job), "export/cutover/ci.yml: the job %s must read as the live workflow's does (edit both)" % job)

    def test_the_emscripten_image_of_the_public_workflow_is_the_one_that_the_dockerfile_builds_with(self):
        pinned = re.search(r"(?m)^FROM (emscripten/emsdk:\S+) AS ", read(os.path.join(REPO, "Dockerfile")))
        used = re.search(r"(?m)^      EMSDK_IMAGE: (\S+)$", PUBLIC.text)
        self.assertTrue(pinned and used)
        self.assertEqual(used.group(1), pinned.group(1), "the public repository's web check builds with the compiler that the site's image is built with")


class TheStagedWorkflow(unittest.TestCase):
    """export/cutover/ci.yml: the jobs, the required names, and what the legs run."""

    def test_it_is_not_where_github_runs_workflows_and_it_has_the_names_of_the_private_checks(self):
        self.assertTrue(STAGED.exists)
        self.assertFalse(STAGED.path.replace(os.sep, "/").endswith(".github/workflows/ci.yml"))
        names = names_of(STAGED)
        self.assertEqual([names[j] for j in ("quick", "export_dry_run", "linux", "web")], list(STAGED_REQUIRED))
        self.assertEqual(STAGED.job_ids(), ["quick", "export_dry_run", "linux_tests", "linux", "web_image", "web_stack", "web", "image_files"])
        self.assertNotIn("changes", STAGED.job_ids(), "every job runs for every pull request: a path filter would leave a required name waiting for ever")
        self.assertNotIn("light", STAGED.code().lower())

    def test_no_deploy_no_secret_no_repository_variable_and_no_more_permissions_than_it_needs(self):
        for name, workflow in WORKFLOWS:
            with self.subTest(name):
                self.assertNotIn("deploy", [j for j in workflow.job_ids()])
                code = workflow.code()
                for word in ("secrets.", "vars.", "webhook", "deploy"):
                    self.assertNotIn(word, code.lower())
                self.assertRegex(workflow.text, r"(?m)^permissions:\n  contents: read\n")
                self.assertNotIn("write", re.findall(r"(?m)^\s+(?:actions|contents|pull-requests|issues|packages|id-token|checks|statuses|deployments): (read|write)$", workflow.text))
                self.assertEqual(checkouts_that_keep_credentials(workflow.text), [])
                self.assertGreater(len(re.findall(r"uses: actions/checkout@", workflow.text)), 5)

    def test_every_action_is_first_party_at_a_major_version_or_pinned_to_a_commit(self):
        for name, workflow in WORKFLOWS:
            names = [a or b for a, b in re.findall(r"^\s+- uses: (\S+)|^\s+uses: (\S+)", workflow.text, re.M)]
            self.assertGreater(len(names), 5)
            for action in names:
                if action.startswith("actions/"):
                    self.assertRegex(action, r"^actions/[a-z-]+@v\d+$", name)
                else:
                    self.assertRegex(action, r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}$", "an action that is not first-party must be pinned to a commit: " + action)

    def test_the_jobs_that_compile_run_on_ubuntu_24_04_the_others_on_the_default_image_and_a_self_hosted_runner_is_said_to_be_planned(self):
        """The default image is Ubuntu 26.04 with GCC 15 now, whose build stops under -Werror at src/ants_net/turn.cpp (the dry run found it): the jobs that build the game stay on the image of the public
        repository's Linux jobs and of the live workflow's, and moving to another is a change of the workflow and of this test."""
        for job in STAGED.job_ids():
            self.assertEqual([l for l in STAGED.job_block(job) if l.startswith("    runs-on:")], ["    runs-on: ubuntu-24.04" if job in ("quick", "export_dry_run", "linux_tests") else "    runs-on: ubuntu-latest"], job)
        self.assertEqual(len([l for l in STAGED.lines if l.startswith("#") and "self-hosted" in l]), 1, "one line of the header says that a self-hosted runner is planned")

    def test_the_quick_tier_and_the_dry_run(self):
        self.assertEqual([l.strip() for l in STAGED.job_block("quick") if l.strip().startswith("run: ./run_tests.sh")], ["run: ./run_tests.sh --fast"])
        self.assertIn('        run: bash export/dry_run.sh "$GITHUB_WORKSPACE/public_tree"', STAGED.job_block("export_dry_run"))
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
        for name, workflow in WORKFLOWS:
            with self.subTest(name):
                block = "\n".join(code_lines(workflow, "export_dry_run"))
                self.assertRegex(block, r"apt-get install .* git-filter-repo\b")
                self.assertIn('ANTS_REQUIRE_FILTER_REPO: "1"', block)

    def test_the_legs_run_only_the_parts_of_this_repository_and_the_scripts_leg_runs_every_part_of_the_server_script(self):
        block = "\n".join(STAGED.job_block("linux_tests"))
        self.assertEqual(sorted(re.findall(r"(?m)^            part: (\S+)$", block)), ["ctest", "python", "python", "python", "scripts"])
        self.assertEqual(re.findall(r"(?m)^            slice: (\S+)$", block), ["1/3", "2/3", "3/3"])
        self.assertIn('ctest --test-dir build --output-on-failure --timeout 900 --parallel 4 --no-tests=error -L private\n', block + "\n")
        self.assertEqual(block.count("--no-tests=error"), 1)
        self.assertNotIn("test_start_game.sh", block, "the public repository runs the start script's suite")
        self.assertNotIn("e2e_runner", block, "... and the E2E runner, the tool self-tests and the players' maps")
        self.assertIn("bash tests/scripts/test_ants_server.sh --list-parts | xargs -P 5 -I{} bash tests/scripts/test_ants_server.sh --part {} || status=1", block)
        parts = subprocess.run(["bash", os.path.join(REPO, "tests", "scripts", "test_ants_server.sh"), "--list-parts"], capture_output=True, text=True).stdout.split()
        self.assertGreaterEqual(len(parts), 6)

    @unittest.skipUnless(yaml, "PyYAML is needed")
    def test_the_checks_of_the_legs_the_names_and_the_small_jobs(self):
        doc = STAGED.doc
        self.assertEqual(ci.problems_of_the_legs(doc, ("linux_tests",)), [])
        self.assertEqual(ci.problems_of_the_names(doc, STAGED_REQUIRED), [])
        self.assertEqual(ci.problems_of_the_aggregates(doc, STAGED_AGGREGATES, systems=("linux",)), [])
        self.assertEqual(ci.problems_of_ctest(doc), [])
        ran = {leg["id"]: [title(s) for s in steps_that_run(doc["jobs"]["linux_tests"], leg) if ci.is_test_step(s)] for leg in legs_of(doc["jobs"]["linux_tests"])}
        self.assertEqual(sorted(ran), ["ctest", "python-1", "python-2", "python-3", "scripts"])
        self.assertEqual([len(v) for _, v in sorted(ran.items())], [1, 1, 1, 1, 1])

    @unittest.skipUnless(yaml and shutil.which("bash"), "PyYAML and bash are needed")
    def test_the_small_jobs_pass_for_exactly_the_results_that_the_rule_lets_through(self):
        self.assertEqual(ci.problems_of_how_the_aggregates_decide(STAGED.doc, STAGED_AGGREGATES), [])

    @unittest.skipUnless(yaml, "PyYAML is needed")
    def test_no_failure_is_swallowed_in_a_job_a_leg_a_step_or_a_gate(self):
        self.assertEqual(ci.problems_of_swallowed_failures(STAGED.doc, STAGED_AGGREGATES), [])
        self.assertNotIn("continue-on-error", STAGED.text)

    @unittest.skipUnless(yaml and shutil.which("bash") and shutil.which("python3"), "PyYAML, bash and python3 are needed")
    def test_the_python_slices_are_the_test_files_that_stay_private_each_group_once(self):
        """The step's own script is run, with the runner asked for its list instead of the tests: the slices together are every group of every test file that export/private.txt lists, and no group of a
        file that the public repository has."""
        name, script = STAGED.step_of("linux_tests", "run_python_tests.py")
        self.assertIn("private python tests", name.lower())
        script = script.replace("tests/scripts/run_python_tests.py", "tests/scripts/run_python_tests.py --list")
        picked, per_slice = [], []
        for k in (1, 2, 3):
            done = subprocess.run(["bash", "-eo", "pipefail", "-c", script], cwd=REPO, env=dict(os.environ, SLICE="%d/3" % k), capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            labels = [line.split("\t")[0] for line in done.stdout.splitlines() if "\t" in line]
            per_slice.append(len(labels))
            picked += labels
        self.assertEqual(len(picked), len(set(picked)), "a group in two slices")
        private = subprocess.run([sys.executable, os.path.join(REPO, "export", "classify.py"), "--list", "private"], capture_output=True, text=True).stdout.split()
        private_modules = {re.sub(r"\.py$", "", os.path.basename(p)) for p in private if re.fullmatch(r"tests/scripts/test_[A-Za-z0-9_]+\.py", p)}
        all_groups = subprocess.run([sys.executable, os.path.join(REPO, "tests", "scripts", "run_python_tests.py"), "--list"], capture_output=True, text=True).stdout.splitlines()
        expected = sorted(l.split("\t")[0] for l in all_groups if l.split("\t")[0].split(".")[0].split("[")[0] in private_modules)
        self.assertEqual(sorted(picked), expected)
        self.assertGreater(len(picked), 100)
        self.assertGreater(min(per_slice), 10, "three slices that each have work")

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
        self.assertEqual(labelled, registered, "ctest -L private runs exactly the tests of cmake/private.cmake")
        self.assertGreater(len(everything - labelled), 80, "the game's own tests are not behind the label")


@unittest.skipUnless(yaml, "PyYAML is needed")
class TheStagedChecksCanFail(unittest.TestCase):
    """The checks above are not vacuous: a copy of the staged workflow with one breakage in it is judged."""

    def judged(self, old, new, check):
        self.assertEqual(STAGED.text.count(old), 1, "the text to break is not there exactly once: " + old)
        return check(yaml.safe_load(STAGED.text.replace(old, new)))

    def test_a_typo_in_the_part_of_a_step_leaves_a_leg_with_nothing_to_run(self):
        for old, new, word in (("matrix.part == 'ctest' }}", "matrix.part == 'ctests' }}", "ctests"), ("steps.build.conclusion == 'success' && matrix.part == 'scripts' }}", "steps.build.conclusion == 'success' && matrix.part == 'script' }}", "script"),
                               ("matrix.part == 'python' }}\n        env:", "matrix.part == 'pyhton' }}\n        env:", "pyhton")):
            with self.subTest(word):
                problems = self.judged(old, new, lambda doc: ci.problems_of_the_legs(doc, ("linux_tests",)))
                self.assertTrue(any("which no leg has" in p and word in p for p in problems), problems)

    def test_a_ctest_that_may_find_nothing_and_a_name_used_twice_are_found(self):
        old = "--parallel 4 --no-tests=error -L private"
        self.assertTrue(any("a ctest without --no-tests=error" in p for p in self.judged(old, old.replace(" --no-tests=error", ""), ci.problems_of_ctest)))
        problems = self.judged("    name: Export dry run\n", "    name: Quick tier\n", lambda doc: ci.problems_of_the_names(doc, STAGED_REQUIRED))
        self.assertTrue(any("two checks are named 'Quick tier'" in p or "'Export dry run' is reported 0 times" in p for p in problems), problems)
        problems = self.judged("name: linux-test-logs-${{ matrix.id }}", "name: linux-test-logs", lambda doc: ci.problems_of_the_names(doc, STAGED_REQUIRED))
        self.assertTrue(any("two legs upload the artifact 'linux-test-logs'" in p for p in problems), problems)

    def test_a_small_job_that_misses_a_leg_or_does_not_always_run_is_found(self):
        problems = self.judged("    needs: [web_image, web_stack]\n", "    needs: [web_image]\n", lambda doc: ci.problems_of_the_aggregates(doc, STAGED_AGGREGATES, systems=("linux",)))
        self.assertTrue(any(p.startswith("web: needs") for p in problems), problems)
        problems = self.judged("    needs: [linux_tests]\n    if: ${{ always() }}", "    needs: [linux_tests]\n    if: ${{ success() }}", lambda doc: ci.problems_of_the_aggregates(doc, STAGED_AGGREGATES, systems=("linux",)))
        self.assertTrue(any("runs only when its needs passed" in p for p in problems), problems)

    @unittest.skipUnless(shutil.which("bash"), "bash is needed")
    def test_a_small_job_that_passes_what_it_should_not_is_found(self):
        for old, new, word in (('[ "$RESULT" = success ] ||', '[ "$RESULT" != cancelled ] ||', "linux passes when"),
                               ('[ "$IMAGE" = success ] && [ "$STACK" = success ] ||', '[ "$IMAGE" = success ] ||', "web passes when")):
            with self.subTest(word):
                problems = self.judged(old, new, lambda doc: ci.problems_of_how_the_aggregates_decide(doc, STAGED_AGGREGATES, thorough=False))
                self.assertTrue(any(p.startswith(word) for p in problems), (word, problems[:3]))

    def test_a_swallowed_failure_is_found(self):
        for old, new, word in (("python3 tests/scripts/run_python_tests.py --only \"$only\" --shard \"$SLICE\" || status=1", "python3 tests/scripts/run_python_tests.py --only \"$only\" --shard \"$SLICE\" || true", "linux_tests: 'Private python tests"),
                               ("bash tests/scripts/test_ants_server.sh --part {} || status=1", "bash tests/scripts/test_ants_server.sh --part {} || echo failed", "linux_tests: 'Script suites"),
                               ("        run: ./run_tests.sh --fast", "        run: ./run_tests.sh --fast || true", "quick: 'The quick tier"),
                               ("        run: bash export/dry_run.sh \"$GITHUB_WORKSPACE/public_tree\"", "        run: bash export/dry_run.sh \"$GITHUB_WORKSPACE/public_tree\" || exit 0", "export_dry_run: 'Dry run of the export"),
                               ("      - name: Did every Linux job pass?\n", "      - name: Did every Linux job pass?\n        if: ${{ failure() }}\n", "linux: the step 'Did every Linux job pass?' has `if`")):
            with self.subTest(word):
                problems = self.judged(old, new, lambda doc: ci.problems_of_swallowed_failures(doc, STAGED_AGGREGATES))
                self.assertTrue(any(p.startswith(word) for p in problems), (word, problems))


class Documents(unittest.TestCase):
    """What the documents say about the pipeline is what the files do (the documents name them instead of restating them where they can; these are the facts that they must state)."""

    @classmethod
    def setUpClass(cls):
        cls.workflow = read(os.path.join(REPO, "docs", "WORKFLOW.md")) + read(os.path.join(REPO, "docs", "private", "WORKFLOW_DEPLOY.md"))
        cls.agents = read(os.path.join(REPO, "AGENTS.md"))
        cls.testing = read(os.path.join(REPO, "docs", "TESTING.md"))

    def test_the_required_checks_are_named_where_a_person_decides_about_merging(self):
        for name in LIVE_REQUIRED:
            self.assertIn(name, self.workflow)
        self.assertIn("(Linux GCC, macOS Apple clang, Windows MSVC 2022, Windows MSVC 2026, Web)", self.agents)   # (AGENTS.md names the same five in short form, in this order)
        for name in LIVE_REQUIRED:                                                          # (the table of docs/TESTING.md has a row for each)
            self.assertIn("| " + name + " |", self.testing)

    def test_the_documents_say_that_ci_does_not_deploy(self):
        self.assertIn("CI does not deploy", self.workflow)
        self.assertIn("automatic update", self.workflow)
        self.assertNotIn("deploy hook", self.testing)

    def test_the_agents_rules_say_what_the_workflow_says(self):
        for needle in ("pull request", "CI is the full gate", "merge commit", "tools/mutate.py", "`./run_tests.sh --asan`, CI has none", "Documents and comments say what and why, briefly"):
            self.assertIn(needle, self.agents)
        for stale in ("Push to `origin main`", "fast-forward", "Mandatory Dual Local", "Mandatory Docker Web Build"):
            self.assertNotIn(stale, self.agents)
            self.assertNotIn(stale, self.workflow)
        self.assertIn("no sanitizer job", self.workflow)

    def test_every_tool_that_the_workflow_page_names_exists(self):
        for path in re.findall(r"`(tools/[a-z_]+\.(?:py|sh))`", self.workflow) + re.findall(r"`(tests/scripts/[a-z_]+\.(?:py|sh))`", self.workflow):
            self.assertTrue(os.path.isfile(os.path.join(REPO, path)), path)


class TheCiMachinesHavePyYAML(unittest.TestCase):
    def test_the_linux_jobs_of_the_ci_check_the_structure_of_the_workflows(self):
        """The checks above are skipped without PyYAML, which would leave the legs unchecked without a word: on the Linux machines of the CI it must be there (the jobs install python3-yaml)."""
        if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("RUNNER_OS") == "Linux":
            self.assertIsNotNone(yaml, "PyYAML is missing on a Linux machine of the CI: the structure of the workflows is not checked")


if __name__ == "__main__":
    unittest.main()

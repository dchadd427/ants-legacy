#!/usr/bin/env python3
"""The work repository's own CI workflows keep their promises (run by ./run_tests.sh --fast and by the CI). The public repository's workflow (the five platforms, as export/overlay/.github/workflows/ci.yml,
and as .github/workflows/ci.yml in the exported tree) is held by tests/scripts/test_ci_workflow.py; its machinery is tests/scripts/ci_workflow.py. The files held here are .github/workflows/ci.yml (the full
checks, "Tests" and "Web images", and the image check beside them) and .github/workflows/quick.yml ("Quick tier") of this (private) repository: Linux only, every job on a runner that tools/private/ci_runner.sh starts on the maintainer's own
machine (tests/scripts/test_ci_runner.py holds the script). Held: what runs when (the full checks once for each release, never skipped for one; no name of theirs for another pull request), the machine of every
job, the actions pinned by commit, the swallowed failures, that the full checks run every test of the tree once (./run_tests.sh, and its table holds every test that CMake registers), the privacy check of
the export in both places, what the jobs that use Docker do so that runs that share one Docker do not meet (one tag for each run and job, and cleanup filters that cannot match another's names), the caches
that live on the runner's machine, that each job of the two required full checks records what it tests for tools/private/merge_check.py (held by tests/scripts/test_merge_check.py), and that a suite that
hangs is stopped (the time limits of ./run_tests.sh, held by tests/scripts/test_run_tests.py). The classes that break
the code on purpose and run only when what they check changed are held by tests/scripts/test_break_checks.py.

Nothing here is public: the exported tree has neither these workflows nor this test.
"""
import fnmatch
import glob
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ci_workflow as ci  # noqa: E402
from ci_workflow import Workflow, checkouts_that_keep_credentials, read  # noqa: E402
sys.path.insert(0, os.path.join(REPO, "tools", "private"))
import merge_check  # noqa: E402

FULL = Workflow(os.path.join(REPO, ".github", "workflows", "ci.yml"))
QUICK = Workflow(os.path.join(REPO, ".github", "workflows", "quick.yml"))
PUBLIC = Workflow(os.path.join(REPO, "export", "overlay", ".github", "workflows", "ci.yml"))
WORKFLOWS = (FULL, QUICK)
yaml = ci.yaml

REQUIRED = ("Quick tier", "Tests", "Web images")
IMAGE_CHECK = "Image files unchanged by a Dockerfile change"          # (a job of the full checks that is not one of the required names: a person reads it)
DOCKER_JOBS = ("web", "image_files")                                  # (the jobs that make images, containers and volumes in the host's Docker)
RUNS_ON = "ubuntu-24.04"                        # (GitHub-hosted Linux runner)
TEST_STEP = "./run_tests.sh --jobs 8 --alone 5.2 --suite-limit 900"
TEST_RUN = TEST_STEP + " 2>&1 | tee build/run_tests.log"              # (as the step has it: what the run prints is kept for a run that fails)
QUICK_STEP = "./run_tests.sh --fast --suite-limit 900"
COMPARE_STEP = "Build the images from the pull request's base Dockerfiles and from this tree's, and compare their files"
GATE_STEP = "bash export/dry_run.sh --gate"
PLATFORM_CHECKS = ("Linux (GCC)", "macOS (Apple clang)", "Windows (MSVC 2022)", "Windows (MSVC 2026)")      # (the public repository's, named in the documents that both repositories have)

QUICK_ONLY = {"Quick tier": "runs"}
FULL_ONLY = {"Tests": "runs", "Web images": "runs", IMAGE_CHECK: "runs"}
RELEASE = dict(FULL_ONLY, **{"Quick tier": "skipped"})
DRAFT_OF_A_RELEASE = {"Quick tier": "runs", "Tests": "skipped", "Web images": "skipped", IMAGE_CHECK: "skipped"}
# What GitHub sends, and what each check must do then: (what, event, action, base, draft, who) -> {the check: "runs" or "skipped"}; a check that is not named is not reported at all
EVENTS = [("%s a draft into home-next" % action, "pull_request", action, "home-next", True, "alice", QUICK_ONLY) for action in ("opened", "synchronize", "reopened")]
EVENTS += [("%s a ready pull request into home-next" % action, "pull_request", action, "home-next", False, "alice", QUICK_ONLY) for action in ("opened", "synchronize", "reopened", "ready_for_review")]
EVENTS += [("a pull request into another branch", "pull_request", "synchronize", "some-branch", False, "alice", QUICK_ONLY),
           ("Dependabot's weekly pull request into home-next", "pull_request", "opened", "home-next", False, "dependabot[bot]", QUICK_ONLY)]
EVENTS += [("%s a draft into main" % action, "pull_request", action, "main", True, "alice", DRAFT_OF_A_RELEASE) for action in ("opened", "synchronize", "reopened")]
EVENTS += [("%s a pull request into main that is ready (a release)" % action, "pull_request", action, "main", False, "alice", RELEASE) for action in ("opened", "synchronize", "reopened", "ready_for_review")]
EVENTS += [("Dependabot's security update into main", "pull_request", "synchronize", "main", False, "dependabot[bot]", RELEASE),
           ("a run by hand", "workflow_dispatch", None, None, None, "alice", FULL_ONLY),
           ("a push to main", "push", None, "main", None, "alice", {}), ("a push to home-next", "push", None, "home-next", None, "alice", {}),
           ("a new title or text of a pull request", "pull_request", "edited", "main", False, "alice", {})]


def triggers_of(doc):
    return doc.get("on", doc.get(True))                                              # (PyYAML reads the key `on` as the boolean)


def reported(docs, event, action, base, draft, actor):
    """What GitHub reports for an event: {the name of each job of each workflow that the event starts: "runs" or "skipped"}, by the triggers (the types and the branch filter of a pull request) and by the
    job's `if` as GitHub reads it."""
    found = {}
    for doc in docs:
        on = triggers_of(doc)
        if event not in on:
            continue
        filters = on[event] or {}
        if event == "pull_request":
            if action not in filters.get("types", ["opened", "synchronize", "reopened"]):
                continue
            if "branches" in filters and base not in filters["branches"]:
                continue
        elif event == "push" and "branches" in filters and base not in filters["branches"]:
            continue

        def lookup(path):
            values = {"github.event_name": event, "github.base_ref": base if event == "pull_request" else "", "github.event.pull_request.draft": draft, "github.actor": actor}
            if path not in values:
                raise KeyError(path)
            return values[path]
        for job in doc["jobs"].values():
            found[job["name"]] = "runs" if ci.truthy(ci.evaluate(str(job.get("if", "success()")), lookup)) else "skipped"
    return found


def problems_of_what_runs(docs):
    """What differs from EVENTS, as sentences."""
    problems = []
    for what, event, action, base, draft, actor, expected in EVENTS:
        got = reported(docs, event, action, base, draft, actor)
        if got != expected:
            problems.append("%s: %s, and it must be %s" % (what, got, expected))
    for doc in docs:
        for job_id, job in doc["jobs"].items():
            if "needs" in job:
                problems.append("%s: a job that needs another one is skipped when it fails, and a skipped check reads as passed" % job_id)
    return problems


def code_lines(workflow, job):
    return [l for l in workflow.job_block(job) if not l.lstrip().startswith("#")]


def step_named(workflow, job, name):
    return next(s for s in workflow.steps_of(job) if s[0] == "      - name: " + name)


def suite_table():
    """[(ID, QUICK, command, resources)] of the table of ./run_tests.sh (tests/suites_server.sh with it); a command that is a function of the script is the function's text"""
    script = read(os.path.join(REPO, "run_tests.sh"))
    rows = []
    for line in (script + "\n" + read(os.path.join(REPO, "tests", "suites_server.sh"))).splitlines():
        if re.match(r'^\s*suite\s+"', line):
            words = shlex.split(line.strip())
            command = words[7]
            if re.fullmatch(r"run_[a-z_]+_suite", command):
                command = ci.function_of(script, command)
            rows.append((words[1], words[3] == "1", command, words[8] if len(words) > 8 else ""))
    return rows


def registered_tests():
    """{name: (program, [arguments])} of every add_test of the CMake files of the tree (not the E2E runner's own project, which ./run_tests.sh runs as a program)"""
    found = {}
    for path in [os.path.join(REPO, "CMakeLists.txt")] + sorted(glob.glob(os.path.join(REPO, "tests", "test_*", "CMakeLists.txt"))) + sorted(glob.glob(os.path.join(REPO, "cmake", "*.cmake"))):
        for name, command in re.findall(r"(?m)^\s*add_test\(NAME (\S+) COMMAND ([^)]+)\)", read(path)):
            words = command.split()
            found[name] = (words[0], words[1:])
    return found


def problems_of_the_table(rows, tests, server_parts):
    """What a full run of ./run_tests.sh does not run, or runs twice, as sentences."""
    problems = []
    commands = [command for _, _, command, _ in rows]

    def running(program):
        return [c for c in commands if re.search(r"/%s\b(?![./-])" % re.escape(program), c)]

    for name, (program, args) in sorted(tests.items()):
        suites = running(program)
        if not suites:
            problems.append("%s: no suite of the table runs %s" % (name, program))
        elif args == ["--all"]:                                                      # (both halves: the quick one with no option and the long one)
            if not (any(re.search(r'/%s"?\s*$' % program, c) for c in suites) and any(re.search(r"--(big|whole-matches)\b", c) for c in suites) and len(suites) == 2):
                problems.append("%s: --all is the program's quick part and its long part, each once: %s" % (name, suites))
        elif args and not any(" ".join(args) in c for c in suites):
            problems.append("%s: no suite runs %s %s" % (name, program, " ".join(args)))
    for part in server_parts:
        if sum(bool(re.search(r'test_ants_server\.sh"? --part %s\b' % part, c)) for c in commands) != 1:
            problems.append("the part %s of the server's script is not in the table once" % part)
    once = {"the start script's suite": r"test_start_game\.sh", "the E2E runner": r"e2e_runner \$E2E_ARGS", "the sweep's self-test": r'map_sweep"? --selftest', "the sweep of the players' maps": r'map_sweep"? Community-Maps',
            "the players' maps' rule": r"community_maps\.py verify", "bot_arena's self-test": r'bot_arena"? --selftest', "replay_tool's self-test": r'replay_tool"? --selftest', "lvl_tool's self-test": r'lvl_tool"? --selftest',
            "the python tests": r"run_python_tests\.py", "the version check": r"check_version_consistency\.py", "the lists of the export": r"export/classify\.py"}
    once.update({"the server's check " + os.path.basename(p): re.escape(os.path.basename(p)) for p in glob.glob(os.path.join(REPO, "tests", "scripts", "*_server_check.py"))})
    for what, pattern in sorted(once.items()):
        count = sum(bool(re.search(pattern, c)) for c in commands)
        if count != 1:
            problems.append("%s: in %d suites of the table" % (what, count))
    python = [c for c in commands if "run_python_tests.py" in c]
    if python and re.search(r"--(only|shard|skip-linux-only)\b", python[0]):
        problems.append("the python tests of the table are not all of them: " + python[0])
    for command in sorted(set(c for c in commands if commands.count(c) > 1)):
        problems.append("a suite is in the table twice: " + command)
    return problems


class TheWorkflows(unittest.TestCase):
    """The jobs, the required names, the machine, what runs when."""

    def test_there_are_the_three_checks_the_image_check_and_no_job_that_decides_what_runs(self):
        self.assertTrue(FULL.exists and QUICK.exists)
        self.assertEqual(FULL.job_ids(), ["tests", "web", "image_files"])
        self.assertEqual(QUICK.job_ids(), ["quick"])
        names = [next(re.match(r"^    name: (.*)$", l).group(1) for l in w.job_block(j) if re.match(r"^    name: ", l)) for w in (QUICK, FULL) for j in w.job_ids()]
        self.assertEqual(names, list(REQUIRED) + [IMAGE_CHECK])
        for workflow in WORKFLOWS:
            self.assertNotIn("matrix:", workflow.code())
            self.assertNotRegex(workflow.code(), r"(?m)^    needs:")
        self.assertEqual(sorted(os.listdir(os.path.join(REPO, ".github", "workflows"))), ["ci.yml", "quick.yml", "release-packages.yml"])

    def test_every_job_runs_on_the_maintainers_runner_and_on_nothing_else(self):
        for workflow in WORKFLOWS:
            for job in workflow.job_ids():
                self.assertEqual([l for l in workflow.job_block(job) if l.startswith("    runs-on:")], ["    runs-on: ubuntu-24.04"], job)
            if yaml:
                for job_id, job in workflow.doc["jobs"].items():
                    self.assertEqual(job["runs-on"], RUNS_ON, job_id)

    @unittest.skipUnless(yaml, "PyYAML is needed")
    def test_the_full_checks_run_once_for_each_release_and_for_a_run_by_hand_and_every_other_pull_request_gets_the_quick_tier(self):
        """Every event that GitHub sends, as GitHub reads the two files. A release (a pull request into main that is ready, marked ready too, Dependabot's too) runs "Tests" and "Web images" and skips
        "Quick tier" (the tests hold it): they are never skipped for one. Another pull request gets the quick tier and no check named "Tests" or "Web images" at all (a draft into main, which cannot be
        merged, shows them skipped until it is ready). A push runs nothing, and neither does a new title or text."""
        self.assertEqual(problems_of_what_runs([w.doc for w in WORKFLOWS]), [])
        for what, event, action, base, draft, actor, expected in EVENTS:
            if base == "main" and draft is False and expected:
                self.assertEqual((expected["Tests"], expected["Web images"]), ("runs", "runs"), what)

    def test_the_triggers_and_the_concurrency(self):
        self.assertRegex(FULL.head(), r"(?m)^on:\n  pull_request:\n    branches: \[main\]\n(?:    #.*\n)*    types: \[opened, synchronize, reopened, ready_for_review\]\n  workflow_dispatch:\n")
        self.assertRegex(QUICK.head(), r"(?m)^on:\n  pull_request:\n(?:    #.*\n)*    types: \[opened, synchronize, reopened, ready_for_review\]\n\n")
        for workflow, group in ((FULL, "ci-${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}"), (QUICK, "quick-${{ github.workflow }}-${{ github.event.pull_request.number }}")):
            self.assertNotIn("edited", re.search(r"(?m)^    types: .*$", workflow.head()).group(0), "a new title or text of a pull request would cancel a run that takes an hour")
            found = re.search(r"(?m)^concurrency:\n  group: (.+)\n  cancel-in-progress: true\n", workflow.text)
            self.assertTrue(found, "a newer run of a pull request cancels the older one: the Mac has one run of each")
            self.assertEqual(found.group(1), group)
            for job in workflow.job_ids():
                self.assertFalse(any(l == "    concurrency:" for l in workflow.job_block(job)), job)

    def test_every_job_has_a_time_limit(self):
        for workflow in WORKFLOWS:
            for job in workflow.job_ids():
                self.assertTrue(any(re.match(r"^    timeout-minutes: \d+$", l) for l in workflow.job_block(job)), job)

    def test_no_deploy_no_secret_no_repository_variable_and_no_more_permissions_than_it_needs(self):
        for workflow in WORKFLOWS:
            self.assertNotIn("deploy", workflow.job_ids())
            code = workflow.code()
            for word in ("secrets.", "vars.", "webhook", "deploy"):
                self.assertNotIn(word, code.lower())
            self.assertRegex(workflow.text, r"(?m)^permissions:\n  contents: read\n")
            self.assertNotIn("write", re.findall(r"(?m)^\s+(?:actions|contents|pull-requests|issues|packages|id-token|checks|statuses|deployments): (read|write)$", workflow.text))
            self.assertEqual(checkouts_that_keep_credentials(workflow.text), [])
            checkouts = len(re.findall(r"uses: actions/checkout@", workflow.text))
            self.assertEqual(checkouts, len(workflow.job_ids()))
            self.assertEqual(len(re.findall(r"(?m)^          fetch-depth: 0$", workflow.text)), checkouts, "the history: the base that the break checks and the image check compare with")

    def test_every_action_is_pinned_to_the_commit_of_a_release_that_the_comment_after_it_names(self):
        """A tag can be moved to another commit, and the jobs run with the runner's rights and the host's Docker: every action, first-party or not, names the commit, and the release stands in a comment (the form that
        Dependabot raises: the commit and the comment together; .github/dependabot.yml)."""
        text = "\n".join(w.text for w in WORKFLOWS)
        lines = [l for l in text.splitlines() if re.match(r"^\s+(- )?uses: ", l)]
        self.assertEqual(sorted(re.search(r"uses: ([^@\s]+)@", l).group(1) for l in lines), ["actions/cache"] * 3 + ["actions/checkout"] * 4 + ["actions/upload-artifact"],
                         "pinned actions/cache for ccache (tests, quick) and BuildKit (web)")
        for line in lines:
            self.assertRegex(line.strip(), r"^(- )?uses: [A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40} # v\d+(\.\d+){0,2}$", "an action that is not pinned to a commit with its release in a comment: " + line.strip())
        self.assertEqual(len(re.findall(r"uses: ", text)), len(lines), "a `uses:` that is not at the start of a line is one that this check did not read")
        by_release = {}
        for line in lines:
            action, commit, release = re.search(r"uses: ([^@\s]+)@([0-9a-f]{40}) # (\S+)", line).groups()
            by_release.setdefault((action, release), set()).add(commit)
        for key, commits in by_release.items():
            self.assertEqual(len(commits), 1, "one release of %s, two commits: %s" % (key, sorted(commits)))

    def test_the_jobs_that_build_install_what_the_runners_image_lacks(self):
        """The runner's image is Ubuntu with the Docker CLI, git, a compiler, python3 and node: CMake is not in it (GitHub's machines had it), and every job that configures a build installs it, with the
        libraries of the tests (python3-yaml reads the workflows, Pillow and NumPy run the tests of the pictures)."""
        for workflow, job in ((QUICK, "quick"), (FULL, "tests")):
            block = "\n".join(code_lines(workflow, job))
            for package in ("cmake", "libsdl2-dev", "libsdl2-ttf-dev", "ccache", "python3-yaml", "python3-pil", "python3-numpy"):
                self.assertRegex(block, r"apt-get install [^\n]* %s\b" % package, job)
            self.assertNotIn("CMAKE_GENERATOR", block, "the python tests configure with the default generator: test_cmake_version reads the files that Makefiles write")

    @unittest.skipUnless(yaml, "PyYAML is needed")
    def test_no_failure_is_swallowed_in_a_job_or_a_step(self):
        for workflow in WORKFLOWS:
            self.assertEqual(ci.problems_of_swallowed_failures(workflow.doc, {}), [])
            self.assertNotIn("continue-on-error", workflow.text)


class TheTests(unittest.TestCase):
    """The job "Tests": the game built once, with warnings as errors, and every test of the tree once."""

    def test_the_game_is_built_once_with_warnings_as_errors_and_every_program_of_the_tree_is_compiled(self):
        block = "\n".join(code_lines(FULL, "tests"))
        self.assertEqual(block.count("cmake -S "), 1)
        self.assertIn("cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DANTS_WERROR=ON\n", block + "\n")
        self.assertIn('          cmake --build build -j "$(nproc)"\n          cmake --build build -j "$(nproc)" --target map_sweep bot_arena replay_tool lvl_tool bot_watch gen_food_footprints\n', block)

    def test_every_test_of_the_tree_runs_once_by_run_tests_with_the_python_tests_alone(self):
        block = "\n".join(code_lines(FULL, "tests"))
        runs = [l.strip() for l in block.splitlines() if re.search(r"\brun_tests\.sh\b|\bctest\b|run_python_tests|test_ants_server|test_start_game|e2e_runner", l) and not l.startswith("      - name: ")]
        self.assertEqual(runs, ["run: " + TEST_RUN], "one run of the one table, and no suite beside it: nothing runs twice")
        step = "\n".join(step_named(FULL, "tests", "Every test of the tree, once (./run_tests.sh)"))
        for line in ('          ANTS_REQUIRE_PILLOW: "1"', '          ANTS_REQUIRE_FILTER_REPO: "1"', "          ANTS_BREAKS_SINCE: ${{ github.event.pull_request.base.sha }}"):
            self.assertIn(line, step)
        self.assertRegex(block, r"apt-get install [^\n]* git-filter-repo\b", "where it is missing, the first export's test is skipped")
        listed = subprocess.run(["bash", os.path.join(REPO, "run_tests.sh"), *TEST_STEP.split()[1:], "--list"], capture_output=True, text=True, cwd=REPO, env={k: v for k, v in os.environ.items() if k != "ANTS_RUN_TESTS_TABLE"})
        self.assertEqual(listed.returncode, 0, listed.stdout + listed.stderr)
        self.assertEqual(sorted(l.split("\t")[0] for l in listed.stdout.splitlines()), sorted(row[0] for row in suite_table()), "the options of the CI take every suite of the table")

    def test_the_table_of_run_tests_runs_every_registered_test_and_every_script_suite_once(self):
        tests = registered_tests()
        self.assertGreater(len(tests), 120)
        parts = subprocess.run(["bash", os.path.join(REPO, "tests", "scripts", "test_ants_server.sh"), "--list-parts"], capture_output=True, text=True).stdout.split()
        self.assertGreaterEqual(len(parts), 6)
        self.assertEqual(problems_of_the_table(suite_table(), tests, parts), [])

    def test_no_suite_that_ctest_ran_has_less_time_than_it_had_there_and_the_ones_that_take_long_have_more(self):
        """The CI that came before ran each CMake test with `ctest --timeout 900`, which a TIMEOUT property of the test replaces. The limit of a suite here is the number of --suite-limit, or the
        longer limit= of its line: no suite that runs a registered test may have less than that test had. The python tests (one suite here) and the halves of test_ai have more, from the times of
        full runs (the comment above the table of ./run_tests.sh)."""
        given = int(re.search(r"--suite-limit (\d+)", TEST_STEP).group(1))
        self.assertEqual(given, int(re.search(r"--suite-limit (\d+)", QUICK_STEP).group(1)))
        self.assertGreaterEqual(given, 900)
        limits = {}
        for ident, _, command, resources in suite_table():
            own = re.search(r"\blimit=(\d+)\b", resources)
            limits[ident] = max(given, int(own.group(1)) if own else 0)
        files = [os.path.join(REPO, "CMakeLists.txt")] + sorted(glob.glob(os.path.join(REPO, "tests", "test_*", "CMakeLists.txt")))
        longer = {name: int(seconds) for path in files for name, seconds in re.findall(r"set_tests_properties\((\w+) PROPERTIES [^)]*?\bTIMEOUT (\d+)", read(path))}
        self.assertEqual(longer.get("test_engine_lookups"), 1800, "the reading of the TIMEOUT properties")
        for name, (program, _) in sorted(registered_tests().items()):
            for ident, _, command, _ in suite_table():
                if re.search(r"/%s\b(?![./-])" % re.escape(program), command):
                    self.assertGreaterEqual(limits[ident], max(900, longer.get(name, 0)), "%s: suite %s" % (name, ident))
        for ident, at_least in (("5.2", 2400), ("2.20", 1500), ("2.20.1", 2100)):
            self.assertGreaterEqual(limits[ident], at_least, ident)
        for job in ("tests",):
            job_minutes = FULL.doc["jobs"][job]["timeout-minutes"] if yaml else 150
            self.assertLess(max(limits.values()), job_minutes * 60, "a limit that the job's own time ends first stops nothing")

    @unittest.skipUnless(shutil.which("bash"), "bash is needed")
    def test_the_run_keeps_what_it_prints_without_losing_its_status_and_a_failed_run_uploads_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "build"))
            with open(os.path.join(tmp, "run_tests.sh"), "w", encoding="utf-8") as f:
                f.write('#!/bin/sh\necho "out $*"; echo "err" >&2; exit 7\n')
            os.chmod(os.path.join(tmp, "run_tests.sh"), 0o755)
            step = step_named(FULL, "tests", "Every test of the tree, once (./run_tests.sh)")
            line = next(l.strip()[len("run: "):] for l in step if l.strip().startswith("run: "))
            done = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", line], cwd=tmp, capture_output=True, text=True)          # (the step's own line, as GitHub runs `shell: bash`)
            self.assertEqual(done.returncode, 7)
            self.assertEqual(read(os.path.join(tmp, "build", "run_tests.log")), done.stdout)
            self.assertIn("err\n", done.stdout)
        self.assertRegex(FULL.text, r"(?m)^defaults:\n  run:\n    shell: bash\n")
        steps = FULL.steps_of("tests")
        upload = step_named(FULL, "tests", "Keep the logs of a failed run")
        self.assertEqual(upload, steps[-1], "after every step that can fail")
        text = "\n".join(upload)
        self.assertIn("        if: ${{ failure() }}\n", text)
        self.assertRegex(text, r"uses: actions/upload-artifact@[0-9a-f]{40} # v\d+")
        for needle in ("build/run_tests.log\n", "build/community_sweep.log\n", "retention-days: ", "name: tests-logs-${{ github.run_attempt }}\n"):
            self.assertIn(needle, text + "\n")

    @unittest.skipUnless(shutil.which("cmake") and shutil.which("ctest"), "CMake is needed")
    def test_the_registered_tests_that_were_read_are_the_ones_that_cmake_knows(self):
        with tempfile.TemporaryDirectory() as tmp:
            configured = subprocess.run(["cmake", "-S", REPO, "-B", tmp], capture_output=True, text=True)
            if configured.returncode != 0:
                if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("RUNNER_OS") == "Linux":
                    self.fail("CMake did not configure on a Linux machine of the CI:\n" + configured.stdout[-2000:] + configured.stderr[-2000:])
                self.skipTest("this machine cannot configure the project (SDL2?)")
            listed = subprocess.run(["ctest", "--test-dir", tmp, "-N"], capture_output=True, text=True).stdout
        self.assertEqual(set(re.findall(r"Test\s+#\d+: (\w+)", listed)), set(registered_tests()), "a test that CMake knows and the check of the table does not")


class ThePrivacyCheck(unittest.TestCase):
    """The privacy check of the export (export/dry_run.sh --gate) runs in the quick tier and inside "Tests"; the trial build of the public tree is not part of CI."""

    def test_both_run_the_gate_before_their_tests_and_neither_builds_the_public_tree(self):
        for workflow, job, tests in ((QUICK, "quick", QUICK_STEP), (FULL, "tests", TEST_RUN)):
            runs = [l.strip().replace("run: ", "") for l in code_lines(workflow, job) if l.strip().startswith("run: ") and ("dry_run" in l or "run_tests" in l)]
            self.assertEqual(runs, [GATE_STEP, tests], job)
        for workflow in WORKFLOWS:
            self.assertEqual(re.findall(r"dry_run\.sh(?! --gate)(?!\))", workflow.code()), [], "the full dry run (it builds the public tree) is run by hand only")
        quick = "\n".join(step_named(QUICK, "quick", "The quick tier (./run_tests.sh --fast)"))
        self.assertIn("          ANTS_BREAKS_SINCE: ${{ github.event.pull_request.base.sha }}", quick)

    @unittest.skipUnless(shutil.which("bash") and shutil.which("git"), "bash and git are needed")
    def test_the_gate_is_the_lists_the_links_and_the_release_through_the_gate_of_the_tree_and_the_full_run_goes_on_to_the_build(self):
        """export/dry_run.sh on a made-up tree whose tools record that they ran: --gate runs the lists, the links and the release (export/sync.py, which holds the tree and the message to the gate) and
        nothing else; the full run goes on to the export's tests, the tree and its quick tier; a step that fails stops it."""
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "export"))
            os.makedirs(os.path.join(tmp, "tests", "scripts"))
            shutil.copy(os.path.join(REPO, "export", "dry_run.sh"), os.path.join(tmp, "export", "dry_run.sh"))
            record = "import os, sys\nopen(os.environ['LOG'], 'a').write(' '.join([os.path.basename(sys.argv[0])] + sys.argv[1:]) + '\\n')\nsys.exit(int(os.environ.get('FAIL_' + os.path.basename(sys.argv[0])[:-3], '0')))\n"
            for path in ("export/classify.py", "export/check_export.py", "export/sync.py", "export/make_tree.py", "tests/scripts/test_export_first.py", "tests/scripts/test_export_sync.py"):
                with open(os.path.join(tmp, path), "w", encoding="utf-8") as f:
                    f.write(record)
            with open(os.path.join(tmp, "VERSION"), "w", encoding="utf-8") as f:
                f.write("1.2.3\n")
            tree = os.path.join(tmp, "tree")
            os.makedirs(tree)
            with open(os.path.join(tree, "run_tests.sh"), "w", encoding="utf-8") as f:
                f.write('#!/bin/sh\necho "run_tests.sh $*" >> "$LOG"\n')
            os.chmod(os.path.join(tree, "run_tests.sh"), 0o755)
            log = os.path.join(tmp, "log")

            def run(*args, **env):
                if os.path.exists(log):
                    os.remove(log)
                done = subprocess.run(["bash", os.path.join(tmp, "export", "dry_run.sh"), *args], capture_output=True, text=True, env=dict(os.environ, LOG=log, RUNNER_TEMP=tmp, **env))
                return done.returncode, [re.sub(r"--public-repo \S+", "--public-repo SEED", l) for l in (read(log).splitlines() if os.path.exists(log) else [])]

            gate = ["classify.py", "check_export.py --links", "sync.py --release v1.2.3 --public-repo SEED --dry-run"]
            self.assertEqual(run("--gate"), (0, gate))
            status, ran = run(tree)
            self.assertEqual((status, ran), (0, gate + ["test_export_first.py", "test_export_sync.py", "make_tree.py %s --git" % tree, "run_tests.sh --fast"]))
            for failing, count in (("FAIL_classify", 1), ("FAIL_check_export", 2), ("FAIL_sync", 3)):
                status, ran = run("--gate", **{failing: "1"})
                self.assertNotEqual(status, 0, failing)
                self.assertEqual(ran, gate[:count], failing)
            self.assertEqual(run("--gat")[0], 2, "a mistyped option is not a folder for the tree")


class TheCaches(unittest.TestCase):
    """GitHub-hosted runners persist compiler and Docker layer caches via pinned actions/cache steps."""

    def test_jobs_use_github_actions_cache_for_ccache_and_buildx(self):
        for workflow, job in ((QUICK, "quick"), (FULL, "tests")):
            block = "\n".join(code_lines(workflow, job))
            self.assertIn("uses: actions/cache@", block, job)
            self.assertIn("path: /tmp/_ccache", block, job)
        web = "\n".join(code_lines(FULL, "web"))
        self.assertIn("uses: actions/cache@", web)
        self.assertIn("path: /tmp/buildx-cache", web)
        self.assertIn("--cache-from type=local,src=/tmp/buildx-cache", web)
        self.assertIn("--cache-to type=local,dest=/tmp/buildx-cache-new,mode=max", web)

    def test_every_job_that_compiles_on_the_runner_uses_one_compiler_cache_on_the_work_volume_outside_the_checkout_with_a_cap(self):
        """The work volume is what tools/private/ci_runner.sh mounts at /_work (it stays from run to run); the checkout is a folder below /_work/<runner's name>, which a clean checkout empties."""
        script = read(os.path.join(REPO, "tools", "private", "ci_runner.sh"))
        self.assertEqual(len(re.findall(r'-v "ants-ci-work-\$k:/_work"', script)), 2, "the container that registers and the one that stays")
        seen = []
        for workflow, job in ((QUICK, "quick"), (FULL, "tests")):
            block = "\n".join(code_lines(workflow, job))
            found = {name: re.findall(r"(?m)^      %s: (.+)$" % name, block) for name in ("CCACHE_DIR", "CCACHE_MAXSIZE", "CCACHE_BASEDIR")}
            self.assertEqual(found, {"CCACHE_DIR": ["/tmp/_ccache"], "CCACHE_MAXSIZE": ["2G"], "CCACHE_BASEDIR": ["${{ github.workspace }}"]}, job)
            self.assertIn(" ccache ", block + " ", "ccache is installed")
            self.assertEqual(len(re.findall(r"CCACHE_DIR", block)), 1, "no step says otherwise")
            seen.append(tuple(found["CCACHE_MAXSIZE"]))
        self.assertEqual(len(set(seen)), 1, "one folder, one cap: the job with the smaller one would trim what the other keeps")

    def test_no_job_removes_the_builder_which_is_the_cache_of_the_images(self):
        for workflow in WORKFLOWS:
            self.assertNotRegex(workflow.code(), r"docker buildx (rm|stop)\b|--no-cache|prune [^\n]*--all\b")


class TheRecordForTheMergeCheck(unittest.TestCase):
    """tools/private/merge_check.py reads what each of the three required jobs says that it tests; what the step prints, run on a real merge, is held by tests/scripts/test_merge_check.py."""

    STEP = "Record what this run tests"

    def test_every_required_job_records_it_right_after_the_checkout_before_any_code_of_the_pull_request_runs(self):
        for workflow, job in ((FULL, "tests"), (FULL, "web"), (QUICK, "quick")):
            steps = workflow.steps_of(job)
            self.assertTrue(steps[0][0].lstrip().startswith("- uses: actions/checkout@"), job)
            self.assertEqual(steps[1][0], "      - name: " + self.STEP, job)
            step = "\n".join(l for l in steps[1] if not l.lstrip().startswith("#"))
            if workflow is FULL:
                self.assertIn("        if: ${{ github.event_name == 'pull_request' }}\n", step, "a run by hand has no merge to record, and the check takes none of it")
            else:
                self.assertNotRegex(step, r"(?m)^        if:", "every run of the quick tier is a pull request's")
            self.assertIn("          PR_NUMBER: ${{ github.event.pull_request.number }}\n          PR_HEAD_SHA: ${{ github.event.pull_request.head.sha }}\n"
                          "          PR_BASE_REF: ${{ github.event.pull_request.base.ref }}\n", step)
        for workflow in WORKFLOWS:
            for job in workflow.job_ids():
                block = "\n".join(code_lines(workflow, job))
                self.assertNotRegex(block, r"(?m)^          ref:", "%s: a checkout of another ref than the run's own would not be the merge" % job)

    def test_the_names_that_the_check_asks_for_are_the_names_of_the_jobs_and_files(self):
        self.assertEqual(merge_check.FULL, ("ci.yml", ("Tests", "Web images")))
        self.assertEqual(merge_check.QUICK, ("quick.yml", ("Quick tier",)))
        self.assertEqual(merge_check.IMAGE_CHECK, IMAGE_CHECK)
        self.assertEqual(tuple(merge_check.QUICK[1] + merge_check.FULL[1]), REQUIRED)
        self.assertIn('REPO_URL="${ANTS_RUNNER_REPO:-https://github.com/%s}"' % merge_check.REPOSITORY, read(os.path.join(REPO, "tools", "private", "ci_runner.sh")))
        for workflow in WORKFLOWS:
            self.assertIn("title=%s::" % merge_check.RECORD_TITLE, workflow.text)


class TheImageJob(unittest.TestCase):
    """The job "Web images" (the web, game server, chat hub and image converter images and the stack file) and the job beside it that checks that a Dockerfile change leaves the images as they were. The
    runners share the host's Docker, so what a run makes carries the run's number and the job's name and the job removes it, and a container is reached by its address, not by a port that the host would
    publish."""

    def block(self):
        return "\n".join(FULL.job_block("web"))

    def test_it_builds_the_four_images_checks_them_and_the_stack_file(self):
        block = self.block()
        for needle in (" -t ants-beta:ci-$RUN_TAG ", " -f Dockerfile.server -t ants-server:ci-$RUN_TAG ", " -f Dockerfile.hub -t ants-hub:ci-$RUN_TAG .", " -f Dockerfile.img -t ants-img:ci-$RUN_TAG .",
                       "nginx -t", "web_routes_check.py", "lvl_core_check.js", "ants_server ants-server:ci-$RUN_TAG --version", "docker compose -f docker-compose.stack.yml config --quiet"):
            self.assertIn(needle, block)
        self.assertNotIn("--target", block)          # (the images are built whole: the server is the last stage of Dockerfile.server, see the test below)

    def test_the_image_check_lists_the_map_makers_files(self):
        for script in sorted(os.path.basename(f) for f in glob.glob(os.path.join(REPO, "web", "front", "mapmaker_*.js"))):
            self.assertTrue(("front/" + script) in self.block(), "the image check does not list the map maker's script %s" % script)

    def test_a_failure_of_the_web_image_does_not_keep_the_other_images_from_being_checked(self):
        """The two halves ran as two jobs, one failing without the other: in one job, the steps of the second half run whatever happened before them (and the job is still red)."""
        after = "        if: ${{ !cancelled() && steps.builder.conclusion == 'success' }}"
        for name in ("Build the game server image and run its --version", "Build the chat hub image and start it with the stack's hardening",
                     "Build the image converter and start it with the stack's hardening", "Check the stack file"):
            self.assertIn(after, step_named(FULL, "web", name), name)
        self.assertIn("        id: builder", step_named(FULL, "web", "Create the buildx builder"))

    def test_the_image_check_is_a_job_of_its_own_behind_no_required_name_and_runs_when_the_required_ones_do(self):
        """Every intended change of an image makes the check red, and only a person can say that a change was meant: it must not turn "Web images" red, and it must still run for the same pull
        requests."""
        web = "\n".join(code_lines(FULL, "web"))
        for word in ("image_files_diff", "steps.decide", "ants-image-diff"):
            self.assertNotIn(word, web)
        block = "\n".join(FULL.job_block("image_files"))
        self.assertIn('bash tools/image_files_diff.sh --base "$PR_BASE_SHA" --diagnose', block)
        self.assertIn("fetch-depth: 0", block)
        self.assertNotIn("    needs:", block)
        self.assertNotIn(IMAGE_CHECK, REQUIRED + merge_check.FULL[1] + merge_check.QUICK[1])
        conditions = [next(l for l in FULL.job_block(job) if l.startswith("    if: ")) for job in FULL.job_ids()]
        self.assertEqual(len(set(conditions)), 1, "the same trigger condition for the three jobs of the full checks")

    def test_every_step_that_builds_has_a_time_limit_so_that_a_build_that_hangs_does_not_hold_the_one_machine(self):
        builds = 0
        for job in DOCKER_JOBS:
            for step in FULL.steps_of(job):
                text = "\n".join(step)
                if "docker buildx build" in text or "image_files_diff.sh --base" in text:
                    builds += 1
                    limit = next((int(m.group(1)) for m in [re.search(r"(?m)^        timeout-minutes: (\d+)$", text)] if m), None)
                    self.assertIsNotNone(limit, step[0])
                    self.assertLessEqual(limit, 60 if "image_files_diff" in text else 10, step[0])
        self.assertEqual(builds, 5)
        for job, most in (("web", 90), ("image_files", 70)):
            limit = next(int(m.group(1)) for m in [re.search(r"(?m)^    timeout-minutes: (\d+)$", "\n".join(FULL.job_block(job)))] if m)
            self.assertLessEqual(limit, most, job)

    def test_the_images_are_built_whole_by_buildx_in_a_builder_that_keeps_its_cache_on_the_mac(self):
        """The cache changes the time and not the image: the same Dockerfile and context, `docker buildx build --load` into the local daemon (so that every later step runs the same image), in a builder
        of its own that lives from run to run (a container of the host's Docker with a volume) and so holds the layers and the cache mounts of the Dockerfiles. Nothing is exported to a folder or to
        GitHub's cache (TheCaches). The builder image is pinned to a release."""
        block = self.block()
        self.assertIn("--driver docker-container --driver-opt image=moby/buildkit:v0.19.0\n", block)      # (a release of the builder, not a moving tag)
        for line in FULL.job_block("web"):
            if "docker buildx build" in line:
                self.assertIn("--load", line, "an image that is not loaded cannot be run by the next step: " + line)
                self.assertNotIn("--push", line)
                self.assertNotIn("--platform", line, "the image is the runner's own")
        self.assertNotIn("docker build ", "\n".join(code_lines(FULL, "web")), "every build of the job's steps goes through the builder with --load")
        self.assertNotIn("docker/build-push-action", block)
        self.assertNotIn("docker/setup-buildx-action", block)
        self.assertIn("          BUILDX_BUILDER: default", step_named(FULL, "image_files", COMPARE_STEP),
                      "the image check's `docker build` loads its images into the host's Docker: the runner's builder, which the web job leaves chosen, would keep them")

    def test_each_runner_has_a_builder_of_its_own_that_a_later_run_finds_again(self):
        """A runner is one container that lives from run to run, and the runners share one Docker: a builder named by the runner is made once (a second `create` of a name fails) and is not another runner's."""
        block = "\n".join(code_lines(FULL, "web"))
        self.assertIn('builder="ants-builder-$safe_runner"', block)
        self.assertIn('docker buildx inspect "$builder" > /dev/null 2>&1 || docker buildx create --name "$builder" --driver docker-container', block)
        self.assertIn('docker buildx use "$builder"', block)
        self.assertEqual(block.count("docker buildx create"), 1)
        self.assertNotIn("--name ants-builder ", block)

    def removals(self, job):
        return [s for s in FULL.steps_of(job) if s[0].startswith("      - name: Remove this run's")]

    def test_what_a_run_makes_in_the_hosts_docker_carries_its_number_is_reached_by_its_address_and_is_removed_whatever_happened(self):
        for job, count in (("web", 2), ("image_files", 1)):
            lines = code_lines(FULL, job)
            self.assertIn("      RUN_TAG: ${{ github.run_id }}-${{ github.run_attempt }}-${{ github.job }}\n", "\n".join(FULL.job_block(job)) + "\n")
            for line in lines:
                if re.search(r"\bdocker (run|create)\b", line):
                    for name in re.findall(r"--name (\S+)", line) + re.findall(r"\s-v (ants-\S+?):", line):
                        self.assertRegex(name, r"-\$RUN_TAG(-data)?$", "a container or a volume of a run without the run's number: " + line.strip())
                    self.assertNotRegex(line, r"\s-p\s|\s--publish", "a port that is published is the host's, not the runner's: " + line.strip())
                for image in re.findall(r"\bants-(?:beta|server|hub|img)\b(?!-)(?!:ci-\$\{?RUN_TAG)", line):
                    self.fail("an image without the run's number (%s): %s" % (image, line.strip()))
            steps = FULL.steps_of(job)
            removals = self.removals(job)
            self.assertEqual(len(removals), count, "%s: one step for each part: a removal that fails does not keep the next from running" % job)
            self.assertEqual(steps[-1 - count:-1], removals, "%s: the removals come after every check, right before the last step" % job)
            for step in removals:
                self.assertIn("        if: ${{ always() }}", step, step[0])
                self.assertTrue(any("xargs -r docker rm -f" in l for l in step), step[0])
                self.assertTrue(any("docker rmi -f" in l for l in step), step[0])
            self.assertNotIn(" || true", "\n".join(lines))
        routes = "\n".join(FULL.step_of("web", "web_routes_check.py --web")[1].splitlines())
        self.assertIn("{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", routes)
        self.assertNotIn("127.0.0.1", routes)
        self.assertGreaterEqual(routes.count("http://$site/"), 3)

    def test_the_last_step_of_each_docker_job_cuts_the_build_cache_to_a_size_whatever_happened(self):
        """The Mac's disk is what the cache of every build fills: the cache of the runner's own builder and Docker's own (what the image check's `docker build` uses) are cut to 20 GB, the part that was
        used last is kept. The flag is `--max-used-space`: the one that BuildKit's own cap is called since `--keep-storage` was renamed (`--reserved-space`, which keeps at least that much)."""
        for job, expected in (("web", ['docker buildx prune --builder "ants-builder-${RUNNER_NAME// /-}" --max-used-space 20gb -f', "docker builder prune --max-used-space 20gb -f"]),
                              ("image_files", ["docker builder prune --max-used-space 20gb -f"])):
            last = FULL.steps_of(job)[-1]
            self.assertIn("        if: ${{ always() }}", last, job)
            commands = [l.strip().replace("run: ", "") for l in last if l.strip().startswith("docker ") or l.strip().startswith("run: docker ")]
            self.assertEqual(commands, expected, job)
            self.assertNotIn("--keep-storage", "\n".join(last), "the flag is renamed; a runner's Docker would warn at every run")
            self.assertNotIn("--all", "\n".join(last), "the internal images of the builder are not pruned")

    @unittest.skipUnless(yaml, "PyYAML is needed")
    def test_the_jobs_of_one_run_and_the_runs_of_one_job_have_names_that_the_cleanup_of_no_other_matches(self):
        """Two jobs of a run (`web`, `image_files`) and two runs of a job (a re-run, a run of another pull request, a second runner if one is started) share the host's Docker: the cleanup of one must
        not remove what another is using. Each job of a run has a tag of its own (the run's numbers and the job's name), and each filter of its removals names what its own steps make: here every filter
        of every job and run is tried against every name that every other one makes, and against its own (it must take all of them, or something is left behind)."""
        def tag_of(job, run, attempt):
            template = FULL.doc["jobs"][job]["env"]["RUN_TAG"]
            values = {"github.run_id": run, "github.run_attempt": attempt, "github.job": job}
            return re.sub(r"\$\{\{\s*([\w.]+)\s*\}\}", lambda m: str(values[m.group(1)]), template)

        def expand(text, tag):
            return re.sub(r"\$\{RUN_TAG\}|\$RUN_TAG", tag, text)

        def made(job, tag):
            """(containers, volumes, images) that the steps of the job make, by their names: what `--name`, `-v ants-...:` and `-t ants-...` say, and, for the image check, the names that its script gives"""
            containers, volumes, images = [], [], []
            for line in code_lines(FULL, job):
                containers += [expand(n, tag) for n in re.findall(r"--name (ants-\S+)", line) if not n.startswith("ants-builder")]
                volumes += [expand(n, tag) for n in re.findall(r"\s-v (ants-\S+?):", line)]
                images += [expand(n, tag) for n in re.findall(r"\s-t (ants-\S+)", line)]
            if job == "image_files":
                script = read(os.path.join(REPO, "tools", "image_files_diff.sh"))
                removal = next(l for l in script.splitlines() if "docker image rm -f" in l)
                images += ["ants-image-diff-%s-%s" % (tag, suffix) for suffix in re.findall(r'"\$tag-([a-z-]+)"', removal)]
            return containers, volumes, [i if ":" in i else i + ":latest" for i in images]

        def filters(job, tag):
            """(container name regexes, volume name regexes, image reference globs) of the steps that remove what the job made"""
            text = expand("\n".join("\n".join(step) for step in self.removals(job)).replace("\\$", "$"), tag)
            return (re.findall(r'docker ps -aq --filter "name=([^"]+)"', text), re.findall(r'docker volume ls -q --filter "name=([^"]+)"', text), re.findall(r'--filter "reference=([^"]+)"', text))

        runs = [(123, 1), (123, 2), (1234, 1), (12, 31), (1, 231), (11, 12), (1, 1)]
        tags = {(job, run, attempt): tag_of(job, run, attempt) for job in DOCKER_JOBS for run, attempt in runs}
        self.assertEqual(len(set(tags.values())), len(tags), "a tag that two jobs or two runs share: " + str(sorted(tags.values())))
        for (job, run, attempt), tag in tags.items():
            self.assertRegex(tag, r"^[A-Za-z0-9_.-]+$", "a tag that a container name, a volume name or an image tag cannot have")
            self.assertTrue(tag.startswith("%s-%s-" % (run, attempt)) and tag.endswith("-" + job), "the tag names the run, the attempt and the job: " + tag)
        for (job_a, run_a, attempt_a), tag_a in tags.items():
            take_containers, take_volumes, take_images = filters(job_a, tag_a)
            self.assertTrue(take_containers or take_volumes or take_images, job_a)
            for (job_b, run_b, attempt_b), tag_b in tags.items():
                containers, volumes, images = made(job_b, tag_b)
                self.assertGreaterEqual(len(containers) + len(volumes) + len(images), 9 if job_b == "web" else 3, job_b)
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

    def test_the_emscripten_image_of_the_public_workflow_is_the_one_that_the_dockerfile_builds_with(self):
        pinned = re.search(r"(?m)^FROM (emscripten/emsdk:\S+) AS ", read(os.path.join(REPO, "Dockerfile")))
        used = re.search(r"(?m)^      EMSDK_IMAGE: (\S+)$", PUBLIC.text)
        self.assertTrue(pinned and used)
        self.assertEqual(used.group(1), pinned.group(1), "the public repository's web check builds with the compiler that the site's image is built with")


@unittest.skipUnless(yaml, "PyYAML is needed")
class TheChecksCanFail(unittest.TestCase):
    """The checks above are not vacuous: a copy of a workflow with one breakage in it is judged."""

    def judged(self, workflow, old, new, check):
        """`check` of [the two documents] with `old` replaced by `new` in one of them (it must be there once)"""
        self.assertEqual(workflow.text.count(old), 1, "the text to break is not there exactly once: " + old)
        return check([yaml.safe_load(workflow.text.replace(old, new)) if w is workflow else w.doc for w in WORKFLOWS])

    def test_a_release_that_could_look_green_without_its_full_checks_is_found(self):
        ready = "    if: ${{ github.event_name != 'pull_request' || !github.event.pull_request.draft }}\n"
        tests = "    name: Tests\n    runs-on: ubuntu-24.04\n"
        web = "    name: Web images\n    runs-on: ubuntu-24.04\n"
        types = "    types: [opened, synchronize, reopened, ready_for_review]\n  workflow_dispatch:\n"
        for workflow, old, new, word in (
                (FULL, tests + ready, tests + ready.replace(" }}", " && github.actor != 'dependabot[bot]' }}"), "Dependabot's security update into main"),
                (FULL, web + ready, web + "    if: ${{ github.event_name == 'workflow_dispatch' }}\n", "a pull request into main that is ready"),
                (FULL, tests + ready, tests, "a draft into main"),
                (FULL, "    branches: [main]\n", "", "a ready pull request into home-next"),
                (FULL, types, types.replace(", ready_for_review", ""), "ready_for_review a pull request into main"),
                (FULL, "  workflow_dispatch:\n", "  workflow_dispatch:\n  push:\n    branches: [main, home-next]\n", "a push to home-next"),
                (FULL, "  workflow_dispatch:\n", "", "a run by hand"),
                (FULL, web, web + "    needs: tests\n", "a job that needs another one"),
                (QUICK, "    if: ${{ github.base_ref != 'main' || github.event.pull_request.draft }}\n", "    if: ${{ github.base_ref != 'main' }}\n", "a draft into main"),
                (QUICK, "    if: ${{ github.base_ref != 'main' || github.event.pull_request.draft }}\n", "", "a pull request into main that is ready"),
                (QUICK, "    if: ${{ github.base_ref != 'main' || github.event.pull_request.draft }}\n", "    if: ${{ github.event.pull_request.draft }}\n", "a ready pull request into home-next"),
                (QUICK, "  pull_request:\n", "  push:\n    branches: [main]\n  pull_request:\n", "a push to main")):
            with self.subTest(word + ": " + new.strip()[:60]):
                problems = self.judged(workflow, old, new, problems_of_what_runs)
                self.assertTrue(any(word in p for p in problems), (word, problems[:3]))

    def test_a_swallowed_failure_is_found(self):
        for workflow, old, new, word in (
                (FULL, "        run: " + TEST_RUN + "\n", "        run: " + TEST_RUN + " || true\n", "tests: 'Every test of the tree"),
                (FULL, "        run: " + GATE_STEP + "\n", "        run: " + GATE_STEP + " || exit 0\n", "tests: 'The privacy check"),
                (QUICK, "        run: " + GATE_STEP + "\n", "        run: " + GATE_STEP + " || echo failed\n", "quick: 'The privacy check"),
                (QUICK, "        run: " + QUICK_STEP + "\n", "        run: " + QUICK_STEP + " || true\n", "quick: 'The quick tier"),
                (FULL, "docker compose -f docker-compose.stack.yml config --quiet\n", "docker compose -f docker-compose.stack.yml config --quiet || :\n", "web: 'Check the stack file"),
                (FULL, "node tests/scripts/lvl_core_check.js --module lvl_core_from_image --require\n", "node tests/scripts/lvl_core_check.js --module lvl_core_from_image --require || true\n", "web: \"Run the map core"),
                (FULL, "      - name: Check the stack file\n", "      - name: Check the stack file\n        shell: bash --noprofile --norc {0}\n", "web: 'Check the stack file' has a shell"),
                (FULL, "      - name: Check the stack file\n", "      - name: Check the stack file\n        continue-on-error: true\n", "web: 'Check the stack file' has continue-on-error")):
            with self.subTest(word):
                problems = self.judged(workflow, old, new, lambda docs: [p for d in docs for p in ci.problems_of_swallowed_failures(d, {})])
                self.assertTrue(any(p.startswith(word) for p in problems), (word, problems))

    def test_a_test_that_the_full_checks_do_not_run_is_found(self):
        rows, tests = suite_table(), registered_tests()
        parts = subprocess.run(["bash", os.path.join(REPO, "tests", "scripts", "test_ants_server.sh"), "--list-parts"], capture_output=True, text=True).stdout.split()
        self.assertIn("a_new_test: no suite of the table runs test_a_new_one", problems_of_the_table(rows, dict(tests, a_new_test=("test_a_new_one", [])), parts))
        for drop, word in (("test_start_game.sh", "the start script's suite"), ("run_python_tests.py", "the python tests"), ("--part replays", "the part replays"),
                           ("submissions_server_check.py", "the server's check submissions_server_check.py"), ("test_engine_lookups\" --big", "test_engine_lookups"),
                           ("Community-Maps", "the sweep of the players' maps")):
            with self.subTest(word):
                fewer = [r for r in rows if drop not in r[2]]
                self.assertEqual(len(fewer), len(rows) - 1, drop)
                self.assertTrue(any(word in p for p in problems_of_the_table(fewer, tests, parts)), problems_of_the_table(fewer, tests, parts))
        twice = problems_of_the_table(rows + [rows[0]], tests, parts)
        self.assertTrue(any("in the table twice" in p for p in twice), twice)
        sliced = [(i, q, c.replace("run_python_tests.py", "run_python_tests.py --shard 1/3"), r) for i, q, c, r in rows]
        self.assertTrue(any("not all of them" in p for p in problems_of_the_table(sliced, tests, parts)))


class ThePublicWorkflowIsNotThisOne(unittest.TestCase):
    """The five platform checks belong to the public repository: these workflows have none of their jobs, and the overlay file that the export puts in that repository's place keeps them."""

    def test_these_workflows_have_no_platform_job_and_the_public_one_has_all_four_platforms(self):
        for workflow in WORKFLOWS:
            for job in workflow.job_ids():
                self.assertNotRegex(job, r"^(macos|windows)", job)
        public = [next(re.match(r"^    name: (.*)$", l).group(1) for l in PUBLIC.job_block(j) if re.match(r"^    name: ", l)) for j in PUBLIC.job_ids()]
        for name in PLATFORM_CHECKS:
            self.assertIn(name, public)
            for workflow in WORKFLOWS:
                self.assertNotIn(name, workflow.code())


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
        for old in ("Export dry run", "Linux (private tests)", "Linux (game tests)", "Web (Docker images)"):
            for name, text in (("WORKFLOW_DEPLOY.md", self.deploy), ("AGENTS.md", self.agents), ("export/README.md", self.readme), ("ci.yml", FULL.text), ("quick.yml", QUICK.text)):
                self.assertNotIn(old, text, name)

    def test_the_check_before_a_merge_is_named_where_a_person_decides_about_merging_and_it_exists(self):
        for name, text in (("WORKFLOW_DEPLOY.md", self.deploy), ("AGENTS.md", self.agents)):
            self.assertIn("tools/private/merge_check.py", text, name)
        self.assertIn("tools/private/merge_check.py PR --base home-next", self.deploy)
        self.assertTrue(os.access(os.path.join(REPO, "tools", "private", "merge_check.py"), os.X_OK))
        self.assertIn("never merge a Dependabot pull request into main directly", self.deploy)

    def test_the_documents_say_how_a_release_is_judged_and_how_the_full_checks_are_started_by_hand(self):
        for name, text in (("WORKFLOW_DEPLOY.md", self.deploy), ("AGENTS.md", self.agents), ("ci.yml", FULL.text)):
            self.assertIn("gh workflow run ci.yml --ref BRANCH", text, name)
            self.assertRegex(text, r"skipped or missing is not a pass", name)

    def test_the_runner_is_documented_where_the_deploy_is_and_the_script_it_names_exists(self):
        self.assertIn("## CI on the maintainer's runner", self.deploy)
        for needle in ("tools/private/ci_runner.sh start", "tools/private/ci_runner.sh status", "tools/private/ci_runner.sh doctor", "tools/private/ci_runner.sh prune", "`update`", "`stop`", "`stop --remove`",
                       "tools/private/ci_runner.sh", "tools/private/runner/Dockerfile", "docker.io docker-buildx", "./ci_runner.sh doctor", "./ci_runner.sh start", "ants-ci", "ants-vm", "ants-mac",
                       "Docker Desktop", "File sharing", "~/ants-runner"):
            self.assertIn(needle, self.deploy)
        self.assertTrue(os.access(os.path.join(REPO, "tools", "private", "ci_runner.sh"), os.X_OK))
        self.assertNotIn("cutover/ci.yml", self.readme + self.deploy + self.agents, "the staged workflow is the live one now")

    def test_the_documents_and_the_workflows_say_the_same_of_the_required_checks_and_of_the_plan_that_they_need(self):
        """The branch protection of a private repository needs a paid plan: the workflows' headers, the page of the runner and the rules of AGENTS.md all say that the three checks are required once the plan
        allows it, and name them."""
        for name, text in (("ci.yml", FULL.text), ("quick.yml", QUICK.text), ("WORKFLOW_DEPLOY.md", self.deploy), ("AGENTS.md", self.agents)):
            self.assertIn("once the plan allows it", text, name)
            for check in REQUIRED:
                self.assertIn(check, text, name)
        for stale in ("five checks that `main` requires", "five required checks (Quick", "the required checks of `main` are the five"):
            self.assertNotIn(stale, self.agents + self.deploy)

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
        """The checks above are skipped without PyYAML, which would leave the files unchecked without a word: on the Linux machines of the CI it must be there (the jobs install python3-yaml)."""
        if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("RUNNER_OS") == "Linux":
            self.assertIsNotNone(yaml, "PyYAML is missing on a Linux machine of the CI: the structure of the workflows is not checked")


if __name__ == "__main__":
    unittest.main()

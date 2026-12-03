#!/usr/bin/env python3
"""Tests of the release workflow of the public repository (export/overlay/.github/workflows/release-packages.yml; in the exported tree .github/workflows/release-packages.yml;
docs/DOWNLOAD_AND_CLIENT.md). Run by ./run_tests.sh --fast and by the CI.

The workflow cannot run here (its first real run is a manual run in the public repository), so what is held is what its parsed form can show, as properties and never as a line, a sentence or a count:
it runs only for a published release and by hand, no job but the one that attaches the files can write, nothing of the event reaches a script as text, every action is pinned the way ci.yml pins
it, every archive that a script downloads is checked by a hash before it is used, every job builds the one commit that the first job resolved from the tag, every command of the tool in it is one that
the tool accepts, each system's job makes, checks and hands on its download before the last job lists and attaches them, the Windows runtime that the program was built with reaches the list of the
release, and every program and library of the macOS download is built for both kinds of Mac.
"""
import os
import re
import shlex
import sys
import unittest

try:
    import yaml
except ImportError:                                                                        # (a machine without PyYAML skips these; the Linux jobs of the CI have it: test_ci_workflow.py)
    yaml = None

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(REPO, "tools"))
import package_game as pg  # noqa: E402

CANDIDATES = (os.path.join(REPO, "export", "overlay", ".github", "workflows", "release-packages.yml"), os.path.join(REPO, ".github", "workflows", "release-packages.yml"))
PATH = next((p for p in CANDIDATES if os.path.isfile(p)), None)
CI_PATH = os.path.join(os.path.dirname(PATH), "ci.yml")

with open(PATH, encoding="utf-8") as f:
    TEXT = f.read()
with open(CI_PATH, encoding="utf-8") as f:
    CI_TEXT = f.read()

SYSTEMS = {"windows": "package-windows", "macos": "package-macos", "linux": "package-linux"}
HASH = r"[0-9a-f]{64}"


def steps_of(job):
    return job.get("steps", [])


def scripts_of(job):
    return [step["run"] for step in steps_of(job) if "run" in step]


def actions_of(text):
    """Every `uses:` of a workflow file as written."""
    return re.findall(r"uses: (\S+)", text)


def write_permissions(permissions):
    """The permissions of a job or of the workflow that are not read-only."""
    return {name: level for name, level in (permissions or {}).items() if level != "read"}


@unittest.skipIf(yaml is None, "needs PyYAML")
class TheWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = yaml.safe_load(TEXT)
        cls.on = cls.doc.get("on", cls.doc.get(True))                                       # (PyYAML reads the key `on` as the boolean True)
        cls.jobs = cls.doc["jobs"]

    def test_it_runs_for_a_published_release_and_by_hand_and_for_nothing_else(self):
        self.assertEqual(set(self.on), {"release", "workflow_dispatch"})
        self.assertEqual(self.on["release"], {"types": ["published"]})
        inputs = self.on["workflow_dispatch"]["inputs"]
        self.assertTrue(inputs["tag"]["required"])
        self.assertEqual(inputs["attach"]["default"], False)                                # (a manual run attaches nothing unless asked)

    def test_the_token_is_read_only_everywhere_but_in_the_one_job_that_attaches_the_files_and_builds_nothing(self):
        self.assertEqual(write_permissions(self.doc.get("permissions")), {}, "the workflow's own default is read-only")
        writers = {name for name, job in self.jobs.items() if write_permissions(job.get("permissions"))}
        uploaders = {name for name, job in self.jobs.items() if any("gh release upload" in script for script in scripts_of(job))}
        self.assertEqual(len(writers), 1)
        self.assertEqual(writers, uploaders, "the job that can write is the job that attaches, and no other job attaches")
        for name in writers:
            for script in scripts_of(self.jobs[name]):
                self.assertNotRegex(script, r"\b(cmake|ninja|make|msbuild|codesign|hdiutil)\b", "the job that can write builds nothing")

    def test_no_secret_is_used_and_nothing_is_signed(self):
        self.assertNotRegex(TEXT, r"secrets\.")
        self.assertNotRegex(TEXT, r"(?i)\b(notariz|signtool|certificate|keychain|APPLE_|P12)\w*")
        self.assertEqual(sorted(set(re.findall(r"\$\{\{\s*(?:github\.token|secrets\.\w+)", TEXT))), ["${{ github.token"])

    def test_every_action_is_pinned_the_way_the_ci_pins_it(self):
        ci_pins = {pin.split("@")[0]: pin for pin in actions_of(CI_TEXT)}
        names = actions_of(TEXT)
        self.assertGreater(len(names), 8)
        for name in names:
            action = name.split("@")[0]
            if action in ci_pins:
                self.assertEqual(name, ci_pins[action], "an action that the CI uses is used at the CI's own pin")
            elif action.startswith("actions/"):
                self.assertRegex(name, r"^actions/[a-z-]+@v\d+$", name)
            else:
                self.assertRegex(name, r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}$", "an action that is not first-party is pinned to a commit: " + name)

    def test_every_download_of_a_script_is_checked_by_a_hash_before_it_is_used_and_none_is_run_as_it_comes(self):
        downloads = 0
        for name, job in self.jobs.items():
            for script in scripts_of(job):
                text = script.replace("\\\n", " ")                                          # (a command that goes over several lines)
                self.assertNotRegex(text, r"(curl|wget)[^\n|]*\|\s*(ba|z)?sh\b", "%s: a download is never piped into a shell" % name)
                for line in text.splitlines():
                    for target in re.findall(r"\bcurl\b[^\n]*?\s-\w*o\s+(\S+)", line):
                        downloads += 1
                        later = text[text.index(line) + len(line):]
                        self.assertRegex(later, r"%s'?\s+'?%s" % (HASH, re.escape(target.strip("'\""))), "%s: no hash for %s" % (name, target))
                        self.assertRegex(later, r"(sha256sum|shasum -a 256) -c", "%s: the hash of %s is never checked" % (name, target))
        self.assertGreater(downloads, 0, "the property must have something to hold on to")

    def test_every_job_builds_the_commit_that_the_first_job_resolved_from_the_tag_and_every_checkout_keeps_no_credentials(self):
        plan = self.jobs["plan"]
        self.assertIn("sha", plan["outputs"])
        resolvers = [step for step in steps_of(plan) if step.get("id") and "steps.%s.outputs.sha" % step["id"] in plan["outputs"]["sha"]]
        self.assertEqual(len(resolvers), 1)
        self.assertIn("rev-parse", resolvers[0]["run"])
        for name, job in self.jobs.items():
            checkouts = [step for step in steps_of(job) if str(step.get("uses", "")).startswith("actions/checkout@")]
            self.assertTrue(checkouts, name)
            for step in checkouts:
                self.assertEqual(step["with"]["persist-credentials"], False, name)
                if name == "plan":
                    self.assertTrue(step["with"]["ref"].startswith("refs/tags/"), "the first job names the tag as a tag, never a branch of the same name")
                else:
                    self.assertEqual(step["with"]["ref"], "${{ needs.plan.outputs.sha }}", name)
                    self.assertIn("plan", job["needs"], name)

    def test_nothing_of_the_event_or_of_the_inputs_is_put_into_a_script(self):
        for name, job in self.jobs.items():
            for script in scripts_of(job):
                self.assertNotIn("${{", script, "%s: an expression inside a script (put it in `env`)" % name)

    def test_every_job_has_a_time_limit(self):
        for name, job in self.jobs.items():
            self.assertIn("timeout-minutes", job, name)

    def test_the_tag_must_be_a_version_and_the_source_at_the_tag_must_say_that_version(self):
        text = "\n".join(scripts_of(self.jobs["plan"]))
        self.assertRegex(text, r"\[0-9\]\+")                                                  # (the tag is matched against a pattern of numbers before anything else uses it)
        self.assertRegex(text, r"VERSION")
        for name in ("windows", "macos", "linux"):
            self.assertIn("plan", self.jobs[name]["needs"])
        self.assertEqual(set(self.jobs["release"]["needs"]), set(self.jobs) - {"release"})

    def test_each_system_builds_packages_checks_and_hands_on_its_download_in_this_order(self):
        for system, artifact in SYSTEMS.items():
            job = self.jobs[system]
            commands = [(i, line.strip()) for i, step in enumerate(steps_of(job)) for line in step.get("run", "").splitlines() if "package_game.py" in line]
            self.assertEqual([c.split("package_game.py ")[1].split()[0] for _, c in commands], ["package", "check"], system)
            self.assertIn("--os " + system, commands[0][1])
            uploads = [(i, step) for i, step in enumerate(steps_of(job)) if str(step.get("uses", "")).startswith("actions/upload-artifact@")]
            self.assertEqual(len(uploads), 1, system)
            self.assertGreater(uploads[0][0], commands[1][0], "the download is checked before it is handed on")
            self.assertEqual(uploads[0][1]["with"]["name"], artifact)

    def test_every_command_of_the_tool_is_one_that_the_tool_accepts(self):
        parser = pg.build_parser()
        seen = set()
        for job in self.jobs.values():
            for script in scripts_of(job):
                for line in script.splitlines():
                    found = re.search(r"package_game\.py (.+)$", line)
                    if not found:
                        continue
                    command = found.group(1).split("|")[0].replace("dist/Ants-*", "dist/Ants-x")                        # (what comes after a pipe is not the tool's)
                    command = re.sub(r"\$RUNTIME\b", pg.RUNTIMES[0], command)                                           # (the value that a step's `env` gives it; the other variables hold paths)
                    words = shlex.split(re.sub(r"\$\{?\w+\}?", "x", command))
                    seen.add(parser.parse_args(words).command)
        self.assertEqual(seen, {"package", "check", "manifest"})

    def test_the_last_job_lists_the_packages_checks_the_sums_and_attaches_the_files_of_a_release_or_of_a_manual_run_that_asks(self):
        job = self.jobs["release"]
        text = "\n".join(scripts_of(job))
        self.assertIn("package_game.py manifest", text)
        self.assertRegex(text, r"sha256sum -c SHA256SUMS")
        attach = [step for step in steps_of(job) if "gh release upload" in step.get("run", "")]
        self.assertEqual(len(attach), 1)
        self.assertRegex(attach[0]["if"], r"github\.event_name")                              # (a release, or a manual run that asks: the two things that may attach)
        self.assertRegex(attach[0]["if"], r"inputs\.attach")
        for suffix in ("zip", "dmg", "tar.gz"):
            self.assertRegex(attach[0]["run"], r"Ants-\*\." + re.escape(suffix))
        self.assertIn("SHA256SUMS", attach[0]["run"])
        self.assertIn("latest.json", attach[0]["run"])
        self.assertNotIn(pg.SIDE_SUFFIX, attach[0]["run"])                                    # (the files beside the downloads that the tool reads are not part of the release)
        self.assertIn("GITHUB_STEP_SUMMARY", text, "what the release lists is also written in the summary of the run, for the first reader")

    def test_the_windows_runtime_is_chosen_with_a_fallback_and_recorded_where_the_page_and_the_reader_see_it(self):
        job = self.jobs["windows"]
        builds = [step for step in steps_of(job) if "cmake --build" in step.get("run", "")]
        self.assertEqual(len(builds), 1)
        build = builds[0]
        self.assertIn("id", build)
        script = build["run"]
        self.assertRegex(script, r"\bif\b.*\bthen\b[\s\S]*\belse\b[\s\S]*\bfi\b", "a build with the static runtime, and else a build with the DLL runtime")
        for runtime in pg.RUNTIMES:                                                           # (both answers are written down, for the steps after it)
            self.assertRegex(script, r"runtime=%s\b.*GITHUB_OUTPUT" % runtime)
        self.assertRegex(script, r"::warning::")                                              # (the fallback is still a warning ...)
        self.assertRegex(script, r"GITHUB_STEP_SUMMARY")                                      # (... and now also in the summary of the run)
        packaging = [step for step in steps_of(job) if "package_game.py package" in step.get("run", "")]
        self.assertEqual(len(packaging), 1)
        self.assertRegex(packaging[0]["run"], r"--runtime \"\$\w+\"")
        variable = re.search(r"--runtime \"\$(\w+)\"", packaging[0]["run"]).group(1)
        self.assertEqual(packaging[0]["env"][variable], "${{ steps.%s.outputs.runtime }}" % build["id"])
        self.assertNotIn("--runtime", "\n".join(scripts_of(self.jobs["macos"]) + scripts_of(self.jobs["linux"])))     # (it is a Windows program's)

    def test_what_the_windows_program_imports_is_held_against_what_the_build_says(self):
        job = self.jobs["windows"]
        checks = [step for step in steps_of(job) if "dumpbin" in step.get("run", "")]
        self.assertEqual(len(checks), 1)
        self.assertIn("RUNTIME", checks[0]["env"])
        self.assertRegex(checks[0]["run"], r"\bexit 1\b")

    def test_the_macos_program_and_its_libraries_are_all_built_for_both_kinds_of_mac_for_one_version_of_macos(self):
        job = self.jobs["macos"]
        self.assertEqual(set(job["env"]["ANTS_MACOS_ARCHITECTURES"].split(";")), {"arm64", "x86_64"})
        self.assertRegex(job["env"]["MACOSX_DEPLOYMENT_TARGET"], r"^\d+\.\d+$")
        configures = [line for script in scripts_of(job) for line in script.splitlines() if re.search(r"\bcmake -S \S+ -B \S+", line)]
        self.assertGreaterEqual(len(configures), 2, "the program and what it carries are all configured here")
        for line in configures:
            self.assertIn('-DCMAKE_OSX_ARCHITECTURES="$ANTS_MACOS_ARCHITECTURES"', line, "every build of the job is for both kinds of Mac")

    def test_the_license_texts_of_the_libraries_are_given_to_the_tool_by_the_jobs_that_have_no_package_manager(self):
        for system in ("windows", "macos"):
            packaging = [step for step in steps_of(self.jobs[system]) if "package_game.py package" in step.get("run", "")]
            self.assertEqual(len(packaging), 1, system)
            self.assertIn("--licenses", packaging[0]["run"], system)
        self.assertNotIn("--licenses", "\n".join(scripts_of(self.jobs["linux"])), "a distribution's libraries have their copyright files in the package that owns them")


if __name__ == "__main__":
    unittest.main()

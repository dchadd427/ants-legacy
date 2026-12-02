#!/usr/bin/env python3
"""Tests of the release workflow of the public repository (export/overlay/.github/workflows/release-packages.yml; in the exported tree .github/workflows/release-packages.yml;
docs/DOWNLOAD_AND_CLIENT.md). Run by ./run_tests.sh --fast and by the CI.

The workflow cannot run here (its first real run is a manual run in the public repository), so what is held is what a file can show: it runs only for a published release and by hand, no job but
the one that attaches the files can write, nothing of the event reaches a script as text, every action is first-party or pinned, every command of the tool in it is one that the tool accepts, and each
system's job makes, checks and hands on its download before the last job lists and attaches them.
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

with open(PATH, encoding="utf-8") as f:
    TEXT = f.read()

SYSTEMS = {"windows": "package-windows", "macos": "package-macos", "linux": "package-linux"}


def steps_of(job):
    return job.get("steps", [])


def scripts_of(job):
    return [step["run"] for step in steps_of(job) if "run" in step]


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
        self.assertEqual(set(inputs), {"tag", "attach"})
        self.assertTrue(inputs["tag"]["required"])
        self.assertEqual(inputs["attach"]["default"], False)                                # (a manual run attaches nothing unless asked)

    def test_the_token_is_read_only_everywhere_but_in_the_one_job_that_attaches_the_files_and_builds_nothing(self):
        self.assertEqual(self.doc["permissions"], {"contents": "read"})
        for name, job in self.jobs.items():
            if name == "release":
                self.assertEqual(job["permissions"], {"contents": "write", "actions": "read"})
                for script in scripts_of(job):
                    self.assertNotRegex(script, r"\b(cmake|ninja|make|msbuild|codesign|hdiutil)\b", "the job that can write builds nothing")
            else:
                self.assertNotIn("permissions", job, name)

    def test_no_secret_is_used_and_nothing_is_signed(self):
        self.assertNotRegex(TEXT, r"secrets\.")
        self.assertNotRegex(TEXT, r"(?i)\b(notariz|signtool|certificate|keychain|APPLE_|P12)\w*")
        self.assertEqual(sorted(set(re.findall(r"\$\{\{\s*(?:github\.token|secrets\.\w+)", TEXT))), ["${{ github.token"])

    def test_every_action_is_first_party_at_a_major_version_or_pinned_to_a_commit(self):
        names = re.findall(r"uses: (\S+)", TEXT)
        self.assertGreater(len(names), 8)
        for name in names:
            if name.startswith("actions/"):
                self.assertRegex(name, r"^actions/[a-z-]+@v\d+$", name)
            else:
                self.assertRegex(name, r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}$", name)

    def test_every_checkout_is_of_the_tag_and_keeps_no_credentials(self):
        checkouts = [step for job in self.jobs.values() for step in steps_of(job) if str(step.get("uses", "")).startswith("actions/checkout@")]
        self.assertGreaterEqual(len(checkouts), 5)
        for step in checkouts:
            self.assertEqual(step["with"]["persist-credentials"], False)
            self.assertIn("tag", step["with"]["ref"])

    def test_nothing_of_the_event_or_of_the_inputs_is_put_into_a_script(self):
        for name, job in self.jobs.items():
            for script in scripts_of(job):
                self.assertNotIn("${{", script, "%s: an expression inside a script (put it in `env`)" % name)

    def test_every_job_has_a_time_limit(self):
        for name, job in self.jobs.items():
            self.assertIn("timeout-minutes", job, name)

    def test_the_tag_must_be_a_version_and_the_source_at_the_tag_must_say_that_version(self):
        plan = self.jobs["plan"]
        text = "\n".join(scripts_of(plan))
        self.assertIn("v[0-9]+", text)
        self.assertRegex(text, r"VERSION")
        self.assertEqual(self.jobs["windows"]["needs"], "plan")
        self.assertEqual(self.jobs["release"]["needs"], ["plan", "windows", "macos", "linux"])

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
                    words = shlex.split(found.group(1).replace("dist/Ants-*", "dist/Ants-x"))
                    args = parser.parse_args(words)
                    seen.add(args.command)
        self.assertEqual(seen, {"package", "check", "manifest"})

    def test_the_last_job_lists_the_packages_checks_the_sums_and_attaches_the_files_of_a_release_or_of_a_manual_run_that_asks(self):
        job = self.jobs["release"]
        text = "\n".join(scripts_of(job))
        self.assertIn("package_game.py manifest", text)
        self.assertIn("sha256sum -c SHA256SUMS", text)
        attach = [step for step in steps_of(job) if "gh release upload" in step.get("run", "")]
        self.assertEqual(len(attach), 1)
        self.assertEqual(attach[0]["if"], "${{ github.event_name == 'release' || inputs.attach }}")
        for name in ("SHA256SUMS", "latest.json", "Ants-*.zip", "Ants-*.dmg", "Ants-*.tar.gz"):
            self.assertIn(name, attach[0]["run"])
        self.assertNotIn(".package.json", attach[0]["run"])                                   # (the files beside the downloads that the tool reads are not part of the release)

    def test_the_windows_program_has_the_c_runtime_linked_in_unless_that_does_not_link(self):
        script = "\n".join(scripts_of(self.jobs["windows"]))
        self.assertIn("-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded", script)
        self.assertIn("::warning::", script)                                                  # (the fallback to the DLL runtime says so)

    def test_the_macos_program_and_its_libraries_are_built_for_both_kinds_of_mac_for_one_version_of_macos(self):
        job = self.jobs["macos"]
        self.assertEqual(job["env"]["ANTS_MACOS_ARCHITECTURES"], "arm64;x86_64")
        self.assertRegex(job["env"]["MACOSX_DEPLOYMENT_TARGET"], r"^\d+\.\d+$")
        text = "\n".join(scripts_of(job))
        self.assertEqual(text.count('-DCMAKE_OSX_ARCHITECTURES="$ANTS_MACOS_ARCHITECTURES"'), 3)    # (SDL2, SDL2_ttf and the game)
        self.assertIn("5f5993c530f084535c65a6879e9b26ad441169b3e25d789d83287040a9ca5165", text)   # (the pinned SDL2 source, checked by hash as the CI does)


if __name__ == "__main__":
    unittest.main()

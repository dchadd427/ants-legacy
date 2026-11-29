#!/usr/bin/env python3
"""The decision of tools/ci_light.sh for the pages and files that only the working repository has (tests/scripts/test_ci_light.py holds the script itself, on made-up paths, and runs in both trees).

What is held here:
  - the files of the light kinds that a program of the jobs a light pull request skips reads are listed in tools/ci_light_private.sh, and each is full (NATIVE_READS says who reads it); a scan of the
    sources (C++, the shell suites, the node checks and the page harness) finds a read that is not listed;
  - the pages that no skipped job reads stay light, and the files of the game server, the hub, the images and the stack are full;
  - what the public workflow (the five platforms, export/overlay/.github/workflows/ci.yml) runs for each kind of change (the jobs that a light answer skips).
"""
import os
import re
import shutil
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_ci_light as base  # noqa: E402  (the repositories of a test, and the made-up paths)
try:
    import yaml
except ImportError:                                                                        # (macOS runners have no PyYAML: the table of the script alone is checked there)
    yaml = None

REPO = base.REPO
SCRIPT = base.SCRIPT

LIGHT = ["tests/data/home_chat_mutants.json", "tests/scripts/test_web_home_chat.py", "tests/scripts/web_home_chat_check.js", "tests/scripts/web_home_screen_check.js", "tests/scripts/test_web_lobby_net.py",
         "web/home/chat.js", "web/home/home.css", "web/home/games.css", "web/front/lobby_chat.css", "web/front/preview_notes.txt", "web/matches.html", "web/history_page.js"]
# Of the light kinds and nevertheless full, with who reads them (the jobs that a light pull request skips: ctest on all three systems, and the script suites of the macOS job). The scan in
# TheSkippedJobsReadNoLightFile finds the reads in the sources; this table is what it compares them with, and each file here must be full in tools/ci_light_private.sh.
RULES_JS, LOBBY_NET_JS = "web/front/lobby_rules.js", "web/front/lobby_net.js"
NATIVE_READS = {
    RULES_JS: "test_ants_server.sh (a grep, and the page harness)",
    "web/front/preview_tiny.png": "ctest: test_map_list (the six original maps: tiny, small, medium, gauntlet, treasure, islands)",
    "web/front/preview_islands.png": "ctest: test_map_list",
    "web/lobby.html": "test_ants_server.sh (a grep, web_fill_check.js, the page harness)",
    "web/shell.html": "test_ants_server.sh (a grep, web_fill_check.js)",
    "web/shapes.js": "test_ants_server.sh: web_lobby_server_check.js",
    "web/rejoin_key.js": "test_ants_server.sh: the page harness (web_name_check.js and the lobby checks load it as the page does)",
    LOBBY_NET_JS: "test_ants_server.sh: web_lobby_server_check.js, web_lobby_handoff_check.js, the page harness",
    "web/front/player_name.js": "test_ants_server.sh: the page harness",
    "web/front/name_letters.js": "test_ants_server.sh: the page harness (the letters of a name, which the codec and the person read)",
    "web/front/lobby_chat.js": "test_ants_server.sh: the page harness",
    "web/front/rematch.js": "test_ants_server.sh: the page harness",
    "web/front/game_modes.js": "test_ants_server.sh: the page harness",
    "web/front/game_type.js": "test_ants_server.sh: the page harness",
    "web/front/room_fog.js": "test_ants_server.sh: the page harness",
    "web/front/room_sheet.js": "test_ants_server.sh: the page harness",
    "web/front/seat_menu.js": "test_ants_server.sh: the page harness",
    "web/front/map_picker.js": "test_ants_server.sh: the page harness (the checks that ask for the picker)",
    "web/home/home.js": "test_ants_server.sh: the page harness",
    "web/home/games.js": "test_ants_server.sh: the page harness (the Games list)",
    "web/home/alerts.js": "test_ants_server.sh: the page harness (the alerts sheet and the join alert)",
    "web/alert_core.js": "test_ants_server.sh: the page harness (the switches and the tab alert that the page loads)",
    "tests/scripts/web_fill_check.js": "test_ants_server.sh",
    "tests/scripts/web_lobby_server_check.js": "test_ants_server.sh",
    "tests/scripts/web_lobby_handoff_check.js": "test_ants_server.sh",
    "tests/scripts/web_lobby_four_colors_check.js": "test_ants_server.sh",
    "tests/scripts/web_home_games_rig.js": "test_ants_server.sh: web_lobby_four_colors_check.js",
    "tests/scripts/web_page_harness.js": "test_ants_server.sh: web_lobby_server_check.js",
}
FULL = ["hub/server.py", "Dockerfile", "Dockerfile.server", "Dockerfile.hub", "docker/nginx.conf", "docker-compose.stack.yml", "third_party/sqlite/x.c", "tests/scripts/test_hub_login.py",
        "tests/scripts/test_ants_server.sh", "tests/scripts/fake_hub.js", "tests/data/game_menu_match.json"] + sorted(NATIVE_READS)

SKIPPED_WHEN_LIGHT = ["macos_tests", "windows_tests"]
# The kinds of change that name the working repository's files (base.CHANGE_TYPES has the others): the files of a typical pull request of that kind, and the answer of the script.
CHANGE_TYPES = base.CHANGE_TYPES + [
    ("a page that the macOS script suite reads", ["web/lobby.html"], False),
    ("the hub only", ["hub/server.py", "Dockerfile.hub"], False),
    ("python tests only (not page tests)", ["tests/scripts/test_hub_login.py"], False),
    ("nginx and compose files only", ["docker/nginx.conf", "docker-compose.stack.yml"], False),
    ("web pages only", ["web/home/chat.css", "web/home/chat.js", "web/front/mapmaker_app.js"], True),
    ("page tests and their mutant lists only", ["tests/scripts/test_web_home_chat.py", "tests/data/home_chat_mutants.json"], True),
]


@unittest.skipUnless(shutil.which("bash") and shutil.which("git"), "bash and git are needed")
class ThePagesAndFilesOfTheSite(base.Rig, unittest.TestCase):
    def test_the_pages_that_no_skipped_job_reads_are_light_together(self):
        head = self.pull_request({path: "pr change of %s\n" % path for path in LIGHT})
        light, out, _ = self.decide(head)
        self.assertTrue(light, out)
        self.assertEqual(self.classes(out), {path: "light" for path in LIGHT})

    def test_the_files_of_the_services_the_images_and_the_stack_are_full(self):
        head = self.pull_request({path: "pr change of %s\n" % path for path in FULL})
        light, out, _ = self.decide(head)
        self.assertFalse(light)
        self.assertEqual(self.classes(out), {path: "FULL" for path in FULL}, out)
        for path in ("tests/scripts/test_hub_login.py", "Dockerfile"):
            light, out, _ = self.decide(self.pull_request({path: "x\n"}))
            self.assertFalse(light, path)
            self.assertEqual(self.classes(out), {path: "FULL"}, out)

    def test_a_page_that_the_skipped_jobs_read_makes_a_pull_request_full_whatever_else_it_changes(self):
        for path, readers in sorted(NATIVE_READS.items()):
            with self.subTest(path):
                light, out, _ = self.decide(self.pull_request({"docs/a.md": "b\n", "README.md": "y\n", path: "changed\n"}))
                self.assertFalse(light, "%s is read by %s, and a light pull request skips those jobs:\n%s" % (path, readers, out))
                self.assertEqual(self.classes(out), {"docs/a.md": "light", "README.md": "light", path: "FULL"}, out)
        light, out, _ = self.decide(self.pull_request({"web/home/chat.js": "b\n", "web/front/preview_new.txt": "y\n", "web/matches.html": "z\n"}))
        self.assertTrue(light, "the pages that no skipped job reads stay light:\n" + out)

    def test_the_script_answers_each_kind_of_change(self):
        for name, files, light in CHANGE_TYPES:
            with self.subTest(name):
                got, out, _ = self.decide(self.pull_request({path: "changed\n" for path in files}))
                self.assertEqual(got, light, name + "\n" + out)
                # the same change in a pull request into main is full, whatever it changes
                got, out, _ = self.decide(self.pull_request({path: "changed\n" for path in files}), BASE_REF="main")
                self.assertFalse(got, "into main: " + name + "\n" + out)

    @unittest.skipUnless(yaml, "PyYAML is needed")
    def test_the_jobs_that_run_for_each_kind_of_change(self):
        sys.path.insert(0, HERE)
        import ci_workflow as workflow
        doc = workflow.Workflow(os.path.join(REPO, "export", "overlay", ".github", "workflows", "ci.yml")).doc                  # (the public workflow: the five platforms, which is where the light answer skips jobs)
        every = list(doc["jobs"])
        for name, files, light in CHANGE_TYPES:
            with self.subTest(name):
                got, out, _ = self.decide(self.pull_request({path: "changed\n" for path in files}))
                running = [job for job in every if workflow.job_runs(doc, job, "true" if got else "false", "success")]
                skipped = sorted(set(every) - set(running))
                self.assertEqual(skipped, sorted(SKIPPED_WHEN_LIGHT) if light else [], name)
                # the required names are all reported (by the small jobs, which run for every kind of change)
                for job in ("changes", "linux", "macos", "windows_2022", "windows_2026", "web", "linux_tests", "web_build"):
                    self.assertIn(job, running, name)
                self.assertEqual("macos_tests" in running, not light, name)
                self.assertEqual("windows_tests" in running, not light, name)
                # into main every job runs, whatever the change is
                got, out, _ = self.decide(self.pull_request({path: "changed\n" for path in files}), BASE_REF="main")
                self.assertEqual([job for job in every if not workflow.job_runs(doc, job, "true" if got else "false", "success")], [], "into main: " + name)

LITERAL = re.compile(r'"((?:[^"\\]|\\.)*)"')
# the files of the light kinds (web/, docs/, the two top documents, the lists of mutants, the page tests), as a literal of C++ or a path of a script
LIGHT_KIND = re.compile(r"^/?(web|docs)(/|$)|^/?(CHANGELOG|README)\.md$|^/?tests/data/[^/]*_mutants\.json$|^/?tests/scripts/(test_web_|web_)")
BASES = ("ANTS_SOURCE_DIR", "TEST_DATA_DIR", "ORIGINAL_ASSETS_DIR", "source_dir()")      # (what a test of C++ finds the checkout with: tests/common/ants_test_paths.hpp)
# The C++ that reads a file of a light kind: (the source, the literals of the line after the base folder) -> a file to try the decision on
CPP_READS = {
    ("tests/test_server/test_map_list.cpp", "web|front|preview_|.png"): "web/front/preview_tiny.png",
}


def code_of_cpp(line):
    """the line of C++ without its // comment (a // inside a string is none)"""
    in_string, i = False, 0
    while i < len(line):
        c = line[i]
        if in_string:
            if c == "\\":
                i += 1
            elif c == '"':
                in_string = False
        elif c == '"':
            in_string = True
        elif line.startswith("//", i):
            return line[:i]
        i += 1
    return line


def harness_reads(text):
    """The files of web/ that the page harness loads, by its own calls: loadFront('x.js') is web/front/x.js; loadFile('x.js') is a script at the root of web/ (the seat-key reader, and any
    root-level script that a later page adds), loadFile('front/x.js') and loadFile('home/x.js') are the scripts of those folders."""
    found = {"web/front/" + n for n in re.findall(r"loadFront\('([a-z_]+\.js)'", text)}
    found |= {"web/" + n for n in re.findall(r"loadFile\('((?:(?:home|front)/)?[a-z_]+\.js)'", text)}
    found |= {"web/" + n for n in re.findall(r"'(home/[a-z_]+\.js)'", text)}
    return found


def cpp_reads():
    """{(source, literals): line} for every line of C++ in src/, include/, tests/ and tools/ that names a file of a light kind: after the folder of the checkout (ANTS_SOURCE_DIR and the like), or as a
    literal that begins with web/ or docs/. A path that is built over several lines, or by a function, is not found: the review of a test that reads a page must look for it."""
    found = {}
    for folder in ("src", "include", "tests", "tools"):
        for base, _, names in os.walk(os.path.join(REPO, folder)):
            for name in names:
                if not name.endswith((".cpp", ".hpp", ".h", ".inc")):
                    continue
                path = os.path.join(base, name)
                with open(path, encoding="utf-8", errors="replace") as f:
                    for number, line in enumerate(f, 1):
                        code = code_of_cpp(line)
                        starts = [code.index(b) for b in BASES if b in code]
                        after = LITERAL.findall(code[min(starts):]) if starts else []
                        if after and LIGHT_KIND.match(after[0]):
                            found[(os.path.relpath(path, REPO).replace(os.sep, "/"), "|".join(after))] = number
                        elif not starts:
                            for literal in LITERAL.findall(code):
                                if re.match(r"^/?(web|docs)/\S|^/?(CHANGELOG|README)\.md$", literal):
                                    found[(os.path.relpath(path, REPO).replace(os.sep, "/"), "(no folder) " + literal)] = number
    return found



class TheSkippedJobsReadNoLightFile(unittest.TestCase):
    """A light pull request skips the macOS job and the Windows jobs. What these build and run: the game, the server and the test programs, ctest (all of it, on all three systems), the tool
    self-tests, the E2E runner and, on macOS, the two script suites (tests/scripts/test_start_game.sh, test_ants_server.sh with the node checks it runs). The files of the light kinds that any of
    these reads are full in tools/ci_light.sh (NATIVE_READS at the top says which, and by whom); these tests find the reads in the sources, so that a test that starts to read another page fails
    here until the file is in that list. (The python tests that macOS runs read pages and documents too, as its document, version and spec checks do; Linux runs the same ones.)"""

    def test_the_c_plus_plus_of_ctest_the_tools_and_the_e2e_runner_read_these_pages_and_no_others(self):
        found = cpp_reads()
        self.assertEqual(sorted(found), sorted(CPP_READS), "a C++ source names a file of web/ or docs/ (or the like) that is not listed: make the file full in tools/ci_light_private.sh, "
                         "add it to NATIVE_READS and CPP_READS in this test, and say so in docs/WORKFLOW.md")
        for (source, _), representative in CPP_READS.items():
            self.assertIn(representative, NATIVE_READS, source)

    def test_a_root_level_script_that_the_harness_loads_is_found_without_a_new_pattern(self):
        """The scan finds the root-level scripts that a later page adds (a bar, a strip) by the harness's own call, so that a script of the page that no list names fails the test above
        and stays full (ci_light.sh: an unknown path is full) instead of being light while the macOS suite reads it."""
        sample = "win.AntsRejoinKey = loadFile('rejoin_key.js', scope).AntsRejoinKey;\nwin.AntsGameBar = loadFile('game_bar.js', scope).AntsGameBar;\nloadFile('home/home.js', scope);\nloadFile('front/x.js', scope);\nloadFront('y.js', scope);"
        self.assertEqual(sorted(harness_reads(sample)), ["web/front/x.js", "web/front/y.js", "web/game_bar.js", "web/home/home.js", "web/rejoin_key.js"])
        self.assertNotIn("web/game_bar.js", NATIVE_READS)                    # (so the test above would fail on a harness that loads it, until the file is listed and made full)

    def test_the_shell_suites_the_node_checks_and_the_page_harness_read_these_files_and_no_others(self):
        found = set()
        shell = re.compile(r'(?:\$ROOT|\$\{ROOT\})/((?:web|docs)/[A-Za-z0-9_./*-]+|CHANGELOG\.md|README\.md|tests/data/[a-z_]+_mutants\.json|tests/scripts/(?:test_web_|web_)[A-Za-z0-9_.]+)')
        for name in ("test_ants_server.sh", "test_start_game.sh", "e2e_deadlines.sh"):
            with open(os.path.join(HERE, name), encoding="utf-8") as f:
                for line in f:
                    if not line.lstrip().startswith("#"):
                        found |= set(shell.findall(line))
        with open(os.path.join(HERE, "web_page_harness.js"), encoding="utf-8") as f:
            harness = f.read()
        found |= harness_reads(harness)
        for name in ("web_lobby_server_check.js", "web_lobby_handoff_check.js", "web_fill_check.js", "web_lobby_four_colors_check.js"):         # (the node checks that the script suite runs, and what they load)
            with open(os.path.join(HERE, name), encoding="utf-8") as f:
                text = f.read()
            found |= {"web/" + n for n in re.findall(r"path\.join\(webDir, '([^']+)'\)", text)}
            found |= {"tests/scripts/" + n for n in re.findall(r"require\('\./(web_[a-z_]+\.js)'\)", text)}
        self.assertEqual(sorted(found), sorted(k for k in NATIVE_READS if not k.startswith("web/front/preview_")),
                         "a script of the macOS job (or the page harness that it runs) reads a file of a light kind that is not listed, or a listed one is not read any more: tools/ci_light.sh, NATIVE_READS here")

    def test_every_listed_file_is_of_a_light_kind_and_says_who_reads_it(self):
        self.assertGreater(len(NATIVE_READS), 15)
        for path, readers in NATIVE_READS.items():
            self.assertTrue(LIGHT_KIND.match(path), "%s is not of a light kind: it needs no entry" % path)
            self.assertTrue(readers)
        for path in NATIVE_READS:                                    # (the decision itself is tried on each of them in Decision)
            self.assertTrue(os.path.exists(os.path.join(REPO, path)), "%s is listed and not in the repository any more" % path)



if __name__ == "__main__":
    unittest.main()

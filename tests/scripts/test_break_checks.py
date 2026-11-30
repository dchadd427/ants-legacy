#!/usr/bin/env python3
"""The map of the classes that break the code on purpose (tests/scripts/break_checks.py, which CI uses to leave out the ones whose files did not change: tests/scripts/run_python_tests.py
--breaks-since), run by ./run_tests.sh --fast and by the CI.

Held: every such class is in the map and the map names only such classes, every pattern of it matches a file of the repository, every file that a class can be seen to read is in its entry and a change of it
runs the class (its own test file, the files that it copies, its lists of mutants and the files that they change and run, what its checks and modules load), it fails safe (an unmapped class, no
base, a base that git does not know, no merge base, an empty or failed diff, a change of what chooses and runs the checks or of the pinned image of the machine that they run on), a plain ./run_tests.sh runs every class, and a tree without the map too.

Nothing here is public: the exported tree has neither the map nor this test.
"""
import ast
import contextlib
import importlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
import break_checks as bc  # noqa: E402
import mutant_specs  # noqa: E402
import run_python_tests as rpt  # noqa: E402


def tracked():
    out = subprocess.run(["git", "-C", REPO, "ls-files", "-z"], capture_output=True, text=True, errors="surrogateescape").stdout
    files = [p for p in out.split("\0") if p]
    if not files:                                                                          # (a copy of the tree without git: walk it)
        files = [os.path.relpath(os.path.join(d, f), REPO).replace(os.sep, "/") for d, _, names in os.walk(REPO) for f in names]
    return files


def break_classes():
    """every group of the real tests that run_python_tests would run and that breaks the code on purpose, once each: `module.Class`"""
    work = rpt.units(HERE, "tests.scripts")
    return sorted(set(rpt.base_of(label) for label, _ in work if bc.is_break_check(label)))


def repo_file(path):
    """the path relative to the repository when `path` names a file of it, else None"""
    if not path or "\n" in path or len(path) > 300:
        return None
    full = path if os.path.isabs(path) else os.path.join(REPO, path)
    full = os.path.normpath(full)
    if full.startswith(REPO + os.sep) and os.path.isfile(full):
        return os.path.relpath(full, REPO).replace(os.sep, "/")
    return None


def loaded_by(rel):
    """what a check script or a python module of the tests loads: the files that `require` names (relative, or from __dirname), and the modules of tests/scripts and tools that a python file imports"""
    with open(os.path.join(REPO, rel), encoding="utf-8") as f:
        text = f.read()
    found = []
    folder = os.path.dirname(rel)
    if rel.endswith(".js") and rel.startswith("tests/"):
        for name in re.findall(r"require\(\s*'(\.\.?/[^']+)'\s*\)", text):
            found.append(os.path.join(folder, name))
        for arguments in re.findall(r"(?:resolve|join)\(\s*__dirname\s*,([^()]*)\)", text):
            parts = re.findall(r"'([^']*)'", arguments)
            if parts:
                found.append(os.path.join(folder, *parts))
    if rel.endswith(".py"):
        for node in ast.walk(ast.parse(text)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) and node.module and not node.level else []
            for name in names:
                found += ["tests/scripts/%s.py" % name, "tools/%s.py" % name]
    return [p for p in (repo_file(f) for f in found) if p]


def spec_inputs(rel):
    """the files that the mutants of a list change and run (those that a python class can run: a node or a python command, no build)"""
    spec = mutant_specs.load(os.path.join(REPO, rel))
    other = mutant_specs.second_half(os.path.join(REPO, rel))
    found = [rel] + ([os.path.relpath(other, REPO)] if other else [])
    mutants = list(spec.get("mutants", [])) + ([spec["baseline"]] if isinstance(spec.get("baseline"), dict) else [])
    for m in mutants:
        command = m.get("test", "")
        if "build" in m or "./build" in command or not re.search(r"\b(node|python3)\b", command):
            continue
        found += [p for p in (repo_file(w) for w in [m.get("file", "")] + command.split()) if p]
    return found


def inputs_of(label):
    """the files that can be seen to be read by a class `module.Class`"""
    module_name, class_name = label.split(".")
    rel = "tests/scripts/%s.py" % module_name
    with open(os.path.join(REPO, rel), encoding="utf-8") as f:
        source = f.read()
    tree = ast.parse(source)
    classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
    functions = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    module = importlib.import_module(module_name)
    nodes, todo = [], [class_name]
    while todo:                                                                            # (the class and its bases of the same file)
        node = classes[todo.pop()]
        nodes.append(node)
        todo += [b.id for b in node.bases if isinstance(b, ast.Name) and b.id in classes]
    names, queue = set(), list(nodes)
    while queue:                                                                           # (what they use, and what the functions of the file that they call use)
        for sub in ast.walk(queue.pop()):
            if isinstance(sub, ast.Name) and sub.id not in names:
                names.add(sub.id)
                if sub.id in functions:
                    queue.append(functions[sub.id])
                    nodes.append(functions[sub.id])
    found = [rel] + loaded_by(rel)
    for name in names:
        value = getattr(module, name, None)
        for item in value if isinstance(value, (list, tuple)) else [value]:
            if isinstance(item, str):
                found.append(repo_file(item) if os.path.isabs(item) else None)
    cls = getattr(module, class_name)
    found += [repo_file(f) for f in getattr(cls, "FILES", ())]
    if getattr(cls, "SPEC", None):
        found.append(repo_file("tests/data/" + cls.SPEC))
    for node in nodes:
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                if re.fullmatch(r"[\w.-]+_mutants\.json", sub.value):
                    found.append(repo_file("tests/data/" + sub.value))
                elif "/" in sub.value:
                    found.append(repo_file(sub.value))
            if isinstance(sub, ast.Call):
                parts = [a.value for a in sub.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                if len(parts) > 1:
                    found.append(repo_file(os.path.join(*parts)))
    found = set(p for p in found if p)
    todo = list(found)
    while todo:                                                                            # (what the check scripts and the modules load, and what the lists of mutants change and run)
        path = todo.pop()
        more = loaded_by(path) if path.endswith((".js", ".py")) and path.startswith(("tests/", "tools/")) else []
        if path.startswith("tests/data/") and path.endswith("_mutants.json"):
            more += spec_inputs(path)
        for p in more:
            if p not in found:
                found.add(p)
                todo.append(p)
    return sorted(found)


class TheMap(unittest.TestCase):
    def test_every_class_that_breaks_the_code_on_purpose_is_in_the_map_and_the_map_has_no_other(self):
        classes = break_classes()
        self.assertGreater(len(classes), 45)
        self.assertEqual(sorted(bc.MAP), classes, "a class that is new, renamed or gone: give it its files in MAP of tests/scripts/break_checks.py (an unmapped class runs every time)")
        self.assertTrue(all(bc.is_break_check(label) for label in bc.MAP))
        for label in ("test_web_home_chat.TheChecksAreNotVacuous[2/4]", "test_web_shapes.TheMutantsOfTheTable", "test_web_local_time.TheMutantsAreNoticed", "test_web_lobby.TheCheckIsNotVacuous"):
            self.assertTrue(bc.is_break_check(label), label)
        for label in ("test_web_home_chat.TheCodeRuns", "test_export_split_mutants.TheSplit", "test_mutant_specs.EverySpecStillApplies", "test_ci_workflow.TheChecksCanFail", "test_mutate_tool"):
            self.assertFalse(bc.is_break_check(label), label)

    def test_every_pattern_of_the_map_matches_a_file_of_the_repository(self):
        files = tracked()
        self.assertGreater(len(files), 1000)
        patterns = sorted(set(p for entry in bc.MAP.values() for p in entry) | set(bc.MACHINERY))
        self.assertEqual([p for p in patterns if not any(bc.matches(p, f) for f in files)], [], "a pattern of the map that names nothing: a file was moved or removed")

    def test_every_file_that_a_class_can_be_seen_to_read_is_in_its_entry_and_a_change_of_it_runs_the_class(self):
        total = 0
        for label in sorted(bc.MAP):
            with self.subTest(label):
                inputs = inputs_of(label)
                self.assertIn("tests/scripts/%s.py" % label.split(".")[0], inputs)
                self.assertGreaterEqual(len(inputs), 2, "the derivation found nothing of the class")
                missing = [p for p in inputs if not bc.has_to_run(label, [p])]
                self.assertEqual(missing, [], "a change of these files would not run %s" % label)
                total += len(inputs)
        self.assertGreater(total, 500)

    def test_the_derivation_sees_the_copies_the_lists_of_mutants_and_what_the_checks_load(self):
        games = inputs_of("test_web_home_games.TheChecksAreNotVacuous")
        for path in ("web/home/games.js", "web/lobby.html", "tests/data/home_games_mutants.json", "tests/scripts/web_home_games_check.js", "tests/scripts/web_page_harness.js", "Community-Maps/previews.json"):
            self.assertIn(path, games)
        self.assertIn("tests/data/game_menu_server_mutants.json", inputs_of("test_web_game_menu.TheMutants"))
        self.assertIn("tests/data/ready_up_mutants.json", inputs_of("test_web_lobby_net.TheReadyChecksAreNotVacuous"))
        self.assertIn("web/shapes.js", inputs_of("test_web_shapes.TheMutantsOfThePicker"))
        self.assertIn("web/front/name_letters.js", inputs_of("test_web_edge.TheMouseSettingMutants"))                  # (loaded by the check: require from __dirname)

    def test_a_change_of_a_page_runs_the_classes_that_read_it_and_not_the_others_and_a_change_of_c_plus_plus_runs_none(self):
        def ran(*changed):
            return sorted(label for label in bc.MAP if bc.has_to_run(label, changed))
        self.assertEqual(ran("src/ants_sim/simulation.cpp"), ["test_web_shapes.TheMutantsOfTheTable"])
        self.assertEqual(ran("docs/TESTING.md", "tests/test_sim/test_commands.cpp", "hub/server.py"), sorted(ran("hub/server.py")))
        self.assertEqual(ran("docs/TESTING.md", "tests/test_sim/test_commands.cpp"), [])
        wake = ran("web/wake_lock.js")
        self.assertIn("test_web_wake_lock.TheChecksAreNotVacuous", wake)
        for other in ("test_web_home_height.TheChecksAreNotVacuous", "test_bot_names.TheMutants", "test_web_likes.TheChecksAreNotVacuous", "test_web_seam.TheChecksAreNotVacuous"):
            self.assertNotIn(other, wake)
        self.assertIn("test_web_wake_lock.TheChecksAreNotVacuous", ran("tests/data/wake_lock_mutants.json"))
        self.assertIn("test_web_game_bar.TheMutants", ran("tests/data/game_bar_server_mutants.json"))


class ItFailsSafe(unittest.TestCase):
    def test_a_class_that_is_not_in_the_map_runs_and_so_does_every_class_when_what_chooses_them_changed(self):
        self.assertTrue(bc.has_to_run("test_web_something_new.TheChecksAreNotVacuous", []))
        self.assertTrue(bc.has_to_run("test_web_something_new.TheMutants[1/2]", ["README.md"]))
        for path in (".github/workflows/ci.yml", ".github/workflows/quick.yml", "tests/scripts/break_checks.py", "tests/scripts/run_python_tests.py", "tests/scripts/costs_private.py",
                     "tests/scripts/mutant_shard.py", "tests/scripts/mutant_specs.py", "tests/scripts/private_files.py",
                     "tools/private/runner/Dockerfile"):                                    # (another machine: every class could come out otherwise on it)
            with self.subTest(path):
                self.assertEqual([l for l in bc.MAP if not bc.has_to_run(l, [path])], [], path)
        work = [("test_web_something_new.TheChecksAreNotVacuous", "x"), ("test_a.Plain", "y")]
        with mock.patch.object(bc, "changed_since", return_value=(["README.md"], None)):
            self.assertEqual(bc.choose(work, "BASE")[0], work)

    @unittest.skipUnless(shutil.which("git"), "git is needed")
    def test_without_a_base_that_git_can_compare_with_every_class_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            def git(*args):
                env = dict(os.environ, GIT_AUTHOR_NAME="a", GIT_AUTHOR_EMAIL="a@invalid", GIT_COMMITTER_NAME="a", GIT_COMMITTER_EMAIL="a@invalid", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
                return subprocess.run(["git", "-C", tmp, *args], capture_output=True, text=True, check=True, env=env).stdout.strip()

            def write(name, text):
                os.makedirs(os.path.dirname(os.path.join(tmp, name)), exist_ok=True)
                with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                    f.write(text)

            def commit(message):
                git("add", "-A")
                git("commit", "-q", "-m", message)
                return git("rev-parse", "HEAD")

            git("init", "-q", "-b", "main")
            write("web/wake_lock.js", "1\n")
            base = commit("base")
            git("checkout", "-q", "-b", "other")
            write("README.md", "x\n")
            commit("a change on the branch")
            self.assertEqual(bc.changed_since(base, tmp), (["README.md"], None))
            git("checkout", "-q", "main")                                                   # (main moves on: what changed on it after the branch point is not the branch's change)
            write("web/other.js", "2\n")
            moved = commit("main moves")
            git("checkout", "-q", "other")
            self.assertEqual(bc.changed_since(moved, tmp), (["README.md"], None))
            write("web/wake_lock.js", "3\n")                                                # (what is not committed counts too, and a file that git does not track yet)
            write("web/new.js", "4\n")
            self.assertEqual(bc.changed_since(moved, tmp), (["README.md", "web/new.js", "web/wake_lock.js"], None))
            git("checkout", "-q", "--", "web/wake_lock.js")
            os.remove(os.path.join(tmp, "web", "new.js"))
            git("checkout", "-q", "--orphan", "alone")
            commit("no history in common")
            for what, base_given in (("no base", ""), ("no base at all", None), ("a base that git does not know", "0" * 40), ("a base that is no commit", "nothing-like-this"),
                                     ("no merge base", base), ("an empty diff", "HEAD")):
                with self.subTest(what):
                    changed, why = bc.changed_since(base_given, tmp)
                    self.assertIsNone(changed, what)
                    self.assertTrue(why)
                    work = [(label, "x") for label in sorted(bc.MAP)] + [("test_a.Plain", "y")]
                    kept, said = bc.choose(work, base_given, tmp)
                    self.assertEqual(kept, work, what)
                    self.assertIn("all of them run", said[0])
            self.assertIsNone(bc.changed_since(base, os.path.join(tmp, "not-there"))[0])


class TheRunnerAndTheTable(unittest.TestCase):
    def listing(self, *args, changed=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            if changed is None:
                self.assertEqual(rpt.main(["run_python_tests.py", "--list", *args]), 0)
            else:
                with mock.patch.object(bc, "changed_since", return_value=(changed, None)):
                    self.assertEqual(rpt.main(["run_python_tests.py", "--list", *args]), 0)
        return [line.split("\t")[0] for line in out.getvalue().splitlines()], err.getvalue()

    def test_the_runner_leaves_out_the_unchanged_ones_only_and_says_which(self):
        everything, _ = self.listing()
        kept, said = self.listing("--breaks-since", "BASE", changed=["docs/TESTING.md"])
        self.assertEqual(kept, [g for g in everything if not bc.is_break_check(g)], "the other tests run, all of them")
        self.assertIn("test_web_home_games.TheChecksAreNotVacuous", said)
        kept, _ = self.listing("--breaks-since", "BASE", changed=["web/wake_lock.js"])
        self.assertIn("test_web_wake_lock.TheChecksAreNotVacuous", kept)
        self.assertNotIn("test_web_likes.TheChecksAreNotVacuous", kept)
        self.assertEqual(self.listing("--breaks-since", "")[0], everything, "a run by hand has no base: everything")

    def test_a_tree_without_the_map_runs_every_class(self):
        with mock.patch.dict(sys.modules, {"break_checks": None}):
            kept, said = self.listing("--breaks-since", "BASE")
        self.assertEqual(kept, self.listing()[0])
        self.assertIn("all of them run", said)

    @unittest.skipUnless(shutil.which("bash"), "bash is needed")
    def test_run_tests_hands_the_base_of_ci_to_the_python_tests_and_a_plain_run_runs_them_all(self):
        """The command of suite 5.2 of the table, run with a stand-in python3 that prints its arguments: without ANTS_BREAKS_SINCE (a run on a person's machine) there is no option."""
        with open(os.path.join(REPO, "run_tests.sh"), encoding="utf-8") as f:
            line = next(l for l in f if re.match(r'^\s*suite "5\.2"', l))
        command = next(w for w in __import__("shlex").split(line.strip()) if "run_python_tests.py" in w and "--" not in w.split()[0])
        with tempfile.TemporaryDirectory() as tmp:
            stand_in = os.path.join(tmp, "python3")
            with open(stand_in, "w", encoding="utf-8") as f:
                f.write('#!/bin/sh\nfor a in "$@"; do printf "[%s]" "$a"; done\n')
            os.chmod(stand_in, 0o755)
            env = {k: v for k, v in os.environ.items() if k != "ANTS_BREAKS_SINCE"}
            env["PATH"] = tmp + os.pathsep + env["PATH"]
            for given, expected in ((None, "[tests/scripts/run_python_tests.py]"), ("", "[tests/scripts/run_python_tests.py][--breaks-since=]"),
                                    ("0123abc", "[tests/scripts/run_python_tests.py][--breaks-since=0123abc]")):
                done = subprocess.run(["bash", "-eo", "pipefail", "-c", 'eval "$1"', "x", command], capture_output=True, text=True, env=dict(env) if given is None else dict(env, ANTS_BREAKS_SINCE=given))
                self.assertEqual((done.returncode, done.stdout), (0, expected), repr(given))


if __name__ == "__main__":
    unittest.main()

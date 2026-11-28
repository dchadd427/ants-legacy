#!/usr/bin/env python3
"""tools/ci_light.sh, which decides in the first job of the CI whether a pull request needs all of CI or only the light checks (run by ./run_tests.sh --fast and by the CI).

It is run on real git repositories made here (a base commit, a pull request's commits, a base that moved on), made with git's plumbing and no working tree, so that a file system that folds
the case of names (macOS, Windows) cannot make `Web/a.js` and `web/a.js` one file: the decision, the file list it prints, the line it appends to GITHUB_OUTPUT.
The rules are the ones that docs/WORKFLOW.md states; what these tests hold:
  - every changed file must be a page, a document, a list of mutants or a page test for `light`; one other file makes it `full`, whatever else changes with it, and an unknown path is full;
  - of those kinds, the files that the jobs a light pull request skips read or run are full: a tree names them in tools/ci_light_private.sh (a tree whose skipped jobs read none has no such file),
    and the script asks that file first (a made-up one here; the working repository's own list is held by a test of its own, with a scan of the sources for a read that is not listed);
  - what is compared is the pull request's own change (against the MERGE BASE: a base that moved on, with a change of its own, does not make the pull request full), a renamed file counts under
    both names (a source file renamed into docs/ is full), a deleted file counts;
  - the change is compared with the pull request's OWN base only (the base commit that the run is given), not with main: a pull request against a branch that holds code which main lacks is judged
    by what it adds to that branch; the workflow runs again when a pull request is edited (a new base branch is an edit), and the run then has the new base commit;
  - a table of change types (documents, pages, python tests, C++ sources, CMake, the workflow and the tools) gives the answer for each;
  - anything that is not a pull request with two full commit ids and at least one changed file is full, and the script never fails (a failing git is full);
  - the log cannot be made to carry a workflow command (a path is printed quoted, after a word), and the commit ids are only taken from the environment.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
SCRIPT = os.path.join(REPO, "tools", "ci_light.sh")
GIT_ENV = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.org", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.org")

LIGHT = ["web/index.js", "web/front/x.css", "web/a/b/c/d.html", "docs/WORKFLOW.md", "docs/legacy/x.c", "docs/img/p.png", "CHANGELOG.md", "README.md", "tests/data/x_mutants.json",
         "tests/data/y_mutants.json", "tests/scripts/test_web_x.py", "tests/scripts/test_web_aspect.sh", "tests/scripts/web_x_check.js", "tests/scripts/web_routes_check.py",
         "web/front/mapmaker_app.js", "web/front/bot_names.js", "web/x.html", "web/x.js"]
FULL = ["VERSION", "CMakeLists.txt", "cmake/x.cmake", "src/ants_sim/a.cpp", "include/ants_sim/a.hpp", "tools/ci_light.sh", "tools/mutate.py", ".github/workflows/ci.yml", ".github/FUNDING.yml",
        "third_party/lib/x.c", "Community-Maps/Map.lvl", "Original-Ants/Maps/TINY.LVL", "run_tests.sh", "run_tests.bat", "build_web.sh", "start_game.sh", "AGENTS.md", "LICENSE",
        "THIRD_PARTY_NOTICES.md", ".gitignore", ".dockerignore", "a_new_file", "tests/test_sim/test_x.cpp", "tests/common/x.hpp", "tests/e2e/x.cpp", "tests/CMakeLists.txt",
        "tests/scripts/test_x.py", "tests/scripts/test_x.sh", "tests/scripts/test_start_game.sh", "tests/scripts/e2e_deadlines.sh", "tests/scripts/quick_http.py",
        "tests/scripts/run_python_tests.py", "tests/scripts/test_ci_workflow.py", "tests/scripts/fake_x.js", "tests/scripts/lvl_core_check.js", "tests/scripts/sub/web_x.js",
        "tests/scripts/sub/test_web_x.py", "tests/scripts/README", "tests/scripts/test_web_x.txt.orig/y", "tests/data/x.json", "tests/data/x.csv",
        "tests/data/lvl_core/x_mutants.json", "tests/data/sub/x_mutants.json", "tests/data/mutants.json", "tests/data/x_mutants.json.bak", "webx/a.js", "docsx/a.md", "README.md.old",
        "CHANGELOG.md/x", "x/web/a.js", "x/docs/a.md", "Web/a.js", "DOCS/a.md", "asset_catalog/x.png", "tools/web/x.js", "tests/scripts/mini_websocket.js"]


# What each kind of change does in the workflow: the files of a typical pull request of that kind, and the answer of the script (the jobs that the answer skips are held by a test of the working
# repository's workflow).
CHANGE_TYPES = [
    ("documents only", ["docs/WORKFLOW.md", "CHANGELOG.md"], True),
    ("web pages only", ["web/x.css", "web/x.js", "web/front/mapmaker_app.js"], True),
    ("page tests and their mutant lists only", ["tests/scripts/test_web_x.py", "tests/data/x_mutants.json"], True),
    ("python tests only (not page tests)", ["tests/scripts/test_x.py"], False),
    ("C++ in src/", ["src/ants_app/main.cpp"], False),
    ("C++ of the simulation", ["src/ants_sim/a.cpp", "include/ants_sim/a.hpp"], False),
    ("CMake", ["CMakeLists.txt", "cmake/x.cmake"], False),
    ("the workflow", [".github/workflows/ci.yml"], False),
    ("the tools", ["tools/ci_light.sh", "tools/mutate.py"], False),
    ("a document and one source file", ["docs/WORKFLOW.md", "src/a.cpp"], False),
]


class Gitlink:
    """The entry of a submodule: the commit that the superproject records (it need not exist here)."""

    def __init__(self, commit):
        self.commit = commit


def run(cmd, cwd, **kwargs):
    return subprocess.run(cmd, cwd=cwd, env=kwargs.pop("env", GIT_ENV), capture_output=True, text=True, **kwargs)


class Rig:
    """The repositories of a test: the helpers that a test of the decision uses (the working repository's own test uses them too, with its own pages)."""

    script = SCRIPT

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, "repo")
        os.makedirs(self.root)
        self.out_file = os.path.join(tmp.name, "github_output")
        self.index_file = os.path.join(tmp.name, "index")
        self.git("init", "-q", "-b", "main")
        self.git("config", "core.ignorecase", "false")
        self.base = self.commit(None, {"README.md": "x\n", "src/a.cpp": "int a;\n", "docs/a.md": "a\n", "web/a.js": "a\n", "tools/t.py": "t\n", "old name.cpp": "o\n"}, "base")
        self.git("update-ref", "refs/remotes/origin/main", self.base)                           # (what the checkout of the CI fetches: main is the base commit until a test moves it)

    def git(self, *args, **kwargs):
        env = dict(GIT_ENV, GIT_INDEX_FILE=self.index_file)
        done = subprocess.run(["git", *args], cwd=self.root, env=env, capture_output=True, text=True, **kwargs)
        self.assertEqual(done.returncode, 0, (args, done.stdout, done.stderr))
        return done.stdout.strip()

    def commit(self, parent, changes, message="change"):
        """A commit made without a working tree: the files of the tree of `parent` (None: an empty root) with `changes` applied (a text writes or replaces a file, None deletes it, a Gitlink sets a
        submodule). Returns its id."""
        if os.path.exists(self.index_file):
            os.remove(self.index_file)
        if parent:
            self.git("read-tree", parent)
        lines = []
        for path, text in changes.items():
            if text is None:
                lines.append("0 %s\t%s\0" % ("0" * 40, path))
            elif isinstance(text, Gitlink):
                lines.append("160000 %s\t%s\0" % (text.commit, path))
            else:
                lines.append("100644 %s\t%s\0" % (self.git("hash-object", "-w", "--stdin", input=text), path))
        self.git("update-index", "--add", "-z", "--index-info", input="".join(lines))
        tree = self.git("write-tree")
        return self.git("commit-tree", tree, *(["-p", parent] if parent else []), "-m", message)

    def pull_request(self, changes, base=None):
        """the head of a pull request: one commit of `changes` on the base commit"""
        return self.commit(base or self.base, changes)

    def decide(self, head, base=None, **env):
        """(light?, the output, the lines of GITHUB_OUTPUT) of the script run for a pull request from `base` (default: the first commit) to `head`"""
        environment = dict(GIT_ENV, EVENT="pull_request", BASE_REF="home-next", BASE_SHA=base or self.base, HEAD_SHA=head, GITHUB_OUTPUT=self.out_file)
        environment.update(env)
        for name in [n for n, v in environment.items() if v is None]:
            del environment[name]
        if os.path.exists(self.out_file):
            os.remove(self.out_file)
        done = subprocess.run(["bash", self.script], cwd=self.root, env=environment, capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, "the script never fails: " + done.stdout + done.stderr)
        lines = []
        if os.path.exists(self.out_file):
            with open(self.out_file, encoding="utf-8") as f:
                lines = f.read().splitlines()
        self.assertEqual(len(lines), 1, "exactly one line for the output: %r" % lines)
        self.assertIn(lines[0], ("light=true", "light=false"))
        return lines[0] == "light=true", done.stdout, lines

    def classes(self, out):
        return {m.group(2): m.group(1) for m in re.finditer(r"(?m)^  (light|FULL) +(\S+)$", out)}

@unittest.skipUnless(shutil.which("bash") and shutil.which("git"), "bash and git are needed")
class Decision(Rig, unittest.TestCase):
    def test_the_light_kinds_are_light_together(self):
        head = self.pull_request({path: "pr change of %s\n" % path for path in LIGHT})
        light, out, _ = self.decide(head)
        self.assertTrue(light, out)
        self.assertEqual(self.classes(out), {path: "light" for path in LIGHT})
        self.assertIn("decision: LIGHT", out)

    def test_every_other_path_is_full(self):
        head = self.pull_request({path: "pr change of %s\n" % path for path in FULL})   # (a .gitignore that says `x` would hide the files named x)
        light, out, _ = self.decide(head)
        self.assertFalse(light)
        self.assertEqual(self.classes(out), {path: "FULL" for path in FULL}, out)

    def test_a_pull_request_of_one_file_that_is_not_light_is_full(self):
        for path in ("VERSION", "CMakeLists.txt", "src/ants_sim/a.cpp", "tools/mutate.py", ".github/workflows/ci.yml", "tests/scripts/test_x.py", "tests/test_sim/test_x.cpp", "tests/scripts/test_x.sh"):
            light, out, _ = self.decide(self.pull_request({path: "x\n"}))
            self.assertFalse(light, path)
            self.assertEqual(self.classes(out), {path: "FULL"}, out)


    def test_one_full_file_among_light_ones_makes_it_full_and_is_named(self):
        head = self.pull_request({"docs/a.md": "b\n", "web/a.js": "b\n", "src/a.cpp": "int b;\n", "README.md": "y\n"})
        light, out, _ = self.decide(head)
        self.assertFalse(light)
        self.assertEqual(self.classes(out), {"docs/a.md": "light", "web/a.js": "light", "src/a.cpp": "FULL", "README.md": "light"})
        self.assertIn("decision: full checks (1 changed file(s) need the full checks)", out)

    def test_a_change_to_the_decision_script_or_the_workflow_is_full(self):
        for path in ("tools/ci_light.sh", ".github/workflows/ci.yml"):
            self.assertFalse(self.decide(self.pull_request({path: "x\n", "docs/a.md": "b\n"}))[0], path)

    def test_a_rename_counts_under_both_names(self):
        head = self.commit(self.base, {"src/a.cpp": None, "docs/a_code.md": "int a;\n"})            # (the same bytes: git would see a rename and name only the new file)
        light, out, _ = self.decide(head)
        self.assertFalse(light, "a source file that becomes a document is full:\n" + out)
        self.assertEqual(self.classes(out), {"src/a.cpp": "FULL", "docs/a_code.md": "light"})
        self.assertFalse(self.decide(self.commit(self.base, {"docs/a.md": None, "src/a_doc.cpp": "a\n"}))[0])
        light, out, _ = self.decide(self.commit(self.base, {"docs/a.md": None, "docs/b.md": "a\n"}))
        self.assertTrue(light, out)
        self.assertEqual(self.classes(out), {"docs/a.md": "light", "docs/b.md": "light"})

    def test_a_deleted_file_counts(self):
        self.assertFalse(self.decide(self.pull_request({"src/a.cpp": None, "docs/a.md": "z\n"}))[0])
        self.assertTrue(self.decide(self.pull_request({"docs/a.md": None}))[0])

    def test_a_bumped_submodule_counts_although_git_is_told_to_ignore_submodules(self):
        """`git diff` obeys diff.ignoreSubmodules and `ignore = all` in .gitmodules, and then leaves a bumped submodule out of the list: a document and a bump of third_party/ came out light."""
        link = "third_party/sub"
        before = self.commit(self.base, {link: Gitlink("1" * 40)})
        self.git("update-ref", "refs/remotes/origin/main", before)                              # (main has the submodule, so that only the bump is a change)
        head = self.commit(before, {link: Gitlink("2" * 40), "docs/a.md": "a bump and a document\n"})
        config = os.path.join(os.path.dirname(self.root), "global_config")
        with open(config, "w", encoding="utf-8") as f:
            f.write("[diff]\n\tignoreSubmodules = all\n")
        gitmodules = os.path.join(self.root, ".gitmodules")
        for how in ("git as it is", "diff.ignoreSubmodules = all", "ignore = all in .gitmodules"):
            with self.subTest(how):
                if how.endswith(".gitmodules"):
                    with open(gitmodules, "w", encoding="utf-8") as f:
                        f.write('[submodule "sub"]\n\tpath = %s\n\turl = https://example.org/sub.git\n\tignore = all\n' % link)
                light, out, _ = self.decide(head, base=before, **({"GIT_CONFIG_GLOBAL": config} if how.startswith("diff.") else {}))
                self.assertFalse(light, out)
                self.assertEqual(self.classes(out), {link: "FULL", "docs/a.md": "light"}, out)
        os.remove(gitmodules)
        # the same pull request without the bump is a document
        light, out, _ = self.decide(self.commit(before, {"docs/a.md": "a document\n"}), base=before, GIT_CONFIG_GLOBAL=config)
        self.assertTrue(light, out)

    def test_it_compares_with_the_merge_base_so_a_base_that_moved_on_changes_nothing(self):
        moved = self.pull_request({"src/a.cpp": "int moved;\n", "VERSION": "9.9.9\n"})        # the base branch got a change of code while the pull request was open
        head = self.pull_request({"docs/a.md": "mine\n"})
        light, out, _ = self.decide(head, base=moved)
        self.assertTrue(light, out)
        self.assertEqual(self.classes(out), {"docs/a.md": "light"})
        self.assertIn(self.base[:12] + " (merge base)", out)
        # the other way round: a pull request that changes code is full whatever the base did
        self.assertFalse(self.decide(self.pull_request({"src/a.cpp": "int mine;\n"}), base=moved)[0])

    def test_the_change_is_judged_against_its_own_base_only(self):
        """A pull request against feature, which holds code that main does not, is light when it adds a document to feature. Judged again against main (a retarget starts an `edited` run with the new
        base commit) it is full: the same head, another base."""
        feature = self.pull_request({"src/a.cpp": "int feature;\n", "VERSION": "9.9.9\n"})
        head = self.commit(feature, {"docs/a.md": "mine\n"})
        light, out, _ = self.decide(head, base=feature)
        self.assertTrue(light, out)
        self.assertEqual(self.classes(out), {"docs/a.md": "light"}, out)
        self.assertIn("pull request: " + feature[:12] + " (merge base)", out)
        self.assertNotIn("against main", out)
        light, out, _ = self.decide(head, base=self.base)                                    # (retargeted to main, which is the first commit here)
        self.assertFalse(light, out)
        self.assertEqual(self.classes(out), {"docs/a.md": "light", "src/a.cpp": "FULL", "VERSION": "FULL"}, out)
        # what main is, and whether it is there, changes nothing
        moved = self.pull_request({"src/a.cpp": "int moved;\n"})
        for main in (moved, feature, self.commit(None, {"f": "1\n"}, "unrelated"), None):
            if main is None:
                self.git("update-ref", "-d", "refs/remotes/origin/main")
            else:
                self.git("update-ref", "refs/remotes/origin/main", main)
            light, out, _ = self.decide(head, base=feature)
            self.assertTrue(light, out)
            self.assertEqual(self.classes(out), {"docs/a.md": "light"})
            light, out, _ = self.decide(head, base=feature, MAIN_REF="refs/remotes/origin/not-a-branch")      # (the variable of the old rule is not read)
            self.assertTrue(light, out)
        self.assertFalse(self.decide(self.commit(feature, {}), base=feature)[0], "no changed file against its base")

    def test_a_pull_request_of_several_commits_is_judged_as_a_whole(self):
        first = self.pull_request({"src/a.cpp": "int b;\n"})
        head = self.commit(first, {"src/a.cpp": "int a;\n", "docs/a.md": "c\n"})        # the code is changed and changed back: what remains is a document
        light, out, _ = self.decide(head)
        self.assertTrue(light, out)
        first = self.pull_request({"src/a.cpp": "int c;\n"})
        self.assertFalse(self.decide(self.commit(first, {"docs/a.md": "d\n"}))[0])

    def test_what_is_not_a_pull_request_with_a_change_is_full(self):
        head = self.pull_request({"docs/a.md": "x\n"})
        self.assertTrue(self.decide(head)[0])
        for name in ("push", "workflow_dispatch", "schedule", "", None):
            light, out, _ = self.decide(head, EVENT=name)
            self.assertFalse(light, name)
            self.assertIn("not a pull request", out)
        # (capitals without an F, and letters that are not ASCII, whatever the commit is: in a CI run the bash of macOS (3.2) took 7A41A713... for a commit id, as the ranges of its patterns follow the
        # collation of the locale; a commit id has no F one time in 13, so the test used to fail by chance)
        for bad in (None, "", "main", "HEAD", head[:12], head.upper(), head + "0", "--output=x", "-h", head[:39] + "g", "@", "HEAD~1", "refs/heads/main", "ABCDE" * 8, "A" * 40, "e" * 39 + "E",
                    "0" * 39 + "B", "0" * 39 + "\u00e9", "0" * 38 + "\u00e9\u00e9"):
            for name in ("BASE_SHA", "HEAD_SHA"):
                light, out, _ = self.decide(head, **{name: bad})
                self.assertFalse(light, "%s %r" % (name, bad))
                self.assertIn("is not a full commit id", out, "%s %r: git must not be asked about it" % (name, bad))
        self.assertFalse(self.decide(head, HEAD_SHA="0" * 40)[0], "a commit that is not there")
        self.assertFalse(self.decide(head, BASE_SHA="1" * 40)[0])
        empty = self.pull_request({})
        light, out, _ = self.decide(empty)
        self.assertFalse(light, "no changed file")
        self.assertIn("no changed file was found", out)

    def test_a_pull_request_with_no_common_history_or_outside_a_repository_is_full(self):
        head = self.pull_request({"docs/a.md": "x\n"})
        unrelated = self.commit(None, {"f": "1\n"}, "unrelated")                           # (a root commit: no merge base with the base)
        light, out, _ = self.decide(head, base=unrelated)
        self.assertFalse(light)
        self.assertIn("no merge base", out)
        elsewhere = tempfile.mkdtemp(prefix="ci_light_norepo.")
        self.addCleanup(shutil.rmtree, elsewhere, ignore_errors=True)
        environment = dict(GIT_ENV, EVENT="pull_request", BASE_SHA=self.base, HEAD_SHA=head, GITHUB_OUTPUT=self.out_file, GIT_CEILING_DIRECTORIES=os.path.dirname(elsewhere))
        done = subprocess.run(["bash", SCRIPT], cwd=elsewhere, env=environment, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        with open(self.out_file, encoding="utf-8") as f:
            self.assertEqual(f.read().splitlines()[-1], "light=false")

    def test_a_git_that_cannot_list_the_files_is_full(self):
        head = self.pull_request({"docs/a.md": "x\n"})
        tree = self.git("rev-parse", head + "^{tree}")
        os.chmod(os.path.join(self.root, ".git", "objects", tree[:2]), 0o755)
        os.remove(os.path.join(self.root, ".git", "objects", tree[:2], tree[2:]))            # (the commit is there, so there is a merge base, but its tree is not)
        light, out, _ = self.decide(head)
        self.assertFalse(light)
        self.assertIn("git could not list the changed files", out)

    def test_a_path_cannot_put_a_workflow_command_or_a_control_character_in_the_log(self):
        names = ["::error::pwned", "::set-output name=light::true", "docs/a b.md", "docs/quote'.md", "docs/dollar$x.md", "docs/new\nline.md", "docs/esc\x1b[31m.md", "docs/äö.md", "docs/tab\t.md",
                 "full\n::error::a line of its own", "src/full\n::set-output name=light::true", "src/esc\x1b[31m.cpp"]          # (the last three are full: a path that needs the full checks is printed quoted too)
        head = self.pull_request({name: "x\n" for name in names})
        light, out, _ = self.decide(head)
        self.assertFalse(light, "the names at the root are not light")
        for line in out.splitlines():
            self.assertFalse(line.startswith("::"), "a line of the log begins with a workflow command: " + line)
            self.assertNotIn("\x1b", line)
        self.assertEqual(sum(1 for line in out.splitlines() if re.match(r"  (light|FULL) ", line)), len(names), out)
        only_docs = self.pull_request({name: "x\n" for name in names if name.startswith("docs/")})
        self.assertTrue(self.decide(only_docs)[0], "odd names under docs/ are documents")

    def test_it_runs_without_a_github_output_file_and_a_big_pull_request_is_summarized(self):
        head = self.pull_request(dict({"docs/f%03d.md" % i: "x\n" for i in range(220)}, **{"src/s%03d.cpp" % i: "x\n" for i in range(160)}))
        light, out, _ = self.decide(head)
        self.assertFalse(light)
        self.assertIn("changed files: 380 (220 light, 160 that need the full checks)", out)
        self.assertIn("... and 70 more light files (not shown)", out)
        self.assertIn("... and 10 more files that need the full checks (not shown)", out)
        done = subprocess.run(["bash", SCRIPT], cwd=self.root, env=dict(GIT_ENV, EVENT="pull_request", BASE_SHA=self.base, HEAD_SHA=head), capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("decision: full checks", done.stdout)

    def test_the_script_answers_each_kind_of_change(self):
        for name, files, light in CHANGE_TYPES:
            with self.subTest(name):
                got, out, _ = self.decide(self.pull_request({path: "changed\n" for path in files}))
                self.assertEqual(got, light, name + "\n" + out)
                # the same change in a pull request into main is full, whatever it changes
                got, out, _ = self.decide(self.pull_request({path: "changed\n" for path in files}), BASE_REF="main")
                self.assertFalse(got, "into main: " + name + "\n" + out)
                self.assertIn("a pull request into main always gets the full checks", out)

    def test_a_pull_request_into_main_is_always_full_and_the_name_of_the_base_is_read_strictly(self):
        for files in (["docs/a.md"], ["web/a.js"], ["README.md", "CHANGELOG.md"], ["tests/scripts/test_web_x.py"]):
            head = self.pull_request({path: "changed\n" for path in files})
            self.assertTrue(self.decide(head)[0], files)                                       # (light against home-next)
            self.assertTrue(self.decide(head, BASE_REF="release/v1.0")[0], files)           # (and against any branch that is not main)
            light, out, _ = self.decide(head, BASE_REF="main")
            self.assertFalse(light, files)
            self.assertNotIn("light  ", out)                                                   # (no file list: it decided before it looked)
        head = self.pull_request({"docs/a.md": "changed\n"})
        for bad in (None, "", "ma in", "main\n", "$(touch pwned)", "a;b", "x\u00e9", "a b", "main`x`"):
            light, out, _ = self.decide(head, BASE_REF=bad)
            self.assertFalse(light, repr(bad))
            self.assertIn("is not named in a plain form", out, repr(bad))
            self.assertNotIn("pwned", out)
        self.assertFalse(os.path.exists(os.path.join(self.root, "pwned")))
        for name in ("push", "workflow_dispatch"):                                            # (a push and a manual run are never light, whatever BASE_REF says)
            self.assertFalse(self.decide(head, EVENT=name, BASE_REF="home-next")[0], name)

    def test_a_file_that_a_program_of_the_skipped_jobs_reads_is_full_when_the_companion_names_it(self):
        """tools/ci_light.sh asks is_read_by_skipped_jobs of tools/ci_light_private.sh first, when that file is there, and has no such file's exceptions when it is not (here a copy of the script
        beside a made-up companion; the working repository's own list is another test's)."""
        folder = os.path.join(os.path.dirname(self.root), "copy")
        os.makedirs(os.path.join(folder, "tools"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        shutil.copy(SCRIPT, os.path.join(folder, "tools", "ci_light.sh"))
        self.script = os.path.join(folder, "tools", "ci_light.sh")
        head = self.pull_request({"docs/a.md": "b\n", "web/special.js": "x\n", "web/other.js": "x\n"})
        light, out, _ = self.decide(head)
        self.assertTrue(light, "no companion: every page is a light kind\n" + out)
        with open(os.path.join(folder, "tools", "ci_light_private.sh"), "w", encoding="utf-8") as f:
            f.write('is_read_by_skipped_jobs() {\n    case "$1" in\n        web/special.js | tests/scripts/web_special_check.js) return 0 ;;\n    esac\n    return 1\n}\n')
        light, out, _ = self.decide(head)
        self.assertFalse(light, out)
        self.assertEqual(self.classes(out), {"docs/a.md": "light", "web/special.js": "FULL", "web/other.js": "light"}, out)
        self.assertFalse(self.decide(self.pull_request({"tests/scripts/web_special_check.js": "x\n", "README.md": "y\n"}))[0])
        self.assertTrue(self.decide(self.pull_request({"web/other.js": "x\n", "README.md": "y\n"}))[0])


class TheRulesAreWritten(unittest.TestCase):
    def test_the_script_names_what_the_documents_name(self):
        with open(SCRIPT, encoding="utf-8") as f:
            lines = f.read().splitlines()
        header = "\n".join(line for line in lines[:next(i for i, line in enumerate(lines) if not line.startswith("#"))])
        for needle in ("web/**", "docs/**", "CHANGELOG.md, README.md", "tests/data/*_mutants.json", "tests/scripts/test_web_*", "tests/scripts/web_*", "merge base", "Unknown is full", "ctest",
                       "shell suites", "python tests", "own", "base branch", "`edited`"):
            self.assertIn(needle, header)

    def test_the_script_is_executable_and_text(self):
        self.assertTrue(os.access(SCRIPT, os.X_OK))
        with open(SCRIPT, "rb") as f:
            data = f.read()
        self.assertNotIn(b"\r", data)
        self.assertTrue(data.startswith(b"#!/usr/bin/env bash\n"))


if __name__ == "__main__":
    unittest.main()

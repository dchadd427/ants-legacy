#!/usr/bin/env python3
"""The tree that the export makes (export/make_tree.py; the dry run, export/dry_run.sh, builds it): run by ./run_tests.sh --fast and by the CI.

On a made-up tree with made-up lists: the public files are copied to their public names (an overlay file in place of the file it replaces, and not as export/overlay/...), what is private and
the folder export/ are not, CHANGELOG.md is the public changelog that public_changelog.py makes, a file that is on neither list or on both stops it, a folder that is not empty is refused, --git
makes the folder a repository that has every file in its index (the checks of a tree read the index). And on this repository: the tree has exactly the files of `classify.py --list public`, each of
them the working copy's bytes or the overlay's, with the workflow of the public repository where it reads it (.github/workflows/ci.yml).
"""
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_export_lists import Tree  # noqa: E402  (a made-up folder with a git index and the two lists beside it)

TOOL = os.path.join(REPO, "export", "make_tree.py")
CHANGELOG = "# Changelog\n\n## v1.0.0 - 2026-01-01 - First\n\n- A new thing.\n\n**For operators:** A server thing.\n\n**Details:** a commit range.\n"
FILES = {"game.cpp": "int main();\n", "README.md": "work\n", "export/overlay/README.md": "public\n", "export/notes.txt": "x\n", "server/main.cpp": "s\n", "CHANGELOG.md": CHANGELOG, "bin.dat": "\x00\x01"}
ALLOW = ["game.cpp", "bin.dat", "CHANGELOG.md", "export/overlay/**"]
PRIVATE = ["README.md", "server/**", "export/**", "!export/overlay/**"]


def make(tree, dest, *more):
    return subprocess.run([sys.executable, TOOL, dest, *tree.args(*more)], capture_output=True, text=True)


def read(path, mode="r"):
    with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
        return f.read()


def listing(folder):
    return sorted(os.path.relpath(os.path.join(root, n), folder).replace(os.sep, "/") for root, dirs, names in os.walk(folder) if ".git" not in root.split(os.sep) for n in names)


class TheTree(unittest.TestCase):
    def test_the_public_files_are_there_at_their_public_names_and_nothing_else(self):
        with Tree(FILES, ALLOW, PRIVATE) as t, tempfile.TemporaryDirectory() as out:
            dest = os.path.join(out, "public")
            done = make(t, dest)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertEqual(listing(dest), ["CHANGELOG.md", "README.md", "bin.dat", "game.cpp"])
            self.assertEqual(read(os.path.join(dest, "README.md")), "public\n", "the overlay's version, at the name of the file it replaces")
            self.assertEqual(read(os.path.join(dest, "game.cpp")), "int main();\n")

    def test_the_changelog_is_the_public_one_and_not_a_copy(self):
        with Tree(FILES, ALLOW, PRIVATE) as t, tempfile.TemporaryDirectory() as out:
            dest = os.path.join(out, "public")
            self.assertEqual(make(t, dest).returncode, 0)
            text = read(os.path.join(dest, "CHANGELOG.md"))
        self.assertIn("A new thing.", text)
        self.assertNotIn("A server thing.", text)
        self.assertNotIn("a commit range", text)

    def test_a_file_on_neither_list_or_on_both_stops_it_and_a_folder_that_is_not_empty_is_refused(self):
        with Tree(dict(FILES, **{"new.txt": ""}), ALLOW, PRIVATE) as t, tempfile.TemporaryDirectory() as out:
            done = make(t, os.path.join(out, "public"))
            self.assertEqual(done.returncode, 2)
            self.assertIn("neither list or on both", done.stderr)
            self.assertFalse(os.path.exists(os.path.join(out, "public")), "nothing is made before the lists are right")
        with Tree(FILES, ALLOW, PRIVATE) as t, tempfile.TemporaryDirectory() as out:
            with open(os.path.join(out, "in_the_way.txt"), "w", encoding="utf-8") as f:
                f.write("x")
            done = make(t, out)
            self.assertEqual(done.returncode, 2)
            self.assertIn("is not empty", done.stderr)

    def test_with_git_the_folder_is_a_repository_that_has_every_file_in_its_index(self):
        with Tree(FILES, ALLOW, PRIVATE) as t, tempfile.TemporaryDirectory() as out:
            dest = os.path.join(out, "public")
            self.assertEqual(make(t, dest, "--git").returncode, 0)
            tracked = subprocess.run(["git", "-C", dest, "ls-files"], capture_output=True, text=True).stdout.split()
            self.assertEqual(sorted(tracked), listing(dest))
            plain = os.path.join(out, "plain")
            self.assertEqual(make(t, plain).returncode, 0)
            self.assertFalse(os.path.exists(os.path.join(plain, ".git")))


class ThisRepository(unittest.TestCase):
    def test_the_tree_is_the_public_list_with_the_overlay_in_place(self):
        names = subprocess.run([sys.executable, os.path.join(REPO, "export", "classify.py"), "--list", "public"], capture_output=True, text=True, check=True).stdout.split("\n")
        names = sorted(n for n in names if n)
        with tempfile.TemporaryDirectory() as out:
            dest = os.path.join(out, "public")
            done = subprocess.run([sys.executable, TOOL, dest], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertEqual(listing(dest), names)
            for name in ("README.md", ".github/workflows/ci.yml", "ci/web_check.sh"):
                self.assertEqual(read(os.path.join(dest, name), "rb"), read(os.path.join(REPO, "export", "overlay", name), "rb"), name)
            self.assertFalse(os.path.exists(os.path.join(dest, "export")))
            self.assertFalse(os.path.exists(os.path.join(dest, "Dockerfile")))


if __name__ == "__main__":
    unittest.main()

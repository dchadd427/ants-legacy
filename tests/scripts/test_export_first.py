#!/usr/bin/env python3
"""The first export (export/first_export.sh; export/README.md, "The first export"): run by ./run_tests.sh --fast and by the CI.

On a made-up work repository that has the export's tools in it (tests/scripts/export_fixture.py) and a history with what the export must cut: the result has the history of the public files only (the commit
that touched only private files is gone, with its message; the branch that is not main is not there; the merge is), the files of export/no_history.txt have no old revision (their text enters in the last
commit, with the overlay and the public changelog), the last commit has the neutral message and the trailer that names the work repository's commit, nothing is pushed (no remote, and the push command is
printed), and a checkout that has changes, one that is not at the tip of the branch, a secret in the history that the tree no longer has, a secret in the tree and a private word in a public file each stop
the run (and no push command is printed). git filter-repo must be installed to run it: where it is not, the tests are skipped with a loud line, except where ANTS_REQUIRE_FILTER_REPO=1 (the dry run of
the export in the CI), where a missing filter-repo is a failure.
"""
import os
import re
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from export_fixture import EXPORT, REPO, WorkRepo, filter_repo_or_note, git  # noqa: E402
from test_export_lists import CHECK, load  # noqa: E402

needs_filter_repo = unittest.skipUnless(filter_repo_or_note(), "git filter-repo is not installed")


def secret():
    return "ghp_" + "a1B2c3D4" * 5


class TheListOfFilesWithoutHistory(unittest.TestCase):
    """export/no_history.txt of this repository: it is read by the script as a list of exact paths, so what it must name is held here."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(EXPORT, "no_history.txt"), encoding="utf-8") as f:
            cls.files = [line.strip() for line in f if line.strip() and not line.lstrip().startswith("#")]

    def test_every_line_is_the_exact_path_of_a_file_that_the_export_copies(self):
        public = subprocess.run([sys.executable, os.path.join(EXPORT, "classify.py"), "--repo", REPO, "--list", "public"], capture_output=True, text=True).stdout.split("\n")
        self.assertGreater(len(self.files), 0)
        self.assertEqual([f for f in self.files if f not in public], [])
        self.assertEqual([f for f in self.files if re.search(r"[*?\[]|^regex:|^glob:", f)], [], "a pattern would select more than the file")

    def test_every_document_that_was_split_in_two_is_on_it(self):
        halves = sorted(n for n in os.listdir(os.path.join(REPO, "docs", "private")) if n.endswith(".md") and "_" in n)
        self.assertGreater(len(halves), 0)
        for name in halves:
            self.assertIn("docs/%s.md" % name[:-3].rsplit("_", 1)[0], self.files, "docs/private/%s is the other half of a document that was split: its old revisions name what the half holds" % name)

    def test_every_file_that_the_export_writes_instead_of_copying_is_on_it(self):
        for name in load("export_check_first", CHECK).DERIVED:
            self.assertIn(name, self.files, "the old revisions of %s are not the text that the export writes" % name)


@needs_filter_repo
class TheResult(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = WorkRepo()
        cls.first = cls.work.base_history()
        cls.head = cls.work.git("rev-parse", "HEAD")
        cls.out = os.path.join(cls.work.name, "out")
        cls.code, cls.stdout, cls.stderr = cls.work.run_script("first_export.sh", "--work", cls.out)
        cls.public = os.path.join(cls.out, "public")

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def test_it_succeeds_and_says_what_to_run_to_publish_without_pushing(self):
        self.assertEqual(self.code, 0, self.stdout + self.stderr)
        self.assertIn("it was NOT pushed", self.stdout)
        self.assertIn('push https://example.invalid/ants.git main', self.stdout)
        self.assertEqual(git(self.public, "remote"), "", "the result has no remote: nothing can be pushed by accident")

    def test_the_history_is_that_of_the_public_files_of_main_only(self):
        self.assertEqual(git(self.public, "branch", "--format=%(refname:short)"), "main")
        subjects = git(self.public, "log", "--all", "--format=%s").split("\n")
        self.assertEqual(subjects[:2], ["The Ants remake 0.1.0", "Merge side"], "the last commit, then the merge")
        self.assertEqual(sorted(subjects[2:]), ["first", "game two", "side: an extra file"], "the commits of the public files; the one that touched only private files and its message are gone")
        names = set(git(self.public, "log", "--all", "--name-only", "--format=").split())
        self.assertEqual(sorted(names), sorted({"src/game.cpp", "src/extra.cpp", "docs/GUIDE.md", "docs/SPLIT.md", "VERSION", "LICENSE", "CHANGELOG.md", "README.md"}))
        self.assertEqual(git(self.public, "log", "--all", "--format=%s", "-S", "other"), "", "the branch that is not main is not there")

    def test_the_files_without_history_enter_at_their_present_text_in_the_last_commit(self):
        for path in ("docs/SPLIT.md", "CHANGELOG.md"):
            with self.subTest(path):
                self.assertEqual(git(self.public, "log", "--format=%s", "--", path), "The Ants remake 0.1.0")
        self.assertNotIn("Portainer", git(self.public, "log", "--all", "-p"), "the old revision that named the stack is not in the history")
        self.assertEqual(git(self.public, "show", "HEAD:docs/SPLIT.md"), "# Split\n\nThe public half.")
        self.assertEqual(len(git(self.public, "log", "--format=%s", "--", "docs/GUIDE.md").split("\n")), 2, "a file that is not on the list keeps its history")

    def test_the_overlay_and_the_public_changelog_are_in_the_last_commit(self):
        self.assertIn("[the guide](docs/GUIDE.md)", git(self.public, "show", "HEAD:README.md"), "the overlay's readme, not the work copy's")
        text = git(self.public, "show", "HEAD:CHANGELOG.md")
        self.assertIn("A game.", text)
        self.assertNotIn("restarts on its own", text)
        self.assertNotIn("Details", text)
        self.assertEqual(sorted(git(self.public, "show", "--name-only", "--format=", "HEAD").split()), ["CHANGELOG.md", "README.md", "docs/SPLIT.md"])

    def test_the_last_commit_has_a_neutral_message_and_the_trailer_that_names_the_work_commit(self):
        message = git(self.public, "log", "-1", "--format=%B")
        self.assertTrue(message.startswith("The Ants remake 0.1.0\n"), message)
        self.assertTrue(message.endswith("Export-Of: " + self.head), message)
        for word in ("server", "Portainer", "operators"):
            self.assertNotIn(word, message)

    def test_nothing_private_is_anywhere_in_the_result(self):
        everything = git(self.public, "log", "--all", "-p", "--format=%B")
        for word in ("server/main.cpp", "docs/private", "SPLIT_SERVER", "restart rules", "export/", "check_hygiene"):
            self.assertNotIn(word, everything)
        self.assertIn("the check of the result", self.stdout)
        self.assertIn("0 finding(s)", self.stdout)

    def test_no_object_of_the_old_private_history_is_in_the_result(self):
        stored = set(git(self.public, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)").split("\n"))
        listed = git(self.work.path, "rev-list", "--all", "--objects").split("\n")
        private = {line.split(" ", 1)[0] for line in listed if " " in line and line.split(" ", 1)[1].startswith(("server/", "docs/private/", "export/", "tools/", "README.md", "src/other.cpp"))
                   and not line.split(" ", 1)[1].startswith("export/overlay/")}      # (the overlay is exported)
        private.add(git(self.work.path, "rev-parse", self.first + ":docs/SPLIT.md"))
        private.update(git(self.work.path, "rev-list", "--all", "--grep", "server: restart rules").split("\n"))
        private.update(git(self.work.path, "rev-list", "--all", "--grep", "other: a branch").split("\n"))
        self.assertGreater(len(private), 10, "the fixture has private blobs, a private commit and a branch that is not exported")
        self.assertEqual(sorted(private & stored), [], "none of them is in the result's .git (a clone that links the files of the work clone's objects has them all)")
        reachable = {line.split(" ", 1)[0] for line in git(self.public, "rev-list", "--objects", "--all").split("\n")}
        self.assertEqual(sorted(stored - reachable), [], "every object that the result holds is reached by one of its commits")
        self.assertRegex(git(self.public, "count-objects", "-v"), r"garbage: 0")

    def test_the_last_line_counts_the_objects_that_are_there_and_the_messages_that_were_replaced(self):
        self.assertRegex(self.stdout, r"==> done: \d+ commits \(this repository's branch has \d+; 0 of them have the neutral message in place of one that named something private\), \d+ objects, [0-9.]+ MiB in all, \d+ files")

    def test_the_tree_is_what_make_tree_makes(self):
        done = self.work.run_script("make_tree.py", os.path.join(self.work.name, "made"))
        self.assertEqual(done[0], 0, done[1] + done[2])
        listing = lambda root: sorted(os.path.relpath(os.path.join(r, n), root) for r, d, f in os.walk(root) if ".git" not in r.split(os.sep) for n in f)  # noqa: E731
        self.assertEqual(listing(self.public), listing(os.path.join(self.work.name, "made")))


@needs_filter_repo
class TheMessages(unittest.TestCase):
    """The commits of public files whose messages name the stack, hold the name and value of a secret or name a private document; and one whose message is clean."""

    @classmethod
    def setUpClass(cls):
        cls.work = WorkRepo()
        cls.work.base_history()
        cls.work.commit("Deploy through Portainer with docker compose", {"src/game.cpp": "deploy\n"})
        cls.work.commit("Rotate the hook: ANTS_HOOK_" + "SECRET=" + "s3cr3t-value-abcdef123", {"src/game.cpp": "rotate\n"})
        cls.work.commit("Fix the camera\n\nIt jumped when the map was small. See SERVER.md for the rest.", {"src/game.cpp": "camera\n"})
        cls.work.commit("Fix the walk of an ant\n\nIt stopped at the edge.", {"src/game.cpp": "walk\n"})
        cls.out = os.path.join(cls.work.name, "out")
        cls.code, cls.stdout, cls.stderr = cls.work.run_script("first_export.sh", "--work", cls.out)
        cls.public = os.path.join(cls.out, "public")

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def test_the_run_is_clean_and_says_how_many_messages_were_replaced(self):
        self.assertEqual(self.code, 0, self.stdout + self.stderr)
        self.assertIn("3 of them have the neutral message", self.stdout)

    def test_a_message_that_names_something_private_or_holds_a_secret_is_replaced_whole_and_a_clean_one_stays(self):
        subjects = git(self.public, "log", "--format=%s", "-6").split("\n")
        self.assertEqual(subjects[1:5], ["Fix the walk of an ant", "Changes from the working repository", "Changes from the working repository", "Changes from the working repository"])
        self.assertEqual(git(self.public, "log", "-1", "--format=%B", "HEAD~1"), "Fix the walk of an ant\n\nIt stopped at the edge.", "the whole of a clean message, its body too")
        self.assertEqual(git(self.public, "log", "-1", "--format=%B", "HEAD~3"), "Changes from the working repository", "the whole message is replaced, not a word of it")

    def test_nothing_of_the_replaced_messages_is_in_the_result_and_their_changes_are(self):
        everything = git(self.public, "log", "--all", "--format=%B")
        for word in ("Portainer", "docker compose", "ANTS_HOOK", "s3cr3t", "SERVER.md", "It jumped"):
            self.assertNotIn(word, everything)
        self.assertEqual(git(self.public, "show", "HEAD:src/game.cpp"), "walk")
        self.assertEqual(git(self.public, "log", "--format=%s", "--", "src/game.cpp").count("Changes from the working repository"), 3, "the commits are there, only their messages are neutral")


@needs_filter_repo
class TheRefusals(unittest.TestCase):
    def work(self):
        work = WorkRepo()
        self.addCleanup(work.cleanup)
        work.base_history()
        return work

    def run_in(self, work, *more):
        out = os.path.join(work.name, "out")
        code, stdout, stderr = work.run_script("first_export.sh", "--work", out, *more)
        return code, stdout, stderr, os.path.join(out, "public")

    def test_a_checkout_that_has_changes_is_refused_before_anything_is_made(self):
        work = self.work()
        work.put({"src/game.cpp": "edited\n"})
        code, out, err, public = self.run_in(work)
        self.assertEqual(code, 2)
        self.assertIn("not committed", err)
        self.assertFalse(os.path.exists(os.path.join(work.name, "out", "history.git")))

    def test_a_checkout_that_is_not_at_the_tip_of_the_branch_is_refused(self):
        work = self.work()
        work.commit("a later commit", {"src/game.cpp": "three\n"})
        work.git("checkout", "-q", "--detach", "HEAD~1")
        code, out, err, _ = self.run_in(work)
        self.assertEqual(code, 2)
        self.assertIn("not at the tip of main", err)
        code, out, err, _ = self.run_in(work, "--branch", "no-such-branch")
        self.assertEqual(code, 2, err)
        self.assertIn("no branch no-such-branch", err)

    def test_a_branch_that_is_not_what_origin_has_is_refused_and_one_that_is_goes_on(self):
        work = self.work()
        origin = os.path.join(work.name, "origin.git")
        subprocess.run(["git", "clone", "-q", "--bare", work.path, origin], check=True)
        work.git("remote", "add", "origin", origin)
        work.commit("a commit that is not pushed", {"src/game.cpp": "three\n"})
        code, out, err, _ = self.run_in(work)
        self.assertEqual(code, 2, out + err)
        self.assertRegex(err, r"the local main \([0-9a-f]{12}\) is not the main of origin \([0-9a-f]{12}\)")
        self.assertFalse(os.path.exists(os.path.join(work.name, "out", "history.git")))
        code, out, err, _ = self.run_in(work, "--branch", "no-such-branch")
        self.assertEqual(code, 2, out + err)
        work.git("branch", "elsewhere")
        code, out, err, _ = self.run_in(work, "--branch", "elsewhere")
        self.assertEqual(code, 2, out + err)
        self.assertIn("cannot read the branch elsewhere of origin", err)
        work.git("push", "-q", "origin", "main")
        code, out, err, _ = self.run_in(work)
        self.assertEqual(code, 0, out + err)

    def test_a_folder_that_is_not_empty_or_is_inside_the_checkout_is_refused(self):
        work = self.work()
        os.makedirs(os.path.join(work.name, "out"))
        with open(os.path.join(work.name, "out", "x"), "w") as f:
            f.write("x")
        self.assertEqual(self.run_in(work)[0], 2)
        code, out, err = work.run_script("first_export.sh", "--work", os.path.join(work.path, "inside"))[:3]
        self.assertEqual(code, 2)
        self.assertIn("inside the checkout", err)

    def test_a_secret_that_a_commit_added_and_the_tree_no_longer_has_stops_the_run(self):
        work = self.work()
        work.commit("a mistake", {"src/leak.cpp": "token = '%s'\n" % secret()})
        work.commit("removed again", {"src/leak.cpp": None})
        code, out, err, public = self.run_in(work)
        self.assertEqual(code, 1, out + err)
        self.assertRegex(out, r"history-secret\s+src/leak\.cpp: commit [0-9a-f]{8} added github-token: ghp_\.\.\. \(44 characters\)")
        self.assertNotIn(secret(), out + err)
        self.assertIn("REFUSED", err)
        self.assertNotIn("To publish it", out, "no push command is printed for a result that was refused")

    def test_a_secret_in_the_tree_and_a_private_word_in_a_public_file_stop_the_run(self):
        work = self.work()
        work.commit("a mistake", {"src/leak.cpp": "token = '%s'\n" % secret(), "docs/GUIDE.md": "# Guide\n\nSee docs/SERVER.md.\n"})
        code, out, err, _ = self.run_in(work)
        self.assertEqual(code, 1, out + err)
        self.assertRegex(out, r"secret\s+src/leak\.cpp: github-token")
        self.assertRegex(out, r"words\s+docs/GUIDE\.md: private-doc")
        self.assertNotIn("To publish it", out)

    def test_a_private_file_on_neither_list_is_refused(self):
        work = self.work()
        work.commit("new file", {"stray/notes.txt": "x\n"})
        code, out, err, _ = self.run_in(work)
        self.assertEqual(code, 2, out + err)
        self.assertIn("neither list or on both", err)

    def test_the_branch_that_is_exported_can_be_named(self):
        work = self.work()
        work.git("checkout", "-q", "-b", "release-0.1")
        work.commit("a release branch commit", {"src/game.cpp": "three\n"})
        code, out, err, public = self.run_in(work, "--branch", "release-0.1")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(git(public, "branch", "--format=%(refname:short)"), "main", "whatever the branch is called here, it is main there")
        self.assertEqual(git(public, "show", "HEAD:src/game.cpp"), "three")


if __name__ == "__main__":
    unittest.main()

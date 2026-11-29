#!/usr/bin/env python3
"""The export of a release (export/sync.py; export/README.md, "The export of a release"): run by ./run_tests.sh --fast and by the CI.

On a made-up work repository that has the export's tools in it (tests/scripts/export_fixture.py) and a made-up public repository that has the tree of its first release: one commit on a new branch on top of
the public repository's main (the clone's own fetched origin/main when it has an origin), whose tree is exactly the tree that export/make_tree.py makes (a deleted file goes, a stray change that the public
repository got is overwritten), whose message is `vX.Y.Z - title`, the entry of the public changelog (what a player sees: nothing for operators, no commit range) and the trailer that names the work
repository's commit; the dry run makes the same commit in a throwaway clone and prints the message and the stat; a second run on a tree that the public repository already has makes nothing; nothing is ever
pushed (the push command is printed). It stops, with the public clone untouched, when the checkout has changes, is not the release that is named, is the wrong commit for the tag, the public clone has
changes, no main or a detached HEAD, the tree has a finding (a secret, a private word, a link) or the message names something private or holds a secret-looking string (it has no kept list). One test runs the first export and then a release on its result
(where git filter-repo is installed; it is skipped with a loud line where it is not, except where ANTS_REQUIRE_FILTER_REPO=1).
"""
import os
import re
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from export_fixture import ENV, WorkRepo, filter_repo_or_note, git, seed_public  # noqa: E402


class Release(unittest.TestCase):
    """A work repository at its second release, 0.2.0, and a public repository (`self.public`) that has the tree of the first."""

    def setUp(self):
        self.work = WorkRepo()
        self.addCleanup(self.work.cleanup)
        self.work.base_history()
        self.public = os.path.join(self.work.name, "public")
        self.seed = seed_public(self.work, self.public)

    def release(self, players="A second thing.", **more):
        self.head = self.work.release("0.2.0", "Second", players, **more)
        return self.head

    def sync(self, *args, release="v0.2.0", public=None):
        return self.work.run_script("sync.py", "--release", release, "--public-repo", public or self.public, *args)

    def tree_of(self, ref, repo=None):
        return sorted(git(repo or self.public, "ls-tree", "-r", "--name-only", ref).split("\n"))


class TheCommit(Release):
    def test_one_commit_on_a_new_branch_on_top_of_main_that_replaces_the_whole_tree(self):
        self.release(files={"src/game.cpp": "three\n", "src/extra.cpp": None, "src/new.cpp": "new\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(git(self.public, "rev-list", "--count", "main..sync/v0.2.0"), "1")
        self.assertEqual(git(self.public, "rev-parse", "sync/v0.2.0~1"), self.seed)
        self.assertEqual(git(self.public, "rev-parse", "main"), self.seed, "main is not moved")
        self.assertEqual(git(self.public, "show", "sync/v0.2.0:src/game.cpp"), "three")
        self.assertEqual(git(self.public, "show", "sync/v0.2.0:src/new.cpp"), "new")
        self.assertNotIn("src/extra.cpp", self.tree_of("sync/v0.2.0"), "a file that was deleted here is deleted there")
        self.assertEqual(git(self.public, "show", "sync/v0.2.0:VERSION"), "0.2.0")
        self.assertIn("[the guide](docs/GUIDE.md)", git(self.public, "show", "sync/v0.2.0:README.md"))
        done = self.work.run_script("make_tree.py", os.path.join(self.work.name, "made"))
        self.assertEqual(done[0], 0, done[1] + done[2])
        made = sorted(os.path.relpath(os.path.join(r, n), os.path.join(self.work.name, "made")) for r, d, f in os.walk(os.path.join(self.work.name, "made")) for n in f)
        self.assertEqual(self.tree_of("sync/v0.2.0"), made, "exactly the files that make_tree.py makes")

    def test_the_message_is_the_public_entry_and_the_trailer_names_the_work_commit(self):
        self.release()
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        message = git(self.public, "log", "-1", "--format=%B", "sync/v0.2.0")
        self.assertTrue(message.startswith("v0.2.0 - Second\n\n**For players:**\n- A second thing.\n"), message)
        self.assertTrue(message.endswith("\n\nExport-Of: " + self.head), message)
        for word in ("operators", "restarts again", "Details", "commits](", "compare"):
            self.assertNotIn(word, message)
        self.assertEqual(git(self.public, "log", "-1", "--format=%an <%ae>", "sync/v0.2.0"), "Public <public@invalid>", "the author is the public clone's")
        self.assertIn("## v0.2.0 - 2026-01-02 - Second", git(self.public, "show", "sync/v0.2.0:CHANGELOG.md"))
        self.assertNotIn("restarts again", git(self.public, "show", "sync/v0.2.0:CHANGELOG.md"))

    def test_it_says_what_to_run_and_pushes_nothing(self):
        self.release()
        code, out, err = self.sync()
        self.assertIn("it was NOT pushed", out)
        self.assertIn('git -C "%s" push https://example.invalid/ants.git sync/v0.2.0' % self.public, out)
        self.assertEqual(git(self.public, "remote"), "")

    def test_a_stray_change_in_the_public_repository_is_overwritten(self):
        self.release(files={"src/game.cpp": "three\n"})
        git(self.public, "config", "user.name", "Stray")
        git(self.public, "config", "user.email", "stray@invalid")
        with open(os.path.join(self.public, "stray.txt"), "w") as f:
            f.write("a change made in the public repository\n")
        with open(os.path.join(self.public, "src", "game.cpp"), "w") as f:
            f.write("edited there\n")
        git(self.public, "add", "-A")
        git(self.public, "commit", "-q", "-m", "a stray merge")
        stray = git(self.public, "rev-parse", "HEAD")
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(git(self.public, "rev-parse", "sync/v0.2.0~1"), stray)
        self.assertNotIn("stray.txt", self.tree_of("sync/v0.2.0"))
        self.assertEqual(git(self.public, "show", "sync/v0.2.0:src/game.cpp"), "three")

    def test_the_branch_starts_at_the_fetched_origin_main_when_the_clone_has_an_origin(self):
        self.release()
        bare = os.path.join(self.work.name, "public.git")
        clone = os.path.join(self.work.name, "clone")
        elsewhere = os.path.join(self.work.name, "elsewhere")
        subprocess.run(["git", "clone", "-q", "--bare", self.public, bare], check=True)
        subprocess.run(["git", "clone", "-q", bare, clone], check=True)
        subprocess.run(["git", "clone", "-q", bare, elsewhere], check=True)
        git(elsewhere, "config", "user.name", "Else")
        git(elsewhere, "config", "user.email", "else@invalid")
        with open(os.path.join(elsewhere, "late.txt"), "w") as f:
            f.write("late\n")
        git(elsewhere, "add", "-A")
        git(elsewhere, "commit", "-q", "-m", "a late change")
        git(elsewhere, "push", "-q", "origin", "main")
        late = git(elsewhere, "rev-parse", "HEAD")
        code, out, err = self.sync(public=clone)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(git(clone, "rev-parse", "sync/v0.2.0~1"), late, "the clone's own main was behind: the fetched one is the base")
        self.assertIn('git -C "%s" push origin sync/v0.2.0' % clone, out)
        self.assertNotIn("late.txt", self.tree_of("sync/v0.2.0", clone))

    def test_untracked_files_are_neither_a_change_of_the_checkout_nor_added_to_the_commit(self):
        self.release()
        os.makedirs(os.path.join(self.work.path, "export", "__pycache__"), exist_ok=True)
        with open(os.path.join(self.work.path, "export", "__pycache__", "x.pyc"), "wb") as f:
            f.write(b"\0")
        with open(os.path.join(self.public, "build.log"), "w") as f:
            f.write("an untracked file of the public clone\n")
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("build.log", self.tree_of("sync/v0.2.0"))
        self.assertTrue(os.path.isfile(os.path.join(self.public, "build.log")), "it is left where it was")

    def test_a_tree_that_the_public_repository_already_has_makes_no_commit(self):
        self.release()
        self.assertEqual(self.sync()[0], 0)
        git(self.public, "checkout", "-q", "main")
        git(self.public, "merge", "-q", "--ff-only", "sync/v0.2.0")
        code, out, err = self.sync()
        self.assertEqual(code, 0, out + err)
        self.assertIn("nothing to export", out)
        self.assertEqual(git(self.public, "rev-parse", "--abbrev-ref", "HEAD"), "main")


class TheDryRun(Release):
    def test_it_prints_the_message_and_the_stat_and_leaves_the_public_clone_as_it_was(self):
        self.release(files={"src/game.cpp": "three\n"})
        before = git(self.public, "for-each-ref")
        code, out, err = self.sync("--dry-run")
        self.assertEqual(code, 0, out + err)
        self.assertIn("dry run: the commit on sync/v0.2.0 would be", out)
        self.assertIn("v0.2.0 - Second", out)
        self.assertIn("Export-Of: " + self.head, out)
        self.assertRegex(out, r"\d+ files? changed")
        self.assertIn("src/game.cpp", out)
        self.assertNotIn("push", out)
        self.assertEqual(git(self.public, "for-each-ref"), before)
        self.assertEqual(git(self.public, "status", "--porcelain"), "")

    def test_it_runs_on_a_checkout_that_has_changes_and_makes_up_an_author_when_there_is_none(self):
        self.release()
        self.work.put({"src/game.cpp": "edited, not committed\n"})
        self.work.git("config", "--unset", "user.name")
        self.work.git("config", "--unset", "user.email")
        env = dict(ENV, GIT_CONFIG_GLOBAL=os.devnull, HOME=self.work.name)
        done = subprocess.run([sys.executable, os.path.join(self.work.path, "export", "sync.py"), "--release", "v0.2.0", "--public-repo", self.public, "--dry-run"], capture_output=True, text=True, env=env, cwd=self.work.name)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.sync()[0], 2, "a real run wants a clean checkout")

    def test_with_no_public_repo_the_address_of_the_public_repository_is_cloned(self):
        remote = os.path.join(self.work.name, "remote.git")
        subprocess.run(["git", "clone", "-q", "--bare", self.public, remote], check=True)
        self.work.commit("the address", {"export/public_remote.txt": remote + "\n"})
        self.release()
        code, out, err = self.work.run_script("sync.py", "--release", "v0.2.0", "--dry-run")
        self.assertEqual(code, 0, out + err)
        self.assertIn("v0.2.0 - Second", out)
        code, out, err = self.work.run_script("sync.py", "--release", "v0.2.0")
        self.assertEqual(code, 0, out + err)
        where = re.search(r'is on the branch sync/v0.2.0 of (\S+) \(on top of origin/main\)', out)
        self.assertTrue(where, out)
        self.addCleanup(shutil.rmtree, os.path.dirname(where.group(1)), True)
        self.assertEqual(git(where.group(1), "rev-list", "--count", "origin/main..sync/v0.2.0"), "1")
        self.assertIn('push origin sync/v0.2.0', out)


class TheRefusals(Release):
    def untouched(self):
        self.assertEqual(git(self.public, "branch", "--format=%(refname:short)"), "main")
        self.assertEqual(git(self.public, "rev-parse", "main"), self.seed)
        self.assertEqual(git(self.public, "status", "--porcelain"), "")

    def test_a_checkout_that_has_changes_is_refused(self):
        self.release()
        self.work.put({"src/game.cpp": "edited\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 2)
        self.assertIn("not committed", err)
        self.untouched()

    def test_a_release_that_is_not_the_version_of_the_checkout_or_not_a_release_is_refused(self):
        self.release()
        for name, why in (("v0.9.9", "VERSION"), ("0.2.0", "vX.Y.Z"), ("v0.2", "vX.Y.Z"), ("v0.2.0-beta", "vX.Y.Z")):
            with self.subTest(name):
                code, out, err = self.sync(release=name)
                self.assertEqual(code, 2, out + err)
                self.assertIn(why, err)
        self.untouched()

    def test_a_tag_of_the_release_that_is_on_another_commit_is_refused(self):
        self.release()
        self.work.git("tag", "v0.2.0", "HEAD~1")
        code, out, err = self.sync()
        self.assertEqual(code, 2, out + err)
        self.assertIn("the tag v0.2.0", err)
        self.work.git("tag", "-f", "v0.2.0", "HEAD")
        self.assertEqual(self.sync()[0], 0, "on the checked out commit it is the release")

    def test_a_public_clone_that_has_changes_or_no_main_is_refused(self):
        self.release()
        with open(os.path.join(self.public, "README.md"), "a") as f:
            f.write("changed\n")
        code, out, err = self.sync()
        self.assertEqual(code, 2, out + err)
        self.assertIn("changes that are not committed", err)
        empty = os.path.join(self.work.name, "empty")
        subprocess.run(["git", "init", "-q", "-b", "main", empty], check=True)
        code, out, err = self.sync(public=empty)
        self.assertEqual(code, 2, out + err)
        self.assertIn("first export", err)
        code, out, err = self.sync(public=os.path.join(self.work.name, "nowhere"))
        self.assertEqual(code, 2, out + err)
        self.assertIn("cannot clone", err)

    def test_a_public_clone_on_a_detached_head_is_refused_and_left_as_it_was(self):
        self.release()
        git(self.public, "checkout", "-q", "--detach")
        code, out, err = self.sync()
        self.assertEqual(code, 2, out + err)
        self.assertIn("detached HEAD", err)
        self.assertEqual(git(self.public, "for-each-ref", "--format=%(refname)"), "refs/heads/main", "no branch was made")
        self.assertEqual(git(self.public, "rev-parse", "HEAD"), self.seed)
        self.assertEqual(git(self.public, "status", "--porcelain"), "")
        git(self.public, "checkout", "-q", "main")
        self.assertEqual(self.sync()[0], 0, "on a branch it is made")

    def test_a_secret_a_private_word_or_a_broken_link_in_the_tree_stops_it_before_the_public_clone_is_touched(self):
        token = "ghp_" + "a1B2c3D4" * 5
        self.release(files={"src/leak.cpp": "t = '%s'\n" % token, "docs/GUIDE.md": "# Guide\n\nSee SERVER.md and [gone](gone.md).\n"})
        code, out, err = self.sync()
        self.assertEqual(code, 1, out + err)
        self.assertRegex(err, r"secret\s+src/leak\.cpp: github-token: ghp_\.\.\.")
        self.assertRegex(err, r"words\s+docs/GUIDE\.md: private-doc")
        self.assertRegex(err, r"links\s+docs/GUIDE\.md:3: the link to docs/gone\.md names a file")
        self.assertIn("nothing was made", err)
        self.assertNotIn(token, out + err)
        self.untouched()

    def test_a_release_whose_entry_has_nothing_for_players_is_refused_because_the_public_changelog_leaves_it_out(self):
        self.work.commit("release 0.2.0 with lines for operators only", {"VERSION": "0.2.0\n", "CHANGELOG.md": self.work.read("CHANGELOG.md").replace(
            "## v0.1.0", "## v0.2.0 - 2026-01-02 - Second\n\n**For operators:**\n- Only this.\n\n## v0.1.0", 1)})
        code, out, err = self.sync()
        self.assertEqual(code, 1, out + err)
        self.assertIn("the newest release of the exported changelog is v0.1.0, not the file VERSION (0.2.0)", err)
        self.untouched()

    def test_the_message_is_held_to_the_scan_of_words_with_no_kept_list(self):
        self.work.commit("kept", {"export/check_export_kept.txt": "CHANGELOG.md | private-doc=1\n"})
        self.release(players="See SERVER.md for the rest.")
        code, out, err = self.sync()
        self.assertEqual(code, 1, out + err)
        self.assertRegex(err, r"message\s+the commit message: private-doc \(1\)")
        self.assertNotRegex(err, r"words\s+CHANGELOG\.md", "the tree passes: the kept list allows the changelog's mention")
        self.untouched()


    def test_the_message_is_held_to_the_scan_of_secrets_as_well(self):
        self.work.commit("kept", {"export/check_export_kept.txt": "CHANGELOG.md | ipv4=1\n"})
        self.release(players="Reach the host at " + "8.8" + ".8.8 now.")
        code, out, err = self.sync()
        self.assertEqual(code, 1, out + err)
        self.assertRegex(err, r"message\s+the commit message: ipv4: 8\.8\.\.\.\. \(7 characters\)")
        self.assertNotRegex(err, r"secret\s+CHANGELOG\.md", "the kept list allows the tree's one address")
        self.untouched()


@unittest.skipUnless(filter_repo_or_note(), "git filter-repo is not installed")
class AfterTheFirstExport(unittest.TestCase):
    def test_a_release_goes_on_top_of_the_result_of_the_first_export(self):
        with WorkRepo() as work:
            work.base_history()
            out = os.path.join(work.name, "out")
            code, stdout, stderr = work.run_script("first_export.sh", "--work", out)
            self.assertEqual(code, 0, stdout + stderr)
            public = os.path.join(out, "public")
            first = git(public, "rev-parse", "HEAD")
            git(public, "config", "user.name", "Public")
            git(public, "config", "user.email", "public@invalid")
            head = work.release("0.2.0", "Second", "A second thing.", files={"src/game.cpp": "three\n"})
            code, stdout, stderr = work.run_script("sync.py", "--release", "v0.2.0", "--public-repo", public)
            self.assertEqual(code, 0, stdout + stderr)
            self.assertEqual(git(public, "rev-parse", "sync/v0.2.0~1"), first)
            self.assertEqual(git(public, "diff", "--name-only", "main", "sync/v0.2.0").split("\n"), ["CHANGELOG.md", "VERSION", "src/game.cpp"])
            self.assertTrue(git(public, "log", "-1", "--format=%B", "sync/v0.2.0").endswith("Export-Of: " + head))


if __name__ == "__main__":
    unittest.main()

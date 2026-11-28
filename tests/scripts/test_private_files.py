#!/usr/bin/env python3
"""The helper that lets a public test read a private file when there is one (tests/scripts/private_files.py; export/README.md, "Tests that read private files"): run by ./run_tests.sh --fast and by the CI.

  - ThePaths: `present`, `private_text` and `require` on a made-up tree: a file that is there is read, a file that is not is None, and `require` ends the test that asks in a skip that names the file;
  - TheSkips: `needs` skips a test or a class when any of its files is missing, and says which ones (and only those); with every file there the test runs;
  - TheRealTree: in the work repository (the tree that has export/classify.py) every file that a test of tests/scripts names in `needs`, `present` or `private_text` is there, so that nothing is skipped in the
    tree where nothing is private; the public repository has no export/ and the check is not made there.
"""
import ast
import glob
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import private_files  # noqa: E402

REPO = os.path.abspath(os.path.join(HERE, "..", ".."))


class MadeUpTree(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        for name, text in (("web/page.html", "<p>a page</p>"), ("Dockerfile", "FROM scratch\n")):
            path = os.path.join(self.tmp.name, *name.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        self.saved = private_files.REPO
        private_files.REPO = self.tmp.name

    def tearDown(self):
        private_files.REPO = self.saved
        self.tmp.cleanup()


class ThePaths(MadeUpTree):
    def test_a_file_that_is_there_is_read_and_one_that_is_not_is_none(self):
        self.assertTrue(private_files.present("web/page.html"))
        self.assertFalse(private_files.present("web/other.html"))
        self.assertFalse(private_files.present("web"), "a folder is no file")
        self.assertEqual(private_files.private_text("web", "page.html"), "<p>a page</p>")
        self.assertIsNone(private_files.private_text("web", "other.html"))

    def test_require_gives_the_text_or_skips_the_test_that_asks_and_names_the_file(self):
        self.assertEqual(private_files.require("Dockerfile"), "FROM scratch\n")
        with self.assertRaises(unittest.SkipTest) as skipped:
            private_files.require("web", "lobby.html")
        self.assertIn("web/lobby.html", str(skipped.exception))
        self.assertIn("private", str(skipped.exception))


class TheSkips(MadeUpTree):
    def run_case(self, case):
        result = unittest.TestResult()
        unittest.defaultTestLoader.loadTestsFromTestCase(case).run(result)
        return result

    def test_a_test_runs_when_every_file_is_there_and_is_skipped_with_the_missing_ones_named_when_one_is_not(self):
        class Cases(unittest.TestCase):
            @private_files.needs("Dockerfile", "web/page.html")
            def test_all_there(self):
                pass

            @private_files.needs("Dockerfile", "web/lobby.html", "docker/nginx.conf")
            def test_two_missing(self):
                self.fail("it must not run")
        result = self.run_case(Cases)
        self.assertEqual((result.testsRun, len(result.skipped), len(result.failures), len(result.errors)), (2, 1, 0, 0))
        reason = result.skipped[0][1]
        self.assertIn("web/lobby.html", reason)
        self.assertIn("docker/nginx.conf", reason)
        self.assertNotIn("Dockerfile", reason)

    def test_a_class_is_skipped_as_a_whole(self):
        @private_files.needs("web/lobby.html")
        class Whole(unittest.TestCase):
            def test_one(self):
                self.fail("it must not run")

            def test_two(self):
                self.fail("it must not run")
        result = self.run_case(Whole)
        self.assertEqual((result.testsRun, len(result.skipped), len(result.failures)), (2, 2, 0))

    def test_a_test_that_asks_for_a_file_inside_is_skipped_when_there_is_none(self):
        class Inside(unittest.TestCase):
            def test_asks(self):
                private_files.require("web", "lobby.html")
                self.fail("it must not run past the skip")
        result = self.run_case(Inside)
        self.assertEqual((len(result.skipped), len(result.failures), len(result.errors)), (1, 0, 0))


@unittest.skipUnless(os.path.isfile(os.path.join(REPO, "export", "classify.py")), "the public repository has no export/: nothing is private there")
class TheRealTree(unittest.TestCase):
    def named_files(self):
        """[(test file, path)] of every constant path that a file of tests/scripts gives to needs(), present() or private_text()"""
        found = []
        for path in sorted(glob.glob(os.path.join(HERE, "*.py"))):
            if os.path.basename(path) == "test_private_files.py":
                continue
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read(), path)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else ""
                parts = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                if len(parts) != len(node.args):
                    continue                                                    # (a path that is worked out: *names, a variable)
                if name in ("needs", "present") and parts:
                    found += [(os.path.basename(path), p) for p in parts]
                elif name in ("private_text", "require") and parts:
                    found.append((os.path.basename(path), "/".join(parts)))
        return found

    def test_every_file_that_a_test_may_skip_for_is_in_the_work_repository(self):
        named = self.named_files()
        self.assertGreater(len(named), 30, "the tests that need the site's files: found %d" % len(named))
        missing = [(test, path) for test, path in named if not os.path.isfile(os.path.join(REPO, *path.split("/")))]
        self.assertEqual(missing, [], "a test that names a file that this tree does not have is skipped here, where nothing is private")


if __name__ == "__main__":
    unittest.main()

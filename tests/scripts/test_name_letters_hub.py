#!/usr/bin/env python3
"""The table of the letters of a name at its home, the hub's module (docs/HUB_NICKNAMES.md, "The letters"): the game's table and the page's block are made from it by tools/gen_name_letters.py
(tools/gen_name_letters_private.py says where it is), and the hub reads it for the names of its people. tests/scripts/test_name_letters.py holds the two copies, the font and the page, and runs in
both trees; this file holds what needs the home of the table."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hub import name_letters  # noqa: E402
import gen_name_letters  # noqa: E402
import test_name_letters as public  # noqa: E402  (the font reader and the committed table)

GENERATOR = public.GENERATOR


class TheHome(unittest.TestCase):
    def test_the_generator_reads_the_table_of_the_hub_and_it_is_the_committed_one(self):
        rows = gen_name_letters.table(REPO)
        self.assertEqual(rows, public.committed_rows())
        expected = [(first, last) for ranges in name_letters.ALPHABETS.values() for first, last in ranges]
        self.assertEqual(sorted((first, last) for first, last, _, _ in rows), sorted(expected))

    def test_a_table_of_the_hub_that_overlaps_itself_is_refused(self):
        with tempfile.TemporaryDirectory() as root:
            for rel in (gen_name_letters.INC, gen_name_letters.JS, "hub/name_letters.py", "hub/__init__.py"):
                os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
                shutil.copy(os.path.join(REPO, rel), os.path.join(root, rel))
            self.assertEqual(subprocess.run([sys.executable, GENERATOR, "--check", "--root", root], capture_output=True).returncode, 0)
            module = os.path.join(root, "hub", "name_letters.py")
            with open(module, encoding="utf-8") as f:
                text = f.read()
            with open(module, "w", encoding="utf-8") as f:
                f.write(text.replace("(0x61, 0x7A),", "(0x61, 0x7A), (0x70, 0x72),"))           # a range that overlaps another
            run = subprocess.run([sys.executable, GENERATOR, "--check", "--root", root], capture_output=True, text=True)
            self.assertEqual(run.returncode, 1)
            self.assertIn("overlap", run.stderr)

    def test_a_copy_that_differs_from_the_table_of_the_hub_fails_the_check_and_the_generator_mends_it(self):
        with tempfile.TemporaryDirectory() as root:
            for rel in (gen_name_letters.INC, gen_name_letters.JS, "hub/name_letters.py", "hub/__init__.py"):
                os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
                shutil.copy(os.path.join(REPO, rel), os.path.join(root, rel))
            path = os.path.join(root, gen_name_letters.INC)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.replace("{0x41, 0x5A, 0}", "{0x41, 0x5B, 0}"))
            self.assertEqual(subprocess.run([sys.executable, GENERATOR, "--check", "--root", root], capture_output=True).returncode, 1)
            subprocess.run([sys.executable, GENERATOR, "--root", root], capture_output=True, check=True)
            self.assertEqual(subprocess.run([sys.executable, GENERATOR, "--check", "--root", root], capture_output=True).returncode, 0)
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), text, "the hub's table wins over a hand-edited copy")


class TheHubsReaders(unittest.TestCase):
    def test_the_digits_are_drawn_by_the_font_and_the_letters_are_told_by_alphabet(self):
        drawn = public.font_code_points(public.FONT)
        for ch in name_letters.DIGITS:
            self.assertIn(ord(ch), drawn)
        self.assertEqual(name_letters.alphabet("a"), "latin")
        self.assertEqual(name_letters.alphabet("Ж"), "cyrillic")
        self.assertIsNone(name_letters.alphabet("3"))
        self.assertTrue(name_letters.is_digit("7") and not name_letters.is_digit("٣") and not name_letters.is_digit("77"))


if __name__ == "__main__":
    unittest.main()

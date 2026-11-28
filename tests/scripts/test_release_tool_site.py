#!/usr/bin/env python3
"""The refusal that tools/release.py makes with the site's reader of the changelog (tools/changelog_to_html.py): a line under "For players" or "Fixes" names nothing of the operator's side, because the
site's "What's new" window shows those two labels to everybody. tests/scripts/test_release_tool.py holds the rest of the tool, and runs in both trees (a tree without the site's reader makes no such refusal)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_release_tool as base  # noqa: E402  (the scratch repositories of the tool's tests)


class Refusal(base.Scratch):
    def test_a_line_for_players_that_names_the_operators_side_is_refused_and_one_for_operators_is_not(self):
        for line in ("**The admin page has a tab.** It lists the bots.", "**A setting.** Set `ANTS_SOME_SETTING=0` to switch it off.", "The database moves to schema 9.", "**For the site's admins:** the administration page says why it is closed."):
            self.make(base.CHANGELOG % {"draft": "## Next\n\n**For players:**\n- fine\n- %s\n\n" % line})
            before = self.snapshot()
            result = self.release("1.3.0", "x")
            self.assertEqual(result.returncode, 2, line)
            self.assertIn("For operators", result.stderr, line)
            self.assertEqual(self.snapshot(), before, line)
        self.make(base.CHANGELOG % {"draft": "## Next\n\n**Fixes:**\n- a fix for the database\n\n"})
        self.assertEqual(self.release("1.3.0", "x").returncode, 2)                      # (the same two labels: Fixes is shown too)
        self.make(base.CHANGELOG % {"draft": "## Next\n\n**For players:**\n- fine\n\n**Rules / network:** none. The database moves to schema 9.\n\n**For operators:**\n- The administration page has a tab; set `ANTS_SOME_SETTING=0`.\n\n"})
        result = self.release("1.3.0", "x")
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()

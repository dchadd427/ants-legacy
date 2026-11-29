#!/usr/bin/env python3
"""The parts of the hygiene check that name files that only the working repository has: the places that keep the older spelling of a record's key (tools/hygiene_private.py), the vendored code
beside our own files, and the container lines of .github/CODEOWNERS. tests/scripts/test_hygiene.py holds the check itself, on made-up trees and on the public tables, and runs in both trees."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
import check_hygiene as ch  # noqa: E402
import hygiene_private as private  # noqa: E402
from test_hygiene import Tree  # noqa: E402  (the helper that makes a made-up tree)


class TheTables(unittest.TestCase):
    def test_the_check_reads_the_private_tables_and_keeps_its_own(self):
        for rel, patterns in private.SPELLING_KEPT.items():
            self.assertEqual(ch.SPELLING_KEPT[rel], patterns, rel)
        self.assertTrue(set(private.VENDORED_CODE) <= ch.VENDORED_CODE)
        for rel in ("include/ants_net/protocol.hpp", "tests/test_net/test_lockstep_protocols.cpp"):
            self.assertIn(rel, ch.SPELLING_KEPT)
            self.assertNotIn(rel, private.SPELLING_KEPT, "a place of the public files is in check_hygiene.py, once")


class Spelling(Tree):
    UK = "col" + "our"          # (the test file passes the check itself)

    def test_the_older_spelling_passes_only_in_the_places_that_still_have_it(self):
        uk = self.UK
        page_forms = ['"%s": "Green"' % uk, "seat['%s']" % uk, "`%s` (`all`)" % uk, "/history?%s=blue" % uk, "seat.%s" % uk]
        self.put("web/history_page.js", "\n".join(page_forms) + "\n")                    # the pages' fallback: the key, the parameter, the property
        self.put("src/ants_server/history_record.cpp", 'o.set("%s", x);\n' % uk)           # the deprecated key, written
        self.put("docs/private/REPLAYS_SERVER.md", "`%s=black` and `\"%s\"`\n" % (uk, uk))
        self.assertEqual(ch.check_spelling(self.root, self.files()), [])
        self.put("src/ants_server/control_history.cpp", "bool x = q.%s == 1;\n" % uk)       # a property is not kept here (only the quoted name and the parameter)
        self.put("src/ants_server/history_record.cpp", 'o.set("%s", x);\n// and %s=blue\n' % (uk, uk))   # nor is the parameter in the record's writer
        for rel in ("web/match.html", "web/matches.html", "web/replay_page.js", "src/ants_net/x.cpp"):    # the readers that now say color
            self.put(rel, "\n".join(page_forms) + "\n")
        out = ch.check_spelling(self.root, self.files())
        self.assertEqual(len(out), 2 + 4 * len(page_forms))
        self.assertTrue(all(o.split(":")[0] != "web/history_page.js" for o in out))

    def test_the_wire_notice_is_kept_in_the_lobby_page_and_its_tests_only(self):
        notice = "This map cannot be played with these %ss." % self.UK
        for rel in ("include/ants_net/protocol.hpp", "web/front/lobby_rules.js", "tests/scripts/test_web_lobby_rules.py", "tests/scripts/web_lobby_rules_check.js"):
            self.put(rel, notice + "\n")
        self.assertEqual(ch.check_spelling(self.root, self.files()), [])
        self.put("web/lobby.html", notice + "\n")                                         # the notice is not allowed in a page that does not compare with it
        self.assertEqual([x.split(":")[0] for x in ch.check_spelling(self.root, self.files())], ["web/lobby.html"])


class Vendored(Tree):
    OTHER, SESSION, TRAILER = "the other " + "thread", "Claude-" + "Session", "Co-Authored" + "-By"       # (the words of check 3, built so that this file passes its own check)

    def test_the_vendored_files_are_skipped_and_our_own_beside_them_are_checked(self):
        self.put("third_party/sqlite/sqlite3.c", "/* %s */\n" % self.OTHER)
        self.put("third_party/sqlite/sqlite3.h", "/* %s */\n" % self.OTHER)
        self.assertEqual(ch.check_forbidden(self.root, self.files(), allowed=set()), [])
        self.put("third_party/sqlite/README.md", "see %s\n" % self.SESSION)
        self.put("third_party/sqlite/CMakeLists.txt", "# %s\n" % self.TRAILER)
        self.assertEqual(len(ch.check_forbidden(self.root, self.files(), allowed=set())), 2)


class TheOwners(unittest.TestCase):
    def test_the_container_and_deploy_files_have_a_line_of_their_own(self):
        with open(os.path.join(ROOT, ".github", "CODEOWNERS"), encoding="utf-8") as f:
            rules = [line.split() for line in f.read().splitlines() if line.strip() and not line.startswith("#")]
        for pattern in ("/docker/", "/Dockerfile*", "/docker-compose*.yml"):
            self.assertIn(pattern, [r[0] for r in rules])


if __name__ == "__main__":
    unittest.main()

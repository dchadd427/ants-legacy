#!/usr/bin/env python3
"""The Map Maker's script that sends maps to a site (web/front/mapmaker_submit.js; run by ./run_tests.sh --fast and by the CI of the whole tree). It is the site's part of the page: the public game page and Map
Maker name nothing of it (tests/scripts/test_web_seam.py), and what is checked here is the script and its two halves of the rules:

  - what it may call: a map goes to the admin's queue, the list is read, a waiting map is withdrawn: nothing else, nothing of the admin's side or the lobby's lists, and text is only ever text;
  - the way it fills the tags of a card and a row (the Map Maker's own `env.tags`);
  - the page's copy of the rules for a maker's name is held to the server's (src/ants_server/map_names.cpp): the same look-alike letters, reserved words, accents and link marks.
The node checks of the script itself and their broken copies are in tests/scripts/test_web_mapmaker.py (ThePage), which skips them in a tree that has no such script.
"""
import json
import os
import re
import shutil
import subprocess
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
FRONT = os.path.join(REPO, "web", "front")
NODE = shutil.which("node")


def read(*parts):
    with open(os.path.join(REPO, *parts), encoding="utf-8") as f:
        return f.read()


class TheScriptThatSendsMaps(unittest.TestCase):
    def test_a_player_never_publishes_and_nothing_can_be_replaced_by_the_script_that_sends_maps(self):
        submit = read("web", "front", "mapmaker_submit.js")
        # the calls: a map goes to the admin's queue (POST /submissions), the list is read (GET), a waiting map is withdrawn: nothing else, nothing of the admin's side or the lobby's lists
        self.assertEqual(sorted(re.findall(r"calls\('(GET|POST|PUT|DELETE|PATCH)', ([^,]+),", submit)), [("GET", "'/submissions'"), ("GET", "'/submissions'"), ("POST", "'/submissions' + q"), ("POST", "'/submissions/' + enc(rec.id) + '/withdraw'")])
        self.assertNotRegex(submit, r"/admin|/maps|PUT|DELETE|PATCH|innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|new Function|localStorage|sessionStorage", "the admin page and the lists are not touched, and text is text")
        self.assertIn("function enc(t) { return encodeURIComponent(t); }", submit, "a space is %20 and a plus stays a plus")
        self.assertIn("var ready = works && !twin && !big && door !== 'off' && door !== 'checking' && !bad() && !sending;", submit, "the button works only for a map that the checker says works, when the door is on")
        self.assertIn("if (sending || bad() || !works) return;", submit)
        self.assertIn("own()[0], bytes, function (res)", submit, "a send never uses a token that came from a link")
        # a status link keeps the token in the fragment, never in a request line (the address loses it once it is taken in: the site's part of the page does that)
        self.assertIn("'#sent=' + tokens.join(',')", submit)

    def test_a_card_and_a_row_fill_their_tags_through_the_pages_own_function(self):
        submit = read("web", "front", "mapmaker_submit.js")
        self.assertIn("env.tags(tags, ", submit)
        self.assertIn("env.tags(tags, kind, cur.file.rules);", submit, "the card of Submit for approval")
        self.assertIn("file && file.rules);", submit, "a row of My submissions")

    def test_the_pages_rules_for_the_makers_name_are_the_servers(self):
        """The page's copy of the maker-name rules (mapmaker_submit.js: LOOK, makerProblem) is held to the server's (src/ants_server/map_names.cpp: kLookalikes, kWords): the same look-alike letters
        with the same Latin letters, the same reserved words, the same script ranges, the same bot rule and the same link marks"""
        cpp = read("src", "ants_server", "map_names.cpp")
        server = dict((chr(int(code, 16)), letter) for code, letter in re.findall(r"\{(0x[0-9A-F]{4}), '(\w)'\}", cpp))
        look = re.search(r"var LOOK = '([^']+)'", read("web", "front", "mapmaker_submit.js")).group(1)
        self.assertEqual(len(look) % 2, 0)
        page = dict((look[i], look[i + 1].lower()) for i in range(0, len(look), 2))      # (the page lower-cases the whole name afterwards)
        self.assertEqual(len(page) * 2, len(look), "a letter twice in LOOK")
        self.assertEqual(page, server, "the look-alike letters of the page and of the server")
        self.assertGreaterEqual(len(server), 40)
        words = re.search(r"kWords\[\] = \{([^}]+)\}", cpp).group(1)
        server_words = re.findall(r'"(\w+)"', words)
        page_words = re.search(r"\^\(the\)\?\(([a-z|]+)\)\$", read("web", "front", "mapmaker_submit.js")).group(1).split("|")
        self.assertEqual(sorted(page_words), sorted(server_words), "the reserved words")
        self.assertEqual(len(server_words), 11)
        # the accents: the server's table (U+00C0 .. U+017F) is the page's rule (NFD without the marks, and the strokes of ACCENTS) on every one of those characters
        table = re.search(r'const char kAccents\[\] = "([^"]+)";', cpp).group(1)
        self.assertEqual(len(table), 0x180 - 0xC0)
        probe = "".join(chr(c) for c in range(0xC0, 0x180))
        done = subprocess.run([NODE, "-e", "const S = require(%s); const o = []; for (const c of %s) o.push(S.skeletons(c)[0] || '.'); console.log(JSON.stringify(o));" %
                               (json.dumps(os.path.join(FRONT, "mapmaker_submit.js")), json.dumps(probe))], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        page_table = "".join("." if x == "." else ("?" if ord(x[0]) >= 0x80 else x) for x in json.loads(done.stdout))
        expected = "".join("." if t == "." else ("i" if t == "l" else t) for t in table)          # (the page's "l" is "i" too)
        self.assertEqual(page_table.replace("?", "."), expected, "the accents of the page and of the server")
        # the digits that look like letters, and the "l"
        self.assertIn('"oi eas"', cpp)
        self.assertIn("'oi eas'", read("web", "front", "mapmaker_submit.js"))
        # the link marks are the same text in both
        self.assertIn('lower.find("://")', cpp)
        self.assertIn('lower.find("www.")', cpp)
        self.assertIn('lower.find("```")', cpp)


if __name__ == "__main__":
    unittest.main()

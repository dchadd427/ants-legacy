"""The tables of tools/check_hygiene.py that name files that only the working repository has. Data only: check_hygiene.py reads this file when it is there and adds its entries to its own
tables, so that a tree without these files (the public one) has the tables of the public files and nothing else; tests/scripts/test_hygiene_private.py holds this file to the files it names.

SPELLING_KEPT   file -> patterns that may keep the British word on a line (the same table as in check_hygiene.py; the word is built from two halves, so that this file passes its own check)
VENDORED_CODE   the files of other people's code that are copied unchanged and are not looked at for the words of check 3 (a project's own comments may use them)
LINKS_READ_ELSEWHERE   the folders whose documents are the public versions of other files (the export's overlay): they stand at another place in the exported tree, which checks their links there
"""
import re

BRITISH = "col" + "our"
_NOTICE = re.escape("This map cannot be played with these %ss." % BRITISH)    # the wire notice again (check_hygiene.py has it for the public files): the lobby page compares with it
# The British forms that still exist, each by place so that `x = q.<word>` anywhere else is found: the older spelling is accepted and written for one release (docs/private/REPLAYS_SERVER.md, "The match history")
_QUOTED = r"""["'`]%s["'`]""" % BRITISH      # the key "<word>" of a seat in a match record (written next to color, read by the pages when color is missing), and the older parameter's name in code and prose
_PARAM = r"\b%s=" % BRITISH                  # the query parameter <word>= of GET /history (still accepted), in the server, its tests and the notes
_PROP = r"\.%s\b" % BRITISH                 # the same key read as a property
_OBJKEY = r"\b%s:" % BRITISH                 # ... or written as an object key (a test's older record)

SPELLING_KEPT = {
    # the wire notice: the lobby page that compares with it, and the tests that pin it
    "web/front/lobby_rules.js": [_NOTICE], "tests/scripts/test_web_lobby_rules.py": [_NOTICE], "tests/scripts/web_lobby_rules_check.js": [_NOTICE],
    # the older spelling of the history's color: the alias in the query, the deprecated key of a record, the pages' fallback, the note, and the tests of each
    "src/ants_server/control_history.cpp": [_QUOTED, _PARAM], "src/ants_server/history_record.cpp": [_QUOTED], "include/ants_server/control.hpp": [_PARAM],
    "docker/nginx.conf": [_PARAM], "web/history_page.js": [_QUOTED, _PARAM, _PROP], "docs/private/REPLAYS_SERVER.md": [_QUOTED, _PARAM],
    "tests/test_server/test_history_record.cpp": [_QUOTED], "tests/test_server/test_history_store.cpp": [_QUOTED, _PARAM],
    "tests/test_server/test_history_service.cpp": [_QUOTED, _PARAM],
    "tests/scripts/test_nginx_history.py": [_QUOTED, _PARAM], "tests/scripts/web_history_check.js": [_PARAM, _OBJKEY],
    "tests/scripts/web_matches_check.py": [_QUOTED], "tests/scripts/test_web_matches.py": [_PROP, _QUOTED],
}

VENDORED_CODE = {"third_party/sqlite/sqlite3.c", "third_party/sqlite/sqlite3.h"}

LINKS_READ_ELSEWHERE = ("export/overlay/",)

"""The size numbers of documents, code files and web downloads, in one place. Data only: tools/check_hygiene.py and the tests that need a limit import it.

Documents and code files have a soft policy. A base size, and three fractions of it:
  target  (75%)   what a file aims at; only `check_hygiene.py --list` shows the files over it, and documents get a warning from here
  split   (90%)   a warning on the pull request: split the file by topic now
  cap     (125%)  the safety cap: the only fraction that fails the check
A document is measured in bytes, a code file in lines. Nothing is a ledger: no file has a number of its own, and a file is never trimmed or joined to fit (AGENTS.md, rule 10).
"""

TARGET_PERCENT = 75
SPLIT_PERCENT = 90
CAP_PERCENT = 125

# why 100 KiB: a page that a person reads in one sitting and an agent reads in one file read (about 25,000 tokens of this prose)
DOC_BASE_BYTES = 100 * 1024
# why 1,500 and 2,500: a file that one person can hold in mind; a test file is longer because it is a list of small cases
PRODUCTION_BASE_LINES = 1500
TEST_BASE_LINES = 2500
# code files warn from the split line only (from the target, about 50 files would be listed); documents warn from the target
CODE_WARNS_FROM_PERCENT = SPLIT_PERCENT

# GitHub shows at most 10 warning annotations of one step: the hygiene check prints at most this many (the worst files first)
ANNOTATION_LIMIT = 10

# why 2,000: agent readers may cut a line longer than this; a long line is a warning (reflow it in a change that moves no text)
DOC_LINE_WARN_CHARACTERS = 2000

# Files over the safety cap that wait for their split. Names only: no number. They warn instead of failing; a name fails when its file is gone or no longer over the cap,
# and each split removes its name. The set and the code that reads it are deleted when it is empty.
SPLIT_PENDING = frozenset({
    "docs/GAME_REVERSE_ENGINEERING.md",
    "docs/NETWORK_PORT.md",
    "web/shell.html",
    "tools/map_sweep.cpp",
})

# Web byte budgets (tests/scripts/test_web_*). A budget is a promise about what a player downloads, so it stays an exact failure: a file over it fails its test.
# The rule: the measured size plus about 10%, rounded up (to 50,000 from 1,000,000, to 5,000 from 100,000, to 500 from 10,000, else to 100). A raise is a one-number edit with
# its reason in the commit message; no story is kept here.
WAKE_LOCK_BUDGET, WAKE_LOCK_GZIP_BUDGET = 8_100, 2_900   # the screen lock of a match and a replay (web/wake_lock.js)
P2P_BUDGET, P2P_GZIP_BUDGET = 17_500, 5_600             # the data channels to the other players (web/p2p.js)
TOUCH_KEYS_BUDGET, TOUCH_KEYS_GZIP_BUDGET = 35_700, 11_200   # the hotkey buttons of a touch screen, with the Shift button (web/touch_keys.js and web/touch_keys.css together)
# the script that asks for the name of the person who plays (web/front/player_name.js)
SCRIPT_BUDGET, SCRIPT_GZIP_BUDGET = 17_000, 5_600
# the installable web app (web/app/, web/manifest.webmanifest): the four icons together (measured 5,922 bytes: the original game's icon, 12 colors and fine detail), and the manifest (measured 1,166, revalidated on every visit)
APP_ICONS_BUDGET = 6_500
# the browser-tab icon (web/favicon.png 527 bytes + web/favicon.ico 1,530 bytes: the original game's icon at 32 and 64 px)
FAVICON_BUDGET = 2_300
APP_MANIFEST_BUDGET = 1_300
# the game page's part of the bar (web/game_bar.js and web/game_bar.css together)
GAME_BAR_BUDGET, GAME_BAR_GZIP_BUDGET = 12_800, 4_250
# the update notice (web/update_notice.js and web/update_notice.css together: the strip and the "What's new" window that every page with the version stamped loads)
UPDATE_NOTICE_BUDGET, UPDATE_NOTICE_GZIP_BUDGET = 24_000, 7_900

# The budgets of the pages that only the working repository has are in tools/size_limits_private.py, the same kind of table: its names are added here when the file is there, and a tree without
# those pages has no such file.
try:
    from size_limits_private import *  # noqa: F401,F403
except ModuleNotFoundError as missing:
    if missing.name != "size_limits_private":
        raise

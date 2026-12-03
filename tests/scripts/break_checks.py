"""Which of the "break the code on purpose" classes of the python tests have to run in CI (not a test file; read by tests/scripts/run_python_tests.py --breaks-since, held by
tests/scripts/test_break_checks.py). Such a class (its name says it: BREAK_NAME) changes a copy of a file on purpose, in many places, one at a time, and asserts that its checks fail. Its result
changes only when a file that it reads changes, so CI runs it only when one did: MAP names, for each class, the files that it checks, its own test file and its lists of mutants.

It fails safe: a class that is not in MAP runs; with no base, a base that git cannot find, a failed or an empty diff, every class runs (a manual run of CI has no base); a change of
MACHINERY, which chooses and runs the checks and is the machine that they run on, runs every one. A plain ./run_tests.sh (no --breaks-since) runs them all. Nothing runs them all by itself from time to
time: what changes on the machine without a change of a file (the packages that a job installs with apt-get) is seen by a run by hand.

A pattern is that of export/classify.py: `**` any depth, `*` any run of characters but `/`, `?` one character.
"""
import os
import re
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(REPO, "export"))
from classify import glob_to_regex  # noqa: E402

BREAK_NAME = re.compile(r"Mutant|NotVacuous")

MACHINERY = (".github/workflows/**", "tests/scripts/break_checks.py", "tests/scripts/run_python_tests.py", "tests/scripts/costs_private.py", "tests/scripts/mutant_shard.py",
             "tests/scripts/mutant_specs.py", "tests/scripts/private_files.py", "tools/private/runner/Dockerfile")      # (the last: the pin of the runner's image, which has node, python and the compiler)

# The pages of the site and of the game, as the checks of the front page copy and read them
PAGES = ("web/*.html", "web/*.js", "web/*.css", "web/front/*.js", "web/front/*.css", "web/home/*", "web/site/*")
# What the checks of the front page run on and read besides the pages: the fake browser and its stand-ins, the byte budgets, the lists of what the image carries
RIG = ("tests/scripts/web_page_harness.js", "tests/scripts/quiet_time.js", "tests/scripts/fake_hub.js", "tests/scripts/fake_media.js", "tests/scripts/mini_websocket.js",
       "tools/size_limits*.py", "Dockerfile", "build_web.sh", "build_site.sh")
MAPMAKER_NODE = ("tests/scripts/web_mapmaker_bail.js", "tests/scripts/web_mapmaker_fake_dom.js", "tests/scripts/web_mapmaker_extended.js", "tests/scripts/quiet_time.js")
# The byte budgets that the module of a class reads; and what test_web_wake_lock loads, for the modules that take their helpers from it
SIZES = ("tools/size_limits*.py",)
WAKE_LOCK_HELPERS = ("tests/scripts/test_web_wake_lock.py", "tools/web_without_docker.py") + SIZES
# What the checks of the pages in a real browser load (they skip where there is none)
BROWSER_RIG = ("tests/scripts/browser_process.py", "tests/scripts/devtools_client.py", "tests/scripts/quick_http.py", "tests/scripts/web_aspect_check.py")


def home(test, data, *more):
    """the inputs of a class of the front page's checks: its test file, its list of mutants (NAME for tests/data/NAME_mutants.json), every check of the front page, the pages and the rig"""
    return ("tests/scripts/%s.py" % test, "tests/data/%s*mutants.json" % data, "tests/scripts/web_home_*") + PAGES + RIG + more


def lobby_net(data):
    """the inputs of one of the four classes of test_web_lobby_net (they copy the same files)"""
    return ("tests/scripts/test_web_lobby_net.py", "tests/data/%s*mutants.json" % data, "tests/data/lobby_budget*mutants.json", "tests/scripts/web_lobby_*", "tests/scripts/web_name_check.js",
            "tests/scripts/test_web_lobby_*.py", "tests/data/lobby_messages.txt", "include/ants_net/flood.hpp") + PAGES + RIG


GAME_MENU = ("tests/scripts/test_web_game_menu.py", "tests/data/game_menu*mutants.json", "web/shell.html", "web/game_menu.*", "web/shapes.js", "web/shape_picker.js",
             "tests/scripts/web_game_menu_check.js", "tests/data/game_menu_*.json")
MAP_CARD = home("test_web_home_screen", "map_card", "tests/data/home_screen*mutants.json", "tests/scripts/web_home_check.py", "tests/scripts/web_front_room.py", "tests/scripts/web_rejoin_check.py",
                "docker/nginx.conf", "docs/PLAY_IN_BROWSER.md", "docs/private/PLAY_IN_BROWSER_HOME.md", "docs/HOME_SCREEN.md", "tests/data/*.json", "Community-Maps/previews.json", *BROWSER_RIG)

MAP = {
    "test_bot_names.TheMutants": ("tests/scripts/test_bot_names.py", "web/front/bot_names.js", "tests/scripts/web_bot_names_check.js", "tools/bot_names.txt", "tools/gen_bot_names.py",
                                  "tests/data/bot_names_golden.txt", "tests/data/bot_label_cases.tsv"),
    "test_web_admin.TheChecksAreNotVacuous": ("tests/scripts/test_web_admin.py", "tests/scripts/web_admin_check.js", "tests/scripts/quiet_time.js",
                                              "tests/scripts/web_analytics_fixture.js", "tests/scripts/web_mapmaker_fake_dom.js",
                                              "web/admin.css", "web/admin_page.js", "web/admin_bots.js", "web/admin_analytics.js", "web/admin_map_pick.js", "web/local_time.js"),
    "test_web_analytics.TheChecksAreNotVacuous": ("tests/scripts/test_web_analytics.py", "tests/data/web_analytics*mutants.json", "web/analytics.js", "web/admin_analytics.js",
                                                  "web/local_time.js", "tests/scripts/web_analytics_check.js", "tests/scripts/web_admin_analytics_check.js", "tests/scripts/site_pages.py",
                                                  "tools/changelog_to_html.py") + SIZES + MAPMAKER_NODE,
    "test_web_edge.TheMouseSettingMutants": ("tests/scripts/test_web_edge.py", "tests/data/pointer_lock*mutants.json", "web/shell.html", "web/shapes.js", "web/front/name_letters.js",
                                             "tests/scripts/web_edge_check.js", "tests/scripts/web_menu_handover_check.js"),
    "test_web_game_bar.TheMutants": ("tests/scripts/test_web_game_bar.py", "tests/data/game_bar*mutants.json", "web/*.js", "web/*.css", "web/shell.html", "web/front/name_letters.js",
                                     "tests/scripts/web_game_bar_check.js", "tests/scripts/web_edge_check.js", "tools/size_limits*.py"),
    "test_web_game_menu.TheMutants": GAME_MENU,
    "test_web_game_menu.TheScrollingMutants": GAME_MENU,
    "test_web_game_menu.TheStyleMutants": GAME_MENU,
    "test_web_game_type.TheCheckIsNotVacuous": ("tests/scripts/test_web_game_type.py", "web/front/game_modes.js", "web/front/game_type.js", "tests/scripts/web_game_modes_check.js"),
    "test_web_home_alerts.TheChecksAreNotVacuous": home("test_web_home_alerts", "home_alerts", "tools/ci_light.sh"),
    "test_web_home_chat.TheChecksAreNotVacuous": home("test_web_home_chat", "home_chat", "tests/data/*.json", "docker/nginx.conf", "docs/HOME_CHAT.md", "docs/HOME_SCREEN.md",
                                                      "docs/HUB*.md", "hub/*.py", "tests/scripts/test_hub_text.py", "Community-Maps/previews.json"),
    "test_web_home_cmds.TheChecksAreNotVacuous": home("test_web_home_cmds", "home_cmds", "tests/data/*.json", "docs/HOME_CHAT.md"),
    "test_web_home_games.TheChecksAreNotVacuous": home("test_web_home_games", "home_games", "tests/scripts/web_lobby_rules_check.js", "tests/data/home_games_thumbs.json",
                                                       "Community-Maps/previews.json"),
    "test_web_home_height.TheChecksAreNotVacuous": ("tests/scripts/test_web_home_height.py", "tests/data/home_height*mutants.json", "web/home/home.js",
                                                    "tests/scripts/web_home_height_check.js") + SIZES,
    "test_web_home_images.TheChecksAreNotVacuous": home("test_web_home_images", "home_images", "tests/data/*.json"),
    "test_web_home_messages.TheChecksAreNotVacuous": home("test_web_home_messages", "home_messages", "tests/data/*.json"),
    "test_web_home_mod.TheChecksAreNotVacuous": home("test_web_home_mod", "home_mod", "tests/data/*.json"),
    "test_web_home_names.TheChecksAreNotVacuous": home("test_web_home_names", "home_names", "tools/ci_light.sh"),
    "test_web_home_players.TheChecksAreNotVacuous": home("test_web_home_players", "home_players", "tests/data/*.json", "docs/HOME_SCREEN.md"),
    "test_web_home_room.TheChecksAreNotVacuous": home("test_web_home_room", "home_room"),
    "test_web_home_screen.TheChecksAreNotVacuous": MAP_CARD,
    "test_web_home_screen.TheMapCardChecksAreNotVacuous": MAP_CARD,
    "test_web_home_split.TheChecksAreNotVacuous": home("test_web_home_split", "home_split"),
    "test_web_home_talk.TheChecksAreNotVacuous": home("test_web_home_talk", "home_talk", "tests/data/*.json", "docker/nginx.conf", "docs/HOME_CHAT.md", "docs/HUB*.md", "hub/*.py"),
    "test_web_hub_here.TheChecksAreNotVacuous": ("tests/scripts/test_web_hub_here.py", "tests/data/hub_here*mutants.json", "asset_catalog/index.html", "tests/scripts/site_pages.py",
                                                 "tests/scripts/web_hub_here_check.js") + PAGES + ("Dockerfile", "build_site.sh"),
    "test_web_likes.TheChecksAreNotVacuous": ("tests/scripts/test_web_likes.py", "tests/data/replay_likes*mutants.json", "web/replay_likes.js", "web/history_page.js",
                                              "tests/scripts/web_likes_check.js", "tests/scripts/web_history_check.js") + WAKE_LOCK_HELPERS,
    "test_web_lobby.TheCheckIsNotVacuous": ("tests/scripts/test_web_lobby.py", "tests/scripts/web_lobby_check.js", "web/lobby.html", "web/shell.html", "web/map_files.js", "web/shapes.js",
                                            "web/front/*", "Original-Ants/Maps/**"),
    "test_web_lobby_chat.TheChecksAreNotVacuous": ("tests/scripts/test_web_lobby_chat.py", "tests/data/lobby_chat*mutants.json", "tests/scripts/web_lobby_*", "tests/scripts/web_home_*",
                                                   "tests/data/*.json", "tests/data/lobby_messages.txt", "include/ants_net/flood.hpp", "Community-Maps/previews.json") + PAGES + RIG,
    "test_web_lobby_net.TheBudgetChecksAreNotVacuous": lobby_net("lobby_budget"),
    "test_web_lobby_net.ThePublicRoomChecksAreNotVacuous": lobby_net("public_rooms"),
    "test_web_lobby_net.TheReadyChecksAreNotVacuous": lobby_net("ready_up"),
    "test_web_lobby_net.TheReturnChecksAreNotVacuous": lobby_net("lobby_return"),
    "test_web_lobby_rules.TheCheckIsNotVacuous": ("tests/scripts/test_web_lobby_rules.py", "tests/scripts/web_lobby_rules_check.js", "web/front/*", "web/lobby.html", "web/shell.html",
                                                  "Original-Ants/Maps/**", "include/ants_net/protocol.hpp", "tests/data/ping_quality_table.json"),
    "test_web_local_time.TheMutantsAreNoticed": ("tests/scripts/test_web_local_time.py", "tests/data/local_time*mutants.json", "web/local_time.js", "tests/scripts/web_local_time_check.js"),
    "test_web_map_maker_link.TheChecksAreNotVacuous": ("tests/scripts/test_web_map_maker_link.py", "tests/data/map_maker_link*mutants.json", "web/lobby.html", "web/rejoin_key.js",
                                                       "web/front/map_maker_link.js"),
    "test_web_mapmaker_ai.TheChecksAreNotVacuous": ("tests/scripts/test_web_mapmaker_ai.py", "tests/data/mapmaker_ai*mutants.json", "tests/scripts/web_mapmaker_ai_check.js",
                                                    "tests/scripts/test_web_game.py", "web/front/*.js", "web/local_time.js", "hub/aitools.py", "Original-Ants/Maps/**") + MAPMAKER_NODE,
    "test_web_mapmaker_fill.TheChecksAreNotVacuous": ("tests/scripts/test_web_mapmaker_fill.py", "tests/data/mapmaker_fill*mutants.json", "tests/scripts/web_mapmaker_fill_check.js",
                                                      "web/front/*.js", "web/local_time.js", "Original-Ants/Maps/**", "Community-Maps/**") + MAPMAKER_NODE,
    "test_web_player_name.TheChecksAreNotVacuous": ("tests/scripts/test_web_player_name.py", "tests/data/player_name*mutants.json", "tests/scripts/web_*name*", "tests/scripts/web_lobby_*",
                                                    "tests/scripts/web_home_*", "tests/data/*.json", "tests/data/*.txt", "include/ants_net/*.hpp", "Original-Ants/Maps/**") + PAGES + RIG,
    "test_web_plays.TheChecksAreNotVacuous": ("tests/scripts/test_web_plays.py", "tests/data/replay_plays*mutants.json", "web/replay_plays.js", "web/shell.html", "web/history_page.js",
                                              "include/ants_app/replay_view.hpp", "web/site/site_hooks.js", "tests/scripts/web_plays_check.js") + WAKE_LOCK_HELPERS,
    "test_web_rematch.TheChecksAreNotVacuous": ("tests/scripts/test_web_rematch.py", "tests/data/rematch*mutants.json", "tests/scripts/web_rematch*", "tests/scripts/web_lobby_*",
                                                "tests/scripts/web_name_check.js", "tests/data/*.json", "tests/data/*.txt", "include/ants_net/*.hpp") + PAGES + RIG,
    "test_web_replay_bar.TheChecksAreNotVacuous": ("tests/scripts/test_web_replay_bar.py", "tests/data/replay_bar_hide*mutants.json", "web/replay_page.js", "web/shell.html",
                                                   "docs/REPLAYS.md", "tools/check_hygiene.py", "tools/hygiene_private.py", "tests/scripts/web_replay_bar_check.js", "tests/scripts/web_replay_check.js",
                                                   "tests/scripts/quiet_time.js", "web/local_time.js") + SIZES,
    "test_web_replay_open.TheChecksAreNotVacuous": ("tests/scripts/test_web_replay_open.py", "tests/data/replay_open*mutants.json", "web/*.js", "web/*.html", "web/*.css",
                                                    "docs/REPLAYS.md", "docs/ARCHITECTURE.md", "tools/check_hygiene.py", ".gitattributes", "include/ants_replay/replay.hpp",
                                                    "src/ants_replay/player.cpp", "src/ants_sim/movement_tables_data.inc", "tests/scripts/web_replay_open_check.js",
                                                    "tests/scripts/web_map_files_check.js", "tests/scripts/replay_file_tools.js", "tests/scripts/web_seam_check.js",
                                                    "tests/scripts/site_pages.py", "tools/hygiene_private.py", "tests/data/replay_*", "Original-Ants/Maps/**", "Community-Maps/**") + SIZES,
    "test_web_room_fog.TheChecksAreNotVacuous": ("tests/scripts/test_web_room_fog.py", "tests/data/room_fog*mutants.json", "web/**", "tests/scripts/*.js", "tests/data/lobby_messages.txt",
                                                 "tests/data/home_games_thumbs.json", "Community-Maps/previews.json", "include/ants_net/flood.hpp") + SIZES,
    "test_web_room_menus.TheChecksAreNotVacuous": ("tests/scripts/test_web_room_menus.py", "tests/data/room_menus*mutants.json", "web/front/seat_menu.js", "web/front/room_sheet.js",
                                                   "tests/scripts/web_room_menus_check.js"),
    "test_web_room_tiles.TheChecksAreNotVacuous": ("tests/scripts/test_web_room_tiles.py", "tests/data/room_tiles*mutants.json", "web/**", "tests/scripts/*.js",
                                                   "tests/data/lobby_messages.txt", "tests/data/home_games_thumbs.json", "Community-Maps/previews.json",
                                                   "include/ants_net/flood.hpp") + SIZES,
    "test_web_seam.TheChecksAreNotVacuous": ("tests/scripts/test_web_seam.py", "tests/data/seam_stub*mutants.json", "web/site_hooks.js", "web/shell.html", "web/front/mapmaker_app.js",
                                             "tests/scripts/web_seam_check.js"),
    "test_web_shapes.TheMutantsOfThePicker": ("tests/scripts/test_web_shapes.py", "tests/data/shape_picker*mutants.json", "web/shape_picker.js", "web/shapes.js",
                                              "tests/scripts/web_shape_picker_check.js"),
    "test_web_shapes.TheMutantsOfTheTable": ("tests/scripts/test_web_shapes.py", "tests/data/shape_table*mutants.json", "web/**", "src/**/*.cpp", "include/**/*.hpp", "Dockerfile",
                                             "build_web.sh", "tests/scripts/test_web_aspect_default.py", "tests/scripts/web_aspect_key_check.js", "tests/scripts/web_game_menu_check.js",
                                             "tests/scripts/web_shape_picker_check.js") + BROWSER_RIG,
    "test_web_site_hooks.TheChecksAreNotVacuous": ("tests/scripts/test_web_site_hooks.py", "tests/data/web_site_hooks*mutants.json", "web/site/*", "web/site_hooks.js",
                                                   "tests/scripts/web_site_hooks_check.js", "tests/scripts/site_pages.py", "tests/scripts/test_web_game.py") + WAKE_LOCK_HELPERS,
    "test_web_touch_keys.TheMutants": ("tests/scripts/test_web_touch_keys.py", "tests/data/touch_keys*mutants.json", "web/touch_keys.*", "web/game_menu.js", "web/shell.html",
                                       "web/shapes.js", "web/shape_picker.js", "web/front/name_letters.js", "tests/scripts/web_touch_keys*.js", "tests/scripts/web_edge_check.js",
                                       "tests/scripts/web_game_menu_check.js", "tests/data/game_menu_*.json") + SIZES,
    "test_web_update_notice.TheChecksAreNotVacuous": ("tests/scripts/test_web_update_notice.py", "tests/data/update_notice*mutants.json", "web/update_notice.js", "web/shell.html",
                                                     "tests/scripts/web_update_notice_check.js", "tools/changelog_to_html.py") + SIZES + MAPMAKER_NODE,
    "test_web_wake_lock.TheChecksAreNotVacuous": ("tests/scripts/test_web_wake_lock.py", "tests/data/wake_lock*mutants.json", "web/wake_lock.js", "web/shell.html",
                                                  "tests/scripts/web_wake_lock_check.js") + WAKE_LOCK_HELPERS,
}

_COMPILED = {}


def matches(pattern, path):
    rx = _COMPILED.get(pattern)
    if rx is None:
        rx = _COMPILED[pattern] = glob_to_regex(pattern)
    return bool(rx.match(path))


def is_break_check(label):
    """whether a group of run_python_tests.py (`module.Class`, with or without [K/N]) is a class that breaks the code on purpose"""
    name = label.split("[", 1)[0]
    return "." in name and bool(BREAK_NAME.search(name.split(".", 1)[1]))


def has_to_run(label, changed):
    """whether a group runs when the files `changed` changed: everything that is not in MAP does, every mapped class when MACHINERY changed, and a mapped class when a file of its entry did"""
    patterns = MAP.get(label.split("[", 1)[0])
    if patterns is None:
        return True
    return any(matches(pattern, path) for path in changed for pattern in patterns + MACHINERY)


def changed_since(base, repo=REPO):
    """(the files that differ between the merge base of `base` and HEAD, and this tree, None) or (None, why they cannot be known). An empty diff is not known either: a run that has
    nothing to compare with must not skip anything."""
    if not base:
        return None, "no base to compare with (a manual run, or a run that is not for a pull request)"

    def git(*args):
        return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, errors="surrogateescape")

    try:
        merge = git("merge-base", base, "HEAD")
        if merge.returncode != 0 or not merge.stdout.strip():
            return None, "git finds no merge base of %s and HEAD" % base
        diff = git("diff", "--name-only", "--no-renames", "--ignore-submodules=none", "-z", merge.stdout.strip(), "--")
        untracked = git("ls-files", "--others", "--exclude-standard", "-z")
    except OSError as error:
        return None, "git did not run: %s" % error
    if diff.returncode != 0 or untracked.returncode != 0:
        return None, "git could not list what changed since %s" % base
    changed = sorted(set(p for p in (diff.stdout + untracked.stdout).split("\0") if p))
    if not changed:
        return None, "git says that nothing changed since %s" % base
    return changed, None


def choose(work, base, repo=REPO):
    """(the groups of `work` [(label, dotted name)] that run, the lines that say what was left out or why nothing was)"""
    changed, why = changed_since(base, repo)
    if changed is None:
        return work, ["break checks: all of them run: %s" % why]
    kept = [w for w in work if not is_break_check(w[0]) or has_to_run(w[0], changed)]
    left = sorted(set(w[0].split("[", 1)[0] for w in work if w not in kept))
    lines = ["break checks: %d file(s) changed since %s; %d class(es) are left out, because nothing that they check changed%s" % (len(changed), base, len(left), ":" if left else "")]
    return kept, lines + ["    " + name for name in left]

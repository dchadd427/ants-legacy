# The files of the light kinds that a program of the jobs a light pull request skips reads, in the working repository. tools/ci_light.sh sources this file when it is there (a tree whose
# skipped jobs read no such file has none) and asks is_read_by_skipped_jobs PATH first: 0 when the path is one of them, so that a pull request that changes it gets the full checks.
# tests/scripts/test_ci_light_private.py finds the C++ tests and the shell suites that read a file of web/ or docs/ and fails when one is not listed here.

is_read_by_skipped_jobs() {    # is_read_by_skipped_jobs PATH
    case "$1" in
        # the pictures of the six original maps (ctest, on all three systems: test_map_list needs them) and the rules of the lobby page (the server script of the macOS job:
        # a grep and the page harness)
        web/front/lobby_rules.js | web/front/preview_*.png) return 0 ;;
        # the server script of the macOS job (tests/scripts/test_ants_server.sh): it reads the two pages, web_fill_check.js runs their code, and web_lobby_server_check.js and
        # web_lobby_handoff_check.js run the lobby page against the real server and the native game, and web_lobby_four_colors_check.js plays its four colors (with web_home_games_rig.js), in the fake browser of web_page_harness.js (shapes.js; the scripts of front/ and home/ that the
        # harness loads: the seat-key reader, the codec of the protocol, the name of the person, the chat, the rematch strip, the game modes and types, the map picker, Home and the Games list)
        web/lobby.html | web/shell.html | web/shapes.js | web/rejoin_key.js) return 0 ;;
        web/front/lobby_net.js | web/front/name_letters.js | web/front/lobby_chat.js | web/front/player_name.js | web/front/rematch.js | web/front/game_modes.js | web/front/game_type.js | web/front/room_fog.js | web/front/room_sheet.js | web/front/seat_menu.js | web/front/map_picker.js) return 0 ;;
        web/home/home.js | web/home/games.js) return 0 ;;
        # the alerts (docs/HOME_SCREEN.md "Alerts"): the page harness loads the shared script, and the front page's part when it loads the parts after the first paint
        web/alert_core.js | web/home/alerts.js) return 0 ;;
        tests/scripts/web_fill_check.js | tests/scripts/web_lobby_server_check.js | tests/scripts/web_lobby_handoff_check.js | tests/scripts/web_lobby_four_colors_check.js | tests/scripts/web_home_games_rig.js | tests/scripts/web_page_harness.js) return 0 ;;
    esac
    return 1
}

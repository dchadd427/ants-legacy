"""The byte budgets of the pages that only the working repository has (the front page, the match pages, the map pages, the Map Maker's site half and its tests). Data only, the same kind of table as
tools/size_limits.py, which reads this file when it is there and adds its names: a tree without the file has the numbers of the public pages and nothing else. The rule of the numbers is the one in
tools/size_limits.py."""

# the whole of web/front/ (pictures, font, scripts, style) and the map maker's own scripts and style, apart from the pictures
FRONT_BUDGET = 1_900_000
EDITOR_BUDGET, EDITOR_GZIP_BUDGET = 430_000, 125_000
# scripts that load on first use (raw bytes, gzipped; both files of a pair together unless a script is named alone)
LAZY_BUDGET, LAZY_GZIP_BUDGET = 80_000, 25_500          # the three lazy map maker scripts together
SUBMIT_BUDGET, SUBMIT_GZIP_BUDGET = 35_000, 11_000      # mapmaker_submit.js
ANTS_BUDGET, ANTS_GZIP_BUDGET = 46_500, 14_000          # the Ants tool
CONVERT_BUDGET, CONVERT_GZIP_BUDGET = 33_500, 10_500    # Copy, convert and Crop
PICKUP_BUDGET, PICKUP_GZIP_BUDGET = 83_000, 23_500      # the Pick up tool
PLAY_BUDGET, PLAY_GZIP_BUDGET = 36_500, 10_500          # Play this map
AI_BUDGET, AI_GZIP_BUDGET = 93_500, 26_000              # Connect an AI: the sheet, the strip and the socket (mapmaker_ai.js), the tools (mapmaker_ai_tools.js) and the style
FILL_BUDGET, FILL_GZIP_BUDGET = 53_000, 16_000          # Fill a box: mapmaker_fill.js and mapmaker_fill.css
# the game page
GAME_BUDGET, GAME_GZIP_BUDGET = 12_000, 4_600           # the game page's side of Play this map
GAME_MENU_BUDGET, GAME_MENU_GZIP_BUDGET = 53_000, 15_500  # the settings menu
SHAPES_BUDGET, SHAPES_GZIP_BUDGET = 12_000, 4_400       # the one table of the picture's shapes
REJOIN_KEY_BUDGET, REJOIN_KEY_GZIP_BUDGET = 5_900, 2_400    # the seat-key reader (web/rejoin_key.js), shared by the front page and the game page
PICKER_BUDGET, PICKER_GZIP_BUDGET = 17_000, 5_500      # the picture's dropdown
PLAYS_BUDGET, PLAYS_GZIP_BUDGET = 7_000, 2_800           # the play counter of the replay page (web/replay_plays.js), fetched by the game page for a kept recording only
LIKES_BUDGET, LIKES_GZIP_BUDGET = 17_600, 5_900          # the plays and hearts of the two match pages (web/replay_likes.js)
# the map pages (docs/MAP_PAGES.md): the style and the script of the index, and what tools/map_pages.py makes (the list that the index reads, one page of a map, one page of the index)
MAP_PAGES_BUDGET, MAP_PAGES_GZIP_BUDGET = 4_200, 1_600         # web/map_pages.css
MAP_LIBRARY_BUDGET, MAP_LIBRARY_GZIP_BUDGET = 9_000, 3_300     # web/map_library.js
MAP_PLAYS_BUDGET, MAP_PLAYS_GZIP_BUDGET = 2_800, 1_300        # web/map_plays.js
MAP_DATA_BUDGET, MAP_DATA_GZIP_BUDGET = 66_000, 18_500         # map_library_data.js: raise with the library, one number
MAP_PAGE_BUDGET, MAP_INDEX_PAGE_BUDGET = 10_500, 25_500        # one map's page, one page of the index (each is also what a search engine reads)
# the front page (web/home/, web/front/player_name.js)
HOME_BUDGET, HOME_GZIP_BUDGET = 53_600, 15_900
GAMES_BUDGET, GAMES_GZIP_BUDGET = 128_000, 36_500      # games.js and games.css: raised from 105,000 and 29,800 for the lobby slots and the live scores (docs/HOME_GAMES.md); measured 121,620 and 34,652, plus about 5 %
PLAYERS_BUDGET, PLAYERS_GZIP_BUDGET = 61_000, 18_500       # players.js and players.css: raised from 46,500 and 14,400 for the Everyone and Following tabs, the star and the people who are not here (docs/HUB_PEOPLE.md)
VP_BUDGET, VP_GZIP_BUDGET = 4_200, 1_900            # vp.js: the screen numbers of /?vp (loaded for that address only)
CHAT_BUDGET, CHAT_GZIP_BUDGET = 125_000, 37_500     # chat.js and chat.css: raised from 112,000 and 33,800 for the frames of follows and private messages that the dock hands on and the answers of the sheet's own commands (docs/HUB_PEOPLE.md)
IMAGES_BUDGET, IMAGES_GZIP_BUDGET = 46_000, 15_800    # pics.js, pics.css, post.js and post.css: the thumbnails, the viewer and the poster of the chat's images (loaded when the first image is drawn; post.* for a person who may post only); raised from 41,500 and 14,500 for the viewer's Share, Copy link and Save in the installed app
TALK_BUDGET, TALK_GZIP_BUDGET = 80_600, 28_900
MOD_BUDGET, MOD_GZIP_BUDGET = 86_500, 25_000        # mod.js and mod.css: the sheet of a person, with Message, Follow, Ignore and Report for anybody who is logged in, the invitation for anybody in a room and the moderation for staff; raised from 72,600 and 21,000 for the four rows
CMDS_BUDGET, CMDS_GZIP_BUDGET = 64_500, 19_500       # cmds.js and cmds.css: the helper of the chat's commands (and of the names after /invite and an @), the /bots builder and the private answers (loaded for an account that has commands only); raised from 57,500 and 17,500 for the words of /follow, /unfollow and /msg
SPLIT_BUDGET, SPLIT_GZIP_BUDGET = 16_000, 5_200     # split.js and split.css: the drag handles of Home
ROOM_BUDGET, ROOM_GZIP_BUDGET = 38_000, 11_200       # room.css, roomchat.js and roomchat.css: the room inside Home and the room's tab of the chat box
ALERTS_BUDGET, ALERTS_GZIP_BUDGET = 62_000, 18_200   # alerts.js and alerts.css: raised from 54,500 and 16,500 for the Messages tab (the conversations, the count of both on the bell); alerts.js and alerts.css: the bell's list of alerts and its settings, the invitation, room, message and mention toasts, the join alert of Home and the entry of the match that is over; raised from 48,500 and 14,500 for the room and message rows
ALERT_CORE_BUDGET, ALERT_CORE_GZIP_BUDGET = 13_000, 4_400   # web/alert_core.js: the switches, the tab alert and the sound table that the front page and the game page share
NAMES_BUDGET, NAMES_GZIP_BUDGET = 36_500, 11_000    # names.js and names.css: the sheet "Your name", the guest's chip and the welcome card (loaded after the dock; docs/HUB_NICKNAMES.md); raised from 35,500 and 10,500 for the welcome card, which replaced the note
MESSAGES_BUDGET, MESSAGES_GZIP_BUDGET = 47_000, 14_000   # messages.js and messages.css: one conversation in a panel (a sheet on a phone that follows the visible part of the window: the keyboard) and the report card (loaded for a person who is logged in only; docs/HUB_MESSAGES.md); the list of conversations is the bell's
# the bar at the top of every page (web/site_nav.css, web/site_nav.js)
NAV_CSS_BUDGET, NAV_CSS_GZIP_BUDGET = 4_900, 1_700
NAV_JS_BUDGET, NAV_JS_GZIP_BUDGET = 8_200, 3_150
# the counter's script (web/analytics.js: what every public page sends to the hub's counter, docs/ANALYTICS.md)
ANALYTICS_BUDGET, ANALYTICS_GZIP_BUDGET = 6_200, 2_550

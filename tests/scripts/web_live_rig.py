#!/usr/bin/env python3
"""The rig of the browser checks that serve the pages of web/ themselves (web_live_check.py, web_wake_lock_check.py, web_update_notice_browser.py and the checks of the match pages): a FAKE DOOR that
answers for a site's doors (GET /live, GET /live/<id>, GET /replays, GET /replays/<file>: the shapes of the replay door, docs/REPLAYS.md) and serves the game page, its scripts and styles from web/ with the
placeholders of the build filled in, with a stand-in for the game (web_live_stub.js: Module._ants_replay_get / _ants_replay_do as src/ants_app/application.cpp has them) in the place of index.js. What a
check shows with it is the pages' own part: no Docker image, no game server, no game program. It also holds the waiting (`until`) and the expressions that the checks ask the page. Nothing of a site is
needed: the door's pages that a tree does not have are 404s.
"""
import http.server
import json
import os
import re
import socketserver
import threading
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "..", "..", "web")
FILLED = {"@@SITE_TITLE@@": "", "@@SITE_FOOTER@@": "", "@@GAME_VERSION@@": "v0.0.0", "@@BUILD_ID@@": "20260101-0000", "@@BUILD_DATE@@": "2026-01-01 00:00 PT", "@@BUILD_TIMESTAMP@@": "0", "@@DATA_SIZE@@": "2000"}
ID = "TREASURE-20261009-082104Z"
OTHER = "ISLANDS-20261009-082904Z"
KEPT = "ants-TREASURE-20261009-083210Z.antsrep"
HOSTILE = "Green (<img src=x onerror=window.__pwn=1>)"
PLAYERS = ["Green (Mika)", "Red (Bot (Medium))", "Blue (Bot (Medium))", "Black (Bot (Medium))"]
TURNS_END = 20060


def fake_file(turns, complete, ident=ID):
    head = ("ANTSFAKE %d %d %s\n" % (turns, complete, ident)).encode()
    return head + b"\0" * (4000 - len(head))


class Door:
    """The state of the fake door, and the server that answers for it."""

    def __init__(self):
        self.lock = threading.Lock()
        self.mode = "ok"                      # ok | down (every answer is a 500) | ended (the match is over and kept) | endednokeep | notlive | short (it ended before 30 seconds: never kept)
        self.info_delay = None                # None: the answer has no X-Ants-Live header (a server that says nothing); else the match's delay in turns (0: shown as it is, 600: shown 30 s late) and the header says it
        self.short_turns = 240                # the turns that a match that ended too soon ran
        self.base = 13520                     # the turns of the match when the clock below was set
        self.t0 = time.time()
        self.freeze = True                    # a match that does not move (the playhead waits at the Limit)
        self.live = [ID, OTHER]               # what GET /live lists
        self.live_door = True                 # False: the door answers 404 (a server with no replays)
        self.kept_at = 0.0                    # the kept replay is there from this time on (0: from the start)
        self.kept_listed = True
        self.names = PLAYERS
        self.site_bar = False                 # True: the site's own files of the bar (site_nav, game_bar) are served too, so that the bar looks as it does on the site
        self.hits = []
        door = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                with door.lock:
                    door.hits.append(self.path)
                    door.route(self, urllib.parse.urlparse(self.path).path)

            def do_POST(self):                  # (a door that takes a call with no body: the counts of the match pages, tests/scripts/web_matches_check.py; a route that does not know it answers as for a GET)
                with door.lock:
                    door.hits.append("POST " + self.path)
                    door.route(self, urllib.parse.urlparse(self.path).path)

        class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True
            allow_reuse_address = True

        self.server = Server(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def url(self, path):
        return "http://127.0.0.1:%d%s" % (self.port, path)

    def turns(self):
        return self.base if self.freeze else self.base + int((time.time() - self.t0) * 20)

    def set(self, **kw):
        with self.lock:
            if "seconds" in kw:
                self.base = int(kw.pop("seconds") * 20)
                self.t0 = time.time()
            for k, v in kw.items():
                setattr(self, k, v)

    def seen(self, prefix):
        with self.lock:
            return [h for h in self.hits if h.startswith(prefix)]

    @staticmethod
    def send(h, code, body, ctype="text/plain", headers=None):
        if isinstance(body, str):
            body = body.encode()
        h.send_response(code)
        for name, value in (headers or {}).items():
            h.send_header(name, value)
        h.send_header("Content-Type", ctype)
        h.send_header("Content-Length", str(len(body)))
        h.send_header("Cache-Control", "no-store")
        h.end_headers()
        h.wfile.write(body)

    def js(self, h, code, obj):
        self.send(h, code, json.dumps(obj), "application/json")

    def kept_here(self):
        return time.time() >= self.kept_at and (self.kept_at or self.mode == "ended")

    def route(self, h, path):
        if path == "/play":
            text = open(os.path.join(WEB, "shell.html"), encoding="utf-8").read()
            for k, v in FILLED.items():
                text = text.replace(k, v)
            return self.send(h, 200, text, "text/html; charset=utf-8")
        if path in ("/local_time.js", "/replay_page.js", "/history_page.js", "/match_stats.js", "/death_map.js", "/shapes.js", "/rejoin_key.js", "/shape_picker.js", "/map_files.js", "/countdown_button.js", "/hud_fullscreen.js", "/replay_likes.js", "/replay_plays.js", "/index.js"):
            name = path[1:] if path != "/index.js" else None
            body = open(os.path.join(WEB, name) if name else os.path.join(HERE, "web_live_stub.js"), "rb").read()
            return self.send(h, 200, body, "text/javascript")
        if path == "/site_hooks.js":                                  # the seam to the site (docs/PLAY_IN_BROWSER.md): the image serves the site's own file at the root, in the place of the stub; the files that it names are served as before
            site = os.path.join(WEB, "site", "site_hooks.js")
            return self.send(h, 200, open(site if os.path.isfile(site) else os.path.join(WEB, "site_hooks.js"), "rb").read(), "text/javascript")
        if path == "/index.data":
            return self.send(h, 200, b"\0" * 2000, "application/octet-stream")
        if path == "/index.wasm":
            return self.send(h, 200, b"\0asm", "application/wasm")
        if path in ("/matches.css", "/match_stats.css", "/death_map.css", "/replay_stats.css", "/game_menu.css"):
            return self.send(h, 200, open(os.path.join(WEB, path[1:]), "rb").read(), "text/css")
        if self.site_bar and path in ("/site_nav.css", "/game_bar.css", "/site_nav.js", "/game_bar.js"):
            return self.send(h, 200, open(os.path.join(WEB, path[1:]), "rb").read(), "text/css" if path.endswith(".css") else "text/javascript")
        if path.startswith("/front/") or path in ("/favicon.png", "/favicon.ico"):
            f = os.path.join(WEB, path[1:])
            if os.path.isfile(f):
                ctype = "image/png" if f.endswith(".png") else "image/jpeg" if f.endswith(".jpg") else "font/ttf" if f.endswith(".ttf") else "application/octet-stream"
                return self.send(h, 200, open(f, "rb").read(), ctype)
        if path == "/replays":
            entries = [{"file": "ants-TREASURE-20261008-143209Z.antsrep", "ended": 1791469929, "map": "TREASURE.LVL", "players": PLAYERS, "seconds": 720, "finished": True, "game": "v0.0.0", "sim_rules": 1}]
            if self.kept_listed and self.kept_here():
                entries.insert(0, {"file": KEPT, "ended": 1791534730, "map": "TREASURE.LVL", "players": PLAYERS, "seconds": 1003, "finished": True, "game": "v0.0.0", "sim_rules": 1})
            return self.js(h, 200, {"replays": entries, "count": len(entries), "keep_days": 30, "sim_rules": 1})
        if path.startswith("/replays/"):
            if path[len("/replays/"):] == KEPT and self.kept_here():
                return self.send(h, 200, fake_file(TURNS_END, 1), "application/octet-stream")
            return self.js(h, 404, {"error": "no such replay"})
        if path == "/live":
            if not self.live_door:
                return self.js(h, 404, {"error": "this server keeps no replays"})
            if self.mode == "down":
                return self.send(h, 500, "{}", "application/json")
            turns = self.turns()
            live = [{"id": i, "map": i.split("-")[0] + ".LVL", "mode": "highest-score", "started": 1791533464, "turns": turns, "seconds": turns // 20, "players": list(self.names)} for i in self.live]
            return self.js(h, 200, {"live": live, "count": len(live), "sim_rules": 1})
        m = re.match(r"^/live/([A-Za-z0-9_\-]+)$", path)
        if m:
            if self.mode == "down":
                return self.send(h, 500, "{}", "application/json")
            if m.group(1) == ID and self.mode == "short":
                return self.js(h, 404, {"error": "no such live match", "ended": True, "replay": "", "turns": self.short_turns})
            if m.group(1) != ID or self.mode in ("ended", "endednokeep", "notlive"):
                over = m.group(1) == ID and self.mode in ("ended", "endednokeep")
                return self.js(h, 404, {"error": "no such live match", "ended": over, "replay": KEPT if over and self.mode == "ended" else ""})
            if self.info_delay is None:
                return self.send(h, 200, fake_file(self.turns(), 0), "application/octet-stream")
            now = self.turns()                                                  # (what the server does: the file is the match as it was `delay` turns ago, and the header says the three numbers)
            shown = max(0, now - self.info_delay)
            return self.send(h, 200, fake_file(shown, 0), "application/octet-stream", {"X-Ants-Live": "now=%d; shown=%d; delay=%d" % (now, shown, self.info_delay)})
        return self.send(h, 404, "not found")


def until(tab, expression, seconds=15.0, step=0.25):
    """Waits for the expression (evaluated in the page) to be truthy; its last value is returned."""
    deadline = time.time() + seconds
    value = None
    while time.time() < deadline:
        try:
            value = tab.ev(expression)
        except (RuntimeError, TimeoutError):
            value = None                                                       # (the page is not there yet)
        if value:
            return value
        time.sleep(step)
    return value


READY = "!!window.__stub && __stub.total > 0 && !document.getElementById('rtag').hidden"
TAG = "document.getElementById('rtag-s').textContent"
NOTE = "(function () { var n = document.getElementById('endnote'); return n.hidden ? '' : n.textContent; })()"
SHOWN = "function (id) { var e = document.getElementById(id); return !!e && !e.hidden && getComputedStyle(e).display !== 'none' && e.getClientRects().length > 0; }"

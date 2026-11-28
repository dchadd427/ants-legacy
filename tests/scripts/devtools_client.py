#!/usr/bin/env python3
"""The DevTools client of the browser checks (every check that drives a real browser through its DevTools port imports it: web_aspect_check.py, web_edge_check.py, web_camera_check.py and the others).

A WebSocket client written with the standard library (RFC 6455, text frames: what the DevTools protocol needs), the browser endpoint of the DevTools protocol with its targets (tabs) and their sessions,
the search for a Chromium-based browser (`find_browser`) and a free port of this process's own range (`free_port`). How the browser process is started and stopped is browser_process.py. Nothing here
needs a page, a game server or a site.
"""
import base64
import json
import os
import queue
import shutil
import socket
import struct
import sys
import threading
import urllib.parse
import urllib.request


class WebSocket:
    def __init__(self, url):
        u = urllib.parse.urlparse(url)
        self.sock = socket.create_connection((u.hostname, u.port), timeout=15)
        key = base64.b64encode(os.urandom(16)).decode()
        path = (u.path or "/") + ("?" + u.query if u.query else "")
        request = ("GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n"
                   % (path, u.hostname, u.port, key))
        self.sock.sendall(request.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("the browser closed the connection during the handshake")
            buf += chunk
        head, _, self.pending = buf.partition(b"\r\n\r\n")
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError("the browser refused the WebSocket: " + head.decode("latin-1", "replace")[:200])
        self.sock.settimeout(None)
        self.lock = threading.Lock()

    def _read(self, n):
        while len(self.pending) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("closed")
            self.pending += chunk
        data, self.pending = self.pending[:n], self.pending[n:]
        return data

    def send(self, text):
        payload = text.encode("utf-8")
        header = bytearray([0x81])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        mask = os.urandom(4)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        with self.lock:
            self.sock.sendall(bytes(header) + masked)

    def receive(self):
        """The next text message (None when the connection closed); pings are answered, fragments joined."""
        message = b""
        while True:
            try:
                b0, b1 = self._read(2)
            except (ConnectionError, OSError):
                return None
            opcode, length = b0 & 0x0F, b1 & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read(8))[0]
            data = self._read(length) if length else b""
            if opcode == 0x8:
                return None
            if opcode == 0x9:                                       # ping: pong with the same data
                with self.lock:
                    self.sock.sendall(bytes([0x8A, 0x80 | len(data)]) + b"\0\0\0\0" + data)
                continue
            if opcode == 0xA:
                continue
            message += data
            if b0 & 0x80:
                return message.decode("utf-8", "replace")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class DevTools:
    """The browser endpoint of the DevTools protocol: targets (tabs) and their sessions."""

    def __init__(self, port):
        with urllib.request.urlopen("http://127.0.0.1:%d/json/version" % port, timeout=10) as r:
            self.ws = WebSocket(json.load(r)["webSocketDebuggerUrl"])
        self.next_id = 0
        self.waiting = {}
        self.reader = threading.Thread(target=self._pump, daemon=True)
        self.reader.start()

    def _pump(self):
        while True:
            text = self.ws.receive()
            if text is None:
                for q in list(self.waiting.values()):
                    q.put({"error": {"message": "connection closed"}})
                return
            msg = json.loads(text)
            q = self.waiting.pop(msg.get("id"), None) if "id" in msg else None
            if q is not None:
                q.put(msg)

    def call(self, method, params=None, session=None, timeout=60):
        self.next_id += 1
        mid = self.next_id
        q = queue.Queue()
        self.waiting[mid] = q
        msg = {"id": mid, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        self.ws.send(json.dumps(msg))
        try:
            reply = q.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError(method)
        if "error" in reply:
            raise RuntimeError("%s: %s" % (method, reply["error"]))
        return reply.get("result", {})

    def new_tab(self, hook, background=False):
        target = self.call("Target.createTarget", {"url": "about:blank", "background": background})["targetId"]
        session = self.call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
        self.call("Page.enable", session=session)
        self.call("Runtime.enable", session=session)
        self.call("Page.addScriptToEvaluateOnNewDocument", {"source": hook}, session=session)
        return target, session

    def open(self, session, url):
        self.call("Page.navigate", {"url": url}, session=session)

    def front(self, target):
        self.call("Target.activateTarget", {"targetId": target})

    def evaluate(self, session, expression):
        r = self.call("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True}, session=session)
        if "exceptionDetails" in r:
            details = r["exceptionDetails"]
            raise RuntimeError("the page raised: %s" % ((details.get("exception") or {}).get("description") or details.get("text", details)))
        return r["result"].get("value")

    def close_tab(self, target):
        try:
            self.call("Target.closeTarget", {"targetId": target}, timeout=10)
        except (RuntimeError, TimeoutError):
            pass


def find_browser(explicit):
    candidates = [explicit] if explicit else []
    candidates += [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
    ]
    for c in candidates:
        if c and (os.path.isfile(c) and os.access(c, os.X_OK) or shutil.which(c)):
            return c if os.path.isfile(c) else shutil.which(c)
    return None


def free_port():
    """A number of this process's own range of ports (quick_http.free_port): two tests side by side are never given the same one."""
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import quick_http
    return quick_http.free_port()

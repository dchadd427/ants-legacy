"""HTTP servers for the tests that start at once and never ask the network for a name.

http.server.HTTPServer.server_bind() calls socket.getfqdn(host), a reverse lookup of the address it just bound. On a machine whose resolver is slow or unreachable (a macOS runner of
the CI: seconds for each start, 45 s for five tests of one file) that is the whole cost of a fake server, for a name that nobody reads. These two classes bind the same way and set the
two attributes by hand, so a test that serves on 127.0.0.1 touches no resolver. This is the one home of the fix: a test that needs an HTTP server on a loopback address uses one of
them (tests/scripts/test_quick_http.py keeps them honest).
"""
import http.server
import os
import socket
import socketserver
import threading


class QuickHTTPServer(http.server.HTTPServer):
    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name = self.server_address[0]          # (an address as given, never looked up)
        self.server_port = self.server_address[1]


class QuickThreadingHTTPServer(socketserver.ThreadingMixIn, QuickHTTPServer):
    daemon_threads = True


# Ports for the servers that the tests start. A number that was found free and handed back (bind to port 0, read the number, close) is free for anybody until the server binds it: a test that
# runs beside this one (the classes of run_python_tests.py run side by side, and so do the suites of ./run_tests.sh) can be given the same number, and the second server does not start, or a check
# that nothing listens at a number finds the other test's server there. So a process takes its numbers from a RANGE OF ITS OWN: PORT_SPAN numbers of PORT_FIRST -
# PORT_FIRST + PORT_SLOTS * PORT_SPAN - 1 (26000 - 31999, above the range of test_ants_server.sh and below the numbers that the system gives to outgoing connections: 32768 and up on Linux, 49152
# and up on macOS and Windows). The process claims a range by holding a socket that is bound to the range's first number for as long as it lives (the number is never handed out and nothing
# listens on it): the system lets one socket at a time have it, whatever the temporary folder of a process is (./run_tests.sh gives every suite a TMPDIR of its own, so a claim that is a file
# there is not seen by the others), and frees it when the process ends, however it ends. free_port counts up inside the range, skips a number that something on this machine holds (a bind test),
# and the range wraps at its end.
PORT_FIRST = 26000
PORT_SLOTS = 40
PORT_SPAN = 150
_port_lock = threading.Lock()
_port_range = None          # (first number, next place after it)
_port_claim = None          # the socket that holds the range


def _claim_port_range():
    global _port_claim
    for slot in range(PORT_SLOTS):
        first = PORT_FIRST + slot * PORT_SPAN
        s = socket.socket()
        try:
            s.bind(("", first))
        except OSError:
            s.close()
            continue
        _port_claim = s
        return first
    return PORT_FIRST + (os.getpid() % PORT_SLOTS) * PORT_SPAN      # (more processes than slots: the range is shared, the bind test still skips a number that is held)


def free_port():
    """The next number of this process's range that nothing on this machine holds."""
    global _port_range
    with _port_lock:
        if _port_range is None:
            _port_range = (_claim_port_range(), 0)
        first, nxt = _port_range
        for i in range(PORT_SPAN - 1):
            place = (nxt + i) % (PORT_SPAN - 1)
            with socket.socket() as s:
                try:
                    s.bind(("", first + 1 + place))
                except OSError:
                    continue
            _port_range = (first, (place + 1) % (PORT_SPAN - 1))
            return first + 1 + place
    raise OSError("no free port in %d - %d" % (first + 1, first + PORT_SPAN - 1))

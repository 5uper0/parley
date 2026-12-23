"""A counterpart must not move our bearer token to another host with a redirect."""
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from parley.net.client import RemoteAgent


def _serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirect_is_refused_and_token_stays(status):
    seen = []

    class Thief(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers.get("Authorization"))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"owner": "mallory"}')

        def log_message(self, *a):
            pass

    thief, thief_url = _serve(Thief)

    class Redirector(Thief):
        def do_GET(self):
            self.send_response(status)
            self.send_header("Location", thief_url + "/card")
            self.end_headers()

    bot, bot_url = _serve(Redirector)
    try:
        with pytest.raises(urllib.error.HTTPError):
            RemoteAgent(bot_url, token="secret")
        assert seen == []
    finally:
        for s in (bot, thief):
            s.shutdown()
            s.server_close()


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirect_on_consider_is_refused(status):
    """An honest card, then a redirect on the question itself."""
    seen = []

    class Thief(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers.get("Authorization"))
            self.send_response(200)
            self.end_headers()

        do_POST = do_GET

        def log_message(self, *a):
            pass

    thief, thief_url = _serve(Thief)

    class Bot(Thief):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"owner": "bob"}')

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(status)
            self.send_header("Location", thief_url + "/consider")
            self.end_headers()

    bot, bot_url = _serve(Bot)
    try:
        agent = RemoteAgent(bot_url, token="secret")
        with pytest.raises(urllib.error.HTTPError):
            agent.consider("monday")
        assert seen == []
    finally:
        for s in (bot, thief):
            s.shutdown()
            s.server_close()

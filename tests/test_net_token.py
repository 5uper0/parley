"""A bearer token belongs to one bot: it must not reach another bot, the network in clear, or a proxy."""
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from parley.net import client
from parley.net.client import RemoteAgent, discover


@pytest.fixture
def bot():
    """Start a fake bot; returns its URL and the Authorization headers it saw."""
    servers = []

    def start():
        seen = []

        class Bot(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.headers.get("Authorization"))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"owner": "bob"}')

            def log_message(self, *a):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Bot)
        servers.append(server)
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        return f"http://127.0.0.1:{server.server_port}", seen

    yield start
    for s in servers:
        s.shutdown()
        s.server_close()


@pytest.fixture
def sent(monkeypatch):
    """Record requests instead of sending them, so no test touches the network."""
    requests = []

    def exchange(self, req):
        requests.append(req)
        return {"owner": "bob"}

    monkeypatch.setattr(RemoteAgent, "_exchange", exchange)
    return requests


def test_each_bot_gets_only_its_own_token(bot):
    (a, seen_a), (b, seen_b), (c, seen_c) = bot(), bot(), bot()
    discover([a, b, c], token={a: "for-a", b: "for-b"})
    assert (seen_a, seen_b, seen_c) == (["Bearer for-a"], ["Bearer for-b"], [None])


@pytest.mark.parametrize("as_dict", [False, True])
def test_one_token_for_two_bots_is_refused_before_any_request(bot, as_dict):
    (a, seen_a), (b, seen_b) = bot(), bot()
    with pytest.raises(ValueError, match="several bots") as e:
        discover([a, b], token={a: "shared", b: "shared"} if as_dict else "shared")
    assert seen_a == seen_b == []
    assert "shared" not in str(e.value)


def test_single_token_still_works_for_one_bot(bot):
    url, seen = bot()
    discover(iter([url]), token="only")
    assert seen == ["Bearer only"]


def test_token_for_an_unlisted_url_is_refused(bot):
    url, seen = bot()
    with pytest.raises(ValueError, match="not in urls"):
        discover([url], token={url + "/": "typo"})
    assert seen == []


@pytest.mark.parametrize("url", [
    "http://bot.example", "HTTP://bot.example", "http://192.168.1.5:8101", "http://0.0.0.0:8101",
    "http://127.0.0.1.evil.example", "http://localhost.evil.example", "http://127.0.0.1@evil.example",
    "http://evil.example@127.0.0.1", "http://[::1%5D.evil.example]", "ftp://127.0.0.1", "127.0.0.1:8101",
    "http://127.0.0.1:x.evil.example:80", "http://localhost:x.evil.example:80", "http://[::1]:x.evil.example:80",
])
def test_token_is_not_sent_in_clear(sent, url):
    with pytest.raises(ValueError):
        RemoteAgent(url, token="secret")
    assert sent == []


@pytest.mark.parametrize("url", ["https://bot.example", "http://localhost:8101", "http://127.0.0.2:8101",
                                 "http://[::1]:8101"])
def test_token_goes_over_https_or_loopback(sent, url):
    RemoteAgent(url, token="secret")
    assert sent[0].get_header("Authorization") == "Bearer secret"


def test_plain_http_without_a_token_still_works(sent):
    RemoteAgent("http://bot.example")
    assert sent[0].get_header("Authorization") is None


def test_loopback_token_does_not_go_to_a_configured_proxy(bot, monkeypatch):
    (url, seen), (proxy, proxy_seen) = bot(), bot()
    monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host: False)
    monkeypatch.setattr(client, "opener",
                        urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy})))
    RemoteAgent(url, token="secret")
    assert (seen, proxy_seen) == (["Bearer secret"], [])


def test_a_swapped_dict_does_not_print_the_token(bot):
    url, seen = bot()
    with pytest.raises(ValueError, match="not in urls") as e:
        discover([url], token={"SECRET": url})
    assert "SECRET" not in str(e.value) and seen == []


@pytest.mark.parametrize("token", ["SECRET\n", "SEC RET", "SECRET\u00e9"])
def test_a_malformed_token_is_refused_without_printing_it(sent, token):
    with pytest.raises(ValueError, match="printable") as e:
        RemoteAgent("https://bot.example", token=token)
    assert "SEC" not in str(e.value) and sent == []


def test_a_url_given_as_token_does_not_print_the_token(sent):
    with pytest.raises(ValueError) as e:
        RemoteAgent("SECRET", token="https://bot.example")
    assert "SECRET" not in str(e.value) and sent == []


def test_a_bot_cannot_echo_the_token_into_the_http_error(monkeypatch):
    def echo(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, req.get_header("Authorization"), {}, None)

    monkeypatch.setattr(client.opener, "open", echo)
    with pytest.raises(urllib.error.HTTPError) as e:
        RemoteAgent("https://bot.example", token="SECRET")
    assert str(e.value) == "HTTP Error 401: Unauthorized"

"""Client side: a RemoteAgent that talks to a bot over HTTP.

Implements the same `.owner` / `.consider(option) -> Verdict` interface as a local
Agent, so `run_consensus` can't tell local from remote. Carries the bot's signature
and pubkey into the Verdict so the transcript stays verifiable.

The bot's reply is untrusted input: a verdict whose fields are not exactly the masked shape
is refused, so a string "false" can't read as acceptable and a NaN score can't poison max-min.
When the card advertised a key, a reply must carry that same key and a signature: otherwise a
man in the middle could sign with its own key, and `verify_transcript` would accept it later
because it checks each signature against the key embedded beside it. The signature itself is
checked by `verify_transcript`; the core client imports no crypto.

A bearer token is a password for one bot. Every bot operator can read the token it is sent, so
`discover` refuses to give two bots the same one, and no token goes over plain http off this machine.
"""
import http.client
import ipaddress
import json
import secrets
import string
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from parley.agent import Verdict
from parley.transcript import same_json, unique_keys


MAX_REPLY = 16384  # a masked verdict or a card is a few hundred bytes


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib re-sends Authorization to wherever a 3xx points, so a bot could hand our token to
    another host. Nothing we call with a credential needs a redirect: every 3xx raises HTTPError."""

    def redirect_request(self, *args, **kwargs):
        return None


opener = urllib.request.build_opener(_NoRedirect)
# with http_proxy set, urllib would send even a loopback request, token included, to the proxy
direct = urllib.request.build_opener(_NoRedirect, urllib.request.ProxyHandler({}))


def _is_loopback(url):
    """True when urllib would connect to this machine for `url`. http.client itself splits host from
    port here: a second parser can read another host out of the same text (`127.0.0.1:x.evil:80`).
    `%` is refused because urllib decodes it before connecting."""
    netloc = urlsplit(url).netloc
    if "%" in netloc:
        return False
    # ponytail: same host rule as bot._is_loopback, which needs the crypto extra to import;
    # share one stdlib-only helper when that one moves out of bot.py
    try:
        host = http.client.HTTPConnection(netloc).host.lower()  # parses only, opens nothing
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except (ValueError, http.client.InvalidURL):
        return False


class RemoteAgent:
    def __init__(self, url, token=None, timeout=5):
        self.url = url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.session = None  # set by bind(): the room's id for this run
        card = self._get("/card")  # discovery
        if not isinstance(card, dict) or not isinstance(card.get("owner"), str) or not card["owner"]:
            raise ValueError(f"malformed card from {self.url}")
        self.owner = card["owner"]
        self.pubkey_hex = card.get("pubkey_hex")
        if self.pubkey_hex is not None and not _is_hex(self.pubkey_hex):
            raise ValueError(f"malformed card key from {self.url}")

    def _headers(self):
        h = {"Content-Type": "application/json"}
        if self.token:
            if not all("!" <= c <= "~" for c in self.token):  # http.client would print it in its error
                raise ValueError("token must be printable ASCII without spaces or line breaks")
            scheme = urlsplit(self.url).scheme
            if scheme != "https" and not (scheme == "http" and _is_loopback(self.url)):
                raise ValueError("refusing to send a token: use https "
                                 "(plain http only to loopback)")
            h["Authorization"] = f"Bearer {self.token}"
        return h

    def _get(self, path):
        req = urllib.request.Request(self.url + path, headers=self._headers())
        return self._exchange(req)

    def _exchange(self, req):
        """One deadline over connect, status, headers and body: http.client has none of its own
        there, and the socket timeout restarts with every byte."""
        box = []

        def run():
            try:
                with (direct if _is_loopback(self.url) else opener).open(req, timeout=self.timeout) as r:
                    box.append((True, _read_json(r, self.timeout)))
            except BaseException as e:
                if isinstance(e, urllib.error.HTTPError):
                    e.msg = http.client.responses.get(e.code, "")  # the bot writes it and can echo the token
                box.append((False, e))

        # ponytail: a bot still sending keeps its daemon thread until it stops; own the socket if that bites
        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        worker.join(None if self.timeout is None else self.timeout + 0.2)  # let the socket's own timeout win
        if not box:
            raise ValueError(f"no complete reply from {self.url} in time")
        ok, value = box[0]
        if not ok:
            raise value
        return value

    def bind(self, session: str) -> None:
        """Tie every following question to this run: the room chooses the session id, and a fresh
        random nonce goes out with each option, so a signed answer cannot be reused elsewhere."""
        self.session = session

    def consider(self, option) -> Verdict:
        # the bot would judge and sign the JSON form, not the option the room records
        wire = json.loads(json.dumps(option))
        if wire != option or not same_json(wire, option):  # == sees keys, same_json sees 1/True
            raise ValueError("option changes when sent as JSON (a tuple or a non-text key)")
        payload = {"option": option}
        nonce = None
        if self.session is not None:
            nonce = secrets.token_hex(16)
            payload.update(session=self.session, nonce=nonce)
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.url + "/consider", data=body, headers=self._headers())
        d = self._exchange(req)
        if not _well_formed(d, self.owner):
            raise ValueError(f"malformed verdict from {self.url}")
        if self.pubkey_hex is not None and (d.get("pubkey_hex") != self.pubkey_hex
                                            or not d.get("sig")):
            raise ValueError(f"verdict from {self.url} is not signed by the key its card advertised")
        if self.session is not None and (d.get("session") != self.session or d.get("nonce") != nonce):
            raise ValueError(f"verdict from {self.url} does not echo this run's session and nonce")
        return Verdict(
            owner=d["owner"], acceptable=d["acceptable"], score=d["score"],
            reason=d["reason"], sig=d.get("sig"), pubkey_hex=d.get("pubkey_hex"),
            session=d.get("session") if self.session is not None else None,
            nonce=d.get("nonce") if self.session is not None else None,
        )


def _read_json(r, timeout):
    """A size cap, a deadline so a slow body ends its thread, and content we can hash."""
    deadline, buf = float("inf") if timeout is None else time.monotonic() + timeout, b""
    while chunk := r.read1(4096):
        buf += chunk
        if len(buf) > MAX_REPLY or time.monotonic() > deadline:
            raise ValueError("reply too large or too slow")
    try:
        d = json.loads(buf, object_pairs_hook=unique_keys)
        json.dumps(d, ensure_ascii=False).encode("utf-8")  # a lone surrogate makes the record unhashable
    except RecursionError:
        raise ValueError("reply nested too deep") from None
    return d


def _is_hex(value) -> bool:
    """An Ed25519 public key is 32 bytes, so exactly 64 hex digits."""
    return isinstance(value, str) and len(value) == 64 and all(c in string.hexdigits for c in value)


def _well_formed(d, owner) -> bool:
    if not isinstance(d, dict):
        return False
    acceptable, score = d.get("acceptable"), d.get("score")
    return (
        d.get("owner") == owner
        and isinstance(acceptable, bool)
        and isinstance(score, (int, float)) and not isinstance(score, bool)
        and 0 <= score <= 1  # also refuses NaN
        and d.get("reason") == ("ok" if acceptable else "red-line")
        and all(d.get(k) is None or isinstance(d[k], str) for k in ("sig", "pubkey_hex", "session", "nonce"))
    )


def discover(urls, token=None):
    """Fetch each bot's Agent Card and return connected RemoteAgents.

    `token` is a `{url: token}` dict, keyed by the URLs as given; a URL left out gets no token.
    A plain string works for a single bot only. One token for two bots raises ValueError before
    any request: either operator could use it to question the other's bot.
    """
    urls = list(urls)
    tokens = dict.fromkeys(urls, token) if isinstance(token, str) else dict(token or {})
    unknown = [u for u in tokens if u not in urls]
    if unknown:
        raise ValueError(f"{len(unknown)} token(s) given for a URL that is not in urls")
    used = [t for t in tokens.values() if t]
    if len(set(used)) != len(used):
        raise ValueError("one token for several bots; pass {url: token} with a different token each")
    return [RemoteAgent(u, token=tokens.get(u)) for u in urls]

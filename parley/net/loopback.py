"""Keep web pages away from a server that is meant for this machine only.

A loopback bind does not stop a browser: a page the owner visits can reach it by DNS rebinding
(the page's own name in Host) or by a cross-site POST (which carries Origin). No Parley client
sends Origin, so on a loopback bind any Origin, or a Host that is not loopback, is refused.
Stdlib only, because the voice gateway uses it without the `crypto` extra.
"""
import ipaddress
from urllib.parse import urlsplit


def is_loopback(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def from_web_page(handler):
    """True when a loopback-bound `BaseHTTPRequestHandler` must refuse this request."""
    if not is_loopback(handler.server.server_address[0]):
        return False
    if "Origin" in handler.headers:
        return True
    try:
        name = urlsplit("//" + handler.headers.get("Host", "")).hostname
    except ValueError:
        return True
    return not is_loopback(name or "")

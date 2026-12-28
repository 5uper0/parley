"""Three ways a bot's red line or its answer could differ from what the owner set."""

import json
import threading
import urllib.error
import urllib.request

import pytest

from parley.net.bot import serve
from parley.net.client import RemoteAgent
from parley.net.profiles import PROFILES
from parley.preferences import HardConstraint, PreferenceSheet


@pytest.mark.parametrize("name,day", [("bob", ["fri"]), ("bob", "FRI"), ("bob", None),
                                      ("dan", ["mon"]), ("dan", "mon ")])
def test_demo_profile_refuses_a_day_it_does_not_know(name, day):
    sheet = PROFILES[name]()
    assert not all(c.predicate({"day": day, "hour": 15}) for c in sheet.hard)


@pytest.mark.parametrize("option", [{"days": ("mon", "tue")}, {5: "fri"}, {True: 1}])
def test_option_that_changes_on_the_wire_is_refused_before_sending(option):
    agent = RemoteAgent.__new__(RemoteAgent)
    agent.url = "http://127.0.0.1:1"
    with pytest.raises(ValueError, match="sent as JSON"):
        agent.consider(option)


def test_a_crashing_sheet_answers_400():
    sheet = PreferenceSheet("Zed", hard=[HardConstraint("d", lambda o: o["day"].lower() != "fri")],
                            utility=None)
    server = serve("Zed", sheet, identity=None)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{server.server_address[1]}/consider",
            data=json.dumps({"option": {"day": 5}}).encode(),
            headers={"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req, timeout=10)
        assert err.value.code == 400
    finally:
        server.shutdown()
        server.server_close()

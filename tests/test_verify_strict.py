"""An altered or malformed outside input is refused, not approved and not a crash."""
import io
import json
from dataclasses import replace

import pytest

from parley import mcp
from parley.agent import Agent
from parley.consensus import run_consensus, verify_outcome
from parley.preferences import HardConstraint, PreferenceSheet
from parley.ratify import agreement, ratify


def test_verify_outcome_tells_one_from_true():
    ana = Agent("Ana", PreferenceSheet("Ana", hard=[HardConstraint("reviewed", lambda o: o["reviewed"] is True)]))
    result = run_consensus([ana], [{"reviewed": 1}, {"reviewed": True}])
    assert verify_outcome(result.transcript) is True
    result.transcript.result["decision"] = {"reviewed": 1}
    assert verify_outcome(result.transcript) is False


def test_a_lone_surrogate_does_not_end_the_mcp_session():
    pings = [{"jsonrpc": "2.0", "id": i, "method": "ping"} for i in ("\ud83d", 2)]
    out = io.BytesIO()
    mcp.serve(io.BytesIO("".join(json.dumps(p) + "\n" for p in pings).encode()), out)
    assert [json.loads(line)["id"] for line in out.getvalue().splitlines()] == ["\ud83d", 2]


def test_ratify_tells_one_from_true():
    transcript = run_consensus([Agent("Ana", PreferenceSheet("Ana"))], [{"reviewed": True}]).transcript
    yes = ratify(PreferenceSheet("Ana"), transcript, True)
    assert agreement(transcript, [yes]) is True
    assert agreement(transcript, [replace(yes, decision={"reviewed": 1})]) is False


@pytest.mark.parametrize("decision", [{"__tuple__": []}, {"x": {1}}], ids=["reserved-key", "set"])
def test_an_unencodable_decision_is_false_not_a_crash(decision):
    transcript = run_consensus([Agent("Ana", PreferenceSheet("Ana"))], ["only"]).transcript
    transcript.result["decision"] = decision
    assert verify_outcome(transcript) is False

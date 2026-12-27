"""An altered or malformed outside input is refused, not approved and not a crash."""
import io
import json

import pytest

from parley import mcp
from parley.agent import Agent
from parley.consensus import run_consensus, verify_outcome
from parley.preferences import HardConstraint, PreferenceSheet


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

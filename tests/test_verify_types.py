"""A hostile record must be answered with False, not an exception or a silent yes."""
import pytest

from parley.agent import Verdict
from parley.consensus import run_consensus, verify_outcome


class _Party:
    def __init__(self, owner):
        self.owner = owner

    def consider(self, option):
        return Verdict(self.owner, True, 0.5, "ok")


@pytest.mark.parametrize("field, bad", [
    ("owner", 1), ("owner", None), ("owner", ["P"]),
    ("acceptable", "a"), ("acceptable", 1), ("acceptable", None),
])
def test_verify_outcome_rejects_wrong_types(field, bad):
    transcript = run_consensus([_Party("P"), _Party("Q")], ["only"]).transcript
    transcript.entries[0]["verdicts"][0][field] = bad
    assert verify_outcome(transcript) is False

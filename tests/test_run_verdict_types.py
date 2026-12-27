"""A custom agent's malformed verdict must stop the run, not be read as a yes."""
import pytest

from parley.agent import Verdict
from parley.consensus import run_consensus


class _Party:
    def __init__(self, owner, acceptable=True, score=0.5):
        self.owner, self.acceptable, self.score = owner, acceptable, score

    def consider(self, option):
        return Verdict(self.owner, self.acceptable, self.score, "ok")


@pytest.mark.parametrize("acceptable, score", [
    ("no", 0.5), (1, 0.5), (None, 0.5),
    (True, 1.5), (True, -0.1), (True, float("nan")), (True, "1"), (True, True),
])
def test_run_consensus_refuses_a_malformed_verdict(acceptable, score):
    with pytest.raises(ValueError, match="Q"):
        run_consensus([_Party("P"), _Party("Q", acceptable, score)], ["only"])

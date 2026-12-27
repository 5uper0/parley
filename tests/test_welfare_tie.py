"""The welfare tie-break must not depend on how a given Python adds floats: 3.12 made
`sum()` compensated, 3.11 and JavaScript add naively."""
import functools
import operator

import pytest

import parley.consensus
from parley.agent import Verdict
from parley.consensus import run_consensus, verify_outcome

SCORES = {"first": (0.3, 0.2, 0.1), "second": (0.1, 0.2, 0.3)}


class _Party:
    def __init__(self, i):
        self.i, self.owner = i, "PQR"[i]

    def consider(self, option):
        return Verdict(self.owner, True, SCORES[option][self.i], "ok")


def test_equal_exact_totals_tie_and_the_first_option_wins(monkeypatch):
    # builtin sum() as Python 3.11 has it, so the test means the same on every version
    monkeypatch.setattr(parley.consensus, "sum",
                        lambda xs: functools.reduce(operator.add, xs, 0), raising=False)
    result = run_consensus([_Party(i) for i in range(3)], ["first", "second"])
    assert result.decision == "first"
    assert verify_outcome(result.transcript)


@pytest.mark.parametrize("bad", [1e308, float("inf"), float("-inf"), float("nan"), 1.5, -0.1, True, "1"])
def test_verify_outcome_rejects_a_record_with_an_out_of_range_score(bad):
    transcript = run_consensus([_Party(i) for i in range(3)], ["first"]).transcript
    for verdict in transcript.entries[0]["verdicts"][:2]:
        verdict["score"] = bad
    assert verify_outcome(transcript) is False

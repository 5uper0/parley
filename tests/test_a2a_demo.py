"""The two-party demo, both sides local: a deal, an honest no-deal, and two relay attacks."""
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("nacl")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from a2a_demo import run  # noqa: E402


def test_deal_is_verified_by_both_and_tampering_is_not():
    report = run("local", "local", 700, 800, say=lambda _: None)
    assert report["outcome"] == "success"
    last = report["record"]["messages"][-1]
    assert last["action"] == "accept" and 700 <= last["terms"]["amount"] <= 800
    assert report["price changed by the relay"] == ["failure", "failure"]
    assert report["last message replayed"] == ["failure", "failure"]
    assert "limit" not in json.dumps(report["record"])


def test_limits_that_do_not_overlap_end_without_a_deal():
    report = run("local", "local", 900, 500, say=lambda _: None)
    assert report["outcome"] == "failure"
    assert all(m["action"] == "offer" for m in report["record"]["messages"])
    assert "price changed by the relay" not in report

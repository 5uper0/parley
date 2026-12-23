"""The two-party demo reports success only for one identical accepted pair on both sides."""
import sys
from pathlib import Path

import pytest

pytest.importorskip("nacl")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from a2a_check import judge, outcome  # noqa: E402
from parley.net.commitment import CommitmentRefused, CommitmentTranscript  # noqa: E402

from test_commitment_honest import SESSION, room, terms  # noqa: E402


def run(deals=1, accept=True, close=True, amount=10):
    t, roster, ana, bob = room()
    for _ in range(deals):
        ana.send(t, "offer", terms(amount))
        if accept:
            bob.send(t, "accept", terms(amount))
    if close:
        ana.close(t)
        bob.close(t)
    return t, roster


def see(record, roster, task="logo-design", session=SESSION):
    return judge(record, task=task, roster=roster, session=session)


def both(t, roster):
    return outcome(see(t.to_dict(), roster), see(t.to_dict(), roster))


def test_one_accepted_pair_on_both_sides_is_success():
    assert both(*run()) == "success"


@pytest.mark.parametrize("case", [dict(deals=0), dict(accept=False), dict(deals=2)],
                         ids=["empty", "offer-only", "two-accepts"])
def test_not_success(case):
    assert both(*run(**case)) == "failure"


def test_missing_final_is_unknown():
    t, roster = run(close=False)
    assert both(t, roster) == "unknown"
    done, roster = run()
    half = done.to_dict()
    half["heads"].popitem()
    assert outcome(see(done.to_dict(), roster), see(half, roster)) == "unknown"
    assert outcome(see(done.to_dict(), roster), see(None, roster)) == "unknown"


def test_sides_holding_different_pairs_is_failure():
    (a, roster), (b, other) = run(amount=10), run(amount=20)
    assert outcome(see(a.to_dict(), roster), see(b.to_dict(), other)) == "failure"


def test_another_task_or_party_is_failure():
    t, roster = run()
    assert see(t.to_dict(), roster, task="other")[0] == "failure"
    assert see(t.to_dict(), {**roster, "Bob": run()[1]["Bob"]})[0] == "failure"


def test_second_delivery_of_the_same_packet_adds_no_second_result():
    t, _, ana, bob = room()
    ana.send(t, "offer", terms(10))
    packet = t.to_dict()
    first = CommitmentTranscript.from_dict(packet)
    bob.send(first, "accept", terms(10))
    for again in (packet, first.to_dict()):
        copy = CommitmentTranscript.from_dict(again)
        before = len(copy.messages)
        with pytest.raises(CommitmentRefused):
            bob.send(copy, "accept", terms(10))
        assert len(copy.messages) == before


def test_accepted_pair_is_the_newest_offer_and_its_accept():
    t, roster, ana, bob = room()
    ana.send(t, "offer", terms(10))
    bob.send(t, "offer", terms(20))
    ana.send(t, "accept", terms(20))
    ana.close(t)
    bob.close(t)
    pair = (t.messages[1]["sig"], t.messages[2]["sig"])
    assert see(t.to_dict(), roster) == ("success", pair)


def test_deeply_nested_record_is_failure_not_a_crash():
    t, roster = run()
    record = t.to_dict()
    deep = []
    for _ in range(100_000):
        deep = [deep]
    record["messages"] = deep
    assert see(record, roster)[0] == "failure"


def test_a_new_session_rejects_the_packet():
    t, roster = run()
    assert see(t.to_dict(), roster, session="f" * 64)[0] == "failure"

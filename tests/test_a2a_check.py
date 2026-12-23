"""PRD AC6: the demo reports success only for one identical accepted pair on both sides."""
import sys
from pathlib import Path

import pytest

pytest.importorskip("nacl")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from a2a_check import judge, outcome  # noqa: E402
from parley.net.commitment import CommitmentTranscript, close_head, envelope  # noqa: E402

from test_commitment_honest import SESSION, Party, room, terms  # noqa: E402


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
    t, roster = run()
    record = t.to_dict()
    assert see(record, roster) == see(record, roster)
    record["messages"].append(record["messages"][-1])
    assert see(record, roster)[0] == "failure"


def test_a_new_session_rejects_the_packet():
    t, roster = run()
    assert see(t.to_dict(), roster, session="f" * 64)[0] == "failure"


def test_deeply_nested_record_is_failure_not_a_crash():
    t, roster = run()
    record = t.to_dict()
    nested = []
    for _ in range(5000):
        nested = [nested]
    record["messages"] = nested
    assert see(record, roster)[0] == "failure"


def test_heads_of_the_wrong_type_is_failure():
    t, roster = run()
    assert see({**t.to_dict(), "heads": 3}, roster)[0] == "failure"


def test_the_pair_is_the_accept_and_the_latest_offer():
    t, roster, ana, bob = room()
    ana.send(t, "offer", terms(20))
    ana.send(t, "offer", terms(10))
    bob.send(t, "accept", terms(10))
    ana.close(t)
    bob.close(t)
    status, pair = see(t.to_dict(), roster)
    assert status == "success" and pair[0] == t.messages[1]["sig"]


def test_same_pair_but_a_later_open_offer_is_another_history():
    """Each agent signs two finals, which an honest `Signer` refuses, so sign them by hand."""
    ana, bob = Party("Ana", "Bob"), Party("Bob", "Ana")
    t, roster, a, b = room(ana, bob)
    a.send(t, "offer", terms(10))
    b.send(t, "accept", terms(10))
    longer = CommitmentTranscript.from_dict(t.to_dict())
    longer.messages.append(envelope(ana.agent, longer, SESSION, "offer", terms(5)))
    for record in (t, longer):
        record.heads = {p.sheet.owner: close_head(p.agent, record, SESSION) for p in (ana, bob)}
    one, other = see(t.to_dict(), roster), see(longer.to_dict(), roster)
    assert one[0] == other[0] == "success"
    assert outcome(one, other) == "failure"

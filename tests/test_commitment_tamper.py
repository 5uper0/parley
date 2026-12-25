"""AC2: a commitment record that was cut, edited or signed outside its grant does not verify.

Records here are signed by hand with the real agent keys, past the `Signer` checks: the counterpart
and the auditor must catch a dishonest agent, not rely on it to refuse."""
import copy

import pytest

pytest.importorskip("nacl")

from parley.net.commitment import (  # noqa: E402
    CommitmentTranscript, _head, close_head, derive_session, envelope, issue_grant)
from parley.net.identity import verify_transcript  # noqa: E402
from parley.transcript import canonical_json  # noqa: E402

from test_commitment_honest import SESSION, Party, terms  # noqa: E402


def signed(ana, bob, *steps, session=SESSION):
    """[(party, action, terms)] -> a fully signed and closed record, whatever the grants allow."""
    t = CommitmentTranscript({"Ana": ana.grant, "Bob": bob.grant})
    for party, action, what in steps:
        t.messages.append(envelope(party.agent, t, session, action, what))
    reclose(t, ana, bob, session=session)
    return t


def reclose(t, *parties, session=SESSION):
    t.heads = {p.root.owner: close_head(p.agent, t, session) for p in parties}


@pytest.fixture
def ana():
    return Party("Ana", "Bob")


@pytest.fixture
def bob():
    return Party("Bob", "Ana", max_amount=50)


@pytest.fixture
def check(ana, bob):
    roster = {"Ana": ana.root.card().pubkey_hex, "Bob": bob.root.card().pubkey_hex}
    return lambda t, session=SESSION, roster=roster: verify_transcript(
        t, roster=roster, expected_session=session)


def deal(ana, bob, amount=50):
    return signed(ana, bob, (ana, "offer", terms(amount + 5)), (ana, "offer", terms(amount)),
                  (bob, "accept", terms(amount)))


def test_accept_outside_the_grant_scope_fails(ana, bob, check):
    assert check(deal(ana, bob, 50))  # control: the same record at the limit verifies
    assert not check(deal(ana, bob, 51))


@pytest.mark.parametrize("index", [0, 1, 2])
def test_dropped_message_fails(ana, bob, check, index):
    t = deal(ana, bob)
    del t.messages[index]
    assert not check(t)


@pytest.mark.parametrize("index", [0, 1])
def test_dropped_message_breaks_the_chain_even_if_both_agents_sign_the_new_head(ana, bob, check, index):
    t = deal(ana, bob)
    del t.messages[index]
    reclose(t, ana, bob)
    assert not check(t)


def test_reordered_messages_fail(ana, bob, check):
    t = deal(ana, bob)
    t.messages[0], t.messages[1] = t.messages[1], t.messages[0]
    reclose(t, ana, bob)
    assert not check(t)


def test_truncated_tail_and_two_histories_fail(ana, bob, check):
    full, short = deal(ana, bob), deal(ana, bob)
    short.messages.pop()
    reclose(short, ana, bob)
    assert check(short)  # each history alone is well formed when both signed it
    full.heads["Ana"] = short.heads["Ana"]
    assert not check(full)
    del full.heads["Ana"]
    assert not check(full)


def test_the_head_signature_covers_the_length(ana, bob, check):
    t = deal(ana, bob)
    for length, valid in ((3, True), (2, False)):
        t.heads["Ana"] = ana.agent.sign(canonical_json({
            "type": "commitment-head/0.1", "session": SESSION, "length": length,
            "head": _head(t, SESSION)}).encode())
        assert check(t) is valid


def test_spending_the_limit_twice_fails(ana, bob, check):
    once = [(ana, "offer", terms(30)), (bob, "accept", terms(30))]
    assert check(signed(ana, bob, *once))
    assert not check(signed(ana, bob, *once, *once))


def test_accept_must_answer_the_counterparts_open_offer(ana, bob, check):
    offer, accept = (ana, "offer", terms(20)), (bob, "accept", terms(20))
    assert not check(signed(ana, bob, accept))
    assert not check(signed(ana, bob, offer, (ana, "accept", terms(20))))
    assert not check(signed(ana, bob, offer, (bob, "accept", terms(19))))
    assert not check(signed(ana, bob, offer, accept, accept))


def test_replay_into_another_session_fails(ana, bob, check):
    other = derive_session({"Ana": "c3" * 16, "Bob": "b2" * 16})
    assert not check(deal(ana, bob), session=other)
    # messages re-signed for the other room still carry grants issued for this one
    assert not check(signed(ana, bob, (ana, "offer", terms(20)), session=other), session=other)


def test_keys_outside_the_roster_fail(ana, bob, check):
    fake = Party("Bob", "Ana")
    assert not check(signed(ana, fake, (fake, "offer", terms(20))))
    # Bob's agent key cannot delegate further: only the pinned owner key issues a grant
    sub = Party("Bob", "Ana")
    sub.grant = copy.deepcopy(bob.grant)
    sub.grant["agent_key"] = sub.agent.card().pubkey_hex
    assert not check(signed(ana, sub, (sub, "offer", terms(20))))
    t = deal(ana, bob)
    assert not check(t, roster={})
    assert not check(t, roster={"Ana": ana.root.card().pubkey_hex, "Bob": ana.root.card().pubkey_hex})


def test_the_owner_key_cannot_double_as_the_agent_key(ana, bob, check):
    honest = bob.grant
    bob.grant = issue_grant(bob.root, agent_key=bob.root.card().pubkey_hex, **{
        k: honest[k] for k in ("audience", "session", "actions", "items", "max_amount", "expires")})
    bob.agent = bob.root
    assert not check(deal(ana, bob))


def _paths(node, at=()):
    if isinstance(node, (dict, list)):
        for k in (node if isinstance(node, dict) else range(len(node))):
            yield at + (k,)
            yield from _paths(node[k], at + (k,))


def test_any_edited_field_returns_false_and_never_raises(ana, bob, check):
    honest = deal(ana, bob).to_dict()
    junk = [None, True, 0, -1, 1.5, float("nan"), "", "x", "\ud800", [], [[]], {}, {"__tuple__": []}, 10 ** 5000]
    for path in _paths({k: honest[k] for k in ("grants", "messages", "heads")}):
        for value in junk:
            data = copy.deepcopy(honest)
            node = data
            for k in path[:-1]:
                node = node[k]
            node[path[-1]] = value
            t = CommitmentTranscript(data["grants"], data["messages"], data["heads"])
            assert check(t) is False, (path, value)


def test_unknown_fields_and_versions_are_refused(ana, bob, check):
    for where in ("note", "type"):
        t = deal(ana, bob)
        body = {k: v for k, v in t.messages[-1].items() if k != "sig"}
        body[where] = "commitment/9"
        t.messages[-1] = {**body, "sig": bob.agent.sign(canonical_json(body).encode())}
        reclose(t, ana, bob)
        assert not check(t)
    data = deal(ana, bob).to_dict()
    for bad in ({**data, "note": "hi"}, {**data, "type": "commitment-record/9"}, [], None):
        with pytest.raises(ValueError):
            CommitmentTranscript.from_dict(bad)


def test_a_record_under_a_grant_that_expired_in_1970_still_verifies():
    """The documented limit: the record holds no trusted time, so the check cannot say when it was signed."""
    ana, bob = Party("Ana", "Bob", expires=1), Party("Bob", "Ana", expires=1)
    roster = {"Ana": ana.root.card().pubkey_hex, "Bob": bob.root.card().pubkey_hex}
    assert verify_transcript(deal(ana, bob), roster=roster, expected_session=SESSION)

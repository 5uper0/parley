"""AC1: two agents of different owners commit through an untrusted relay, and each side verifies the
record offline. The roster and the session are not optional for a commitment record."""
import json
import tempfile
import threading
import time

import pytest

pytest.importorskip("nacl")

from parley.net.commitment import (  # noqa: E402
    CommitmentRefused, CommitmentTranscript, Signer, close_head, derive_session, envelope,
    issue_grant)
from parley.net.identity import Identity, verify_transcript  # noqa: E402
from parley.preferences import HardConstraint, PreferenceSheet  # noqa: E402
from parley.transcript import canonical_json  # noqa: E402

STATE = tempfile.TemporaryDirectory()  # state files are named after the grant, so tests never share one
SESSION = derive_session({"Ana": "a1" * 16, "Bob": "b2" * 16})


def relay(t):
    """The record crosses the wire as JSON, so nothing survives by object identity."""
    return CommitmentTranscript.from_dict(json.loads(json.dumps(t.to_dict())))


class Party:
    def __init__(self, owner, audience, hard=None, **grant):
        self.root, self.agent = Identity.generate(owner), Identity.generate(owner)
        self.grant = issue_grant(self.root, **{
            "agent_key": self.agent.card().pubkey_hex, "audience": audience, "session": SESSION,
            "actions": ["offer", "accept"], "items": ["logo-design"], "max_amount": 100,
            "expires": int(time.time()) + 600, **grant})
        self.sheet = PreferenceSheet(owner, hard=hard)


def room(ana=None, bob=None):
    ana, bob = ana or Party("Ana", "Bob"), bob or Party("Bob", "Ana")
    roster = {"Ana": ana.root.card().pubkey_hex, "Bob": bob.root.card().pubkey_hex}
    signers = [Signer(p.agent, p.grant, p.sheet, roster=roster, session=SESSION, state_dir=STATE.name)
               for p in (ana, bob)]
    return CommitmentTranscript({"Ana": ana.grant, "Bob": bob.grant}), roster, *signers


def terms(amount):
    return {"item": "logo-design", "amount": amount}


def test_honest_run():
    t, roster, ana, bob = room()
    ana.send(t, "offer", terms(90))
    t = relay(t)
    bob.send(t, "offer", terms(80))  # a counter-offer replaces the first offer
    t = relay(t)
    ana.send(t, "accept", terms(80))
    t = relay(t)
    bob.close(t)
    t = relay(t)
    ana.close(t)
    for side in (relay(t), relay(t)):
        assert verify_transcript(side, roster=roster, expected_session=SESSION)


def test_omitting_the_roster_or_the_session_errors():
    t, roster, _, _ = room()
    with pytest.raises(ValueError, match="roster"):
        verify_transcript(t, expected_session=SESSION)
    with pytest.raises(ValueError, match="session"):
        verify_transcript(t, roster=roster)
    with pytest.raises(ValueError, match="roster"):
        verify_transcript(t)


@pytest.mark.parametrize("bob, amount", [
    (dict(max_amount=50), 51),
    (dict(actions=["offer"]), 10),
    (dict(items=["other"]), 10),
    (dict(hard=[HardConstraint("secret cap", lambda o: o["amount"] <= 60)]), 61),
])
def test_signer_refuses_before_signing(bob, amount, monkeypatch):
    t, _, ana, signer = room(bob=Party("Bob", "Ana", **bob))
    ana.send(t, "offer", terms(amount))
    before = t.to_dict()
    monkeypatch.setattr(Identity, "sign", lambda *a: pytest.fail("a refused message was signed"))
    with pytest.raises(CommitmentRefused) as err:
        signer.send(t, "accept", terms(amount))
    assert t.to_dict() == before
    assert "secret cap" not in str(err.value)


def test_signer_refuses_an_expired_grant_on_either_side():
    past = int(time.time()) - 1
    t, _, ana, bob = room(bob=Party("Bob", "Ana", expires=past))
    for signer in (ana, bob):
        with pytest.raises(CommitmentRefused):
            signer.send(t, "offer", terms(10))


def test_the_limit_is_cumulative_and_a_forked_history_does_not_reset_it():
    t, _, ana, bob = room()
    ana.send(t, "offer", terms(60))
    fork = relay(t)
    bob.send(t, "accept", terms(60))
    with pytest.raises(CommitmentRefused):
        ana.send(t, "offer", terms(41))
    with pytest.raises(CommitmentRefused):  # the relay hides Bob's own accept from Bob
        bob.send(fork, "accept", terms(60))
    ana.send(t, "offer", terms(40))


def test_signer_refuses_a_record_that_carries_another_grant_of_its_owner():
    bob = Party("Bob", "Ana", max_amount=50)
    t, _, ana, signer = room(bob=bob)
    t.grants["Bob"] = issue_grant(bob.root, **{
        **{k: v for k, v in bob.grant.items() if k not in ("type", "issuer", "sig")}, "max_amount": 100})
    ana.send(t, "offer", terms(80))
    with pytest.raises(CommitmentRefused):
        signer.send(t, "accept", terms(80))


def _race(*calls):
    """Run each call in its own thread; return how many signed instead of refusing."""
    signed = []

    def attempt(call):
        try:
            call()
        except CommitmentRefused:
            return
        signed.append(call)

    threads = [threading.Thread(target=attempt, args=(c,)) for c in calls]
    for th in threads:
        th.start()
    for th in threads:
        th.join(10)
    assert not any(th.is_alive() for th in threads)
    return len(signed)


def test_two_forks_sent_at_once_cannot_both_spend_the_limit():
    both_inside, met = threading.Barrier(2), []

    def overlap(_):
        try:
            met.append(both_inside.wait(0.5))
        except threading.BrokenBarrierError:
            pass  # the other call is kept out, as it should be
        return True

    t, _, ana, bob = room(bob=Party("Bob", "Ana", hard=[HardConstraint("overlap", overlap)]))
    fork = relay(t)
    ana.send(t, "offer", terms(99))
    fork.messages.append(envelope(ana._agent, fork, SESSION, "offer", terms(98)))
    assert _race(lambda: bob.send(t, "accept", terms(99)),
                 lambda: bob.send(fork, "accept", terms(98))) == 1
    assert met == []


def test_close_cannot_overtake_a_send_in_progress():
    sending, close_done = threading.Event(), threading.Event()

    def slow(_):
        sending.set()
        close_done.wait(0.5)
        return True

    t, _, ana, bob = room(bob=Party("Bob", "Ana", hard=[HardConstraint("slow", slow)]))
    ana.send(t, "offer", terms(10))
    fork = relay(t)

    def close_fork():
        assert sending.wait(5)
        bob.close(fork)
        close_done.set()

    assert _race(lambda: bob.send(t, "accept", terms(10)), close_fork) == 1


def test_a_red_line_that_raises_is_a_refusal_that_names_nothing():
    broken = HardConstraint("cap", lambda o: o["secret_price_cap"] > 0)
    t, _, ana, bob = room(bob=Party("Bob", "Ana", hard=[broken]))
    ana.send(t, "offer", terms(10))
    with pytest.raises(CommitmentRefused, match="^red-line$") as err:
        bob.send(t, "accept", terms(10))
    assert err.value.__cause__ is None and err.value.__context__ is None
    assert len(t.messages) == 1


def test_a_closed_signer_signs_nothing_more():
    t, _, ana, _ = room()
    ana.close(t)
    with pytest.raises(CommitmentRefused):
        ana.send(t, "offer", terms(10))


def test_session_id_depends_on_every_contribution():
    assert SESSION != derive_session({"Ana": "a1" * 16, "Bob": "b3" * 16})
    with pytest.raises(ValueError):
        derive_session({"Ana": "a1" * 16, "Bob": "short"})


def test_terms_edited_mid_send_are_not_what_gets_signed():
    ana, bob = Party("Ana", "Bob"), Party("Bob", "Ana")
    what = terms(10)

    class Meddler(CommitmentTranscript):
        @property
        def messages(self):
            what["amount"] = 40
            return self._messages

        @messages.setter
        def messages(self, value):
            self._messages = value

    roster = {p.root.owner: p.root.card().pubkey_hex for p in (ana, bob)}
    t = Meddler({"Ana": ana.grant, "Bob": bob.grant})
    signer = Signer(ana.agent, ana.grant, ana.sheet, roster=roster, session=SESSION,
                    state_dir=STATE.name)
    signer.send(t, "offer", what)
    assert t.messages[0]["terms"]["amount"] == 10


@pytest.mark.parametrize("chosen", ["room1", "A1" * 32, SESSION[:-1], SESSION + "\n"])
def test_a_session_id_that_is_not_a_digest_is_refused(chosen):
    ana, bob = Party("Ana", "Bob"), Party("Bob", "Ana")
    roster = {p.root.owner: p.root.card().pubkey_hex for p in (ana, bob)}
    body = {k: v for k, v in ana.grant.items() if k != "sig"}
    body["session"] = chosen
    grant = {**body, "sig": ana.root.sign(canonical_json(body).encode())}
    with pytest.raises(ValueError, match="session"):
        Signer(ana.agent, grant, ana.sheet, roster=roster, session=chosen, state_dir=STATE.name)
    with pytest.raises(ValueError):
        issue_grant(ana.root, agent_key=body["agent_key"], audience="Bob", session=chosen,
                    actions=["offer"], items=body["items"], max_amount=1, expires=body["expires"])
    t = CommitmentTranscript(grants={})
    for p, other in ((ana, bob), (bob, ana)):
        forged = {**{k: v for k, v in p.grant.items() if k != "sig"}, "session": chosen}
        t.grants[p.root.owner] = {**forged, "sig": p.root.sign(canonical_json(forged).encode())}
    t.heads = {p.root.owner: close_head(p.agent, t, chosen) for p in (ana, bob)}
    assert not verify_transcript(t, roster=roster, expected_session=chosen)


def test_close_on_a_record_without_heads_is_a_refusal():
    t, _, ana, _ = room()
    t.heads = None
    with pytest.raises(CommitmentRefused):
        ana.close(t)


def test_no_message_after_the_other_side_closed():
    """A later message would void the head already signed, and that signer cannot sign another."""
    t, _, ana, bob = room()
    ana.send(t, "offer", terms(90))
    ana.close(t)
    t = relay(t)
    before = t.to_dict()
    with pytest.raises(CommitmentRefused, match="closed"):
        bob.send(t, "accept", terms(90))
    assert t.to_dict() == before
    bob.close(t)  # closing stays possible: the record ends on the unaccepted offer

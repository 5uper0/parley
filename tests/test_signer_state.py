"""What a signer has signed outlives the object and the process, so a restart
or a second signer on the same grant cannot spend the limit again or sign a second history."""
import json
import os
import stat
import subprocess
import sys
import threading
from pathlib import Path

import pytest

pytest.importorskip("nacl")

from parley.net.commitment import CommitmentRefused, Signer, envelope  # noqa: E402
from parley.preferences import HardConstraint  # noqa: E402

from test_commitment_honest import SESSION, Party, _race, relay, room, terms  # noqa: E402


@pytest.fixture
def bob():
    return Party("Bob", "Ana")


@pytest.fixture
def start(bob, tmp_path, monkeypatch):
    """Start another signer for Bob, as a restarted process would, with no state argument at all."""
    monkeypatch.setenv("HOME", str(tmp_path))
    ana = Party("Ana", "Bob")
    t, roster, _, _ = room(ana=ana, bob=bob)
    fork = relay(t)
    t.messages.append(envelope(ana.agent, t, SESSION, "offer", terms(99)))
    fork.messages.append(envelope(ana.agent, fork, SESSION, "offer", terms(98)))

    def new():
        return Signer(bob.agent, bob.grant, bob.sheet, roster=roster, session=SESSION)

    new.record, new.fork, new.roster, new.home = t, fork, roster, tmp_path
    return new


def state_file(start):
    (path,) = start.home.rglob("*.json")
    return path


def test_a_restarted_signer_keeps_the_limit_and_the_history(start):
    start().send(start.record, "accept", terms(99))
    with pytest.raises(CommitmentRefused):
        start().send(start.fork, "accept", terms(98))
    with pytest.raises(CommitmentRefused):
        start().close(start.fork)
    assert len(start.fork.messages) == 1 and start.fork.heads == {}
    start().close(start.record)  # the true history goes on after a restart


def test_a_restarted_signer_stays_closed(start):
    start().close(start.record)
    with pytest.raises(CommitmentRefused):
        start().send(start.record, "accept", terms(99))


def test_two_signers_in_one_process_cannot_both_sign(start, bob):
    inside, met = threading.Barrier(2), []

    def overlap(_):
        try:
            met.append(inside.wait(0.5))
        except threading.BrokenBarrierError:
            pass
        return True

    bob.sheet.hard.append(HardConstraint("overlap", overlap))
    one, two = start(), start()
    assert _race(lambda: one.send(start.record, "accept", terms(99)),
                 lambda: two.send(start.fork, "accept", terms(98))) == 1
    assert met == []  # the second call never got in while the first was running


CHILD = '''
import json, sys, time
from pathlib import Path
from nacl.signing import SigningKey
from parley.net.commitment import CommitmentRefused, CommitmentTranscript, Signer
from parley.net.identity import Identity
from parley.preferences import HardConstraint, PreferenceSheet
job = json.load(sys.stdin)
def overlap(_):
    Path(job["mine"]).touch()
    end = time.monotonic() + 1.5
    while not Path(job["other"]).exists() and time.monotonic() < end:
        time.sleep(0.01)
    if Path(job["other"]).exists():
        print("overlap")
    Path(job["mine"]).unlink()
    return True
signer = Signer(Identity("Bob", SigningKey(bytes.fromhex(job["key"]))), job["grant"],
                PreferenceSheet("Bob", hard=[HardConstraint("overlap", overlap)]),
                roster=job["roster"], session=job["session"])
try:
    signer.send(CommitmentTranscript.from_dict(job["record"]), "accept", job["terms"])
    print("signed")
except CommitmentRefused:
    print("refused")
'''


def test_two_processes_cannot_both_sign(start, bob):
    marks = [str(start.home / "a"), str(start.home / "b")]
    children = []
    for i, (record, amount) in enumerate(((start.record, 99), (start.fork, 98))):
        child = subprocess.Popen([sys.executable, "-c", CHILD], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, text=True)
        child.stdin.write(json.dumps({
            "key": bytes(bob.agent._sk).hex(), "grant": bob.grant, "roster": start.roster,
            "session": SESSION, "record": record.to_dict(), "terms": terms(amount),
            "mine": marks[i], "other": marks[1 - i]}))
        child.stdin.close()
        children.append(child)
    out = [c.stdout.read().strip() for c in children]
    assert [c.wait(20) for c in children] == [0, 0]
    assert sorted(out) == ["refused", "signed"]  # and no "overlap" line from either


@pytest.mark.parametrize("damage", [
    b"", b"{", b"\xff\xfe", b"[]", b"null", b"[" * 100_000,
    dict(length=0), dict(length=-1), dict(length=True), dict(length="1"), dict(length=9),
    dict(head=None), dict(head="0" * 64), dict(closed=0), dict(grant="0" * 64),
    dict(type="signer-state/9"), dict(extra=1), "directory",
], ids=lambda d: repr(d)[:24])
def test_damaged_state_refuses(start, damage):
    start().send(start.record, "accept", terms(99))
    path = state_file(start)
    good = json.loads(path.read_bytes())
    if damage == "directory":
        path.unlink()
        path.mkdir()
    else:
        path.write_bytes(damage if isinstance(damage, bytes) else json.dumps({**good, **damage}).encode())
    for t in (start.record, start.fork):
        before = t.to_dict()
        with pytest.raises(CommitmentRefused):
            start().send(t, "offer", terms(1))
        with pytest.raises(CommitmentRefused):
            start().close(t)
        assert t.to_dict() == before


def test_lost_state_refuses_a_record_that_already_holds_our_signature(start):
    start().send(start.record, "accept", terms(99))
    state_file(start).unlink()
    with pytest.raises(CommitmentRefused):
        start().send(start.record, "offer", terms(1))


@pytest.mark.parametrize("step", ["fsync", "replace"])
def test_nothing_is_released_when_the_state_cannot_be_saved(start, monkeypatch, step):
    def full(*a, **kw):
        raise OSError("disk full")

    monkeypatch.setattr(os, step, full)
    before = start.record.to_dict()
    with pytest.raises(CommitmentRefused):
        start().send(start.record, "accept", terms(99))
    with pytest.raises(CommitmentRefused):
        start().close(start.record)
    assert start.record.to_dict() == before


def test_the_state_is_on_disk_before_the_message_is_released(start, monkeypatch):
    seen = []

    def spy(name):
        real = getattr(os, name)

        def call(*args):
            is_dir = name == "fsync" and stat.S_ISDIR(os.fstat(args[0]).st_mode)
            seen.append((name + (" dir" if is_dir else ""), len(start.record.messages)))
            return real(*args)

        monkeypatch.setattr(os, name, call)

    spy("fsync"), spy("replace")
    start().send(start.record, "accept", terms(99))
    assert seen == [("fsync", 1), ("replace", 1), ("fsync dir", 1)] and len(start.record.messages) == 2
    assert json.loads(state_file(start).read_bytes())["length"] == 2


def test_state_is_private_to_the_user(start):
    start().send(start.record, "accept", terms(99))
    path = state_file(start)
    assert path.stat().st_mode & 0o077 == 0 and path.parent.stat().st_mode & 0o077 == 0
    assert path.parent == Path.home() / ".parley" / "signer"


def test_a_malformed_record_cannot_burn_the_signer(start):
    start.record.heads = None  # sent by the relay
    with pytest.raises(CommitmentRefused):
        start().close(start.record)
    start.record.heads = {}
    start().close(start.record)


def test_a_grant_the_verifier_would_reject_gets_no_signer(bob, tmp_path):
    """100.0 for 100 would name another state file, so the limit could be spent twice."""
    roster = {"Bob": bob.root.card().pubkey_hex}
    with pytest.raises(ValueError):
        Signer(bob.agent, {**bob.grant, "max_amount": 100.0}, bob.sheet,
               roster=roster, session=SESSION, state_dir=tmp_path)

"""Signed commitments between the agents of two owners, carried by a relay nobody has to trust.

The owner's root key signs one `grant`: this agent key may offer and/or accept these items, up to
this total, with this counterpart, in this session, until this time. The agent key signs every
message, and each message carries the hash of the one before it, so a dropped, edited or reordered
message breaks the chain. A chain cannot show that its tail was cut, so both agents also sign the
final head; only then does `identity.verify_transcript` accept the record.

The counterpart checks the grant, not just the agent it was issued to: a limit that only the sender
enforces binds nobody. Terms are an item name and an integer, never free text, because every string
here was written by another owner. `Signer` is the one place that holds the agent key: it checks the
whole record, the grant and the owner's red lines before it signs.

Needs the `crypto` extra. Two owners per record. Out of scope: revoking a grant before it expires
and hiding the content from the relay.
"""
import contextlib
import copy
import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, Optional

try:
    import fcntl
except ImportError:  # Windows: records still verify there, but `Signer` refuses to sign
    fcntl = None

from ..preferences import PreferenceSheet
from ..transcript import canonical_json
from .identity import AgentCard, Identity, _norm

RECORD_TYPE = "commitment-record/0.1"
ACTIONS = ("offer", "accept")
MAX_AMOUNT = 2 ** 53 - 1  # the largest integer every JSON reader keeps exact

_GRANT_KEYS = {"type", "issuer", "audience", "agent_key", "session", "actions", "items",
               "max_amount", "expires", "sig"}
_MESSAGE_KEYS = {"type", "session", "sender", "action", "terms", "prev_hash", "sig"}
_KEY = re.compile(r"[0-9a-f]{64}")
_SIG = re.compile(r"[0-9a-f]{128}")
_ITEM = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


class InvalidCommitment(ValueError):
    """The record does not verify."""


class CommitmentRefused(ValueError):
    """The signer will not sign. The reason never names a red line."""


class CommitmentTranscript:
    """Grants, the message chain and each owner's signature over the final head."""

    def __init__(self, grants: Dict[str, dict], messages: Optional[list] = None,
                 heads: Optional[Dict[str, str]] = None):
        self.grants = grants
        self.messages = messages if messages is not None else []
        self.heads = heads if heads is not None else {}

    def to_dict(self) -> dict:
        return copy.deepcopy({"type": RECORD_TYPE, "grants": self.grants,
                              "messages": self.messages, "heads": self.heads})

    @classmethod
    def from_dict(cls, data: Any) -> "CommitmentTranscript":
        if not isinstance(data, dict) or set(data) != {"type", "grants", "messages", "heads"} \
                or data["type"] != RECORD_TYPE:
            raise ValueError(f"not a {RECORD_TYPE} record")
        data = copy.deepcopy(data)
        return cls(data["grants"], data["messages"], data["heads"])


def derive_session(contributions: Dict[str, str]) -> str:
    """The session id from one fresh random hex string per owner (`secrets.token_hex(16)`). Each
    side derives it itself: no single party can then bring back the id of an earlier session."""
    if len(contributions) < 2 or not all(
            isinstance(c, str) and re.fullmatch(r"[0-9a-f]{32,128}", c) for c in contributions.values()):
        raise ValueError("every owner must contribute 32 to 128 lowercase hex digits")
    return _digest({"type": "session/0.1", "contributions": contributions})


def issue_grant(owner: Identity, *, agent_key: str, audience: str, session: str, actions, items,
                max_amount: int, expires: int) -> dict:
    """Sign a grant with the owner's root key, which has no reason to be on the agent's host.
    `max_amount` caps the sum of all deals in the session; `expires` is Unix time in seconds."""
    body = {"type": "grant/0.1", "issuer": owner.owner, "audience": audience, "agent_key": agent_key,
            "session": session, "actions": list(actions), "items": list(items),
            "max_amount": max_amount, "expires": expires}
    grant = {**body, "sig": owner.sign(_bytes(body))}
    _check_grant(grant, owner.owner, audience, owner.card().pubkey_hex, session)
    return grant


def envelope(agent: Identity, t: CommitmentTranscript, session: str, action: str, terms: dict) -> dict:
    """Sign the next message. Checks nothing: agents go through `Signer`."""
    body = {"type": "commitment/0.1", "session": session, "sender": agent.owner, "action": action,
            "terms": dict(terms), "prev_hash": _head(t, session)}
    return {**body, "sig": agent.sign(_bytes(body))}


def close_head(agent: Identity, t: CommitmentTranscript, session: str) -> str:
    """Sign the final head. Checks nothing: agents go through `Signer`."""
    return agent.sign(_head_payload(t, session))


def verify_commitments(t: CommitmentTranscript, roster: Dict[str, str], session: str) -> bool:
    """True when the record is authentic, complete and inside both grants. That is not the same as
    a deal: only an `accept` message is one. Expiry is NOT judged here: True does not prove a grant was
    valid when its messages were signed. The record holds no trusted time, and only an honest
    `Signer` refuses an expired grant, so a stolen agent key and a colluding counterpart can make a
    record that verifies after the grant expired. For live use compare `expires` with your clock."""
    try:
        _replay(t, roster, session)
        _require(isinstance(t.heads, dict) and set(t.heads) == set(t.grants))
        for owner, sig in t.heads.items():
            _check_sig(t.grants[owner]["agent_key"], _head_payload(t, session), sig)
    except InvalidCommitment:
        return False
    return True


class Signer:
    """Holds one agent key and one grant. Run it outside the process that reads counterpart text.

    What it has signed is saved under `state_dir` (default `~/.parley/signer`) in a file named after
    the grant, so a restart or a second signer on the same grant continues the same history. The file
    is on disk before a signature is released; a crash in between leaves a record that this signer
    refuses, and the way on is a new session and grant. The directory must survive restarts, so mount
    a volume in a container. It must be on one host's local disk: signers that do not share it do not
    see each other. Deleted state is noticed only while the relay still shows our earlier
    signature; if both are gone, the limit starts over.

    ponytail: `os.fsync` only, so a power cut can still lose the last write on macOS; use
    F_FULLFSYNC if a signer runs on hardware where that matters."""

    def __init__(self, agent: Identity, grant: dict, sheet: PreferenceSheet, *,
                 roster: Dict[str, str], session: str, state_dir=None):
        if not agent.owner == grant["issuer"] == sheet.owner:
            raise ValueError("the agent, the grant and the sheet must belong to one owner")
        if agent.card().pubkey_hex != grant["agent_key"]:
            raise ValueError("the grant names another agent key")
        try:  # a grant the verifier rejects, e.g. 100.0 for 100, would get its own state file
            _check_grant(grant, agent.owner, grant["audience"], roster[agent.owner], session)
        except (InvalidCommitment, KeyError):
            raise ValueError("the grant is not valid for this owner, roster and session") from None
        self.owner = agent.owner
        self._agent, self._grant, self._sheet = agent, copy.deepcopy(grant), sheet
        self._roster, self._session = dict(roster), session
        self._grant_id = _digest(_unsigned(grant))
        self._dir = Path(state_dir or Path.home() / ".parley" / "signer").absolute()

    def send(self, t: CommitmentTranscript, action: str, terms: dict) -> None:
        """Append a signed offer or accept, or raise `CommitmentRefused` and sign nothing.

        Refuses once the record shows a signed head. A relay that strips heads can still get a
        message signed, and that record never verifies."""
        terms = copy.deepcopy(terms)  # what is checked is what gets signed
        with self._exclusive():
            state = self._check(t)
            if t.heads:  # a new message would void a signed head, and its signer cannot sign again
                raise CommitmentRefused("the record is closed")
            try:
                state.apply(t.grants, self.owner, action, terms)
            except InvalidCommitment:
                raise CommitmentRefused("outside the grant or not a valid next step") from None
            try:
                feasible = self._sheet.evaluate(dict(terms)).feasible
            except Exception:  # raising in here would carry the owner's error along as __context__
                feasible = False
            if not feasible:
                raise CommitmentRefused("red-line")
            message = envelope(self._agent, t, self._session, action, terms)
            self._save(len(t.messages) + 1, _digest(message), closed=False)
            t.messages.append(message)

    def close(self, t: CommitmentTranscript) -> None:
        """Sign the final head. After this the signer signs no further message."""
        with self._exclusive():
            self._check(t)
            sig = close_head(self._agent, t, self._session)
            count = len(t.messages)
            self._save(count, _head(t, self._session) if count else None, closed=True)
            t.heads[self.owner] = sig

    def _check(self, t: CommitmentTranscript) -> "_State":
        saved = self._load()
        if saved["closed"]:
            raise CommitmentRefused("already closed")
        try:
            state = _replay(t, self._roster, self._session, now=time.time())
            _require(t.grants[self.owner] == self._grant)
            _require(isinstance(t.heads, dict))
            count, head = saved["length"], saved["head"]
            _require(all(m["sender"] != self.owner for m in t.messages[count:]))  # signed, yet not in the state
            _require(count == 0 or (len(t.messages) >= count and _digest(t.messages[count - 1]) == head))
        except InvalidCommitment:
            raise CommitmentRefused("the record does not verify") from None
        return state

    @contextlib.contextmanager
    def _exclusive(self):
        """One send or close at a time per grant, across threads, signers and processes. Each call
        opens the lock file anew, because `flock` excludes per open file, not per process."""
        if fcntl is None:
            raise CommitmentRefused("signing needs POSIX file locks")
        fd = None
        try:
            try:
                self._dir.mkdir(mode=0o700, parents=True, exist_ok=True)
                fd = os.open(self._dir / f"{self._grant_id}.lock", os.O_RDWR | os.O_CREAT, 0o600)
                fcntl.flock(fd, fcntl.LOCK_EX)
            except OSError:
                raise CommitmentRefused("the signer state cannot be locked") from None
            yield
        finally:
            if fd is not None:
                os.close(fd)  # releases the lock; the file stays, or two holders could lock two files

    def _load(self) -> dict:
        fresh = {"type": "signer-state/0.1", "grant": self._grant_id, "length": 0, "head": None,
                 "closed": False}
        try:
            saved = json.loads((self._dir / f"{self._grant_id}.json").read_bytes())
            _require(isinstance(saved, dict) and set(saved) == set(fresh))
            _require(saved["type"] == fresh["type"] and saved["grant"] == self._grant_id)
            _require(type(saved["length"]) is int and saved["length"] >= 0 and type(saved["closed"]) is bool)
            _require(_match(_KEY, saved["head"]) if saved["length"] else saved["head"] is None)
        except FileNotFoundError:
            return fresh
        except (OSError, ValueError, RecursionError):
            raise CommitmentRefused("the signer state is unreadable") from None
        return saved

    def _save(self, length: int, head: Optional[str], closed: bool) -> None:
        """Replace the state file whole and flush it, or refuse: the caller releases nothing before."""
        data = _bytes({"type": "signer-state/0.1", "grant": self._grant_id, "length": length,
                       "head": head, "closed": closed})
        tmp = self._dir / f"{self._grant_id}.tmp"
        try:
            with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self._dir / f"{self._grant_id}.json")
            directory = os.open(self._dir, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except OSError:
            raise CommitmentRefused("the signer state cannot be saved") from None


class _State:
    """What the messages so far amount to: the open offer and what each owner has committed."""

    def __init__(self, owners):
        self.offer = None  # (sender, terms); a newer offer replaces it, an accept consumes it
        self.spent = {owner: 0 for owner in owners}

    def apply(self, grants, sender, action, terms) -> None:
        grant = grants[sender]
        _require(isinstance(terms, dict) and set(terms) == {"item", "amount"})
        _require(_match(_ITEM, terms["item"]) and _amount(terms["amount"]))
        _require(action in ACTIONS and action in grant["actions"] and terms["item"] in grant["items"])
        _require(self.spent[sender] + terms["amount"] <= grant["max_amount"])
        if action == "offer":
            self.offer = (sender, terms)
            return
        _require(self.offer is not None and self.offer[0] != sender and self.offer[1] == terms)
        self.offer = None
        for owner in self.spent:
            self.spent[owner] += terms["amount"]


def _replay(t, roster, session, now=None) -> _State:
    """Check grants and every message from the start; raise `InvalidCommitment` at the first fault."""
    _require(isinstance(t.grants, dict) and len(t.grants) == 2 and set(t.grants) == set(roster))
    _require(isinstance(t.messages, list))
    ana, bob = t.grants
    for owner, other in ((ana, bob), (bob, ana)):
        _check_grant(t.grants[owner], owner, other, _norm(roster[owner]), session)
        _require(now is None or now < t.grants[owner]["expires"])
    keys = {_norm(k) for k in roster.values()} | {g["agent_key"] for g in t.grants.values()}
    _require(len(keys) == 4)  # one key per role: no shared agent, no root key on the agent's host
    state, prev = _State(t.grants), _genesis(t, session)
    for m in t.messages:
        _require(isinstance(m, dict) and set(m) == _MESSAGE_KEYS and m["type"] == "commitment/0.1")
        _require(m["session"] == session and m["prev_hash"] == prev)
        _require(isinstance(m["sender"], str) and m["sender"] in t.grants)
        state.apply(t.grants, m["sender"], m["action"], m["terms"])
        _check_sig(t.grants[m["sender"]]["agent_key"], _bytes(_unsigned(m)), m["sig"])
        prev = _digest(m)
    return state


def _check_grant(g, issuer, audience, root_key, session) -> None:
    _require(isinstance(g, dict) and set(g) == _GRANT_KEYS and g["type"] == "grant/0.1")
    _require(g["issuer"] == issuer and g["audience"] == audience and g["session"] == session)
    # a chosen name like "room1" gets reused, and reuse allows replay; the format cannot prove derivation
    _require(_match(_KEY, session))
    _require(isinstance(g["actions"], list) and all(a in ACTIONS for a in g["actions"]))
    _require(isinstance(g["items"], list) and all(_match(_ITEM, i) for i in g["items"]))
    _require(_amount(g["max_amount"]) and _amount(g["expires"]) and _match(_KEY, g["agent_key"]))
    _check_sig(root_key, _bytes(_unsigned(g)), g["sig"])


def _check_sig(key, message, sig) -> None:
    _require(_match(_SIG, sig) and AgentCard(owner="", pubkey_hex=key).verify(message, sig))


def _genesis(t, session) -> str:
    """The first `prev_hash` covers the grants, so neither can be swapped under signed messages."""
    return _digest({"type": "commitment-genesis/0.1", "session": session, "grants": t.grants})


def _head(t, session) -> str:
    return _digest(t.messages[-1]) if t.messages else _genesis(t, session)


def _head_payload(t, session) -> bytes:
    return _bytes({"type": "commitment-head/0.1", "session": session, "length": len(t.messages),
                   "head": _head(t, session)})


def _unsigned(d) -> dict:
    return {k: v for k, v in d.items() if k != "sig"}


def _bytes(obj) -> bytes:
    return canonical_json(obj).encode("utf-8")


def _digest(obj) -> str:
    return hashlib.sha256(_bytes(obj)).hexdigest()


def _match(pattern, value) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _amount(value) -> bool:
    return type(value) is int and 0 < value <= MAX_AMOUNT


def _require(ok) -> None:
    if not ok:
        raise InvalidCommitment("invalid commitment record")

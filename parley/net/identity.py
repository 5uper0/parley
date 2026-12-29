"""Ed25519 identity for bots: signed Agent Cards, signed verdicts, signed acceptances.

Optional layer (needs the `crypto` extra / pynacl). A signed verdict binds a key to the exact
(option, verdict) pair, so the coordinator that assembles the transcript cannot alter a
signed verdict or move it to a different option. Signatures verify against the pubkey carried
in the same record unless the caller passes a roster of keys each owner pinned: without one
that is tamper-evidence, not proof of who signed. See SECURITY.md.
"""
from dataclasses import dataclass

from nacl.encoding import HexEncoder
from nacl.exceptions import BadSignatureError
from nacl.signing import SigningKey, VerifyKey

from ..ratify import acceptance_payload
from ..transcript import canonical_json


def verdict_payload(option, owner, acceptable, score, reason, session=None, nonce=None) -> bytes:
    """Canonical bytes a bot signs for one verdict — binds owner+option+content.

    `type` separates this domain from acceptance signatures (`ratify.acceptance_payload`).
    With a session id and a nonce (chosen by the room, per option per run) the type is
    `verdict/0.2`: a genuine signed verdict cannot be replayed into another run (R2)."""
    body = {"type": "verdict/0.1", "owner": owner, "option": option, "acceptable": acceptable,
            "score": score, "reason": reason}
    if session is not None or nonce is not None:
        body.update(type="verdict/0.2", session=session, nonce=nonce)
    return canonical_json(body).encode("utf-8")


def _norm(pubkey_hex):
    """Hex is case-insensitive to the verifier, so compare keys in one case only."""
    return pubkey_hex.lower() if isinstance(pubkey_hex, str) else pubkey_hex


@dataclass(frozen=True)
class AgentCard:
    owner: str
    pubkey_hex: str
    protocol: str = "parley/0.1"

    def verify(self, message: bytes, sig_hex: str) -> bool:
        try:
            VerifyKey(self.pubkey_hex, encoder=HexEncoder).verify(message, bytes.fromhex(sig_hex))
            return True
        except (BadSignatureError, ValueError, TypeError):
            return False

    def to_dict(self) -> dict:
        return {"owner": self.owner, "pubkey_hex": self.pubkey_hex, "protocol": self.protocol}

    @classmethod
    def from_dict(cls, d: dict) -> "AgentCard":
        return cls(owner=d["owner"], pubkey_hex=d["pubkey_hex"],
                   protocol=d.get("protocol", "parley/0.1"))


class Identity:
    def __init__(self, owner: str, signing_key: SigningKey):
        self.owner = owner
        self._sk = signing_key

    @classmethod
    def generate(cls, owner: str) -> "Identity":
        return cls(owner, SigningKey.generate())

    def card(self) -> AgentCard:
        pub = self._sk.verify_key.encode(encoder=HexEncoder).decode()
        return AgentCard(owner=self.owner, pubkey_hex=pub)

    def sign(self, message: bytes) -> str:
        return self._sk.sign(message).signature.hex()

    def sign_verdict(self, option, verdict) -> str:
        return self.sign(verdict_payload(
            option, verdict.owner, verdict.acceptable, verdict.score, verdict.reason,
            getattr(verdict, "session", None), getattr(verdict, "nonce", None)))

    def sign_acceptance(self, payload: bytes) -> tuple:
        """`ratify.Signer`: sign the canonical acceptance bytes, return (sig_hex, pubkey_hex)."""
        return self.sign(payload), self.card().pubkey_hex


def verify_acceptance(acceptance, roster=None) -> bool:
    """A signed `ratify.Acceptance` must validate against its own pubkey over its own content.

    Unsigned acceptances fail: ratification is the one step where a missing signature is never
    an acceptable downgrade. This proves the record was not altered after signing; it does not
    prove the `owner` named in it holds the key — the pubkey is self-attested by the record
    under test, and the owner -> key roster pin lands in v0.2 (SECURITY.md).
    """
    if not acceptance.sig or not acceptance.pubkey_hex:
        return False
    if roster is not None and _norm(roster.get(acceptance.owner)) != _norm(acceptance.pubkey_hex):
        return False  # R1: the key must be the one this owner pinned at join, not one the host minted
    card = AgentCard(owner=acceptance.owner, pubkey_hex=acceptance.pubkey_hex)
    try:
        payload = acceptance_payload(acceptance.owner, acceptance.decision,
                                     acceptance.transcript_hash, acceptance.accepted)
        return card.verify(payload, acceptance.sig)
    except (TypeError, ValueError, RecursionError):
        return False  # a payload that cannot be encoded was never signed


def verify_transcript(transcript, require_signed: bool = False, expected_session=None,
                      roster=None) -> bool:
    """Every SIGNED verdict must validate against its own pubkey for its own option.

    Returns False if any signed verdict fails — i.e. the coordinator fabricated or
    altered it. This is what stops a dishonest coordinator from lying about who agreed
    to what.

    Unsigned (local) verdicts are skipped by default, so a mixed local/remote transcript
    still verifies. That default is fail-OPEN against a *downgrade* attack: a coordinator
    that strips signatures makes the check pass silently. When every participant is
    expected to sign (the all-remote case), pass ``require_signed=True`` — then a verdict
    missing its ``sig``/``pubkey_hex`` fails closed.

    ``expected_session`` (R2): when given, every verdict must be run-bound to exactly that
    session, and no nonce may repeat, so a verdict from another run, or one reused inside this
    run, fails. A transcript with stripped bindings fails closed.

    ``roster`` (R1): ``{owner: pubkey_hex}`` pinned by each owner at join, out of band from the
    host. A signed verdict must carry exactly its owner's pinned key, otherwise a host that mints
    its own keys could forge a transcript that verifies. The roster must come from the owners,
    never from the receipt. Independently of a roster, one key may not stand for two owners and
    one owner may not use two keys in the same record.

    A `commitment.CommitmentTranscript` has no lenient mode: ``roster`` and ``expected_session``
    are required, and leaving either out raises ``ValueError`` instead of checking less.
    """
    from .commitment import CommitmentTranscript, verify_commitments  # it imports this module
    if isinstance(transcript, CommitmentTranscript):
        if not isinstance(roster, dict):
            raise ValueError("a commitment record needs a roster: {owner: pubkey_hex}, pinned out of band")
        if not isinstance(expected_session, str) or not expected_session:
            raise ValueError("a commitment record needs the expected session id")
        return verify_commitments(transcript, roster, expected_session)
    if roster is not None or expected_session is not None:
        require_signed = True  # a pin or a session binding on an unsigned verdict binds nothing
    roster = {o: _norm(k) for o, k in roster.items()} if roster is not None else None
    if require_signed and not (transcript.entries and all(e["verdicts"] for e in transcript.entries)):
        return False
    seen_nonces = set()
    key_of, owners_of = {}, {}
    for entry in transcript.entries:
        for v in entry["verdicts"]:
            if expected_session is not None:
                if v.get("session") != expected_session or not isinstance(v.get("nonce"), str) \
                        or not v["nonce"] or v["nonce"] in seen_nonces:
                    return False
                seen_nonces.add(v["nonce"])
            if not v.get("sig") or not v.get("pubkey_hex"):
                if require_signed:
                    return False  # fail closed: an expected signature is missing (downgrade)
                continue
            pub = _norm(v["pubkey_hex"])
            if roster is not None and roster.get(v["owner"]) != pub:
                return False
            if key_of.setdefault(v["owner"], pub) != pub:
                return False
            if owners_of.setdefault(pub, v["owner"]) != v["owner"]:
                return False
            card = AgentCard(owner=v["owner"], pubkey_hex=v["pubkey_hex"])
            payload = verdict_payload(
                entry["option"], v["owner"], v["acceptable"], v["score"], v["reason"],
                v.get("session"), v.get("nonce"))
            if not card.verify(payload, v["sig"]):
                return False
    return True

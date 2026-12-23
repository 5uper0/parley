"""When does the two-party demo count as a success? The library may hold several deals in one
record; the demo claims one, so it accepts exactly one, and only when both sides hold the same one.
`scripts/a2a_demo.sh` (not written yet) prints one `outcome` per run."""
from parley.net.commitment import CommitmentTranscript, verify_commitments


def judge(record, *, task, roster, session):
    """One side's view of its own copy: ("success", pair), ("failure", None) or ("unknown", None).
    "unknown" means the record is not closed; nothing else in it was checked."""
    try:
        t = CommitmentTranscript.from_dict(record)
        if len(t.heads) < len(t.grants):  # no final: the deal may or may not exist on the other side
            return "unknown", None
        if not verify_commitments(t, roster, session):
            return "failure", None
    except (ValueError, TypeError, RecursionError):  # deep nesting from the peer
        return ("unknown" if record is None else "failure"), None
    accepts = [i for i, m in enumerate(t.messages) if m["action"] == "accept"]
    if len(accepts) != 1 or t.messages[accepts[0]]["terms"]["item"] != task:
        return "failure", None
    i = accepts[0]  # a verified accept always follows its offer; a newer offer replaces an older one
    offer = next(m for m in reversed(t.messages[:i]) if m["action"] == "offer")
    return "success", (offer["sig"], t.messages[i]["sig"])


def outcome(one, other):
    """Join both `judge` results. Success needs the identical accepted pair on both sides."""
    if "unknown" in (one[0], other[0]):
        return "unknown"
    return "success" if one == other and one[0] == "success" else "failure"

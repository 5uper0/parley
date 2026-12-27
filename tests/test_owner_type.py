"""An owner name is a string everywhere a record or a sheet enters from outside."""
import pytest

from parley.spec import PartySpec
from parley.transcript import Transcript


@pytest.mark.parametrize("owner", [1, None, ["P"]])
def test_transcript_from_dict_rejects_a_non_string_owner(owner):
    record = {"entries": [{"option": "a", "verdicts": [
        {"owner": owner, "acceptable": True, "score": 0.5, "reason": "ok",
         "sig": None, "pubkey_hex": None}]}], "result": None}
    with pytest.raises(ValueError, match="owner"):
        Transcript.from_dict(record)


@pytest.mark.parametrize("owner", [1, None, ["P"]])
def test_party_from_dict_rejects_a_non_string_owner(owner):
    with pytest.raises(ValueError, match="owner"):
        PartySpec.from_dict({"owner": owner})

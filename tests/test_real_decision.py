"""The Exp 1 flow, driven end to end without a human at the keyboard.

The interesting properties are not "it prints something". They are: a participant cannot
accept an outcome their own sheet rejects, a deadlock is reported honestly instead of forced,
the receipt distinguishes unanimous acceptance from an honestly computed outcome, and one
participant's position never reaches another participant's screen.
"""
import glob
import json
import os
import re
import sys
from http.client import IncompleteRead

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "examples"))

import real_decision as rd  # noqa: E402

from parley.spec import Constraint, DecisionSpec, PartySpec, UtilityTerm  # noqa: E402

OPTIONS = [
    {"id": "tue", "day": "Tuesday", "cost": 30, "reviewed": True},
    {"id": "wed", "day": "Wednesday", "cost": 90, "reviewed": True},
    {"id": "skip", "day": "Tuesday", "cost": 5, "reviewed": False},
]


def scripted(lines):
    """An `ask` that reads from a script and fails loudly when the flow asks for more."""
    it = iter(lines)

    def ask(_prompt=""):
        try:
            return next(it)
        except StopIteration:  # pragma: no cover - only on a broken test script
            raise AssertionError("the flow asked for more input than the script provides")

    return ask


def collector():
    out = []

    def say(text=""):
        out.append(str(text))

    return out, say


def party(owner, hard=(), utility=()):
    return PartySpec(owner=owner, hard=list(hard), utility=list(utility))


# --- loading the shared option set ------------------------------------------------------

def test_load_options_accepts_a_recipe_and_a_bare_list(tmp_path):
    recipe = tmp_path / "recipe.json"
    recipe.write_text(json.dumps({"title": "Pick a slot", "options": OPTIONS}))
    title, options = rd.load_options(str(recipe))
    assert title == "Pick a slot"
    assert options == OPTIONS

    bare = tmp_path / "bare.json"
    bare.write_text(json.dumps(OPTIONS))
    title, options = rd.load_options(str(bare))
    assert options == OPTIONS


@pytest.mark.parametrize("payload", ['{"title": "x"}', '{"options": []}', '{"options": [1, 2]}'])
def test_load_options_rejects_an_unusable_file(tmp_path, payload):
    path = tmp_path / "bad.json"
    path.write_text(payload)
    with pytest.raises(ValueError):
        rd.load_options(str(path))


# --- manual position entry --------------------------------------------------------------

def test_manual_position_records_what_was_typed_and_nothing_else():
    ask = scripted(["cost <= 50", "", "day Tuesday 2", ""])
    _, say = collector()
    spec = rd.manual_position(ask, say, "Ana", OPTIONS)

    assert [(c.attr, c.op, c.value) for c in spec.hard] == [("cost", "<=", 50)]
    assert [(t.attr, t.prefer, t.weight) for t in spec.utility] == [("day", "Tuesday", 2.0)]


def test_manual_position_rejects_an_unknown_operator_before_the_parley_starts():
    ask = scripted(["cost =< 50", "cost <= 50", "", ""])
    out, say = collector()
    spec = rd.manual_position(ask, say, "Ana", OPTIONS)

    assert len(spec.hard) == 1  # the typo was refused, the correction kept
    assert any("unknown operator" in line for line in out)


def test_manual_position_keeps_a_malformed_line_out_of_the_sheet():
    ask = scripted(["cost", "", ""])
    out, say = collector()
    spec = rd.manual_position(ask, say, "Ana", OPTIONS)

    assert spec.hard == []
    assert any("three parts" in line for line in out)


# --- ratification -----------------------------------------------------------------------

def _agreed_run():
    parties = [
        party("Ana", hard=[Constraint("reviewed", "==", True)],
              utility=[UtilityTerm("cost", weight=1.0, direction="lower", lo=0, hi=90)]),
        party("Bob", utility=[UtilityTerm("day", weight=1.0, prefer="Tuesday")]),
    ]
    result = DecisionSpec("Pick a slot", OPTIONS, parties).run()
    return parties, result


def test_a_red_line_blocks_the_tempting_option():
    _, result = _agreed_run()
    assert result.status == "agreed"
    assert result.decision["id"] == "tue"  # "skip" is cheaper but unreviewed


def test_accepting_produces_a_unanimous_receipt():
    parties, result = _agreed_run()
    ask = scripted(["yes", "", "yes", ""])
    _, say = collector()

    acceptances = rd.collect_ratifications(ask, say, parties, result)
    data = rd.receipt("Pick a slot", result, acceptances, {"Ana", "Bob"})

    assert data["unanimous_acceptance"] is True
    assert data["max_min_verified"] is True
    assert [a["accepted"] for a in data["acceptances"]] == [True, True]


def test_one_declining_participant_breaks_unanimity_without_breaking_the_record():
    parties, result = _agreed_run()
    ask = scripted(["yes", "", "no", ""])
    _, say = collector()

    acceptances = rd.collect_ratifications(ask, say, parties, result)
    data = rd.receipt("Pick a slot", result, acceptances, {"Ana", "Bob"})

    assert data["unanimous_acceptance"] is False
    assert data["max_min_verified"] is True  # the coordinator still computed honestly


def test_a_participant_cannot_accept_what_their_own_sheet_rejects():
    """The screen tells them a red line was crossed, and an accept is downgraded to a decline."""
    parties, result = _agreed_run()
    # Ana signs up to a sheet that rejects the decision the parley actually reached.
    parties[0] = party("Ana", hard=[Constraint("day", "==", "Wednesday")])
    ask = scripted(["yes", "", "yes", ""])
    out, say = collector()

    acceptances = rd.collect_ratifications(ask, say, parties, result)

    assert acceptances[0].owner == "Ana"
    assert acceptances[0].accepted is False
    assert any("CROSSES a red line" in line for line in out)


def test_ratification_binds_the_exact_record():
    parties, result = _agreed_run()
    ask = scripted(["yes", "", "yes", ""])
    _, say = collector()

    acceptances = rd.collect_ratifications(ask, say, parties, result)
    assert {a.transcript_hash for a in acceptances} == {result.transcript.hash()}
    assert all(a.decision == result.decision for a in acceptances)


# --- deadlock ---------------------------------------------------------------------------

def test_deadlock_is_reported_honestly_and_forces_nothing():
    parties = [
        party("Ana", hard=[Constraint("day", "==", "Tuesday")]),
        party("Bob", hard=[Constraint("day", "==", "Wednesday")]),
    ]
    result = DecisionSpec("Impossible", OPTIONS, parties).run()
    assert result.status == "deadlock"

    data = rd.receipt("Impossible", result, [], {"Ana", "Bob"})
    out, say = collector()
    rd.report(say, data)

    assert data["decision"] is None
    assert data["unanimous_acceptance"] is False
    assert data["max_min_verified"] is True  # an honest deadlock verifies as honest
    assert any("DEADLOCK" in line for line in out)


# --- privacy ----------------------------------------------------------------------------

def test_one_participants_red_line_never_reaches_another_participants_screen():
    parties, result = _agreed_run()
    parties[0] = party("Ana", hard=[Constraint("salary_floor", ">=", 99000)])
    ask = scripted(["no", "", "yes", ""])
    out, say = collector()

    rd.collect_ratifications(ask, say, parties, result)
    printed = "\n".join(out)
    bob_screen = printed.split("Bob, review the outcome privately")[-1]

    assert "salary_floor" not in bob_screen
    assert "99000" not in bob_screen


def test_the_receipt_carries_masked_verdicts_only():
    parties, result = _agreed_run()
    ask = scripted(["yes", "", "yes", ""])
    _, say = collector()
    acceptances = rd.collect_ratifications(ask, say, parties, result)

    blob = json.dumps(rd.receipt("Pick a slot", result, acceptances, {"Ana", "Bob"}))

    assert "reviewed == True" not in blob  # no constraint description leaks
    for entry in json.loads(blob)["transcript"]["entries"]:
        for verdict in entry["verdicts"]:
            assert set(verdict) <= {"owner", "acceptable", "score", "reason", "sig", "pubkey_hex"}
            assert verdict["reason"] in ("ok", "red-line")


# --- argument handling ------------------------------------------------------------------

def test_main_refuses_a_one_sided_parley(tmp_path, monkeypatch):
    path = tmp_path / "o.json"
    path.write_text(json.dumps(OPTIONS))
    monkeypatch.setattr(rd, "_default_io", lambda: (scripted([]), lambda *_: None))

    assert rd.main(["--options", str(path), "--participants", "Ana"]) == 2


def test_main_refuses_duplicate_names(tmp_path, monkeypatch):
    path = tmp_path / "o.json"
    path.write_text(json.dumps(OPTIONS))
    monkeypatch.setattr(rd, "_default_io", lambda: (scripted([]), lambda *_: None))

    assert rd.main(["--options", str(path), "--participants", "Ana,Ana"]) == 2


def test_main_runs_the_whole_flow_in_manual_mode_and_writes_a_receipt(tmp_path, monkeypatch):
    path = tmp_path / "o.json"
    path.write_text(json.dumps({"title": "Pick a slot", "options": OPTIONS}))
    out_path = tmp_path / "receipt.json"

    script = [
        "",                                          # options agreed
        "reviewed == true", "", "cost 30 1", "", "",  # Ana: red line, end; preference, end; hand over
        "", "day Tuesday 1", "", "",                  # Bob: no red line; preference, end; hand over
        "yes", "", "yes", "",                         # both ratify
    ]
    monkeypatch.setattr(rd, "_default_io", lambda: (scripted(script), lambda *_: None))

    code = rd.main(["--options", str(path), "--participants", "Ana,Bob",
                    "--manual", "--receipt", str(out_path)])

    assert code == 0
    data = json.loads(out_path.read_text())
    assert data["status"] == "agreed"
    assert data["decision"]["id"] == "tue"
    assert data["unanimous_acceptance"] is True
    assert data["max_min_verified"] is True
    assert len(data["transcript_hash"]) == 64


# --- signed ratification and a checkable receipt ------------------------------------------

def test_receipt_records_who_took_part():
    parties, result = _agreed_run()
    ask = scripted(["yes", "", "yes", ""])
    _, say = collector()
    acceptances = rd.collect_ratifications(ask, say, parties, result)
    data = rd.receipt("Pick a slot", result, acceptances, {"Bob", "Ana"})
    assert data["participants"] == ["Ana", "Bob"]


def test_ratification_stays_unsigned_when_no_signer_is_available():
    parties, result = _agreed_run()
    ask = scripted(["yes", "", "yes", ""])
    _, say = collector()
    acceptances = rd.collect_ratifications(ask, say, parties, result, signers={})
    assert all(a.sig is None and a.pubkey_hex is None for a in acceptances)


def test_default_signers_are_empty_without_pynacl(monkeypatch):
    monkeypatch.setitem(sys.modules, "nacl", None)
    monkeypatch.setitem(sys.modules, "parley.net.identity", None)
    assert rd.default_signers(["Ana", "Bob"]) == {}


def test_default_signers_give_each_participant_their_own_key():
    pytest.importorskip("nacl")
    signers = rd.default_signers(["Ana", "Bob"])
    assert set(signers) == {"Ana", "Bob"}
    payload = b"x"
    assert signers["Ana"](payload)[1] != signers["Bob"](payload)[1]


def test_ratification_is_signed_when_a_signer_is_available():
    pytest.importorskip("nacl")
    from parley.net.identity import verify_acceptance

    parties, result = _agreed_run()
    signers = rd.default_signers(["Ana", "Bob"])
    ask = scripted(["yes", "", "yes", ""])
    out, say = collector()
    acceptances = rd.collect_ratifications(ask, say, parties, result, signers=signers)

    assert all(verify_acceptance(a) for a in acceptances)
    assert {a.pubkey_hex for a in acceptances} == {signers[n](b"")[1] for n in ("Ana", "Bob")}
    printed = "\n".join(out)
    for a in acceptances:  # each person sees the key their acceptance carries
        assert a.pubkey_hex in printed
    data = rd.receipt("Pick a slot", result, acceptances, {"Ana", "Bob"})
    assert data["unanimous_acceptance"] is True


def test_a_refused_accept_is_downgraded_and_still_signed():
    pytest.importorskip("nacl")
    from parley.net.identity import verify_acceptance

    parties, result = _agreed_run()
    parties[0] = party("Ana", hard=[Constraint("day", "==", "Wednesday")])
    ask = scripted(["yes", "", "yes", ""])
    _, say = collector()
    acceptances = rd.collect_ratifications(ask, say, parties, result,
                                          signers=rd.default_signers(["Ana", "Bob"]))
    assert acceptances[0].accepted is False and verify_acceptance(acceptances[0])


def test_main_writes_a_receipt_the_verifier_accepts(tmp_path, monkeypatch):
    import importlib.util
    import subprocess

    path = tmp_path / "o.json"
    path.write_text(json.dumps({"title": "Pick a slot", "options": OPTIONS}))
    out_path = tmp_path / "receipt.json"
    script = ["", "reviewed == true", "", "cost 30 1", "", "",
              "", "day Tuesday 1", "", "", "yes", "", "yes", ""]
    monkeypatch.setattr(rd, "_default_io", lambda: (scripted(script), lambda *_: None))
    assert rd.main(["--options", str(path), "--participants", "Ana,Bob",
                    "--manual", "--receipt", str(out_path)]) == 0

    verifier = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts",
                            "verify-receipt.py")
    proc = subprocess.run([sys.executable, verifier, str(out_path)],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    data = json.loads(out_path.read_text())
    assert data["participants"] == ["Ana", "Bob"]
    spec = importlib.util.spec_from_file_location("verify_receipt", verifier)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    report = mod.verify(data)
    assert report["ok"] is True
    # Unsigned is the default on purpose: the keys would be made by this same process, so a
    # signature could never say who accepted, and an unsigned receipt verifies without pynacl.
    assert {a["signature"] for a in report["acceptances"]} == {"unsigned"}


def test_sign_flag_signs_and_the_receipt_still_verifies(tmp_path, monkeypatch):
    """--sign is the opt-in path; it must still produce a receipt the verifier accepts."""
    import importlib.util
    import subprocess

    pytest.importorskip("nacl")
    path = tmp_path / "o.json"
    path.write_text(json.dumps({"title": "Pick a slot", "options": OPTIONS}))
    out_path = tmp_path / "receipt.json"
    script = ["", "reviewed == true", "", "cost 30 1", "", "",
              "", "day Tuesday 1", "", "", "yes", "", "yes", ""]
    monkeypatch.setattr(rd, "_default_io", lambda: (scripted(script), lambda *_: None))
    assert rd.main(["--options", str(path), "--participants", "Ana,Bob",
                    "--manual", "--sign", "--receipt", str(out_path)]) == 0

    verifier = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts",
                            "verify-receipt.py")
    proc = subprocess.run([sys.executable, verifier, str(out_path)],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    spec = importlib.util.spec_from_file_location("verify_receipt", verifier)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    report = mod.verify(json.loads(out_path.read_text()))
    assert report["ok"] is True
    assert {a["signature"] for a in report["acceptances"]} == {"verified"}


# examples/cases/ is addressed to someone who is not on the project yet: a newcomer who reads the
# README and runs the command in it. Nobody here executes those instructions, so nothing discovers
# when they rot. These two tests are that discovery.

def test_every_shipped_case_loads_with_the_documented_command():
    """A case file that does not load makes the README's one command fail on first contact."""
    here = os.path.dirname(os.path.abspath(__file__))
    cases = sorted(glob.glob(os.path.join(here, "..", "examples", "cases", "*.json")))
    assert cases, "examples/cases/ has no case files; the README promises four"
    for path in cases:
        title, options = rd.load_options(path)
        assert title and title != "Untitled decision", f"{os.path.basename(path)} has no title"
        assert len(options) >= 3, f"{os.path.basename(path)} needs enough options to disagree over"
        attrs = {k for o in options for k in o}
        assert len(attrs) >= 3, f"{os.path.basename(path)} has too few attributes to set a red line on"


def test_the_cases_readme_names_only_files_that_exist():
    """The README lists the cases by filename. A rename would leave a newcomer chasing a dead path."""
    here = os.path.dirname(os.path.abspath(__file__))
    cases_dir = os.path.join(here, "..", "examples", "cases")
    readme = os.path.join(cases_dir, "README.md")
    assert os.path.isfile(readme), "examples/cases/README.md is missing"
    text = open(readme, encoding="utf-8").read()
    named = set(re.findall(r"`([a-z0-9-]+\.json)`", text))
    assert named, "the README stopped naming any case file"
    for filename in sorted(named):
        assert os.path.isfile(os.path.join(cases_dir, filename)), \
            f"examples/cases/README.md points at {filename}, which does not exist"


def test_a_run_without_receipt_says_no_file_was_written():
    lines = []
    rd.report_receipt(lines.append, "")
    assert len(lines) == 1
    assert "No receipt file was written" in lines[0]
    assert "--receipt" in lines[0]


def test_a_run_with_receipt_names_the_file_and_the_verifier():
    lines = []
    rd.report_receipt(lines.append, "r.json")
    assert any("r.json" in line and "verify-receipt.py" in line for line in lines)


def test_load_options_refuses_a_duplicate_key(tmp_path):
    path = tmp_path / "options.json"
    path.write_text('[{"price": 900, "price": 100}]')
    with pytest.raises(ValueError, match="duplicate key"):
        rd.load_options(str(path))


@pytest.mark.parametrize("failure", [None, OSError("HTTP Error 401"), KeyError("choices"), IncompleteRead(b"")])
def test_declining_the_retry_stops_cleanly_and_binds_nothing(tmp_path, monkeypatch, failure):
    path = tmp_path / "o.json"
    path.write_text(json.dumps({"title": "Pick a slot", "options": OPTIONS}))
    out_path = tmp_path / "receipt.json"
    calls, said = [], []

    def broken(_answers):
        calls.append(1)
        if failure:
            raise failure
        return "not a sheet"

    monkeypatch.setenv("PARLEY_API_KEY", "test")
    monkeypatch.setattr(rd, "http_elicitor", lambda _key: broken)
    script = ["", "tue", *[""] * (len(rd.PROMPTS) - 1), "y", "n"]  # options, answers, retry once, give up
    monkeypatch.setattr(rd, "_default_io", lambda: (scripted(script), lambda *a: said.append(" ".join(a))))

    code = rd.main(["--options", str(path), "--participants", "Ana,Bob", "--receipt", str(out_path)])

    assert code == 1
    assert len(calls) == 2
    assert not out_path.exists()
    assert any(line.startswith("Stopped, nothing was decided") for line in said)


def test_main_hands_the_api_key_to_the_elicitor(tmp_path, monkeypatch):
    path = tmp_path / "o.json"
    path.write_text(json.dumps(OPTIONS))
    seen = []
    monkeypatch.setenv("PARLEY_API_KEY", " test-key\n")
    monkeypatch.setattr(rd, "http_elicitor", seen.append)
    monkeypatch.setattr(rd, "_default_io", lambda: (scripted([]), lambda *_: None))

    with pytest.raises(AssertionError):  # the script is empty: stop at the first question
        rd.main(["--options", str(path), "--participants", "Ana,Bob"])

    assert seen == ["test-key"]


@pytest.mark.parametrize("key", ["sk-secret\nsecond", "sk-secret two", "sk-secret\u2019"])
def test_a_malformed_key_stops_before_any_call_and_is_never_printed(tmp_path, monkeypatch, key):
    path = tmp_path / "o.json"
    path.write_text(json.dumps(OPTIONS))
    said = []
    monkeypatch.setenv("PARLEY_API_KEY", key)
    monkeypatch.setattr(rd, "_default_io", lambda: (scripted([]), lambda *a: said.append(" ".join(a))))

    assert rd.main(["--options", str(path), "--participants", "Ana,Bob"]) == 2
    assert said and "sk-secret" not in "".join(said)


def test_clear_wipes_the_scrollback_not_only_the_visible_screen():
    assert rd.CLEAR.index("\033[2J") < rd.CLEAR.index("\033[3J")  # 2J may push the screen into scrollback


def test_manual_position_refuses_an_unknown_attribute_and_asks_again():
    ask = scripted(["Day == Tuesday", "day == Tuesday", "", "Cost 30 2", "cost 30 2", ""])
    out, say = collector()
    spec = rd.manual_position(ask, say, "Ana", OPTIONS)

    assert [c.attr for c in spec.hard] == ["day"]
    assert [t.attr for t in spec.utility] == ["cost"]
    assert sum("unknown attribute" in line for line in out) == 2

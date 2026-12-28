"""R9 (security review 2026-11-05): strict red-line comparisons and spec validation."""
import json
import math
from pathlib import Path

import pytest

from parley.spec import Constraint, DecisionSpec, PartySpec, UtilityTerm


def test_equality_does_not_conflate_bool_and_int():
    assert Constraint("reviewed", "==", True).check({"reviewed": 1}) is False
    assert Constraint("reviewed", "==", False).check({"reviewed": 0}) is False
    assert Constraint("n", "==", 1).check({"n": True}) is False
    assert Constraint("reviewed", "==", True).check({"reviewed": True}) is True
    assert Constraint("n", "==", 1).check({"n": 1}) is True


def test_inequality_fails_closed_on_bool_int_confusion():
    # 1 is loosely equal to True: a negative red line must not be satisfied by retyping the value.
    assert Constraint("reviewed", "!=", True).check({"reviewed": 1}) is False
    assert Constraint("reviewed", "!=", True).check({"reviewed": True}) is False
    assert Constraint("reviewed", "!=", True).check({"reviewed": False}) is True


def test_ordering_rejects_booleans_fail_closed():
    assert Constraint("n", "<=", 5).check({"n": True}) is False
    assert Constraint("n", ">=", 0).check({"n": False}) is False


def test_in_does_not_conflate_bool_and_int():
    assert Constraint("x", "in", [True]).check({"x": 1}) is False
    assert Constraint("x", "in", [1, 2]).check({"x": 2}) is True


def _spec(options):
    return {"title": "t", "options": options, "parties": []}


def test_duplicate_option_ids_are_rejected():
    with pytest.raises(ValueError, match="duplicate option id"):
        DecisionSpec.from_dict(_spec([{"id": "a", "n": 1}, {"id": "a", "n": 2}]))


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_non_finite_option_numbers_are_rejected(bad):
    with pytest.raises(ValueError, match="non-finite"):
        DecisionSpec.from_dict(_spec([{"id": "a", "n": bad}]))


@pytest.mark.parametrize("bad", ["ab", {"a": {"n": 1}}, ["a"], [[["n", 1]]], None])
def test_options_must_be_a_list_of_objects(bad):
    # list({"a": {...}}) kept only the keys, so the attributes vanished without an error
    with pytest.raises(ValueError, match="options must be a list of objects"):
        DecisionSpec.from_dict(_spec(bad))


def test_valid_spec_still_loads():
    spec = DecisionSpec.from_dict(_spec([{"id": "a", "n": 1, "ok": True}, {"id": "b", "n": 2.5, "ok": False}]))
    assert len(spec.options) == 2


@pytest.mark.parametrize("item", [
    {"attr": "x", "op": "!=", "value": math.nan},
    {"attr": "x", "op": "not_in", "value": [1, [math.nan]]},
    {"attr": "x", "op": "<", "value": math.inf},
    {"attr": "x", "op": "=<", "value": 1},
])
def test_a_red_line_that_cannot_hold_is_refused_at_load(item):
    with pytest.raises(ValueError):
        Constraint.from_dict(item)


@pytest.mark.parametrize("extra", [
    {"direction": "down"}, {"direction": "Lower"}, {"direction": ""},
    {"weight": -1}, {"weight": math.nan}, {"weight": math.inf},
])
def test_a_preference_that_would_invert_or_poison_the_score_is_refused(extra):
    with pytest.raises(ValueError):
        UtilityTerm.from_dict({"attr": "x", "lo": 0, "hi": 1, **extra})


@pytest.mark.parametrize("party", json.loads((Path(__file__).parent / "vectors" / "refused_parties.json").read_text()))
def test_refused_party(party):  # the Room JS engine reads the same file
    with pytest.raises((ValueError, KeyError)):
        PartySpec.from_dict(party)

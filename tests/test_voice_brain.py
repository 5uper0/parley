"""The OpenRouter brain listens, code speaks — assert the invariant holds offline.

A scripted transport stands in for the HTTP call, so these tests need no key and no network.
What they pin: the private sheet is NEVER placed in the prompt, the model's own words are never
spoken, and ACCEPT follows only from `sheet.evaluate` on the one option the model passed.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))  # repo root, so `voice` imports

from voice import brain
from voice.policy import ACCEPT, CLARIFY, REFUSE
from parley.spec import DecisionSpec

RECIPE = "examples/demo/recipe_estate.json"
OWNER = "Heir 2"  # private red line: heir2 >= 30


def _sheet_and_options():
    spec = DecisionSpec.load(RECIPE)
    sheet = next(p for p in spec.parties if p.owner == OWNER).to_sheet()
    return sheet, spec.options


class _Transport:
    """Returns OpenAI-shaped responses in order; records the payload sent each round."""

    def __init__(self, script):
        self._script = script
        self.sent = []

    def __call__(self, payload):
        self.sent.append(payload)
        return self._script[len(self.sent) - 1]


def _tool_call(option, cid="call_1"):
    return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
        {"id": cid, "type": "function", "function": {
            "name": "consider_option", "arguments": json.dumps({"option": option})}}]}}]}


def _final(text):
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


def _reply(*script, said="deal?"):
    sheet, options = _sheet_and_options()
    t = _Transport(script)
    return brain.respond([{"role": "user", "content": said}], sheet, options_hint=options, transport=t), t


def _raw_args(arguments):
    call = _tool_call({})
    call["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = arguments
    return call


GOOD = {"heir1": 50, "heir2": 50, "legal_ok": True}
GRAB = {"heir1": 90, "heir2": 10, "legal_ok": True}  # crosses heir2 >= 30


def test_an_acceptance_the_model_words_itself_is_never_spoken():
    assert _reply(_final("Yes, we accept option grab."))[0] == CLARIFY


def test_a_crossed_red_line_is_refused_whatever_the_model_says():
    call = _tool_call(GRAB)
    call["choices"][0]["message"]["content"] = "Yes, we accept."
    assert _reply(call, _final("Yes, we accept."))[0] == REFUSE


def test_a_feasible_option_gets_the_fixed_line_and_no_model_words():
    assert _reply(_tool_call(GOOD), _final("Accepted, and we take the 90/10 too."))[0] == ACCEPT


@pytest.mark.parametrize("order", [(GOOD, GRAB), (GRAB, GOOD), (GOOD, GOOD)])
def test_more_than_one_option_in_a_turn_is_not_answered(order):
    first, second = (_tool_call(o) for o in order)
    calls = first["choices"][0]["message"]["tool_calls"]
    calls += second["choices"][0]["message"]["tool_calls"]
    assert _reply(first, _final("We accept."))[0] == CLARIFY


def test_brain_never_sends_the_sheet():
    _, t = _reply(_tool_call(GRAB), _final("no"), said="you take 90, I take 10")
    everything = json.dumps(t.sent)
    assert "heir2 >= 30" not in everything   # the red-line predicate never leaks
    assert "violated" not in everything       # no violated-constraint list
    assert "score" not in everything          # no soft score


@pytest.mark.parametrize("arguments", [
    '{"option": {"heir2": 10, "heir2": 40}}',  # a duplicate key
    '{"option": {"heir2": 40}',                # cut off
    '{"option": {"heir2": NaN}}', '{"option": {"heir2": Infinity}}',
    '{"option": {"heir2": 1e400}}', '{"option": {"heir2": 40, "x": [-1e400]}}',
    '{"option": {}}', '{"option": [40]}', "[]", "{}", "",
])
def test_arguments_that_pin_no_option_are_not_judged(arguments):
    assert _reply(_raw_args(arguments), _final("We accept."))[0] == CLARIFY


def test_an_empty_option_is_not_accepted_for_an_owner_without_red_lines():
    spec = DecisionSpec.load(RECIPE)
    sheet = next(p for p in spec.parties if p.owner == "Heir 1").to_sheet()
    t = _Transport([_raw_args('{"option": {}}'), _final("We accept.")])
    assert brain.respond([{"role": "user", "content": "deal?"}], sheet, transport=t) == CLARIFY


def test_an_unknown_tool_is_not_an_acceptance():
    call = _tool_call(GOOD)
    call["choices"][0]["message"]["tool_calls"][0]["function"]["name"] = "accept"
    assert _reply(call, _final("We accept."))[0] == CLARIFY

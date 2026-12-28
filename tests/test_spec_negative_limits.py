"""A negative red line takes scalar limits of one kind: anything else cannot be shown to hold."""
import json
import os
import shutil
import subprocess

import pytest

from parley.elicit import _validate_hard
from parley.spec import Constraint

BAD = [
    ("!=", [13]), ("!=", {"a": 1}), ("!=", []),
    ("not_in", [13, "x"]), ("not_in", [[13]]), ("not_in", [None, [13]]), ("not_in", ["no", False]),
]


@pytest.mark.parametrize("op,limit", BAD)
def test_refused_at_load(op, limit):
    with pytest.raises(ValueError):
        Constraint.from_dict({"attr": "x", "op": op, "value": limit})


@pytest.mark.parametrize("op,limit", BAD)
def test_built_directly_it_rejects_every_value(op, limit):
    for val in ("13", ["13"], 14, "y"):
        assert Constraint("x", op, limit).check({"x": val}) is False


@pytest.mark.parametrize("op,limit", BAD)
def test_elicit_asks_instead_of_raising(op, limit):
    constraint, question, rejected = _validate_hard({"attr": "x", "op": op, "value": limit})
    assert constraint is None and rejected is None and "x" in question


@pytest.mark.parametrize("op,limit", [("!=", None), ("not_in", []), ("not_in", [None])])
def test_a_container_value_never_passes_a_negative_line(op, limit):
    for val in ([None], {}, ["x"]):
        assert Constraint("x", op, limit).check({"x": val}) is False


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_js_engine_refuses_the_same_limits():
    engine = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "room", "engine.mjs")
    script = f"""
import {{ evaluate, checkConstraint }} from {json.dumps(engine)};
for (const [op, value] of {json.dumps(BAD)}) {{
  let threw = false;
  try {{ evaluate({{ owner: "a", hard: [{{ attr: "x", op, value }}] }}, {{ x: "y" }}); }} catch {{ threw = true; }}
  if (!threw || checkConstraint({{ attr: "x", op, value }}, {{ x: "y" }})) throw new Error(`accepted ${{op}}`);
}}
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr[-2000:]

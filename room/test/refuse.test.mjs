// What Python refuses (or would hash differently), the JS engine must refuse, not answer.
import { test } from "node:test";
import assert from "node:assert/strict";
import { canonicalJson, evaluate } from "../engine.mjs";
import { createRoom, RelayError } from "../relay/core.mjs";

const party = { owner: "a", utility: [{ attr: "n", direction: "higher", lo: 0, hi: 100 }] };

for (const bad of ["0x10", "0b1", "0o7", "1__0", "_1", ""]) {
  test(`string number Python's float() refuses: ${JSON.stringify(bad)}`, () => {
    assert.throws(() => evaluate(party, { n: bad }));
  });
}

for (const [text, value] of [["10", 0.1], [" 1e1 ", 0.1], ["1_0", 0.1], [".5", 0.005], ["+5.", 0.05]]) {
  test(`string number Python accepts: ${JSON.stringify(text)}`, () => {
    assert.equal(evaluate(party, { n: text }).score, value);
  });
}

test("integers beyond 2^53 and the reserved __tuple__ key are refused", () => {
  for (const bad of [{ n: 1e21 }, { n: 2 ** 53 }, { m: { __tuple__: [1] } }]) {
    assert.throws(() => canonicalJson(bad));
    assert.throws(() => createRoom({ options: [bad], owners: ["a", "b"] }), RelayError);
  }
});

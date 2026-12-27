// What Python refuses (or would hash differently), the JS engine must refuse, not answer.
import { test } from "node:test";
import assert from "node:assert/strict";
import { canonicalJson, evaluate, sha256Hex } from "../engine.mjs";
import { checkRoom, rosterHash, verifyResult } from "../web/client.mjs";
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

test("values Python cannot turn into a finite number are refused", () => {
  for (const bad of ["1e400", "5e528", Infinity, -Infinity, NaN, "\ufeff6"]) assert.throws(() => evaluate(party, { n: bad }), String(bad));
});

test("lo and hi that are not numbers are refused, as Python's subtraction refuses them", () => {
  const text = { owner: "a", utility: [{ attr: "n", direction: "higher", lo: "0", hi: "100" }] };
  assert.throws(() => evaluate(text, { n: 6 }));
});

test("a relay sending what the engine refuses is a failed check, not a crash", async () => {
  const bad = [{ __tuple__: [1] }];
  const hash = await rosterHash(["a", "b"]);
  assert.equal(await checkRoom({ owners: ["a", "b"], options: bad }, hash, [{ n: 1 }]), false);
  const transcript_json = JSON.stringify({ entries: [{ option: { n: 2 ** 60 }, verdicts: [] }], result: {} });
  const result = { transcript_json, transcript_hash: await sha256Hex(transcript_json), roster: {} };
  const got = await verifyResult(result, undefined, { options: [{ n: 1 }], rosterHash: await rosterHash([]) });
  assert.equal(got.ok, false);
});

test("lo/hi as lists, or a span that overflows, get no score", () => {
  for (const [lo, hi] of [[0, []], [[], 100], [0, {}], [-1e308, 1e308]]) {
    const sheet = { owner: "a", utility: [{ attr: "n", direction: "higher", lo, hi }] };
    assert.throws(() => evaluate(sheet, { n: 6 }), JSON.stringify([lo, hi]));
  }
});

test("a direction, weight or operator Python refuses at load is refused", () => {
  for (const bad of [{ direction: "down" }, { direction: "" }, { weight: -1 }]) {
    const sheet = { owner: "a", utility: [{ attr: "n", direction: "higher", lo: 0, hi: 1, ...bad }] };
    assert.throws(() => evaluate(sheet, { n: 1 }), JSON.stringify(bad));
  }
  assert.throws(() => evaluate({ owner: "a", hard: [{ attr: "absent", op: "=<", value: 1 }] }, { n: 1 }));
});

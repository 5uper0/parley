// Drives the real app.mjs with a tiny DOM and the real relay handler in memory.
import { test } from "node:test";
import assert from "node:assert/strict";
import { handle } from "../relay/http.mjs";
import { T } from "../web/i18n.mjs";
import { HEIRS_OPTIONS, sheetFromAnswers } from "../web/heirs.mjs";
import { newDevice, createRoom, joinRoom, submitAnswers, rosterHash, reissueSeat } from "../web/client.mjs";

class Node {
  constructor(tag) { this.tag = tag; this.kids = []; this.at = {}; this.on = {}; this.checked = false; this.typed = ""; }
  setAttribute(k, v) { this.at[k] = v; if (k === "checked") this.checked = true; }
  addEventListener(k, f) { this.on[k] = f; }
  append(k) { this.kids.push(k); }
  replaceChildren(...k) { this.kids = k; }
  // HTML spec: a number input holding text that is not a number has value "" and validity.badInput true
  get value() { return this.at.type !== "number" ? this.at.value : /^-?\d+(\.\d+)?$/.test(this.typed) ? this.typed : ""; }
  get validity() { return { badInput: this.at.type === "number" && this.typed !== "" && this.value === "" }; }
  get text() { return this.kids.map((k) => (typeof k === "string" ? k : k.text)).join(" "); }
  all(p) { return [...(p(this) ? [this] : []), ...this.kids.flatMap((k) => (k instanceof Node ? k.all(p) : []))]; }
  querySelectorAll() { return this.all((n) => n.tag === "input" && n.checked); }
  querySelector() { return this.querySelectorAll()[0]; }
}

const t = T.en, app = new Node("main"), rooms = new Map(), saved = new Map();
const realTimeout = globalThis.setTimeout;
let intercept = null, timers = [], hashchange;
const relay = async (url, init = {}) => {
  let [, id, path] = url.match(/^\/rooms(?:\/([0-9a-f]{32}))?(\/.*)?$/);
  const res = intercept?.(path || "");
  if (res) return res;
  const fresh = !id;
  if (fresh) id = crypto.randomUUID().replaceAll("-", "");
  const store = { get: async () => rooms.get(id) && structuredClone(rooms.get(id)), put: async (r) => { rooms.set(id, structuredClone(r)); } };
  const out = await handle(new Request("https://relay/", init), path || "", store);
  return fresh ? new Response(JSON.stringify({ id, ...(await out.json()) }), out) : out;
};
Object.assign(globalThis, {
  window: { addEventListener: (_, f) => { hashchange = f; }, scrollTo() {} },
  document: { getElementById: () => app, createElement: (tag) => new Node(tag) },
  localStorage: { getItem: (k) => saved.get(k) ?? null, setItem: (k, v) => saved.set(k, v), removeItem: (k) => saved.delete(k) },
  location: { hash: "", href: "https://room/" }, fetch: relay,
  setTimeout: (f) => timers.push(f), clearTimeout: () => { timers = []; },
});
await import("../web/app.mjs");

const until = async (ok, what) => {
  for (let i = 0; i < 1000; i++) { if (ok()) return; await new Promise((r) => realTimeout(r, 5)); }
  assert.fail(`never saw ${what}; screen: ${app.text}`);
};
const shows = (s) => until(() => app.text.includes(s), s);
const click = async (label) => {
  const find = () => app.all((n) => n.tag === "button" && n.text === label)[0];
  await until(find, `button ${label}`);
  find().on.click();
};
const open = async (id, token) => {
  app.replaceChildren();
  location.hash = `#/r/${id}/ann/${token}/${await rosterHash(["ann", "bo"])}`;
  hashchange();
};
const newRoom = () => { saved.clear(); timers = []; intercept = null; return createRoom(relay, "", { options: HEIRS_OPTIONS, owners: ["ann", "bo"] }); };
const answer = async (months = "", monthly = "") => {
  for (const b of [t.start, t.next, t.next]) await click(b);
  const n = app.all((x) => x.at.type === "number");
  [n[0].typed, n[1].typed] = [months, monthly];
  await click(t.next); await click(t.next);
};
const boAnswers = async (room) => {
  const device = await newDevice(), seat = await joinRoom(relay, "", room.id, "bo", device, room.tokens.bo);
  const sheet = sheetFromAnswers("bo", { favourite: null, never: [], maxMonths: null, maxMonthly: null, mustKeepHome: false, noOneForcedOut: false, priorities: [] });
  await submitAnswers(relay, "", room.id, { owner: "bo", sheet, options: HEIRS_OPTIONS, owners: ["ann", "bo"], ...seat, device });
};

for (const [field, typed] of [["months", ["6 months", ""]], ["money", ["", "100 €"]]]) {
  test(`an unreadable ${field} limit is refused, never read as no limit`, async () => {
    const room = await newRoom();
    await open(room.id, room.tokens.ann);
    await answer(...typed);
    assert.ok(app.text.includes(t.badNumber), app.text);
  });
}

test("a readable limit and empty fields still reach the check screen", async () => {
  const room = await newRoom();
  await open(room.id, room.tokens.ann);
  await answer("", "100");
  assert.ok(app.text.includes(t.checkTitle) && app.text.includes(t.line.maxMonthly(100)), app.text);
  assert.ok(!app.text.includes(t.badNumber));
});

test("a reissued link on the same phone starts a fresh seat; the same link resends the same set", async () => {
  const room = await newRoom();
  const dropSend = (path) => { if (path === "/verdicts") throw new TypeError("network"); };
  intercept = dropSend;
  await open(room.id, room.tokens.ann);
  await answer(); await click(t.confirm); await shows(t.err);           // joined and signed, the send was lost
  intercept = null;
  const token = await reissueSeat(relay, "", room.id, room.organizer_key, "ann");
  await open(room.id, token);
  intercept = dropSend;
  await answer("", "100"); await click(t.confirm); await shows(t.err);
  const signed = JSON.parse(saved.get([...saved.keys()].find((k) => k.startsWith("parley-sent-") && k.includes(token))));
  intercept = null;
  await open(room.id, token);
  await click(t.start); await shows(t.waitTitle);                       // no questions again: the saved set goes out
  assert.deepEqual(rooms.get(room.id).verdicts.ann, signed.verdicts);
  await boAnswers(room);
  timers.pop()(); await shows(t.agreedTitle);
});

test("the waiting screen survives failed polls and stops when the room is gone", async () => {
  const room = await newRoom();
  await open(room.id, room.tokens.ann);
  await answer(); await click(t.confirm);
  const poll = async () => { await until(() => timers.length, "a scheduled poll"); timers.pop()(); };
  for (const blip of [() => { throw new TypeError("network"); }, () => new Response("<html>", { status: 502 }), () => Response.json({ error: "internal" }, { status: 500 })]) {
    await poll();
    await until(() => timers.length, "a poll before the blip");
    intercept = blip;
    await poll();
    await until(() => timers.length || app.text.includes(t.err), "the end of the poll");
    assert.ok(app.text.includes(t.waitTitle), app.text);
    intercept = null;
  }
  await poll();
  await until(() => timers.length, "a poll before the edge page");
  intercept = () => new Response("<html>", { status: 404 }); // a 4xx is final even without JSON
  await poll(); await shows(t.err);
  assert.equal(timers.length, 0);
  intercept = null;
});

// HTTP surface over core.mjs. `store` is {get(), put(room)}: a Durable Object's storage in
// production, a Map in tests. Errors carry a code only, never a value (R7).

import { createRoom, join, reissue, submit, publicRecord, publicRoom, nonceFor, issuedTokens, RelayError, BAD_CODES } from "./core.mjs";

const MAX_BODY = 64 * 1024;
const json = (obj, status = 200) => new Response(JSON.stringify(obj), {
  status, headers: { "content-type": "application/json", "cache-control": "no-store" } });
const err = (code, status = 400) => json({ error: code }, status);

/** Reads at most `max` bytes of the body, whatever the headers claim; null if it is longer. */
export async function readCapped(request, max) {
  if (!request.body) return "";
  const reader = request.body.getReader(), parts = [];
  let total = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.length;
    if (total > max) { await reader.cancel(); return null; }
    parts.push(value);
  }
  return new TextDecoder().decode(Uint8Array.from(parts.flatMap((p) => [...p])));
}

function parseBody(text) {
  if (text === null) throw new RelayError("too-large");
  try { return JSON.parse(text); } catch { throw new RelayError("bad-json"); }
}

/** path is relative to the room: "", "/join", "/verdicts", "/result". `text` is the body if already read (null: too large). */
export async function handle(request, path, store, text) {
  try {
    if (text === undefined) text = await readCapped(request, MAX_BODY);
    const m = request.method;
    let room = await store.get();
    if (path === "" && m === "POST") {
      if (room) return err("exists", 409);
      const b = parseBody(text);
      room = createRoom({ options: b.options, owners: b.owners });
      await store.put(room);
      return json({ ...publicRoom(room), tokens: issuedTokens(room), organizer_key: room.organizerKey }, 201);
    }
    if (!room) return err("no-room", 404);
    if (path === "" && m === "GET") return json(publicRoom(room));
    if (path === "/join" && m === "POST") {
      const b = parseBody(text);
      join(room, b.owner, b.pubkey_hex, b.token);
      await store.put(room);
      return json({ session: room.session, nonces: nonceFor(room, b.owner) });
    }
    if (path === "/reissue" && m === "POST") {
      const b = parseBody(text);
      try {
        const token = reissue(room, b.organizer_key, b.owner);
        await store.put(room);
        return json({ token });
      } catch (e) {
        if (e instanceof RelayError && BAD_CODES.has(e.code)) await store.put(room); // keep the guess count
        throw e;
      }
    }
    if (path === "/verdicts" && m === "POST") {
      const b = parseBody(text);
      try {
        await submit(room, b.owner, b.verdicts);
      } catch (e) {
        if (e instanceof RelayError && BAD_CODES.has(e.code)) await store.put(room); // keep the count
        throw e;
      }
      await store.put(room);
      return json({ done: room.result !== null });
    }
    if (path === "/record" && m === "GET") {
      if (!room.result) return err("pending", 425);
      const t = new URL(request.url).searchParams.get("t");
      return t && t === room.result.record_token ? json(publicRecord(room)) : err("not-found", 404);
    }
    if (path === "/result" && m === "GET") {
      return room.result ? json(room.result) : err("pending", 425);
    }
    return err("not-found", 404);
  } catch (e) {
    if (e instanceof RelayError) return err(e.code, e.code === "room-closed" ? 409 : e.code === "locked" ? 429 : 400);
    return err("internal", 500);
  }
}

/** One request at a time per room: every handler reads the room, awaits, then writes it back whole,
 *  so two overlapping requests would overwrite each other (a lost verdict, a lost bad-attempt count).
 *  The body is read before joining the queue: a stalled upload must not hold up the room. */
export function serialHandler() {
  let queue = Promise.resolve();
  return async (request, path, store) => {
    let text;
    try { text = await readCapped(request, MAX_BODY); } catch { return err("internal", 500); }
    const run = queue.then(() => handle(request, path, store, text));
    queue = run.catch(() => {});
    return run;
  };
}

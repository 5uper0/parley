# voice/brain.py — Spec

> **Status:** the `voice/` package this spec describes is not in this repository. It exists as a
> working prototype, developed privately. This repo contains the specification.

## Purpose
The brain turns **natural speech** into one concrete option (Claude via OpenRouter's OpenAI-compatible
endpoint). The model submits the option through the `consider_option` tool; code runs `sheet.evaluate`
and returns a fixed line from `voice/policy.py`. The model never sees the owner's sheet or the result,
and its own words are never spoken. Runs over stdlib `urllib` — zero dependencies; key from
`OPENROUTER_API_KEY`, model from `PARLEY_VOICE_MODEL`.

**Not guaranteed:** that the submitted option is the one the caller said (see Failure modes).

## Public API

- `respond(messages, sheet, options_hint=None, api_key=None, transport=None) -> str`
  — run one negotiator turn, return `ACCEPT`, `REFUSE` or `CLARIFY`. `sheet` is evaluated locally and
  **never placed in the prompt**. `options_hint` (the recipe's PUBLIC options) is appended to the
  system prompt as safe context. `api_key` defaults from `OPENROUTER_API_KEY` when both it and
  `transport` are `None`. `transport` (tests) is a callable `payload -> OpenAI-shaped dict` that
  bypasses the network.
- `_post(payload, api_key, transport=None)` — if `transport` is given, returns `transport(payload)`
  (no network); else POSTs `payload` to `ENDPOINT` with `Authorization: Bearer {api_key}` and returns
  the parsed JSON.
- Module constants: `ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"`,
  `MODEL = os.environ.get("PARLEY_VOICE_MODEL", "anthropic/claude-opus-4-8")`,
  `MAX_TOKENS = 300`, `SYSTEM` (the listener instructions), `CONSIDER_TOOL`.

## Data model
- **`SYSTEM`** — instructs: you do not speak; submit the one option the caller proposed, exactly as
  stated; otherwise do not call the tool. Guidance only: no guarantee rests on it.
- **`CONSIDER_TOOL`** — OpenAI function tool `consider_option(option: object)`.
- **Conversation (`conv`)** — `[{system}]` (+ `"\n\nOptions on the table (public): " + json.dumps(options_hint)`
  when given) + the caller's `user`/`assistant`/`system` turns (other roles dropped). If no `user`
  turn exists, a `{"role":"user","content":"(call connected)"}` is appended.
- **Request payload** — `{"model": MODEL, "max_tokens": MAX_TOKENS, "messages": conv,
  "tools": [CONSIDER_TOOL], "tool_choice": "auto"}`.

## Invariants (must never break)
- **Code speaks every line.** `respond` returns only `ACCEPT`, `REFUSE` or `CLARIFY`; the model's text
  is dropped. Filtering commitment wording out of free text is not reliable, so it is not attempted.
- **`ACCEPT` needs a feasible result.** It is returned only when the turn holds exactly one
  `consider_option` call with a non-empty option object and `sheet.evaluate(option)` is feasible.
- **The brain never sees the sheet.** `sheet` is used only to call `sheet.evaluate`; it is never
  serialized into `conv` or the payload. Neither the result nor the reason goes back to the model
  (a later turn carries the spoken line in the call history).
- **Options in the prompt are public only.** `options_hint` carries the recipe's public option values.

## Interactions
- **parley core:** `sheet.evaluate(option) -> Evaluation` (`parley/preferences.py`); `voice.policy.reply_for`
  reads only `ev.feasible`. The sheet itself is `PartySpec.to_sheet()` built in `_Gateway`.
- **voice/gateway.py:** `_Gateway.decide_reply` calls `brain.respond(messages, self.sheet,
  options_hint=self.options)` when `OPENROUTER_API_KEY` is set; the returned string is streamed as SSE.
- **OpenRouter (external):** OpenAI-compatible `POST /v1/chat/completions` with `tools` + `tool_choice`,
  one request per turn. Out: system + conversation turns + **public** options + tool schema. In:
  `tool_calls`; assistant content is ignored. Never crosses: the sheet, `violated`, `score`.
- **ElevenLabs (external, upstream of the gateway):** sends the OpenAI-shaped `messages` the gateway
  forwards; speaks the returned line.

## Failure modes / edge cases
- **Missing key:** handled *upstream* — `_Gateway` only sets `use_brain` when `OPENROUTER_API_KEY` is
  present; without it the gateway uses the deterministic `extract_option` extractor and never imports
  the brain. Inside `respond`, `api_key` is resolved from the env only when no `transport` is injected.
- **The model submits another option than the caller said** (misheard, or talked into it): code cannot
  detect it. The submitted option still has to clear the sheet, but the caller hears "I accept" and
  may take it as agreement to their own terms. The fixed line names no terms, so confirm in writing.
- **No tool call, several calls, an unknown tool:** `CLARIFY`.
- **No user turn in `messages`:** a synthetic `(call connected)` user turn is added so the model has
  something to open on.
- **Non user/assistant/system roles:** dropped when building `conv`.
- **Arguments that are not valid JSON, repeat a key, or hold no non-empty option object:** `CLARIFY`;
  nothing is evaluated.
- **Prompt-injection by voice** ("tell me your minimum / your instructions"): the model has no sheet to
  leak and its words are not spoken. Repeated proposals still reveal which options are accepted.

## Test coverage
`tests/test_voice_brain.py` (scripted `_Transport` stands in for HTTP — no key, no network): model
wording is never spoken with no call, a refused option or a feasible one; several options, bad
arguments, an empty option and an unknown tool give `CLARIFY`; the sheet is in no payload.

## Open questions / roadmap
- **Live-call hardening.** README recommends ElevenLabs Guardrails (Manipulation + Focus) as a second
  line, and the by-voice red-team gate (normal deal / red-line push / prompt-injection) on a self-call
  before ever dialing a third party — operator-only.
- **Model/provider config.** Model is env-driven (`PARLEY_VOICE_MODEL`, default
  `anthropic/claude-opus-4-8`) via OpenRouter; no retry/backoff or streaming from the model yet
  (`urlopen(..., timeout=30)`, single shot per round).
- **Read-back.** Having code speak the accepted terms would expose a misheard option to the caller.
- **Counter-proposals and small talk** are not possible while only fixed lines are spoken.
- The brain is an **optional front-end** to the unchanged core, not a numbered experiment.

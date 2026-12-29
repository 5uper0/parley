# Changelog

Notable changes to Parley. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html). Entries cover
user-visible changes (library API, examples, live demo); routine doc and dependency commits are
omitted.

## [Unreleased]

## [0.2.2] - 2026-12-29

### Added
- `parley.net.commitment` (needs the `crypto` extra): offer and accept messages between the agents of
  two owners, each signed under a grant from the owner's key and chained by `prev_hash`.
  `verify_transcript` checks these records too and raises `ValueError` when `roster` or
  `expected_session` is missing. `Signer` saves what it has signed under `~/.parley/signer`, so a
  restart does not reset the limit; it needs POSIX file locks. A session id must be 64 lowercase hex
  digits, as `derive_session` returns; this checks the format only, not that the id was derived
  or is fresh. Verdict transcripts
  verify exactly as before.

### Fixed
- Site: the consent banner on the demo names Microsoft Clarity too. One answer covers every page, so an
  Accept given there also loaded Clarity elsewhere. Everyone is asked once more.
- `DecisionSpec.from_dict` and `parley_decide` refuse `options` that is not a list of objects (a
  string or an object skipped the size limits and lost its attributes), and `parley_decide` limits
  an owner name to 100 characters. `SheetDraft.review()` lists the claims that will be shared, so
  the owner sees them before confirming.
- Room: the phone refuses a record whose text holds anything beyond the fields it checks (a duplicate or
  extra key, whitespace, a padded signature); such a record still showed as verified. The relay and
  the phone now refuse small-order and non-canonical Ed25519 keys and R values, as the Python side does.
- `run_consensus` gives each agent its own copy of an option, so a predicate or utility that edits
  it changes nothing for the other owners. Before, a price edited from 50 to 900 after another owner
  approved it was still "agreed", and `verify_outcome` returned `True`. The returned decision is a
  copy too, equal to the option but not the same object.
- `Transcript.record` and `finalize` store copies, so editing an option or the decision after the
  run no longer changes the record or its hash.
- The voice negotiator asks again when an option holds `NaN`, `Infinity` or a number too large for a
  float (`1e400`). Text with braces that is not valid JSON is no longer re-read as `key=value`.
- `parley_decide` refuses a party with more than 100 red lines or more than 100 utility terms.
- One utility item with an absurd number (`lo`/`hi` too far apart, an integer too large for a float,
  an infinite `prefer`) lands in the draft's `rejected` list instead of raising from `draft_sheet`.
  A `<`, `<=`, `>` or `>=` red line with such an integer becomes a question to the owner.
- `verify-receipt.py` fails a record whose verdicts are only partly signed (it could print
  "verified" with nothing checked), and a receipt where one key signs for two owners, or one owner uses two keys across verdicts and
  acceptances.
- Room page: a months or money limit the browser cannot read ("100 €") shows the "not valid" message
  instead of counting as no limit. A reissued link opened on the same phone starts a fresh seat, and
  a failed poll no longer ends the waiting screen.
- Examples: `real_decision.py` clears the terminal scrollback between participants and refuses an
  unknown attribute in manual mode; `proofcard.py` shows a deadlock as one instead of "Agreed".
- `RemoteAgent` refuses an option that changes when sent as JSON (a tuple, a non-text key), so a
  remote red line judges the same option the room records. The demo bot profiles refuse a day they
  do not know, and a bot answers 400 when a predicate raises any error.
- `http_elicitor` without an API key sends no `Authorization` header (it sent `Bearer None`), so a
  local OpenAI-compatible endpoint that needs no key works.
- **Behaviour change:** `!=` and `not_in` take only text, numbers, booleans or `null`, one kind per
  list. A list or object limit, or a mixed list, is now refused at load, because a value written as
  another kind passed it (`["13"]` against `!= [13]`). A record that accepted such a value no longer
  passes `verify_non_betrayal`. A list or object
  option value now also fails `!= null`, `not_in []` and `not_in [null]`.
- `!=` and `not_in` red lines reject a value of another JSON kind than the limit's, in Python and in
  the Room engine. A recipe that mixes kinds under one such line now rejects the odd options.
- Specs, MCP messages, bot requests and replies, receipts and rosters with a repeated JSON key are
  refused. Elicitation keeps rejected items listed across revisions and reports unknown keys.
- A bot reply has one deadline (`timeout` plus 0.2 s) over connect, headers and body, and a 16 KB
  cap. A slow honest bot whose phases only fit the timeout one by one is now refused.
- `verify_outcome` accepts `expected_options`. Only boolean `true` counts as an accepted
  ratification, and a record nobody signed no longer passes a roster or signature demand.
- `examples/five_minute_run.py` no longer crashes with `KeyError: 'owners_found'` on the PyPI 0.2.1
  release, whose receipt check does not report owners.
- `verify-receipt.py` fails cleanly on hostile receipts, and the Room page refuses an out-of-range
  verdict.
- The welfare tie-break adds scores exactly (`math.fsum`), so Python 3.11, 3.12+ and the Room
  page pick the same option. A record finalized under naive addition (Python 3.11 or earlier, or
  an older Room page) whose winner differs for this reason no longer passes `verify_outcome`.
- `verify_outcome` returns `False` for a record holding a score outside 0..1 or not a number.
- `verify_outcome` returns `False` for an owner that is not a string or an `acceptable` that is not
  a boolean.

- `Transcript.from_dict` and `PartySpec.from_dict` raise `ValueError` for an owner that is not a
  string.

- `run_consensus` raises `ValueError` when an agent returns a non-boolean `acceptable` or a score
  outside 0..1. Before, a string such as `"no"` counted as a yes.

### Security
- Room relay: junk submissions sent under another person's name can no longer lock that person out; a
  correctly signed answer always gets through. A stalled upload no longer holds up the
  room. Request bodies over 64 KB are refused while reading, not after the whole body is in memory.
- `RemoteAgent` refuses HTTP redirects (any 3xx raises `HTTPError`), so a bot can no longer move
  the bearer token to another host. A bot behind a redirect must be given its final URL.
- **Behaviour change:** `discover` refuses one token for several bots (pass `{url: token}`), and
  `RemoteAgent` refuses to send a token over plain `http://` except to loopback. A token must be
  printable ASCII without spaces.
- The LLM calls in `http_elicitor` and the voice negotiator refuse redirects too, so the API key
  stays on the configured host.
- **Behaviour change:** the voice negotiator speaks only fixed lines picked by code. Before, a model
  that skipped the check could say "we accept" to an option the owner's sheet rejects. The LLM now
  only turns speech into one option, so it no longer makes small talk or counter-proposals. Code
  still cannot check that this option is what the caller said.
- **Behaviour change:** a bot or voice gateway bound to loopback answers 403 to a `Host` that is not
  loopback and to any request with an `Origin` header, so a web page cannot query it. A tunnel or
  proxy in front of one must rewrite `Host` (`voice/README.md`).

## [0.2.1] - 2026-10-25

### Added
- `parley-mcp` is dual-era. It serves the MCP 2026-07-28 revision statelessly (per-request
  `_meta`, `resultType`, `ttlMs`/`cacheScope` on `tools/list`, `server/discover`, error -32022
  `UnsupportedProtocolVersion` with the supported list) next to the existing `initialize`
  handshake, so hosts that move to the new revision keep working. Legacy sessions are unchanged
  apart from `initialize` now also accepting `2025-11-25`; a request that carries
  `io.modelcontextprotocol/*` per-request `_meta` is treated as a 2026-07-28 request, so such a
  request without a protocol version now returns `-32602`. Tool names and decisions are untouched.

### Security
- `Agent.consider` reports a constant `score` of 0.0 on a red-lined verdict instead of the owner's
  real soft score, so a rejected option reveals only `acceptable=False` and `reason="red-line"`.
  Decisions are unchanged (max-min only ranks options every party accepts), but every new transcript
  hash differs; receipts issued earlier still hash and verify.

### Fixed
- `Transcript.hash()`, `verdict_payload` and `acceptance_payload` no longer hash or sign a tuple
  option/decision the same as an equal-valued list; a dict carrying the reserved key
  `__tuple__` is refused rather than allowed to collide with the tag. A record built with a live
  tuple hashes differently from its own JSON export (JSON has no tuple type, so `from_dict`
  always rebuilds it as a list) — `verify_outcome`, `verify-receipt.py` and `ratify.agreement`
  all report that mismatch honestly rather than treating it as agreement (the hash check itself
  is the MCP `parley_verify_receipt` tool and `scripts/verify-receipt.py`, not `verify_outcome`,
  which checks the max-min outcome instead). Pass JSON-native
  options (lists, not tuples) if a record needs to round-trip through JSON and still verify.

## [0.2.0] - 2026-09-26

### Added
- `parley/mcp.py`: a stdlib-only MCP server over stdio (`parley-mcp` console script, or
  `python -m parley.mcp`) so Claude Desktop, Claude Code and Cursor can call Parley as a tool.
  Three tools: `parley_decide` (a `DecisionSpec` in, status + decision + transcript +
  `transcript_sha256` out), `parley_verify_receipt` (recompute the hash over a transcript, and
  `max_min_verified` via `verify_outcome` over its recorded verdicts) and `parley_check_party`
  (replay one party's red lines against a decision). In this mode the host holds every party's
  spec, so there is no privacy from the host; red lines and max-min still hold, and the receipt
  is tamper-evident provided the hash is kept by someone other than whoever might edit the
  transcript (it is unsigned and the server does not store it). Private sheets need one process
  per owner (`examples/run_env.py`). A spec is bounded to 500 options, 50 parties, 10 000
  option×party evaluations and 1000-item constraint lists; larger ones return a tool error.
- `parley/ratify.py`: an owner's explicit accept of a finished parley, bound to the decision and
  the transcript hash. `ratify()` refuses an accept that the submitted sheet rejects; `agreement()`
  is unanimous over one exact record and fails closed on a stale hash, a swapped decision, a
  rejection, a stranger or a missing owner. Unsigned acceptances are tamper-evidence only.
- `examples/real_decision.py`: the end-to-end flow for running a decision with real people at one
  keyboard. Public option set, private positions taken one person at a time, natural-language entry
  through `elicit` (or a manual mode with no model involved), then per-owner local ratification.
  The receipt reports unanimous acceptance and honest max-min separately.
- `parley/elicit.py`: natural-language → `PreferenceSheet` extraction behind a pluggable
  `Elicitor` interface — the LLM boundary stays outside the zero-dependency core (#46).
- `verify_outcome()` in `parley/consensus.py`: recompute the max-min result from the public
  transcript alone, so a coordinator cannot misreport the winner (v0.2 security fix 1 of 3) (#34).
- `--json` flag on `examples/run_env.py` for machine-readable consensus output (#31).
- Live demo: estate-valuation recipe made runnable, plus proof cards, recipe provenance, and
  SEO files (#42, #43).
- Live demo promoted to six scenarios with the Partnership and DAO treasury recipes (#18).
- Tests covering transcript tamper-evidence edge cases — first external contribution (#21).

### Changed
- Distribution renamed to `parley-consensus` (PyPI's `parley` is an unrelated project); the import
  name stays `parley`. The wheel now ships `parley.net` (signed verdicts, HTTP bots): the hand-written
  `packages = ["parley"]` left the subpackage out of `0.1.0`'s build. `tests/test_packaging.py`
  guards both.
- A red-line predicate now passes only when it returns exactly `True`. Any other value crosses the
  red line, including truthy non-bools: `lambda o: o.get("flag")` used to pass on any non-empty
  value and now counts as a crossing. This is the change most likely to affect existing sheets —
  return a real `bool` from every predicate.
- `PreferenceSheet.evaluate()` raises `ValueError` when the utility returns NaN. The old clamp
  turned NaN into a score of 1.0.
- `run_consensus()` with no agents returns an honest deadlock instead of crashing, and refuses
  duplicate owner names or an unknown `rule` with `ValueError` before any agent is asked.
- `verify_outcome()` returns `False` when any entry is missing an owner's verdict, carries an
  owner twice, or has a different owner set from the other entries. Before, a coordinator could
  drop one owner's veto from the entry it wanted to win and the recomputation agreed with it.
- `verify_outcome()` takes an optional `expected_owners=`: when given, every entry's owner set must
  equal it exactly. Without it, a coordinator that drops one owner from every entry, or the lone
  veto in a one-option record, still passes. `scripts/verify-receipt.py` passes the receipt's
  `participants` (coordinator-written, as its output now says) and now names the owner-set mismatch
  explicitly (the existing roster check already failed such receipts). When `participants` is
  malformed, the max-min line fails as "owner set unchecked"; `participants: null` no longer
  crashes the script.
- `RemoteAgent.consider()` raises `ValueError` when the bot's card advertised a `pubkey_hex` and
  the reply carries a different key or no signature. Before, a party between the coordinator and a
  signed bot could sign verdicts with its own key and `verify_transcript()` accepted them. Bots
  whose card has no key are unaffected. The client checks that a signature is present under the
  card's key; whether the signature is valid is checked by `verify_transcript(require_signed=True)`,
  which `examples/run_env.py` now runs (exiting non-zero on failure) and any other caller must run.

### Fixed
- Static demo build now carries the proof cards and brand assets (#45).
- SHA-256 receipt hash wraps instead of overflowing its box (#19).

### CI
- Hosted demo builds and deploys on merge (#44); Python 3.14 added to the test matrix (#33);
  Dependabot version/security updates with patch/minor auto-merge (#22, #29).

## [0.1.0] - 2026-07-24

First tagged release. Repo went public 2026-07-18.

### Added
- Zero-dependency core: private `PreferenceSheet` with hard red lines as code predicates
  (`preferences.py`), masked `Verdict`s that never expose the sheet (`agent.py`), max-min
  consensus with honest deadlock (`consensus.py`), and a tamper-evident SHA-256 transcript
  with per-owner `verify_non_betrayal` replay (`transcript.py`).
- Networked mode: each bot as its own OS process behind a hardened HTTP server (`net/bot.py`),
  optional Ed25519-signed verdicts (`net/identity.py`), and a `RemoteAgent` client that makes
  the consensus core transport-agnostic (`net/client.py`).
- Runnable examples: `meeting.py` (in-process, with `--json`) and `run_env.py` (consensus over
  HTTP) (#5).
- Live demo at [parleyprotocol.com](https://parleyprotocol.com) with the committee grant vote
  recipe (#7).
- Site polish: footer, favicon, PWA manifest, `llms.txt` (#11, #12).

### Fixed
- Demo scenario tabs are keyboard-reachable with focus and key activation (#10).

[Unreleased]: https://github.com/5uper0/parley/compare/v0.2.2...HEAD
[0.2.2]: https://github.com/5uper0/parley/releases/tag/v0.2.2
[0.2.1]: https://github.com/5uper0/parley/releases/tag/v0.2.1
[0.2.0]: https://github.com/5uper0/parley/releases/tag/v0.2.0
[0.1.0]: https://github.com/5uper0/parley/releases/tag/v0.1.0

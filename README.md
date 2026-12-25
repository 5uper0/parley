<div align="center">

# parley.

### Agents that act for different people can agree without anyone handing over their limit.

Parley is an open-source Python library. Each person's hard limits run as code: an option over anyone's limit cannot win, nobody hands over their limit sheet, and every result leaves a record anyone can check.

```bash
pip install parley-consensus
```

Early, version 0.2.1, no outside users yet. Scores and accept or reject answers still show some of each person's range. It picks from a given list of options and is not built for owners who try to cheat. [When a masked answer is not enough](docs/WHEN-NOT-TO-USE.md).

Privacy holds when each owner's agent runs as its own process. One process that holds every sheet sees them all.

Red lines are code, not prompts · multilateral (N&gt;2) · non-crypto · self-hosted · zero-dependency Python · Apache-2.0.

[![ci](https://github.com/5uper0/parley/actions/workflows/ci.yml/badge.svg)](https://github.com/5uper0/parley/actions/workflows/ci.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)
![core](https://img.shields.io/badge/core-zero--dependency-informational.svg)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)
[![5uper0/parley MCP server](https://glama.ai/mcp/servers/5uper0/parley/badges/score.svg)](https://glama.ai/mcp/servers/5uper0/parley)

**[Try the demo](https://parleyprotocol.com/demo/)** · **[See it in 30 seconds](#see-it-in-30-seconds)** · [Roadmap](docs/ROADMAP.md) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

<br>

<img src="docs/brand/assets/parley-money-shot.gif" alt="Parley money-shot: three rival parties reach a max-min decision, a red-line-crossing shortcut is BLOCKED in code, and every party verifies a tamper-evident SHA-256 receipt" width="760">

<sub>Rival parties reach a max-min decision · a shortcut that would cheat someone is **BLOCKED** by a red line · every party verifies the tamper-evident receipt.</sub>

<sub>Works from an MCP host (Claude, Cursor) and from [OpenAI Agents SDK, smolagents and LangGraph](examples/frameworks/): the three recipes return the same receipt hash for the same decision.</sub>

</div>

---

## Install

```bash
pip install parley-consensus              # zero-dependency core
pip install "parley-consensus[crypto]"    # + Ed25519-signed verdicts
```

The distribution is `parley-consensus` (PyPI's `parley` is an unrelated project); the import name is `parley`.

### Quickstart

```python
from parley.agent import Agent
from parley.consensus import run_consensus
from parley.preferences import HardConstraint, PreferenceSheet

options = [
    {"venue": "rooftop", "cost": 900},
    {"venue": "garden", "cost": 600},
    {"venue": "diner", "cost": 300},
]
ana = PreferenceSheet(
    "Ana", utility=lambda o: 1.0 if o["venue"] == "rooftop" else 0.4)
# a red line: code, not a preference
bob = PreferenceSheet(
    "Bob",
    hard=[HardConstraint("budget", lambda o: o["cost"] <= 700)],
    utility=lambda o: 1 - o["cost"] / 1000)
cara = PreferenceSheet(
    "Cara", utility=lambda o: 0.9 if o["venue"] == "garden" else 0.5)

agents = [Agent(s.owner, s) for s in (ana, bob, cara)]
result = run_consensus(agents, options)
print(result.status, result.decision)
print("receipt sha256:", result.transcript.hash())
# each owner replays their own private sheet, locally
for sheet in (ana, bob, cara):
    ok = result.transcript.verify_non_betrayal(sheet, result.decision)
    print(sheet.owner, "not betrayed:", ok)
```

```
agreed {'venue': 'garden', 'cost': 600}
receipt sha256: 30483303e4d94e22833161d9bb8c292c0effff88c3303d7e195e57d49c88f516
Ana not betrayed: True
Bob not betrayed: True
Cara not betrayed: True
```

The hash above is what version 0.2.1 and later print: a rejected option's score is reported as 0. Version 0.2.0 prints `a9cb75c0...` for the same snippet; the decision and the verdicts are identical.

The rooftop is Ana's favourite and loses anyway: it crosses Bob's budget red line, so it is rejected
before any score is weighed. The coordinator only ever saw `red-line`, never the budget or the sheet.

Want a runnable version with a receipt block to paste back? [`examples/five_minute_run.py`](examples/five_minute_run.py) prints one, and [the five-minute path](docs/five-minute-path.md) walks through it. If you ran it, [Discussion 92](https://github.com/5uper0/parley/discussions/92) is where the receipt goes, errors included.

Contributors install from a clone instead: `pip install -e ".[dev]"` (see [Status](#status-v0-working-core)).

### Install as a Claude Code plugin

```
/plugin marketplace add 5uper0/parley
/plugin install parley@parley
```

This registers the `parley-mcp` stdio server, launched with `uvx --from parley-consensus parley-mcp`, so [uv](https://docs.astral.sh/uv/) must be installed.

### Use it from an MCP host (Claude, Cursor)

<!-- mcp-name: io.github.5uper0/parley -->

The base install ships a stdlib-only MCP server over stdio. Point your host at it:

```json
{"mcpServers": {"parley": {"command": "parley-mcp"}}}
```

If the console script is not on the host's `PATH`, launch it through the interpreter that has
the package: `{"command": "python", "args": ["-m", "parley.mcp"]}`.

The server speaks both MCP eras: hosts on the 2026-07-28 revision (no `initialize`, version and
capabilities in each request's `_meta`, `server/discover` for discovery) are served statelessly,
and hosts on 2025-11-25 or earlier get the usual `initialize` handshake. Same tools, same receipt
hash on both.

Three tools appear: `parley_decide` (options + each party's red lines and preferences in,
`status`, `decision`, `transcript` and `transcript_sha256` out), `parley_verify_receipt`
(recompute the hash over a transcript, and recompute the max-min decision from its recorded
verdicts) and `parley_check_party` (replay one party's red lines against a decision). To check what `parley_decide` returned,
pass its `transcript` and `transcript_sha256` to `parley_verify_receipt`: `scripts/verify-receipt.py`
reads the receipt file `examples/real_decision.py` writes, not the `parley_decide` result, and rejects it.
The input
is the same JSON as the recipes in [`examples/demo/`](examples/demo/), passed under one `spec` key. If you
call the tools yourself instead of through a host, the three calls look like this (`arguments` of `tools/call`):

```json
{"name": "parley_decide",
 "arguments": {"spec": {"title": "...", "options": [...],
                        "parties": [...]}}}
{"name": "parley_verify_receipt",
 "arguments": {"transcript": {...},
               "sha256": "<transcript_sha256 from parley_decide>",
               "expected_owners": ["Ana", "Bob", "Cara"]}}
{"name": "parley_check_party",
 "arguments": {"party": {"owner": "Bob", "hard": [...],
                        "utility": [...]},
               "decision": {...}}}
```

`expected_owners` is the roster you expect: the check fails if any recorded entry lacks a verdict from one of those owners.

The result of `parley_decide` is not a receipt file for `scripts/verify-receipt.py`; check it with
`parley_verify_receipt`. Example prompt:

> Three of us are picking a venue: rooftop (900), garden (600), diner (300). Bob will not go over
> 700; Ana prefers the rooftop, Cara the garden, Bob the cheapest. Use parley_decide, then verify
> the receipt hash and check that Bob's red line held.

**What this mode does and does not give you.** The host holds every party's spec and passes them
all in one call, so there is no privacy between parties or from the host. What still holds is
what the engine enforces in code: a red line rejects an option deterministically, the max-min
rule picks among options feasible for everyone, and the receipt hash makes any later edit to the
transcript visible, provided the hash is kept by someone other than whoever might edit the
transcript: it is unsigned and the server does not store it, so a hash and a transcript from the
same hand say nothing about each other. `max_min_verified` does not depend on the hash: it
recomputes the winner from the recorded verdicts. For private sheets, run one process per owner over HTTP
([`examples/run_env.py`](examples/run_env.py)); the coordinator then sees only masked verdicts.

---

Most agent tooling in 2026 solves either transport/identity (A2A, MCP) or 1:1 agentic
commerce (an agent buys/books for you), or *cooperative* debate between agents of the
**same** owner. Parley works on one narrower case: a group of delegates, each
representing a **different** principal with **conflicting** and **private** interests,
reaching a decision that crosses nobody's red line, where each owner can check afterwards
that their own limit held.

**Who it's for.** People building agents that act for different people: several parties must reach
one decision that crosses none of their red lines, and each can check that afterward on their own
machine. One outside developer has run the quickstart and built a purchasing-system example on a recorded decision ([Discussion #92](https://github.com/5uper0/parley/discussions/92); the ZIP replays four cases). No outside team has used it for a decision of its own yet. The worked examples in this repo are a P2P escrow dispute
([`docs/dogfood-01-p2p-escrow.md`](docs/dogfood-01-p2p-escrow.md), synthetic) and an early lease exit
replayed after the fact ([`docs/dogfood-02-early-lease-exit.md`](docs/dogfood-02-early-lease-exit.md)).

Guides for heirs selling a flat in Spain: [Español: herencia entre hermanos](https://parleyprotocol.com/es/reparto-de-herencia-entre-hermanos/) · [Español: ¿unanimidad para vender?](https://parleyprotocol.com/es/unanimidad-vender-piso-heredado/) · [English](https://parleyprotocol.com/spain-inherited-flat-do-all-heirs-have-to-agree/) · [Ukrainian](https://parleyprotocol.com/uk/zghoda-spadkoyemtsiv-prodazh-kvartyry/).

The wedge is three properties, enforced in code rather than left to an LLM's discretion:

1. **Deterministic red lines.** Each owner's hard constraints are predicates checked in
   code. A proposal that crosses one is *rejected*, never negotiated away. "My agent
   won't betray me" becomes a property you can check, not a hope.
2. **Conflicting-interest consensus.** The coordinator sees only masked verdicts, a
   feasibility flag, a soft score, and a *masked* reason (`ok`/`red-line`), never the
   private sheets or which constraint was at stake. A decision must be feasible for *every* agent; among those it
   picks by an egalitarian max-min rule (lift the least-happy participant), tie-broken by
   total welfare, social choice, not majority vote. No feasible option ⇒ honest deadlock.
3. **Verifiable transcript.** A tamper-evident SHA-256 record of every masked verdict.
   Each owner can replay their *own* private sheet locally to check that none of their red
   lines was crossed, without handing the sheet to anyone.

## Why this exists (and what we learned building it)

Agents are starting to act on our behalf: booking, negotiating, onboarding, allocating. The moment
two agents serve **different** owners, "did my agent sell me out?" stops being paranoia and becomes a
real question.

> **Agents you can check.** The 2026 agent-hype cycle showed virality can be
> fully decoupled from truth. Parley is the checkable version: every verdict in a parley is a
> re-hashable receipt, and each owner replays their own private sheet to check that none of their
> red lines was crossed.

Building the v0 taught us the wedge is narrower and sharper than "multi-agent consensus": the value
isn't the vote, voting is free (Snapshot, polls). The value is **non-betrayal each owner can check, under
conflicting private interests**, that no party had to reveal their private sheet or which red line
was at stake, no red line could be traded away, and everyone can check the receipt themselves. That's what doesn't compose from off-the-shelf
parts, and it's the one thing we made enforceable in code rather than left to an LLM's goodwill. The
worked proof: [`docs/dogfood-01-p2p-escrow.md`](docs/dogfood-01-p2p-escrow.md).

## Neighbours, and what they do not do

Read from each project's own public description on 2026-10-25; they are different tools for different jobs, and some are complements.

| Neighbour | What it does | What Parley adds |
|---|---|---|
| [MPAC](https://arxiv.org/abs/2604.09744) (arXiv, April 2026) | Lets agents of independent principals coordinate over shared state: declared intents, structured conflicts, human arbitration | A decision rule over private limits: red lines as code, max-min over masked verdicts, local replay. The MPAC abstract does not describe private preferences, masking or verifiable transcripts |
| [Legal Context Protocol](https://legalcontextprotocol.org) (American Arbitration Association and partners, launched 2026-06-24) | Makes legal terms, consent and dispute resolution discoverable and verifiable when agents transact | The decision before any dispute: LCP covers terms and recourse, Parley reaches the choice among options. A complement |
| [Acuerdio](https://acuerdio.com) (Spain) | Online mediation platform; starts with an invitation to "the other party"; certified invitation and MASC certificate priced per party (19 EUR on its site) | Three or more owners with private limits and a record each can recompute. Parley issues no MASC certificate and makes no claim to satisfy any legal requirement |

## Status: v0 (working core)

Pure-stdlib, zero-dependency core. In-process transport with a clean seam where **A2A**
(distributed discovery + signed Agent Cards) drops in next. LLM-elicited preference sheets
(`parley/elicit.py`) and Ed25519-signed transcripts (`parley/net/identity.py`, optional
`crypto` extra) already ship. This v0 deliberately isolates the novel part, the consensus +
non-betrayal, and reuses nothing that's already a commodity.

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -q                     # the full suite, all green
# the money-shot: open http://127.0.0.1:8080 → Run
.venv/bin/python examples/demo/server.py
# three delegates pick a meeting slot
.venv/bin/python examples/meeting.py
# bots as separate processes, consensus over HTTP
.venv/bin/python examples/run_env.py
# run it with real people, each one ratifies
.venv/bin/python examples/real_decision.py \
    --options examples/demo/recipe_committee.json
```

### See it in 30 seconds

`examples/demo/server.py` runs the *real* engine behind one web page:
rival parties, a max-min decision, one option **BLOCKED** by a red line, and a re-hashable receipt
each party verifies privately. A worked example, a P2P escrow dispute end-to-end, with the
per-party "this is better because…", is in [`docs/dogfood-01-p2p-escrow.md`](docs/dogfood-01-p2p-escrow.md)
(synthetic). A **real, anonymized** dispute, a retrospective early-lease-exit replay where the tenant
ratified a "this would have been better" outcome, is in
[`docs/dogfood-02-early-lease-exit.md`](docs/dogfood-02-early-lease-exit.md) (honest boundary: the
landlord side is inferred, not ratified). The screenshot-native proof card is `examples/demo/proofcard_p2p.html`.

**No Python? Run the demo with Docker:**

```bash
# then open http://127.0.0.1:8080
docker build -t parley . && docker run --rm -p 8080:8080 parley
```

**Try it in the browser: [parleyprotocol.com/demo](https://parleyprotocol.com/demo/)**
replays sample decisions that the engine computed when the site was built.
No install, nothing to sign up for. To run the engine on your own options,
`pip install parley-consensus` or start `examples/demo/server.py`; the repo also ships a `Dockerfile`.

## Built by an agent fleet

The product is **trust between agents of different owners**. It was *made* by a fleet of one owner's
agents: they plan, write the code, review each other, and ship behind a hard gate, a human directs
and holds the irreversible gates (going public, outreach), the fleet does the engineering. Every
change clears the same gate you can run yourself: `scripts/ship-gate.sh`, tests green,
zero-dependency core, examples run, under conventional-commit discipline.

## Security

The net layer is hardened against the obvious attacks (see `tests/test_redteam.py`):

- **Signed verdicts (Ed25519).** Each bot signs its verdict over the specific option, binding the
  content to a key. `verify_transcript(require_signed=True)` then rejects any verdict that was
  altered, or that arrives unsigned when a signature was expected. **Scope (read this):** the check
  shows each signature is internally consistent with the pubkey *carried in that record*. It does
  **not** yet establish *authenticity*, that the pubkey is the owner's real key, because there is no
  trusted `owner → key` roster: a coordinator that assembles the transcript could substitute its own
  keypair. Treat signatures today as **tamper-evidence**, not identity a third party can check.
- **Auth + rate limiting + input validation.** Without a bearer token `/consider` returns 401;
  brute-force enumeration is throttled (429); oversized/malformed bodies are rejected (413/400).
  This closes the preference-extraction hole (an unauthenticated attacker previously reconstructed
  a bot's private red line by probing).
- **Outcome verification.** `verify_outcome(transcript)` (in `parley.consensus`) recomputes the
  max-min winner from the recorded verdicts and checks it matches the announced decision, so a
  coordinator that finalizes a *feasible-but-not-max-min* (or infeasible) option is caught. Anyone
  can replay it over the public record — no private sheet needed. Pass
  `expected_owners=` the roster you expect, or a coordinator that drops one owner from every entry
  still passes. (`verify_non_betrayal` still only checks your *own* red lines.)

Not yet (honest limits, do not rely on it against owners who try to cheat):
- **Grant expiry is not judged after the fact** (two-party commitment records, on `main`, not in the
  0.2.1 release). A record signed under a grant that has since expired, even one dated 1970, still
  verifies: it holds no trusted time, and only an honest `Signer` refuses to sign under an expired
  grant. For live use, compare each grant's `expires` with your own clock.
- **Authenticity pinning**, signatures verify against a self-asserted key unless the caller passes a
  roster. On `main` (after 0.2.1, not on PyPI yet), `verify_transcript(roster={owner: pubkey_hex})`
  rejects a signed verdict whose key is not the one that owner pinned at join; the roster must come
  from the owners, never from the record. The 0.2.1 release has no roster check.
  Today only the coordinator's own side pins it: the client checks that a signature is present
  under the card's key; whether the signature is valid is checked by
  `verify_transcript(require_signed=True)`, which `examples/run_env.py` now runs and any other
  caller must run.
- **Replay binding is opt-in and not in the 0.2.1 release.** On `main`, after `client.bind(session)`
  each question carries the session and a fresh nonce, a signed verdict covers both, and
  `verify_transcript(expected_session=...)` rejects a verdict from another run or a repeated nonce.
  Runs that do not call `bind`, and the 0.2.1 release, carry neither, so a signed verdict can be
  replayed into another parley that reuses the same option.
- **Range-masked scores**, the soft cardinal `score` of every accepted option is public in the
  transcript, so an untrusted coordinator can infer preference *ordering* among those options, and the
  `acceptable` flags show each party's feasible region (a rejected option always reports score 0; the
  *reason* and the private sheet stay hidden; MPC/range-masking is future work).
- **TLS/mTLS**, and game-theoretic **collusion / strategic-misreport resistance** (the research track).

The hosted demo at [parleyprotocol.com](https://parleyprotocol.com) uses GA4 for basic traffic
analytics — see [what's collected](https://parleyprotocol.com/privacy). The protocol and the
self-hosted `docker run` path collect nothing.

## Where's the money (open-core thesis)

The consensus mechanism itself is a commodity (voting/consensus is free, Snapshot, polls). Value,
and willingness to pay, scales with **decision stakes × number of parties × need for privacy /
neutrality / audit**. The paid layer is the *trusted neutral broker*: hosted identity/trust-registry,
audit-grade signed transcripts, and managed self-hosting, not the algorithm. No paid segment
is chosen yet; the next goal is a first outside user. Differentiator vs **Fetch.ai / Olas** (real prior art, agent platforms built around a ledger and a
token): their pages describe no red-line or consensus mechanism, and Olas is on-chain and token-based;
Parley does *multilateral group consensus*, non-betrayal each owner can check, **no crypto**, self-hosted.

The demo shows three people whose agents hold private, conflicting constraints reach a
slot everyone's red lines allow, then each owner checks that their own red lines held, and a second run
that hits an honest deadlock instead of forcing a bad decision.

## Architecture

| Layer | v0 | Next |
|-------|----|------|
| Transport / discovery / identity | in-process | **A2A** (signed Agent Cards, mDNS/registry), *reuse, don't rebuild* |
| Agent brain | pure code, or `parley/elicit.py` (LLM drafts, participant confirms) | wider elicitation UX |
| **Red-line enforcement** | `parley/preferences.py` (code predicates) | the core; stays deterministic |
| **Consensus** | `parley/consensus.py` (max-min) | Nash bargaining, weighted rules |
| **Verifiability** | `parley/transcript.py` (hash + local replay), optional Ed25519 signing | range-masked scores (MPC) |
| Adversarial | N/A | **Byzantine/collusion resistance**, the research-grade contribution |

## Roadmap → open-core

- **Now:** consensus core + red-line guard + verifiable transcript (this repo, Apache-2.0).
- **Next:** A2A transport so agents on different machines discover and parley over a LAN.
  (LLM-elicited sheets and Ed25519-signed transcripts already ship.)
- **Research:** inject a lying/colluding agent and show max-min + Byzantine-robust
  aggregation resists it. This is the part potentially interesting to frontier R&D.
- **Paid (self-host):** hosted relay/trust-registry so agents meet safely beyond the LAN,
  plus managed hosting of agents on your own hardware. Open-source core, paid federation.

First users we look for: developers building agents that act for different people (see **Who it's for** above).

## Contributing

The core is small on purpose; the best contributions right now are **adversarial tests** and a
second opinion on the consensus protocol. Start with [CONTRIBUTING.md](CONTRIBUTING.md), file a bug
with a reproducing recipe, or open a discussion. Six small, single-file tasks (type hints, tests,
a CI check) are open under [good first issue](https://github.com/5uper0/parley/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22).
Report security issues privately via [SECURITY.md](SECURITY.md).

## Star history

If Parley's approach to non-betrayal each owner can check is interesting, a star helps others find it.

<!-- Renders once the repo is public: -->
[![Star History Chart](https://api.star-history.com/svg?repos=5uper0/parley&type=Date)](https://star-history.com/#5uper0/parley&Date)

## License
Apache-2.0, permissive, with an explicit patent grant (clears enterprise legal review). See [LICENSE](LICENSE) + [NOTICE](NOTICE).

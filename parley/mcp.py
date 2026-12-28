"""Parley as an MCP tool: a stdio server any MCP host (Claude Desktop, Claude Code, Cursor) can
launch with `parley-mcp` or `python -m parley.mcp`. Stdlib only, like the rest of the core.

What this mode is honest about: the host process holds every party's spec and hands them all
to one tool call, so there is NO privacy from the host here. What still holds is everything the
engine enforces in code: red lines reject an option deterministically, the max-min rule picks
among what is feasible for everyone, and the receipt is a SHA-256 over the canonical transcript
that anyone can recompute. Private sheets need one process per owner (`examples/run_env.py`).

Wire format: newline-delimited JSON-RPC 2.0, one message per line, at most 1 MB per line.
Stdout carries replies only; everything else goes to stderr, because a stray print on stdout
corrupts the host's framing.

Two protocol eras are served from one process. A request whose params carry the 2026-07-28
per-request `_meta` (`io.modelcontextprotocol/protocolVersion` and friends) is answered
statelessly in that revision's shapes, and `server/discover` reports what is supported.
`initialize` selects the older handshake revisions exactly as before; those requests carry no
such `_meta`, so the two never collide.
"""
import json
import logging
import re
import sys
from importlib import metadata
from typing import Any, Callable, Dict, Optional

from .consensus import verify_outcome
from .spec import DecisionSpec, PartySpec
from .transcript import Transcript, unique_keys

PROTOCOL_VERSION = "2025-06-18"
# 2025-03-26 is left out on purpose: that revision requires JSON-RPC batching, which this
# server does not implement (2025-06-18 removed it).
# 2025-11-25 is accepted at `initialize` because `server/discover` advertises it; the tool
# surface it needs is the same as 2025-06-18's.
SUPPORTED_VERSIONS = frozenset({"2025-11-25", "2025-06-18", "2024-11-05"})
MODERN_VERSION = "2026-07-28"
DISCOVER_VERSIONS = [MODERN_VERSION, "2025-11-25"]
_META_VERSION = "io.modelcontextprotocol/protocolVersion"
_META_CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
_META_CLIENT_INFO = "io.modelcontextprotocol/clientInfo"
_META_SERVER_INFO = "io.modelcontextprotocol/serverInfo"
# Both results are constant for the life of the process, so a long freshness hint is honest.
CACHE_TTL_MS = 3_600_000
MAX_LINE_BYTES = 1024 * 1024

# A spec is evaluated options × parties times and every constraint list is scanned per option.
# A 41 KB spec of 2000 × 2000 took 2.3 GB; these bounds keep one call inside a host's patience.
MAX_OPTIONS = 500
MAX_PARTIES = 50
MAX_PARTY_TERMS = 100  # red lines, and separately utility terms, of one party
MAX_PRODUCT = 10_000
MAX_CONSTRAINT_VALUES = 1000
MAX_OWNER_CHARS = 100  # the transcript repeats every owner name once per option

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
UNSUPPORTED_PROTOCOL_VERSION = -32022

log = logging.getLogger("parley.mcp")

_NO_PRIVACY = (
    "HONESTY NOTE: in this mode you, the caller, hold every party's spec and pass them all in "
    "one call, so there is no privacy between parties or from you. What still holds: red lines "
    "reject an option deterministically (a violating option cannot win), the max-min rule picks "
    "among options feasible for everyone, and the returned transcript is tamper-evident via "
    "transcript_sha256, provided the hash is kept by someone other than whoever might edit the "
    "transcript (it is unsigned and this server does not store it). For private sheets run one "
    "process per owner: examples/run_env.py."
)

_CONSTRAINT_SCHEMA = {
    "type": "object",
    "description": "A red line: option[attr] <op> value must hold or the option is rejected "
                   "for this party. A missing attr fails closed.",
    "properties": {
        "attr": {"type": "string"},
        "op": {"type": "string", "enum": ["==", "!=", "<", "<=", ">", ">=", "in", "not_in"]},
        "value": {"description": "Compared against option[attr]; a list for in/not_in; != and not_in take plain values of one kind, not lists or objects.",
                  "maxItems": MAX_CONSTRAINT_VALUES},
    },
    "required": ["attr", "op", "value"],
}

_UTILITY_SCHEMA = {
    "type": "object",
    "description": "One soft-preference term. Categorical: set `prefer`. Numeric: set "
                   "`direction` (higher|lower) with `lo` and `hi` to normalise on. A party's "
                   "score is the weighted average of its terms.",
    "properties": {
        "attr": {"type": "string"},
        "weight": {"type": "number", "default": 1.0},
        "prefer": {"description": "Full weight when option[attr] equals this value."},
        "direction": {"type": "string", "enum": ["higher", "lower"]},
        "lo": {"type": "number"},
        "hi": {"type": "number"},
    },
    "required": ["attr"],
}

_PARTY_SCHEMA = {
    "type": "object",
    "description": "One party: a distinct owner name, hard red lines, soft utility terms.",
    "properties": {
        "owner": {"type": "string"},
        "hard": {"type": "array", "items": _CONSTRAINT_SCHEMA, "default": [],
                 "maxItems": MAX_PARTY_TERMS},
        "utility": {"type": "array", "items": _UTILITY_SCHEMA, "default": [],
                    "maxItems": MAX_PARTY_TERMS},
    },
    "required": ["owner"],
}

_SPEC_SCHEMA = {
    "type": "object",
    "description": "A DecisionSpec: the shared options plus every party's position, the same "
                   "JSON as examples/demo/recipe_*.json. Extra top-level keys are ignored; "
                   "unknown party keys are refused.",
    "properties": {
        "title": {"type": "string"},
        "options": {
            "type": "array",
            "items": {"type": "object",
                      "description": "One candidate outcome as flat attributes; every attr a "
                                     "constraint or utility term names should be present."},
            "minItems": 1,
            "maxItems": MAX_OPTIONS,
        },
        "parties": {"type": "array", "items": _PARTY_SCHEMA, "minItems": 1,
                    "maxItems": MAX_PARTIES},
    },
    "required": ["title", "options", "parties"],
}

_TRANSCRIPT_SCHEMA = {
    "type": "object",
    "description": "The `transcript` object returned by parley_decide, unmodified.",
    "properties": {
        "entries": {"type": "array", "items": {"type": "object"}},
        "result": {"type": ["object", "null"]},
    },
    "required": ["entries", "result"],
}

TOOLS = [
    {
        "name": "parley_decide",
        "description": (
            "Reach a decision among parties with conflicting interests. Give the options and each "
            "party's red lines (hard constraints, checked in code) and soft preferences. An option "
            "that crosses any party's red line is rejected outright; among the options acceptable "
            "to everyone the max-min rule picks the one whose least-satisfied party is best off, "
            "tie-broken by total score. No option acceptable to all parties yields an honest "
            "status 'deadlock' with decision null, never a forced choice. Returns JSON: status "
            "('agreed'|'deadlock'), decision (the winning option object or null), transcript "
            "(every option with each party's masked verdict), and transcript_sha256 (the "
            "receipt hash; keep it to verify the transcript later with parley_verify_receipt). "
            + _NO_PRIVACY
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec": _SPEC_SCHEMA,
                "rule": {"type": "string", "enum": ["egalitarian"], "default": "egalitarian",
                         "description": "Selection rule. Only 'egalitarian' (max-min) exists."},
            },
            "required": ["spec"],
        },
    },
    {
        "name": "parley_verify_receipt",
        "description": (
            "Two independent checks on a transcript from parley_decide. Returns JSON: match, "
            "max_min_verified, expected_sha256, recomputed_sha256. "
            "match=true means only that this transcript hashes to the sha256 you passed. The "
            "hash is unsigned and this server does not store it, so if the transcript and the "
            "hash come from the same party, match proves nothing: whoever edits the record can "
            "re-hash it. It detects tampering only when the hash was kept by someone other than "
            "whoever could edit the transcript. "
            "max_min_verified recomputes the decision from the recorded verdicts: true when the "
            "announced result is exactly the max-min option over them (or an honest deadlock), "
            "false when the announced winner does not follow from the recorded verdicts. Verdicts "
            "are unsigned, so whoever can rewrite the record can rewrite them to fit a swapped "
            "winner; only a hash kept by another party, or signed verdicts, rules that out. It "
            "needs every entry to carry exactly one verdict per owner. Pass expected_owners (the "
            "roster you know took part) so a record missing a whole owner also fails; that "
            "roster is only as trustworthy as where you got it. "
            "A malformed transcript is a tool error, not a mismatch."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "transcript": _TRANSCRIPT_SCHEMA,
                "sha256": {"type": "string", "minLength": 64, "maxLength": 64,
                           "description": "The transcript_sha256 you were given, hex."},
                "expected_owners": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Optional. The owners you know took part; every entry must "
                                   "carry exactly this set for max_min_verified to be true.",
                },
            },
            "required": ["transcript", "sha256"],
        },
    },
    {
        "name": "parley_check_party",
        "description": (
            "Replay one party's red lines against a decision: did the outcome cross any of "
            "them? Pass the party's spec (the same object you would put in parley_decide's "
            "parties) and the decision object returned by parley_decide. Returns JSON: owner and "
            "holds (true when every red line of that party holds on the decision). A null "
            "decision (deadlock) forces nothing on anyone, so holds is true. Soft preferences "
            "are not judged here, only red lines."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "party": _PARTY_SCHEMA,
                "decision": {"type": ["object", "null"],
                             "description": "The decision from parley_decide, or null for a deadlock."},
            },
            "required": ["party", "decision"],
        },
    },
]


# Python's own conversion errors append the offending value; our deliberate messages name only
# fields and limits, so they are left readable.
_VALUE_ECHO = re.compile(
    r"(could not convert string to float:|invalid literal for int\(\) with base \d+:|"
    r"could not convert .*?:)\s*.*$")


def _scrub(message: str) -> str:
    """A party's own value must not travel back to the caller or into logs."""
    return _VALUE_ECHO.sub(lambda m: m.group(1) + " <value>", message)


def _require(arguments: dict, *keys: str) -> None:
    missing = [k for k in keys if k not in arguments]
    if missing:
        raise ValueError(f"missing argument(s): {', '.join(missing)}")


def _check_size(raw: Any) -> None:
    """Refuse a spec that would run for minutes before `from_dict` even builds it. Shapes that
    are not lists or dicts are left for `from_dict` to reject with its own message."""
    if not isinstance(raw, dict):
        return
    options = raw.get("options") if isinstance(raw.get("options"), list) else []
    parties = raw.get("parties") if isinstance(raw.get("parties"), list) else []
    if len(options) > MAX_OPTIONS:
        raise ValueError(f"spec exceeds the limit of {MAX_OPTIONS} options ({len(options)})")
    if len(parties) > MAX_PARTIES:
        raise ValueError(f"spec exceeds the limit of {MAX_PARTIES} parties ({len(parties)})")
    if len(options) * len(parties) > MAX_PRODUCT:
        raise ValueError(f"spec exceeds the limit of {MAX_PRODUCT} option×party evaluations "
                         f"({len(options)}×{len(parties)})")
    for party in parties:
        owner = party.get("owner") if isinstance(party, dict) else None
        if isinstance(owner, str) and len(owner) > MAX_OWNER_CHARS:
            raise ValueError(f"an owner name exceeds the limit of {MAX_OWNER_CHARS} characters "
                             f"({len(owner)})")
        hard = party.get("hard") if isinstance(party, dict) else None
        for constraint in hard if isinstance(hard, list) else []:
            value = constraint.get("value") if isinstance(constraint, dict) else None
            if isinstance(value, list) and len(value) > MAX_CONSTRAINT_VALUES:
                raise ValueError(f"a constraint value list exceeds the limit of "
                                 f"{MAX_CONSTRAINT_VALUES} items ({len(value)})")
        for key in ("hard", "utility"):
            terms = party.get(key) if isinstance(party, dict) else None
            if isinstance(terms, list) and len(terms) > MAX_PARTY_TERMS:
                raise ValueError(f"a party's {key!r} list exceeds the limit of "
                                 f"{MAX_PARTY_TERMS} items ({len(terms)})")


def tool_decide(arguments: dict) -> dict:
    _require(arguments, "spec")
    _check_size(arguments["spec"])
    if not isinstance(arguments["spec"], dict):
        raise ValueError("spec must be an object")
    _require(arguments["spec"], "title", "options")
    spec = DecisionSpec.from_dict(arguments["spec"])
    result = spec.run(rule=arguments.get("rule", "egalitarian"))
    return {
        "status": result.status,
        "decision": result.decision,
        "transcript": result.transcript.to_dict(),
        "transcript_sha256": result.transcript.hash(),
    }


def tool_verify_receipt(arguments: dict) -> dict:
    _require(arguments, "transcript", "sha256")
    expected = arguments["sha256"]
    if not isinstance(expected, str):
        raise ValueError("sha256 must be a hex string")
    owners = arguments.get("expected_owners")
    if owners is not None and not (isinstance(owners, list)
                                   and all(isinstance(o, str) for o in owners)):
        raise ValueError("expected_owners must be a list of owner names")
    transcript = Transcript.from_dict(arguments["transcript"])
    recomputed = transcript.hash()
    found = sorted({v["owner"] for e in transcript.entries for v in e["verdicts"]})
    return {"match": recomputed == expected.lower(),
            "max_min_verified": verify_outcome(transcript, expected_owners=owners),
            "owners_found": found,
            "owners_pinned": owners is not None,
            "note": ("tamper-evident only: these checks do not prove nobody's red line was "
                     "crossed or that the owners listed are the real participants. Each owner "
                     "replays their own sheet (parley_check_party), and the caller pins "
                     "expected_owners from their own join records."),
            "expected_sha256": expected, "recomputed_sha256": recomputed}


def tool_check_party(arguments: dict) -> dict:
    _require(arguments, "party", "decision")
    party = PartySpec.from_dict(arguments["party"])
    decision = arguments["decision"]
    if decision is not None and not isinstance(decision, dict):
        raise ValueError("decision must be an option object or null")
    holds = Transcript().verify_non_betrayal(party.to_sheet(), decision)
    return {"owner": party.owner, "holds": holds}


TOOL_HANDLERS: Dict[str, Callable[[dict], dict]] = {
    "parley_decide": tool_decide,
    "parley_verify_receipt": tool_verify_receipt,
    "parley_check_party": tool_check_party,
}


class RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.data = data


def _version() -> str:
    try:
        return metadata.version("parley-consensus")
    except metadata.PackageNotFoundError:
        return "0.0.0"


def _initialize(params: Any) -> dict:
    requested = params.get("protocolVersion") if isinstance(params, dict) else None
    version = requested if requested in SUPPORTED_VERSIONS else PROTOCOL_VERSION
    return {
        "protocolVersion": version,
        "capabilities": {"tools": {}},
        "serverInfo": {"name": "parley", "version": _version()},
    }


def _tools_call(params: Any) -> dict:
    if not isinstance(params, dict):
        raise RpcError(INVALID_PARAMS, "params must be an object")
    name = params.get("name")
    if name not in TOOL_HANDLERS:
        raise RpcError(INVALID_PARAMS, f"unknown tool: {name!r}")
    arguments = params.get("arguments", {})
    if not isinstance(arguments, dict):
        raise RpcError(INVALID_PARAMS, "arguments must be an object")
    try:
        payload = TOOL_HANDLERS[name](arguments)
    except Exception as exc:  # a tool failure is a result the model can read, per the MCP spec
        safe = _scrub(str(exc))
        log.info("tool %s failed: %s: %s", name, type(exc).__name__, safe)
        return {"isError": True,
                "content": [{"type": "text", "text": f"{type(exc).__name__}: {safe}"}]}
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return {"isError": False, "content": [{"type": "text", "text": text}]}


def _modern_meta(method: str, params: Any) -> Optional[dict]:
    """The request's `_meta` if it opens the 2026-07-28 way, else None (legacy). A request counts
    as modern when its `_meta` carries any per-request protocol key, so a legacy client's
    `progressToken` alone stays legacy. `server/discover` exists only in the new era, so it is
    always judged by the new rules."""
    meta = params.get("_meta") if isinstance(params, dict) else None
    if isinstance(meta, dict) and any(
            k in meta for k in (_META_VERSION, _META_CAPABILITIES, _META_CLIENT_INFO)):
        return meta
    return {} if method == "server/discover" else None


def _modern_result(result: dict) -> dict:
    result["resultType"] = "complete"
    result["_meta"] = {_META_SERVER_INFO: {"name": "parley", "version": _version()}}
    return result


def dispatch_modern(method: str, params: Any, meta: dict) -> dict:
    """Serve one 2026-07-28 request. Nothing here reads or writes per-process state."""
    version = meta.get(_META_VERSION)
    if version is None:
        raise RpcError(INVALID_PARAMS, f"_meta.{_META_VERSION} is required")
    if not isinstance(version, str):
        raise RpcError(INVALID_PARAMS, f"_meta.{_META_VERSION} must be a string")
    if version != MODERN_VERSION:
        raise RpcError(UNSUPPORTED_PROTOCOL_VERSION, "Unsupported protocol version",
                       {"supported": list(DISCOVER_VERSIONS), "requested": version})
    if not isinstance(meta.get(_META_CAPABILITIES), dict):
        raise RpcError(INVALID_PARAMS, f"_meta.{_META_CAPABILITIES} is required and must be an object")
    if method == "server/discover":
        return _modern_result({"supportedVersions": list(DISCOVER_VERSIONS),
                               "capabilities": {"tools": {}},
                               "ttlMs": CACHE_TTL_MS, "cacheScope": "public"})
    if method == "tools/list":
        return _modern_result({"tools": TOOLS, "ttlMs": CACHE_TTL_MS, "cacheScope": "public"})
    if method == "tools/call":
        return _modern_result(_tools_call(params))
    raise RpcError(METHOD_NOT_FOUND, f"method not found: {method}")


def dispatch(method: str, params: Any) -> dict:
    """Route one request. Notifications never reach here."""
    if method == "initialize":
        return _initialize(params)
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        return _tools_call(params)
    raise RpcError(METHOD_NOT_FOUND, f"method not found: {method}")


def _reject_constant(token: str):
    raise ValueError(f"{token} is not JSON")


def _valid_id(value: Any) -> bool:
    return value is None or isinstance(value, str) or (
        isinstance(value, int) and not isinstance(value, bool))


def handle_line(line: bytes) -> Optional[dict]:
    """One inbound line to at most one reply. None means: say nothing (a notification, or a
    response the client sent us)."""
    try:
        # NaN/Infinity are Python extensions; echoing one back as an id would put non-JSON on
        # stdout. Deep nesting raises RecursionError rather than ValueError.
        message = json.loads(line.decode("utf-8"), parse_constant=_reject_constant,
                             object_pairs_hook=unique_keys)
    except (UnicodeDecodeError, ValueError, RecursionError):
        return _error(None, PARSE_ERROR, "parse error")
    if not isinstance(message, dict):
        return _error(None, INVALID_REQUEST, "expected a JSON-RPC 2.0 object")
    req_id = message.get("id")
    if not _valid_id(req_id):
        return _error(None, INVALID_REQUEST, "id must be a string, an integer or null")
    if message.get("jsonrpc") != "2.0":
        if "id" not in message:
            return None  # a notification is never answered, not even with an error
        return _error(req_id, INVALID_REQUEST, "jsonrpc must be \"2.0\"")
    method = message.get("method")
    if not isinstance(method, str):
        if "id" in message and ("result" in message or "error" in message):
            return None
        return _error(req_id, INVALID_REQUEST, "missing method")
    if "id" not in message:
        if not method.startswith("notifications/"):
            log.info("ignoring notification with unknown method %s", method)
        return None
    params = message.get("params")
    try:
        meta = None if method == "initialize" else _modern_meta(method, params)
        result = dispatch(method, params) if meta is None else dispatch_modern(method, params, meta)
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except RpcError as exc:
        return _error(req_id, exc.code, str(exc), exc.data)
    except Exception as exc:
        log.exception("internal error handling %s", method)
        return _error(req_id, INTERNAL_ERROR, f"internal error: {type(exc).__name__}")


def _error(req_id: Any, code: int, message: str, data: Any = None) -> dict:
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": error}


def _read_line(stream) -> Optional[bytes]:
    """Next line, or None at EOF, or b"" for a line over the cap (its remainder is drained so
    the next message still parses)."""
    line = stream.readline(MAX_LINE_BYTES + 1)
    if not line:
        return None
    if len(line) <= MAX_LINE_BYTES or line.endswith(b"\n"):
        return line
    while True:
        chunk = stream.readline(MAX_LINE_BYTES)
        if not chunk or chunk.endswith(b"\n"):
            break
    return b""


def serve(stdin=None, stdout=None) -> None:
    stdin = stdin if stdin is not None else sys.stdin.buffer
    stdout = stdout if stdout is not None else sys.stdout.buffer
    log.info("parley MCP server %s ready (protocol %s, legacy %s)", _version(), MODERN_VERSION, PROTOCOL_VERSION)
    while True:
        line = _read_line(stdin)
        if line is None:
            break
        if line == b"":
            reply = _error(None, PARSE_ERROR, f"line exceeds {MAX_LINE_BYTES} bytes")
        elif not line.strip():
            continue
        else:
            try:
                reply = handle_line(line)
            except Exception as exc:  # last resort: one bad line must not end the session
                log.exception("internal error before the request id was known")
                reply = _error(None, INTERNAL_ERROR, f"internal error: {type(exc).__name__}")
        if reply is None:
            continue
        stdout.write(json.dumps(reply).encode("utf-8") + b"\n")
        stdout.flush()
    log.info("stdin closed, exiting")


def main() -> int:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO,
                        format="parley-mcp %(levelname)s %(message)s")
    try:
        serve()
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

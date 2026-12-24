"""Two owners' agents on two machines agree a price through a relay that holds no key.

Each side keeps its keys and grant state on its own machine. The relay (this process) carries JSON
over ssh. The agents are fixed price ladders, not LLMs: the point is
what gets signed, refused and verified, not how clever the bargaining is.

    python scripts/a2a_demo.py local local          # both sides on this machine
    python scripts/a2a_demo.py m1ci macbook12       # two ssh hosts, each needs Python >= 3.10

This is a single-operator demo, not a proof between two distrusting owners: the operator types both
price limits here and can reach both hosts over ssh (a limit is never sent to the other side or
written into the record); each root key sits beside its agent key; the root public keys and the
record both sides judge come from the relay; the transport is ssh, not the A2A protocol.
"""
import argparse
import copy
import json
import secrets
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from nacl.encoding import HexEncoder  # noqa: E402
from nacl.signing import SigningKey  # noqa: E402

from a2a_check import judge, outcome  # noqa: E402
from parley.net.commitment import (  # noqa: E402
    CommitmentRefused, CommitmentTranscript, Signer, derive_session, issue_grant)
from parley.net.identity import Identity  # noqa: E402
from parley.preferences import HardConstraint, PreferenceSheet  # noqa: E402

TASK = "logo-design"
LADDERS = {"seller": [900, 800, 750, 700], "buyer": [600, 700, 750, 800]}
CAP = 1000  # the grant's public ceiling; the private limit is narrower and never leaves the host


def agent(state: Path, command: str, data: dict) -> dict:
    """One step of one side. Everything it remembers is in `state`, on this machine only."""
    me_file = state / "private.json"
    if command == "init":
        keys = {k: SigningKey.generate().encode(HexEncoder).decode() for k in ("root", "agent")}
        me = {**data, **keys, "contribution": secrets.token_hex(16)}
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        me_file.touch(mode=0o600)
        me_file.write_text(json.dumps(me))
    else:
        me = json.loads(me_file.read_text())

    owner, role, limit = me["owner"], me["role"], me["limit"]
    root, key = (Identity(owner, SigningKey(me[k], encoder=HexEncoder)) for k in ("root", "agent"))
    card = {"owner": owner, "root": root.card().pubkey_hex, "agent": key.card().pubkey_hex,
            "contribution": me["contribution"]}
    if command == "init":
        return card

    if command == "grant":
        peer = data["peer"]
        session = derive_session({owner: me["contribution"], peer["owner"]: peer["contribution"]})
        grant = issue_grant(root, agent_key=card["agent"], audience=peer["owner"], session=session,
                            actions=["offer", "accept"], items=[TASK], max_amount=CAP,
                            expires=int(time.time()) + 3600)
        me.update(peer=peer, session=session, grant=grant)
        me_file.write_text(json.dumps(me))
        return {"grant": grant}

    session, peer = me["session"], me["peer"]
    roster = {owner: card["root"], peer["owner"]: peer["root"]}
    if command == "judge":
        return {"result": judge(data["record"], task=TASK, roster=roster, session=session)}

    t = CommitmentTranscript.from_dict(data["record"])
    ok = (lambda o: o["amount"] >= limit) if role == "seller" else (lambda o: o["amount"] <= limit)
    signer = Signer(key, me["grant"], PreferenceSheet(owner, [HardConstraint("price-limit", ok)]),
                    roster=roster, session=session, state_dir=state / "signer")
    log = []
    if command == "close":
        signer.close(t)
        return {"record": t.to_dict(), "log": ["signed the final head"]}

    last = t.messages[-1] if t.messages else None
    if last and last["action"] == "offer" and last["sender"] != owner:
        try:
            signer.send(t, "accept", last["terms"])
            return {"record": t.to_dict(), "log": [f"accept {last['terms']['amount']}"]}
        except CommitmentRefused as e:
            log.append(f"refused to accept {last['terms']['amount']}: {e}")
    made = sum(m["sender"] == owner for m in t.messages)
    for amount in LADDERS[role][made:]:
        try:
            signer.send(t, "offer", {"item": TASK, "amount": amount})
            return {"record": t.to_dict(), "log": log + [f"offer {amount}"]}
        except CommitmentRefused:
            pass  # saying which of its own prices a side may not offer would narrow its limit
    return {"record": t.to_dict(), "log": log + ["walk away"], "walk": True}


class Side:
    """The relay's handle on one machine."""

    def __init__(self, host: str, name: str):
        self.host, self.name = host, name
        if host == "local":
            self.dir = tempfile.mkdtemp(prefix="parley-a2a-")
            return
        self.dir = self._ssh("mktemp -d /tmp/parley-a2a-XXXXXX").strip()
        try:
            self._setup()
        except BaseException:
            try:
                self.cleanup()
            except (Exception, SystemExit) as e:  # report it, but raise what broke the setup
                print(f"cleanup failed on {host}, remove {self.dir}: {e}", file=sys.stderr)
            raise

    def _setup(self):
        tar = subprocess.run(["tar", "-C", str(ROOT), "--exclude=__pycache__", "-cf", "-", "parley",
                              "scripts/a2a_demo.py", "scripts/a2a_check.py"],
                             capture_output=True, check=True).stdout
        self._ssh(f"tar -C {self.dir} -xf -", tar)
        # ssh gives a bare PATH, so look in Homebrew's directories too
        self._ssh(f"cd {self.dir} && PATH=/opt/homebrew/bin:/usr/local/bin:$PATH python3 -m venv venv"
                  " && venv/bin/pip install -q --disable-pip-version-check 'pynacl>=1.6.2'")

    def _ssh(self, command: str, stdin: bytes = b"") -> str:
        done = subprocess.run(["ssh", "-o", "BatchMode=yes", self.host, command], input=stdin,
                              capture_output=True, timeout=300)
        if done.returncode:
            raise SystemExit(f"{self.host}: {done.stderr.decode(errors='replace')[-800:]}")
        return done.stdout.decode()

    def call(self, command: str, **data) -> dict:
        payload = json.dumps(data).encode()
        if self.host == "local":
            return json.loads(json.dumps(agent(Path(self.dir) / "state", command,
                                               json.loads(payload))))
        return json.loads(self._ssh(
            f"cd {self.dir} && venv/bin/python scripts/a2a_demo.py --agent state "
            f"{shlex.quote(command)}", payload))

    def cleanup(self):
        if self.host == "local":
            subprocess.run(["rm", "-rf", self.dir])
        else:
            self._ssh(f"rm -rf {shlex.quote(self.dir)}")


def run(host_a: str, host_b: str, seller_min: int, buyer_max: int, say=print) -> dict:
    sides = []
    try:
        for host, name, role, limit in ((host_a, "alice", "seller", seller_min),
                                        (host_b, "bob", "buyer", buyer_max)):
            sides.append(Side(host, name))
            sides[-1].card = sides[-1].call("init", owner=name, role=role, limit=limit)
            say(f"{name} ({role}) on {host}: root key {sides[-1].card['root'][:16]}")
        a, b = sides
        grants = {s.name: s.call("grant", peer=other.card)["grant"]
                  for s, other in ((a, b), (b, a))}
        record = {"type": "commitment-record/0.1", "grants": grants, "messages": [], "heads": {}}

        turn = 0
        while not (record["messages"] and record["messages"][-1]["action"] == "accept"):
            side = sides[turn % 2]
            reply = side.call("turn", record=record)
            record = reply["record"]
            for line in reply["log"]:
                say(f"  {side.name}: {line}")
            if reply.get("walk"):
                break
            turn += 1
        for s in sides:
            record = s.call("close", record=record)["record"]

        def both(rec):
            results = []
            for s in sides:
                status, pair = s.call("judge", record=rec)["result"]
                results.append((status, tuple(pair) if pair else None))
            return results

        mine = both(record)
        for s, (status, _) in zip(sides, mine):
            say(f"{s.name} verifies the record: {status}")
        report = {"outcome": outcome(*mine), "record": record}
        say(f"outcome: {report['outcome']}")

        if report["outcome"] == "success":  # tampering with a failed record proves nothing
            forged = copy.deepcopy(record)
            forged["messages"][-1]["terms"]["amount"] += 1
            replayed = copy.deepcopy(record)
            replayed["messages"].append(replayed["messages"][-1])
            for label, bad in (("price changed by the relay", forged),
                               ("last message replayed", replayed)):
                report[label] = [status for status, _ in both(bad)]
                say(f"{label}: {' / '.join(report[label])}")
        return report
    finally:
        for s in sides:
            try:
                s.cleanup()
            except (Exception, SystemExit) as e:  # one host failing must not leave keys on the other
                say(f"cleanup failed on {s.host}, remove {s.dir}: {e}")


def main():
    if sys.argv[1:2] == ["--agent"]:
        state, command = sys.argv[2:4]
        print(json.dumps(agent(Path(state), command, json.load(sys.stdin))))
        return
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("host_a", help="seller: ssh host or 'local'")
    p.add_argument("host_b", help="buyer: ssh host or 'local'")
    p.add_argument("--seller-min", type=int, default=700)
    p.add_argument("--buyer-max", type=int, default=800)
    p.add_argument("--record", help="write the signed record to this file")
    args = p.parse_args()
    report = run(args.host_a, args.host_b, args.seller_min, args.buyer_max)
    if args.record:
        Path(args.record).write_text(json.dumps(report["record"], indent=1))


if __name__ == "__main__":
    main()

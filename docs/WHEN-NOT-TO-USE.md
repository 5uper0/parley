# When a masked answer is not enough

Parley shares only a masked verdict per option: acceptable or not, a soft score, and a reason that never names the crossed constraint. That is enough for some decisions and not for others. The first three cases were named to us by Joyjit Roy, who agreed to be cited. His paper with Samaresh Kumar Singh, "Device-Native Autonomous Agents for Privacy-Preserving Negotiations" (SoutheastCon 2026, doi 10.1109/SoutheastCon63549.2026.11476181), takes the on-device approach. Each claim below points at the file that backs it.

## 1. A third party must confirm that nobody crossed a line

Each owner can replay their own private sheet against the record (`verify_non_betrayal`) and learn that their own red lines held. An auditor or regulator cannot do that for every party without seeing every sheet. `scripts/verify-receipt.py` re-checks the hash, the max-min outcome and the acceptances from the receipt alone, and it prints that it does not prove that nobody's red line was crossed. Signed verdicts bind a key to a verdict, not a red-line proof to an outsider; see [SECURITY.md](../SECURITY.md). If your decision needs an outsider to verify compliance, Parley today is the wrong tool.

## 2. Repeated rounds leak ranges

The scores in the record are visible to every participant, and the README says they show some of each person's range. In the O8 simulation, one run with a 500-option cap pinned a hidden numeric red line `cost <= T` to within 1% of the range in 100% of 2,000 trials, and plain bisection needed 6 runs. The simulation assumes the prober chooses option values freely; see [the results](dogfood-08/o7-o8-simulation-results-2026-10-25.md) for method and limits. If the same parties negotiate many times over many options, do not treat the masked answer as private.

## 3. A party can shade its scores

Max-min protects the least-happy party only for the scores that were reported. In the O7 simulation with three parties, a liar that gives 1.0 to its favourite and 0 to every other option gained in 34.7% of draws, and the honest parties' mean true utility fell. The model uses independent random utilities and one liar, so it shows that shading can work, not how often real owners do it. An ordinal-score mitigation is simulated in [O7b](dogfood-08/o7b-mitigation-results-2026-10-25.md) and is not built.

## Where it fits

A one-off, low-stakes decision between parties who trust each other, where a deadlock should stay honest and no outsider needs to audit the result. Joyjit Roy made the same point.

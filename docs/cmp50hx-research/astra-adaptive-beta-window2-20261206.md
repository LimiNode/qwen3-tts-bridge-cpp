# Adaptive global LoRA strength — window 2 (2026-12-06)

The fresh CMP 50HX window completed normally in 1,428.5 seconds. CUDA preflight passed, the Base trajectory was reproduced before intervention, and the final Base trajectory plus all resident Base/non-target identities matched after restoration. Minimum observed Windows commit headroom was 63.05 GiB; peak GPU allocation was approximately 10.02 GiB and runner RSS 4.76 GiB.

## Mechanical screen

The screen completed 40 rows:

- β=.35: clear;
- β=.40: clear;
- β=.45: clear;
- β=.50: suspect because Да. seed 64 again produced a four-frame EOS history;
- β=.49: clear.

This is a mechanical screen only. The .50 warning matches the historical short-output risk but is not a speech verdict.

## Development comparison

The eight development phrases completed at β=.35 and β=.49 (16 rows total).
The blinded packet is:

.tmp/base-acceptance/astra-adaptive-beta-cmp50hx-20261206/run-002/listening-quality/

It contains the reference and eight randomized phrase pairs. The beta mapping
was kept in the adjacent ignored key for listening. The user reported no
issues on 6/8 .49 tracks versus 3/8 .35 tracks. Both strengths had issues;
the exact notes and WAV hashes are in the canonical receipt. Continue with
the [interior quality protocol](astra-adaptive-beta-quality-20261211.md), not
another upper-bound sweep.

The run is research-only. No held-out tuning, training, checkpoint export, production change or R1 promotion was performed. See the canonical receipt at docs/reports/astra-adaptive-beta-cmp50hx-20261206-run-002.json.


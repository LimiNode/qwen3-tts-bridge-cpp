# Quality near-anchor window — β=.36/.37/.38 (2026-12-19)

The approved CMP 50HX window completed normally in 1,035.562 s including
CUDA preflight. The frozen near-anchor stage ran all three planned strengths
against the exact archived β=.35 and β=.49 controls. No supervisor guard
fired.

## Mechanical result

- β=.36: 8/8 quality cases completed, all `clear`;
- β=.37: 8/8 quality cases completed, all `clear`;
- β=.38: 8/8 quality cases completed, all `clear`;
- archived β=.35/.49 controls: reused without regeneration;
- total journal: 40 rows, with no mechanical flags;
- minimum Windows commit headroom: 51.21 GiB;
- peak GPU allocation: approximately 9.43 GiB;
- peak runner RSS: approximately 4.77 GiB.

The Base trajectory qualified before the campaign and after restoration.
The final state had zero selected LoRA targets, 196 exact Base targets and
284 exact non-target tensors. This is a same-process restoration check, not a
restart qualification.

## Blind listening packet

The local packet is:

`.tmp/base-acceptance/astra-adaptive-beta-quality-cmp50hx-20261211/run-002/listening-quality/`

It contains the reference and eight groups of five randomized, unprocessed
WAVs. Each group contains the unchanged .35/.49 controls and one recording
for each new strength. The coefficient mapping is kept in the adjacent local
key. All 41 WAVs are bound by SHA-256 in the canonical receipt. Human
listening is pending; no quality ranking is inferred from EOS, frame count or
mechanical status.

The near-anchor stage is research-only. No training, held-out use, checkpoint
export, production change or R1 promotion was performed. R1 remains **NO-GO**.

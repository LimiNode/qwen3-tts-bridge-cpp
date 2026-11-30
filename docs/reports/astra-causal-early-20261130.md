# Controlled early-layer EOS investigation, 2026-11-30

Status: prepared, not yet executed. Research only; R1 remains NO-GO.
Follows the qualified [stage-1 campaign](astra-causal-stage1-20261130.md).
The user authorized a separate <=30-minute CMP 50HX window after preparation.

The [frozen plan](../cmp50hx-research/astra-causal-early-plan-20261130.json)
reuses full RU histories (three frames for «Нет.», two for «Ладно.»), exact
LF-containing reference text and source-bound model identities. It schedules
162 interventions: 120 early/site controls, 36 timing controls at layer5 output,
six late-Base-history controls. Each has donor/self/norm-matched variants in
both directions. Layer0 input is a zero-delta negative control. No adaptive
target selection or weight correction is performed in this window.

Prefill/decode/terminal describe call timing, not independent cache mediation.
Post-layer residual patches do not change same-layer K/V already calculated;
they can change downstream caches. Decode-only patches can affect later calls.
The terminal-call-only contrast helps distinguish these scopes but does not
by itself identify a mechanism. One random direction is exploratory, not a
statistical null distribution.

The runner reuses the original stage-1 generation and observation path. It
rehashes saved artifacts, verifies cold Base and full RU own-history evidence,
saves full donor tensors, checks self controls, and reserves time for a final
restored Base. A soft deadline stops new interventions at 1620 seconds; the
supervisor's single 1800-second hard deadline remains authoritative. An
interrupted matrix is partial, not completed.

CPU preparation: 47 focused causal/replay/intervention/audit tests passed;
Ruff and targeted Pyright passed. Optional fixtures skip without Torch/NumPy.
No global environment reinstall, production edits or checkpoint writes.

## Existing free-control listening packet

Local folder: `E:/_repoz/qwen3-tts-bridge-cpp/.tmp/listening-astra-controls-20261130`.
It contains 00 reference; 01–03 Base/RU/CF «Нет.»; 04–06 Base/RU/CF «Ладно.».
All WAVs are byte-exact copies of the previous campaign, with source/output
SHA-256 in `manifest.json`; no processing or regeneration. Human verdicts
remain `not_assessed`. These are original-state controls, not corrected speech.

The prior PR #339 HEAD `a3de50d9d3c441b80683f4f26d9f5577c11f22d4` completed
8/8 CI jobs successfully. This does not transfer to subsequent commits.

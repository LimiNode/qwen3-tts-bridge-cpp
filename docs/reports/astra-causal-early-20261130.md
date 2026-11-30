# Controlled early-layer EOS investigation, 2026-11-30

Status: **completed successfully**. Research only; R1 remains NO-GO.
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

The runner reused the original stage-1 generation and observation path. It
rehashes saved artifacts, verifies cold Base and full RU own-history evidence,
saves full donor tensors, checks self controls, and reserves time for a final
restored Base. A soft deadline stops new interventions at 1620 seconds; the
supervisor's single 1800-second hard deadline remains authoritative. An
interrupted matrix is partial, not completed.

CPU preparation: 47 focused causal/replay/intervention/audit tests passed;
Ruff and targeted Pyright passed. The post-run saved-artifact audit passed:
162 distinct interventions, 62 exact self/negative controls, 12 unchanged
preterminal prefixes and eight exact layer5-output/layer6-input boundary pairs.
No global environment reinstall, production edits or checkpoint writes.

Post-publication checks: 50 focused causal/replay/intervention/audit CPU tests
passed in the locked research interpreter. Targeted Ruff (existing development
venv) and Pyright passed; all five canonical receipt schemas validate. The new
receipt's seven local payload hashes validate against the primary checkout's
artifact root, not the research worktree's separate `.tmp`. Independent review
matched all 162 published rows to the raw campaign and checked the resource
limits. These checks do not assess speech quality.

## Result

The supervisor interval was **09:33:01.891096–09:51:43.360096 UTC**,
1121.469 seconds. Both jobs returned zero; no resource guard stopped the run.
Peak VRAM was 5.67 GiB, peak process-tree RSS 4.82 GiB, and minimum sampled
Windows commit headroom 51.20 GiB. The final Base trajectory after all edits
matched the initial trajectory exactly; the GPU is idle. The canonical receipt
is [astra-causal-early-cmp50hx-20261130.json](astra-causal-early-cmp50hx-20261130.json).

The complete 162-row compact matrix, including self, donor and random controls,
is in [compact measurements](astra-causal-early-measurements-20261130.json).
The raw campaign remains local under
`.tmp/base-acceptance/astra-causal-early-cmp50hx-20261130/`.

### Fixed-history residual swaps

The complete RU histories were replayed without regeneration: «Нет.» has three
frames and «Ладно.» two. Raw P(EOS) at the final forced decision changed as
follows when all positions of the named residual output were replaced:

| Direction / case | Layer 0 | Layer 1 | Layer 2 | Layer 3 | Layer 4 | Layer 5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Base → RU, «Нет.» | 0.967 | 0.0147 | 0.00094 | 7.1e-5 | 3.9e-5 | 1.4e-5 |
| Base → RU, «Ладно.» | 0.960 | 0.288 | 0.0140 | 0.00159 | 0.00191 | 0.00118 |
| RU → Base, «Нет.» | 0.0205 | 0.665 | 0.616 | 0.463 | 0.568 | 0.599 |
| RU → Base, «Ладно.» | 0.0264 | 0.907 | 0.929 | 0.922 | 0.877 | 0.859 |

The corresponding self controls are exact. Most random controls stay near the
recipient state, but they are exploratory rather than a null distribution: one
Base → RU «Нет.» layer-2 random control changed raw P(EOS) from 0.999683 to
0.647388 (margin change −7.5), so it must not be omitted from interpretation.
Only the layer0 residual **input** is a zero-delta negative control; the layer0
output values in the table do change. Layers 1–5 show a strong bidirectional
*transported fixed-history effect* within these two frozen cases; an all-position
swap does not identify the layer where the signal was created. No posthoc layer
selection or correction was made.

### Layer-6 component controls

The complete matrix includes same-site self/donor/random tests at layer-6
residual input, Attention output and MLP output. For Base → RU, input replacement
gives raw P(EOS) 0.0000144 / 0.001184 («Нет.» / «Ладно.»), compared with
0.999717 / 0.997679 for Attention and 0.957096 / 0.979607 for MLP. In reverse,
the input gives 0.598535 / 0.858509, Attention 0.00000270 / 0.00000338 and
MLP 0.001162 / 0.007626. Input replacement has the larger bidirectional effect
in these cases. This is consistent with inherited pre-layer-6 residual state,
not proof that Attention is uninvolved or that the input is the sole mechanism;
branch-output swaps remain interaction-sensitive counterfactuals.

### Timing slices at layer 5

For Base → RU, raw P(EOS) after «Нет.» was 0.993 with only prefill replaced,
0.119 with decode calls replaced, and 0.406 with only the terminal call
replaced. For «Ладно.» the values were 0.996, 0.477 and 0.545. The reverse
direction also changed the score, with terminal-only Base values 0.0115 and
0.00642. All tested timing scopes changed the logits, consistent with a
distributed, path-dependent influence rather than a single-terminal-only
explanation. The scopes are not additive or independent cache measurements:
decode and residual patches can affect downstream cached state, terminal-only is
a subset of the decode calls, and same-layer K/V already computed before a
post-layer patch is unchanged.

### Late natural-EOS control

On the full 11-frame Base «Нет.» history, Base → RU layer5 replacement changed
raw P(EOS) 0.0716 → 0.187; RU → Base changed 0.0436 → 0.0360. This single
stochastic endpoint is not a termination-frequency qualification and does not
prove that a corrected free model would terminate naturally.

## What this does and does not establish

The result supports a transported, history-dependent early residual-state effect
upstream of the previous layer-6 observation. It does not identify an EOS neuron, head,
LoRA direction or corrective weight edit. One random direction per condition is
exploratory, not a statistical null distribution. New intervention WAVs remain
`not_assessed`; the stage1 free-control packet has separate audibility observations.

Next, if pursued under a new plan, use selective targets only after a frozen
criterion across both cases and directions, then test free generation, natural
EOS frequency, RU/EN listening, stress/prosody and the untouched held-out set.
Do not convert these fixed-history logits directly into a production model.

## Existing free-control listening packet

Local folder: `E:/_repoz/qwen3-tts-bridge-cpp/.tmp/listening-astra-controls-20261130`.
It contains 00 reference; 01–03 Base/RU/CF «Нет.»; 04–06 Base/RU/CF «Ладно.».
All WAVs are byte-exact copies of the previous campaign, with source/output
SHA-256 in `manifest.json`; no processing or regeneration. The latest user report
confirms audible sound in 00 reference, 01 Base «Нет.» and 04 Base «Ладно.»;
02/03 (RU-stress/CF «Нет.») and 05/06 (RU-stress/CF «Ладно.») were silent to
the listener. The first report marked 01 silent; the user confirmed both reports
concern the same folder. Base word completeness, intelligibility, voice identity
and final tails were not separately assessed. Exact hashes and both observations
are retained in [the per-file record](astra-controls-listening-20261130.json).
These are original stage1 source WAVs, not corrected speech or this campaign's
intervention WAVs. Their scoped audibility failure belongs to the stage1 receipt;
the early-layer intervention listening remains unassessed and its mechanical
causal audit remains passed.

The prior PR #339 HEAD `a3de50d9d3c441b80683f4f26d9f5577c11f22d4` completed
8/8 CI jobs successfully. This does not transfer to subsequent commits.

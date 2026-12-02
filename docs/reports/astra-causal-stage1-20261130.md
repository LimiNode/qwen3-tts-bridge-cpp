# Causal investigation: stage 1, 2026-11-30

Status: **trained-model qualification and first bounded causal campaign complete**.
The experiment narrows the mechanism to a weight-state / generated-history
interaction with a strong bidirectional residual-stream effect. It does not
establish a corrective model, a particular EOS neuron, or global ASTRA-READY.
R1 remains NO-GO; production pins, ABI, QTB and frozen packages are unchanged.

Branch `research/astra-causal-lab` starts from preparation PR #338 at exact
`6a000575d17316f9b45a9195617ace28925dfc32`. Its eight exact-head CI jobs were
independently observed completed successfully on 2026-11-30. That CI verdict
does not apply to this new branch.

## Evidence established without a new model run

The [canonical receipt](astra-causal-stage1-cmp50hx-20261130.json) binds the
CPU preflights and completed CUDA runs. All 480 tensors in each sharded model
were hashed and compared with its exact source checkpoint during the CPU
identity preflight, without a monolithic memory map or resident model load.
The later trained-model runs reuse the validated shards.

| Property | Base / RU-stress / CF result |
| --- | --- |
| Tensor names and shapes | Same 480 tensors |
| Modified tensors relative to Base | 0 / 196 / 196 |
| Unchanged non-target tensors | All 284, byte-identical |
| codec_head | Same BF16 `[3072, 2048]` matrix |
| Predictor, speaker encoder, final RMSNorm | Byte-identical |
| Tokenizer/config/codec auxiliary files | Bound to exact official Base |

The codec-head raw tensor hash is
`c1e1f9334656eb68bbad7042ad181e2dde84f07cded62042e5be5624063e282b`.
EOS is configuration token 2150. Unchanged head weights rule out a *direct*
edit of the EOS output row as the difference between these checkpoints.
They do **not** establish which upstream activation causes early termination.
Predictor weights being unchanged does not imply identical Predictor outputs:
its Talker conditioning can change.

The first CPU preflight failed for a concrete provenance mismatch: the CF
weight-only source directory lacks `speech_tokenizer/`. Its prepared sharded
directory uses official Base hardlinks, as already documented in the source-lab
receipt's 2026-11-29 correction. The second preflight explicitly validates
weights against CF and all auxiliaries against Base. Both receipts remain;
no files were deleted, copied, or edited in any model directory.

The working interpreter remains
`E:/_repoz/qwen3-tts-bridge-cpp/.tmp/source-lab-20261129/venv/Scripts/python.exe`.
The CPU probe verified the locked versions and Qwen/Transformers source hashes.
The subsequent isolated CUDA probe passed a real tensor operation on CMP 50HX,
SM75, with BF16 emulation (not native BF16). No reinstall or package change was
needed. The runtime receipt records executable/prefix, module origins, locked
versions and source hashes; it is not a full installed-file audit.

## Descriptive weight-space evidence

[Compact layer inventory](astra-causal-weight-inventory-20261130.json) summarizes
the existing factor inventory, whose source hash is included. No new SVD or
GPU inference was performed. Each of 28 layers has seven targets:
`self_attn.{q,k,v,o}_proj` and `mlp.{gate,up,down}_proj`, rank 16, alpha 32.

Layer Frobenius summaries are `sqrt(sum(matrix_norm**2))`. The leading-direction
energy summary is `sum(sigma_1**2) / sum(all_sigma**2)` across the seven matrices,
not a single shared singular direction. It ranges approximately 0.436–0.713.
Numbers inherit the precision of the original inventory, including BF16-cast
norm summaries. These values motivate low-rank tests **after** localization;
they are not causal rankings and are not used to select a corrective layer.

## Corrections and CPU qualification

* Forced replay now observes N+1 Talker decisions for N materialized frames,
  validates all 16 actual codebooks, and captures the real next-decision logits.
* Raw logits, normal effective sampler scores, and forced selection are separate.
  Selection forcing runs after ordinary masks/warpers. Its final EOS is an
  artificial prefix boundary, never a natural-EOS observation.
* Selective target/layer strengths now apply actual factors through the existing
  in-memory merger, preserving FP32 multiplication and BF16 rounding. Scoped
  use restores Base, including on application/body exceptions.
* The resource supervisor checks commit **headroom** and other limits before
  every launch as well as during execution. Measurement errors fail closed.
* A tiny random CPU Talker using the real pinned Qwen code replays its own
  history with exact raw/effective logits and restores the repeated baseline.
  This exercises the source seam, not trained weights, CUDA or speech quality.

Before GPU work, 73 focused tests ran: 72 passed, one skipped because Windows
symlink creation was unavailable. The later saved-history audit has separate
CPU tests for changed codes/scores/input evidence, empty evidence and dtype
mismatches. Ruff and targeted Pyright passed. Model-free CI skips optional
PyTorch/NumPy fixtures explicitly. No C++ code changed; no local C++ rebuild
was needed. The research venv was not modified or reinstalled.

Final focused rerun: **78 tests, 77 passed, one Windows symlink skip**. The
five audit tests also skip cleanly under `python -I -S` without NumPy. The strict
audit rechecked all four real own-prefix pairs successfully. Repository-wide
Pyright reports zero errors and two existing fixture parameter-name warnings
in `test_lora_beta_pilot.py`; changed audit code has zero errors/warnings.

## Executed experiment and qualification

The [frozen discovery plan](../cmp50hx-research/astra-causal-stage1-plan-20261130.json)
was committed and pushed before any new generation. The
[new held-out corpus](../cmp50hx-research/astra-heldout-v1-20261130.json) has 10
texts × 3 new seeds and remains unexecuted. The earlier beta035 corpus is now
known discovery evidence: 30/36 normal, six phonetic/stress/prosody observations,
no reported silence/truncation; no earlier verdict transfers to new artifacts.

`scripts/run-qwen-causal-stage1.py` uses the unchanged Qwen generation path:

1. Validate exact inputs, resident Base and beta1 serialized target equivalence.
2. Compare pristine PCM, observer OFF/ON, own complete-history replay, no-op
   weight edit, and baseline after restore. Compare nonempty codes, PCM, raw
   logits, normal effective scores where available, conditioning, positions,
   attention masks and empty initial cache.
3. Only if qualification passes, collect four coarse layers (6/13/20/27) across
   Base/beta035/RU-stress/CF on three discovery texts, using the same first two
   complete Base frames. Apply actual final norm/head; assert exact final logits.
4. Patch residuals Base→RU-stress and RU-stress→Base, with self and seeded
   per-position norm-matched controls. All positions are patched, including
   prefill; these are whole-layer interventions, not isolated single neurons.
5. Repeat late-history controls using the complete Base short-answer history,
   then verify the free Base baseline again after all restorations.

All five steps completed. The trained-model qualification case was «Нет.»
seed64: **11 complete frames, 12 Talker decisions, 11 Predictor calls**.
The actual 11×16 codes, 12×3072 raw logits, normal effective scores and decoder
input hashes match on their applicable comparisons; pristine PCM also matches.
Own-history replay, no-op editing and the final restored baseline are exact.
Final RMSNorm/head reconstruction passed all 36 screen decisions. The β=1
in-memory merge matches all 196 serialized RU-stress target tensors exactly.
This qualifies these exercised seams, not every possible mechanistic operation.

The [stage-1 measurements](astra-causal-stage1-measurements-20261130.json) retain
all 24 directed coarse contrasts, controls, late-history results and identities.
The [layer diagnostics](astra-causal-layer-diagnostics-20261130.json) retain
prefill / after-frame-1 / after-frame-2 values for all four sampled layers in
all 12 state/case combinations, linked to exact local trace hashes.

### Conditioning boundary

Current reference text has **171 characters, including a terminal LF**; the
historical source-lab text had 170 without that LF. The remaining text and
reference WAV are identical. Qwen embeds this text verbatim. Both current runs
use the same frozen LF-containing text, so their internal comparisons are
matched. They are **not exact historical reproductions**. The LF is a plausible
contributor to trajectory differences; no isolated LF A/B was run to establish
its causal contribution. Do not silently trim it in a reproduction.

Free Base now gives 11 frames for «Нет.», 12 for «Ладно.» and **88**, not the
historical 92, for the MGU sentence. Free RU/CF short results are below. No
speech-quality verdict is inferred from these counts.

## Results: output head, history and cumulative hidden state

### 1. Coarse comparison on the same healthy Base history

After the first two Base frames, full RU-stress gives raw P(EOS) about
0.00127–0.00649 across the three texts; CF gives 0.00118–0.00925. These are
large increases relative to Base, but not near-certain EOS. β=.35 keeps EOS
outside the effective top-k distribution on these histories.

For «Ладно.», residual-output Logit Lens margins after the second Base frame:

| Weights | Layer 6 | Layer 13 | Layer 20 | Layer 27 / actual head |
| --- | ---: | ---: | ---: | ---: |
| Base | -10.6875 | -8.3750 | -15.0000 | -20.1582 |
| β=.35 | -10.7813 | -8.6406 | -13.8594 | -15.4688 |
| RU-stress | -10.6016 | -8.1406 | -9.9063 | -4.0625 |
| CF | -10.8750 | -8.9063 | -8.3281 | -4.1250 |

Intermediate Logit Lens is approximate: a signal can be transported before it
becomes directly readable by the final head. These numbers alone do not locate
its source or prove that late-layer weight changes cause it.

### 2. Bidirectional interventions, not just correlations

There were **72** coarse interventions: 24 donor, 24 self, 24 seeded
per-position norm-matched controls across three inputs, four layers and two
directions. All 24 self patches preserve the full raw logits exactly.
Layer-6 residual-output effects on the next EOS-minus-best-continuation margin:

| Case | Base→RU change | Random control | RU→Base change | Random control |
| --- | ---: | ---: | ---: | ---: |
| «Нет.» seed64 | -5.9688 | +0.1875 | +11.8203 | -0.3574 |
| «Ладно.» seed2027 | -7.5781 | -0.0625 | +13.5332 | -0.3613 |
| MGU seed64 | -4.8750 | +0.0313 | +11.3252 | -0.3584 |

This establishes a directed causal effect of the transplanted cumulative
state on these fixed-history logits, distinct from the sampled random controls.
All positions, including prefill, were patched. Layer 6 carries the output of
layers 0–6; it is **not identified as the creation site**. Layer-27 replacement
before the unchanged norm/head is an expected positive control.

### 3. Generated history strongly changes the result

The [follow-up plan](../cmp50hx-research/astra-history-followup-plan-20261130.json)
was frozen and pushed before its execution, within the remaining original
window. It added four free RU/CF runs, **24 matched history-by-weight cells**,
and **12 component patches**. Restarted Base exactly matched stage 1; final
restoration and repeated Base again matched. The NumPy-only posthoc audit
independently verifies all four own-prefix pairs, including all 16 codebooks,
raw/effective scores, normalized hidden bytes and decoder inputs. Full-decode
PCM is deliberately not compared with prefix-decode PCM.

Raw P(EOS) after two complete frames of «Ладно.» (seed2027):

| Evaluated weights | Base history | RU-stress history | CF history |
| --- | ---: | ---: | ---: |
| Base | 1.59e-9 | 4.28e-6 | 3.38e-7 |
| β=.35 | 1.66e-7 | **0.682530** | 0.008198 |
| RU-stress | 0.006490 | **0.996885** | **0.978402** |
| CF | 0.009249 | **0.9999994** | **0.999890** |

Thus, near-certain early EOS is not a fixed property of the output row or of
the first two audio frames irrespective of weights. The observed effect
depends strongly on **both** weights and generated history. β=.35's positive
free-speech listening results do not imply robustness to a forced failing-model
prefix. Such a prefix is counterfactual for β=.35, not a newly observed natural
β=.35 failure.

| Free model / case | Complete frames before EOS | Raw P(EOS) at actual final decision |
| --- | ---: | ---: |
| RU-stress / «Нет.» | 3 | 0.999683 |
| RU-stress / «Ладно.» | 2 | 0.996885 |
| CF / «Нет.» | 3 | 0.763444 |
| CF / «Ладно.» | 2 | 0.999890 |

For «Нет.», own-model P(EOS) at the **two-frame prefix** is only 0.048247 (RU)
or 0.027759 (CF); that prefix is not the three-frame terminal position. CF on
RU history already gives 0.962599 after two frames. Duration is not a listening
verdict. Subsequent [audibility observations](astra-controls-listening-20261130.json)
cover six exact free-control WAVs copied to `.tmp/listening-astra-controls-20261130`:
the latest user report hears sound in 00 reference and 01/04 Base, and silence in
02/03/05/06 RU-stress/CF. The initial report marked 01 silent; the user confirmed
both reports concern the same folder. The record preserves both reports and
byte-verified source/copy hashes. Base intelligibility, whole words, voice and
final tails were not separately assessed. Other campaign WAVs remain unassessed.

### 4. Exploratory separation of layer-6 components

On the RU-generated «Ладно.» history, the unpatched RU probability is 0.996885.
Replacing its **input to layer 6** with Base's corresponding state reduces it
to 0.001184; replacing only Attention output gives 0.997679, and only MLP output
gives 0.979607. In reverse, RU input into Base raises it from 4.28e-6 to
0.858509; Attention alone gives 3.38e-6, MLP alone 0.007626.

The input intervention changes the EOS margin by -12.4375 / +13.1875 in the
two directions. «Нет.» shows the same relative ordering, with input changes
-4.8750 / +12.1914. This supports an inherited pre-layer-6 signal rather than
a sufficient isolated layer-6 Attention/MLP contribution. It does **not** exclude
layer 6's involvement. This follow-up has no same-site self/random controls;
the residual-output controls do not transfer. Component localization is
therefore exploratory and must be controlled before selecting weights.

### 5. Natural-EOS contrast and negative boundaries

The late control used the full 11-frame Base «Нет.» history. Raw P(EOS) is
0.043624 for Base and 0.071577 for RU; effective probabilities are 0.035973 and
0.070166. Base→RU layer-6 residual replacement **raises** late probability to
0.191040 (effective 0.203767), while lowering it early. This is inconsistent
with a uniformly EOS-suppressing effect in these tested contexts.

It does not prove correct natural termination in free corrected speech. This
is one stochastic endpoint, and forcing it into RU does not show that RU would
naturally reach it. No corrective weights, free corrective generation, stress
or prosody separation, neuron/head localization, low-rank direction correction,
corrective-model listening, held-out qualification or Q8 conversion were completed. No model
was published or original checkpoint modified.

## Decision and next discriminating experiment

The immediate target is early computation / codec-history feedback, not a
directly modified EOS head and not an already isolated layer-6 neuron. Under a
new frozen plan and **new GPU authorization**, inspect layers 0–5 on both Base
and RU histories, include same-site self and norm-matched controls, and use the
complete three-frame «Нет.» history when measuring its terminal decision.
Separate prefill from decode-position interventions to test whether the
effect is carried through cached prompt state, current token state, or both.

Only after such controls support localization should selected LoRA targets or
low-rank directions be edited. Any candidate must preserve natural EOS in free
generation and pass new RU/EN listening, stress/prosody and the untouched frozen
held-out corpus. No broad global β sweep is justified by this campaign.

The scientific distinction is durable: an unchanged output head does not mean
unchanged EOS; a good free β=.35 sample does not mean all prefixes are safe;
and a large patching effect identifies causal information flow, not necessarily
the layer that originally produced it.

## Commands and bounds

From this worktree, with the exact interpreter above:

```powershell
$ResearchPython = 'E:/_repoz/qwen3-tts-bridge-cpp/.tmp/source-lab-20261129/venv/Scripts/python.exe'
& $ResearchPython -E -s -m unittest tests.python.test_research_qwen_causal tests.python.test_research_qwen_replay tests.python.test_research_qwen_interventions tests.python.test_lora_beta_pilot tests.python.test_run_source_lab_window tests.python.test_source_lab_identity
& $ResearchPython -E -s scripts/run-qwen-causal-stage1.py --help
& $ResearchPython -E -s scripts/run-qwen-causal-history.py --help
python scripts/validate-acceptance-receipts.py
```

The completed machine-local plans bind `--output` beneath the supervisor's
output directory. Historical commands below document the run; do **not** rerun
them without fresh authorization or reuse/overwrite their output directories:

```powershell
& $ResearchPython -E -s scripts/run-source-lab-window.py --plan E:/_repoz/qwen3-tts-bridge-cpp/.tmp/base-acceptance/astra-causal-stage1-cmp50hx-20261130/window-plan-001.json --seconds 1800
& $ResearchPython -E -s scripts/run-source-lab-window.py --plan E:/_repoz/qwen3-tts-bridge-cpp/.tmp/base-acceptance/astra-causal-stage1-cmp50hx-20261130/window-plan-followup-001.json --seconds 693
```

One shared deadline includes all jobs; failures do not reset the budget.
CMP 50HX only, one resident model process, ≤18 GiB VRAM, ≤1 GiB output,
≥2 GiB free disk, ≥8 GiB commit headroom. Fail on qualification mismatch or
resource limits. Do not reinterpret an interrupted screen as complete.

Actual interval: **06:58:59.577880–07:23:52.036560 UTC**, including the gap
between processes: **1492.459 s (24m52.459s)** of the original 1800 s. Both
controllers completed without resource stop or measurement failure. Peak
measured VRAM was 6.98 GiB, process RSS 4.86 GiB; minimum sampled Windows commit
headroom was 50.49 GiB. Combined artifacts at completion: 71,391,209 bytes
(68.08 MiB). No research model process remained; CMP reported 11 MiB and 0%
utilization. The free-disk guard reported no breach; its historical minimum
was not recorded. Postflight free space was 31.45 GiB.

Raw evidence remains under the canonical receipt's `.tmp/base-acceptance/`
root. Compact metrics and hashes are committed; WAV/PCM/activation payloads
are local only. The receipt also binds `artifact-manifest-001.json`, a postflight
SHA-256 inventory of all 786 pre-existing campaign files (71,391,209 bytes);
the manifest excludes itself. No earlier failure or payload was deleted.
[History measurements](astra-causal-history-measurements-20261130.json)
include the complete 24-cell matrix and 12 component outcomes. The independent
CPU audit can be rerun with `scripts/audit-qwen-causal-history.py --campaign
<root>/run-002/campaign --output <new-path>.json`; it refuses overwrite.

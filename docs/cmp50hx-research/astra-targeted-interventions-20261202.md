# Materialized projection interventions: first bounded causal comparison

Status: executed frozen protocol. The separately authorized window completed
in1352.687s including CUDA preflight; see the
[canonical result](../reports/astra-targeted-interventions-cmp50hx-20261202.md).
All six states/52 trajectories completed. Subsequent human listening failed:
no usable short replies; development pronunciation/stress pass but group
reference-voice fidelity fails. The linked canonical result owns current status.
The user-authorized30-minute CMP window is completed and not reusable.
Research only, R1 NO-GO. Production pins, ABI, QTB, frozen R1 and original
checkpoints remain unchanged. No model export, D independent seeds or held-out.

The [frozen plan](astra-targeted-interventions-plan-20261202.json) binds the
qualified gradient measurements and original sampler, reference with terminal
LF, source checkpoints and complete histories. Signed local sensitivities
motivate L1 `self_attn.o_proj.weight` and L1 `mlp.gate_proj.weight`; they do not
prove either projection necessary/sufficient for normal speech. The MLP
comparison is retained despite the original Attention-priority hypothesis.

## Six preregistered states at a full RU-stress anchor

1. Unchanged: exact self-replacement of L1 Attention O; require equality with
   saved RU short controls. This exercises the real no-op edit path.
2. Attention: replace L1 O with exact original Base BF16 weights.
3. MLP: replace L1 gate with exact Base BF16 weights.
4. Pair: replace both selected tensors with Base.
5. Random matched pair: one fixed seed73021 alternative-layer draw, L0 O and
   L2 gate; same projection types/shapes/count as the selected pair. Remove
   their LoRA deltas. This is one constrained random control, not a population
   of random groups; its perturbation norms are measured, not assumed equal.
6. Norm-matched pair: fixed Gaussian directions on the selected L1 O/gate
   tensors (seeds73022/73023). Calibrate per-matrix **realized BF16** weight
   change norms to the removal-pair change, relative error at most3%. Record
   actual norms, scales, hashes and changed-element counts. No norm claim
   based only on FP32 noise before rounding.

All other resident tensors must match the full source-bound RU identity.
Edits use the existing bounded `ReversibleWeightEdit` replacement scope;
selected tensors restore at exit, then full RU and Base are verified. No
dynamic-gate derivative or interpolation is substituted for actual BF16 edits.
Maximum selected backup64 MiB. Norm controls use CPU-local generators without
changing global Torch/sampler RNG state.

## Frozen sequence and observations

First generate Base donor logits on all three complete16-codebook histories:
RU Ладно. (2 frames), RU Нет. (3), normal Base Ладно. (12). The latter must
reproduce the saved own-history trajectory exactly. Then for each state:

- Four free WAVs first: Нет. seed64, Ладно. seed2027, marked замок contrast
  seed65, and the original medium natural-ending sentence seed65.
- Three matched-history trajectories on the same complete histories, with
  exact equality of decoder conditioning signatures to the Base donor.
  Record raw EOS audio-log-odds and audio-only KL(Base||edited) at every
  decision, including prefill and full-history endpoint.
- A free Нет. repeat after the forced histories must reproduce its inputs,
  full codes, logits and PCM exactly; no stale KV state may transfer.

Totals:24 new free candidates,18 forced diagnostics,3 donor trajectories,
6 free repeats and the final exact historical Base repeat. Forced EOS at a
saved-history boundary is artificial, not natural completion. Human listening
applies to free candidates only, with no automatic quality pass. Codes may
diverge freely after prefill without proving a defect; compare distributions
only on identical inputs. Preserve raw scores/16 codebooks/PCM/WAV/trace files.
Stress contrast is a development check, not the separate nine-case accent
counterfactual waveform matrix, which is outside this window.

The existing qualified hybrid runner owns loading and inference. Its new
campaign branch calls a cohesive bounded intervention helper after the normal
empty hybrid schedule, then runs the existing final Base control. There is no
second Qwen loader, sampler, merger, checkpoint writer or public API.

## Limits, checks and interpretation

One model process on CMP UUID `GPU-40361931-6cb5-ac58-a059-5ba3e70986fb`,
18 GiB GPU,24 GiB RSS,1 GiB new results,2 GiB free disk and8 GiB Windows
commit headroom (`GetPerformanceInfo`). Soft admission limit1620s reserves
restoration time; the existing supervisor imposes one1800s deadline including
CUDA preflight. Use the existing locked source-lab Python3.11.9 interpreter,
torch2.10.0+cu128 and Transformers4.57.3. Never use global CPU-only Torch or
another GPU. On resource/error/timeout, preserve partial evidence and restore;
partial states cannot yield a completed verdict.

CPU checks exercise norm matching after rounding, deterministic/no-op edits,
out-of-scope tensor detection, paired metric input identity, sampler/service
token exclusions, complete toy orchestration, exceptions during an active
edit and partial-status rejection. They do not prove real-Qwen causality.

Interpret a reduction in forced-history EOS as a scoped metric effect, not a
speech repair. Compare it with random/norm controls and the normal ending.
Require the new free WAVs to be listened to before claiming intelligibility,
voice retention or stress preservation. No head/GQA/neuron/direction search
is started in this window. A projection-local result does not justify a
universal EOS cause or production promotion.

## Actual commands and source boundaries

The frozen JSON plan was published before execution at
`fa7dadccd30035a42233e5ae804d5fc0ddbf0cc5`, SHA-256
`9f2823d152587cd986975d6960d45d354815502b5f25108dd7f87b52529c04b2`.
The local supervisor plan preserves exact paths/commands and is bound by the
canonical receipt. Research interpreter:

```text
E:/_repoz/qwen3-tts-bridge-cpp/.tmp/source-lab-20261129/venv/Scripts/python.exe
```

Run from the `research/astra-causal-lab` worktree. These are historical commands,
not permission to run a second window:

```powershell
& $ResearchPython -E -s scripts/run-source-lab-window.py `
  --plan E:/_repoz/qwen3-tts-bridge-cpp/.tmp/base-acceptance/astra-targeted-interventions-cmp50hx-20261202/window-plan-001.json `
  --seconds 1800

& $ResearchPython -E -s scripts/audit-qwen-targeted-interventions.py `
  --campaign E:/_repoz/qwen3-tts-bridge-cpp/.tmp/base-acceptance/astra-targeted-interventions-cmp50hx-20261202/run-001/campaign `
  --output E:/_repoz/qwen3-tts-bridge-cpp/.tmp/base-acceptance/astra-targeted-interventions-cmp50hx-20261202/run-001/postflight-audit.json
```

The CPU auditor was refined after generation to verify recorded FP32 metrics
exactly and separately report independent FP64 probability drift. Its exact
source hash is bound in the postflight result. Frozen generator/helper/input
hashes still match the generation-time receipt. No model/GPU rerun was used.

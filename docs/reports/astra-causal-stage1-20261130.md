# Causal investigation: stage 1, 2026-11-30

Status: **CPU preflight complete; trained-model causal experiment not run**.
The new GPU campaign needs fresh user authorization. This is not completion of
the mechanistic investigation, an ASTRA-READY claim, or an EOS correction.
R1 remains NO-GO; production pins, ABI, QTB and frozen packages are unchanged.

Branch `research/astra-causal-lab` starts from preparation PR #338 at exact
`6a000575d17316f9b45a9195617ace28925dfc32`. Its eight exact-head CI jobs were
independently observed completed successfully on 2026-11-30. That CI verdict
does not apply to this new branch.

## Evidence established without a new model run

The [canonical receipt](astra-causal-stage1-cmp50hx-20261130.json) binds the
CPU runtime and checkpoint preflights. All 480 tensors in each sharded model
were hashed and compared with its exact source checkpoint. No monolithic
checkpoint was memory-mapped and no resident model was loaded.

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
It did not run a CUDA operation. A resource snapshot showed about 33 GiB free
disk and 84 GiB system commit headroom; these are transient, not launch permits.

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

Focused checks: 73 tests run, 72 passed, one skipped because Windows symlink
creation was unavailable. Ruff passed for worker, packaging, tests and changed
research scripts. Targeted Pyright passed. No C++ code changed; a local C++
build was not needed. The research venv was not modified or reinstalled.

## Prepared real-model experiment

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

Replacing the last residual before an unchanged norm/head is an expected
positive control, not evidence that layer 27 created the pathology. A late Base
history forced into RU-stress does not prove that RU-stress would naturally
reach or terminate at that history. Lower EOS margin alone is not speech success.

Next, conditional on actual coarse results: attention/MLP separation, beta035
donor controls, then narrowly targeted heads/neurons/directions or selective
LoRA edits. Free generation, new listening and held-out validation are required
before accepting any correction. Native Q8/BF16 qualification is a later stage.

## Commands and bounds

From this worktree, with the exact interpreter above:

```powershell
$ResearchPython = 'E:/_repoz/qwen3-tts-bridge-cpp/.tmp/source-lab-20261129/venv/Scripts/python.exe'
& $ResearchPython -E -s -m unittest tests.python.test_research_qwen_causal tests.python.test_research_qwen_replay tests.python.test_research_qwen_interventions tests.python.test_lora_beta_pilot tests.python.test_run_source_lab_window tests.python.test_source_lab_identity
& $ResearchPython -E -s scripts/run-qwen-causal-stage1.py --help
python scripts/validate-acceptance-receipts.py
```

The machine-local launch plan will bind `--output` beneath the supervisor's
output directory. Run the supervisor **only after fresh authorization**:

```powershell
& $ResearchPython -E -s scripts/run-source-lab-window.py --plan E:/_repoz/qwen3-tts-bridge-cpp/.tmp/base-acceptance/astra-causal-stage1-cmp50hx-20261130/window-plan-001.json --seconds 1800
```

One shared deadline includes all jobs; failures do not reset the budget.
CMP 50HX only, one resident model process, ≤18 GiB VRAM, ≤1 GiB output,
≥2 GiB free disk, ≥8 GiB commit headroom. Fail on qualification mismatch or
resource limits. Do not reinterpret an interrupted screen as complete.

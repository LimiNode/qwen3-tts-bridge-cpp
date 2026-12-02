# Attention localization and real-model gradient qualification

Status: first authorized window completed in 16m44.266s. Ten new D development
WAVs and real-Qwen gradient qualification completed. Subsequent human listening
failed the development quality gate: D has3 normal tracks,6 pronunciation
defects and1 vowel-duration concern; reused beta=.35 has8 normal and2 defects.
See the [per-file observations](../reports/astra-attention-localization-listening-20261202.json).
See the [executed report](../reports/astra-attention-localization-cmp50hx-20261202.md)
and its canonical receipt/full signed measurements. Twenty exploratory FD
checks passed; all six anchor/history cells and exact restored Base passed.
No causal speech correction is claimed. This protocol preserves the frozen
execution contract below; the completed authorization is not reusable.
The [frozen first-window plan](astra-attention-localization-plan-20261202.json)
is SHA-256 `7941985475c3ba2a7a15c7ec025ad0e473ad708a21161cbce79fb77793e53205`.
Research only; R1 NO-GO. Production pins, ABI, QTB, original checkpoints and
the frozen R1 package are unchanged. No model export.

## First separately bounded window

Use the qualified loader, merger and original Qwen generator in
`run-qwen-lora-hybrids.py`, not a second inference implementation. Run only
Hybrid D (early layers 0--2 beta=0, layers 3--27 beta=.35) on the existing
[ten development phrases](astra-lora-refinement-development-20261201.json),
seed 65. Rehash and reuse the ten existing beta=.35 controls from the
December 1 campaign; never regenerate or re-rate them automatically. Require
identical prefill conditioning signatures, source corpus, sampler, original
reference and its exact aligned transcript including terminal LF. Later free
histories may legitimately diverge. Preserve all 16 codebooks, raw/effective
scores, PCM and untouched WAVs. Prepare paired listening only after execution;
new D quality remains `not_assessed` until human feedback.

Then qualify `research_qwen_gradients.py` on real Qwen, starting with full RU
`Ладно.` history (two frames), then RU `Нет.` (three frames), then normal Base
`Ладно.` natural ending (12 frames) if resources permit. Base and full RU are
separate resident anchors. Gates start at **zero additional signed delta**:
full RU is not loaded and given the full adapter again. Evaluate decision 0
and each complete-history endpoint; the normal ending is not a pathological
EOS example. Base-anchor audio KL is stationary at zero, not an importance
ranking. Each anchor's original forced trajectory retains all 16 codebooks.

The two smooth diagnostics are `zEOS - logsumexp(z_audio)` and
`KL(p_Base || p_anchor)` normalized over explicit audio IDs only. EOS and
service tokens are excluded from the latter. The donor is fixed and histories
match. Neither objective is globally minimized on stress speech.

The harness captures exact decoder kwargs, checks their hashes against the
original generator, and replays with a fresh differentiable KV cache using the
actual final RMSNorm and codec_head. Grad-OFF and grad-ON zero-gate outputs
must match original logits exactly. A later EOS derivative must reach the
original prefill; all gate/prefill derivatives must be finite. Record all 21
signed scores (12 Attention Q/K/V/O and nine MLP comparisons), plus allocated
and reserved peak VRAM specifically around each backward pass. No gradient
checkpointing or shortened conditioning is silently substituted.

On the first context only, compare central dynamic-gate differences at signed
steps .125/.25 for the top Attention target of each metric and top MLP EOS
target (at most three). Publish both signs, errors and the predeclared
absolute=.25/relative=.30 exploratory BF16 tolerance. This is finite-step
consistency, not high-precision derivative equivalence. A discrepancy prevents
gradient qualification; it must not be hidden by choosing another step.
Separately apply one actual materialized BF16 Attention edit per anchor
(Base absolute beta=.25; RU absolute beta=.75) and report its difference from
the matching dynamic endpoint. This comparison does not establish a causal
speech correction. Restore Base and verify hooks, flags, fresh-cache repeats
and final historical Base generation. Failures/OOM/timeouts preserve partial
evidence; they cannot produce a completed qualification verdict.

## Execution boundary and commands

Interpreter, reused without installation:
`E:/_repoz/qwen3-tts-bridge-cpp/.tmp/source-lab-20261129/venv/Scripts/python.exe`.
The CPU runtime probe again verifies Python 3.11.9, torch 2.10.0+cu128,
Transformers 4.57.3, Qwen-TTS 0.0.4, locked versions, module origins and source
hashes. No CUDA tensor operation was requested during preparation.

From `.worktrees/astra-causal-lab`, **only after new user authorization** and
publication of the frozen plan:

```powershell
$ResearchPython = 'E:/_repoz/qwen3-tts-bridge-cpp/.tmp/source-lab-20261129/venv/Scripts/python.exe'
& $ResearchPython -E -s scripts/run-source-lab-window.py --plan E:/_repoz/qwen3-tts-bridge-cpp/.tmp/base-acceptance/astra-attention-localization-cmp50hx-20261202/window-plan-001.json --seconds 1800
```

The local plan runs the existing runtime CUDA probe, then the hybrid runner
with `--workspace E:/_repoz/qwen3-tts-bridge-cpp --plan
docs/cmp50hx-research/astra-attention-localization-plan-20261202.json --output
E:/_repoz/qwen3-tts-bridge-cpp/.tmp/base-acceptance/astra-attention-localization-cmp50hx-20261202/run-001/campaign`.
One CMP process, 18 GiB VRAM, 24 GiB RSS, 1 GiB new results, 2 GiB disk
reserve and 8 GiB Windows commit reserve. Soft admission stop at 1620 seconds;
the supervisor enforces a shared 1800-second hard deadline including preflight.
No previous completed GPU authorization is reused. Other GPUs are excluded.

CPU preparation at 2026-12-02 00:45 UTC rehashed historical evidence and all
ten controls: 27,500,498,944 bytes free disk and 47,230,017,536 bytes Windows
commit headroom (`GetPerformanceInfo`). These are snapshots, not reservations.
Local `cpu-002/input-resource-preflight.json` SHA-256
`72bf6ac5918e1f2a01c5e796095f0719760bf2c9eeeacc4f9c4f0ee7b67e3db0`;
`cpu-001/preflight-runtime-no-cuda.json` SHA-256
`885275e6504fe496c9c893e876b79d0ec11d97675a3ed63cf9f0e584ff01210d`.
Both live under the artifact root above; `cuda_probe=not_requested` is not a
GPU qualification. The earlier `cpu-001` input audit is preserved but binds
the superseded preparation-plan hash, before clarifying free-development
versus forced-gradient history semantics.

## CPU verification and known local test failure

All 18 focused input-tape/metric/qualification tests pass in the locked
research interpreter with CUDA hidden (ten seam tests plus eight campaign
tests). They cover cache ancestry, gradient/FD agreement on synthetic data,
signed ranking, gate/hook cleanup, timeout/failure restoration, reused-control
corruption and incomplete-status rejection. They are not real-Qwen evidence.
Ruff passes, and targeted Pyright reports no errors or warnings. The ordinary
project Pyright check has no errors and two existing fixture naming warnings
in `test_lora_beta_pilot.py`. Seven canonical acceptance receipts validate.
No C++ rebuild was needed; C++ is unchanged.

The final full research-interpreter suite ran **650 tests in 107.855 seconds**,
with eight skips and one error:
`test_registry_lock_file_is_reusable_after_owner_termination`. Its lock file
remains busy after terminating the spawned process (`WinError 32`). Running
that test's unchanged source directly from Git HEAD `621afbca` in the same
interpreter also reproduces the error. The affected worker/test files are not
changed here; no unrelated process/voice-library fix or suite-PASS claim is
made. The initial dev-venv run also failed the same test and skipped optional
research dependencies (649 tests, 118 skips); it is not the research test
qualification. Resource/deprecation warnings were observed in the full runs.

Quality review: the existing loader, sampler, merger, forced-history generator
and resource supervisor are reused. The new helper owns the frozen D schedule
and control bindings; the new qualification harness owns capture, backward,
numerical comparisons and failure receipts. It adds no second generator,
training framework, checkpoint exporter or production configuration. The
larger harness distinguishes actual real-model qualification from synthetic
success; its scoped GPU behavior is now verified in the executed report.

## Subsequent requested work, not covered by first-window completion

After qualified real rankings, freeze a small targeted materialized-weight
experiment with unchanged, matched-size random, norm-matched perturbation and
normal-ending controls. Use free generation and human listening before any
speech claim. Scores alone are not causal evidence. If local gradients are
unstable, use bounded gate-path IG with completeness residual; if the full
graph is resource-blocked, assess bounded finite differences without dropping
required reference conditioning. Preserve failed qualification evidence.

Only after a projection is causally supported proceed to actual head/GQA
mapping or rank-16 QR/SVD directions, not dense SVD or all-196-target search.
The [marked/unmarked/alternative-stress corpus](astra-stress-counterfactuals-20261202.json)
and [CPU tokenizer traces](../reports/astra-stress-tokenization-20261202.json)
are now frozen; their paired counterfactual WAVs are not_run. U+0301 placement
is correct; pronunciation causality remains unestablished.
Keep phonemes, stress and vowel duration distinct. A03's intact abrupt tail
belongs to separate DSP work, not missing-text or weight-correction evidence.

D independent seeds require positive development listening; the observed
failure does not satisfy that gate, so do not advance D on this evidence. No broad beta
sweep or frozen final held-out selection. The complete review task remains
open until real qualification, rankings, controlled causal edits and requested
counterfactual evidence exist; publishing this protocol does not finish it.

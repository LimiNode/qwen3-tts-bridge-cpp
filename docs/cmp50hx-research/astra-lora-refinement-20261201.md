# Selective LoRA refinement and gradient preparation

Status: CPU preparation, saved-trajectory analysis and the authorized
free-generation window are complete. All 30 candidate WAVs now have scoped
human feedback: 18 normal, ten clear concerns, one minor pronunciation residual
and one tentative stress error. D passes both sampled short cases; A has more
development defects than beta=.35 in this matched sample. No broad qualification.
See the [canonical executed report](../reports/astra-lora-refinement-cmp50hx-20261201.md)
for the exact window, resource measurements, complete matrix and listening
packet layout. No real-model gradient ranking exists yet.
Research only; R1 remains NO-GO. Production pins, ABI and QTB are unchanged.

## Free-generation experiment

The [frozen plan](astra-lora-refinement-plan-20261201.json) inherits the
qualified model identities, aligned ICL (including terminal LF), sampler,
reference and short seeds from the previous hybrid experiment. It extends
the existing runner rather than implementing a second generation path.

| State | Early layers 0--2 | Late layers 3--27 | Exception |
| --- | --- | --- | --- |
| C | .35 | 1 | none |
| D | 0 | .35 | none |
| E | 1 | 1 | 12 early Attention targets disabled |
| F | 1 | 1 | 9 early MLP targets disabled |
| matched control | .35 | .35 | none |

First generate ten short outputs: each state on `Нет.` seed 64 and `Ладно.`
seed 2027. Then generate twenty development outputs for already selected A
and matched beta=.35, using the [published ten-case corpus](astra-lora-refinement-development-20261201.json)
at seed 65. It includes all four stress contrasts, processor, English and a
long natural ending. A was already audible on both short cases, but only its
`Ладно.` was normal; no quality claim transfers to development speech.
New C--F development comparisons require a frozen follow-up selection; human
short listening now recommends D for that next comparison, without qualifying
its stress retention. No automatic ranking by EOS, amplitude or duration.
The final held-out corpus is not read or used by the runner.

Every fractional target is independently recomputed from immutable Base and
compact factors with the existing FP32-then-BF16 rounding order. Other targets
match source-bound Base/RU manifests. All resident tensors are checked, one
CPU matrix at a time; no monolithic checkpoint is reopened. Preserve all 16
codebooks, raw/effective EOS scores, PCM and untouched WAVs. Restore Base
between scopes, reserve the final exact Base repeat, and keep partial results
distinct from a completed campaign. Existing A/B execution remains supported.

### Execution (completed)

From `.worktrees/astra-causal-lab`, after publication and authorization:

```powershell
$ResearchPython = 'E:/_repoz/qwen3-tts-bridge-cpp/.tmp/source-lab-20261129/venv/Scripts/python.exe'
& $ResearchPython -E -s scripts/run-source-lab-window.py --plan E:/_repoz/qwen3-tts-bridge-cpp/.tmp/base-acceptance/astra-lora-refinement-cmp50hx-20261201/window-plan-001.json --seconds 1800
```

The local supervisor plan ran the CUDA identity probe and
`run-qwen-lora-hybrids.py --workspace E:/_repoz/qwen3-tts-bridge-cpp --plan
docs/cmp50hx-research/astra-lora-refinement-plan-20261201.json --output
E:/_repoz/qwen3-tts-bridge-cpp/.tmp/base-acceptance/astra-lora-refinement-cmp50hx-20261201/run-001/campaign`.
Both jobs shared the 30-minute deadline and exited zero in 1285.765 seconds.
CMP 50HX UUID
`GPU-40361931-6cb5-ac58-a059-5ba3e70986fb`, one model process, 18 GiB VRAM,
1 GiB outputs, 2 GiB disk reserve, 8 GiB Windows commit reserve. Gradient work is
not included in this completed window. The supervisor rechecked resources at
launch and monitored them during execution; this authorization is not reusable.

The existing isolated interpreter was verified again **without CUDA execution**:
Python 3.11.9, torch 2.10.0+cu128, Transformers 4.57.3, Qwen-TTS 0.0.4 and all
locked versions; module origins and Qwen/Transformers source hashes match.
Local evidence: `cpu-001/preflight-runtime-no-cuda.json`, 3894 bytes,
SHA-256 `885275e6504fe496c9c893e876b79d0ec11d97675a3ed63cf9f0e584ff01210d`,
under the new standard artifact root. `cuda_probe=not_requested` is not a new
CUDA qualification. Preparation observed 29.62 GiB free disk, CMP 11 MiB idle,
and 59,241,742,336 bytes Windows commit headroom measured by GetPerformanceInfo.
These are preparation snapshots, not a reservation or a run's peak usage.
The subsequent real CUDA probe passed; actual resource peaks and all new raw
WAV/PCM/full-codebook results are bound by the executed receipt.

## Existing free trajectories: what changed first?

The [tracked CPU measurement](../reports/astra-free-trajectory-divergence-20261201.json)
compares all six pairs of Base/RU/A/B for both phrases. It rehashes the saved
code/PCM/score payloads against their frozen trace manifests. Full per-decision
results remain local, identified by path, size and SHA-256 in that report.

For `Нет.`, Base and A both select Talker token 842 initially. Nevertheless,
Predictor codebook 2 already differs in frame 0 (2025 versus 817); the next
Talker token differs (263 versus 336). Base/RU Talker tokens differ immediately
(842 versus 663). For `Ладно.`, Talker tokens already differ at decision 0
among all four states; Base/RU Predictor codebook 1 differs in frame 0.

With identical initial decoder inputs, total-variation distances between
audio-only continuation distributions are .93253/.97483 (Base/RU, the two
phrases) and .32125/.42639 (Base/A). Thus the changes are not confined to
the terminal EOS choice. After the first full-codebook divergence, free-run
score comparisons mix weight and history effects; they are not matched-history
causal comparisons. Predictor weights are unchanged: different Talker hidden
conditioning can change Predictor codes even with the same first Talker token.

A's own six-frame `Нет.` history ends at raw EOS probability .991345,
despite its low EOS preference on the fixed RU history. Its normal `Ладно.`
also ends at high raw EOS probability (.991546); high EOS at an endpoint is
not itself a speech defect. Keep the existing human observations authoritative.

Reproduce the CPU analysis with the locked interpreter:

```powershell
& $ResearchPython -E -s scripts/analyze-qwen-trajectory-divergence.py --campaign E:/_repoz/qwen3-tts-bridge-cpp/.tmp/base-acceptance/astra-lora-hybrids-cmp50hx-20261130/run-001/campaign --output E:/_repoz/qwen3-tts-bridge-cpp/.tmp/base-acceptance/astra-lora-refinement-cmp50hx-20261201/cpu-002/free-divergence.json
```

## Differentiable path: implemented versus unqualified

`scripts/research_qwen_gradients.py` implements bounded actual-decoder input
capture, a fresh differentiable-cache replay, frozen-weight scalar LoRA gates,
selected gated-MLP activation derivatives, the smooth metric
`zEOS - logsumexp(z_audio)`, and trapezoid gate integrated gradients with a
completeness residual. It uses the actual decoder RMSNorm and codec_head.
Only gates/selected activations require gradients; model weights are not trained.
Hooks, flags and gate values are restored on exceptions. No optimizer or large
attribution framework is added.

Synthetic CPU fixtures verify nonempty three-step cache replay, exact zero-gate
forward, repeat-cache isolation, finite gate derivatives against central
differences, upstream gradient preservation through selected MLP sites,
exception cleanup, saturation diagnostics and a concrete BF16/dynamic-delta
non-equivalence. They do **not** qualify the Qwen differentiable path.
Use `python -m unittest discover -s tests/python -p test_research_qwen_gradients.py`.

Read methodological references:

- [AtP*](https://arxiv.org/abs/2403.00745): gradient attribution can have false
  negatives due to attention saturation and cancellation. The paper's QK
  softmax recomputation and GradDrop corrections are **not implemented here**.
- [EAP-IG](https://arxiv.org/abs/2403.17806): integrated gradients address flat
  local derivatives, but circuit overlap is not faithfulness. Our gate-path IG
  is an adaptation, not edge attribution or an EAP-IG reproduction.
- [Task-Specific Skill Localization](https://arxiv.org/abs/2302.06600): sparse
  grafting restores selected fine-tuned parameters into a pretrained model.
  Its retention results on language tasks do not establish separability of
  stress control and EOS in this speech model.

The next separately bounded gradient window must first capture a qualified
full 16-codebook replay and compare differentiable logits with that original
replay, including a zero-gate anchor and post-scope repeat. Start with 21 early
targets, preserve original flags, bound prefill/graph memory and cache lifetime,
and compare dynamic versus materialized edits quantitatively. BF16 casts expose
surrogate autograd derivatives: finite differences and actual weight edits are
required. Use multiple discovery contexts, including correct natural endings;
do not rank from an empty tape or a mismatched forward. No real ranking,
singular-direction search, selected-neuron edit or random matched causal
control has run yet. These remain open, not ASTRA-HANDOFF READY.

## CPU verification before GPU execution

The full Python suite completed 637 tests, eight skipped, in 113.924 seconds.
Ruff passed; targeted Pyright reported no errors or warnings. The repository
Pyright run had no errors and two existing fixture naming warnings in
`test_lora_beta_pilot.py`. The full suite also emitted an unclosed-file
ResourceWarning; no claim of a warning-free full suite is made. Six canonical
acceptance receipts validate. No local C++ rebuild was needed: C++ is unchanged.
All 14 new focused CPU tests also passed in the locked CUDA-enabled research
interpreter with CUDA devices hidden; no GPU tensor execution was requested.
The actual-decoder GPU gradient path remains unqualified regardless of these
CPU results. Exact-head CI is not inherited from the preceding successful HEAD.

The final pre-publication suite completed 640 tests, eight skipped, in
118.057 seconds. Seventeen new focused tests (including three postflight-audit
contracts) also passed in the locked research interpreter with CUDA hidden.
The real CPU postflight then checked all 30 candidate traces, 966 raw score
rows, 128 trajectory payload bindings and exact restored Base. Seven canonical
receipts now include this experiment; subsequent human listening is fail, as
recorded in the linked per-file report. Input U+0301 positions were verified
correct; the reported insertion-like sounds are not misplaced input marks.
A controlled
worker restart lifecycle was not tested, so this receipt does not turn research
completion into aggregate release-case PASS.

The first preparation CI failed only the frozen development corpus byte hash:
Windows `core.autocrlf=true` exported CRLF bytes (SHA-256
`5765905d633b181894a74dbf61398be89820d85f533da7f4b8f2b7917aa761c8`)
instead of the frozen LF bytes
(`ea99ba0df37886460723587d66069eaa2bcebb90929c5a47c2c8b1839ae2b485`).
An explicit file-scoped `.gitattributes` LF rule fixes this without relaxing
the hash check. `git -c core.autocrlf=true checkout-index` reproduced the
failure and then the exact frozen hash after the fix. Running experiment code,
weights and local corpus bytes were not modified by this checkout correction.

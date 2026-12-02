# Selective LoRA hybrid screen

Status: frozen protocol executed at `47840992`; see the
[completed experiment](../reports/astra-lora-hybrids-cmp50hx-20261130.md).
Short-case human listening is recorded: neither hybrid passes both cases.
The development-quality/reliability comparison remains open.
Scope: research only, following the early activation campaign. R1 remains
NO-GO; production pins, ABI, QTB and frozen release artifacts are unchanged.

## Question and frozen design

The [early campaign](../reports/astra-causal-early-20261130.md) established
history-conditioned activation effects, not the location of responsible
weights. This experiment tests two complementary groups directly with
`InMemoryLoRABetaPilot.selective` and the original Qwen generator.

| Weight state | Layers 0-2 (21 targets) | Layers 3-27 (175 targets) |
| --- | --- | --- |
| Base | Base | Base |
| RU-stress | RU-stress | RU-stress |
| Hybrid A | Base | RU-stress |
| Hybrid B | RU-stress | Base |

The [frozen plan](astra-lora-hybrids-plan-20261130.json) binds the previous
evidence, full histories, exact conditioning and limits. Cases are `ru-no`
(seed 64) and `ru-ladno` (seed 2027). The terminal LF in the reference
transcription is retained. No sampler or EOS intervention is added.

Eight free trajectories precede sixteen forced-history diagnostics. Both
hybrids therefore produce WAVs without selection by replay scores, subject
only to qualification and resource safety. Each trajectory starts with a
fresh cache. All 16 codebooks are forced during replay. The complete RU
histories have 3/2 frames; complete Base histories have 11/12 frames. Primary
RU-stop measurements use the decision after all 3/2 frames, not the former
two-frame `ru-no` prefix. Earlier Base decisions and its natural endpoint
remain distinct measurements in the saved traces.

All resident tensors must match either source-bound Base or the selected
materialized RU target identity. The runner hashes bounded tensor chunks;
it does not reopen a monolithic checkpoint after model loading. Scoped
changes restore Base even on exceptions. Exact historical Base/RU free and
self-replay controls, conditioning checks and a final Base repeat qualify
the measurements. A partial deadline run is not a completed screen.

## Execution

Reuse the locked interpreter; do not alter global or production Python:

```powershell
$ResearchPython = 'E:/_repoz/qwen3-tts-bridge-cpp/.tmp/source-lab-20261129/venv/Scripts/python.exe'
& $ResearchPython -E -s scripts/run-source-lab-window.py --plan E:/_repoz/qwen3-tts-bridge-cpp/.tmp/base-acceptance/astra-lora-hybrids-cmp50hx-20261130/window-plan-001.json --seconds 1800
```

Run from `.worktrees/astra-causal-lab` only after a newly authorized window
and publication of this plan. The local window plan runs the existing CUDA
identity probe followed by `run-qwen-lora-hybrids.py --workspace ... --plan
docs/cmp50hx-research/astra-lora-hybrids-plan-20261130.json --output ...`.
Its single shared deadline includes both jobs. Select CMP 50HX by UUID
`GPU-40361931-6cb5-ac58-a059-5ba3e70986fb`; one model process, 18 GiB VRAM,
1 GiB new output, 2 GiB disk reserve, 8 GiB Windows commit reserve. The
supervisor enforces the hard limit and records resource usage.

Save full codec histories, raw/effective scores, PCM, untouched WAVs,
conditioning signatures and per-state tensor checks under the new
`.tmp/base-acceptance/astra-lora-hybrids-cmp50hx-20261130/` directory. Publish
a compact tracked receipt and measurement table after the run. Assemble
four hybrid recordings plus reference and matched controls for listening.

## Interpretation and next gate

Audibility must be assessed by listening. Longer trajectories, lower EOS
probability and nonzero PCM do not establish successful speech. Keep the two
phrases separate: different outcomes are evidence, not noise to average away.

- A audible / B silent: investigate early Attention versus MLP targets, then
  projections and a comparable-sized control group; this is not yet proof of
  a universal mechanism.
- Both audible / full RU silent: test interactions between groups.
- Both silent: test whether either group independently reproduces failure.

After an audible candidate is confirmed, freeze a development comparison with
beta 0.35 using the known stress contrasts, processor phrase, English reply
and long endings. Its existing 30/36 normal human ratings are comparative
evidence, not a universal quality guarantee. Assess audibility, completeness,
stress, vowel stretching, identity and EOS/limit termination separately.
The frozen 10-text x 3-seed held-out corpus remains unused for discovery.

The review's literature and training-data-filter suggestions are hypotheses
to investigate, not independently verified source findings in this protocol.
No neuron or spectral-direction search is part of this first weight screen.

# Selective LoRA refinement: C--F and A / beta=0.35 speech

Status: the authorized free-generation campaign is complete and independently
audited. All new speech remains **not assessed**. Research only; R1 NO-GO.
No production pins, ABI, QTB, model export or frozen release-package changes.

The [canonical receipt](astra-lora-refinement-cmp50hx-20261201.json) owns
acceptance status; the [30-row measurements](astra-lora-refinement-measurements-20261201.json)
preserve every case, not only favorable outcomes. This supplements, rather
than replaces, the previous A/B experiment and its failed listening result.

## Protocol and execution

The [plan](../cmp50hx-research/astra-lora-refinement-plan-20261201.json) and
[development corpus](../cmp50hx-research/astra-lora-refinement-development-20261201.json)
were committed and pushed at `16fe03a91ea05bf78ba81431866661798d2564ef`
before execution. Original aligned ICL, reference transcript including terminal
LF, source-bound Base/RU weights and sampler were retained. No EOS penalty,
forced continuation, shortened reference or audio postprocessing was added.

The shared window started at **2026-11-30 21:56:30.220035 UTC** (December 1
locally) and finished after **1285.765 seconds: 21m25.765s**. CUDA preflight
and generation both exited zero, with no resource-triggered stop. One model
process used CMP 50HX only. Peak VRAM was 8,197,767,168 bytes (7.635 GiB),
process-tree RSS 5,133,463,552 bytes (4.781 GiB), and minimum sampled Windows
commit headroom 44,204,744,704 bytes (41.169 GiB), measured by GetPerformanceInfo.
Postflight disk free space was 31,778,410,496 bytes (29.596 GiB). The full run
payload inventory contains 201 files totaling 27,776,441 bytes, well below
the 1 GiB output ceiling. This completed authorization is not reusable.

The existing isolated Python 3.11.9 / torch 2.10.0+cu128 / Transformers 4.57.3 /
Qwen-TTS 0.0.4 runtime was reused, not reinstalled. The real CUDA identity
probe passed; CMP SM75 BF16 remains emulated, not native. Global CPU Python
and the production worker environment were not changed.

## Short free generations

Early means Talker layers 0--2; late means 3--27. Every row uses the same
`Нет.` seed 64 and `Ладно.` seed 2027, in that order. All ten short outputs
preceded development speech. Frames are mechanical observations, not ratings.

| State | Weight configuration | Нет. frames | Ладно. frames |
| --- | --- | ---: | ---: |
| C | early .35, late 1 | 6 | 15 |
| D | early 0, late .35 | 11 | 15 |
| E | full RU except 12 early Attention targets disabled | 9 | 12 |
| F | full RU except 9 early MLP targets disabled | 3 | 4 |
| beta=.35 | all 196 targets at .35 | 14 | 13 |

All stopped through the original EOS selection path. Neither more frames nor
lower fixed-history EOS probability establishes speech recovery. C's six-frame
`Нет.` and F's short outputs require listening; no inferred silence, normality,
branch exclusion or universal early-layer cause is recorded. New C--F stress
testing waits for human short-packet selection and a frozen follow-up plan.

## A versus beta=.35 development comparison

All twenty outputs use seed 65 and the same ten-case corpus. Hybrid A retains
the late 175 targets at full strength and restores the early 21 to Base.
The held-out corpus was not read. No historical 30/36 listening verdict
transfers to this fresh corpus, reference setup or exact output bytes.

| Case / intended contrast | A frames | beta=.35 frames |
| --- | ---: | ---: |
| за́мок / замо́к | 59 | 62 |
| му́ка | 35 | 30 |
| мука́ | 25 | 28 |
| а́тлас | 40 | 39 |
| атла́с | 30 | 32 |
| пла́чу | 21 | 21 |
| плачу́ | 27 | 31 |
| MGU / engineer / processor | 82 | 96 |
| All right. | 15 | 19 |
| Long natural ending | 67 | 75 |

Every output ended by EOS, but full text, normative stress, phonetics,
naturalness and voice identity remain unassessed. The matrix is a development
comparison, not proof that stress control survives selective editing.

## Integrity and restoration

Seven resident checks each cover all 480 tensors: 196 LoRA targets plus 284
unchanged non-targets. Every fractional target was independently reconstructed
from immutable Base and compact LoRA factors in FP32, then cast to BF16, one
CPU matrix at a time. No monolithic checkpoint was reopened. Changes were
scoped and Base restored between configurations and after the campaign.

The CPU postflight auditor checked 128 trajectory payload bindings, all 16
codec codebooks and token/frame alignment, the complete frozen case order,
actual strengths and all seven resident checks. It recomputed 966 saved raw
EOS probability/rank/margin/best-continuation rows. Final Base codes, PCM,
raw/effective scores, normalized hidden and conditioning are nonempty,
dtype-exact and equal to the historical separate-process Base trajectory.
This verifies restored-state and cross-process reproducibility. No controlled
worker restart lifecycle was run; canonical `restart=not_run` and aggregate
`case_result=not_assessed` preserve that release-gate distinction.

## Listening packets and reproduction

Below the ignored artifact root
`.tmp/base-acceptance/astra-lora-refinement-cmp50hx-20261201/run-001/listening-refinement/`:

- `01-short`: 00 reference; 01--02 C, 03--04 D, 05--06 E, 07--08 F,
  09--10 beta=.35. Odd/even files are `Нет.` / `Ладно.`.
- `02-development`: 00 reference; 01--10 A, 11--20 beta=.35. Compare
  01/11 through 10/20; README and manifest give the exact expected phrases.

All 32 packet WAVs (30 candidates and two reference copies) were copied
byte-for-byte and SHA-256 verified. Thirty candidate WAVs and one final Base
control were synthesized in the model process. There is no fade, trimming,
padding or normalization. Assess speech presence, full words/endings, intended
stress, phoneme distortions, pace, extra sounds and identity against reference.
The tracked receipt binds both manifests and every packet WAV. Raw codes,
PCM, logits, transcripts, supervisor logs and all other payloads are bound by
the complete local inventory. Ignored payloads are not transferred by Git.

From `.worktrees/astra-causal-lab`, the exact already-completed launch was:

```powershell
$ResearchPython = 'E:/_repoz/qwen3-tts-bridge-cpp/.tmp/source-lab-20261129/venv/Scripts/python.exe'
& $ResearchPython -E -s scripts/run-source-lab-window.py --plan E:/_repoz/qwen3-tts-bridge-cpp/.tmp/base-acceptance/astra-lora-refinement-cmp50hx-20261201/window-plan-001.json --seconds 1800
```

The following read-only audit needs no GPU; use a new output path on repeat:

```powershell
& $ResearchPython -E -s scripts/audit-qwen-lora-refinement.py --campaign E:/_repoz/qwen3-tts-bridge-cpp/.tmp/base-acceptance/astra-lora-refinement-cmp50hx-20261201/run-001/campaign --output E:/_repoz/qwen3-tts-bridge-cpp/.tmp/base-acceptance/astra-lora-refinement-cmp50hx-20261201/run-001/postflight-audit-repeat.json
```

## Verification and remaining work

The final local Python suite completed 640 tests, eight skipped, in 118.057s.
Ruff passed. Targeted Pyright had no errors/warnings; whole-project Pyright had
no errors and two existing fixture naming warnings. The full suite emitted an
existing unclosed-file ResourceWarning. Seventeen new focused fixtures also
passed in the locked research interpreter with CUDA hidden. No local C++
rebuild was needed because no C++ changed. CI is scoped to its exact HEAD.

The [saved-free-history analysis and gradient method](../cmp50hx-research/astra-lora-refinement-20261201.md)
separate observation from causal attribution. Input-tape, differentiable
cache, scalar-gate, selected-MLP derivative and integrated-gradient seams have
synthetic CPU tests only. **Real Qwen differentiable parity, gate rankings,
singular/neuron localization and matched-random causal weight edits have not
run.** Gradient GPU work was explicitly excluded from this authorization;
it requires a prepared, separately authorized window. No CMP gradient memory
limit has been demonstrated, and no neuron or direction is claimed causal.
The overall review task and ASTRA-HANDOFF are therefore not declared complete
or unrestricted READY. First obtain human feedback for these new recordings.

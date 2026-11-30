# ASTRA handoff: Qwen3-TTS EOS and RU-stress LoRA

Status: research-only preparation; no production defaults, model pins, ABI,
QTB protocol, or release disposition are changed by this handoff.

Follow-up research is isolated on `research/astra-causal-lab`, starting from
`6a000575`. See [stage-1 evidence and commands](../reports/astra-causal-stage1-20261130.md).
The replay offset/sampler defects are corrected and selective coefficients now
apply real LoRA factors. CPU fixtures and checkpoint identity preflight pass;
trained-model CUDA qualification and causal effects are still **not run**.
Do not read the implemented-tool list below as a real-model READY verdict.

## Frozen evidence

The source-lab runner now binds an experiment to the actual loaded model
directory.  It validates the HF weight index and shard identities, auxiliary
tokenizer/codec/config files, optional monolithic checkpoint identity, and
read-only input protection before loading.  A pristine no-hook baseline can be
requested with `--pristine-baseline`; observer restoration is exception-safe.
Resource guards cover output bytes, disk reserve, RSS, Windows commit/pagefile,
and CUDA allocator reservation.

The observer records pre-trim Talker decisions, raw/effective sampler scores,
selected token IDs, complete codec frames, EOS timing, and the explicit
selected-token to complete-frame offset.  The receipt now records the selected
token index, the forward pass that materialised its frame, and the codec frame
index separately.  The first complete frame is materialised on forward pass
`selected_token_index + 1`; a terminal EOS or `MAX_TOKENS` token has no frame.
`token_frame_alignment=verified` means that the first codec codebook equals
`selected_token_ids[:complete_audio_frames]`.  `last_selected_talker_token_id`
is kept separate from `last_complete_codec_frame` so a terminal token is never
presented as audio evidence.

The fixed source-lab controls remain:

| model | «Нет.» | MGU long |
| --- | ---: | ---: |
| Base | EOS, 11 frames | EOS, 92 frames |
| RU-stress | early EOS, 2 frames | EOS, 68 frames |
| RU-stress-CF | early EOS, 2 frames | early EOS, 2 frames |

These are mechanical EOS observations.  WAV files are not human-assessed by
the runner.  They do not establish a release-quality speech verdict.

## Weight-space inventory

`scripts/inventory-qwen-lora.py` emits a compact JSON inventory for the
published Base/RU-stress adapter and, optionally, a CF checkpoint.  It records
all 196 targets, raw/effective delta norms, relative norms, BF16-cast changes,
cosine similarity, rank-16 singular spectra, non-target identity, codec-head
metadata and the configured EOS row.  The report scope explicitly says that
these measurements are descriptive and must not be treated as causal rankings.

The first local inventory is kept outside Git under
`.tmp/lora-strength-pilot-20261130/weight-inventory-with-cf.json`; its inputs
are the published Base SHA-256 `38fc7f…cb857c` and adapter SHA-256
`702338…5f2b99`.

## β pilot

`scripts/lora_beta_pilot.py` validates provenance and applies the reviewed
matrix β = 0.25, 0.30, 0.35, 0.40, 0.45, 0.50 in one resident model.  Each
target is computed as FP32 `B @ A * alpha/rank`, added to an immutable Base
snapshot, then cast to resident BF16.  The Base state is restored after every
pilot.  The tool never writes a checkpoint; only a JSON manifest and optional
diagnostic WAV/PCM/trace files are produced.

The frozen corpus is
`docs/cmp50hx-research/lora-strength-pilot-cases-20261130.json`: «Да.»,
«Нет.», «Ладно.», `All right.`, the MGU sentence, and the `за́мок`/`замо́к`
stress contrast.  All generated audio is `not_assessed` until listened to.
One successful seed is insufficient to select a beta; promising values must be
retested with independent seeds and held-out stress contexts.

## Corrective review status (2026-11-30)

The review corrections are implemented on `feat/source-loader-lab`:

* `66c9eb53` verifies the selected-token/codec-frame alignment and records the
  three indices described above.
* `1db5642b` binds the β pilot's `--model-dir` to the frozen Base identity,
  verifies resident tensors after LoRA restoration, and restores them in a
  `finally` path.
* `ee69840c` adds an explicit `--betas` selector for bounded validation and
  measures Windows system commit with `GetPerformanceInfo`; the non-Windows
  fallback is labelled and does not enforce a Windows commit cap.

The CUDA research environment was found at
`.tmp/source-lab-20261129/venv/Scripts/python.exe`; no reinstall was needed.
Its Python 3.11.9, `torch 2.10.0+cu128`, CUDA 12.8, Transformers 4.57.3,
Qwen-TTS 0.0.4, source hashes, and lock versions were verified.  A real CUDA
tensor smoke passed on CMP 50HX (compute capability 7.5); BF16 is available
through emulation and native BF16 is not claimed.

The independent β=0.35 matrix is now mechanically complete: 36 cases across
seeds 65, 72, and 75, with full codec histories, raw sampler/EOS traces, PCM
and WAV artifacts.  Peak usage was approximately 7.58 GiB VRAM and 4.78 GiB
RSS; the 30-minute window completed normally.  The tracked receipt is
`docs/reports/qwen3-tts-lora-beta035-independent-cmp50hx-20261130.json`.

The user listened to all 36 files: 30 were reported normal and six had scoped
defects.  The defects are concentrated in held-out `а́тлас/атла́с` cases,
one `процессор` stress realization, and two `пла́чу` vowel-length cases.  The
listening result is therefore `partial_pass`; no speech-quality or production
β verdict is inferred, and the observations are not transferred to untested
seeds or cases.  No silence or missing endings were reported in this matrix;
that is a scoped positive result for these seeds and texts, not a universal EOS
fix.  Stress and phoneme/prosody reliability remain incomplete even at β=0.35.

## Mechanistic laboratory implemented

The CPU-qualified research tools now live in `scripts/research_qwen_replay.py`
and `scripts/research_qwen_interventions.py`.  They provide bounded
matched-history replay over all 16 codebooks, observer OFF/ON/pristine
qualification, residual/attention/MLP activation collection, actual final
RMSNorm plus codec-head Logit Lens, activation patching, neuron and direction
ablation, selective LoRA strength resolution, and exception-safe reversible
weight edits.  Synthetic tests cover no-op parity, target isolation, exact
restore, hook cleanup, non-empty evidence, and cache reset.  These tools are
research-only; no real-model causal intervention result is claimed yet.

## Mechanistic next step

The next experiment should use matched-history executions: hold the selected
audio-code history fixed while comparing hidden states and EOS logits across
β, then separately inspect free trajectories.  First collect prefill and the
first two complete audio frames, with bounded layer/position activation dumps.
Use reversible synthetic interventions only after the observation baseline is
verified.  Do not rank layers or neurons by delta magnitude alone and do not
perform a broad sweep before a matched-history causal contrast is available.

## Boundaries and disposition

The source-lab and β tools are not production inference paths.  R1 remains
NO-GO.  No LoRA strength is promoted to a default, no checkpoint is published,
and no final weight edit is authorized by these observations.

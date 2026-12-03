# ASTRA handoff: Qwen3-TTS EOS and RU-stress LoRA

Status: research-only evidence and tools; no production defaults, model pins, ABI,
QTB protocol, or release disposition are changed by this handoff.

December 3 weight-space follow-up: the [first-window Jacobian and
fit](../reports/astra-codebook-fit-cmp50hx-20261203.md) tested attention
O across all 28 layers around .35. No strict single gate survived. The
[actual three-weight BF16 comparison](../reports/astra-codebook-materialized-cmp50hx-20261203.md)
rejects the proposed vector on its prespecified numerical criteria: the
full final-stressed мука́ margin decreased and short Ладно. c0 NLL
exceeded its allowed increase. This is not a new quality default. Seven
pairs of **free** development/short WAVs (same seed within each pair) are
available in the linked report. The [subsequent exact-file user assessment](../reports/astra-codebook-materialized-listening-20261203.json)
finds12/14 normal/correct; both05 (anchor) and06 (selected) have a strongly
attenuated final ка in му́ка. The syllable is present, not omitted. This is
a shared audibility/tail defect, not evidence that the candidate caused it
or that a fade was applied. Both Ладно. tracks are normal by listening
despite the candidate's failed numerical c0 constraint. No acoustic advantage
or formal equivalence is established; numerical admission remains failed.
Current scoped human_listening=fail for05/06 tails; no verdict transfers to
reverse/random controls, dynamic states or older artifacts.
The [archived PCM/codec diagnostic](../reports/astra-final-syllable-cpu-20261203.md)
found no wrapper tail trim on the tested histories; former seed-72
control and W2 anchor 05 are the same signal. The separate
[Reverse listening packet](../reports/astra-codebook-reverse-cmp50hx-20261203.json)
is post-hoc, uses existing WAVs, and has no independent qualification.
Its [actual user comparison](../reports/astra-codebook-reverse-listening-20261203.json)
now finds clearer ка in06, but distorted замОек in10 and a weak extra ю
in12. Pronunciation of мука in08 is correct; its emphasis on слово is less
practical than calmer07. Short pairs01/02 and03/04 have only speed/timbre
differences or sound very similar;13/14 are normal. No joint advantage;
Reverse listening=fail. Close this finite-edit branch without claiming
exhaustion of all weight methods. Corrective training remains separate
research, not a result of these listening observations.
The [third window](../reports/astra-codebook-dynamic-cmp50hx-20261203.json)
applied exactly the same vector dynamically: on мука́ the measured signed
effect changes from −.002174 materialized to +.043825 dynamic; on му́ка it
changes from +.023509 to −.006219. Method of application matters, but the
linear prediction was not reliable for both words in either method. Stop
this correction branch. Three windows finished in 43m18.359s including
preflights; no GPU authorization left. Keep global β=.35 as the practical
research comparator, not a qualified release model. No final held-out
run, new checkpoint, production change or merge.

December 3 independent follow-up: the [matched-codebook study](../reports/astra-codebook-cpu-20261203.md)
isolates the effect of archived Talker conditioning on the real frozen
Predictor. Hybrid A/B reverse order on c0 vs residual-book KL at onset.
The [method audit](../reports/astra-codebook-method-audit-20261203.md)
checks the prior signed gradients and the training recipes. Paired fixed-c0
WAVs are diagnostics, not a corrective model. The new CPU study does not
supersede the prior free-speech listening failures.
Subsequent [human assessment](../reports/astra-codebook-listening-20261203.json)
finds all four requested samples03/04/07/08 intelligible and similar to the
reference, approximately alike. A tentative preference for03 and08 is weak
on these short phrases and favours different conditions, not one anchor.
No clear acoustic degradation was reported despite numerical divergence.
This limits a sufficient-cause claim for the isolated hidden swap under
healthy fixed Base c0/history, not the role of Predictor in unrestricted
generation. Other packet controls and dedicated tails/artifact/isolation
criteria have no separate new rating. Current human_listening=partial_pass;
aggregate qualification stays not_assessed and release blocked. No GPU rerun.

December 2 subsequent window: [real materialized projection interventions](../reports/astra-targeted-interventions-cmp50hx-20261202.md)
completed all six frozen states in22m32.687s, including CUDA preflight.
Exact Base replacements of L1 Attention O and MLP gate, their pair, one
shape/type-matched alternative-layer pair and one realized-BF16 norm-matched
random-direction pair were compared with an exact RU self-replacement.
All52 trajectories/208 payload bindings,935 recorded FP32 raw-score rows and
120 independent paired metrics passed CPU postflight. All selected/full
resident restoration and six post-forced free repeats are exact. No-op RU and
Base own-history controls reproduce saved trajectories.

The pair extends free Нет.3->11 frames (single removals5; random group4;
norm control2), but Ладно.2->4, and both short-history EOS log odds remain
strongly positive. Audio-only KL to Base increases rather than recovering
Base distributions. These are scoped causal metric effects, not a speech fix
or universal mechanism. Random-group norms differ and only one group/direction
draw was tested. Subsequent [user listening](../reports/astra-targeted-interventions-listening-20261202.json)
fails the gate: all12 short candidates are abnormal sounds or silence, with
no usable normal reply, including the pair's11-frame Нет. The12 development
tracks have normal pronunciation/stress, but group voice identity varies
strongly between tracks and is poorly similar to the reference. Do not infer
which individual short files are silent/noisy or rank individual voices;
neither was supplied. No separate full-text/tail or within-phrase drift claim.
The user corrected the second duplicated root path to `02-development`.
All26 source/copy WAV pairs and299 frozen inventory files remain unchanged.
The numeric EOS effect is not a human-qualified speech correction. Do not
promote any of these six states based on the failed short-response gate.
Raw WAVs and exact texts remain in `run-001/listening-targeted/01-short` and
`02-development` under the receipt's artifact root. No DSP or transferred
verdicts. R1 remains NO-GO; no D independent seeds, held-out, checkpoint export,
head/neuron sweep or production changes. The completed window is not reusable.

Working research interpreter remains
`E:/_repoz/qwen3-tts-bridge-cpp/.tmp/source-lab-20261129/venv/Scripts/python.exe`.
Use the [frozen protocol and actual commands](astra-targeted-interventions-20261202.md)
and [complete compact comparison](../reports/astra-targeted-intervention-measurements-20261202.json).
The earlier D/gradient result below is a separate preceding campaign; its
failed human development gate is preserved and not reversed.

December 2 executed result: [D development and real gradient qualification](../reports/astra-attention-localization-cmp50hx-20261202.md)
completed in a separately authorized 16m44.266s CMP window. Ten new D WAVs
have matched prefill conditioning against reused beta=.35 controls. The
[current listening report](../reports/astra-attention-localization-listening-20261202.json)
records all20 candidates: D3 normal,6 pronunciation defects and1 duration
concern; beta=.35 has8 normal,1 pronunciation defect and1 explicit stress
error. D development failed: do not advance it to independent seeds on this
evidence. The beta files are the same bytes as December1, not new independent
samples. Re-listening changes the previous labels for the contrast phrase,
atlas-final and processor; the earlier report remains a historical observation.
All six full-history Base/RU anchor cells, twelve exact
zero-gate comparisons, 20 exploratory finite-difference checks and exact
restored Base passed. The linked measurements retain all504 signed scores
across21 targets, including the leading L1 MLP gate derivative rather than
only Attention. Dynamic/materialized BF16 differences are recorded separately.
This qualifies the exact Talker-tape gradient path, not a causal speech fix.
Counterfactual inputs/tokenizer traces are frozen; counterfactual WAVs remain
not_run. At that earlier snapshot targeted causal/random/norm controls were
not_run; their subsequent execution is recorded above. The completed GPU budget
is not reusable. See the [frozen protocol](astra-attention-localization-20261202.md)
for commands and the known unrelated full-suite failure. ASTRA-READY and
production promotion are not implied.

December 1 follow-up: [selective refinement and CPU divergence
analysis](astra-lora-refinement-20261201.md). C--F plus a matched beta=.35
control and A/.35 development speech completed all 30 candidates in a
21m25.765s authorized CMP window, with seven resident checks and exact restored
Base. See the [new canonical report](../reports/astra-lora-refinement-cmp50hx-20261201.md)
and its two byte-verified listening packets. Human feedback for all 30 tracks
is [recorded](../reports/astra-lora-refinement-listening-20261201.json): 18 normal,
ten clear concerns, one minor residual and one tentative stress error. D and
beta=.35 pass both sampled short cases; C has an unclear/fast Нет., E a voice
mismatch and F two no-voice outputs. Development A has four normal and six
problematic tracks; beta=.35 eight normal, one nearly normal and one tentative
processor stress error. Correct input U+0301 placement is verified. D is
recommended for a frozen development comparison, not a qualified correction.
At that December1 snapshot no C--F development run or held-out evaluation had
occurred; D development is now recorded above. That window
is finished and excluded gradient GPU work. Scalar-gate/input-tape/
MLP-gradient/IG seams have
synthetic CPU tests only at that snapshot; the scoped December2 qualification
is recorded above, not retroactively assigned to December1.
Saved free histories already show first-frame Predictor differences before
the next Talker divergence for Base/A `Нет.`. No universal EOS neuron or
speech correction is established; do not promote the handoff to READY.

Follow-up research is isolated on `research/astra-causal-lab`, starting from
`6a000575`. See [stage-1 evidence and commands](../reports/astra-causal-stage1-20261130.md).
The replay offset/sampler defects are corrected and selective coefficients now
apply real LoRA factors. Trained-model CUDA qualification, coarse bidirectional
patching and a 24-cell history-by-weight follow-up are now complete within one
24m52s campaign. Own-history replay and restored Base are exact. EOS preference
depends strongly on weights and generated history; preliminary branch tests
point to information inherited before layer 6, not an identified EOS neuron.
No corrective model or held-out success is claimed. Subsequent control listening
is limited to audibility, as recorded below. This is
qualification of the exercised paths, not an unrestricted ASTRA-READY verdict.

The [selective LoRA hybrid screen](../reports/astra-lora-hybrids-cmp50hx-20261130.md)
is now mechanically complete: complementary 21/175-target groups, eight free
WAVs before sixteen saved-history diagnostics, and exact restoration controls.
The frozen plan was published at `47840992` before its 597.297-second window.
Hybrid A produced 6/13 frames and Hybrid B 9/2 for the two short cases. At the
complete RU-history endpoint A substantially lowers EOS preference; B retains
higher preference. Subsequent human listening found A «Ладно.» and B «Нет.»
normal; A «Нет.» is audible but very fast, with a slight voice change and
possible extra «да»; B «Ладно.» has no voice. Base controls are normal; full
RU controls have no voice. Neither hybrid passes both cases. See the
[exact listening observations](../reports/astra-lora-hybrids-listening-20261130.json).
The outcome is phrase-specific and does not establish a universal early-group
cause or qualified correction. Stress retention, independent-seed reliability
and human assessment of the new development comparison with beta=.35 remain open; the held-out corpus
remains sealed. This GPU authorization is completed, not a reusable budget.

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

The historical source-lab controls remain preserved:

| model | «Нет.» | MGU long |
| --- | ---: | ---: |
| Base | EOS, 11 frames | EOS, 92 frames |
| RU-stress | early EOS, 2 frames | EOS, 68 frames |
| RU-stress-CF | early EOS, 2 frames | early EOS, 2 frames |

These are mechanical EOS observations.  WAV files are not human-assessed by
the runner.  They do not establish a release-quality speech verdict.
The new causal campaign includes a terminal LF in its frozen reference text
(171 versus historical 170 characters). It is not an exact reproduction:
Base MGU has 88 frames, and RU/CF «Нет.» have 3 frames before EOS. The new
comparisons are internally matched; LF alone was not tested as the cause of
the difference. Do not transfer historical counts or listening verdicts.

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
research-only. The new real-model campaign verifies complete-history replay,
nonempty observation evidence, final norm/head reconstruction, no-op parity,
coarse self/donor/random patches, β=1 serialized target equivalence and exact
restoration. Arbitrary neuron/direction corrections are not real-model-qualified
merely because their CPU fixture passed.

## Mechanistic next step

For «Ладно.» after two frames, full RU weights yield raw P(EOS)=0.006490 on
Base history and 0.996885 on RU history; β=.35 reaches 0.682530 on that forced
RU history. This is a counterfactual vulnerability, not a new free β=.35
listening failure. All four free RU/CF own-prefix replays were audited exactly.

The first exploratory layer-6 branch comparison lacked same-site self/random
controls. The subsequent separately authorized campaign below added them,
tested layers 0–5, split prefill/decode/terminal timing, and used complete
three-frame «Нет.» histories. The earlier two-frame prefix is not its final EOS
decision. Input replacement still has a larger bidirectional effect than the
isolated Attention/MLP output swaps on these fixed histories; this does not prove
that Attention is uninvolved or identify where the signal is created.
Do not rank heads/neurons by correlation or delta norm alone. No broad β sweep.

One late-history test shows the layer-6 donor effect is not uniformly
EOS-suppressing, but natural termination frequency remains untested. A promising
selective weight edit still needs free-generation RU/EN, stress/phoneme/prosody,
new listening and the untouched frozen held-out corpus before acceptance.

See the [canonical receipt](../reports/astra-causal-stage1-cmp50hx-20261130.json),
[history matrix](../reports/astra-causal-history-measurements-20261130.json) and
[layer diagnostics](../reports/astra-causal-layer-diagnostics-20261130.json).
Original GPU deadline was 2026-11-30 07:28:59.577880 UTC; the campaign finished
07:23:52.036560 UTC. That authorization is not an ongoing GPU permit.

The subsequent controlled early-layer campaign was separately authorized and
completed at 09:51:43 UTC. Its [receipt](../reports/astra-causal-early-cmp50hx-20261130.json)
and [measurements](../reports/astra-causal-early-measurements-20261130.json)
cover 162 interventions on full saved RU histories. Layers 1–5 show a strong
bidirectional fixed-history effect; layer0 input is an exact negative control.
Timing slices change logits and are consistent with distributed, path-dependent
influence; they do not isolate cache mediation. No correction or speech-quality
conclusion follows. The full 162-row matrix includes every self/donor/random
control. The Base → RU «Нет.» layer-2 random control is not negligible:
P(EOS) 0.999683 → 0.647388, margin change −7.5; one random direction cannot
establish a null distribution. This second GPU authorization is also complete.

The byte-exact free-control packet is at
`.tmp/listening-astra-controls-20261130`: 00 reference; 01–03 Base/RU/CF
«Нет.»; 04–06 Base/RU/CF «Ладно.». The latest user report confirms audible
sound in 00 reference and 01/04 Base; 02/03/05/06 were silent to the listener.
The first report marked 01 silent; the user confirmed that both reports concern
the same folder. Neither report separately assesses Base word completeness,
voice identity or final tails. The [per-file record](../reports/astra-controls-listening-20261130.json)
preserves both observations and byte-verified source/copy hashes. There was no
fade, normalization or regeneration. These are stage1 original-state controls,
not corrected models or early-layer intervention WAVs; their scoped audibility
failure does not change the passed fixed-history audit.

Next, freeze a selective-target hypothesis and its controls before any new
GPU work. No adaptive target was selected in this campaign. A candidate weight
edit must be tested in free generation and on natural endings, stress, phonemes,
prosody, voice identity and the untouched held-out set before acceptance.

## Boundaries and disposition

The source-lab and β tools are not production inference paths.  R1 remains
NO-GO.  No LoRA strength is promoted to a default, no checkpoint is published,
and no final weight edit is authorized by these observations.

# Materialized LoRA projection interventions: first controlled comparison

Status: frozen six-state research campaign completed; subsequent **human
listening failed**. No normal usable short reply among12 candidates;
development pronunciation/stress pass, but group reference-voice fidelity
fails. See the [scoped listening report](astra-targeted-interventions-listening-20261202.json).
**R1 NO-GO**. No production changes, checkpoint exports, broad sweep,
D independent seeds or held-out evaluation.

The [canonical receipt](astra-targeted-interventions-cmp50hx-20261202.json) binds exact local payloads.
[Full compact measurements](astra-targeted-intervention-measurements-20261202.json)
retain all24 free-case observations,120 forced decision metrics, exact edit
identities, realized norms and control checks. The [protocol](../cmp50hx-research/astra-targeted-interventions-20261202.md)
and four-case/three-history plan were published before execution at
`fa7dadccd30035a42233e5ae804d5fc0ddbf0cc5`, plan SHA-256
`9f2823d152587cd986975d6960d45d354815502b5f25108dd7f87b52529c04b2`. Postflight code/report changes are
separate, later commits, not a different generation.

## Execution and integrity

The separate user-approved CMP window started at2026-12-02T15:36:24.304407Z
and lasted **1352.687 seconds (22m32.687s)** including CUDA preflight.
Both jobs exited zero, with no monitor error/resource/timeout stop.

- One resident model process; peak monitored GPU10.125 GiB, RSS4.951 GiB.
- Minimum Windows commit headroom21.644 GiB (`GetPerformanceInfo`), above8 GiB.
- Locked Python3.11.9, torch2.10.0+cu128, Transformers4.57.3, Qwen-TTS0.0.4;
  original source identities and real CUDA operations revalidated. BF16 emulated
  on SM75; no environment installation or global-worker changes.
- Full resident480-tensor scope verified for all six states: only the selected
  exact replacements may differ from full RU. Selected scopes restore to RU,
  then the complete Base state is verified. Hooks/parameter flags restored.
- Three complete16-codebook Base donors,24 free candidates,18 forced
  trajectories,6 post-forced free repeats and1 final Base repeat: **52 total**.
  Each repeat preserves inputs, codes, raw/effective scores, normalized hidden
  and PCM exactly. Base own-history replay and unchanged RU short controls
  also match their historical saved trajectories.
- CPU audit rehashed208 trajectory payload bindings and recomputed935 recorded
  FP32 raw-score rows **exactly**, plus120 paired EOS/KL rows independently in
  FP64 (agreement within1e-5). An initial FP64-vs-FP32 probability assertion
  rejected one1.047054959e-6 arithmetic difference. The auditor now checks the
  actually recorded FP32 operation exactly and separately reports maximum
  FP64 drift; no logits/receipts were changed and no tolerance was enlarged.
- Inventory299 files,25,296,535 bytes. All26 listening source/copy pairs match
  byte counts/SHA-256. No fading, trimming, padding, resampling or normalization.
  GPU returned to11 MiB/0% after exit; completed authorization is not reusable.

## Free generation: frame counts, not spoken-quality verdicts

Every state is anchored at **full RU-stress beta1**. Remove L1 Attention O or
L1 MLP gate means replace its weights with exact original Base BF16 values;
the pair removes both. The unchanged state self-replaces L1 O exactly.
Other tensors, reference (including terminal LF), sampler and case seeds stay
fixed. Free `Нет.` uses seed64; `Ладно.` seed2027; both development cases seed65.
All24 candidates stopped by the original unmodified EOS mechanism.

| State | Нет. | Ладно. | за́мок/замо́к contrast | Natural-ending sentence |
| --- | ---: | ---: | ---: | ---: |
| ru-unchanged | 3 | 2 | 47 | 60 |
| remove-attention | 5 | 2 | 47 | 64 |
| remove-mlp | 5 | 4 | 47 | 64 |
| remove-pair | 11 | 4 | 44 | 66 |
| random-matched-pair | 4 | 2 | 54 | 69 |
| norm-matched-pair | 2 | 2 | 53 | 62 |

The pair changes free Нет. from3 to11 frames (each separate removal gives5);
Ладно. changes2 to4, not the12-frame historical Base trajectory. A length
equal to Base does **not** establish correct Нет., voice or full spoken text.
Subsequent user listening below now assesses the free waveforms; neither
frame count nor EOS is a proxy for pronunciation or usable speech.

## Matched histories: raw EOS/audio log odds and audio-only KL

All rows use identical complete16-codebook histories and exact decoder-input
signatures. Endpoint metrics compare each edited state with **Base on that
same history**, not with a freely diverged Base generation.

| State | RU Ладно., decision2 | RU Нет., decision3 | Base Ладно., decision12 | Audio KL on RU Ладно. / Нет. |
| --- | ---: | ---: | ---: | ---: |
| ru-unchanged | 5.7683 | 8.0568 | -3.9728 | 6.1736 / 8.1112 |
| remove-attention | 4.9073 | 6.8396 | -4.1095 | 6.4737 / 8.4698 |
| remove-mlp | 4.7829 | 6.4689 | -4.0935 | 6.4250 / 8.6591 |
| remove-pair | 4.2852 | 5.3533 | -4.1344 | 6.6368 / 8.9360 |
| random-matched-pair | 5.0367 | 6.9633 | -4.0717 | 6.4841 / 8.5056 |
| norm-matched-pair | 5.8900 | 7.8195 | -3.9755 | 6.1626 / 8.3106 |

Base EOS log odds at those endpoints are respectively **-12.3625, -13.4587,
-1.6743**. The pair reduces the two short-history RU values by1.4831/2.7035,
but they remain strongly EOS-favoring at4.2852/5.3533. Audio-only KL to Base
**increases**, from6.1736/8.1112 to6.6368/8.9360. Thus a scoped causal EOS
effect is measured, not restoration of the Base continuation distribution.
The normal-ending history must be retained: its EOS log odds also change
(-3.9728 to-4.1344), with KL rising .3455 to.3702. No selective-error-only
correction is established. Forced terminal EOS is an artificial history
boundary, not evidence of natural completion.

The one preregistered random group is L0 O plus L2 gate, same projection
types/shapes/count as the L1 pair; it is **not** norm matched or a random-group
population. Realized removal norms: L1 O .420731, L1 gate .798270;
random-group O .343798, gate .829832. Its short EOS reductions .7316/1.0935
are smaller than the selected pair here, but this alone is not statistical
localization or necessity/sufficiency.

The independent same-target random directions use seeds73022/73023.
Realized BF16 norms .411439/.785455 differ from the selected removal norms
by2.2086%/1.6054%, inside the frozen3% bound. They give2/2 short free frames
and small/inconsistent short-history EOS effects (+.1217/-.2373). This
controls for perturbation magnitude in one draw, not all random directions.
Do not equate signed dynamic-gate derivatives with these actual BF16 edits.

Full free-prefill KL is also published for all24 candidates. Its reference is
explicitly **unchanged RU**, not Base; all inputs match at prefill. Later free
differences mix weight and history effects and are not compared as weight-only
causal metrics.

## Listening packet and next decision

Local packet:
`.tmp/base-acceptance/astra-targeted-interventions-cmp50hx-20261202/run-001/listening-targeted`.

- `01-short`:00 reference;01--02 unchanged RU,03--04 Attention removal,
  05--06 MLP removal,07--08 pair,09--10 random group,11--12 norm control.
  Odd/even files are Нет./Ладно.
- `02-development`:same state order; odd/even files are the marked
  `Он произнёс слово за́мок, а затем слово замо́к.` contrast and
  `Ладно, проверка завершена. Теперь можно спокойно завершить работу.`.
- At generation time all candidates were not_assessed. The current human
  observations are now recorded below and in the tracked listening report;
  reference copies have no new quality rating. No prior verdict transfers.

## Human listening: short-response failure and development voice drift

The original two bullets both named the packet root. The user subsequently
corrected the second path explicitly to `02-development`; the first observation
maps to the other paired folder, `01-short`. Preserve this clarification,
rather than treating the two statements as conflicting assessments of one file.

- `01-short`: all12 candidates are brief abnormal sounds or silence; the user
  found **no normal usable reply**. No per-file split of silence versus noisy
  sound was supplied, so none is invented. This includes unchanged RU and
  both selected-pair tracks07/08. In particular,11 codec frames for Нет.
  did **not** become a usable spoken Нет. All six states fail this tested
  short-response gate.
- `02-development`: pronunciation and stress are normal across the folder.
  However, voice identity varies strongly **between tracks**, and the group
  is poorly similar to the reference. This is a group-level voice failure,
  not12 independently named voice failures or a claim that every phrase
  changes voice internally. No per-file ranking, separate full-text/tail
  assessment or sequential-contamination diagnosis was supplied.

The positive pronunciation/stress verdict is retained separately from failed
voice cloning; it is not an overall audio-quality pass. Reference00 copies
have no new quality rating. All26 source/copy WAV pairs and299 frozen
inventory files were rehashed unchanged. The original waveform/PCM/trace and
generation-time not_assessed fields are preserved. The tracked listening
report/canonical receipt own the current gate; compact numerical rows are
explicitly marked as generation-time snapshots.

The causal EOS/logit changes remain measured effects, but they did not deliver
a human-qualified short-speech correction. Do not promote the selected pair
or start independent-seed/held-out expansion based on codec length. Across-track
voice drift does not prove a cache leak, failed restore or a new regression
caused specifically by the edited weights: unchanged RU is also in this packet,
and the user supplied no per-state voice comparison. Further mechanistic work
requires a separately frozen protocol and authorization. No broad search,
reversal of D's failed gate or held-out access follows from this feedback.

## Verification and limitations

Sixty-six focused CPU research checks passed in the locked runtime, including
four postflight fixtures. Configured Ruff passed; targeted Pyright0 errors/
warnings; full-project Pyright0 errors and2 pre-existing fixture warnings.
Two full local suites before the final numeric-auditor regression completed
666 tests each: locked research Python3.11 with CUDA hidden had1 error/8 skips;
dev Python3.14 had1 error/131 skips. Both failures are the previously recorded
`test_registry_lock_file_is_reusable_after_owner_termination` Windows
registry-lock/WinError32 error, with a related unclosed-file ResourceWarning.
Do not report either full suite as passed; no unrelated registry fix was made.

CI initially found an optional NumPy import and Windows autocrlf of the
hash-bound gradient report. Reused the existing optional fixture and pinned
that report LF; no dependency or data hash was weakened. Exact `c99a1759`
CI then passed8/8; later postflight/report HEAD must be checked independently.
Exact generation-report HEAD `d2d18170546572b78639c54b66451af70c7517c7`
subsequently also passed8/8. This later documentation-only listening update
does not inherit that CI verdict. No GPU run or full-suite rerun accompanies
the listening feedback; acceptance-contract validation is rerun.
No local C++ rebuild; C++/production/pins/ABI/QTB are untouched. Full process
restart, new independent-seed reliability, broad random controls, held-out
acceptance, head/neuron localization and a qualified speech correction remain
not_run/not_assessed as applicable.

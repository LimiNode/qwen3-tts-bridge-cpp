# Native β=0.48: Q8_0 and F32 on the same worker

**Development diagnostic.** The [previous comparison](native-b048-development.md)
changed LoRA strength. Here both Talker files come from the same verified
β=0.48 BF16 merge. The [frozen protocol](../acceptance/native-ru-stress-b048-precision.json)
has canonical JSON SHA-256 `0e7c622d5bdfbe00d7a6e9f49d994712f300bcb839cf82064cb70f011dbc055c`
(sorted keys, ASCII JSON, compact separators). It selects rows by source
position, **not** by shuffled listening number. See the [original corpus](../acceptance/native-ru-stress-b048-development.json)
and [Q8_0 receipt](../reports/native-ru-stress-b048-cmp50hx-20261228.json).
No held-out cases, release profile, package, worker, engine or API changes.

## Question and controls

Does the F32 Talker change either of two observed early stops when the native
pipeline, reference, seed and request are otherwise fixed? R01 “Да.” was
inaudible; D04 “Уже?” was cut. The [F32 artifact](../reports/native-ru-stress-b048-cpu-20261228.json)
is exact widening of BF16 weights, not a higher-precision merge. The quantized
file has 267 Q8_0, 37 F16 and 176 F32 tensors. Changing the file may also
change GGML kernels. This tests that combined effect, not rounding in isolation
or equivalence to the Python sampler. The codec stays Q8_0.

| Source | Effective text | Seed | Prior Q8_0 frames |
| --- | --- | ---: | ---: |
| R01 | Да. | 83 | 2 |
| D04 | Уже? | 572441 | 4 |
| D03 | Уже? | 381221 | 9 |
| D01 | Верно. | 381221 | 14 |
| D02 | Верно. | 572441 | 11 |
| R04 | На двери блестел замо́к. | 83 | 27 |
| R06 | Он произнёс слово му́ка. | 83 | 27 |
| R08 | Я пла́чу от боли. | 83 | 26 |

D selects development rows; R selects regression rows. Use the original
effective UTF-8 bytes with no extra normalization or added accent. D03 is
the alternate seed for D04; D01–02 retain the exact preceding requests.
The last three controls sample longer marked prompts on the same seed
as R01. They do not test the different full-strength Talker.

## Execution and decision rules

- Only CMP 50HX in a separately authorized window, one worker at a time,
  ≤30 minutes including launch checks, ≤18 GiB GPU, ≤1 GiB results.
  Require ≥3 GiB disk and ≥40 GiB Windows commit headroom before launch;
  stop below 2 GiB disk or 8 GiB commit. Do not reuse the previous exception.
- Use the exact release worker from `aa2770ec`, engine `130cb99`, ABI 6.
  Bind each Talker separately to the same aligned ICL WAV and transcript
  including final LF. Extract fresh speaker and RVQ data in session 1,
  reload that profile’s manifest in a new worker in session 2. Require
  matching 2,048 speaker values and 226 × 16 reference codes by byte hash.
  Keep the worker defaults, seed only, 2,048-frame limit, 8-frame streaming
  cap, no warmup or adaptive EOS guard, full AR trace enabled.
- Run the two Q8_0 sessions before F32. Compare each request, terminal, all
  16 books, PCM and WAV against the frozen Q8_0 capture. Require identical
  D04 and R01 across repeats and restart in each arm. Abort on identity,
  replay, resource or trace failure. Do not retry or replace a failure.
- Count D01–04 from session 1 and R01/R04/R06/R08 from session 2 only.
  Session 1 ends D04 → R01 → D04; session 2 starts with the original cold
  R01, then three controls, R01 and D04. The four extra requests per arm
  check repeatability, not independent samples.
- Compare code histories from step 0, including EOS as a distinct next
  decision, not an emitted frame. Check logged first-book random draws and
  subsequences on common steps. Record the first difference over all books
  separately from the first differing first-book decision. After the first
  divergence these are free trajectories, not matched-history interventions.
  A partial trace, frame cap, missing PCM or non-natural stop is not a pass.
- Only publish a complete blind packet: eight pairs, R01 and D04 first,
  shuffled within each pair, unchanged WAVs and reference. No speech verdict
  follows from duration, energy, nonzero samples or natural EOS. Require
  human listening for complete words, pronunciation, stress, identity and
  level. Do not transfer a prior listening verdict. R1 remains NO-GO.

## Conditioning rule added before synthesis

The two files also contain the speaker encoder. In the Q8_0 file all 37
F16 tensors belong to `spk_enc`; its other 39 tensors stay F32. After
widening back to F32, 15,813 of 12,001,088 encoder scalars differ from
the F32 file (maximum absolute difference 2⁻²⁵). This compares stored
weights, **not** embeddings. Different kernel choices can also matter.

Keep the [original protocol](https://github.com/LimiNode/qwen3-tts-bridge-cpp/blob/82e4e7a528e9ba483e1031e06386198ab5c8b66f/docs/cmp50hx-research/native-b048-precision.md)
for the strict comparison. Use the same 24 requests for a separate
whole-file question: what changes when switching GGUFs in the stock worker?

- Q8_0 must reproduce the archived speaker and RVQ bytes, requests, draws,
  codes, terminals and audio before F32. Both models must use their own
  correctly bound manifests, identical input WAV, transcript and reference
  codes. Each model's entire conditioning must survive restart unchanged.
- Compare the two independently extracted 2,048-element float32 vectors
  before the F32 restart. Record both hashes, unequal value count, maximum
  absolute difference, L2 distance and cosine similarity. Reject invalid
  shapes, zero norms or nonfinite values. No similarity threshold substitutes
  for exact equality.
- If only the cross-model speaker hashes differ, mark the fixed-conditioning
  comparison **not assessed**. Continue the same sessions for the whole-file
  comparison only, including the blind packet. Never copy a speaker vector
  across manifests. All other abort, resource and listening rules still apply.

## Offline weight and archived trace checks

The [native sampler](https://github.com/LimiNode/qwentts.cpp/blob/130cb99af9ae12d554962fd0920e08fb4268af01/src/sampling.h)
masks EOS for steps 0 and 1. In the archived Q8_0 R01 trace, CB0 was
1733, 362, then 2150 (EOS) at step 2, the first eligible decision.
D04 stopped at step 4. These logs do not include the full distributions.

Compare each row of `talker.codec_head.weight` with its dequantized Q8_0
counterpart using float64 norms. The [pipeline](https://github.com/LimiNode/qwentts.cpp/blob/130cb99af9ae12d554962fd0920e08fb4268af01/src/pipeline-tts.cpp#L1577)
masks the last 1,024 of 3,072 rows except EOS. Compare EOS only with
eligible audio IDs 0–2047, not all other special tokens.

| L2 error | EOS (2150) | Audio median | Audio maximum |
| --- | ---: | ---: | ---: |
| Relative to the F32 row norm | 0.61103% | 0.53234% | 0.58152% |
| Absolute | 0.005605 | 0.004355 | 0.007091 |

For reproduction, reshape each Q8_0 row into 64 blocks of 34 bytes.
Multiply the leading little-endian FP16 scale by the 32 signed int8
values per block in float32. All 3,072 × 2,048 reconstructed values
matched `gguf.dequantize`. The EOS row has the largest relative error,
but 53 audio rows have larger absolute error. This gives **neither the
sign of the logit change nor an EOS probability**. No synthesis, listening
or release conclusion follows from this weight check.

## Results — interrupted CMP 50HX window, 2026-12-29

**No paired result.** [Q8_0](../reports/native-ru-stress-b048-precision-q8-cmp50hx-20261229.json)
reproduced the archive. [F32](../reports/native-ru-stress-b048-precision-f32-cmp50hx-20261229.json)
did not reach `ready`. Neither the fixed-conditioning nor the whole-file
comparison was assessed. No blind packet, new listening verdict or retry.
The earlier Q8_0 listening failures still stand. R1 remains NO-GO.

Run `native-b048-precision-cmp50hx-20261229-001` used the pinned worker
on CMP 50HX only. **Protocol deviation:** the operator waived the 40 GiB
startup reserve for this window only. Admission and live stop both used
8 GiB. Headroom was 15.54 GiB at admission and 14.35 GiB at supervisor
preflight. The supervised job ended after 275.391 s with exit code 1;
sampled peak GPU memory was 4.14 GiB across the window, not a measure
of F32's full footprint. The standing launch rule is unchanged.

### Q8_0 replay

All eight rows matched the frame counts above, effective UTF-8 input,
request fields, 16 codebooks, terminal, PCM and WAV. The four repeat
requests also matched, including after restart. Speaker and reference
RVQ bytes matched the archive. All 12 requests produced nonzero PCM at
natural EOS. The 132 emitted frames and 12 EOS decisions gave 144 logged
CB0 draws; all matched the pinned sampler at their expected subsequences.
The eight distinct rows accounted for 120 frames and 128 draws including
EOS. In particular, R01 still stopped at step 2 and D04 at step 4.
Reproducibility does not establish audibility or word completeness.

### F32 stopped during loading

System commit headroom was 14.71 GiB immediately before the F32 worker.
Its lifetime was 4.563 s. While waiting for `ready`, the inner guard
raised `ValueError: commit reserve` (headroom **below 8 GiB**) and
the harness terminated its worker. No F32 synthesis request was sent.
The failing check raised before updating the lifecycle minima. The
outer monitor separately sampled a minimum of 8.116 GiB and did not
initiate the stop. The exact trip value is unknown. This was a resource
guard, not a reported CUDA out-of-memory or model error.

The last worker line confirms the 480-tensor GGUF header, before the
first completed weight transfer was logged. The [loader](https://github.com/LimiNode/qwentts.cpp/blob/130cb99af9ae12d554962fd0920e08fb4268af01/src/gguf-weights.h#L92)
maps the file read-only. The [first backend block](https://github.com/LimiNode/qwentts.cpp/blob/130cb99af9ae12d554962fd0920e08fb4268af01/src/talker-weights.h#L173)
covers 316 `talker.` tensors. Summing their stored payloads gives
6,966,202,368 bytes (6.49 GiB) for F32 vs 1,850,773,504 (1.72 GiB)
for Q8_0. The [transfer log](https://github.com/LimiNode/qwentts.cpp/blob/130cb99af9ae12d554962fd0920e08fb4268af01/src/weight-ctx.h#L53)
follows allocation and copies. These sizes are **not** per-process
commit measurements. The trace cannot attribute the system-wide drop
to one allocation or establish the minimum headroom for F32.

The two local inventories cover 84 and 12 payloads respectively (eight
shared, 88 unique), including the launch exception, supervisor and guard evidence,
worker lifecycles and all 12 original Q8_0 WAVs. The paired verifier
rejected this incomplete run. Any further comparison needs a separately
authorized window and fresh output directory.

## Results — completed paired precision window, run-002, 2026-12-29

Run `native-b048-precision-cmp50hx-20261229-002` completed on CMP 50HX in
267.844 seconds with exit code 0. This was a single operator-authorized
research exception: the planned Windows commit startup reserve was reduced
from 40 GiB to **20 GiB** for this window only. The live emergency stop stayed
at **8 GiB**. Admission headroom was 29.63 GiB, preflight headroom 29.60 GiB,
and the minimum observed headroom was 16.98 GiB. Peak sampled GPU memory
was 9.39 GiB. The standing research launch rule is unchanged.

Both Talker files loaded with the same Q8_0 codec. All 12 requests per profile
reached `natural_eos` with nonzero PCM; persistent and restart checks passed,
and the blind packet was verified. The last two columns include repeats.

| Talker | selected frames | selected short (≤3) | all-request frames | all-request short (≤3) |
| --- | ---: | ---: | ---: | ---: |
| Q8_0 | 120 | 1 | 132 | 3 |
| F32 | 121 | 0 | 145 | 0 |

These are mechanical observations only, not a speech-quality ranking. The
speaker vectors differ slightly (1,863 values; maximum absolute difference
`9.5367431640625e-07`; cosine `0.9999999999999901`), so the comparison scope is
**whole-file only**. Strict fixed-conditioning equivalence was not assessed.

## Blind listening for run 002

**Both profiles fail listening.** F32 changed the cut “Уже?” at seed 572441
to a normal reply. It made “Да.” audible at seed 83, but the word was still
cut short. Neither profile qualifies for release. R1 remains **NO-GO**.

The user reviewed the blind `listening-precision` packet. Rows below use
the frozen source IDs, not blind numbers. Each column covers eight selected
requests; repeat and restart probes were not separate listening trials.
See the [Q8_0 receipt](../reports/native-ru-stress-b048-precision-q8-cmp50hx-20261229-002.json)
and [F32 receipt](../reports/native-ru-stress-b048-precision-f32-cmp50hx-20261229-002.json).

| Source | Seed | Target | Q8_0 (frames) | F32 (frames) |
| --- | ---: | --- | --- | --- |
| R01 | 83 | Да. | Inaudible (2) | Recognizable but cut (6) |
| D04 | 572441 | Уже? | Cut (4) | Normal (6) |
| D03 | 381221 | Уже? | Normal (9) | Normal (9) |
| D01 | 381221 | Верно. | Stress unclear: е or о (14) | ве́рно (15) |
| D02 | 572441 | Верно. | верно́ (11) | ве́рно (15) |
| R04 | 83 | блестел замо́к | бле́стел (27) | блесте́л (23) |
| R06 | 83 | му́ка | Stress on у (27) | Stress on у (27) |
| R08 | 83 | Я пла́чу от боли. | Normal, as marked (26) | Normal, as marked (20) |

The listener clarified the duplicated number for D02. Both F32 “Верно.”
takes had stress on е; Q8_0 had one unclear reading and one on о. Neither
“Верно.” nor “Уже?” had an explicit mark. “Normal” does not specify the
stress position in “Уже?”. In R04 only “замо́к” was marked; the listener
rated “блестел”, not “замо́к”. R08 means crying, not paying. Voice similarity,
sequential isolation and other unreported criteria remain unassessed.

### What the short replies show

- The user reported silence or a cut on two of eight Q8_0 requests and
  one of eight F32 requests. These are selected examples, not population
  rates. The ≤3-frame check flagged only Q8_0 R01. F32 R01 and D04 both
  lasted **480 ms** (six frames), but only D04 sounded complete.
- All 16 blind WAVs matched their original files by size and SHA-256.
  Decoded sample bytes matched captured PCM and callback byte counts.
  Q8_0 R01 was not digital zero: 160 ms at −61.25 dBFS RMS, versus
  −30.41 dBFS for F32 (full-file s16 RMS relative to 32768). No samples
  were lost when saving or copying the WAVs. This does not locate the
  cause of the perceived cuts.
- First-book draws matched on all 118 shared decisions in the eight
  pairs. R01 already differed at step 0 in book 0 (1733 vs 1721).
  D04 first differed at step 0 in book 5, then at step 1 in book 0
  (749 vs 734), counting from zero. Both trajectories diverged before
  the first eligible EOS at step 2. This is not a comparison of EOS
  decisions on identical histories, nor proof that quantization caused
  either failure.

### End of the captured signal (post hoc)

The two cuts, Q8_0 D04 and F32 R01, ended with first-book code 302,
then EOS (2150). The other 15 books of the final frame differed.
In consecutive 20 ms windows ending at the file boundary (480 mono
samples each), absolute s16 peaks fell from 4,932 to 1 and from 6,120
to 1, respectively. F32 D04, heard as normal, went from 69 to 635.
Both six-frame F32 replies arrived in chunks of 1, 2, 2 and 1 frames.
The drop in R01 is **inside** the final 80 ms chunk, not a missing
callback. The [pinned stream path](https://github.com/LimiNode/qwentts.cpp/blob/130cb99af9ae12d554962fd0920e08fb4268af01/src/pipeline-tts.cpp#L1899)
drains pending rows before retiring a slot.

This does not make 302 a stop token. In the [earlier comparison](native-b048-development.md),
76 of 82 listening requests had complete code histories. The same Q8_0
D04 is a replay, not an independent observation. On full-strength RU-stress,
two unclear replies (D03, A05) ended with 302, but three reported cuts
(D15, D16, R07) ended with 689, 842 and 923 respectively. Do not mask
302 or infer a cause from this small, retrospectively selected pattern.

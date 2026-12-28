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

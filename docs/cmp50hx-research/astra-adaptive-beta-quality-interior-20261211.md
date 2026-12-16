# Quality interior window — β=.40/.45 (2026-12-11)

The [frozen interior stage](astra-adaptive-beta-quality-interior-plan-20261211.json)
completed on the CMP 50HX in 747.4 s including CUDA preflight. The
[receipt](../reports/astra-adaptive-beta-quality-cmp50hx-20261211-run-001.json)
identifies the run, reference, blind packet and its local key. Minimum
observed Windows commit headroom was 16.40 GiB; peak GPU use was 8.87 GiB
and peak runner RSS was 4.76 GiB. Neither job hit a guard.

Each of the [eight quality cases](astra-adaptive-beta-cases-20261206.json)
has two fresh outputs (.40, .45) and two unchanged controls (.35, .49)
from [run-002](../reports/astra-adaptive-beta-cmp50hx-20261206-run-002.json).
The controls retain their original listening record; this is a separate
comparison, not 32 independent new generations.

- Within every group the text, seed, language, token limit and initial
  Talker inputs matched. Both new weight states matched the earlier screen.
- All 32 histories ended at EOS without a mechanical warning. The saved
  16-codebook histories, logits, scores and WAVs were rehashed; codebook
  zero matched the selected Talker tokens before EOS.
- The restored Base matched all 196 target and 284 non-target tensors.
  The before/after Base WAV, PCM, codec history and score files were
  byte-identical. This was a same-process repeat, not a restart test.

## Blind listening pending

The local folder
`.tmp/base-acceptance/astra-adaptive-beta-quality-cmp50hx-20261211/run-001/listening-quality/`
contains the reference (00), eight groups of four randomized clips and a
public text index. All 33 WAVs match their unprocessed sources. The
coefficient key is outside the folder. Compare within each group; no
quality ranking follows from EOS or frame count.

The separate short screen at
`.tmp/base-acceptance/astra-adaptive-beta-cmp50hx-20261206/run-002/listening-screen-interior/`
reuses 24 older recordings in triplets. Tracks 01–06 are the two “Да.”
groups. Record the folder as well as the track number.

The [near-anchor stage](astra-adaptive-beta-quality-20261211.md) at
.36/.37/.38 is prepared, not run, and requires a separate GPU window.
No training, held-out use, checkpoint export or production change.
R1 remains **NO-GO**.

# First-frame divergence is not confined to EOS or to codebook zero

Independent research from PR #339 at `212eafa1`. No corrective weight
configuration is qualified. This CPU result uses real Predictor weights,
saved Talker states and matched codec histories. It is not a GPU repeat,
a free synthesis test or a model qualification. Subsequent
[human listening](astra-codebook-listening-20261203.json) confirms intelligibility
and reference-voice similarity in the four paired samples, with no clear
perceptual deterioration. **R1 NO-GO.**

Read alongside the [independent method audit](astra-codebook-method-audit-20261203.md),
[spectral BF16 measurement](astra-codebook-spectral-cpu-20261203.json) and
[canonical receipt](astra-codebook-cpu-20261203.json).

## What differed before the first residual code?

On the **same healthy Base frame** all variants received the same c0 and,
for each subsequent book, the same observed residual prefix. The only
variable entering the residual Predictor was the normalized pre-c0 Talker
hidden state. We loaded 89 source-verified tensors (the entire Predictor
and c0 embedding); none differs between Base, RU and CF. Table entries
are first-frame KL(Base || variant), in nats. The residual column is the
mean of the 15 conditional KLs, not their sum or a speech score.

| Talker state | Нет.: c0 | Нет.: residuals | Ладно.: c0 | Ладно.: residuals |
|---|---:|---:|---:|---:|
| Base (self) | 0 | 0 | 0 | 0 |
| Global β=.35 | .057 | .027 | .023 | .025 |
| Full RU | 3.817 | .359 | 5.183 | .396 |
| CF | 10.144 | .429 | 10.613 | .425 |
| Hybrid A (late targets) | .262 | .346 | .464 | .417 |
| Hybrid B (early targets) | 2.216 | .065 | 2.125 | .049 |

**A and B reverse order depending on which output is measured.** The
late-target variant looks closer to Base on c0 but farther away on residual
books, for both words. Neither KL is a substitute for listening. The
historical short β=.35 Нет. was rated normal despite 13/15 freely sampled
first-frame residual codes differing from the also normal Base recording.

On the **full healthy** 11/12-frame Base histories, mean residual KL for
full RU is .207/.258, versus .194/.207 for A and .053/.039 for B. Changing
the history can change the conclusion even with weights fixed: on Ладно.
at decision 2 full RU has EOS/audio log odds **−5.031** using the Base
prefix, **+5.768** using the RU prefix. Residual KL at the preceding
frame is .261 vs 3.446 (each against Base on that same prefix).
Excess EOS and corrupted early acoustics are not mutually exclusive;
these results isolate a computational path, not the cause of a perceived
phoneme or voice defect.

## Acoustic control: what can the listener judge?

The [fixed-c0 protocol](../cmp50hx-research/astra-fixed-c0-audio-20261203.md)
fixes the full healthy c0 sequence and duration. It resamples books 1–15
with the **same RNG** and either Base or RU hidden states. Within each
frame the Predictor consumes its own sampled residuals. Between frames
the Talker stays on the archived Base history; the new residuals never
feed back. Do not count these as words generated freely by RU.

Local packet: `.tmp/base-acceptance/astra-codebook-cpu-20261203/run-002/listening-fixed-c0`.

| Files | Text | Purpose |
|---|---|---|
| 00 | Reference | Original reference, unprocessed |
| 01/02, 05/06 | Нет., Ладно. | Original Base / CPU re-decode of the identical complete codes |
| 03/04, 07/08 | Нет., Ладно. | Resampled residuals, Base hidden / RU hidden |

The hidden swap changed 128/165 and 135/180 residual IDs. The repeated
Base-hidden sampling control reproduced the codes exactly. The decoder
control is **not** PCM-exact to the original CMP output: correlations are
.9853/.9784 respectively. Codec computation and reference encoding were
performed on CPU. Reference prepending and proportional trimming follow
pinned Qwen; there is no additional fade, normalization or postprocessing.
The original publication had no human verdict. Subsequent user listening
for the requested pairs03/04 and07/08 reports all four intelligible and
similar to the reference, sounding approximately alike. A possible preference
for03 (Base hidden, Нет.) and08 (RU hidden, Ладно.) is explicitly uncertain
because the phrases are so short. There is no consistent preference for
Base or RU, no equivalence test and no separate new rating of00/01/02/05/06
or dedicated full-text/artifact/tail/isolation criteria. The current
[scoped report](astra-codebook-listening-20261203.json) binds the exact WAVs;
the canonical receipt now records partial_pass, not overall qualification.

The hidden swap's changed residual IDs and measured KL did **not** produce
a clear reported intelligibility or reference-voice loss in this controlled
setting. This weakens a sufficient-cause explanation based on that swap
alone under healthy Base c0/history. It does not exclude contributions
during fully free generation: coarse codes, Talker feedback, histories,
runtime precision and stopping were constrained here. Neither a speech
repair nor restoration of natural EOS is demonstrated. Previous free-RU
listening failures remain valid for their own artifacts.

All13 canonical payload bindings and22 acoustic-manifest files were rehashed
unchanged when recording listening. No new synthesis, GPU, DSP or numerical
evidence change. Frozen local not_assessed fields remain generation-time
snapshots; the tracked listening report owns the current human observations.

## Reproducibility and scope

The [numerical protocol](../cmp50hx-research/astra-archived-predictor-protocol-20261203.md)
was published before analysis. Archived scores are raw CMP Talker scores;
CPU computes the residual Predictor in FP32/eager from exact BF16 weights
and captured BF16 states. Cached sequential and parallel teacher scoring
agreed to maximum absolute logit error **0.000109** (limit .001). No second
label shift. All 96 input file bindings, c0/decision alignment, decoder
inputs and 22 acoustic packet payloads were independently checked.
Both programs were repeated at `91c10a26` in fresh CPU processes.
All numerical rows reproduced exactly (the JSON scope wording differs);
the entire acoustic manifest and all 22 bound files reproduced byte-for-byte.
32 cells cover 140 frames (2,100 book predictions) and 172 Talker decisions;
these are **not independent trials**. No residual target is assigned to EOS.

From the research worktree, set `CUDA_VISIBLE_DEVICES=-1`, then use the
locked source-lab Python with `-E -s`:

```text
scripts/qwen_archived_predictor.py --workspace ROOT --output ROOT/.tmp/base-acceptance/NEW-RUN/archived-predictor.json
scripts/render-qwen-fixed-c0-controls.py --workspace ROOT --output ROOT/.tmp/base-acceptance/NEW-RUN/acoustics
```

The [GPU window 1 protocol](../cmp50hx-research/astra-codebook-window1-plan-20261203.json)
is a different test: signed gates at β=.35, healthy continuations and
normal ending, conditional residual likelihood and a bidirectional mark
contrast on the same listener-qualified audio. It has not been executed
as part of this CPU investigation. Do not remove L1 O/gate based on EOS;
do not promote β=.35, a spectral edit, or either resampled arm. Production
and original checkpoints are unchanged. The final held-out set remains sealed.

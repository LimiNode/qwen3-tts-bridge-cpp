# Finite BF16 test of the three-projection correction

The measured candidate does **not** improve both marked teachers over
global β=.35, and exceeds the protected short-case loss budget on Ладно.
This rejects its numerical admission as a correction; it does not predict
what a listener will hear. Free WAVs and teacher-forced scores answer
different questions. No checkpoint is exported; R1 remains NO-GO.

## What actually changed

At source `5931e39f9c5f1cd0470f4c394528c28a07c64c4c`, the [frozen
protocol](../cmp50hx-research/astra-codebook-window2-plan-20261203.json)
bound the [first-window fit](astra-codebook-fit-cmp50hx-20261203.md).
Starting from the original Base and RU adapter, let
`ΔW_i = (B_i @ A_i) * (alpha / rank)`, computed in FP32. Every LoRA
target uses `BF16(W_base_i.float() + (.35 + x_i) * ΔW_i)`. Only
`talker.model.layers.{0,1,2}.self_attn.o_proj.weight` have nonzero
`x_i = +.05, +.10, +.10` respectively. The other 193 adapter targets
remain at .35; the other 284 model tensors stay unchanged. These are
effective weights in a research process, not a released model.

| O projection | Intended norm | Realized BF16 norm | Cosine to intended | Random-control relative norm error |
|---|---:|---:|---:|---:|
| Layer 0 | .01706 | .04015 | .441 | .63% |
| Layer 1 | .04171 | .07484 | .580 | 1.87% |
| Layer 2 | .03694 | .07258 | .541 | 1.35% |

Reverse uses `-x`; the random control uses one seeded signed row/column
permutation per selected matrix with the same design rank and proportional
spectrum *before* rounding. It is not a claim about rank after rounding,
or a null distribution over controls.

## Did the fitted direction transfer?

Scores below are wrong-minus-correct NLL, in nats, for c0 conditional on
audio plus .3 times the **mean** of the 15 residual NLLs. Positive
absolute margins prefer the intended mark; positive changes improve its
preference. Each comparison uses both marks on the same complete teacher.
The seeds and reference are fixed; the teachers are synthetic.

| Mark | Whole utterance: anchor → candidate | Candidate gain on three positions | Predicted Jx on those positions | BF16 (selected − reverse)/2 |
|---|---:|---:|---:|---:|
| му́ка | +.069986 → +.069980 | +.024256 | +.005640 | +.023509 |
| мука́ | +.116462 → +.104400 | −.030812 | +.001616 | −.002174 |

The absolute margins remain positive for both. The first is essentially
unchanged across the utterance; the second is worse. On the first three
decisions of Ладно., c0 NLL **increases** by .059295 against a .015
non-inferiority budget. On the separate development teacher плачу́, the
whole-utterance combined margin is −.000122 at the anchor and −.004426 at
the candidate: neither shows positive correct-mark preference. This third
teacher was not used for fitting or for deciding which vector to retry.

The final-stressed мука́ violates the preregistered sign comparison even
on the *same* three decisions as the fit (both magnitudes ≥.001). This
warrants one same-vector dynamic-vs-materialized diagnostic. It does not
by itself identify rounding as the cause.

The [completed third window](astra-codebook-dynamic-cmp50hx-20261203.json)
reused exactly the same vector and 18 fully forced runs, with no new
free candidate. Dynamic FP32 delta accumulation still casts activations
to the resident dtype. On the same sampled positions its central effect
is **+.043825** on мука́ versus **−.002174** for the materialized edit;
on му́ка it is **−.006219** versus **+.023509**. Thus changing how the
edit is applied changes the sign, but neither approach recovers both
linear predictions. Dynamic selected full-utterance margins are +.058643
and +.130667: one worsens even as the other improves. Six no-ops and the
final free Base repeat were exact. See the [independent comparison of all
ten axes](astra-codebook-dynamic-cmp50hx-20261203-measurements.json).
Stop this sparse candidate; the results do not rule out other targets or
prove that BF16 rounding alone explains the original synthesis failures.

The reverse control gives full margins +.074304 / +.122428, but its
three-position margins *decrease* for both words. The random-direction
control gives full margins +.064629 / +.098836. None of these controls was
selected for promotion; one reverse or random draw is not evidence of
generalization. In the actual finite candidate, the Ладно. c0 cost also
exceeds .015 when averaged over **all** its emitted frames (+.02123).

## Reproduction and listening

The two sequential jobs on the CMP 50HX completed in **1,449.453 s**,
including CUDA preflight. Peak monitored GPU 9.65 GiB, RSS 4.77 GiB;
minimum Windows commit headroom 22.00 GiB. All four scoped states restored
to the anchor. The final complete Base and original Base trajectory were
verified. The CPU audit checked 220 payload bindings and 1,689 raw score rows
across 55 trajectories, including the final Base repeat. See the [canonical
receipt](astra-codebook-materialized-cmp50hx-20261203.json) and
[full numerical comparison](astra-codebook-materialized-cmp50hx-20261203-measurements.json).
To reproduce the numeric check without GPU:

```powershell
& $researchPython -E -s scripts/summarize-qwen-materialized.py $W1/campaign/results.json $W2/campaign/results.json
```

In the primary checkout, open
`.tmp/base-acceptance/astra-codebooks-cmp50hx-20261203/run-002/listening-beta035-versus-candidate`.
00 is the original reference. Compare 01/02 Нет., 03/04 Ладно., 05/06
му́ка, 07/08 мука́, 09/10 за́мок/замо́к, 11/12 плачу́, 13/14 natural
ending. Odd = unchanged β=.35; even = candidate. Copies are byte-exact;
no DSP. Check the word and stress, voice identity against 00, and whether
the whole phrase ends naturally. The subsequent assessment is recorded below.

### Subsequent human listening

The [per-file assessment](astra-codebook-materialized-listening-20261203.json)
now covers all14 generated tracks: the user listed only05/06 as problematic
and explicitly called the remaining12 normal/correct. In **both**05
(unchanged beta=.35) and06 (selected), final **ка** in му́ка is present on
close listening but strongly attenuated, risking perception as only му.
Record a final-syllable audibility/tail defect, not omitted text, a wrong
stress, or a proven DSP/fade cause. There was no processing in this packet.

Both Ладно. tracks03/04 were normal by this assessment even though the
selected state's c0 NLL exceeded its preregistered constraint. That measured
loss increase is not a demonstrated audible defect here. Conversely, normal
listening on this small corpus does not satisfy the failed numerical
admission or establish candidate superiority. No paired preference was given.

The canonical listening status is **fail** for the shared05/06 final tail,
with positive intelligibility/voice and other per-file criteria preserved.
Reference00, reverse/random controls and dynamic states have no new verdict;
sequential isolation remains unassessed. All23 canonical payloads and15
source/copy WAV pairs were rehashed unchanged. Raw generation-time
not_assessed fields remain historical snapshots. R1 stays NO-GO.

A [separate CPU tail check](astra-final-syllable-cpu-20261203.md) showed
that track 05 is byte-identical to the earlier seed-72 control, and that
the public decoder did not cut any end samples on the five saved histories.
Re-decoding reproduced the terminal energy profile, but there is no
phoneme-level segmentation or identified cause. Do not add a fade or
classify the weak syllable as an omission or early EOS.

### Exploratory Reverse follow-up (archived free WAVs)

The original three-projection correction remains rejected; this does not
exhaust other weight directions. Reverse sets its O0/O1/O2 strengths to
.30/.25/.25, with the remaining 193 targets at .35. Its full-history
му́ка/мука́ margins improve over the anchor and it meets the previously
set **numerical** short-reply bounds. Both three-position margins and the
separate плачу́ margin decline. These conflicting measures motivated a
post-hoc comparison, not another candidate qualification.

The [Reverse receipt](astra-codebook-reverse-cmp50hx-20261203.json)
binds seven free anchor/Reverse pairs and the reference from the archived
W2 run. The local packet is `run-002/listening-beta035-versus-reverse`
under the same artifact root. Odd = global .35; even = Reverse. The pair
numbers preserve the order above. No new generation/DSP; existing random
controls are not included. Candidate quality is not inferred from EOS
or from the likelihood metrics.

On a fresh copy without the derived packet, reproduce by running
`scripts/pack-qwen-reverse-listening.py --workspace <primary-checkout>`
with Python 3.11+. The command verifies the frozen campaign, free traces,
matched cases/prefill, and both source and copy WAV hashes.

The [subsequent Reverse listening assessment](astra-codebook-reverse-listening-20261203.json)
closes this post-hoc comparison without a joint correction. In pair01/02,
only speed/timbre differ;03/04 sound very similar. **Reverse06 improves
the audible final ка** relative to anchor05, but this is not an absolute
defect-free ending verdict. Reverse08 pronounces мука correctly, yet raises
the voice before произнес слово and emphasizes слово; the user prefers
the calmer anchor07 for practical use. Treat this as prosody, not an
incorrect word stress or proven reference-voice loss.

Anchor09 has normal stresses, whereas **Reverse10** renders the second
замо́к as **замОек**. Anchor11 is normal; **Reverse12** adds a weak **ю**
after плачу, near normal but still undesirable. The observer notes it is
less pronounced than older examples; this is not an exact cross-run severity
measurement. Both13/14 are normal. No reference00 or sequential-isolation
rating was given. The reported stress problem in10 includes a distorted
word; do not infer a different stressed vowel from its transcription.

The relative benefit in06 does not compensate these pronunciation defects
or the unwanted prosody in08. Do not advance Reverse to a qualified model.
This is a negative result for this finite correction/control pair, not
proof that all weight-space methods are exhausted. All17 canonical
artifacts,15 source/copy WAV pairs and14 source traces were rehashed
unchanged. No GPU, new audio generation, fade or other DSP was performed.

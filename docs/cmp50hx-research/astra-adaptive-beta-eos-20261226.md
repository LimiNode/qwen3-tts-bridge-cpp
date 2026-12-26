# What changes between short replies and sentences? (2026-12-26)

CPU reanalysis of existing CMP 50HX recordings, not a new experiment.
The [run-003 listening receipt](../reports/astra-adaptive-beta-quality-cmp50hx-20261222-run-003.json)
and [December 6 screen](../reports/astra-adaptive-beta-cmp50hx-20261206-run-002.json)
remain authoritative. No new listening labels, weight changes, audio processing,
GPU run or release decision. **Neither global strength is qualified. R1 NO-GO.**

## A. Listening split

The [recount](astra-adaptive-beta-eos-20261226.json) joins the exact key,
40 distinct WAV hashes and source rows, not their displayed order alone.
See the [original track notes](astra-adaptive-beta-quality-shortlist-20261222.md).
Each triplet means **no issue / acceptable with reservation / defect**.
The last column counts pairs in which .40 was better / .49 better / category tied.
A tie says nothing about acoustic identity or personal preference.

| Texts, each at seeds 83 and 97 | Fixed .40 | Fixed .49 | Paired |
| --- | ---: | ---: | ---: |
| Да., Нет., Ладно., All right. | 8 / 0 / 0 | 6 / 1 / 1 | 2 / 0 / 6 |
| пла́чу, two lock contexts, му́ка, процессор, атла́с | 3 / 2 / 7 | 10 / 1 / 1 | 0 / 7 / 5 |
| All 20 matched cases | 11 / 2 / 7 | 16 / 2 / 2 | 2 / 7 / 11 |

**Post hoc**: selecting .40 for replies and .49 for sentences before synthesis
would select 18 / 1 / 1 on these very same 20 pairs. The reservation is 38
(initial vowel in она); 04 stresses у instead of а in “Я пла́чу от боли.”
(seed 97). This is a selection on known outcomes, not a third arm, independent
validation or an estimated success rate. Never pool repeat listens as new draws.
Length, phonemes, particular words, written stress, language and punctuation
are confounded. [New development test and engineering costs](astra-adaptive-beta-followup-20261226.md).

## B. Two short EOS histories for Да.

Indices start at zero. Compare complete frames only. For each trace,
column 0 equals the saved frame tokens and the selected prefix. EOS 2150
is the extra selection, **not** a fifth frame. All six prefills match, with
empty starting cache. Raw and processed prefill scores match across seeds
at a given strength (.40 and .49).

| Free trajectories, left vs right | First differing frame / book | Values | First CB0 difference | Differing codes through frame 3 |
| --- | --- | --- | --- | ---: |
| 29 vs 30, .40 vs .49, seed 83 | 0 / 0 | 424 vs 842 | frame 0 | 55/64 |
| 31 vs 32, .40 vs .49, seed 97 | 0 / 4 | 689 vs 1807 | none in ten frames | 51/64 |
| .49 vs .50, seed 64 | 0 / 8 | 1918 vs 846 | frame 1 | 51/64 |
| 30 vs .50/64, both warnings | 0 / 1 | 853 vs 627 | frame 1 | 63/64 |

### Decision 4, after four complete frames

P is softmax probability, rank is one plus the number of strictly higher
scores over the full 3,072 entries, margin is EOS minus the best continuation
among IDs 0–2047. Entries show raw → effective, before sampling.

| Source | Frames total | P(EOS) | Rank | Margin | Selected |
| --- | ---: | --- | --- | --- | ---: |
| 29 .40/83 | 10 | .000203 → .000092 | 25 → 25 | −7.875 → −8.750 | 1254 |
| 30 .49/83 | 4 | .993697 → .996826 | 1 → 1 | +5.375 → +5.972 | EOS |
| 31 .40/97 | 10 | .000573 → .000273 | 18 → 18 | −7.250 → −8.056 | 1042 |
| 32 .49/97 | 10 | .000860 → .000435 | 21 → 21 | −6.8125 → −7.569 | 1042 |
| .49/64 | 11 | .001448 → .000766 | 12 → 12 | −6.3125 → −7.014 | 1042 |
| .50/64 | 4 | .999986 → .999997 | 1 → 1 | +13.000 → +14.444 | EOS |

At decision 3 the two warnings were already different. For 30, raw P was
.001903 (rank 18, margin −5.6875), effective .001125. For .50/64 it
was .021682 (rank 7, margin −2.875), effective .018293. Both then jump
to rank 1 **before** filtering, despite sharing only one of 64 prefix IDs.
The .49/64 control eventually sampled EOS at decision 11 at only .0402
effective probability (rank 6); selection is not argmax.

The listener heard silence on 30 (7,671 PCM16 samples at 24 kHz, 0.320 s,
−49.916 dBFS RMS, peak 664), not on 29 (19,176 samples, 0.799 s). Nonzero
PCM does not establish a word. The older .50/64 had low RMS (−47.812 dBFS)
and a mechanical warning, **not** a transferred human silence verdict.

### Sampler reconstruction

The [CPU audit](../../scripts/analyze-qwen-beta-shortlist.py) reconstructs
normal Talker scores, not the random draw or per-processor GPU observations.
The compact archive stores only endpoints. Using the pinned Qwen 0.0.4 and
Transformers 4.57.3 rules reproduces every saved float32 effective vector
(including masks) exactly on all 55 decisions:

1. Repetition penalty 1.05 on distinct past CB0 IDs, once per ID.
2. Minimum two new tokens masks EOS at decisions 0 and 1. Suppress reserved
   IDs 2048–3071 except EOS. Masked EOS has probability zero and null
   effective rank/margin, not a finite continuation score.
3. Temperature .9, then top-k 50 with boundary ties retained (50–52 finite
   entries here). No top-p truncation at 1.0. For instance, 29 at decision
   5 loses EOS at top-k, well after the minimum-length masks expire.

At decision 4 for 30, P goes .993697065 → .993697195 (penalty) →
.993697226 (masks) → .996822190 (temperature) → .996826399 (top-k).
For .50/64 the same sequence is .999985670 → .999986559 → .999986561 →
.999997200 → .999997260. The filters reinforce the preference, not create
it. This is neither a monotonicity result nor a reason to suppress EOS.

The [machine summary](astra-adaptive-beta-eos-20261226.json) lists every
decision, including intermediate probabilities, SHA-256 of each trace,
WAV, score archive and code history. Probabilities are recomputed in
float64, compared with the archived float32 metrics (relative tolerance
3e−6), then shown to nine significant digits. Reproduce in this worktree
using the locked research environment and original local payloads:

```powershell
$workspace = (Resolve-Path ../..).Path
$labPython = Join-Path $workspace '.tmp/source-lab-20261129/venv/Scripts/python.exe'
& $labPython -E -s -B scripts/analyze-qwen-beta-shortlist.py --workspace $workspace --check docs/cmp50hx-research/astra-adaptive-beta-eos-20261226.json --verify-plans
```

Omit `--verify-plans` to skip model-file, plan and follow-up archive
validation. This CPU command never instantiates the model or starts a window.

### Separate matched-history test (prepared, not run)

Free histories differ at frame zero even with matched text and RNG seed.
The [optional crossover](astra-adaptive-beta-replay-plan-20261226.json)
holds the complete 4×16 prefix fixed, not CB0 alone. For seeds 83 and 97
cross .40 and .49 with both corresponding histories; for 64 cross .49
and .50. Seed 97 is the two-success control. The CPU loader validated all
six histories and five pairs of score vectors per history. No causal effect
has been measured by this preparation.

For each recipient, replay its own prefix before the opposite one. Require
the same input records, empty initial cache, all actual book IDs, and
byte-equivalent own raw and effective vectors at decisions 0–4. Compare the
decision-4 raw margins at fixed history, at fixed weights, and the difference
of those differences. Reject partial crossovers. The forced prefix boundary
is imposed **after** ordinary scores are saved; neither its terminal token nor
the prefix audio is natural stopping or listening evidence. This is a separate
guarded diagnostic, not part of either free-speech comparison.

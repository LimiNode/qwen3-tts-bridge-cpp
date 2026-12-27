# Global strength: two different development questions (2026-12-26)

**Update 2026-12-27:** [D completed](astra-adaptive-beta-quality-contrast-20261227.md)
in one approved window. In blind listening, .48 had 10/10 clips without
reported issues, but is not independently qualified. E and the optional
replay have not run and have no queued execution.

**Original CPU preparation (2026-12-26).** The [listening split and EOS
audit](astra-adaptive-beta-eos-20261226.md) motivate two distinct experiments.
Neither is the final held-out set. No winner, new acceptance receipt,
corrective LoRA (#342) change, training, weight export, ABI or production
change. R1 remains **NO-GO**.

## C. Explicit class and independent observations

New plans bind each exact text, language, token cap, seeds and
`utterance_class` (`short_reply` or `sentence`). Missing/unknown classes
fail closed. The runner expands seeds and keeps the class beside each row,
not in the generation inputs; old traces and five-field case identities stay
comparable. Only the three frozen legacy quality stages retain the old
screen-name lookup. “Да!” outside that old list now has the same four-frame
warning as “Да.” when declared a short reply.

- Mechanical: `short_eos_history` at ≤4 complete frames for a short reply
  or ≤2 for a sentence. This is the campaign flag, independent of the
  lower-level trace's generic two-frame diagnostic. Preserve zero frames,
  empty PCM, sub-LSB peak, full scale, token cap or unexpected stop warnings.
- Human: audible speech and pronunciation start separately at
  `not_assessed`. Neither nonzero peak nor mechanical `clear` is an
  audibility or quality result. A quiet complete word can be acceptable;
  **silence, a missing word or a truncated utterance independently block
  advancement**. Keep suspect recordings in the blind packet, without
  normalization, fading, editing, forced EOS changes or retries.
- Record exact words, stress, added sounds, voice, level, pace and ending
  by track before decoding the key. Use clean / reservation / defect, keep
  hard blockers separate, and record ties or uncertainty. Do not rank by
  beta, EOS probability, duration or RMS. No automatic PASS.

## D. Targeted global comparison

[Contrast plan](astra-adaptive-beta-quality-contrast-plan-20261226.json):
one global beta per suite, in order .45, .47, .48. No assumption of
monotonicity, boundary search or extra .46/.005 points. Each group contains
the exact .40 and .49 controls and the three comparison strengths.

| Text | Seeds | Token cap | Archived | New |
| --- | --- | ---: | ---: | ---: |
| Да. | 64, 72 | 128 | 6 | 4 |
| Да. | 83, 97 | 128 | 4 | 6 |
| Он произнёс слово за́мок, а затем слово замо́к. | 83, 97 | 192 | 4 | 6 |
| На двери блестел замо́к. | 83, 97 | 128 | 4 | 6 |
| Я пла́чу от боли. | 97 | 128 | 2 | 3 |
| Она проверила новый процессор. | 83 | 128 | 2 | 3 |

**10 groups of 5 = 22 reused + 28 new** (8/10/10). The two .45 Да.
controls at seeds 64 and 72 already exist in the December 6 screen;
do not regenerate them. The 16 other controls come from run-003.
That includes its silent .49/83 WAV. Archive lookups must match both
pinned ledgers, restored Base, adapter state, generation sources,
reference bytes, transcript including LF, exact cases, trace/WAV hashes
and empty-cache prefill. Require fresh inputs to match that prefill per
case and the new .45 resident state to reproduce all archived target hashes.
Do not discard a bad control or call re-listening another trial.

## E. Independent policy comparison

[Policy plan](astra-adaptive-beta-quality-policy-plan-20261226.json):
new texts at **109 and 127**, no contrast or earlier WAVs. The four short
answers are Иду., Можно?, Стой!, Not yet. The five sentences cover a castle,
a door-lock sense in a new box context, crying, a processor and English.
This is a fixed development protocol, not a way to tune the rule after D.

Generate .40 and .49 on all 18 cases. Blind the 36 WAVs as 18 pairs.
The policy selects .40 on the eight short cases and .49 on the ten
sentence cases **before** any outcome is known. Its score is a projection
of these same paired recordings, not a third sample or a test of live
switching latency. Compare by class, text and seed to both fixed strategies.
No retry. Any blocker in a policy-selected output stops advancement.
Require strictly more clean cases and no more defects than **each** fixed
strategy, and no new stress error versus the paired alternative. Ties
or incomplete assessments are inconclusive. Even a favorable outcome
would need broader development and separately authorized qualification.

The CPU regression check also repacked all four historical quality sets
(16, 32, 40 and 40 tracks). All four public index hashes and all 128
track-to-case/source bindings matched. These are replayed packet entries,
not 128 independent samples.

### Engineering estimate, not a production design

The verified sharded BF16 inventory and rank-16 adapter give the following
lower bounds, excluding allocator, workspace, cache, codec and other models:

- 56 matrices each of shapes 2048×2048, 1024×2048 and 6144×2048, plus
  28 of 2048×6144: 1,409,286,144 target elements, **2.625 GiB** at BF16.
  One extra pre-materialized target bank costs that much, not a full
  second model. A device switch by pointer would require engine support.
- Rank-16 factors contain 17,432,576 elements (33.25 MiB BF16 or
  66.5 MiB FP32). Dynamic low-rank evaluation adds about 1.24% of the
  targeted dense projection MACs, **not** 1.24% wall time: extra kernels,
  memory traffic and small matrix utilization matter.
- Current lab: immutable CPU originals and FP32 factors; merge one matrix at
  a time, cast to BF16, upload, verify and restore from Base. No second
  resident bank. Largest BF16 matrix is 24 MiB. Applying a state transfers
  at least 2.625 GiB to the device; restoring transfers another 2.625 GiB.
  Verification also reads weights back. Never accumulate rounded deltas.

In [run-003](../reports/astra-adaptive-beta-quality-cmp50hx-20261222-run-003.json),
the two admission timestamps are 492.109 s apart. The first 20
`trace.elapsed_seconds` values total 454.625 s. The **37.484 s residual**
covers the whole .40 scope outside timed trajectories: Base checks, apply,
weight validation, setup, hashing, journals and restoration. It is an upper
envelope for one apply within this observed interval, **not** a measured
switch time, TTFA or a prediction for another backend. The observed CMP
peak was 9.40 GiB. New comparison journals separately time scope entry
(Base check + apply), exact weight verification and exit (restore + verify).
They still do not measure production first PCM.

| Mode | First audio and streaming | State and cost |
| --- | --- | --- |
| Fixed materialized | Apply once at load; no switch on warm requests. Stream normally. | One active BF16 bank, no extra branch per token. |
| Adaptive before utterance | Resolve class before prefill. On a change, add the switch to request latency unless safely preselected. Stream after selection. | In-place rematerialization, cached banks or dynamic factors need separate validation. Serialize weight changes and invalidate KV, prompt-derived model state and graph bindings affected by the change. Never change beta mid-request. |
| Adaptive + one retry (hypothesis only) | Hold first audio until the short-EOS gate clears. At 12.5 frames/s, five frames represent about 400 ms of generated audio, not wall time. Once PCM has escaped, never silently restart. | On suspicious EOS **before output**, retain evidence, discard the unexposed attempt, reset caches and RNG, then try at most one predeclared lower beta within the same request budget. TTFA then includes failed generation, switching, and fallback prefill/decode. If no approved lower state, timeout, cancellation or another failure, stop. |

A quiet waveform alone is not a retry trigger. The rule cannot fix a wrong
vowel or guarantee completeness after the gate. Save both attempts; a retry
must not erase the first failure. Revalidate exact weights and streaming
behavior on the actual engine: [earlier measurements](../reports/astra-codebook-materialized-cmp50hx-20261203.md)
show that dynamic evaluation can change even the direction of an effect
relative to rounding merged BF16 weights. GGUF quantization adds another
non-equivalence. None of these modes changes today's production behavior.

## Guarded handoff

The model is original Qwen3-TTS 1.7B Base with 196 RU-stress targets:
FP32 delta `(B @ A) * 2.0`, scaled by beta, added to the original FP32
values then cast once to BF16. Keep aligned ICL, exact WAV and transcript
(including LF), [source sampler](astra-causal-stage1-plan-20261130.json)
and the locked runtime. CPU preparation verified the sharded 480-tensor
manifest, ten auxiliary files, adapter and reference bytes. The two
archived runtime probes match. Recheck on the day of any authorized run.

Each row below needs **separate explicit approval**. D used its approval
on 2026-12-27. No queued execution.
The ignored local supervisor plans are in
`.tmp/base-acceptance/astra-adaptive-beta-quality-cmp50hx-20261211/`
of the primary workspace. No output directory is pre-created.

| Local plan | Work | Plan SHA-256 | Blind shuffle seed |
| --- | --- | --- | --- |
| window-plan-004.json | [D](astra-adaptive-beta-quality-contrast-plan-20261226.json) | `4ad7fbb3ee080d8fae7523f2f285a7a28aa4e6e33563ee215a1da938689303c8` | 20261226 |
| window-plan-005.json | [E](astra-adaptive-beta-quality-policy-plan-20261226.json) | `214d69113b86ca84683bd1ef35446f7880fceff7990e16d872c749465219b9cb` | 20261227 |
| window-plan-006.json | [Optional matched prefixes](astra-adaptive-beta-replay-plan-20261226.json) | `fb85e388de9cac1b701abb01d76a79ce76ad4b50a2e27644bd342c2660869fe2` | none |

Only CMP 50HX, never RTX 4090, one model process. The shared hard deadline
is 1,800 s including isolated preflight. The runner stops new work at
1,500 s to reserve restoration time; D initially reserves 3 × 340 s,
E 2 × 550 s and rechecks measured suite times. Require ≤18 GiB GPU,
≤24 GiB runner RSS, ≥40 GiB Windows commit headroom before **each** job,
≥8 GiB during it, ≥2 GiB free disk and ≤1 GiB new data. Allow at least
3 GiB free before launch to preserve the disk floor. At preparation E:
had only 0.29 GiB free; **disk admission blocked**. Never relax the guards.

Historical invocation for D from the research worktree. The output
directory now exists; do not rerun or overwrite it:

```powershell
$workspace = (Resolve-Path ../..).Path
$labPython = Join-Path $workspace '.tmp/source-lab-20261129/venv/Scripts/python.exe'
$area = Join-Path $workspace '.tmp/base-acceptance/astra-adaptive-beta-quality-cmp50hx-20261211'
$runRoot = Join-Path $area 'run-004'
if ((Get-PSDrive E).Free -lt 3GB) { throw 'Insufficient disk reserve' }
New-Item -ItemType Directory -Path $runRoot -ErrorAction Stop
& $labPython -I scripts/run-source-lab-window.py --plan "$area/window-plan-004.json" --seconds 1800
if ($LASTEXITCODE -ne 0) { throw 'Stop: inspect window and partial evidence' }
& $labPython -E -s scripts/pack-qwen-adaptive-beta.py --workspace $workspace --results "$runRoot/campaign/results.json" --output "$runRoot/listening-quality" --phase quality --seed 20261226
```

For E use 005 and the corresponding seed, not the D packet. For the
optional crossover use 006 and **omit** the packer. No packet after an
interrupted/partial comparison or failed Base check. The same-process
before/after control must match and Base must be restored exactly on
196 targets and 284 non-targets. Provide only the WAV directory and
public index to the listener. Keep key, full scores, 16-book histories,
logs and raw receipts local; publish scoped receipts after actual runs.

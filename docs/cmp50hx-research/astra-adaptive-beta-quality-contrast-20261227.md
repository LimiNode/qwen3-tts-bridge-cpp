# Targeted global LoRA strength comparison (2026-12-27)

[Window D](astra-adaptive-beta-quality-contrast-plan-20261226.json) finished all
50 cells. [Canonical receipt](../reports/astra-adaptive-beta-quality-cmp50hx-20261227-run-004.json).
**Listening pending.** No global winner. This is a targeted development
comparison, not the independent utterance-class test. R1 remains **NO-GO**.

## Coverage and stopping behavior

| Global β | New | Reused | Short-history warnings | Да. frames, seed 83 |
| --- | ---: | ---: | ---: | ---: |
| 0.40 | 0 | 10 | 0 | 10 |
| 0.45 | 8 | 2 | 0 | 9 |
| 0.47 | 10 | 0 | 0 | 8 |
| 0.48 | 10 | 0 | 0 | 12 |
| 0.49 | 0 | 10 | 1 | 4 |

The 28 fresh rows all ended with EOS without a campaign warning.
All 22 controls were reused unchanged: six screen rows for Да. at seeds
64/72 and sixteen from [run-003](astra-adaptive-beta-quality-shortlist-20261222.md).
These are the same observations, not additional independent draws.
The old listener-reported silence at .49/83 is retained and still blocks
the full comparison. No replacement generation, gain, trimming or fade.

On Да. / 83, the newly generated recordings had whole-clip PCM16 RMS
between −32.10 and −29.20 dBFS, versus −49.92 dBFS for the four-frame
control. At decision 4 the effective EOS probabilities in ascending β
order were 0.0092%, 0.1497%, 0.2931%, 0.0254% and 99.6826%.
These are different free histories, not fixed-prefix interventions.
The new points did not reproduce the four-frame warning. Neither audio
level nor a longer history proves that the word can be heard. The
non-monotone durations do not establish a safe cutoff at any strength.

## What to listen for

Each of the ten groups in the public index contains the same utterance
and seed at all five strengths. Rate **01–50** by number before looking
at the key. Use **00** only for speaker comparison. Report silence,
missing words and cut-off endings separately from voice, volume, pace,
insertions, stress and pronunciation. In particular check both senses
of замок, the marked vowel in пла́чу, the processor ending and whether
Да. is actually spoken. A tie is valid. Do not copy previous ratings.

The public index binds the groups; the separate local key binds the
numbered files to their source WAVs and traces by path, size and SHA-256.
All 51 listening copies, including the reference, matched byte for byte.
Keep the key and per-track control matches out of the public packet.
The comparison is blinded by labels, not guaranteed unrecognizable:
a listener may remember an archived recording. Tie any later listening
observations to the exact WAV identities in this receipt.

## Window and integrity checks

One model process on CMP 50HX. CUDA preflight and the contrast job both
returned zero in **1,032.344 s** combined (1,800 s authorized). Commit
headroom was 43.46 GiB at admission; the minimum during the window was
24.71 GiB. Maximum sampled GPU use was 7.66 GiB, runner RSS 4.76 GiB.
No supervisor stop, retry or second window.

All 50 rows matched the frozen text, language, token cap, seed and
empty-cache prefill. The saved frame histories have 16 codebooks; CB0
matches the selected prefix, followed by EOS. The longest identical CB0
run was two frames. Checks covered the original PCM counts and all 200
source bindings (trace, WAV, codes and scores per row). Replaying the
[sampler filters on CPU](../../scripts/analyze-qwen-beta-shortlist.py)
reproduced the saved effective vectors at all 1,397 decisions: 812 new
and 585 archived. This checks the scores, not the random draw.

Base matched before and after the campaign, including the same-process
PCM, codes and score arrays. All 196 target and 284 non-target tensors
were verified. The .45 state reproduced the archived target hashes.
No checkpoint was written. Numbered recordings total 107.64 seconds,
excluding the reference.

| β | Base check + apply (s) | Verify state (s) | Restore + verify (s) |
| --- | ---: | ---: | ---: |
| 0.45 | 7.625 | 31.968 | 2.188 |
| 0.47 | 7.953 | 32.063 | 2.156 |
| 0.48 | 6.937 | 29.250 | 2.156 |

Each row is one measured scope on this research runner, not per-request
latency. Verification reads the resident weights and reconstructs the
expected BF16 state. These times are neither time to first audio nor
the latency of switching precomputed banks in a production engine.
The [independent policy and optional replay](astra-adaptive-beta-followup-20261226.md)
remain separate, unexecuted protocols. No held-out use, release change,
training, checkpoint export or change to #342.

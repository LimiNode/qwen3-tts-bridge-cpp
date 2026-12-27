# Targeted global LoRA strength comparison (2026-12-27)

[Window D](astra-adaptive-beta-quality-contrast-plan-20261226.json) finished all
50 cells. [Canonical receipt](../reports/astra-adaptive-beta-quality-cmp50hx-20261227-run-004.json).
**Listening complete.** β=.48 led this targeted development comparison
with 10/10 clips without a reported issue. This is not independent
qualification or the utterance-class test. R1 remains **NO-GO**.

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

## Blind listening result

The user listened to all 50 numbered WAVs on 2026-12-27. The reference
was not rated. “Clean” means reported normal with no reservation, not
an objective absence of all defects. Italics mark an acceptable take
with a reservation; bold marks a defect. The table joins the exact
WAVs to their cases after listening.

| Group | Utterance / seed | .40 | .45 | .47 | .48 | .49 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Она проверила новый процессор. / 83 | **04** | **02** | 03 | 01 | 05 |
| 2 | за́мок … замо́к / 83 | **08** | *07* | **06** | 10 | 09 |
| 3 | за́мок … замо́к / 97 | **14** | **11** | **12** | 13 | 15 |
| 4 | Я пла́чу от боли. / 97 | **20** | 16 | 18 | 19 | 17 |
| 5 | Да. / 72 | 22 | 24 | 23 | 21 | 25 |
| 6 | Да. / 83 | *28* | *30* | **26** | 27 | **29** |
| 7 | Да. / 97 | 34 | 35 | 32 | 33 | 31 |
| 8 | Да. / 64 | *38* | *39* | *36* | 37 | 40 |
| 9 | На двери блестел замо́к. / 83 | **44** | 45 | 42 | 41 | 43 |
| 10 | На двери блестел замо́к. / 97 | 47 | 49 | **48** | 46 | 50 |

- **02**: initial о in она sounded insufficiently reduced; **04**:
  процессор sounded like процессар. **06, 08, 11, 12, 14 and 44**:
  final замо́к sounded like замоек. **20** prolonged the а in пла́чу.
- **29** had no audible speech. **26** had a pronounced abrupt ending
  despite audible Да.; classify it as a tail defect, not as silence or
  missing speech. **48** faded through -ок so that the final /k/ was not
  heard. That is a perceived loss of part of the word, not evidence that
  the software cut the waveform. The new 26 and 48 had no mechanical
  flags; the early-EOS heuristic does not screen out these defects.
- *07* lengthened and faded the last -ок, but was generally normal.
  *28* and *38* sounded possibly more robotic. *30* had a milder abrupt
  ending than 26, with Да. audible. *36* and *39* had an even milder
  ending and clearly audible Да. No independent voice-identity or
  sequential-contamination result was obtained.

In each cell, the three counts are clean / reservation / defect.

| Global β | Four short replies | Six sentences | Total |
| --- | ---: | ---: | ---: |
| 0.40 | 2 / 2 / 0 | 1 / 0 / 5 | 3 / 2 / 5 |
| 0.45 | 2 / 2 / 0 | 3 / 1 / 2 | 5 / 3 / 2 |
| 0.47 | 2 / 1 / 1 | 3 / 0 / 3 | 5 / 1 / 4 |
| 0.48 | 4 / 0 / 0 | 6 / 0 / 0 | **10 / 0 / 0** |
| 0.49 | 3 / 0 / 1 | 6 / 0 / 0 | 9 / 0 / 1 |

Overall: 32 clean, six reservations and 12 defects (fresh: 19 / 3 / 6,
archived: 13 / 3 / 6). Treating 26 as a reservation instead would give
32 / 7 / 11 overall and 5 / 2 / 3 at .47; it would not change the lead.
On exact matched categories, .48 was better / tied / worse in 7/3/0
comparisons with .40, 5/5/0 with .45, 5/5/0 with .47 and 1/9/0 with .49.
A category tie does not mean identical sound or an explicit preference.

### Re-listening and the archived silence

Run-004 track 29 is byte-identical to run-003 track 30 (.49 / Да. / 83);
the second listening confirms the observation on the same WAV, not
another generation failure. Three of the 16 run-003 controls changed
categories: 17 (old 04, .49 / пла́чу / 97) is now normal after a
reported stress defect; 28 (old 29) is now possibly robotic; 47
(old 20) is now normal after a level reservation. Keep both sets of
notes. A re-listening neither erases an older observation nor provides
another independent sample. The six other reused recordings came from
the December 6 screen, not run-003.

For the audible Да. takes marked with an abrupt or slightly cut ending
(26, 30, 36 and 39), the last 100 ms of the unchanged PCM measured
−28.97 to −23.81 dBFS RMS. Among the four .48 Да. clips, the
last 100 ms measured −55.18 to −44.03 dBFS. These scoped measurements
describe the saved signal; they do not prove why the endings differ
or define a speech-quality or retry threshold.

### Decision

**.48 leads on this corpus**: ten fresh recordings without a reported
issue, including the previously problematic Да. / 83 and замо́к
contexts. The cases were intentionally selected from known problem
phrases, and there is only one listener. This does not qualify .48
for general use or invalidate the independent utterance-class
hypothesis. Prioritize a separately approved follow-up at .48 on new
development texts and seeds; keep the frozen policy comparison
unchanged. Do not select a production default or run the final
held-out set. The archived silence and the missing final consonant
remain separate from cosmetic reservations. R1 stays **NO-GO**.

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

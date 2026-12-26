# Paired quality shortlist: β=.40 vs .49

The [frozen development protocol](astra-adaptive-beta-quality-shortlist-plan-20261220.json)
ran on CMP 50HX on 2026-12-22. The user listened blind to all 40 numbered
WAVs on 2026-12-26. Each seed/text combination has two fresh recordings,
with matched conditioning and sampler. Reference 00 was not scored. The
[canonical receipt](../reports/astra-adaptive-beta-quality-cmp50hx-20261222-run-003.json)
binds the exact files and the local answer key. Neither strength is qualified
for release.

## What the listener heard

Each cell gives the track numbers in **.40 / .49** order, regardless of their
order in the listening folder. Plain numbers mean no reported issue,
*italic* means acceptable with a reservation, and **bold** means a defect.

| Phrase | Seed 83: .40 / .49 | Seed 97: .40 / .49 |
| --- | --- | --- |
| Я пла́чу от боли. | 01 / 02 | **03** / **04** |
| за́мок … замо́к | **07** / 08 | **05** / 06 |
| All right. | 10 / 09 | 11 / 12 |
| Нет. | 15 / 16 | 13 / 14 |
| На двери блестел замо́к. (new) | **18** / 17 | *20* / 19 |
| Он произнёс слово му́ка. | **24** / 23 | 22 / 21 |
| Она проверила новый процессор. (new) | **25** / 26 | 27 / 28 |
| Да. | 29 / **30** | 31 / 32 |
| Ладно. | 35 / *36* | 33 / 34 |
| Она выбрала шёлковый атла́с. | **40** / 39 | *37* / *38* |

- In пла́чу, 03 stretched the а and 04 stressed the у, despite the input
  marking а in both. Neither variant had a reported issue at seed 83.
- The final замо́к sounded like замоек on 05, 07 and 18; 07 also faded on
  that word. The pronunciation was normal in 06, 08 and 17. Both 19 and
  20 rendered it correctly; 20 was quieter.
- On 24, му́ка sounded like муха. On 25, процессор sounded like процессар.
  Their partners 23 and 26 had no reported issue.
- On 30 the listener heard silence, whereas 29 was normal. On 36 the full
  Ладно. was audible, but noticeably quieter; it was not silent.
- The initial о in она sounded insufficiently reduced on 37 and 38; both
  were otherwise acceptable. The listener preferred the reduction in 39
  and 40, but 40 rendered атла́с like айтлась. Track 39 had no reported issue.
- All other numbered clips had no reported issue. No independent verdict
  on voice identity, general artifacts, or sequential contamination was given.

## Interpretation

| β | No reported issue | Acceptable with reservation | Defect |
| --- | ---: | ---: | ---: |
| .40 | 11 | 2 | 7 |
| .49 | 16 | 2 | 2 |

This is a count of the exact 40 WAVs, not an estimated defect rate. By the
three categories, .49 rated better in 7 matched pairs and .40 in 2;
11 shared a category. This is not a tally of explicit listener preferences.
Counting only defect versus no defect, .49 was better in 6 pairs and .40
in 1; the other 13 did not differ by that criterion. The two variants on
03/04 have different defects, not acoustically equivalent outputs.

Across the four seed/text pairs for the two new contexts, .49 had four
clips with no reported issue; .40 had one clean clip, one quiet but
acceptable clip, and two pronunciation defects. For замо́к across both
contexts and both seeds, .49 had no reported issue in all four clips,
while .40 distorted the word in three. The two .49 failures elsewhere
were the wrong stress in пла́чу and the missing audible Да.

### The silent reply

Track 30 is .49 / Да. / seed 83, exactly the sole `short_eos_history`
warning (four complete frames followed by EOS). The 0.320 s PCM16 file
is not digitally zero: whole-clip RMS is −49.92 dBFS and peak is 664
PCM16 counts. That does not contradict the report of no audible speech.
The paired .40 clip (29) was audible and complete, with ten frames; both
strengths produced normal Да. for seed 97. The earlier [.50 warning at
seed 64](astra-adaptive-beta-window2-20261206.md) is a separate observation,
not proof of a monotone boundary. The fresh .40 set had no such mechanical
flags, but it does not establish reliable speech at all seeds.

For level-only observations, whole-clip PCM16 RMS was −25.14 / −28.79
dBFS (19/20) and −29.75 / −34.68 dBFS (35/36). These are corroborating
level measurements, not loudness targets or a speech score. No WAV was
normalized, trimmed, or changed.

### Research decision

.49 leads this listening comparison on pronunciation, but audible silence
on a short reply blocks it as a default. .40 is a useful reliability
control, not a quality-qualified fallback. If another window is approved,
prioritize one or two strengths inside the range against the silent Да.
and the замо́к/процессор contrasts before a broader blind comparison.
Treat silence or unintelligibility as a gate, not a defect to average
away. No further GPU run, held-out use, checkpoint export, training, or
production change followed this listening round. R1 remains **NO-GO**.

The [CPU follow-up](astra-adaptive-beta-eos-20261226.md) splits these
same pairs by utterance class and reconstructs six Да. histories. It
adds no independent listens. The [frozen comparisons](astra-adaptive-beta-followup-20261226.md)
require separate approval; they have not run.

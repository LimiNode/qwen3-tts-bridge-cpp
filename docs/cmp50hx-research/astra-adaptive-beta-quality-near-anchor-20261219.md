# Quality near-anchor window — β=.36/.37/.38 (2026-12-19)

The approved CMP 50HX window completed normally in 1,035.562 s including
CUDA preflight. The frozen near-anchor stage ran all three planned strengths
against the exact archived β=.35 and β=.49 controls. No supervisor guard
fired.

## Mechanical result

- β=.36: 8/8 quality cases completed, all `clear`;
- β=.37: 8/8 quality cases completed, all `clear`;
- β=.38: 8/8 quality cases completed, all `clear`;
- archived β=.35/.49 controls: reused without regeneration;
- total journal: 40 rows, with no mechanical flags;
- minimum Windows commit headroom: 51.21 GiB;
- peak GPU allocation: approximately 9.43 GiB;
- peak runner RSS: approximately 4.77 GiB.

The Base trajectory qualified before the campaign and after restoration.
The final state had zero selected LoRA targets, 196 exact Base targets and
284 exact non-target tensors. This is a same-process restoration check, not a
restart qualification.

## Blind listening packet

The local packet is:

`.tmp/base-acceptance/astra-adaptive-beta-quality-cmp50hx-20261211/run-002/listening-quality/`

It contains the reference and eight groups of five randomized, unprocessed
WAVs. Each group contains the unchanged .35/.49 controls and one recording
for each new strength. The [receipt](../reports/astra-adaptive-beta-quality-cmp50hx-20261219-run-002.json)
binds the key, index and all 41 WAVs by byte count and SHA-256.

## Blind listening (2026-12-20)

The user reviewed 01–40 before unblinding. Plain numbers mean no reported
issue, *italic* means acceptable with a reservation, **bold** means a
reported defect. This preserves the distinction between “quiet but normal”
and a word becoming unintelligible. Reference 00 is not scored.

| Phrase / seed | .35 | .36 | .37 | .38 | .49 |
| --- | --- | --- | --- | --- | --- |
| му́ка / 72 | **02** | **04** | *03* | 05 | 01 |
| Она … атла́с / 65 | 07 | **09** | 06 | 10 | 08 |
| Нет. / 64 | 11 | 14 | 15 | 13 | 12 |
| за́мок … замо́к / 65 | **19** | **20** | **17** | **16** | 18 |
| МГУ … процессор / 65 | **23** | 22 | 25 | 21 | 24 |
| All right. / 65 | 27 | *26* | 30 | 28 | *29* |
| Ладно. / 2027 | 32 | 35 | 33 | 31 | 34 |
| Я пла́чу от боли. / 72 | **36** | **38** | 40 | **39** | 37 |
| No issue / reservation / defect | 4 / 0 / 4 | 3 / 1 / 4 | 6 / 1 / 1 | 6 / 0 / 2 | 7 / 1 / 0 |

Across the 40 clips, 26 had no reported issue, three were acceptable with
reservations and 11 had defects. The packet fails the listening gate. Voice
identity, general audio artifacts and sequential isolation were not graded.

- **му́ка:** 01, 03 and 05 stress у correctly; 03 has a barely perceptible
  flaw. 02 sounds like мулька and fades after му. In 04 only му is clearly
  audible as the sound fades, not a sharp cut. This does not establish an
  omitted codec frame, a decoder crop or premature EOS.
- **Она … атла́с:** 09 sounds like атлась; 10 was the user's preferred
  rendering of both она and атлас. This preference is phrase-specific.
- **замо́к:** only 18 was normal in this group. 16 and 19 sound slightly
  like замоек, 20 more so; 17 sounds like зама́ек.
- **Other contrasts:** 23 stresses the last о in процессор (the input
  leaves it unmarked). All five English replies were acceptable, with 29
  quieter than 26. The а in пла́чу was prolonged in 36 and 38 and less
  so in 39. All versions of Нет. and Ладно. were normal.

### What the waveform can tell us

On the hashed, unmodified 24 kHz mono WAVs, [the existing envelope
measurement](../../scripts/analyze-qwen-final-syllable.py) gives whole-clip
RMS of −32.10 dBFS for 26 and −33.80 dBFS for 29. This is consistent
with the reported relative levels. For му́ка the last 160 ms measure
−54.25 dBFS on 01 (normal), −63.48 on 02 (fades), −36.75 on 03 (minor
flaw), −52.14 on 04 (only му clear) and −33.79 on 05 (normal).
In particular, normal 01 ends *quieter* than 04. These fixed windows are
not aligned to ка. As in the [earlier CPU study](../reports/astra-final-syllable-cpu-20261203.md),
neither an energy threshold nor frame count establishes a missing syllable.
For reproduction, pass the signed little-endian PCM16 samples divided by
32768 to `envelope(samples, 24000)`; no trimming or gain adjustment.

## What changed on repeat listening

The 16 .35/.49 controls match the [original pairs](../reports/astra-adaptive-beta-cmp50hx-20261206-run-002.json)
and [interior packet](astra-adaptive-beta-quality-interior-20261211.md)
by source WAV and trace SHA-256. These are three listens to each control,
not three seeds. In particular:

| Same recording | Original | Interior | Here | Observation |
| --- | --- | --- | --- | --- |
| .35 она | 13 | 06 | 07 | Earlier stress concern; normal this time |
| .49 она | 14 | 08 | 08 | Earlier stress concern; normal this time |
| .49 All right. | 04 | 22 | 29 | Consistently quiet, words acceptable |
| .35 му́ка | 09 | 03 | 02 | Low audibility recurs; the perceived word varies |
| .35 пла́чу | 05 | 30 | 36 | Initially плайчу, then an overlong а twice |

Keep all observations. The change on она cannot be attributed to different
weights or generation. The repeatable .35 issues on замо́к and процессор
were absent at .49 in all three listens.

The near-anchor stage is research-only. No training, held-out use, checkpoint
export, production change or R1 promotion was performed. R1 remains **NO-GO**.

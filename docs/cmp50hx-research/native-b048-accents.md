# Native RU-stress beta 0.48: explicit stress and streamed pauses

One CMP 50HX research window, 2026-12-30. Adding U+0301 changed the
audio codes from the first frame in all five comparisons. It raised the
level of the previously inaudible short reply. **Correct pronunciation
and completeness are still unassessed.** No release default, text rule,
model, EOS policy or SDK behavior changed.

- [Short replies and independent texts](../reports/native-ru-stress-b048-accents-cmp50hx-20261230.json)
- [Installed SDK composition](../reports/native-ru-stress-b048-composition-cmp50hx-20261230.json)
- [Original development and regression listening](native-b048-development.md)

## Short replies

These are source IDs, not blind numbers. Each comparison uses an archived
original and the first new take. Only the combining acute accent changed
in the individual synthesis request. We verified the original WAV and PCM,
seed, cold/warm position, language, voice, runtime and model. The first
four ran with the frontend; R01 used raw text in a separate session.
D01 and R01 were cold. Earlier requests in the new D session also carried
accents, so warm history was not identical. One codec frame is 80 ms.

| ID | Text with added accent | Seed | Text tokens, old → new | Frames, old → new | First-frame codes changed |
| --- | --- | ---: | ---: | ---: | ---: |
| D01 | Ве́рно. | 381221 | 4 → 6 | 14 → 10 | 16/16 |
| D02 | Ве́рно. | 572441 | 4 → 6 | 11 → 14 | 16/16 |
| D03 | Уже́? | 381221 | 3 → 4 | 9 → 12 | 16/16 |
| D04 | Уже́? | 572441 | 3 → 4 | 4 → 6 | 16/16 |
| R01 | Да́. | 83 | 3 → 4 | 2 → 6 | 12/16 |

The accent has token ID 53839. In R01, duration rose from 160 to 480 ms,
absolute s16 peak from 405 to 9472, and whole-file RMS from −61.25 to
−28.61 dBFS. In D04, the last 80 ms still measured −24.63 dBFS. Check
the actual ending: neither more frames nor a natural EOS proves that a
word finished. The unmarked reading of an isolated homograph is not a
test of obeying a user accent. These observations do not identify the
cause of an early EOS or justify adding accents to every short reply.

## Independent set

Ten new texts × seeds 694183 and 927841 produced 20 distinct WAVs
(4–179 frames). The set contains eight explicit readings of two stress
contrasts in the same carrier phrase, six short responses, four
conversational sentences and two long passages. The first request was
cold; the rest used the same worker. Score the heard syllable on each
reading before comparing the four within-seed contrasts. Check omissions,
timing, speaker changes and extraneous speech separately. All PCM is
preserved; only the two long code traces stop at 128 of 166 and 179 frames.

## Single-voice composition

An external MSVC Release client linked the installed SDK at
`f98c7515093db57e8e29f8bfc0b3d887b69e2255`. It used one warmed
native worker, not a mock synthesizer. We replayed both directions of
the QTB capture. The SDK sent an empty instruction. All 20 speech
requests used the cached ICL voice. The 12 output timelines had one
terminal event each. All eight 400 ms pauses contained exactly 9,600
zero samples at 24 kHz. Parent PCM matched the child bytes with just
the requested gap inserted.

| Comparison | Raw, first PCM (ms) | Frontend, first PCM (ms) |
| --- | ---: | ---: |
| Plain, direct / SpeechSession | 189.91 / 187.89 | 180.24 / 182.51 |
| Pause, buffered / SpeechSession | 210.42 / 178.66 | 210.08 / 179.10 |

Within each column, paired routes produced identical PCM and code
sequences. Timings are single observations from the client, not device
latency or a throughput benchmark. With a one-chunk WinMM Mock prebuffer,
both buffered controls emptied the queue at audio position 560 ms
(160 ms of speech plus 400 ms of pause). Estimated gaps were 391.8 and
392.8 ms: time between admissions minus queued audio after the previous
admission. No such event occurred in six streamed pause cases or four
plain cases. The WAVs do not include wall-clock starvation. Physical
playback was not tested.

Five unmarked `Да.` children at seed 83 exactly reproduced the old
low-level codes and PCM. This is separate from queue starvation. A raw
trailing space (token 220) yielded four frames and −27.90 dBFS; the
frontend trimmed spaces around the pause and restored the unspaced
result. This is a sensitivity check, not a whitespace workaround.
For the marked pair at seed 381221, both raw and frontend speech segments
matched standalone D01 and D03 in codes and PCM. Four two-voice calls
were excluded because there was no second prepared voice.

## Limits and handoff

The pinned Q8_0 worker (`aa2770ec`, qwentts.cpp `130cb99`, ABI 6)
ran four sessions sequentially. The extracted speaker and 226-frame
RVQ sidecars matched the archived reference; later sessions reused
them. No MTP, retries or adaptive EOS guard. The supervisor recorded
135.78 seconds, 4,191 MiB peak GPU memory and a minimum Windows commit
margin of 49.19 GiB in its samples. Only the CMP was selected.

All 45 scored syntheses (5 + 20 SDK children + 20 independent) produced
nonzero PCM and natural EOS. The single SDK session warmup, five archived
controls and 12 assembled timelines are not extra scored syntheses.
Neither this count nor byte equality replaces listening or a dedicated
repeat/restart qualification.

The shared inventory covers 271 payloads. The pre-run plan is immutable;
admission and completion are separate records. The local player presents
five blinded pairs, 20 shuffled independent WAVs, four unique rendered
WAVs representing all 12 routes, and the reference. Record preferences
(A/B/tie/neither), heard stresses and defects before unblinding. No
historical verdict transfers to a new take.

# Native RU-stress beta 0.48: explicit stress and streamed pauses

One CMP 50HX research window, 2026-12-30. Adding U+0301 changed the
audio codes from the first frame in all five comparisons. The listener
heard all four marked short-reply stresses and all eight independent
targets as requested. **Short replies still failed listening.** This
does not qualify a release default. No model, SDK or text policy changed.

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
−28.61 dBFS. The user preferred the marked R01; the unmarked original
was inaudible. The listener did not separately confirm completeness
of the marked take. A monosyllable is not a stress contrast.

The other four pairs tied on quality even though the listener reported
different stressed vowels in every pair:

| Source | Unmarked, heard | Marked, heard | Quality of both |
| --- | --- | --- | --- |
| D01, D02 | верно́ | ве́рно | Good |
| D03 | у́же | уже́ | Good |
| D04 | у́же | уже́ | Abrupt endings |

The isolated unmarked homograph admits more than one reading. D04 gained
two frames but retained an abrupt ending. Neither the stress match nor
a natural EOS establishes completeness. These observations do not identify
the cause or justify adding accents to every short reply.

## Independent set

Ten new texts × seeds 694183 and 927841 produced 20 distinct WAVs
(4–179 frames). The set contains eight explicit readings of two stress
contrasts in the same carrier phrase, six short responses, four
conversational sentences and two long passages. The first request was
cold; the rest used the same worker. All PCM is preserved; only the two
long code traces stop at 128 of 166 and 179 frames.

The user rated 19/20 normal. Each seed preserved both directions of
кру́жки / кружки́ and по́лки / полки́: 8/8 marked readings, 4/4 complete
within-seed contrasts, none unassessed. This is separate from the four
diagnostic stress targets. Both long takes were rated normal, not
specifically assessed for voice similarity or a verbatim transcript.

The exception was “Сейчас.”: I07b (927841) produced only a short sound
at four frames (320 ms); I07a (694183) was recognized and rated normal
at eight (640 ms). Both ended at natural EOS. A three-frame alert would
miss I07b; a duration threshold alone is not a listening decision.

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

### Listening and pause boundaries

The user rated three of four distinct WAVs normal. These are four
observations, not 12 independent judgments.

| WAV | User report | Verified signal |
| --- | --- | --- |
| 01 | “Верно”, pause, “Уже”; normal | 400 ms pause after 800 ms; no separate stress score |
| 02 | Normal; no pause perceived | First 160 ms identical to the inaudible R01 control, followed by 400 ms of zeros; the first word was not explicitly confirmed |
| 03 | Normal; slight pause | One continuous text request with no inserted pause |
| 04 | Abrupt “Да”; continuation normal | Raw trailing space; 320 ms first child, then 400 ms of zeros and 1,200 ms of speech |

In 02 the pause may sound like leading silence. This is not a missing
pause in the byte stream. In 04 the final s16 sample before silence was
−2; the last 10 ms measured −71.53 dBFS versus −27.66 dBFS over the
last 20 ms. The signal already falls rapidly **inside** the first
child. There is no large sample jump at the join.

### Offline fade check

The acceptance client saved unprocessed PCM. The interactive playback
example enables terminal processing by default; the WAV example opts in.
Applying the SDK defaults to the whole 04 recording left “Да” unchanged
and added 85 ms of silence after “готов”. To test this particular join,
apply `TerminalFadePostProcessor` only to the first child, finish with
`Completed`, disable completion padding, then append the original pause
and second child. No synthesis or change to the original files is needed.

| Fade on first child | RMS over its last 20 ms | Duration of composition |
| --- | ---: | ---: |
| None | −27.66 dBFS | 1,920 ms |
| 15 ms | −27.69 dBFS | 1,920 ms |
| 40 ms | −34.98 dBFS | 1,920 ms |

The three [blind replay files](../reports/native-ru-stress-b048-tail-offline-20261230.json)
share a byte-identical pause and continuation. Input blocks of 173,
1,920 and 65,536 samples gave identical results per setting. The default
15 ms fade also changed at most one s16 unit per sample on either D04
take. A longer fade can attenuate the vowel, not recreate missing speech.
The user thought all three sounded alike (A: 40 ms, B: 15 ms, C: raw).
There was no clear preference. This is a relative observation, not an
absolute rating of the ending or proof that the files sound identical.

### Longer first-word fades

In this 320 ms “Да”, RMS drops from −24.65 dBFS at 300–310 ms to
−71.53 dBFS at 310–320 ms. Most of the default 15 ms fade falls on
an already quiet tail. A longer linear fade starts earlier in the vowel;
it cannot extend the word. The [second blind comparison](../reports/native-ru-stress-b048-tail-offline-20261230-002.json)
uses the same SDK and first child with no normalization or extra padding.

| Fade | RMS across first word | RMS over last 20 ms |
| --- | ---: | ---: |
| None | −27.90 dBFS | −27.66 dBFS |
| 80 ms | −29.33 dBFS | −41.00 dBFS |
| 120 ms | −31.31 dBFS | −44.53 dBFS |

Each numbered full WAV retains the original pause and continuation.
Its matched listening aid repeats just the first word and pause three
times. These are three versions of one take, not six observations.
The listener described 1 (120 ms) as softer but apparently quieter
throughout the word. They rated 2 (no fade) worst and preferred 3
(80 ms) to 2. They heard no damping in 3 but wanted the softness of 1.
No overall preference between 1 and 3 was specified. The 1.985 dB RMS
difference between these two is consistent with the level observation;
one take cannot establish that word length caused it.

### Matching the word level

The [third blind comparison](../reports/native-ru-stress-b048-tail-offline-20261230-003.json)
keeps the series 2 80 ms control and compares two offline alternatives.
Only the 320 ms first word can differ. The pause and continuation are
byte-identical. The order was shuffled again.

| First-word processing | Whole-word RMS | Last 40 ms RMS |
| --- | ---: | ---: |
| 80 ms control | −29.33 dBFS | −36.90 dBFS |
| Transition to the softer ending | −29.37 dBFS | −40.42 dBFS |
| 120 ms with +1.985 dB gain | −29.33 dBFS | −38.44 dBFS |

The transition preserves the first 240 ms of the 80 ms control and the
last 40 ms of the 120 ms version. Over the intervening 960 samples, mix
the aligned raw and 120 ms samples with weight `t²(3−2t)` on the latter,
where `t = i / 959`. The gain-only alternative scales the 120 ms word by
the square root of the ratio of control energy to its own energy. No
samples clipped. Matching RMS within 0.04 dB does not guarantee matched
perceived loudness.

The listener heard no noticeable difference. In the complete phrase
they tentatively preferred 3 (the 80 ms linear fade), not a clear win
over 1 (level-matched 120 ms) or 2 (the transition). The full WAV for 3
is byte-identical to series 2 variant 3. This is one source take, not
independent evidence across words or seeds. Neither alternative showed
a clear advantage. Keep 80 ms as the simple comparison baseline for
other short replies, not a new SDK default.

For a level-only check, replay each of the six independent short replies
(I05–I07, both seeds) with the SDK's 80 ms linear fade and zero padding
duration. Compare whole-word RMS against its unprocessed PCM. On the
five originals rated normal, attenuation was below 0.02 dB in each case.
On the defective I07b it was 0.87 dB, versus 1.42 dB for the first word
of composition 04. These are measurements, not listening verdicts on
the processed replies. Check consonants and word completeness before
considering broader use.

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

The shared inventory covers the original 271 payloads. The two later
observer records are pinned separately. One complete questionnaire was
matched to all 34 unprocessed WAVs by the original key, size and SHA-256;
repeated prefixes were counted once. The historical control verdicts
remain intact. The offline comparisons are separate from this set.

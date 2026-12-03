# Muted final ка: archived PCM and codec check

The [W2 listener](astra-codebook-materialized-listening-20261203.json) heard
the final **ка** in both **му́ка** clips (05/06) on close listening, but
reported that it could sound like only **му**. This is a final-syllable
audibility issue, not an observed omission. The same issue was reported for
the β=.35 anchor and the selected three-matrix edit. No new listening ratings
or WAVs were produced for this analysis.

## What differed on the same sentence

The comparison uses the exact text **Он произнёс слово му́ка.** All local WAV,
FP32 PCM and complete 16-book code histories were rehashed against frozen
sources. The archived PCM quantizes exactly to each PCM16 WAV. **W2 anchor05
and independent seed72 are byte-identical** in all three artifacts. The
[earlier report](qwen3-tts-lora-beta035-independent-cmp50hx-20261130.json)
called unlisted samples normal as a group, whereas the W2 listener focused
on the tail. These are two scoped observations of the same signal, not
evidence of a new waveform regression. The independent seed65 and Dec 1
refinement seed65 are also byte-identical; count them once.

Terminal RMS is in dBFS, measured backwards from each clip's endpoint on
the unmodified archived PCM. The windows are not aligned to a phoneme.
The low-energy span is consecutive trailing 20 ms windows with RMS more
than 35 dB below the waveform's whole-clip sample peak. It is an exploratory
envelope statistic, **not** silence duration or the duration of ка.

| Clip | 16-book frames | PCM, ms | Final 80 ms | Final 160 ms | Final 240 ms | Low-energy span, ms |
|---|---:|---:|---:|---:|---:|---:|
| W2 anchor05 / independent seed72 | 30 | 2397.25 | −66.05 | −63.48 | −54.56 | 220 |
| W2 selected06, seed72 | 32 | 2557.08 | −53.66 | −53.99 | −54.86 | 420 |
| W2 Reverse, seed72, not heard in the W2 packet | 29 | 2317.33 | −58.17 | −56.25 | −50.74 | 200 |
| Independent / refinement seed65, previously normal | 30 | 2397.25 | −68.14 | −56.17 | −53.04 | 220 |
| Independent seed75, previously normal | 30 | 2397.25 | −58.71 | −52.75 | −51.34 | 80 |

Final 160 ms energy of 05 is 7.31 dB below seed65 and 10.74 dB below
seed75, despite the same total length. Track 06 has a longer low-energy
ending than either historical control, but **more** final 80 ms energy
than both. Thus one fixed RMS cut-off or frame count does not explain both
listener observations. Direct measurements of ка alone would need a
listened/annotated boundary for /k/ and the following vowel in each track;
the archive has no such alignment. Reverse's numbers do not predict how
clear its syllable sounds.

Subsequent [exact-file Reverse listening](astra-codebook-reverse-listening-20261203.json)
does find final ка clearer in Reverse06 than anchor05. This supplies the
previously missing acoustic comparison; it does not turn the envelope
measurements into syllable boundaries or identify their cause. Reverse also
introduces pronunciation defects in other phrases and unwanted emphasis.

## What the public codec actually trimmed

With the locked Qwen-TTS source and verified Base speech-tokenizer assets,
CPU FP32 re-encoded the same reference (220 frames) and decoded the
unchanged saved target codes. The 12 Hz decoder uses 1,920 samples/frame
nominally at 24 kHz. Direct `chunked_decode` was compared with the public
codec's c0-count slice, before applying the generation wrapper's reference
crop. All reference and target c0 codes were positive. In every case the raw
decoder emitted **555 samples less** than the nominal combined frame count;
the public c0-count limit was larger and removed **zero** end samples. The
raw and public outputs were pointwise equal; the generation wrapper then
removed only the proportional **start** of the reference. For 05 this was
479,445 raw/public samples, 421,911 removed from the start, and 57,534
remaining, the exact archive length.

After that start crop the CPU reconstruction matched every archived
duration. CPU vs archive whole-clip PCM correlations were .971–.986; over
the final 240 ms they were .925–.994, not bit-exact across CPU FP32 and
the original GPU runtime. Terminal 160 ms RMS was within .22 dB of the
archive in each case. This reproduces the energy profile from saved codes
and does **not** support a special decoder-wrapper end crop or a later WAV
fade on these samples. The shorter-than-nominal raw length is common to
all arms, including the previously normal controls; the check does not
establish which model component shaped the syllable. All traces show EOS
after 29–32 complete frames; neither that count nor the acoustic finding
establishes pathological early EOS.

No evidence here supports adding another fade, which could further mask a
weak final syllable. If acoustic localization is needed, annotate the final
consonant and vowel in these **existing** files before comparing their
durations, band energies or neighboring codes. Keep correct and audible
word endings as a separate listening criterion for any corrective LoRA.

## Reproduce

From the PR worktree, use the existing locked interpreter and an unused
primary acceptance payload path:

```powershell
$env:CUDA_VISIBLE_DEVICES = '-1'
$researchPython = '../../.tmp/source-lab-20261129/venv/Scripts/python.exe'
& $researchPython -E -s scripts/analyze-qwen-final-syllable.py --workspace ../.. `
  --output '../../.tmp/base-acceptance/astra-final-syllable-cpu-20261203/run-repro/measurements.json'
```

Only the diagnostic JSON is written. It records full source and artifact
hashes, fixed-window and 20 ms measurements, and the raw/public decoder
comparison. The final execution is
`.tmp/base-acceptance/astra-final-syllable-cpu-20261203/run-002/measurements.json`
(41,195 bytes, SHA-256
`2a9c876832454b46ebc71780df64a307e59856d31a72f997444f14e9a02bafb1`).
Its numerical rows and source bindings reproduced the initial execution
exactly; the final execution also verifies the two listened W2 copies.
Diagnostic script executed at SHA-256
`20c035fb701936a2b10d972cb2d4ba7dfa0d3dd2f8dbc6b582c7e645af8d335c`.
Do not treat this CPU analysis as a second listener or a release qualification.
R1 remains NO-GO.

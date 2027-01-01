# Native RU-stress b048: development only

**Protocol frozen before native generation. Development only.** The source
pilot in [#345, window D](https://github.com/LimiNode/qwen3-tts-bridge-cpp/blob/f7e7d92436ab32f75f7bfed5e0eabc0520d7e530/docs/cmp50hx-research/astra-adaptive-beta-quality-contrast-20261227.md)
used in-memory BF16, five selected texts and ten cases. Its listening verdicts
do not qualify a serialized checkpoint, native Q8_0, another voice, or R1.
The control is the existing full-strength split **ru-stress**, not Base,
not the published oracle and not another experimental beta. No change to
the [R1 scope](../beta-release-scope.md), package profiles, held-out tests,
QTB, submodule pins, adapter runtime or product defaults. Release is blocked.

## Read-only preparation

The [conversion record](../reports/russian-stress-native-conversion.json)
pins Base and adapter. The monolith supported by the existing merger is
available on this machine: there is no need to reassemble the shards or
change a source pin. From the working tree, with a CPU-capable research
Python including PyTorch and safetensors:

```powershell
$inputs = @('--base-dir', $Base, '--lab-base-dir', $LabBase, '--adapter-dir', $Lora)
& $ResearchPython -B -I -X utf8 scripts/preflight-ru-stress-b048.py @inputs
if ($LASTEXITCODE) { throw 'Identity or BF16 parity failed' }
```

All variables denote explicit local paths. The script maps CPU tensors,
checks raw BF16 bytes, shapes and names across both layouts and reconstructs
one projection at a time. It does not generate audio or write a checkpoint.
For the source revision use Base `fd4b254389122332181a7c3db7f27e918eec64e3`; for the
adapter use `e644ae00257fdd4db0e51b11057370dff6be8bc2`. Adapter rank 16, alpha 32.
Do not pass 0.96 as the user-facing multiplier: that would apply the
adapter scale twice. Preserve the FP32 sequence, including separate multiplies:

```text
delta = (B.float() @ A.float()) * 2.0
target = (Base.float() + delta * 0.48).to(BF16)
```

The [preflight](../../scripts/preflight-ru-stress-b048.py) pins projections
of the [run-004 records](https://github.com/LimiNode/qwen3-tts-bridge-cpp/blob/f7e7d92436ab32f75f7bfed5e0eabc0520d7e530/docs/reports/astra-adaptive-beta-quality-cmp50hx-20261227-run-004.json).
For independent reproduction, hash canonical JSON (Python
`json.dumps(value, sort_keys=True, separators=(",", ":")).encode()`)
over the following objects:

| Archived object | Original file SHA-256 | Projection |
| --- | --- | --- |
| `base-identity.json` | `16b4867f5ca4092b61b4a58807852ad8adcdc406c833118a26c69de5f84fe9fe` | `tensors` and `auxiliary` separately |
| `results.json` | `afb9a5016908212acf9cad2f7e7a9f3d8a68a549e4aacd2cccd3f997519f38c3` | `adaptive_beta_quality.weights["0.48"].target_sha256` |

**Local CPU dry run, 2026-12-27**: PyTorch 2.10.0+cu128, CPU only, three
threads. All 480 BF16 tensors (15 shards) were byte-identical to the
pinned Base, including the 196 Talker targets and 284 other tensors. Nine
auxiliary files matched in both trees: five conversion inputs and four
speech-tokenizer files. The tenth lab entry is the independently pinned
shard index. All 196 recomputed target hashes matched D. The existing
full-strength checkpoint was rejected by the optional serialized-weight
check, starting with layer 0 down-projection. No weights saved, no native
inference and no transfer of listening evidence. This verifies preparation,
not an acceptance gate.

## Offline build after storage approval

Use a fresh, **non-existing** `$Candidate` under the approved model root and a
new, private `$Run` under `.tmp/base-acceptance/<run-id>/` for JSON/logs.
Reserve at least 16 GiB on the model volume for merged BF16 (~3.86 GB),
F32 GGUF (~7.72 GB), Q8_0 (~2.08 GB) and working space. Do not rely on
overwriting or deleting any prior profile. The verified build used a new
model directory on a separately approved volume.

Use the engine from Bridge's own pin, **not** a performance research tip:
qwentts.cpp `130cb99af9ae12d554962fd0920e08fb4268af01`, GGML `c044c6f03892f9d5e98213b05f8afea1f8b0d3c9`.
Require clean pins. Resolve `$Engine` to that checkout and `$Quantize` to
its CPU Release quantizer built in the recorded MSVC environment. Record
SHA-256 of both tools, quantizer binary and dependencies, Python environment,
build flags, generated files and final pair. The Python converter reads
UTF-8 BPE files. Make each invocation fail closed on nonzero exit; never use
the converter's directory scan, which skips an existing output.

```powershell
if (Test-Path -LiteralPath $Candidate) { throw 'Use an unused profile directory' }
$Merged = Join-Path $Candidate 'merged'
$F32 = Join-Path $Candidate 'ru-stress-b048-F32.gguf'
$Q8 = Join-Path $Candidate 'ru-stress-b048-Q8_0.gguf'
& $ResearchPython -I -B -X utf8 scripts/merge-russian-stress-lora.py `
  --base-dir $Base --adapter-dir $Lora --adapter-strength 0.48 `
  --output-dir $Merged --receipt (Join-Path $Run 'merge.json')
if ($LASTEXITCODE) { throw 'Merge failed' }
& $ResearchPython -I -B -X utf8 scripts/preflight-ru-stress-b048.py @inputs --merged-dir $Merged
if ($LASTEXITCODE) { throw 'Serialized weights disagree' }
& $ConverterPython -I -B -X utf8 -c "import runpy,sys,pathlib as p; convert=runpy.run_path(sys.argv[1])['convert_talker_base']; sys.exit(convert(p.Path(sys.argv[2]), p.Path(sys.argv[3]), '1.7B'))" `
  (Join-Path $Engine 'convert.py') $Merged $F32
if ($LASTEXITCODE) { throw 'Conversion failed' }
& $Quantize $F32 $Q8 Q8_0
if ($LASTEXITCODE) { throw 'Quantization failed' }
Get-FileHash -LiteralPath $F32,$Q8 -Algorithm SHA256
```

Freeze the generated hashes before inference; verify the Talker tensor
inventory, tokenizer metadata, expected quantization mix, codec and loader
pair. Use a separate machine-local profile with explicit U+0301 rendering
and fresh model-bound conditioning. Do not use any existing prepared
`.spk`/`.rvq` sidecars. Do not download files or publish artifacts. Creating a
model is a separate storage operation, not part of a 1 GiB results budget.

## Native artifact and CPU results (2026-12-28)

[Canonical CPU receipt](../reports/native-ru-stress-b048-cpu-20261228.json).
This is a **separate** model and local configuration. The package, original
GGUFs and defaults remain unchanged. CPU synthesis below is a transport and
weight-preparation check, outside the paired corpus. No human verdict, CUDA
execution, real-time qualification or R1 promotion follows from it.

| Artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| Merged BF16 | 3,857,413,776 | `0a3bffde4a27f5b8032f1869086fb7e62a788628f5169698a917f76d7c0b55bd` |
| F32 Talker | 7,720,664,192 | `186132ebfcefa451f0f61a22de0036e6c4a80eb87c49dc0f85742dd1f70f56e4` |
| Candidate Q8_0 Talker | 2,079,448,256 | `ffe0e7858c445654f5b7ae7e4ede1b78d4c282d81be775f923e0bfb6d9cfad20` |
| Unmodified Q8_0 codec | 291,150,624 | `1883beeed99348fc35e23dd225e9082f93f6f8c109330a33d935baa8acdbfd94` |

The on-disk BF16 check matched the expected 196 adapted and 284 unchanged
tensors. The F32 data matched the bitwise widening of every BF16 tensor in
the pinned converter's sorted source order. The converter reported zero
unhandled tensors. The first 5,954,496 bytes (metadata, BPE, tensor directory
and padding) of the Q8_0 Talker were identical to the frozen control, including
151,676 tokens and 151,291 merges. SHA-256 of that prefix:
`6a50041eba5e547a461fe7f16443623486c3641a6386e3c3fc88ebe23508ecf8`.

Of 480 payloads, exactly the 196 named LoRA projections changed relative to
the control. Type counts: 267 Q8_0, 37 F16 and 176 F32. All F32 payloads
matched the corresponding input bytes. Re-encoding every other payload in
bounded row batches through the same pinned CPU `ggml_quantize_chunk`
matched the file byte for byte. This checks serialization and tensor routing;
it is not a second quantization algorithm or evidence that Q8 reproduces BF16
speech. The tensor inventory, tool and runtime hashes, transcripts, resource
measurements and execution logs are indexed by the local `payloads.json`
bound to the receipt.

### Reproduce the local registration

Use Python 3.11.9, torch 2.10.0+cu128 on **CPU** with three threads and
safetensors 0.8.0 for the merge and saved-checkpoint gate. The UTF-8 F32
converter ran with Python 3.11.9, CPU torch 2.8.0, safetensors 0.8.0,
NumPy 2.4.6 and gguf 0.19.0. No production Python packages were changed.
The build used MSVC 19.44.35228.0 x64 and CMake 4.2.3. In a VS x64 shell,
with `$Build` pointing to an unused directory under `.build/`, build
**before** running the merge and conversion commands above:

```powershell
cmake -S $Engine -B $Build -G Ninja -DCMAKE_BUILD_TYPE=Release `
  -DCMAKE_CUDA_ARCHITECTURES=75 -DGGML_CUDA=OFF -DGGML_NATIVE=OFF `
  -DGGML_OPENMP=OFF -DBUILD_SHARED_LIBS=ON -DQWEN_SHARED=ON
if ($LASTEXITCODE) { throw 'Configure failed' }
cmake --build $Build --target quantize qwen -j 3
if ($LASTEXITCODE) { throw 'CPU build failed' }
$Quantize = Join-Path $Build 'quantize.exe'
$Runtime = Join-Path $Build 'runtime'
New-Item -ItemType Directory -Path $Runtime -ErrorAction Stop
foreach ($file in 'qwen.dll','ggml.dll','ggml-base.dll','ggml-cpu.dll') {
  Copy-Item -LiteralPath (Join-Path $Build $file) -Destination $Runtime -ErrorAction Stop
}
& $ConverterPython -I -B scripts/write-qwentts-runtime-manifest.py `
  --runtime-dir $Runtime --backend cpu --engine-commit 130cb99
if ($LASTEXITCODE) { throw 'Runtime manifest failed' }
```

The version exposed by the DLL starts with the short commit `130cb99`;
the full checkout pin remains mandatory. The same frozen Bridge Release
binaries from `aa2770ec8aeb45d59f42c96c3a1f4f2dc52390d8` supply
`$Bin`. Point `$FullStrength`, `$Codec`, `$ReferenceWav` and `$Transcript`
at the unmodified files identified in the development manifest. The
transcript is UTF-8, no BOM, one trailing LF, **no final period**. Do not
copy the old registry text. The [writer](../../scripts/prepare-native-b048-comparison.py)
checks all five inputs and the runtime DLL manifest before creating a new
directory. It does not launch a worker, create weights, download anything or
set a default profile.

```powershell
$Profiles = Join-Path $Run 'profiles-cpu'
& $ConverterPython -I -B -X utf8 scripts/prepare-native-b048-comparison.py `
  --candidate $Q8 --control $FullStrength --codec $Codec `
  --wav $ReferenceWav --transcript $Transcript --bin-dir $Bin `
  --runtime-dir $Runtime --output $Profiles
if ($LASTEXITCODE) { throw 'Registration failed' }
```

Use `-ConfigPath <profiles>/native.local.json -ModelProfile ru-stress-b048`
or `-ModelProfile ru-stress` with `scripts/start-native-play.ps1`,
`-VoiceId b048_aligned_icl` and `-Offline`. The shared `registry.json` contains
only a raw WAV reference, not a prepared cache. To exercise persistence,
select `-VoiceRegistryPath <profiles>/<profile>-prepare.json` exactly once,
then `<profile>-persisted.json` on restart. Never reuse a directory across
backends. These launcher commands are for manual checks; they do not
provide the paired runner's seed and ordering guarantees.

### CPU mechanical checks only

Each Talker with the same codec prepared a fresh 2,048-value speaker vector
and 226 frames of 16 reference books, then loaded its own persisted pair on
restart. Independent speaker and RVQ bytes matched across models. A negative
test using the full-strength publication for the candidate failed before
`ready` with `prepared voice model identity mismatch`, as required.

The candidate alone then ran a raw-WAV A/B/A session and a persisted restart
on an Intel Xeon E5-2696 v3. No warmup or adaptive EOS guard; raw text sent
over QTB, CPU-only DLL, 8-frame streaming cap and
`QWEN_TTS_FULL_AR_TRACE=1`. Every request reached natural EOS with nonzero
24 kHz mono s16le PCM. The three A outputs matched exactly across every code
in all 16 books, the terminal trace, PCM and WAV.

| Request | Seed | Frames | First PCM at client (ms) | Worker synthesis (ms) |
| --- | ---: | ---: | ---: | ---: |
| A: Сегодня | 1000 | 11 | 11688 | 13251 |
| B: Проверка соединения. | 1001 | 28 | 2157 | 6220 |
| A again | 1000 | 11 | 2344 | 3893 |
| A after restart | 1000 | 11 | 11109 | 12680 |

B UTF-8 SHA-256: `57df30e3d7813d16a87c608aed829d27c8fa1b585adf57ea59c3743fc8d2810b`.
This CPU path was slower than real time. There was no control synthesis.
The stored CPU results do not count toward the development matrix.

A separate installed-SDK text-only probe of the frozen inputs preserved
both accent contrasts and produced no development warnings. The counts
case rendered “три билета” and “восемнадцать рублей”. The English dates
regression emitted `unresolved_number` for `12.50` and preserved it verbatim.
Keep that warning and the raw replay separate; do not score unexpanded
input as a model-only pronunciation failure.

## Paired development comparison: frozen protocol

Freeze [the manifest](../acceptance/native-ru-stress-b048-development.json)
before any synthesis. Canonical JSON SHA-256 (same rule as above):
`b87c9b19a4bcd390742b3d2f48d5c669cb099703d1b23cbd3cc414fb95052f80`. Keep it outside the package.
For each of the 12 development texts use both seeds
in manifest order, one row per seed, per model: 24 new WAVs per profile,
48 total. Use the same source-text bytes for both arms. Distinct combining
stress positions define distinct inputs: the only intended text difference
in each minimal pair is U+0301 placement. Compare both profiles on all texts,
including the English diagnostics; do not infer English support from EOS.
Check that пи́ли (drank) contrasts with пили́ (saw, imperative), and бе́лки
(squirrels) with белки́ (proteins). These four explicit contrasts are required,
not optional style preferences. Reject the candidate for a wrong target stress
on either seed. Do not count regression rows toward the 24.

The non-overlap scan covered 24 tracked JSON documents in
`docs/cmp50hx-research/` at #345 `f7e7d92436ab32f75f7bfed5e0eabc0520d7e530`,
plus the [R1 post-merge corpus](https://github.com/LimiNode/qwen3-tts-bridge-cpp/blob/4dc9c38e24fdf0d65cbb0860042854b7670309b0/docs/acceptance/native-r1-aa2770ec-corpus.json).
There was no exact text collision after NFC, case-folding and whitespace
collapse, and no isolated decimal occurrence of either new seed in those
files. This is bounded to that inventory, not the entire training history.
E, replay and the final held-out protocol remain frozen and unexecuted.

Known regressions have their own seed lists. The lab seed 83 on **Да.** is
a probe, not the same RNG stream across engines. Repeat the historical
raw abbreviations at 2/4/14/21/31, watching for three-frame speech; check
each stressed final consonant, elongated vowel and the workshop stress
with and without U+0301. Seed 83 for the English dates and workshop
probes is a new fixed control: the historical launcher had no recorded
seed. Keep the historical Base dates cap as a separate Base gate, not evidence
for either RU profile. There are 17 regression rows per profile. Run paired
diagnostic checks on mismatches separately; do not silently count them
as independent new recordings.

Use one native process at a time, identical worker/runtime/DLL hashes, GPU,
codec, voice, sampler, frontend and request order in each arm. Keep a 2,048
frame cap as the product default; cap the five seeded raw abbreviations at
256 for discovery parity. Keep previous unseeded cases diagnostic.
For each text record the original/input UTF-8 bytes and full effective text
after preparation, warning list and SHA-256 of both; compare before audio.
For development use pinned tts-front with explicit stress; for raw regressions
bypass normalization; preserve combining marks for all explicit cases. Include
the product-path English numbers case and the historical raw replay separately.
Block comparison if the frontend changes a specified stress or already
supplies a grammatical error; preserve that as a frontend finding.

Use the original aligned ICL WAV and transcript pinned in the manifest in both
arms. The transcript ends in LF **without** a final full stop. The historical
native registry uses the same WAV but ends in a period: do not silently reuse
that text. Prepare an isolated WAV-only registry with
`preserve_reference_text_whitespace=true` or record a conditioning mismatch.
Record the actual prompt and prepared-reference hashes separately per GGUF.

Randomize opaque listening IDs independently of synthesis seeds and escrow
the key until every row is rated. Keep byte-identical WAVs; bind raw PCM,
all 16 codebooks where available, WAV, seed, EOS reason, PCM length, cold/warm
latency and runtime logs to each row. Record silence, missed words, shortened
endings, pronunciation, identity and level separately. Missing or partial
speech, wrong voice and hangs block advancement even at natural EOS. A retry
cannot replace a failed take. Score blind ties and uncertainty as such. Keep
persistent A→B→A phrase-history and fresh-restart repeats separately from the
24-pair estimate. For discordances run the matched unquantized native F32
controls separately before attributing anything to Q8; do not compare a
different sampler as if quantization were the only variable.

Separate explicit GPU windows are required; preserve the
existing CMP-only, one-process, timeout, VRAM, disk and Windows commit gates.
Only CMP 50HX, one worker, ≤30 minutes including preflight, ≤18 GiB GPU,
≤1 GiB results, ≥3 GiB disk before launch and ≥2 GiB during, ≥40 GiB Windows
commit headroom at admission and ≥8 GiB during. No RTX 4090 in these windows.
If a matrix does not fit, split by predeclared groups, retain partial evidence,
and do not release an incomplete blind packet. Qualify listening on exact WAV
hashes, then rerun the independent frozen R1 gates. A different scope requires
an explicit release decision; no fallback to Base or change to #342 here.

## CMP 50HX results (2026-12-28)

[Candidate receipt](../reports/native-ru-stress-b048-cmp50hx-20261228.json)
and [full-strength control receipt](../reports/native-ru-stress-cmp50hx-20261228.json).
**Mechanical execution passed; development listening failed; R1 blocked.** Both arms
used the same frozen Bridge worker from `aa2770ec`, engine `130cb99`, ABI 6,
CUDA0, the aligned ICL prompt and the seed-only worker defaults. No MTP
experiment or changes to the production runtime. The recorded execution
plan (including effective texts) has file SHA-256
`efe94f1e148429ce913b7e4ef930f7c60dfd5e5c555659db7c0fc684b93bf8d2`.
There were no development warnings. The English dates warning remained;
the raw replay below is diagnostic, not another development example.

The operator waived the usual 40 GiB admission limit for this window only.
The runner required 32 GiB at admission and retained the 8 GiB stop limit.
Across the 413.766 s Bridge job, headroom at admission was 36.25 GiB,
minimum 26.62 GiB; peak GPU use was 4.29 GiB. Twelve sequential sessions,
control then candidate for each group, one worker at a time. Each model
prepared its own reference once from WAV. Both produced identical 2,048
speaker values and 226 × 16 RVQ codes; each reloaded only its own manifest.
There were no retries, timeouts, frame caps reached or all-zero PCM buffers.

| Group (per profile) | Takes | Full-strength frames | b048 frames | Full-strength ≤3 frames | b048 ≤3 frames |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development | 24 | 1,111 | 1,271 | 7 | 0 |
| Regressions other than raw abbreviations | 12 | 530 | 597 | 3 | 1 |
| Raw abbreviations | 5 | 287 | 479 | 1 | 0 |
| Diagnostic raw English dates | 1 | 119 | 126 | 0 | 0 |
| Persistent A/B/A | 3 | 9 | 54 | 3 | 0 |
| Fresh restart A | 1 | 3 | 14 | 1 | 0 |

All 92 responses reported natural EOS and nonzero PCM at 24 kHz. Neither
proves audible, complete speech. The runner's short-output flag is at most
three frames (240 ms), not an intelligibility score. Among the 41 pairs,
11 controls and one candidate triggered it. Five controls had RMS below
one integer s16 unit. The one very short candidate was raw “Да.”, seed 83:
two frames, RMS 28.36 s16 units; the corresponding control was three frames.
Do not declare the short-response problem solved. The listening results
below distinguish explicit stress from ending and voice checks. No F32
comparison has been run to isolate quantization.

For each arm, A (“Верно.”, 381221) matched its development take, A after B
and A after restart in all 16 books, terminal, PCM and WAV. B (the first
stress position of “пили”, same seed) differed from A. Reproducibility
also reproduces a short output. Each arm retains 43 complete AR histories;
both long development takes and the prepared dates case exceed the trace
limit, with only the first 128 frames of codes available for each. WAV and
PCM are complete for all 46 requests per arm.

With tracing enabled, over the 38 non-first requests per profile in the
paired groups, median client time to first PCM was 187 ms for each.
Total client request time divided by total audio duration was 0.321
(control) and 0.314 (candidate). Different trajectories, lengths and short
endings make these descriptive only, not a speed comparison.

Each receipt binds the original 46 WAVs and a per-profile inventory of
275 payloads, including raw PCM, codes, logs, requests and the local mapping.
The blind packet has 24 development pairs and 17 regression pairs plus a
reference in each folder. Copies were checked against the originals by
SHA-256. No ordering key, audio or user reference was published. Do not
transfer observations between arms, or from the CPU and BF16 runs.

## Blind development listening (2026-12-29)

**Both profiles fail listening.** The user reviewed all 48 development WAVs
before seeing the assignments. The archive key, each copied WAV, the source
WAV and its receipt hash agreed. The tables use source rows in
`takes/development/<profile>/NN.wav`, **not** shuffled listening IDs.
Each receipt binds the private listening file list by hash. The 17 regression
pairs are assessed separately below. Diagnostics, history and restart were
not rated.

| Observation, out of 24 per profile | Full RU-stress | b048 |
| --- | ---: | ---: |
| No audible sound reported | 6 | 0 |
| Only an unintelligible sound | 2 | 0 |
| Isolated fragment or truncated speech | 3 | 1 |
| Any of the three above, mutually exclusive | 11 | 1 |
| Of those, not flagged by the ≤3-frame screen | 4 | 1 |

These are descriptive categories, not a score for overall quality. On this
narrow measure 11 pairs had a problem only in the control, one only in b048
and 12 in neither. In particular, b048 still cut “Уже?” at **four frames**
(320 ms, seed 572441). For the control, even 26 frames did not guarantee
a complete “белки́”. All of these responses had natural EOS. The six reports
of silence refer to perception, not digital zeros. Neither the EOS flag nor
the three-frame screen can stand in for listening.

| Source WAV | Seed | Input / target | Full RU-stress | b048 |
| --- | ---: | --- | --- | --- |
| 01 | 381221 | Верно. | Inaudible | верно́ |
| 02 | 572441 | Верно. | верно́ and an unclear sound | верно́ |
| 03 | 381221 | Уже? | Unintelligible sound | у́же |
| 04 | 572441 | Уже? | “Уже” heard; stress unspecified | Clearly cut |
| 05 | 381221 | Absolutely. | Inaudible | OK but quiet |
| 06 | 572441 | Absolutely. | Only “А” | Reported “Апсалютный”; pronunciation concern |
| 07 | 381221 | Ready now? | Inaudible | Possibly “реади нал”; uncertain |
| 08 | 572441 | Ready now? | Unintelligible sound | “видинал”, possibly “реади нал”; uncertain |
| 09 | 381221 | пи́ли | Inaudible | First и (clarified) |
| 10 | 572441 | пи́ли | First и | First и |
| 11 | 381221 | пили́ | Inaudible | Second и; listener asked about meaning |
| 12 | 572441 | пили́ | Second и | Second и |
| 13 | 381221 | бе́лки | Stress on е | Stress on е |
| 14 | 572441 | бе́лки | Stress on е | Stress on е |
| 15 | 381221 | белки́ | Cut at “произ” | Stress on и |
| 16 | 572441 | белки́ | Cut at “белк” | Final stress (proteins) |
| 17 | 381221 | ru-cases | Normal | Normal |
| 18 | 572441 | ru-cases | Normal | Normal |
| 19 | 381221 | ru-counts | Normal | Normal |
| 20 | 572441 | ru-counts | Normal | Normal |
| 21 | 381221 | en-abbreviations | Inaudible | Text OK but quiet |
| 22 | 572441 | en-abbreviations | Normal | Normal |
| 23 | 381221 | ru-long | Voice changed around 13 s, brief singing, then “до ближайшего поселка…” in the new voice; text complete | Normal |
| 24 | 572441 | ru-long | Reported ветра́ in “скорость ветра” | Normal |

All eight explicit target readings on b048 matched the supplied U+0301
positions. Four were confirmed on the control; the other four were missing
or incomplete, **not** four demonstrated stress reversals. Both b048
long takes were rated normal, but all four short Russian takes had a
reported issue. Those two prompts were sent unmarked. In particular,
“Уже?” alone does not distinguish “уже́” (already) from “у́же” (narrower).
The reported initial stress is not a failure to follow an explicit mark.
The user expressed uncertainty about
hearing English. “Normal” is the listener's overall impression, not a check
of every criterion or a speaker identity certification. These observations
do not establish the cause of the cut or voice change.

## Blind regression listening (2026-12-29)

**Both profiles fail regression listening.** The user assessed all 34 WAVs
before learning the assignments. Neither profile produced a recognizable
“Да.” (seed 83). On four other inputs the user reported missing,
unintelligible or incomplete speech only on full RU-stress. Conversely,
the user heard almost “МУ” for МГУ on b048 at seed 4, but not on full.

| Observation, out of 17 per profile | Full RU-stress | b048 |
| --- | ---: | ---: |
| No audible sound reported | 2 | 1 |
| Only a strange short sound | 2 | 0 |
| Word cut short | 1 | 0 |
| Any of the three above, mutually exclusive | 5 | 1 |
| Of those, not flagged by the ≤3-frame screen | 2 | 0 |

R and A identify **source** WAVs in `takes/regression/<profile>/` and
`takes/abbreviations/<profile>/` respectively. The [frozen inputs](../acceptance/native-ru-stress-b048-development.json)
and seeds match the two requests in every pair. We checked the blind mapping,
listening copies, receipt-bound WAVs and raw PCM. “Normal”
is a general observation, not an itemized stress or identity assessment.

| Source | Seed | Target | Full RU-stress | b048 |
| --- | ---: | --- | --- | --- |
| R01 | 83 | Да. | Strange short sound (3 frames) | Inaudible (2 frames) |
| R02 | 83 | за́мок / замо́к | Normal | Probably normal; possible very faint defect on the second word |
| R03 | 97 | за́мок / замо́к | Normal | Normal |
| R04 | 83 | блестел замо́к | Quiet; no further rating | “бле́стел” instead of “блесте́л” |
| R05 | 97 | блестел замо́к | Normal | Normal except for a short breath after “замок” |
| R06 | 83 | му́ка | Stress on у | Stress on у |
| R07 | 97 | му́ка | Cut to “му” (22 frames) | Stress on у |
| R08 | 83 | пла́чу | Inaudible | Normal |
| R09 | 97 | пла́чу | Normal but quiet | Almost normal; а a little long |
| R10 | 83 | мастерской | Normal | Normal |
| R11 | 83 | мастерско́й | Normal | Normal |
| R12 | 83 | English numbers and dates | Generally normal; strong fade on the minutes | Generally normal; strong fade on the minutes |
| A01 | 2 | МГУ, USB, GPS, процессор | Inaudible | Normal |
| A02 | 4 | Same text | Normal | Г almost absent (“МУ”); otherwise normal |
| A03 | 14 | Same text | Normal | Normal |
| A04 | 21 | Same text | Normal | Normal |
| A05 | 31 | Same text | Strange short sound (4 frames) | Normal |

R04 marked only “замо́к”, not “блестел”. The latter is a reported stress
error on an unmarked word, not evidence that the explicit accent was ignored.
In R12 the listener referred to “45”. The source was `14:35`; both workers
received “fourteen hours thirty five minutes”. What number was actually
spoken remains unverified. The last second of mono s16le PCM was 2.9 dB
quieter than the preceding second on full and 4.6 dB quieter on b048
(20 log10 of the RMS ratio, 24,000 samples per window). This measures
level, not which words were audible. The unresolved `12.50` warning is a
separate frontend finding. The raw diagnostic was not in the listening set.

### Same first two frames, different stop decision

Of the 82 paired requests, 81 WAV byte sequences were distinct. Full-strength
R04 and R08 (request IDs 4 and 8) had distinct input hashes, 12 and 9 text
tokens respectively, and the same seed 83. Both traces show the same **two frames across
all 16 codebooks**, then EOS (2150) at sampling step 2. Their original
160 ms WAVs already matched before copying (SHA-256
`345d845fb1a456cd2265842829b0b119b168808fc4305cea7977d558f3c5557b`).
Only 80 of 3,840 samples were nonzero, with peak magnitude 1 in s16.
Keep the separate reports: R04 was “quiet”, not confirmed silence; R08
was inaudible. R04 is not a confirmed success either.

Full-strength R06, also seed 83, has the **same 32 initial codes**, but at
step 2 it sampled 619 instead of EOS, continued to 27 frames and the listener
heard “му́ка”. The common prefix is not sufficient to predict the failure.
The different texts still condition generation. This does not isolate a
cause, implicate quantization or establish a cache error.

### Decision

There were four regression pairs with a problem in the three categories
above only on full (R07, R08, A01, A05), one on both (R01), none only on
b048 and 12 in neither. Keep this selected regression set separate from
the 24 development pairs. Across the two folders the descriptive totals
are **16/41 full vs 2/41 b048** for these reported problems, not the
mechanical **11/41 vs 1/41** short-output counts or a general quality
score. The two b048 cases in this count were “Уже?” (4 frames) and “Да.” (2 frames).
No retry replaced either. The two listening sets are complete; diagnostics,
history and restart were not rated. Neither candidate qualifies for release.

The [explicit stress and streaming follow-up](native-b048-accents.md)
retains these controls and evaluates new takes separately.

# R1 local integration: composition, frontend and short replies

This is a Windows x64 engineering check, not a model or release receipt.
**R1 remains blocked.** No new inference, physical audio device, remote CI,
published branch, default model, Git submodule pin or QTB protocol change.

## What was combined

The local integration tree `db0d19573d9ef1dcb82fbb69f873296218363837`
(commit `33fbc38d`) combines these Bridge revisions:

| Work | Local input | Meaning |
| --- | --- | --- |
| #346 | `136ebd01` | Client lifecycle and request admission; included in #349 |
| #347 | `da2012c7` | Frontend-free builds |
| #348 | `ca3a7fe7` | SDK and first use |
| #349 | `f98c7515` | Four local commits beyond `19cb39f6`; standard SDK, bounded streaming, async session and docs |
| #350 | `d7c192cb` | Five local evidence commits beyond `9ad8dc2d`; no model promotion |

Local follow-ups, **not** changes to those published drafts:

- `2da302dc`: make the actual Windows registry lock owner exit rather
  than terminating a virtual-environment redirector.
  `e00b1aa9`: keep the in-package dependency report relocatable.
  `807b16a8`: installation guide links.
- `0a3b0f75` incorporates `268ff34e` to synchronize native test diagnostics
  on stderr independently of stdout. `cbe59dab` drains asynchronous help
  output before process exit. Before that fix, 16 of 32 direct probes
  lost help. Afterwards, both help flags passed 24 repeated CTests and
  32 direct invocations. No protocol output is allowed on stdout for help.
- `a38eb546` releases playback-animation state when the runtime closes.
  The retained-callback test failed before the weak ownership change and
  passed five repeats afterwards. A retained downstream callback can still
  forward PCM without retaining the old runtime or firing its diagnostics.
- `ad3f4830` adds optional local audio markers to the high-level session.
  Rebuild applications against a matching SDK: `SpeechOptions` changed
  layout. No added PCM fields, wire messages, synthesis flags or per-request
  callbacks for ordinary speech. No second SDK binary for tags.
- `01aa7e53`: install the debugger file referenced by the exported MSVC
  JSON target and remove the duplicate install rule for `playback.hpp`.
  The external consumer now checks installed interface sources.

## Windows verification

MSVC 19.44, Visual Studio 17 2022 x64 generator, CMake 4.2.3, Release,
C++17, Python 3.11.9 mock worker, test hooks on. Each revision passed 250
CTest executions in seven configurations, counting repeated tests across
configurations. These are complete runs, not a sum of rerun failures.
Zero failures or skips; build and CTest exit 0. Times in seconds.

| Build | Examples | Frontend | Extra target | CTest | `ad3f4830` | `01aa7e53` |
| --- | --- | --- | --- | ---: | ---: | ---: |
| default | on | on | — | 46/46 | 53.55 | 50.99 |
| raw | on | off | — | 44/44 | 50.77 | 53.80 |
| no-examples | off | on | — | 26/26 | 21.07 | 20.96 |
| raw-core | off | off | — | 24/24 | 23.70 | 20.05 |
| native | off | on | worker + fake ABI | 31/31 | 52.88 | 58.76 |
| anim | off | on | animation | 29/29 | 31.31 | 24.01 |
| anim-player | on | on | animation | 50/50 | 57.33 | 54.43 |

The default and raw builds were installed to fresh paths with spaces.
Both the standard and compatibility targets passed in external consumers
on each install (2/2). Earlier Python checks on the same Python sources:
526 tests, 19 skips, no failures, Ruff and Pyright clean. The skipped
checks are not counted as passes.

**Startup variability is unresolved.** Native attempts before the final
full run passed 28/31 and 26/31 (exit 1). The three common failures were
stdio readiness and session/client start. The latter run also failed on
cached native client start and timed out in stdout integrity. An external
animation probe failed once at start as well. A separate three-start
Python mock probe then observed 313, 266 and 328 ms to ready. The same
binaries passed the full run and three animation repeats with unchanged
timeouts. This does not isolate a cause or qualify a heavily loaded host.

## Two local packages, two source revisions

These are engineering previews, not a clean-host result or release.
Do not add the two sizes and call that a working distribution.

| ZIP | Files | ZIP bytes | Unpacked bytes |
| --- | ---: | ---: | ---: |
| `r1-sdk-msvc-x64-01aa7e53.zip` | 103 | 5,470,926 | 40,361,097 |
| `r1-stack-native-cbe59dab.zip` | 31 | 436,029,160 | 580,261,577 |

### SDK

Source `01aa7e53b40942a983d1af7b8b180022bea1e81f`, ZIP SHA-256
`5b39214a63b12864c50c7580ac5201b14191a0d8ede93103817f2fac227c9ba7`.
CMake Release only, x64, MSVC 19.44, /MD. Text frontend and WinMM on,
test hooks, tests, examples, animation, worker and native backend off.
The archive adds example **sources**, not their executables, to the
94 unique installed files (40,325,286 bytes). It also adds a README,
four licenses and a hash manifest. No engine, CUDA, models or voice data.

On the previous install the consumer failed the new check for
`nlohmann_json.natvis`. Its target was exported but its interface source
was missing. The normal static link only needs a link dependency and hid
the error. The fixed install has exactly one `playback.hpp` entry and
the debugger file matches the pinned upstream file. No public JSON API.

The main and compatibility consumers passed 2/2 on the hooks-off install,
then 2/2 each via Visual Studio and Ninja on an extracted copy in a path
containing Cyrillic and spaces.
Both the external project and the packaged example resolved the extracted
CMake configuration. The packaged no-worker check passed (1/1). A separate
Python mock and the packaged tagged example with
`Hello.[pause:400ms]Ready?` produced 14,400 speech frames and 9,600 pause
frames, no clip, 24,000 total. All exit codes were zero. No model or
audio device was used. Repacking identical inputs reproduced the ZIP
hash; this is **not** a deterministic compiler-build claim.

Local evidence: `.tmp/base-acceptance/r1-local-sdk-check-0gcaw8js/`
contains the footprint inventories, sizes and installed test outputs.
The SDK retains the existing frontend pin, not the fixes below.

### Native process worker

Source `cbe59dabc253707d7b1aea81cc5bb8c5766786d7`, ZIP SHA-256
`1456b3c24762a04c01ed8dc355f4fd9ff78a88325e73ef43f4caf6b49840bced`.
This separate package predates the animation, marker and SDK install fixes.
It uses the archived qwentts.cpp `130cb99a` CUDA runtime from the
`aa2770ec` setup (ABI 6). No models or development SDK. Ten notice files,
11 PE files and three selected exports were checked. `vcomp140.dll` is
bundled. Result: **pass with prerequisites**; the host must supply
`MSVCP140.dll`, `VCRUNTIME140.dll` and `VCRUNTIME140_1.dll`.

After relocation on the **same workstation**, with Python absent from
PATH, worker, player and save-WAV help succeeded. Three offline,
no-playback negative tests correctly rejected missing models and
unsupported explicit stress on Base. This is 6/6 expected outcomes, not
six successful syntheses. Local log:
`.tmp/r1-stack-30/relocated-ppkigkur/passed.json`.
No clean-host launch, physical playback, model-assisted cancellation or
restart is inferred. The [release audit](r1-release-packaging-audit.md)
remains a separate decision.

## What the audio tests establish

In the [streaming regression](../../tests/composition_test.cpp), only
the sink receiving the first sample can release the held terminal. Both
speech spans have already been prepared once. A separate two-span test
compares 72,516 frames with the buffered route. Overflow abandons unread
audio and requests child cancellation; never replay an audible prefix.
The [earlier single-voice run](../cmp50hx-research/native-b048-accents.md#single-voice-composition)
measured 210.08 ms buffered versus 179.10 ms streaming to the first
application PCM with the frontend. These were single observations on
`f98c7515`, not new measurements or a physical latency claim.

The [tagged example](../../examples/tagged_synthesis.cpp) uses the standard
SDK. An optional observer receives `Kind::Silence` and `Kind::Clip` with
a borrowed parent timing range **before** the matching PCM. In the scripted
test an explicit 21 ms pause and a silent 481-sample WAV give four markers:
480 + 24 and 480 + 1 frames at 24 kHz. A cancellation during a marker
prevents its PCM and later speech. A thrown observer reports one parent
error, and the next request can use the same session. Direct, escaped and
literal speech bypass this observer. The missing-marker control failed;
the final session and example tests each passed six consecutive runs.

Additional local, model-free probes:

- The standard example passed 9 cases each on the default and raw-only
  builds. Cases included a non-ASCII clip directory, a silent WAV,
  local-only audio, leading inserts, short pauses, escaped brackets,
  literal input, unknown markup and the unavailable explicit stress mode.
  First speech and 80 ms speech metrics exclude local inserts. Values
  stay at -1 when there is too little actual worker PCM.
- An installed-SDK application used the Python mock (48 chunks of 40 ms
  per speech span), a bounded application queue and a separate consumer
  calling WinMM **Mock**. Each of three trials passed seven scenarios:
  direct completion, cancel direct / compound with backlog, application
  overflow, discard after terminal, compound completion and reuse.
  The overflow was not a `composition_queue_full` event. Reset invalidated
  old-epoch data and stale resets. All 101,760 composed frames matched
  the two direct controls plus 20 pause blocks (9,600 frames). Median
  compound first callback 2.74 ms, terminal 1,078.24 ms, mock drain
  4,247.28 ms. These are fixture timings, not model or device latency.
- Using a fake ABI 6 DLL and two registered references, the captured QTB
  traffic preserved the intended voice, seed and effective text in all
  four two-voice routes (raw and frontend), including reset and reuse after
  cancellation. These are two recordings of one character, not proof of
  perceptual identity, working dual-voice inference or ICL similarity.

## Animation: cursor, not callback time

An offline replay used twelve archived [single-voice timelines](../cmp50hx-research/native-b048-accents.md)
with verified PCM and arrival traces: 920 callbacks, 627,840 samples,
2,616 analyzer hops. This used the build-tree adapter with
`speech-animation` at `5f384d6c`, not an installed animation SDK. Simulated
presentation at 30, 60 and 120 Hz used six evenly spaced starting phases
per timeline; all pending blocks were drained on each tick.

| Queue capacity (blocks) | 30 Hz overflows | 60 Hz | 120 Hz |
| --- | ---: | ---: | ---: |
| 8 (default) | 42/72 | 41/72 | 40/72 |
| 16 | 0/72 | 0/72 | 0/72 |
| 64 | 0/72 | 0/72 | 0/72 |

At 16 and 64, cues matched the drain-per-callback control; peak observed
bursts were 16, 14 and 14. These schedules are not independent samples
or a sizing guarantee. Audio still reached downstream on queue overflow.
Smoothing left activity marked active in 272 of 320 digital pause hops.
An application-side mask of the selected playback range neutralized all
320 without changing the other 2,296 hops. This is not a new default,
an avatar test, or a predictive-viseme qualification.

A second probe linked the actual playback runtime to the asynchronous
session and a mock worker. It tested each sample of a 1 ms pause, a 20 ms
silent clip and a 9 ms pause between speech spans. The two pause ranges
covered exactly 240 frames and excluded the 480 clip frames. A separate
400 ms pause covered 9,600 frames. It also checked cancellation at a marker,
stale epochs, a following direct utterance and unchanged PCM. See the
[queue and presentation guidance](../speech-animation-integration.md#pauses-in-composed-speech).

## Frontend: two alternatives, no Bridge pin change

The test phrase `за 1250 рублей` now gives
`за одну тысячу двести пятьдесят рублей`. The amount case is scoped to the
price context; kopecks use feminine forms, including the 11–14 exception.
The two alternatives live in **tts-front-cpp**, not Bridge:

- `64f73182` → `751abb78`: backport for the current pin. Release 12/12 (87.87 s),
  Debug 12/12 (13,055.68 s); external Bridge corpus, adapter and price probe 3/3.
  With the raw SDK, matching rebuilt frontend adapter and fake ABI worker,
  six cases produced 11 verified QTB requests, one ready event, child texts
  and voices, combining accents, escaped text and byte-exact parent PCM.
- `af3bbc48` → `f9aeb58b`: upstream fixes. The existing upstream
  pronunciation of RTX 4090 differs from the frozen Bridge
  `ru_abbreviations` expectation. All 17 corpus outputs agree across
  pristine upstream, the price fix and the accelerated version, including
  this one mismatch. Do not mix the two frontend header layouts, replace
  the frozen expected text, or update the Bridge pin silently.

External price checks per alternative covered 2,198 inputs in four
language modes (8,792 results), including 1–999 thousand groups and
00–99 kopecks with and without `за`. The 126 intended changes per
Russian/auto/segmented mode and no English change were observed with no
warning drift. The existing closing-quote boundary is outside this fix:
for `«За 1250 рублей»` without punctuation the ordinary path can still
give `одна тысяча`; the segmented path preserves the input with a
warning. `«За 1250 рублей!»` is covered and correct.

### Separate CPU optimization

`a4727e4` on top of `f9aeb58b` skips numeric passes for inputs without a
recognized digit. It retains technical protection and non-numeric Russian
abbreviations. It does not change numeric candidate admission, API,
corpus, timeouts or the pin. A separate comparison found identical
public outputs for 8,712 cases (726 inputs × four modes × three option
sets). Both configurations passed the installed frontend consumer.

| Input | Before (µs) | After (µs) |
| --- | ---: | ---: |
| Да. | 145.9 | 12.7 |
| Ве́рно. Я уже́ готов. | 1,128.0 | 75.9 |
| Longer Russian sentence, no digits | 3,879.7 | 172.2 |
| Price containing digits | 1,289.4 | 1,390.2 |

Xeon E5-2696 v3, MSVC 19.44 Release. Median of three per-run medians,
10 warmups and 200 measured calls per run, with background Debug tests.
No speed claim for the numeric path. These times measure text preparation
only, not first audio or inference. On `f9aeb58b` the first 15 CTests
passed in both builds, but 15/16 Release and 16/16 Debug long-input tests
hit the 30 s limit (overall 16/31 Release and 15/31 Debug).
Three of four sampled long tests also timed out on pristine upstream Release.
On `a4727e4`, Release passed 31/31 in 48.13 s
and Debug passed 31/31 in 5,527.94 s. The 16 long tests alone took 1.70 s
in Release.

## Russian speech: existing evidence only

The [independent listening report](../cmp50hx-research/native-b048-accents.md)
is the source of the verdict. The β=0.48 Q8_0 candidate preserved 4/4
diagnostic targets and, separately, 8/8 independent readings (4/4
contrasts). The listener marked 19/20 independent items and 3/4 composed
items normal. Do not equate this with transcript completeness. In one
apparently normal composition the first word matched the inaudible control
exactly. Short replies including `Сейчас.`, `Да.` and `Уже?` remain a
risk. No automatic marking of monosyllables, gain, forced length, code
blacklist or fade policy was added. The 80 ms fade remains an offline
comparator. Base is not a fallback for explicit Russian stress.

### Inputs for a possible future diagnostic window (not run)

Offline validation covered the two archived profile inventories, cold R01
requests, original WAV/PCM, complete 16-codebook histories, exact reference
transcripts, runtime and model hashes. The native BPE reader used
`130cb99a` with metadata only. Both Q8_0 variants gave 77 reference body
tokens: only the last ID changed, LF 198 vs period 13. Reply body IDs
were `24110,1478,13` for `Да.` and `24110,1478,0` for `Да!`. Computed
context: 80 body tokens + text EOS + 146 padding rows = 227 rows aligned
to the 226-frame reference plus codec BOS, then nine prefix rows = 236.
This is geometry, not observed hidden states. The fixture accepted four
separate prepared/reloaded reference entries and rejected four crossed
transcripts. Never reuse synthetic manifests for inference.

1. With separate authorization, first reproduce P01 (full RU-stress) and P05
   (β=0.48), the unmodified cold R01 controls, before admitting other conditions.
   Keep the archived `aa2770ec` worker, ABI 6, engine `130cb99a`, Russian,
   raw seed 83, limit 2048, no warmup, no MTP lookup, no adaptive guard.
   Check exact model, speaker, RVQ, transcript bytes, QTB request, WAV,
   PCM, 16-codebook sequence and natural EOS after 3 / 2 frames respectively.
   A mismatch stops the comparison.
2. Keep a single active worker and one model at a time. Isolate real
   manifests under a new run ID. Use the same WAV, preserve whitespace,
   and separate the LF vs period transcript change from reply punctuation.
   Preserve uninstrumented baselines. Compare dumps only after checking
   equality with their uninstrumented counterparts. Snapshot the active
   dump directory **after** the matching terminal, before the next request.
   The worker reuses filenames. In a separate fixture exercise, eight
   synthetic sentinel sets survived rotation; 44 invalid transitions were
   rejected. These files were written by the harness, not a model.
3. For this cached-ICL setup only, counting 4 KiB clusters gives an
   estimated 28.81 MiB of dumps across the two R01 controls. A 2,048-frame
   cap, up to 128 dumped steps and a single stream give 78.09 MiB **per request**
   for dumps alone, not a general upper bound. Allow 104 MiB with dumps or
   24 MiB without (two audio copies and 8 MiB logging allowance included),
   plus 64 MiB common reserve. Eight of each at those budgets need
   1,088 MiB, over the 1 GiB limit. Prioritize P01/P05, reduce the number
   of runs and check real consumption before every admission.
4. Any new window needs separate approval. CMP 50HX only, at most
   30 minutes and 18 GiB GPU memory. Check 40 GiB Windows commit headroom
   and 3 GiB disk before starting; stop at 8 GiB commit or 2 GiB free disk.
   Do not carry past one-off exceptions into this plan. No RTX 4090.

### Precision controls, not a causal result

For the [archived precision study](../cmp50hx-research/native-b048-precision.md),
107 artifacts per arm were checked locally, not 214 independent takes.
With EOS at `[Sample] step=n c0=2150`, the last generated frame has
`terminal_step_index=n-1`. Never insert EOS as a history row. The first
differences between Q8_0 and F32 were at (frame, codebook), zero-based:
R01 (0, 0), D04 (0, 5), D03 (0, 8). Reference RVQ codes matched, but
speaker hashes differed. The archived runs have no complete logit dumps.
A last code of 302 is an observation, not a reason to block it.

Ten offline histories contain all 16 codes per prior frame: both
precisions at R01 t=2 and D04/D03 t=2,4. The step at t remains free.
Validation rejected 50 invalid cases. The 20 same- and cross-precision
conditions were **not** executed. This is input validation only.

## Other engines and open decisions

- The archived qwentts.cpp #54 CMP 50HX trial used 32 warmed pairs per
  profile (20 natural ends, 12 limit stops, repeated texts). Total wall
  time fell by 0.58% on Base and 1.11% on **full-strength** RU-stress.
  First PCM remained around 180 ms, with roughly 112 MiB extra VRAM
  and 0.52 s table construction. Keep lookup opt-in. The local source is
  `.tmp/base-acceptance/mtp54-cmp50hx-20261228-001/timing-summary.json`.
- Tessera: only the diagnostic kit and original reference WAV/transcript
  (including its final LF) were checked locally. No Tessera runtime or
  EXLR8 weights were downloaded or run here. Verify Windows/SM75, K4,
  the effective ICL prompt and single-stream performance separately.
  Results for a Base engine cannot qualify Russian stress control.
- Preserve the [R1 release gates](../beta-release-scope.md). The next
  packaging check needs a clean Windows host. Speech tests still need
  reliable short replies, repeat/restart evidence, actual playback and
  voice checks. No change of backend, packaging default or release status.

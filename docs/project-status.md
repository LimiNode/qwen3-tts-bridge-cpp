# Project status and verified architecture

This document is the short, evidence-backed status summary for
`qwen3-tts-bridge-cpp`. It records what has actually been built and exercised,
while keeping experimental paths separate from the production baseline.

## R1 backend direction

R1 evaluates two local backend routes behind the same bridge contract:

```text
QwenTtsClient -> QTB stdin/stdout -> selected persistent worker -> PCM
```

The Python/Faster worker and the native qwentts.cpp/GGUF worker both keep the
model loaded between requests, expose the async C++ API, stream PCM, and use
the same request lifecycle. Native Base Q8_0 is the priority R1 candidate for
local inference; Python/Faster remains a maintained alternative and the route
for model families not yet covered by native. Backend selection is conditional
on the dual-GPU, clean-package, quality and listening gates below.

## R1 release state

The release-preparation baseline is `8b19399cb84eb81556f84f2542bfae337c41b46f`
and the repository version is `0.2.0`. No GitHub Release has been published;
the existing `frequency-r10-rtx4090-48gb-internal-rc1/rc2` tags are internal
experiment tags, not R1 releases. A final release candidate is not frozen.
The baseline is suitable for release preparation, not yet a public
support claim: clean portable-package acceptance, independent hardware
evidence, and the declared human-listening scope remain gates.
The [matched SDK and native previews](reports/r1-sdk-review-f4f5e62b.md)
have been checked locally, including offline [b048 input identity](reports/r1-b048-short-reply-preflight.md).
The native launcher never downloads models. Select `ru-stress-b048`
explicitly for the premerged candidate.

Keep these evidence layers separate:

1. implementation and automated CI verification;
2. real-model hardware receipts for an exact machine/runtime/model;
3. human-listening observations for the named artifacts;
4. the narrower public release scope recorded in
   [`beta-release-scope.md`](beta-release-scope.md).

An implemented route or a mock/CI pass does not promote a model family,
backend, GPU, or package to supported status. CMP 50HX receipts remain scoped
historical/current evidence for their exact candidates; RTX 4090 remains
unassessed until an independent run is recorded.

The [quickstart audit](reports/r1-quickstart-qualification-20261227.md)
records Windows installed-SDK, mock synthesis, and launcher-routing checks.
It does not accept a sealed package or qualify a real model.

### Current model acceptance records

The tracked [acceptance index](reports/acceptance-index.json) is the source of
current model and listening status. The two frozen CMP 50HX records currently
have mechanical synthesis and natural-EOS evidence plus scoped human listening:

* [Base portable 1.7B](reports/base-portable-cmp50hx-20261030.json) — two WAVs
  were listened to by the user; the subjective result was good, while the
  receipt leaves unassessed artefact and sequential-isolation criteria open.
* [VoiceDesign frozen 1.7B](reports/voice-design-frozen-cmp50hx-20261028.json)
  — the user confirmed clear speech, a good voice, and a normal final tail;
  instruction adherence and broader quality criteria remain conditional.

These are scoped `partial_pass` listening verdicts, not a universal release
acceptance. The exact payloads remain local under `.tmp/base-acceptance/` and
are identified in the tracked receipts by SHA-256.

The later native EOS/voice research is tracked separately in the
[research consolidation](reports/qwen3-tts-research-consolidation-20261128.md).
It found semantic failures in the phase-2 A/B/C/F listening set, including one
voice drift, one truncated `проце` ending and one silent batch output. These
findings keep R1 quality promotion conditional. Base's better behaviour on the
tested short controls does not replace the requirement to support the declared
RU-stress model and controlled Russian stress; the model families have separate
acceptance obligations.
For voice-cloning acceptance, those obligations include original aligned ICL
cloning and normative U+0301 stress contrasts, not the rejected experimental
full-text ICL input geometry. Shortened references are opt-in latency
diagnostics and require an independent voice-identity check; they are not a
replacement for the quality reference.

## Verified milestones

### Native qwentts.cpp runtime and DLL

The repository contains a working native candidate based on the pinned
`LimiNode/qwentts.cpp` fork. The native build enables `QWEN_SHARED=ON`, produces
the shared `qwen.dll`, and the bridge ABI adapter and native worker can load the
split talker/codec runtime and stream PCM on the validated CMP 50HX setup.
The canonical acceptance receipt records qwentts revision `130cb99`, ABI 6,
CUDA graphs enabled, and the exact worker/talker/codec hashes used for the run.

This is a real build and runtime milestone, not a claim that native has already
been promoted. Native Base is evaluated first for R1, while the native worker
and the in-process DLL adapter remain separate acceptance surfaces until the
documented quality, cancellation, lifecycle, packaging, and target-hardware
promotion gates are closed. See
[`native-qwentts-backend.md`](native-qwentts-backend.md),
[`native-qwentts-worker.md`](native-qwentts-worker.md), and the boundary ADR
[`architecture/adr-native-engine-boundaries.md`](architecture/adr-native-engine-boundaries.md).

### Russian stress model and explicit accents

The experimental `ru-stress` talker/codec pair was converted for the native
split runtime and exercised with the registered
`kraftwerk_robot_ru_warm` voice profile. The model follows the source model's
explicit combining-accent contract: U+0301 is rendered only when the selected
profile advertises `explicit_combining_stress`.

The October CMP 50HX receipt for this specific setup records:

* 12 Russian utterances, including homographs, numbers, abbreviations, plain
  text, and a long operational sentence;
* non-empty PCM, natural EOS, and no starvation in all 12 cases;
* a human-listening pass: intelligible Russian, intended explicit stresses, and
  preserved warm Kraftwerk voice identity;
* fixed provenance for qwentts revision/ABI, GPU, voice, seed, and talker and
  codec hashes.

Primary evidence:

* [`russian-stress-cmp50hx-acceptance-2026-10-07.json`](reports/russian-stress-cmp50hx-acceptance-2026-10-07.json)
* [`russian-stress-kraftwerk-profile-ab.json`](reports/russian-stress-kraftwerk-profile-ab.json)
* [`russian-stress-model-compatibility.md`](russian-stress-model-compatibility.md)
* [`russian-stress-oracle-parity.json`](reports/russian-stress-oracle-parity.json)

The [later comparison](cmp50hx-research/native-b048-development.md) found
silent or incomplete speech. The [β=0.48 Q8_0 candidate](cmp50hx-research/native-b048-accents.md)
preserved all eight independent marked readings, but one of the 20 new
takes was just a short sound. Neither result qualifies a release profile.
The native package template selects full-strength `ru-stress`, **not** β=0.48.
Both remain experimental and require converted weights. Base cannot
substitute for the required Russian stress contrasts.

### Text preparation and playback/animation plumbing

`tts-front-cpp` is integrated as a model-neutral preparation boundary. The
submodule is pinned to focused upstream corrective commit
`64f73182d26de60af6c082724b1b199eb7310620`, based on the published v0.2.5
line and not a published v0.2.6 release:

```text
raw text -> TextFrontend -> PreparedText -> QwenTtsClient
```

`PreparedText` carries normalized text, pronunciation evidence, semantic stress
decisions, warnings, and uncertainty. The Qwen adapter renders U+0301 only for
an explicitly compatible stress capability. The native launcher derives that
capability from selected profile metadata; the low-level bridge does not guess
from a filename or profile name.
The historical v0.2.5 baseline remains
`d1b6a6e18e7f51f8c51fff548bb84f10e749004a` (tag `v0.2.5`). The bridge-level
comparison against v0.2.2 is recorded in
[`tts-front-v022-v025-effective-text.md`](reports/tts-front-v022-v025-effective-text.md);
three intended effective-text changes and one diagnostic-only change were
found, with 13 unchanged cases and no regression in the 17-case corpus. Targeted listening for the
three changed text surfaces remains outside this dependency-only checkout.

The standard C++ target includes [speech composition](experimental-speech-composition.md).
The [tagged synthesis example](../examples/tagged_synthesis.cpp) uses
`SpeechSession` for one asynchronous request, cancellation ID and sample
clock. Plain speech uses the direct client path; compound plans stream via
a bounded PCM queue. Explicit per-span buffering remains available.
CPU tests use a scripted QTB peer, a mock process and a mock playback sink.
The [single-voice CMP study](cmp50hx-research/native-b048-accents.md#single-voice-composition)
measured first application PCM and checked eight inserted pauses. A short
word could remain inaudible even with a complete PCM timeline. These checks
do not establish physical playback quality or two-voice continuity.

The bridge also has a verified optional speech-animation adapter. It forwards
playback PCM first, maps the canonical sample clock to animation-neutral timing,
and isolates animation queue/analyzer failures from TTS lifecycle. The archived
real-Qwen CMP 50HX receipt demonstrates contiguous PCM and animation ranges,
terminal fade anchored at the real PCM end, zero queue overflow, and a measurable
`mouth_open` signal. This proves the audio-reactive v0 data path, not complete
avatar or lip-sync presentation.

See [`tts-front-integration.md`](tts-front-integration.md),
[`speech-animation-integration.md`](speech-animation-integration.md), and the
[real-Qwen speech-animation receipt](reports/speech-animation-qwen-e2e-cmp50hx-20261009/README.md).

## Current architecture

```text
Application
    |
    +--> optional tts-front-cpp corrective 64f73182 (v0.2.5 line)
    |        |
    |        v
    |     PreparedText / pronunciation evidence
    |        |
    `------> QwenTtsClient
                 |
                 v
              QTB stdin/stdout
                 |
                 v
            selected worker
              |-- persistent Python -> PyTorch / Qwen runtime --+
              `-- optional native -> qwen.dll -> qwentts.cpp / GGML / CUDA --+
                                                                       v
                                                             PCM + canonical sample clock
                                                                       |             |
                                                                       v             v
                                                             application-owned sink  optional speech-animation adapter
                                                                                   sample-addressed animation timeline
                                                                                   physical playback-cursor acceptance pending
```

The dependency direction is deliberate:

* `tts-front-cpp` provides model-neutral preparation; it does not contain Qwen
  runtime logic.
* The bridge owns worker supervision, protocol, request lifecycle, PCM, and
  sample-addressed timing.
* Python and native engines are interchangeable backend routes behind the same
  client boundary.
* Playback and animation are downstream consumers. Animation must not delay,
  rewrite, or turn a successful PCM request into a TTS error.
* `speech-animation` remains generic and optional; avatar presentation adapters
  (VRM, Unity, Godot, and similar) are not claimed complete. The receipt proves
  a sample-addressed animation timeline, not physical playback-cursor
  synchronization.
* `tts-front-cpp` is optional; callers may provide already prepared requests or
  use another pronunciation provider.

## Status boundaries and next gates

| Area | Status | Boundary |
| --- | --- | --- |
| Python/Faster worker | Maintained acceptance route and alternative backend | Complete the same frozen dual-GPU/package/listening matrix |
| Native worker and `qwen.dll` | Priority R1 native route; conditional until accepted | Close promotion gates and record backend selection; in-process adapter is separate |
| RU-stress + Kraftwerk profile | Intended R1 model/profile, still experimental | Preserve controlled-stress acceptance separately from Base; expand dual-GPU, long-run, cancellation, packaging, and listening evidence |
| `tts-front-cpp` pinned corrective `64f73182` (based on v0.2.5) | Integrated preparation contract; 17-case oracle (13 unchanged cases) has no regressions | Keep frontend model-neutral; listen to the three changed surfaces before release claims; do not describe the corrective commit as a v0.2.6 release |
| PCM/sample-addressed animation | Audio-reactive v0 baseline validated | Predictive visemes and presentation remain downstream work |
| Avatar presentation | Not yet complete | Add a separate VRM/Unity/Godot adapter after playback-locked cues are stable |

Model weights, DLLs, CUDA runtimes, generated builds, and WAV captures remain
external artifacts. The committed receipts contain provenance and measurements,
not the model data itself.

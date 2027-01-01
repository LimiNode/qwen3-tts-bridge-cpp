# Local speech composition and expressive controls

The [standard C++ SDK](experimental-speech-composition.md) includes a
runtime-configurable planner and sequential PCM renderer. Plain low-level
requests keep streaming. Device playback quality, lifecycle and continuity
need separate integration tests before release.

## Sequence

1. Test the installed SDK with default and literal modes, using the same build.
2. Run plain and tagged utterances in one warm session. Verify exact pause
   frames, cancellation, voice scope and real playback timing. Measure when
   PCM first reaches the sink relative to worker completion.
3. Keep future style steering and any C++ CLI proposal independent of the
   planner, protocol and inference worker.

## R2 work

The current grammar covers voice aliases, pauses and clips. A form such as
`[style:whisper]` would require model-specific support and is not implemented.

The extended design must cover:

- explicit backend capabilities, with errors for unsupported or unknown
  controls rather than silent fallback;
- deterministic silence in the canonical sample clock (400 ms at 24 kHz is
  9600 mono frames), shared by playback, WAV and animation timing;
- sequential ordering, one composition-level terminal result, cancellation
  and timeout propagation, bounded text/pause/buffer limits and backpressure;
- request-local voice/style state, with no leakage into unrelated requests;
- segment boundaries, click prevention, optional crossfade accounting,
  speaker-identity drift and the latency cost of splitting requests;
- tests for exact pause frames, cancellation during pauses and speech,
  unsupported styles, bounds, sequential reuse and WAV/playback timelines;
- human listening for continuity and identity on exact backend/model pairs.

Compare managed voice profiles, supported per-request CustomVoice instructions
and experimental steering separately. Switching profiles may change voice
identity; it is not proof of emotion control within one identity. Rate/volume
controls require explicit capability and accounting decisions. Nonverbal events
remain a later extension. Keep the current QTB and model inference boundaries.

## Local C-project investigation

Candidate: <https://github.com/gabriele-mastrapasqua/qwen3-tts>.
The external review reports inline markup, pauses, emotion recipes and extra
expressivity/steering assets. These reports have not been independently validated
by this documentation change. Do not describe them as integrated or supported.

For a future isolated study, pin the source revision and document:

- which features are code, extra assets, training or model-specific behavior;
- source and weight licenses, redistribution conditions and asset provenance;
- compatibility with the pinned qwentts.cpp model layout, quantization and ABI;
- what is reusable without training versus requiring new assets or an engine
  change, without assuming steering vectors are interchangeable;
- Russian quality, natural EOS, identity, sequential stability, cancellation,
  latency and memory against the unchanged local baseline.

The first deliverable is a feasibility report, not a new engine or dependency.
Qwen-Audio 3.x cloud integration is outside this plan and may never be pursued.

## RTX acceptance follow-up after the corrective freeze

Prepare a separate runbook/runner change only where necessary. Record exact
candidate, runtime/model/reference hashes, GPU UUID, driver/CUDA, corpus and
options; preserve earlier failed FP16 and partial BF16 evidence as historical.

- Native Base: pinned split Q8_0 talker/codec; cold, startup warmup, warmed and
  repeated requests, restart, EOS, cancellation/recovery, short/medium/long
  text, physical playback, WAV integrity and listening.
- RU-stress: exact converted model/profile and canonical 12-case corpus from
  [compatibility notes](russian-stress-model-compatibility.md) and
  [the CMP receipt](reports/russian-stress-cmp50hx-acceptance-2026-10-07.json).
  Verify effective text/U+0301 before inference. Missing assets are a missing
  gate, not permission to substitute official Base. Remain opt-in/experimental.
- Q4: optional, separately fingerprinted candidate; verify quality and EOS
  before interpreting speed. Do not assume it is faster than Q8_0.
- CustomVoice: explicit BF16 through installed CLI on RTX, repeated requests,
  EOS, WAV, playback and listening. Do not change global dtype defaults or
  transfer RTX settings to CMP.

Measure cold/load/warmup separately from first PCM and physical playback;
include repeated-request percentiles, chunk cadence, RTF and peak VRAM where
available. Historical CMP latency is comparison context, not RTX acceptance.
Keep native/RU-stress experimental if promotion gates fail. Small tracked
receipts and the release support matrix must reflect the actual scope; large
payloads stay in the protected ignored evidence tree with hashes and retention
information. No release publication precedes mandatory packaging, hardware and
listening gates.

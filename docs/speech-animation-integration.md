# Speech-animation integration boundary

`qwen3-tts-bridge-cpp` owns the public client boundary, worker supervision,
streaming PCM, and the canonical sample timeline. Text preparation is optional
and may be supplied by `tts-front-cpp` or another pronunciation provider.
Inference belongs to the selected backend: the persistent Python worker or the
opt-in native `qwen.dll`/qwentts.cpp path. The optional speech-animation adapter
already consumes the resulting PCM/timing stream; physical playback and avatar
presentation remain downstream concerns.

```text
Application
    -> optional tts-front-cpp / pronunciation provider
    -> PreparedText / pronunciation context
    -> QwenTtsClient
    -> QTB
    -> selected Python or native engine
    -> PCM + sample-addressed timing
       +--> physical playback / application-owned sink (downstream)
       `--> optional speech-animation adapter
              -> avatar presentation (downstream)
```

## Downstream inputs

For prepared requests, `TtsCallbacks::on_text_prepared` receives the exact
frontend context once before audio when the worker starts the request:

* original source text;
* normalized frontend text;
* pronunciation text;
* semantic stress decisions;
* warnings and uncertainty.

`TtsCallbacks::on_timing` receives a lightweight sideband event for each PCM
chunk. It is addressed by sample position, not callback arrival time. The
callback carries no viseme decision and no phoneme ground truth.

## Realtime rules

The timing sideband is informational and must remain cheap and non-blocking.
Audio delivery does not wait for animation analysis. Applications that need
heavier DSP should publish the bounded `PcmChunk`/`SpeechTimingChunk` pair to
an owned downstream queue with an explicit overflow policy. Analyzer failure
must not stop PCM delivery unless the application explicitly chooses a
fail-closed policy.

The bridge does not add an intentional playback delay for animation. Physical
playback and avatar scheduling remain outside the core client.

## Dependency direction

The bridge may expose a future optional adapter target, but the core build must
not depend on a generic lipsync, Unity, Godot, VRM, SALSA, or viseme library.
The generic speech-animation core must not import Qwen bridge headers. Mapping
from `PcmChunk`/`SpeechTimingChunk` into animation-neutral DTOs belongs in an
optional bridge adapter or in the application integration layer:

```text
application / optional adapter
    |-- qwen3-tts-bridge-cpp
    `-- speech-animation core
```

The bridge must not know the animation package's policy or model, and the
animation core must remain usable with other TTS backends.

## Qwen-side optional adapter

When `QWEN_TTS_BRIDGE_BUILD_SPEECH_ANIMATION=ON`, the bridge builds the
`QwenTTSBridge::qwen_tts_bridge_speech_animation` adapter against the pinned
`external/cpp/speech-animation` submodule. The adapter:

1. preserves the original bridge `on_audio`/playback callback;
2. converts mono `s16le` chunks into the neutral float `SpeechTimingChunk`;
3. maps lifecycle to `begin()`, `push()`, `complete()`, and `cancel()`;
4. exposes `process_available()` for the consumer thread.

Analyzer work is never performed in the bridge audio callback. The optional
adapter is intentionally build-tree-only, even when
`QWEN_TTS_BRIDGE_BUILD_SPEECH_ANIMATION=ON`; it is not part of the default core
install. Applications that enable it must provide the speech-animation
dependency and target.

Animation integration failures are isolated from synthesis. Unsupported PCM or
queue backpressure cancels/deactivates only the animation pipeline and is
reported through the adapter diagnostic handler; the original bridge
`on_audio`, `on_completed`, `on_cancelled`, and `on_error` callbacks continue to
be forwarded unchanged.

## Pauses in composed speech

The animation queue counts **chunks**, not samples or milliseconds. A 400 ms
pause is twenty 480-frame blocks at 24 kHz. A fast sink can receive several
blocks between two presentation ticks. Drain on a consumer thread and size
the queue for the largest burst, including local clips and delayed ticks.
For example, the probe's 64-slot setting is explicit:

```cpp
speech_animation::integration::PipelineConfig config;
config.queue_capacity = 64;
auto pipeline = std::make_shared<
    qwen_tts_bridge::speech_animation::SpeechAnimationAdapter::Pipeline>(config);
```

In an offline replay of twelve archived single-voice timelines, the default
eight slots overflowed on seven timelines for at least one simulated tick
schedule. Sixteen and 64 slots both preserved all cues on these traces.
Neither is an upper bound for other workloads. Check the animation diagnostic
handler; a successfully completed audio request does not prove cue delivery.

The audio-reactive analyzer smooths energy and mouth opening. Its activity
can remain nonzero during a digital pause. If the character must rest during
an explicit pause, use [`SpeechOptions::on_local_audio`](experimental-speech-composition.md#one-asynchronous-utterance)
to record the half-open range `[first_sample, first_sample + sample_count)`
of each `composition::Kind::Silence` block. With the lower-level
`stream_with_client` sink, the count is `byte_count / 2` for mono s16le.
Associate the range with the current request and playback epoch. A marker
precedes the PCM, not its playback. At presentation time, override
only the matching selected cue while the **playback cursor** is in the range.
Discard old ranges on cancellation or reset. Keep feeding the exact PCM to the analyzer,
including silence. Do not treat every quiet speech block or local clip as a
pause. The SDK does not apply a character-specific pose automatically.

## Predictive viseme contract

The pinned `speech-animation` dependency exposes the engine-neutral
`SpeechContext`, `PredictedVisemeSpec`, `PredictedVisemeCue`, and
`PredictiveVisemePlanner` contract. This is an optional downstream stage; the
Qwen adapter does not invoke it automatically and does not infer phonemes or
visemes from text.

An application or pronunciation provider may map `PreparedText` pronunciation
evidence to an ordered viseme sequence. Once an utterance sample count is known,
the planner allocates provider-supplied duration weights over that canonical
sample clock and can annotate analyzer spans with
`PredictedPronunciation` evidence. The result is deterministic and independent
of PCM callback arrival times.

Backend-specific pronunciation mapping remains outside both the bridge core and
the generic speech-animation core:

```text
tts-front-cpp / pronunciation provider
    -> ordered predicted visemes
    -> speech-animation predictive planner
    -> sample-addressed cues + causal PCM evidence
    -> presentation adapter (future)
```

The current pin establishes the contract and deterministic planner only. It
does not add a Russian phonemizer, forced alignment, playback look-ahead,
Qwen-specific codec mapping, or Unity/Godot/VRM integration. PCM-assisted
prediction correction remains a later stage.

## Bridge-only playback receipt probe

The bridge can validate the playback side of this contract without building
the optional `speech-animation` dependency. Include
`qwen_tts_bridge/playback.hpp` and use `PlaybackReceiptProbe` from the
playback/capture consumer thread. It accepts the canonical `PcmChunk` ranges,
bounded sample-addressed synthetic cues, and neutral
`PlaybackCursorSnapshot` values supplied by a sink.

The probe rejects stale playback epochs and request IDs, detects discontinuous
PCM or cue ranges, bounds cue history, and selects a cue only from the measured
cursor position. `PlaybackReceipt` and `PlaybackCueSelection` provide small
dependency-free JSON summaries for machine-readable receipts. This is a clock
and lifecycle check, not a viseme generator: cue values are opaque test or
downstream evidence until `speech-animation` supplies predictive planning.

The focused `playback_receipt_probe_test` covers contiguous PCM/cue ranges,
cursor selection, bounded history, cancellation/restart invalidation, and stale
epoch/request rejection. It builds with the normal bridge target and does not
enable `QWEN_TTS_BRIDGE_BUILD_SPEECH_ANIMATION`.

## Real Qwen acceptance probe

The build-tree-only `qwen_tts_speech_animation_probe` is the first runtime
receipt harness. It launches the worker supplied with `--worker`, submits one
real request, and records PCM ranges, animation receipts, terminal fade,
first-PCM/first-span latency, callback occupancy, queue high-water, and adapter
diagnostics. It does not play audio and does not change the production client.

Build it with `QWEN_TTS_BRIDGE_BUILD_EXAMPLES=ON` and
`QWEN_TTS_BRIDGE_BUILD_SPEECH_ANIMATION=ON`, then run paired requests with the
same worker/model/profile and text:

```powershell
qwen_tts_speech_animation_probe.exe --adapter off `
  --worker C:\path\to\qwen-worker.exe `
  --worker-arg ... --text-file C:\path\to\russian-utterance.txt `
  --output-json C:\tmp\speech-animation-off.json

qwen_tts_speech_animation_probe.exe --adapter on `
  --worker C:\path\to\qwen-worker.exe `
  --worker-arg ... --text-file C:\path\to\russian-utterance.txt `
  --output-json C:\tmp\speech-animation-on.json
```

For a repeatable paired run, `scripts/run-speech-animation-qwen-e2e.ps1`
launches the same worker configuration once with the adapter OFF and once with
it ON, then writes `ab-summary.json` plus both full receipts. Pass the worker
arguments as one PowerShell array, for example
`-WorkerArgument @('--runtime-dir', 'C:\runtime', ...)`. For Russian acceptance,
prefer a known UTF-8 file via `-TextFile`; the probe reads its bytes directly
and records `text_source=utf8_file`, avoiding PowerShell/console transcoding
ambiguity.

The ON receipt is accepted only when PCM and animation sample ranges are
contiguous, the last audio span ends at the real PCM end, terminal fade is
anchored there, and `queue_full_count` is zero. Compare
`first_pcm_ms`/`first_downstream_pcm_ms` between OFF and ON; the downstream
timestamp is the delivery point where an application playback callback would
run, not a physical WaveOut measurement. `adapter_mean_ms` and `adapter_max_ms`
report the callback-side conversion/copy cost. Human listening of the same
captured request remains a separate quality gate.

The first three-utterance native-Qwen CMP 50HX receipt is archived in
[`reports/speech-animation-qwen-e2e-cmp50hx-20261009/`](reports/speech-animation-qwen-e2e-cmp50hx-20261009/README.md).

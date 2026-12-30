# Speech tags in the C++17 SDK

Link `QwenTTSBridge::qwen_tts_bridge` and include
`<qwen_tts_bridge/composition.hpp>`. The planner and PCM renderer ship with
the standard SDK. The former composition target remains an interface target
for CMake consumers. No additional build setting, library or worker is needed.

## Runtime behaviour

`SpeechComposer` enables tag parsing by default. To treat input literally,
set `ComposerOptions::enabled = false` before constructing it. Disabled
composers skip voice-tag validation and WAV loading. Options are copied at
construction. Reuse an immutable composer across requests with the same
voice catalog. Replace it between utterances to change settings or after
the worker publishes a new catalog. Neither policy requires a model reload.

Direct `QwenTtsClient::synthesize_async` requests keep their literal contract.
The installed CLI has no new markup handler. In an application accepting
markup, call `composer.needs_parsing(request.text)` first. If false, submit
the request to the existing streaming client. If true, compile the complete
text before playback. The hint considers opening brackets and escaped
closing brackets. It does not validate the request or predict plan size.
An unknown tag in the enabled planner remains an error. Use literal mode
for verbatim content or double brackets for an escaped expression.

## Streaming a plan on an application thread

This example delivers speech incrementally. The caller waits for the plan
to finish, so run this on a separate application thread. Keep callbacks,
audio device threads and the UI free to handle other work.

```cpp
#include <qwen_tts_bridge/composition.hpp>

namespace sc = qwen_tts_bridge::composition;

// Build once after the client publishes its voice catalog.
sc::SpeechComposer make_composer(qwen_tts_bridge::QwenTtsClient& client, bool tags = true) {
    const auto voices = client.available_voice_ids();
    sc::ComposerOptions options;
    options.enabled = tags;
    options.voice_tags["warm"] = "registered_warm_voice";
    options.sound_tags["chime"].files = {"application/sounds/chime.wav"};
    return sc::SpeechComposer(options, {voices.begin(), voices.end()});
}

sc::RenderResult speak(
    qwen_tts_bridge::QwenTtsClient& client,
    const sc::SpeechComposer& composer,
    const sc::Sink& pcm_sink) {
    qwen_tts_bridge::TtsRequest base;
    base.voice_id = "registered_default_voice";
    const auto plan = composer.compile(
        "[warm]Hello.[pause:400ms][chime][reset]Welcome.", base.voice_id, 42);
    return sc::stream_with_client(
        plan, client, base, pcm_sink,
        std::chrono::steady_clock::now() + std::chrono::seconds(30));
}
```

- A registered voice alias changes the current voice until another alias or
  `[reset]`. `[voice:warm]` and `[warm]`
  select the same voice. A repeated alias for the already selected voice does
  not split a speech request. These are voice selections, not emotion or
  model controls, and cannot be combined with a request's explicit speaker or
  reference audio.
- `[pause]` inserts the configured default (300 ms).
  `[pause:400ms]` inserts exactly 9600 zero-valued mono frames.
- A registered sound alias chooses one clip using a separate seed, or one
  1-based slot with an index: `[laugh]`,
  `[laugh:2]`, `[track:3]`. A single-file alias
  always selects that file. List order determines indices; directories are
  nonrecursive and sorted by the byte order of UTF-8 filenames.
- `[[pause]]` produces literal `[pause]`.
  Unknown tags, malformed arguments, incompatible voice IDs, invalid UTF-8
  and separators inside a likely word are rejected. The boundary check is
  conservative: use whitespace or punctuation at a step boundary; it is not
  a language-specific tokenizer. Combining accents are preserved byte for
  byte. Speech steps retain the original UTF-8 byte interval, which may contain
  escaped brackets or no-op tags.

The application configures trusted files or directories; text can only refer
to registered aliases and indices. Configure writable local assets only where
trusted code exclusively manages them. The loader rejects symlinks and Windows
reparse points in the source path, but it is not a filesystem sandbox or a
shield against simultaneous replacement by another author. The module reads
non-empty mono PCM16 LE, 24 kHz RIFF/WAVE files into memory once. It does not
install assets, search for clips, or read files during a composition.

Limits: 64 KiB of input text, 256 plan steps/tags, 128 clips, 8 MiB per WAV,
64 MiB total WAV inputs, up to 10 seconds per pause, 120 seconds of total
speech-independent audio and 600 seconds of emitted PCM. An oversized
directory (more than 1024 entries) is rejected. No stereo, resampling, mixing,
DSP, cross-fade, latency hiding, or effect on the worker RNG is provided.

## Lifecycle and output

Both wrappers block the calling thread until the plan stops or finishes.
They prepare all speech steps once before synthesis, submit one child at
a time and give each admitted child a client-assigned request ID. The
calling thread runs the sink and cancellation predicate without holding
the queue lock. Never call either wrapper from a client callback.

- `stream_with_client` starts delivery on the first available bytes. A
  successful child drains before the next step. Failure or cancellation
  abandons unread data. Previously accepted frames remain audible if the
  application has submitted them for playback.
- `render_with_client` buffers one child's PCM up to the remaining sample
  budget and sends the span to the sink only after that child succeeds.

The final argument of `stream_with_client` is `StreamRenderOptions`.
The default capacity is 240,000 unread mono frames (480,000 bytes), plus
one consumer block of up to 480 frames. There is no prefill requirement.
Choose a value from 1 through 14,400,000 frames. Storage is allocated for
each speech step and capped at the remaining output budget. Size it for
the largest expected worker chunk and the maximum backlog of the sink.
The dispatcher never waits for space. If the next whole chunk cannot fit,
the render fails with `error.code == "composition_queue_full"` and requests
cancellation of the current child. Do not retry an audible prefix blindly.
This limit is independent of the client transport and audio device queues.

The sink receives speech, pause, and clip PCM in order, together with a
single zero-based sample clock. Buffers are borrowed for the duration of a
sink call; chunks are at most 20 ms. State is local to that invocation.
Cancellation stops emission, requests cancellation of its own admitted child
if needed, and does not shut down the client or wait indefinitely for a
terminal acknowledgement. The deadline is absolute and checked cooperatively;
an application hook or the sink can block beyond it. Do not start/stop/restart
the client concurrently with the composition. The caller owns playback/capture
and serialization for a shared sink; do not interleave unrelated output.
On failure, the result reports the accepted prefix frame count. A caller
writing a file should publish it only on successful completion and handle
disposal of failed partial output itself.

The independent `render` seam lets an app provide a synchronous
speech source without `QwenTtsClient`. The source must not retain
the emit function. Applications wanting one async
composition request ID, atomic WAV publication, a playback device, or
animation integration need further integration and validation. The tests
exercise only CPU behavior with a scripted QTB peer and generated WAV fixtures:
sequential admission, exact PCM timing, cancellation, rejection and reuse.
Quality, continuity at speech boundaries, and voice identity on real models
have not been assessed.

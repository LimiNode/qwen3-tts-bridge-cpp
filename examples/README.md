# Examples

The examples are intentionally small and model-agnostic. They use the same
async client API as an application; pass the worker executable as the first
argument after building the project. Native worker options are forwarded with
repeated `--worker-arg` switches.

1. `basic_synthesis <worker.exe> [--worker-arg <arg>]... [--text <text>] [--voice-id <id>]`
   starts a persistent worker and prints the size of each streamed PCM chunk.
   An unaccepted request fails immediately. After five minutes without a terminal
   event it requests cancellation and shuts down the client.
2. `async_cancel <worker.exe> [--worker-arg <arg>]...` demonstrates request-ID
   cancellation without restarting the worker.
3. `post_processing` shows the backend-neutral audio post-processing chain.

The Windows `qwen_tts_play` example is the interactive player and accepts the
native worker's runtime arguments. The [native bundle](../docs/native-portable-package.md)
keeps executables in `bin/`, runtime DLLs in `runtime/qwentts/`, and user-supplied
weights in `models/`. The ZIP does not contain models or recordings.

When configured with `-DQWEN_TTS_BRIDGE_BUILD_SPEECH_ANIMATION=ON`, the player
can also emit playback-locked presentation selections without changing the
audio path:

```text
qwen_tts_play.exe --worker ... \
  --playback-animation-receipts-file animation.jsonl \
  --playback-animation-fps 60
```

The JSONL records are driven by the physical WaveOut cursor (or the deterministic
mock sink), translated to the utterance sample clock, and are intended for a
presentation consumer. Animation observes the exact post-processed PCM submitted
to the sink. Diagnostics such as animation queue overflow are emitted as separate
JSONL records and never rewrite the TTS lifecycle. The receipts do not claim
display latency or replace the audio callback/playback sink.

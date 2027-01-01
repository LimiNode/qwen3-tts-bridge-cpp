# Examples

All examples use the application's async client API. For the generic
synthesis and cancellation examples, pass the worker executable as the first
argument after building the project. Native worker options are forwarded with
repeated `--worker-arg` switches.

1. `basic_synthesis <worker.exe> [--worker-arg <arg>]... [--text <text>] [--voice-id <id>]`
   starts a persistent worker and prints the size of each streamed PCM chunk.
   An unaccepted request fails immediately. After five minutes without a terminal
   event it requests cancellation and shuts down the client.
2. `async_cancel <worker.exe> [--worker-arg <arg>]...` demonstrates request-ID
   cancellation. Wait for the outcome: an accepted cancel can race with normal
   completion. Both completed and cancelled exit with 0; a worker error or
   timeout exits with 1. Only a cancelled result demonstrates cancellation.
3. `post_processing` shows the backend-neutral audio post-processing chain.
4. [`tagged_synthesis`](tagged_synthesis.cpp) uses the standard SDK to stream
   ordinary speech, pauses, registered voices and local clips through a single
   asynchronous request. It prints callback timing, not sound-device latency.
   For a model-free smoke test from the repository root in PowerShell:

   ```powershell
   $env:PYTHONPATH = (Resolve-Path worker/src).Path
   .\build\Release\tagged_synthesis.exe python --worker-arg -m --worker-arg qwen_tts_bridge_worker --worker-arg --mock --text "Hello.[pause:400ms]Ready?"
   ```

   Replace `python` and the worker arguments with those of your worker.
   The example counts PCM without playing or saving it. Its default startup
   timeout is 10 seconds. For a slower cold start, set
   `config.session.startup_timeout` before `client.start` in your consumer.
   `--voice-id` selects the starting voice; `--warm-voice` maps an advertised
   ID to `[warm]`, and `--laugh-dir` registers a trusted WAV directory.
   For tagged runs with a sound catalog, the example draws one local seed and
   prints it as `effect_seed` on success. Replay the clip selection with
   `--effect-seed 42` (use the reported unsigned 32-bit value, including zero).
   Keep the same ordered catalog and sequence of random tags. `--seed` controls
   speech synthesis separately. `[laugh:2]` always selects slot two.
   `--literal` disables the tag grammar; `--raw` bypasses the text frontend.
   Use `--language russian --explicit-stress` only with a compatible profile
   and a frontend-enabled build. The timer starts before submission. The
   speech-only counts exclude local inserts, not silence produced by the model.
   `pause_frames` and `clip_frames` count explicit pauses and registered WAVs
   separately on the same timeline; they are not inferred from volume.
   An unavailable timing is printed as `-1` (for example, no speech).
5. [`tagged_wav`](tagged_wav.md) writes a two-voice utterance to a WAV with
   the native worker and the experimental `ru-stress-b048` profile. The target
   requires the text frontend. Use `tagged_wav --plan` without any model.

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

# QwenTTSBridge

QwenTTSBridge is a Windows-oriented C++17 client library for local streaming
speech synthesis with Qwen3-TTS.

The project exposes a stable native C++ API to a persistent local worker
process. Python/Faster has portable packaging. The native
`qwen_tts_native_worker.exe` with `qwentts.cpp`/GGML is a priority Base
candidate for R1. Both routes require their own [release checks](docs/beta-release-scope.md).
Both workers keep the model loaded and stream PCM audio chunks through the same
protocol. The native template still selects experimental full-strength
`ru-stress`. The separate `ru-stress-b048` candidate is opt-in. Neither
selection is a production recommendation.

Status: the persistent-worker async API is the supported surface. The direct
in-process `qwen.dll` adapter remains experimental and opt-in.

For a concise, evidence-backed summary of the current system and completed
milestones, see [docs/project-status.md](docs/project-status.md). In
particular, the repository already contains a successful opt-in native
`qwen.dll`/qwentts.cpp build and a hardware/listening-validated experimental
Russian stress profile. The release scope is still conditional.

## Verified milestones

- The persistent Python worker has portable packaging and a user CLI.
- The opt-in native qwentts.cpp path builds the shared `qwen.dll`, loads the
  split talker/codec runtime, and streams PCM on the validated CMP 50HX setup.
- The converted `ru-stress` profile has been tested with the
  `kraftwerk_robot_ru_warm` voice. A 12-utterance Russian corpus passed human
  listening with intended explicit stresses, natural EOS, non-empty PCM, and no
  starvation. Later [listening results](docs/reports/qwen3-tts-research-consolidation-20261128.md)
  include silent or incomplete outputs. The earlier result only covers its recorded setup.
- [`tts-front-cpp` at `64f73182`](docs/tts-front-integration.md) supplies model-neutral `PreparedText`, including
  pronunciation evidence and semantic stress decisions.
- The optional speech-animation adapter has a real-Qwen receipt with contiguous
  sample-addressed PCM/animation timelines and playback-first failure
  isolation. This is an audio-reactive data-path milestone, not a completed
  avatar presentation integration.

The receipts and architecture boundaries are collected in
[docs/project-status.md](docs/project-status.md). Current model and listening
verdicts use the tracked [acceptance index](docs/reports/acceptance-index.json)
and the [acceptance evidence contract](docs/acceptance-evidence-contract.md).

## Quick start

Build the SDK and examples with CMake, or start in an extracted
[native package](docs/native-portable-package.md). In the ZIP the launcher uses
`config/native-package.example.json` unless `config/native-worker.local.json` exists.
To customize, copy the package example to the local name once. The separate
`config/native-worker.example.json` in the source tree uses development paths.

Provision the external GGUF pair and [register a reference WAV with its
transcript](docs/native-portable-package.md#relocation-gate). For Base, put the
hash-pinned files under `models/base/` and `models/common/` as named in the template.
Run from the package root, replacing the voice ID with yours:

```powershell
.\scripts\start-native-play.ps1 -Offline -ModelProfile base `
  -VoiceRegistryPath .\config\voice-profiles.json -VoiceId approved_voice -Text "Hello."
```

`-ModelProfile` selects model files at startup. `-VoiceId` selects a registered
voice. The package template selects experimental `ru-stress` if no model
profile is specified. Weights and reference audio are external. The package
launcher never downloads weights, even if a local config includes URLs.
For the experimental β=0.48 pair, select `-ModelProfile ru-stress-b048`.
It has its own Talker hash and reuses the shared codec.
The research-only [LoRA preparation command](docs/russian-stress-model-compatibility.md)
changes a local checkpoint. The worker does not accept a per-request LoRA strength.

To install the C++17 SDK from a recursive checkout in an x64 Developer
PowerShell with Ninja on PATH:

```powershell
cmake -S . -B .build/sdk -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build .build/sdk
cmake --install .build/sdk --prefix "$PWD/.tmp/QwenTTSBridge SDK"
cmake -S tests/install_consumer -B .build/consumer -G Ninja -DCMAKE_BUILD_TYPE=Release "-DCMAKE_PREFIX_PATH=$PWD/.tmp/QwenTTSBridge SDK"
cmake --build .build/consumer
& .build/consumer/qwen_tts_bridge_install_consumer.exe
```

In the consumer's CMake project:

```cmake
find_package(QwenTTSBridge CONFIG REQUIRED)
target_link_libraries(my_app PRIVATE QwenTTSBridge::qwen_tts_bridge)
```

The standard C++ target includes [speech composition](docs/experimental-speech-composition.md).
Use [`SpeechSession`](examples/tagged_synthesis.cpp) with a started client
for both ordinary and tagged speech. It streams ordinary input directly
and combines speech, pauses and registered WAV clips on one sample clock.

```cpp
#include <qwen_tts_bridge/composition.hpp>

// Own the session for the lifetime of the client. Never wait on a zero ID.
// Stop the session before stopping the client, outside callbacks.
qwen_tts_bridge::composition::SpeechSession speech(client);
const auto id = speech.synthesize_async("Hello.[pause:400ms]Ready?", callbacks);
```

Parsing is on by default. Use `[[1]]` for literal `[1]`,
`SpeechOptions::literal` for one utterance or `ComposerOptions::enabled = false`
for a session. Direct `QwenTtsClient` calls do not interpret tags.
The packaged native player and WAV writer also use that direct path.
Use the C++ session for tags. A session can send plain requests directly
while it processes a compound plan. Sequence requests in the application
if they share an output. A session deadline applies only to compound plans.
For a compound plan observe each speech step via `options.stream.on_step`.
Use the [two-voice WAV walkthrough](examples/tagged_wav.md) for a complete
native C++ example with explicit stress, a pause and an optional local clip.

See [examples/README.md](examples/README.md) for the progression from a
minimal async request to cancellation and streaming post-processing.

For a Python worker, install the worker package and pass its model path to the
same bridge API. VoiceDesign uses a natural-language `instruction` rather than
a preset speaker; the reproducible WAV smoke path is documented in
[docs/voice-design-acceptance.md](docs/voice-design-acceptance.md).

In the Python portable distribution (not the native ZIP), run `.\qwen-tts.cmd`
from its folder or add that folder to PATH to use `qwen-tts` below.
The CLI discovers a compatible model from explicit input, user configuration, the package-local
`models/` directory, or the Hugging Face cache, in that order:

```powershell
qwen-tts models list
qwen-tts design --text "Hello" --instruction "A calm warm voice" --out voice.wav
qwen-tts voices list
```

To reuse a registered voice with the Python Base 1.7B route:

```powershell
qwen-tts voices add --id kraftwerk-ru --wav .\kraftwerk.wav `
  --text "Exact transcript of the reference recording."
qwen-tts voices verify kraftwerk-ru --backend python
qwen-tts synth --voice-id kraftwerk-ru `
  --text "Hello! This is a registered voice." `
  --language English --out .\speech.wav
```

The Python worker device can be selected per command with `--device`, for
example `--device cuda:1`. If the option is omitted, `runtime.device` from the
schema-1 CLI config is used, falling back to `cuda`; the command-line option
has priority over the config value. This selects the worker's logical CUDA
device at startup and cannot move an already loaded model. `CUDA_VISIBLE_DEVICES`
may further remap physical GPU numbers before the worker starts, so `cuda:0`
inside the worker means the first device visible to that process. The native
worker has no equivalent explicit device option yet.
The user CLI defaults the worker compute dtype to `float16`, matching the
validated CMP 50HX baseline. Use `--dtype` for an explicit override, or set
`runtime.dtype` in the schema-1 configuration; the command-line value has
priority. `auto` remains available as an explicit choice, but is not the
release default because the Faster backend resolves it to `bfloat16`.

`synth --voice-id` defaults to Base 1.7B and passes the authoritative managed
registry to the persistent Python worker. Explicit `--model-family` selects
Base 0.6B/1.7B, CustomVoice 0.6B/1.7B, or VoiceDesign; CustomVoice requires a
preset `--speaker`, while VoiceDesign requires `--instruction`. Implemented
routes are not universal hardware or release-support claims; see the
[release scope](docs/beta-release-scope.md).
Synthesis does not download a model, mutate the registry, fall back to a
reference WAV, or select the native backend implicitly. `design` creates a new
VoiceDesign rendition from a natural-language instruction rather than reusing
a registered Base voice.

`voices create --id <id> --sample-text <text> --instruction <description>`
registers a generated VoiceDesign reference for later Base synthesis.
`play` uses the same family selection and optionally captures a validated WAV
with `--out`; see [playback usage](docs/user-cli-playback.md).

Model downloads are always explicit through `qwen-tts models download`; a
synthesis command never downloads or replaces model data silently.
`models verify` reports structural validity separately from integrity verified
against a complete model manifest, and `models list` keeps invalid discovered
candidates visible with their validation error. After synthesis, `design` and
`synth` validate both the PCM WAV and result JSON before reporting success.
`design --play` opens that completed file with the configured Windows default
application; it is not the project's native WinMM playback acceptance path.
Reusable Base voice references are managed with `qwen-tts voices`; registration,
backend verification, native preparation, storage ownership, and backup are
documented in [Voice Library CLI](docs/voice-library-cli.md).

The Python runtime package and the complete user distribution are separate
build stages. Assemble the latter from an explicitly selected Release
`qwen_tts_save_wav.exe`, the player for `play`, and any explicitly named
non-system runtime DLLs:

```powershell
.\scripts\assemble-portable-release.ps1 `
  -PythonPackageRoot .\dist\QwenTTSBridge `
  -SaveWavExecutable .\.build\default\Release\qwen_tts_save_wav.exe `
  -PlayExecutable .\.build\default\Release\qwen_tts_play.exe `
  -OutputRoot .\dist\QwenTTSBridge-release
```

The assembled directory contains `qwen-tts.cmd`, the sealed Python worker,
the C++ WAV and player executables, configuration examples, and a SHA-256
release manifest.

## Goals

- provide a simple C++17 API for Qwen3-TTS;
- make the C++ API async-first from the first usable implementation;
- isolate model/runtime code in a separate worker process;
- keep the worker and model alive between requests;
- support low-latency streaming PCM output;
- package the worker as a standalone Windows application with Nuitka or the
  conservative portable Python runtime;
- avoid requiring Python to be installed on the target machine;
- keep the transport architecture open for a future WebSocket transport.

## Supported model capabilities

| Model family | Request inputs | Backend status |
| --- | --- | --- |
| 0.6B/1.7B CustomVoice | text, language, speaker, optional instruction | Supported through the worker path; validate the selected runtime/model pair |
| 1.7B VoiceDesign | text, language, non-empty voice instruction | API, worker, CLI discovery, and real-model receipt implemented; the CMP frozen candidate has scoped listening evidence, while full instruction/quality acceptance remains conditional |
| 0.6B/1.7B Base | text, language, reference audio or registered voice profile | Implemented voice-clone path; verify the selected profile and reference provenance |

Streaming availability and performance are backend/model dependent. A full-
audio fallback must not be presented as realtime streaming. Model weights and
native GGUF artifacts are external and are never committed to this repository.

## Non-Goals

The first version does not attempt to:

- rewrite Qwen3-TTS in C++;
- replace PyTorch with LibTorch, ONNX Runtime, or TensorRT;
- embed model weights into the executable;
- provide a remote network API;
- guarantee a single-file distribution.

## Architecture

```text
Application
    |
    +--> optional tts-front-cpp 64f73182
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
              |-- persistent Python/PyTorch/Qwen worker --+
              `-- optional native -> qwen.dll + qwentts.cpp/GGML/CUDA --+
                                                                  v
                                                        PCM + canonical sample clock
                                                                  |             |
                                                                  v             v
                                                        application-owned sink  optional speech-animation adapter
                                                                               sample-addressed timeline;
                                                                               physical playback cursor pending
```

The alternative Python route keeps the same QTB process boundary:

```text
QwenTtsClient -> qwen_tts_worker -> Python + PyTorch + CUDA -> Qwen3-TTS
```

The direct in-process `NativeQwenBackend`/`qwen.dll` path is deliberately not
the default release route. Enable it only with
`QWEN_TTS_BRIDGE_BUILD_NATIVE_BACKEND=ON` after validating the pinned qwentts
ABI and its target GPU runtime.

The C++ application starts and supervises the worker process. The current
transport uses the worker stdin/stdout streams. This does not make the public
API synchronous: request submission returns immediately while reader, writer,
and dispatcher threads handle streaming frames. A WebSocket transport remains
a later transport option, without changing the client API.

The native worker (when selected):

1. loads the configured GGUF models and runtime DLLs;
2. warms up CUDA execution when enabled;
3. waits for synthesis requests;
4. streams PCM chunks to the client;
5. remains alive for subsequent requests.

The Python worker follows the same lifecycle with Python/PyTorch model loading.
See [R1 release scope](docs/beta-release-scope.md) for the promotion gates.

The two acceptance tracks and the limits of the optional adapters are documented in
[docs/project-status.md](docs/project-status.md) and
[docs/architecture/adr-native-engine-boundaries.md](docs/architecture/adr-native-engine-boundaries.md).

`tts-front-cpp` is optional: callers may submit already prepared requests or
use another pronunciation provider. The speech-animation receipt proves
sample-addressed timing only; physical playback-cursor acceptance is still
pending.

## C++ API

The public API is a normal asynchronous C++ library, not a command-line wrapper
around Python. `QwenTtsClient::synthesize_async()` accepts a request and
delivers PCM and one terminal callback through `TtsCallbacks`. The public
declarations live in [`src/qwen_tts_bridge/client/qwen_tts_client.hpp`](src/qwen_tts_bridge/client/qwen_tts_client.hpp);
[`examples/basic_synthesis.cpp`](examples/basic_synthesis.cpp) is the smallest
complete executable example.

For a running Base worker with a voice registry, submit the spoken text and a
registered voice ID. Use a single preparation pass for prepared requests.

```cpp
#include <qwen_tts_bridge/client.hpp>
#include <algorithm>
#include <string>
#include <utility>

// Use a running Base worker. The caller owns callback state until termination.
qwen_tts_bridge::RequestId submit(
    qwen_tts_bridge::QwenTtsClient& client,
    const std::string& voice,
    qwen_tts_bridge::TtsCallbacks callbacks) {
    const auto ids = client.available_voice_ids();
    if (std::find(ids.begin(), ids.end(), voice) == ids.end()) {
        return 0;
    }
    qwen_tts_bridge::TtsRequest request;
    request.voice_id = voice;
    request.language = "Russian";
    request.text = u8"Привет!";
    return client.synthesize_async(std::move(request), std::move(callbacks));
}
```

A zero return means the request was not admitted. Some preparation failures
can also invoke `on_error` synchronously. Do not wait for another terminal
callback after a zero return. For an admitted request, handle `on_completed`,
`on_cancelled` and `on_error`, use a bounded wait, and cancel by ID on timeout.
Keep state alive until callbacks have finished. The [request and callback types](src/qwen_tts_bridge/client/client_types.hpp)
include timing, preparation and completion metadata. [PCM chunks](src/qwen_tts_bridge/data/audio_types.hpp)
carry `first_sample` and `sample_count` in sample frames.

Async API and parallel inference are separate decisions. The first worker can
accept and queue multiple requests while running GPU inference sequentially:

```text
C++ accepts many requests
        |
        v
worker request queue
        |
        v
GPU synthesizes one request at a time
```

Parallel model inference can be evaluated later because it may increase VRAM
usage, conflict with static KV-cache or CUDA Graphs, and hurt per-request
latency.

Keep spoken text and instructions separate. Python Base cloning rejects
`instruction`. Use a compatible CustomVoice speaker and a backend that supports
style instructions for the following illustrative control message.

```json
{
  "message_type": "synthesize",
  "text": "I thought you were not coming.",
  "language": "English",
  "speaker": "Alice",
  "instruction": "Speak with relief, but keep a little resentment.",
  "output": {
    "sample_format": "s16le",
    "sample_rate": 24000,
    "channels": 1
  }
}
```

`speaker` is an optional per-request voice override. If it is omitted or empty,
the bridge does not select a voice on behalf of the application. A worker engine
may use its own default, or it may reject the request when the selected model
requires an explicit voice.

Model families use this control differently:

```text
CustomVoice    text + language + speaker + instruction
VoiceDesign    text + language + instruction as voice/style description
Base/clone     text + language + reference audio or prompt data
```

Optional C++ helpers can map simple presets into instruction strings, but the
main API remains open-ended through `request.instruction`.

## Transport

The current implementation uses a persistent worker process and framed binary
messages over stdin/stdout:

```text
stdin   client -> worker protocol frames
stdout  worker -> client protocol and PCM frames
stderr  worker logs only
```

Worker logs must never be written to stdout because stdout is reserved for
protocol frames and binary PCM data.

The worker may also write structured diagnostics to stderr. Metric lines use
the `qtb_metric ` prefix followed by compact JSON, for example:

```text
qtb_metric {"duration_ms":4821.37,"event":"engine_loaded"}
```

These metrics are not protocol frames and must never appear on stdout. Current
events cover model load, warmup, ready delivery, request queueing, request
start, first PCM chunk, and terminal request state. Request metrics include
durations, chunk and byte counts, and real-time factor when the PCM format is
known.

Recommended runtime flow:

```text
application threads
        |
        v
QwenTtsClient::synthesize_async()
        |
        v
outgoing request queue -> writer thread -> stdin

stdout -> reader thread -> frame parser -> event queue -> dispatcher thread
        |
        v
user callbacks
```

The transport layer is byte-oriented:

```cpp
enum class SendResult {
    Accepted,
    WouldBlock,
    Closed,
    Failed
};

class ITransport {
public:
    using Bytes = std::vector<std::byte>;
    using ReceiveHandler = std::function<void(Bytes)>;
    using ErrorHandler = std::function<void(std::string)>;
    using ExitHandler = std::function<void(int)>;

    virtual ~ITransport() = default;

    virtual bool start(
        ReceiveHandler receive_handler,
        ErrorHandler error_handler,
        ExitHandler exit_handler) = 0;
    virtual SendResult send(const std::byte* data, std::size_t size) = 0;
    virtual bool is_running() const = 0;
    virtual void stop() = 0;
};
```

`ITransport` does not know anything about Qwen, synthesis requests, JSON
payloads, or PCM meaning. Protocol parsing and request state live above the
transport. The installed bridge currently provides `StdIoTransport`; WebSocket
support is intentionally deferred.

## Audio And Unity Notes

The core bridge returns streaming PCM and does not own physical audio playback.
Future native playback helpers, Unity/Salsa integration, and one-active-sink
rules are captured in
[docs/audio-and-unity-integration.md](docs/audio-and-unity-integration.md).

## Communication Protocol

The protocol must be versioned from the beginning.

The byte-level v1 specification lives in
[docs/protocol-v1.md](docs/protocol-v1.md).

Suggested frame header fields:

```text
magic
protocol_version
header_size
frame_type
flags
payload_size
request_id
```

The frame header owns protocol versioning, payload size, frame type, and
`request_id`. Control payloads may be UTF-8 JSON and use `message_type`; they do
not duplicate `protocol_version` or `request_id`. PCM audio must use binary
frames and must not be Base64-encoded.

Request terminal states:

```text
completed
cancelled
failed
```

Every request that reaches `queued` or `running` must produce exactly one
terminal event.

Request lifecycle should include queued async work:

```text
created -> queued -> running -> completed
created -> running
queued -> cancelled
running -> cancelled
running -> failed
```

## Repository Layout

Planned layout:

```text
src/                    C++17 client implementation
worker/                 Installable Python worker package
worker/src/             Python worker import root
external/cpp/           C++ dependencies as git submodules
external/python/        vendored or patched Python projects as git submodules
scripts/                setup, build, packaging, and diagnostics scripts
config/                 runtime configuration examples
tests/                  C++, Python, mock-worker, and integration tests
models/                 local model storage, not committed
dist/                   generated release packages, not committed
```

C++ headers and source files are stored together in `src/` during the initial
phase.

The Python worker uses a `src` package layout. For local development, install
it in editable mode or run tests with `worker/src` on `PYTHONPATH`:

```text
py -3 -m pip install -e worker
py -3 -m unittest discover -s tests/python
```

Python development checks use locked tool versions:

```text
.\scripts\setup-python-dev.ps1
.\scripts\check-python.ps1
```

The setup script installs `worker/requirements-dev.lock.txt` and the worker
package in editable mode. The check script runs Ruff, Pyright, and Python
unittests with `worker/src` available on `PYTHONPATH`.

To keep the tools isolated in a local virtual environment, use:

```text
.\scripts\setup-python-dev.ps1 -UseVenv
.\scripts\check-python.ps1 -UseVenv
```

CI runs the same scripts with the Python executable provided by
`actions/setup-python`.

Current Python worker engine backends:

```text
python -m qwen_tts_bridge_worker mock
python -m qwen_tts_bridge_worker qwen --model-path <model-or-repo>
```

The `qwen` backend lazily loads the vendored or installed Qwen3-TTS streaming
package only when selected. CustomVoice and VoiceDesign requests use the fork's
incremental PCM streaming path when the loaded wrapper exposes it. Base
voice-clone requests, reference audio, and registered voice profiles are
implemented. VoiceDesign requires a non-empty instruction and rejects Base-only
clone fields; see [docs/voice-design-acceptance.md](docs/voice-design-acceptance.md)
for the manual real-model gate.

CustomVoice models require an explicit per-request speaker name. Set
`TtsRequest::speaker` in C++ or pass `--speaker <name>` to the WAV example.

## Dependencies

All source dependencies are managed as git submodules and pinned to exact
commits. Keep submodules linear and avoid recursive submodules when practical.

Initial C++ dependency:

```text
external/cpp/tiny-process-library/
https://gitlab.com/eidheim/tiny-process-library
```

Qwen streaming fork:

```text
external/python/Qwen3-TTS-streaming/
https://github.com/LimiNode/Qwen3-TTS-streaming
```

Selected native engine fork:

```text
external/cpp/qwentts.cpp/
https://github.com/LimiNode/qwentts.cpp
```

The native fork is pinned to a reviewed commit and powers the optional native
process worker. See [native qwentts.cpp backend](docs/native-qwentts-backend.md)
for the build command and promotion gates. The separate in-process shared
library adapter remains experimental and opt-in.

Future WebSocket dependencies:

```text
external/cpp/Simple-WebSocket-Server/
https://gitlab.com/eidheim/Simple-WebSocket-Server

external/cpp/asio/
https://github.com/chriskohlhoff/asio
```

Normal Python packages should be installed from locked requirements files and
must not be committed into the repository.

Model weights are stored locally under `models/` and are excluded from Git.

## Build Strategy

The repository will produce two primary artifacts:

```text
qwen_tts_play.exe
qwen_tts_native_worker.exe
```

The C++ component is built with CMake and a C++17 compiler.

The release boundary is a persistent process worker. Native Base is evaluated
first; Python/Faster remains a separate packaging route. See
[docs/native-qwentts-backend.md](docs/native-qwentts-backend.md). To build the
experimental in-process qwentts.cpp/GGML adapter and its shared `qwen.dll`,
configure with `-DQWEN_TTS_BRIDGE_BUILD_NATIVE_BACKEND=ON`; normal builds leave
that path out.

The portable Python distribution uses a private interpreter. The separate
experimental Nuitka build uses standalone directory mode.
Onefile packaging is not the initial target because PyTorch and CUDA
distributions are large and often need runtime files next to the executable.

The initial worker packaging scaffold uses a separate pinned tool environment:

```text
.\scripts\setup-python-packaging.ps1 -UseVenv
.\scripts\package-worker.ps1 -UseVenv -DryRun
.\scripts\package-worker.ps1 -UseVenv -Clean -AssumeYesForDownloads
.\scripts\test-packaged-worker.ps1 -UseVenv
```

Packaging scripts require Python 3.11 by default and call `py -3.11` when no
explicit interpreter is provided. With `-UseVenv`, they default to
`.venv-packaging` so Nuitka and future packaging-only packages do not pollute
the development `.venv`. If an existing `.venv-packaging` was created with a
different Python version, remove it and rerun setup with Python 3.11.

The dry run prints the exact Nuitka command without compiling. A real run stages
the worker into:

```text
dist/QwenTTSBridge/
    worker/
        qwen_tts_worker.exe
    config/
    models/
```

By default, the script packages the bridge worker code and installed runtime
dependencies visible to the selected Python environment. Use `-QwenProfile` when
the `qwen_tts` package is installed and Qwen runtime modules should be forced
into the Nuitka dependency graph:

```text
.\scripts\package-worker.ps1 -UseVenv -QwenProfile CustomVoice
.\scripts\package-worker.ps1 -UseVenv -QwenProfile VoiceDesign
.\scripts\package-worker.ps1 -UseVenv -QwenProfile VoiceClone
.\scripts\package-worker.ps1 -UseVenv -QwenProfile Full
```

`CustomVoice` and `VoiceDesign` apply the bridge's narrow Qwen runtime profile:
they include `qwen_tts.inference`, the specific `qwen_tts.core` runtime modules
used by model and tokenizer registration, Qwen package data, and Torch
distribution metadata required by Transformers, while excluding
`qwen_tts.cli`/demo UI paths such as Gradio, external development/test tools,
non-Torch `einops.layers` backends, and PyTorch compile/dynamo/inductor paths
that the bridge worker does not call. Internal `torch._functorch` is still
packaged because regular eager `torch` startup imports it, and
`torch.testing._internal` is not excluded globally because parts of eager Torch
startup can import it through checkpoint/export utilities. Top-level
`functorch` also remains available because it belongs to the Torch distribution
metadata that Transformers expects. The profile also applies
`worker/packaging/nuitka-qwen-runtime.yml`, which disables Transformers'
debug-only model addition context, replaces Transformers' Dynamo masking
context with a tested eager-inference shim, and replaces Qwen's
`librosa.filters.mel` lookups with the tested
`qwen_tts_bridge_worker.packaging` `torchaudio` mel-filter shim during
packaging. It also removes Transformers' Dynamo-only graph decorator and stubs
the flex-attention import because the narrow profile does not package
`torch._dynamo`, and stubs Transformers
DTensor/tensor-parallel imports because the packaged worker runs single-process
eager inference. It also
stubs Transformers quantizer loading; the narrow profile targets unquantized
Qwen checkpoints. It also stubs the encoder-decoder config import in
Transformers' auto-tokenizer path because the Qwen narrow profile does not
package the generic encoder-decoder model family.
CustomVoice and VoiceDesign also apply
`worker/packaging/nuitka-qwen-narrow-audio.yml`, which disables Qwen
reference-audio loading helpers that belong to the VoiceClone profile, keeps
Transformers' generation runtime and distributed config helpers available for
Qwen `GenerationMixin`/`PreTrainedModel` imports, includes Transformers'
adapter mixin module used by `PreTrainedModel`, includes the EnCodec feature
extractor used by Mimi/AutoFeatureExtractor without packaging the full EnCodec
model implementation, and rewrites Qwen's root-level Transformers `Auto*`
lookups to direct submodule imports. The packaged layout
also creates minimal `transformers.models`, `transformers.models.auto`, and
`transformers.models.mimi` package shells with `qtb_packaging_placeholder.py` so
Transformers can build lazy import tables without packaging the full model zoo.
The `auto` shell re-exports only the narrow `Auto*` classes needed by Qwen and
Transformers startup. Compiled Transformers import sites that need these
classes are still patched to direct submodule imports instead of depending on
the staged shell.
The profile permits Nuitka optional-module availability probes to observe excluded
modules without turning those probes into fatal startup failures. That
keeps Torch Dynamo's symbolic-shapes branch, Torch
FakeTensor/ProxyTensor/runtime-assert `sympy` helper branches, plus the
reference-audio `librosa` path, out of the narrow Qwen Nuitka graph unless a
profile explicitly needs those paths. SciPy may still be included through
unrelated Transformers or Accelerate paths; reducing that graph is separate
packaging work. The profile nofollow rules intentionally target only known
eager-unused symbolic helper imports, not the whole `torch.fx` package or all
of `sympy`, because plain eager `torch` startup still uses some FX modules and
downstream dependencies may legitimately import `sympy`.
`VoiceClone` adds audio-reference dependencies explicitly. `Full` is a
diagnostic fallback that includes the broad `qwen_tts` package.
`-IncludeQwenPackage` is kept as a compatibility alias for
`-QwenProfile CustomVoice`.

For diagnostics, `package-worker.ps1` also accepts `-NuitkaReportPath`,
`-ShowNuitkaProgress`, `-ShowNuitkaMemory`, `-StrictBloatChecks`,
`-GenerateCOnly`, and `-ExtraNuitkaOptions`. Use `-GenerateCOnly` with a report
path when iterating on Qwen dependency graph reductions; it stops after Nuitka
Python-level optimization and C source generation instead of expecting a staged
worker executable.
Full PyTorch/CUDA runtime validation, model-file layout, and transitive
packaging locks remain follow-up packaging work.

The packaged-worker smoke test launches `qwen_tts_worker.exe`, speaks the real
QTB stdin/stdout protocol, sends one mock synthesis request, verifies that at
least one PCM frame is returned, and shuts the worker down gracefully.

As a more conservative release fallback, the project also has a portable Python
worker layout. It copies the selected Python 3.11 base runtime plus the
packaging environment's third-party `site-packages` into
`dist/QwenTTSBridge/worker-python`, installs the bridge worker package into the
staged runtime from a local wheel, and writes a `qwen_tts_worker.cmd`
convenience launcher:

```text
.\scripts\setup-python-packaging.ps1 -UseVenv
.\scripts\package-python-worker.ps1 -UseVenv -Clean
.\scripts\test-portable-python-worker.ps1 -UseVenv
```

The portable worker output contains a `.qtb-portable-worker-root` marker. The
packaging script refuses to clean or overwrite an existing output directory
without that marker, so accidental values such as `-OutputRoot .`
`-WorkerDirectoryName src` cannot delete source files.

For the C++ bridge path, launch the staged Python executable directly rather
than using the `.cmd` file:

```text
dist\QwenTTSBridge\worker-python\python\python.exe -B -P -s -m qwen_tts_bridge_worker
```

Set these environment variables on the worker process or on the parent process
before starting `StdIoTransport`:

```text
PYTHONHOME=dist\QwenTTSBridge\worker-python\python
PYTHONPATH=dist\QwenTTSBridge\worker-python\python\Lib\site-packages
PYTHONNOUSERSITE=1
PYTHONDONTWRITEBYTECODE=1
```

When launching through `StdIoTransportOptions`, prefer
`environment_overrides` so the worker inherits `PATH`, `SystemRoot`, `TEMP`,
and other parent-process values:

```cpp
StdIoTransportOptions options;
options.arguments = {
    R"(dist\QwenTTSBridge\worker-python\python\python.exe)",
    "-B",
    "-P",
    "-s",
    "-m",
    "qwen_tts_bridge_worker",
};
options.environment_overrides = {
    {"PYTHONHOME", R"(dist\QwenTTSBridge\worker-python\python)"},
    {"PYTHONPATH", R"(dist\QwenTTSBridge\worker-python\python\Lib\site-packages)"},
    {"PYTHONNOUSERSITE", "1"},
    {"PYTHONDONTWRITEBYTECODE", "1"},
};
```

`StdIoTransportOptions::environment` is a complete replacement environment
block. Do not set only the three Python variables there unless you also copy
the parent environment first.

The `.cmd` launcher sets the same environment and is meant for manual
command-line use. The repository smoke test validates the direct `python.exe`
path through the C++ example and `StdIoTransport`:

```text
.\scripts\test-portable-python-worker-cpp.ps1 -UseVenv
```

For Qwen probes, install the vendored fork first and include its source package
in the portable layout. The script builds a local wheel from the vendored source
and installs it into the staged runtime with `--no-deps`, using the already
installed packaging environment for third-party dependencies:

```text
.\scripts\setup-python-packaging.ps1 -UseVenv -InstallQwenFork
.\scripts\package-python-worker.ps1 -UseVenv -Clean -IncludeQwenFork
.\scripts\test-packaged-qwen-worker.ps1 -UseVenv -WorkerExe dist\QwenTTSBridge\worker-python\qwen_tts_worker.cmd -ModelPath models\<model-dir> -Speaker <speaker-name>
```

This path is intentionally less slim than Nuitka and may be large when the
packaging environment contains PyTorch/Qwen dependencies. Its purpose is to
provide a debuggable private Python runtime beside the C++ application while
the narrow Nuitka runtime remains an optimization track. Models still stay
external under `models/`.

For a local packaged Qwen probe, install the vendored streaming fork into the
packaging environment, include the Qwen runtime profile, and run the packaged
executable against a real local model:

```text
.\scripts\setup-python-packaging.ps1 -UseVenv -InstallQwenFork
.\scripts\package-worker.ps1 -UseVenv -Clean -AssumeYesForDownloads -QwenProfile CustomVoice -NuitkaReportPath .tmp\nuitka-worker\qwen-report.xml
.\scripts\test-packaged-qwen-worker.ps1 -UseVenv -ModelPath models\<model-dir> -Speaker <speaker-name>
```

Current Qwen packaging checkpoint: the narrow `CustomVoice` profile has reached
a successful local Nuitka standalone build, and the packaged smoke gets far
enough to start Qwen/Transformers model loading. The latest known runtime
blocker is Transformers processor loading expecting root-level lazy mappings
such as `transformers.IMAGE_PROCESSOR_MAPPING`. Treat that as a deliberate
follow-up for the narrow-Nuitka optimization track, not as a casual "add one
more import" fix. The next practical release path should be a portable Python
worker baseline with a private Python runtime and installed Qwen dependencies
beside the C++ app, while keeping models external.

Before a long real package build, the import probe can confirm that the selected
vendored Qwen import path does not eagerly load audio-reference dependencies:

```text
.\.venv-packaging\Scripts\python.exe worker\packaging\probe_qwen_imports.py all
```

The probe forbids eager `librosa` and `soundfile` imports by default. If
Dynamo, SymPy, SciPy, or joblib reappears in a CustomVoice/VoiceDesign package
build, inspect the Nuitka report first and add a narrow package-configuration
replacement rather than widening the Qwen include graph.

The Qwen probe uses the same QTB stdin/stdout protocol as the mock packaged
smoke test, but it starts the packaged worker with the `qwen` backend and sends
one real synthesis request. CustomVoice models require `-Speaker`; VoiceDesign
models usually need an `-Instruction` instead. This probe is intentionally
manual for now because it depends on local model files, CUDA/PyTorch runtime
availability, and the selected Qwen model family.
Use `docs/qwen-gpu-validation-checklist.md` when running that validation on a
GPU machine.

GitHub Actions also provides a manual `Packaged Worker Smoke` workflow. It is
started with `workflow_dispatch`, builds the standalone worker on
`windows-2022`, runs the same mock packaged-worker smoke test, and can upload
`dist/QwenTTSBridge` as an artifact. It is intentionally manual because Nuitka
compilation is slower than the normal PR checks.

For a no-GPU Qwen packaging check, run the manual `Portable Qwen Import Probe`
workflow. It installs the vendored Qwen fork, builds the portable Python worker
with `package-python-worker.ps1 -IncludeQwenFork`, and verifies that the staged
runtime can import `qwen_tts.inference.qwen3_tts_model` through
`inspect-portable-python-worker.ps1`. The inspector also reports the staged
Python version, package metadata, environment isolation, and source-path leaks.
It does not load model weights or run inference, so real audio validation still
belongs on a machine with the target GPU and local model files.

## Current status and roadmap

Implemented and covered by the normal test matrix:

- versioned QTB framing and control messages;
- persistent async C++ client with request IDs, cancellation, and terminal
  callbacks;
- mock and Qwen Python worker paths with structured diagnostics;
- CustomVoice, VoiceDesign, and Base voice-clone request routing;
- streamed PCM delivery, WAV saving, terminal fade processing, and optional
  playback/animation integrations;
- portable/Nuitka packaging scaffolding with external model storage;
- optional native qwentts worker and ABI smoke checks.

Verified hardware milestones are recorded separately from the normal test
matrix: the native shared-DLL path has a successful CMP 50HX runtime check, and
the converted Russian stress profile has a 12-utterance human-listening pass
with the `kraftwerk_robot_ru_warm` voice. These results are experimental and do
not change the production default.

The next work is acceptance and packaging evidence rather than a replacement
of the bridge architecture:

- run VoiceDesign acceptance on the exact Python/native model and hardware
  combinations available to a release;
- keep the native backend behind its documented quality and performance gates;
- add the optional WebSocket transport only when a local byte-transport use case
  requires it;
- continue predictive-viseme and presentation work outside the core PCM API.

## API shape and future transport

The supported API follows the async `0.2` shape:

```text
0.2:
    persistent worker
    stdio transport
    async C++ API
    request queue
    streaming callbacks
    cancel
    heartbeat
    restart

0.3:
    optional WebSocket transport
    optional external clients
```

WebSocket is not required for async behavior. It is only a different connection
model.

## Hardware research

CMP 50HX Base-profile latency and cadence evidence is maintained separately:

- [CMP 50HX research archive and experiment registry](docs/cmp50hx-research/README.md)
- [Native engine and transport boundary ADR](docs/architecture/adr-native-engine-boundaries.md)
- [CMP Base first-PCM profile](docs/cmp50hx-base-first-pcm-research.md)
- [E4 throughput optimization matrix](docs/cmp50hx-e4-throughput-research.md)

## References

- [Current project status and verified architecture](docs/project-status.md)
- [tts-front-cpp integration](docs/tts-front-integration.md)
- [Russian stress model compatibility](docs/russian-stress-model-compatibility.md)
- [Speech-animation integration and real-Qwen receipt](docs/speech-animation-integration.md)

- Qwen3-TTS upstream: https://github.com/QwenLM/Qwen3-TTS
- Qwen3-TTS streaming fork: https://github.com/LimiNode/Qwen3-TTS-streaming
- Qwen3-TTS documentation and streaming examples: https://github.com/QwenLM/Qwen3-TTS#quick-start
- Nuitka user manual: https://nuitka.net/user-documentation/user-manual.html


## LimiNode Lab

[Lab website](https://liminode.github.io/) · [Project page](https://liminode.github.io/projects/qwen3-tts-bridge-cpp/) · [Support the lab](https://liminode.github.io/support/)

[Qwen3-TTS research](https://liminode.github.io/journal/qwen3-tts-research/)

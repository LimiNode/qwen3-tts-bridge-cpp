# From the two Windows ZIPs to a tagged WAV

This is an experimental **ru-stress-b048** example, not a release or a
listening result. Use a matched x64 MSVC Release /MD SDK and native runtime.
Check both archive hashes against the build record before extracting them.
The runtime host needs the x64 Visual C++ Redistributable and a compatible
NVIDIA driver. No Python, CUDA Toolkit, models or recordings are in the ZIPs.

## Build and check the plan without a worker

In an x64 Developer PowerShell for VS 2022 set the two extracted roots.
Use a fresh build directory. The SDK's `example` folder contains the
consumer CMake project. Use a frontend-enabled SDK for this walkthrough.

```powershell
$sdk = 'C:\Qwen\SDK'
$native = 'C:\Qwen\Native'
$build = 'C:\Qwen\Example VS'
cmake -S "$sdk\example" -B "$build" -G 'Visual Studio 17 2022' -A x64 "-DCMAKE_PREFIX_PATH=$sdk"
cmake --build "$build" --config Release --target tagged_wav
$exe = "$build\Release\tagged_wav.exe"
& $exe --plan
```

For single-config Ninja, use a different build directory and omit `Release\`
from the executable path:

```powershell
$build = 'C:\Qwen\Example Ninja'
cmake -S "$sdk\example" -B "$build" -G Ninja -DCMAKE_BUILD_TYPE=Release "-DCMAKE_PREFIX_PATH=$sdk"
cmake --build "$build" --target tagged_wav
$exe = "$build\tagged_wav.exe"
& $exe --plan
```

Both should print `A -> pause (9600 frames) -> B -> A`. This checks the
planner only. From a source checkout with the frontend and examples enabled,
use the same target and the script in `examples/`.

## Provide local data and verify it offline

Put the two GGUF files under the runtime's `models/` directory, using the
paths for **ru-stress-b048** from `config/native-package.example.json`.
The full-strength `ru-stress` Talker is not interchangeable. No download
is triggered. For another model root with the same layout add `ModelRoot`
to the parameters below.

Use the registry format in the runtime's `docs/native-portable-package.md`
with two distinct authorized voices. Each needs its own 24 kHz mono PCM16
reference WAV and exact transcript. Paths are relative to the registry;
use `preserve_reference_text_whitespace: true` if whitespace is significant.
Keep this private data outside both ZIPs.

```powershell
$demo = @{
    Bundle = $native
    Executable = $exe
    Registry = 'C:\Qwen\Private\voices.json'
    First = 'voice_a'
    Second = 'voice_b'
    NewDirectory = 'C:\Qwen\Take 001'
}
& "$sdk\example\run-tagged-wav.ps1" @demo
```

The check verifies the model hashes and presence of both IDs. It does not
decode the WAVs or compare speakers. For a registered sound add
`$demo.Sounds = 'C:\Qwen\Sounds'` before the check. The directory must
contain compatible 24 kHz mono PCM16 WAVs. The independent effect seed is
zero for repeatability; the speech seed is 83.

## Synthesize, then listen

Only on an approved inference machine with the intended GPU selected:
the following command **loads a model**. The script does not select or
limit GPUs. Choose a new output directory with an existing parent each time.

```powershell
& {
    $ErrorActionPreference = 'Stop'
    & "$sdk\example\run-tagged-wav.ps1" @demo -Run
    Invoke-Item -LiteralPath (Join-Path $demo.NewDirectory 'output.wav')
}
```

The example waits up to 120 s for readiness, then gives the compound
utterance 300 s. It uses one worker and one parent ID. It requests
“Я уже́ гото́в.”, 400 ms of silence, “Как дела́?” in the second voice,
an optional WAV and “Продолжа́ем.” in the original voice. The file stays
under a partial name on failure. Only three natural completions, non-empty
speech and the expected local ranges allow publication. Listen for every
word, the voice changes and the joins; natural EOS does not prove audibility.
Opening the file is separate from measuring real-time playback latency.

For a shared sink, keep one client and one session alive. Admit the next
utterance only after the previous terminal event (and device drain if
required). Never wait on ID zero. A session deadline does not cover direct
requests. On cancellation also flush queued playback. Stop the session,
then the client from the owner thread, before freeing callback state.

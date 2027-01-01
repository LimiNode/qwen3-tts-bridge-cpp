# R1 quickstart and package-boundary qualification

This Windows audit checks launch instructions and SDK use, not speech quality.
R1 remains **NO-GO** for publication. It does not change model defaults,
submodule pins, ABI, or the [release scope](../beta-release-scope.md).

## Reproduce the model-free checks

The documentation and example changes are based on `59f5cd8ea6a41ab1f6f834d0a1c9a8f220485da0`.
MSVC 19.44 x64, Ninja Release, Windows PowerShell 5.1 and Python 3.11.9 were
used with the pinned tts-front-cpp `64f73182d26de60af6c082724b1b199eb7310620`
and qwentts.cpp `130cb99af9ae12d554962fd0920e08fb4268af01`. With the submodules
initialized and Python 3.11 on PATH, use an x64 Developer PowerShell:

```powershell
$env:PYTHONUTF8 = '1'
$python311 = (Get-Command python).Source
& $python311 -c "import sys; assert sys.version_info[:2] == (3, 11)"
if ($LASTEXITCODE -ne 0) { throw 'Select Python 3.11 for the mock worker tests' }
cmake -S . -B .build/r1-quickstart -G Ninja -DCMAKE_BUILD_TYPE=Release "-DPython3_EXECUTABLE=$python311" -DQWEN_TTS_BRIDGE_BUILD_QWENTTS_WORKER=ON
cmake --build .build/r1-quickstart --target basic_synthesis qwen_tts_play qwen_tts_save_wav qwen_tts_native_worker tts_front_bridge_adapter_test tts_front_effective_text_corpus atomic_wav_output_test qwen_tts_save_wav_callbacks_test
ctest --test-dir .build/r1-quickstart --output-on-failure -R '^(basic_synthesis_mock|tts_front_bridge_adapter_test|tts_front_effective_text_corpus|atomic_wav_output_test|qwen_tts_save_wav_callbacks_test)$'
python -m unittest discover -s tests/python -p test_native_model_profile_behavior.py -v
$env:PYTHONPATH = "$PWD/worker/src"
python -m unittest discover -s tests/python
python scripts/validate-acceptance-receipts.py
cmake --install .build/r1-quickstart --prefix "$PWD/.tmp/R1 SDK"
cmake -S tests/install_consumer -B .build/r1-consumer -G Ninja -DCMAKE_BUILD_TYPE=Release "-DCMAKE_PREFIX_PATH=$PWD/.tmp/R1 SDK" -DQWEN_TTS_BRIDGE_INSTALL_CONSUMER_USE_WINMM=ON -DQWEN_TTS_BRIDGE_INSTALL_CONSUMER_USE_TTS_FRONT=ON
cmake --build .build/r1-consumer
& .build/r1-consumer/qwen_tts_bridge_install_consumer.exe
```

| Check | Observation | Boundary |
|---|---|---|
| SDK | Installed into a path containing spaces and Cyrillic. The separate consumer compiled and ran with WinMM and tts-front. | CMake installation; no physical playback. |
| C++ example | `basic_synthesis_mock` passed. A standalone copy linked to the installed SDK received three 4,800-byte chunks from the Python mock and exited 1 on empty text. | No model, worker packaging, or reference audio. |
| Python tests | Windows unittest discovery ran 518 cases: 511 passed, 7 skipped. CLI help exposes `models`, `design`, `synth`, `play`, `voices`. | Tests cover registry validation, local model selection, and refusal to substitute a family. No installed portable runtime. |
| WAV | Atomic output and save-WAV callback CTests passed. | Fixture data only; no physical playback. |
| Launcher | 9/9 tests passed. Both README commands select Base explicitly, offline, after relocation to a path with spaces and Cyrillic. | Script, model hashes and arguments tested with fixtures and a capture stub; not the real ZIP or worker. |
| Text preparation | Both adapter and 17-case corpus CTests passed. | The [text oracle](tts-front-v022-v025-effective-text.md) covers leading-zero years, contextual agreement and genitive decimals. Targeted listening is still due. |

The SDK probe used a Russian request, Russian frontend language and explicit
combining stress. It preserved the U+0301 in `мастерско́й`, `за́мок`, `замо́к`,
`му́ка`, and `атла́с`. It also reproduced `за 1250 рублей` →
`за одна тысяча двести пятьдесят рублей` before inference. Expect
`за одну тысячу двести пятьдесят рублей`; fix and retest text preparation
independently of model changes.

## R1 handoff

| Route | Current scope | Required before promotion |
|---|---|---|
| Native Base 1.7B Q8_0 | Priority evaluation; explicit `-ModelProfile base` | Recheck `en-numbers-dates` with frontend (historical token-limit failure), original aligned ICL voice identity and RU/EN sequence isolation. |
| Native RU-stress | Experimental package-template default; required for the declared native candidate | Recheck the 0.24 s Russian abbreviations outlier despite natural EOS, U+0301 contrasts and full tails. A different adapter/quantization needs independent model hashes and listening. |
| Python/Faster | Separate portable distribution and installed CLI | Clean installation, portable doctor, pinned external models, C++ playback and human listening on the exact candidate. |

Any silent response, missing word or syllable, wrong voice, hang, crash or
failed cancellation blocks the affected profile. Score smaller prosody and
length preferences separately. Restricting the native candidate to Base would
require an explicit scope decision and coordinated config/documentation
changes. No such decision has been made. The independent EOS research and
experimental SDK composition branch are not evidence for the frozen package.

Carry the [older native regressions and DLL review](https://github.com/LimiNode/qwen3-tts-bridge-cpp/blob/4dc9c38e24fdf0d65cbb0860042854b7670309b0/docs/reports/native-r1-postmerge-20261120.md#remaining-gates)
forward; those reports are not verdicts on a rebuilt package. Review
`vcomp140.dll` and the complete dependency/notice inventory. Freeze the exact
package, model, voice and corpus manifests. Check clean-host extraction,
offline use, forced worker-crash recovery, cancellation, sustained requests,
memory peaks and physical playback before the
[separate hardware runs](../beta-hardware-handoff-plan.md). No GPU,
clean-host ZIP, real-model synthesis or listening was performed here. Keep
the [acceptance index](acceptance-index.json) unchanged until a new
candidate has its own receipt.

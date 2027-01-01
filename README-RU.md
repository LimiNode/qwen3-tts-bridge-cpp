# QwenTTSBridge

QwenTTSBridge — Windows-ориентированный C++17-мост к локальному Qwen3-TTS.
Публичный API асинхронный: приложение отправляет запрос, а PCM приходит
порциями через callbacks. Worker запускается один раз и сохраняет загруженную
модель между запросами.

## Текущий статус

Для Python/Faster уже есть упаковка. Для Base в R1 приоритетен нативный
worker на `qwentts.cpp`/GGML. Обе реализации требуют [отдельной приёмки](docs/beta-release-scope.md).
В шаблоне нативного пакета по умолчанию выбран полный `ru-stress`.
Профиль `ru-stress-b048` выбирается отдельно. Оба экспериментальные.

In-process адаптер `qwen.dll` остаётся экспериментальным. Модели и runtime не
хранятся в репозитории.

Краткая доказательная сводка текущей архитектуры и уже достигнутых этапов
находится в [docs/project-status.md](docs/project-status.md). В частности, в
репозитории уже зафиксированы успешная opt-in сборка native
`qwen.dll`/qwentts.cpp и аппаратно проверенный экспериментальный русский
профиль с ударениями; ни один из них не стал production default.

## Что уже работает и проверено

- У Python worker есть переносимая сборка и пользовательский CLI.
- Opt-in native path собирает общий `qwen.dll`, загружает split talker/codec
  runtime и выдаёт потоковый PCM на проверенной конфигурации CMP 50HX.
- Экспериментальный `ru-stress` профиль проверен с голосом
  `kraftwerk_robot_ru_warm`. Расширенный корпус из 12 русских фраз прошёл
  прослушивание: текст понятен, явные ударения слышны в заданных местах,
  естественное завершение и непустой PCM получены во всех случаях.
  В [последующих опытах](docs/reports/qwen3-tts-research-consolidation-20261128.md)
  встречались тишина и обрывы. Ранний результат применим только к своей конфигурации.
- `tts-front-cpp` на коммите `64f73182` (на основе v0.2.5) передаёт
  model-neutral `PreparedText` с данными о произношении и семантических ударениях.
- Опциональный speech-animation adapter проверен на реальном Qwen receipt:
  PCM и animation timeline непрерывны, terminal fade привязан к концу PCM,
  playback вызывается первым, а сбой анимации не меняет lifecycle TTS. Это
  закрывает audio-reactive v0 data path, но не готовую интеграцию аватара.

Выбор профиля в шаблоне ZIP не означает, что он прошёл приёмку R1. Полные
provenance и receipts перечислены в [docs/project-status.md](docs/project-status.md).
Текущие вердикты по моделям и прослушиванию ведутся через отслеживаемый
[индекс приёмки](docs/reports/acceptance-index.json) и
[контракт evidence](docs/acceptance-evidence-contract.md).

## Возможности и семейства моделей

| Семейство | Поля запроса | Статус |
| --- | --- | --- |
| CustomVoice 0.6B/1.7B | текст, язык, speaker, optional instruction | Реализовано через worker; проверяйте конкретную модель и runtime |
| VoiceDesign 1.7B | текст, язык, непустое описание голоса в `instruction` | Реализованы API, worker, CLI discovery и real-model receipt; для frozen-кандидата CMP есть ограниченная listening-приёмка, но полная проверка инструкции и качества остаётся conditional |
| Base 0.6B/1.7B | текст, язык, reference audio или зарегистрированный voice profile | Реализовано клонирование голоса и работа с референсами |

Streaming зависит от выбранного backend и wrapper модели. Если runtime умеет
только полную генерацию, такой результат нельзя называть realtime streaming.

VoiceDesign не использует preset speaker, `voice_id` или Base reference fields.
Python worker отклоняет эти поля, чтобы они не терялись молча.

## Быстрый старт

В [распакованном нативном ZIP](docs/native-portable-package.md) используется
`config/native-package.example.json`. Для своих настроек один раз скопируйте его
в `config/native-worker.local.json`. Файл `config/native-worker.example.json`
в исходниках рассчитан на пути разработчика.

Получите точную пару GGUF у владельца пакета или подготовьте её по
[инструкции](docs/native-portable-package.md#relocation-gate). Для Base разместите
файлы в `models/base/` и `models/common/` согласно шаблону. В реестре укажите
WAV и точную расшифровку.
При запуске из корня пакета укажите свой реестр и идентификатор голоса.

```powershell
.\scripts\start-native-play.ps1 -Offline -ModelProfile base `
  -VoiceRegistryPath .\config\voice-profiles.json -VoiceId approved_voice -Text "Привет."
```

`-ModelProfile` выбирает файлы модели при запуске. `-VoiceId` выбирает
зарегистрированный голос. Шаблон без явного выбора модели использует экспериментальный
`ru-stress`. Для β=0,48 укажите `-ModelProfile ru-stress-b048`: у него
отдельный Talker и общий кодек. Скрипт запуска не скачивает веса даже
при наличии URL в локальной конфигурации. Установка выполняется отдельно.
[Силу LoRA](docs/russian-stress-model-compatibility.md) можно менять при
исследовательской сборке весов. Такого параметра в запросе синтеза нет.

Для установки C++17 SDK из дерева с подмодулями откройте Developer PowerShell
Visual Studio для x64 с Ninja в PATH и выполните:

```powershell
cmake -S . -B .build/sdk -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build .build/sdk
cmake --install .build/sdk --prefix "$PWD/.tmp/QwenTTSBridge SDK"
cmake -S tests/install_consumer -B .build/consumer -G Ninja -DCMAKE_BUILD_TYPE=Release "-DCMAKE_PREFIX_PATH=$PWD/.tmp/QwenTTSBridge SDK"
cmake --build .build/consumer
& .build/consumer/qwen_tts_bridge_install_consumer.exe
```

Для Python worker установите пакет worker и передайте путь к модели через
`--model-path`. Подробности упаковки находятся в основном
[README.md](README.md) и в `scripts/`.

В переносимой сборке Python (не в нативном ZIP) запустите `.\qwen-tts.cmd`
или добавьте каталог с ним в PATH для команд `qwen-tts` ниже. CLI ищет точную
совместимую модель в следующем порядке: явно заданный путь, пользовательская
конфигурация, каталог `models/` рядом с пакетом, затем Hugging Face cache:

```powershell
qwen-tts models list
qwen-tts design --text "Привет" --instruction "Мягкий тёплый голос" --out voice.wav
qwen-tts voices list
```

Для повторного использования зарегистрированного голоса через поддерживаемый
Python-маршрут Base 1.7B:

```powershell
qwen-tts voices add --id kraftwerk-ru --wav .\kraftwerk.wav `
  --text "Точная расшифровка референсной записи."
qwen-tts voices verify kraftwerk-ru --backend python
qwen-tts synth --voice-id kraftwerk-ru `
  --text "Привет! Это зарегистрированный голос." `
  --language Russian --out .\speech.wav
```

`synth --voice-id` по умолчанию использует Base 1.7B и передаёт реестр
профилей запущенному Python worker. Для других семейств явно укажите
`--model-family`: для CustomVoice нужен `--speaker`, для VoiceDesign —
`--instruction`. [Реализованный маршрут](docs/beta-release-scope.md) ещё не
гарантирует поддержку в релизе. Команда не
скачивает модель, не изменяет registry, не откатывается к прямому reference WAV
и не выбирает native backend неявно. `design` решает другую задачу: создаёт
новую VoiceDesign rendition по текстовому описанию голоса, а не использует
зарегистрированный Base-профиль.

Загрузка модели выполняется только явной командой `qwen-tts models download`;
синтез никогда не скачивает и не заменяет модель молча.

`models verify` отдельно сообщает структурную корректность и проверку
целостности по полному manifest модели. `models list` не скрывает найденные, но
повреждённые модели, а показывает причину ошибки. После синтеза `design` и
`synth` проверяют PCM WAV и result JSON до сообщения об успехе. `design --play`
открывает готовый файл в приложении Windows по умолчанию; это не native WinMM
playback acceptance проекта.

Python runtime и полный пользовательский дистрибутив собираются разными
этапами. Полный пакет создаётся из явно выбранного Release
`qwen_tts_save_wav.exe`, проигрывателя для `play` и, при необходимости, явно
перечисленных runtime DLL:

```powershell
.\scripts\assemble-portable-release.ps1 `
  -PythonPackageRoot .\dist\QwenTTSBridge `
  -SaveWavExecutable .\.build\default\Release\qwen_tts_save_wav.exe `
  -PlayExecutable .\.build\default\Release\qwen_tts_play.exe `
  -OutputRoot .\dist\QwenTTSBridge-release
```

В собранном каталоге находятся `qwen-tts.cmd`, изолированный Python worker,
утилиты записи и воспроизведения WAV, примеры конфигурации и манифест с SHA-256.

## VoiceDesign → WAV

Существующий `qwen_tts_save_wav` сохраняет PCM и не дублирует синтез. Для
воспроизводимого smoke-теста используйте:

```powershell
.\scripts\start-voice-design-save-wav.ps1 `
  -SaveWavExecutable .\.build\default\Release\qwen_tts_save_wav.exe `
  -Worker .\dist\QwenTTSBridge\worker\qwen_tts_worker.exe `
  -WorkerArgument @("--engine", "qwen", "--model-path", "D:\Models\Qwen3-TTS-12Hz-1.7B-VoiceDesign") `
  -Text "Привет! Я рада тебя видеть." `
  -Instruction "Мягкий, спокойный женский голос с естественной артикуляцией." `
  -Language Russian `
  -Output .\artifacts\voice-design.wav `
  -RequireNaturalEos
```

Wrapper проверяет terminal result JSON и PCM16 WAV: sample rate, число каналов,
разрядность и ненулевой объём данных. Веса VoiceDesign и native GGUF не входят
в репозиторий, поэтому реальный GPU acceptance отмечается `PASS` только вместе
с receipt, а при отсутствии артефактов — `NOT RUN`.

Полное описание параметров и native-примера: [docs/voice-design-acceptance.md](docs/voice-design-acceptance.md).

## C++ API

Публичный API уже реализован как асинхронный клиент. Объявления находятся в
[`src/qwen_tts_bridge/client/qwen_tts_client.hpp`](src/qwen_tts_bridge/client/qwen_tts_client.hpp),
а полный минимальный исполняемый пример — в
[`examples/basic_synthesis.cpp`](examples/basic_synthesis.cpp).

Пример для запущенного Base worker с реестром голосов. Python Base отклоняет
`instruction`. Для смены подачи выбирайте заранее подготовленный `voice_id`.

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

При нулевом ID запрос не принят. Некоторые ошибки подготовки могут вызвать
`on_error` синхронно. При нулевом ID нельзя ждать следующего события.
Для принятого запроса обработайте `on_completed`, `on_error` и `on_cancelled`.
Ограничьте время ожидания и вызовите `cancel(id)` при тайм-ауте. Состояние
обработчиков должно жить до окончания их работы. См. [DTO](src/qwen_tts_bridge/client/client_types.hpp)
и [позиции PCM в сэмплах](src/qwen_tts_bridge/data/audio_types.hpp).

Worker и transport скрыты за `QwenTtsClient`. Внутри используются framed
stdin/stdout, request IDs, очередь запросов, dispatcher и отдельные terminal
events (`completed`, `cancelled`, `error`).

### Теги, паузы и пользовательские звуки

В [стандартном SDK](docs/experimental-speech-composition.md) для обычных и
составных реплик есть единый [потоковый API](examples/tagged_synthesis.cpp).
Обычная речь идёт прямо в клиент. Для речи с паузами и зарегистрированными
WAV используется одна временная шкала и один ID на всю реплику.

```cpp
#include <qwen_tts_bridge/composition.hpp>

// Клиент уже запущен. Сохраняйте оба объекта до завершения запроса.
qwen_tts_bridge::composition::SpeechSession speech(client);
const auto id = speech.synthesize_async(u8"Привет![pause:400ms]Как дела?", callbacks);
```

Если ID равен нулю, запрос не принят. Теги включены по умолчанию.
Чтобы произнести `[1]` буквально, напишите `[[1]]`. Разбор можно отключить
для одной реплики через `SpeechOptions::literal` или для сессии через
`ComposerOptions::enabled = false`. Прямые вызовы `QwenTtsClient`,
`qwen_tts_play.exe` и `qwen_tts_save_wav.exe` теги не разбирают.
[Пошаговый пример записи WAV](examples/tagged_wav.md) показывает два голоса,
явные ударения, паузу и вставку звука. Для общего аудиовыхода отправляйте
следующую реплику после завершения предыдущей. Срок `SpeechOptions::deadline`
действует только на составные планы. Останавливайте сессию перед клиентом
вне обработчиков событий.

## Архитектура и границы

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

Core bridge не владеет физическим audio sink. WaveOut, Unity, OBS и игровые
движки должны управлять собственной очередью и interruption policy. Материалы
по playback и avatar integration находятся в
[docs/audio-and-unity-integration.md](docs/audio-and-unity-integration.md).

Опциональный `tts-front-cpp` готовит текст и произношение, но не переносит
Qwen-специфическую логику в bridge. `speech-animation` получает PCM/timing
sideband отдельно от playback.

Подробная схема границ и evidence собрана в
[docs/project-status.md](docs/project-status.md). Python/Faster и нативный
worker проходят приёмку отдельно. Экспериментальные модули не меняют PCM-контракт.
`tts-front-cpp` является опциональным: приложение может передавать уже
подготовленный запрос или использовать другой pronunciation provider. Receipt
speech-animation подтверждает sample-addressed timeline, но не физическую
синхронизацию с playback cursor.

## Сборка и тесты

Проект собирается CMake под C++17 и Windows x64. Модели, CUDA runtime и
сгенерированные `.build/`/`dist/` не коммитятся.

```powershell
cmake -S . -B .build/default -DQWEN_TTS_BRIDGE_BUILD_TESTS=ON
cmake --build .build/default --config Release
ctest --test-dir .build/default -C Release --output-on-failure
```

Python-проверки используют worker из `worker/src` и locked development tools:

```powershell
.\scripts\setup-python-dev.ps1
.\scripts\check-python.ps1
```

Для portable/Nuitka packaging используйте инструкции из основного README и
скрипты `setup-python-packaging.ps1`, `package-worker.ps1` и
`package-python-worker.ps1`.

## Документация

- [Основной README на английском](README.md)
- [VoiceDesign acceptance](docs/voice-design-acceptance.md)
- [CLI библиотеки голосов](docs/voice-library-cli-ru.md)
- [Native qwentts backend](docs/native-qwentts-backend.md)
- [Текущий статус и подтверждённая архитектура](docs/project-status.md)
- [tts-front-cpp integration](docs/tts-front-integration.md)
- [Russian stress model compatibility](docs/russian-stress-model-compatibility.md)
- [Speech-animation integration](docs/speech-animation-integration.md)
- [Протокол QTB v1](docs/protocol-v1.md)
- [Audio и Unity integration](docs/audio-and-unity-integration.md)
- [Примеры](examples/README.md)

Внешние ссылки на Qwen3-TTS:

- основной репозиторий: https://github.com/QwenLM/Qwen3-TTS
- streaming fork: https://github.com/LimiNode/Qwen3-TTS-streaming
- документация и streaming examples: https://github.com/QwenLM/Qwen3-TTS#quick-start

Исследовательские benchmark-отчёты и аппаратные receipts находятся в `docs/`;
они не являются обещанием одинакового поведения для всех моделей и GPU.

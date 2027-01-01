#include <qwen_tts_bridge/audio.hpp>
#include <qwen_tts_bridge/client.hpp>
#include <qwen_tts_bridge/data.hpp>
#include <qwen_tts_bridge/playback.hpp>
#include <qwen_tts_bridge/protocol/control.hpp>
#include <qwen_tts_bridge/protocol/framing.hpp>
#include <qwen_tts_bridge/session.hpp>
#include <qwen_tts_bridge/transport.hpp>
#ifdef QWEN_TTS_BRIDGE_INSTALL_CONSUMER_USE_WINMM
#include <qwen_tts_bridge/playback/winmm_playback.hpp>
#endif
#ifdef QWEN_TTS_BRIDGE_INSTALL_CONSUMER_USE_TTS_FRONT
#include <qwen_tts_bridge/text.hpp>
#endif
#include <qwen_tts_bridge/composition.hpp>

int main() {
    qwen_tts_bridge::TtsRequest request;
    request.text = "consumer smoke";
    namespace sc = qwen_tts_bridge::composition;
    sc::ComposerOptions options;
    const sc::SpeechComposer composer(options, {});
    const auto plan = composer.compile("[pause:400ms]", "", 0);
    if (plan.size() != 1 || !std::holds_alternative<sc::Silence>(plan[0]) ||
        std::get<sc::Silence>(plan[0]).frames != 9600) {
        return 2;
    }
    // Also link and run the installed incremental renderer without a model.
    qwen_tts_bridge::QwenTtsClient idle;
    sc::SpeechSession speech(idle);
    // An idle client cannot admit an utterance, even a local-only plan.
    if (speech.synthesize_async("[pause]", {}) != 0) return 5;
    speech.stop();
    std::uint64_t cursor = 0;
    const auto rendered = sc::stream_with_client(plan, idle, {},
        [&](sc::Kind kind, std::uint64_t first, const std::byte* data, std::size_t count) {
            if (kind != sc::Kind::Silence || first != cursor || !count || count % 2) return false;
            for (std::size_t i = 0; i < count; ++i) {
                if (data[i] != std::byte{}) return false;
            }
            cursor += count / 2;
            return true;
        }, std::chrono::steady_clock::now() + std::chrono::seconds(5));
    if (rendered.status != sc::RenderStatus::Completed || rendered.frames != 9600 || cursor != 9600) {
        return 4;
    }
    options.enabled = false;
    options.sound_tags["sound"].files = {"unreadable-when-disabled.wav"};
    const sc::SpeechComposer literal(options, {});
    const auto raw = literal.compile("[pause:400ms]", "", 0);
    if (raw.size() != 1 || !std::holds_alternative<sc::Speech>(raw[0]) ||
        std::get<sc::Speech>(raw[0]).text != "[pause:400ms]") {
        return 3;
    }
#ifdef QWEN_TTS_BRIDGE_INSTALL_CONSUMER_USE_TTS_FRONT
    qwen_tts_bridge::TtsFrontTextPreparer preparer;
    qwen_tts_bridge::PreparedText prepared;
    qwen_tts_bridge::TtsError error;
    if (!preparer.prepare(request, prepared, error)) {
        return 1;
    }
#endif
#ifdef QWEN_TTS_BRIDGE_INSTALL_CONSUMER_USE_WINMM
    qwen_tts_bridge::playback::WaveOutPlayer player(
        qwen_tts_bridge::playback::PlaybackSinkMode::Disabled);
#endif
    return request.text.empty() ? 1 : 0;
}

/// Export one Russian A -> pause -> B -> optional clip -> A utterance.
#include <qwen_tts_bridge/audio.hpp>
#include <qwen_tts_bridge/composition.hpp>
#include <qwen_tts_bridge/text.hpp>

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <iostream>
#include <stdexcept>
#include <string>
#include <utility>
#include <variant>
#include <vector>

namespace {
namespace qt = qwen_tts_bridge;
namespace sc = qt::composition;
namespace fs = std::filesystem;
using namespace std::chrono_literals;

int run(const std::vector<std::string>& args) {
    const bool plan_only = args.size() == 2 && args[1] == "--plan";
    if (!plan_only && args.size() != 8 && args.size() != 9) {
        std::cerr << "usage: tagged_wav --plan | BUNDLE TALKER CODEC REGISTRY "
                     "ID_A ID_B NEW_DIRECTORY [WAV_DIRECTORY]\n";
        return 2;
    }
    const std::string first = plan_only ? "A" : args[5];
    const std::string second = plan_only ? "B" : args[6];
    if (first.empty() || second.empty() || first == second) {
        throw std::invalid_argument("provide two distinct registered voice IDs");
    }
    sc::ComposerOptions tags;
    tags.voice_tags["warm"] = second;
    const bool with_clip = args.size() == 9;
    if (with_clip) tags.sound_tags["laugh"].directory = fs::u8path(args[8]);

    qt::TtsRequest request;
    request.voice_id = first;
    request.language = "russian";
    request.text = u8"Я уже́ гото́в.[pause:400ms][warm]Как дела́?";
    if (with_clip) request.text += "[laugh]";
    request.text += u8"[reset]Продолжа́ем.";
    request.has_seed = true;
    request.seed = 83;
    if (plan_only) {
        const sc::SpeechComposer composer(tags, {first, second});
        const auto plan = composer.compile(request.text, first, 0);
        if (plan.size() != 4 || std::get<sc::Speech>(plan[0]).voice_id != first ||
            std::get<sc::Silence>(plan[1]).frames != 9600 ||
            std::get<sc::Speech>(plan[2]).voice_id != second ||
            std::get<sc::Speech>(plan[3]).voice_id != first) return 1;
        std::cout << "A -> pause (9600 frames) -> B -> A\n";
        return 0;
    }

    const auto directory = fs::absolute(fs::u8path(args[7]));
    if (fs::exists(directory)) throw std::runtime_error("choose a new output directory");
    const auto root = fs::absolute(fs::u8path(args[1]));
    const auto path = [&](std::size_t n) { return fs::absolute(fs::u8path(args[n])).u8string(); };
    qt::StdIoTransportOptions io;
    io.arguments = {(root / "bin/qwen_tts_native_worker.exe").u8string(),
                    "--runtime-dir", (root / "runtime/qwentts").u8string(),
                    "--talker-model", path(2), "--codec-model", path(3),
                    "--voice-registry-path", path(4)};
    qt::TtsFrontTextPreparerOptions text;
    text.frontend.language = tts_front::Language::Russian;
    // Use this example only with an explicit combined-stress Talker.
    text.render_capability = qt::TextRenderCapability::ExplicitCombiningStress;
    qt::QwenTtsClientOptions cfg;
    cfg.session.startup_timeout = std::chrono::seconds(120);
    cfg.text_preparer = [front = qt::TtsFrontTextPreparer(text)](
            const qt::TtsRequest& req, qt::PreparedText& prepared, qt::TtsError& error) {
        return front.prepare(req, prepared, error);
    };
    qt::audio::SaveWavState state;
    std::uint64_t silence = 0, clips = 0;
    unsigned natural = 0;
    qt::QwenTtsClient client;
    if (!client.start(io, cfg)) throw std::runtime_error("native worker did not become ready");
    const auto voices = client.available_voice_ids();
    for (const auto& voice : {first, second}) {
        if (std::find(voices.begin(), voices.end(), voice) == voices.end()) {
            throw std::invalid_argument("worker did not advertise voice " + voice);
        }
    }

    if (!fs::create_directory(directory)) throw std::runtime_error("choose a new output directory");
    const auto partial = directory / "output.partial.wav";
    const auto published = directory / "output.wav";
    qt::audio::WavWriter writer(partial.u8string(), 24000, 1, 16);
    sc::SpeechSession speech(client, tags);
    auto cb = qt::audio::make_save_wav_callbacks(state, writer, request.output);
    sc::SpeechOptions options;
    options.effect_seed = 0; // Reproducible clip choice, independent of request.seed.
    options.deadline = std::chrono::steady_clock::now() + 300s;
    options.on_local_audio = [&](sc::Kind kind, const qt::SpeechTimingChunk& range) {
        if (kind == sc::Kind::Silence) silence += range.sample_count;
        if (kind == sc::Kind::Clip) clips += range.sample_count;
    };
    options.stream.on_step = [&](const sc::SpeechStepEvent& step) {
        if (step.state == sc::SpeechStepState::Completed && step.completion &&
            step.completion->execution_outcome == "natural_eos") ++natural;
    };
    const auto id = speech.synthesize_async(std::move(request), std::move(cb), options);
    const bool finished = id && qt::audio::wait_for_save_wav_terminal(state, 300s);
    if (id && (!finished || !state.success)) speech.cancel(id);
    speech.stop();
    client.stop();
    writer.close();

    if (!finished || !state.success || natural != 3 || silence != 9600 ||
        state.audio_bytes <= 2 * (silence + clips) || (with_clip && !clips)) {
        std::cerr << (!id ? "not admitted" : !finished ? "timeout" :
            !state.success ? "WAV failure" : "missing natural EOS or invalid PCM ranges")
                  << " / " << state.message << '\n';
        return 1; // The new directory may contain partial output, never a successful WAV.
    }
    fs::rename(partial, published);
    std::cout << "WAV " << published.u8string() << " speech_frames="
              << state.audio_bytes / 2 - silence - clips
              << " pause_frames=" << silence << " clip_frames=" << clips << '\n';
    return 0;
}
} // namespace

#ifdef _WIN32
int wmain(int argc, wchar_t** argv) try {
    std::vector<std::string> args;
    for (int i = 0; i < argc; ++i) args.push_back(std::filesystem::path(argv[i]).u8string());
    return run(args);
#else
int main(int argc, char** argv) try {
    return run(std::vector<std::string>(argv, argv + argc));
#endif
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
}

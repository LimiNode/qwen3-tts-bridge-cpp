/// Stream ordinary and tagged utterances through the same persistent client.
#include <qwen_tts_bridge/composition.hpp>
#ifdef QWEN_TTS_BRIDGE_HAS_TTS_FRONT
#include <qwen_tts_bridge/text.hpp>
#endif

#include <charconv>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <future>
#include <iostream>
#include <random>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

using namespace qwen_tts_bridge;
namespace sc = qwen_tts_bridge::composition;
using Clock = std::chrono::steady_clock;

namespace {
// Both seeds require a full unsigned decimal value, but have different ranges.
template <typename UInt>
void parse_seed(const std::string& value, UInt& seed, const char* error) {
    const auto* end = value.data() + value.size();
    const auto result = std::from_chars(value.data(), end, seed);
    if (result.ec != std::errc{} || result.ptr != end) throw std::invalid_argument(error);
}

int run(const std::vector<std::string>& args) {
    if (args.size() < 2) {
        std::cerr << "usage: tagged_synthesis <worker> [--worker-arg <arg>]... [--text <text>] "
                     "[--language <language>] [--voice-id <id>] [--warm-voice <id>] "
                     "[--laugh-dir <dir>] [--effect-seed <u32>] [--seed <n>] "
                     "[--literal] [--raw | --explicit-stress]\n";
        return 2;
    }

    StdIoTransportOptions transport;
    transport.arguments.push_back(args[1]);
    sc::ComposerOptions tags;
    sc::SpeechOptions options;
    TtsRequest request;
    request.text = "Hello.[pause:400ms]Ready?";
    bool raw = false, explicit_stress = false;
    bool effect_seed_given = false;
    for (std::size_t i = 2; i < args.size(); ++i) {
        const auto& flag = args[i];
        if (flag == "--literal") options.literal = true;
        else if (flag == "--raw") raw = true;
        else if (flag == "--explicit-stress") explicit_stress = true;
        else if (++i == args.size()) throw std::invalid_argument("missing value: " + flag);
        else if (flag == "--worker-arg") transport.arguments.push_back(args[i]);
        else if (flag == "--text") request.text = args[i];
        else if (flag == "--language") request.language = args[i];
        else if (flag == "--voice-id") request.voice_id = args[i];
        else if (flag == "--warm-voice") tags.voice_tags["warm"] = args[i];
        else if (flag == "--laugh-dir") tags.sound_tags["laugh"].directory = std::filesystem::u8path(args[i]);
        else if (flag == "--effect-seed") {
            parse_seed(args[i], options.effect_seed, "invalid effect seed");
            effect_seed_given = true;
        }
        else if (flag == "--seed") {
            parse_seed(args[i], request.seed, "invalid seed");
            request.has_seed = true;
        } else throw std::invalid_argument("unknown option: " + flag);
    }
    if (raw && explicit_stress) throw std::invalid_argument("choose --raw or --explicit-stress");
    // Zero is a valid replay seed, not a request for a random draw.
    const bool report_effect_seed = !options.literal && !tags.sound_tags.empty();
    if (report_effect_seed && !effect_seed_given) {
        options.effect_seed = static_cast<std::uint32_t>(std::random_device{}());
    }
    QwenTtsClientOptions config;
#ifdef QWEN_TTS_BRIDGE_HAS_TTS_FRONT
    if (!raw) {
        TtsFrontTextPreparerOptions settings;
        if (request.language == "russian") settings.frontend.language = tts_front::Language::Russian;
        if (explicit_stress) settings.render_capability = TextRenderCapability::ExplicitCombiningStress;
        config.text_preparer = [front = TtsFrontTextPreparer(settings)](
                const TtsRequest& input, PreparedText& text, TtsError& error) {
            return front.prepare(input, text, error);
        };
    }
#else
    if (explicit_stress) throw std::invalid_argument("this build has no text frontend; use --raw");
#endif

    // Declare callback state before the client so it outlives both dispatchers.
    std::promise<bool> done;
    auto terminal = done.get_future();
    std::uint64_t total = 0, speech_frames = 0, pause_frames = 0, clip_frames = 0;
    bool local_block = false;
    Clock::time_point submitted;
    const auto elapsed = [&] {
        return std::chrono::duration_cast<std::chrono::microseconds>(Clock::now() - submitted).count();
    };
    long long first_pcm = -1, first_speech = -1, first_80ms = -1, finished = -1;

    QwenTtsClient client;
    if (!client.start(transport, config)) throw std::runtime_error("worker did not become ready");
    sc::SpeechSession speech(client, tags);
    TtsCallbacks callbacks;
    options.on_local_audio = [&](sc::Kind kind, const SpeechTimingChunk& range) {
        local_block = true;
        if (kind == sc::Kind::Silence) pause_frames += range.sample_count;
        else clip_frames += range.sample_count;
    };
    callbacks.on_audio = [&](const PcmChunk& chunk) {
        // Enqueue to an application sink here. Never wait for playback.
        const auto now = elapsed();
        if (!total) first_pcm = now;
        total += chunk.sample_count;
        if (std::exchange(local_block, false)) return;
        if (!speech_frames) first_speech = now;
        speech_frames += chunk.sample_count;
        if (first_80ms < 0 && speech_frames >= 1920) first_80ms = now;
    };
    callbacks.on_completed = [&] { finished = elapsed(); done.set_value(true); };
    callbacks.on_cancelled = [&] { done.set_value(false); };
    callbacks.on_error = [&](const TtsError& error) {
        std::cerr << error.code << ": " << error.message << '\n';
        done.set_value(false);
    };

    submitted = Clock::now();
    options.deadline = submitted + std::chrono::minutes(5);
    const auto id = speech.synthesize_async(std::move(request), std::move(callbacks), options);
    bool success = false;
    if (!id) std::cerr << "not admitted\n";
    else if (terminal.wait_until(options.deadline) == std::future_status::ready) success = terminal.get();
    else {
        speech.cancel(id);
        std::cerr << "utterance timed out\n";
    }
    speech.stop();
    client.stop();
    if (!success) return 1;
    std::cout << "id=" << id << " frames=" << total << " speech_frames=" << speech_frames
              << " pause_frames=" << pause_frames << " clip_frames=" << clip_frames
              << " first_pcm_us=" << first_pcm << " first_speech_pcm_us=" << first_speech
              << " first_80ms_speech_us=" << first_80ms << " completed_us=" << finished;
    if (report_effect_seed) std::cout << " effect_seed=" << options.effect_seed;
    std::cout << '\n';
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
} catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
}
